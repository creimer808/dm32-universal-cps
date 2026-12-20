"""Full radio page backup (read-only grab of every live codeplug page)."""

from __future__ import annotations

import base64
import datetime as _dt
import gzip
import json
from dataclasses import dataclass, field

from . import protocol as p


@dataclass
class RadioBackup:
    firmware: str | None = None
    model: str = ""
    created: str = field(default_factory=lambda: _dt.datetime.now().isoformat(timespec="seconds"))
    codeplug_range: tuple[int, int] | None = None
    pages: dict[int, bytes] = field(default_factory=dict)        # logical tag -> page
    addresses: dict[int, int] = field(default_factory=dict)      # logical tag -> physical address
    tags_by_addr: dict[int, int] = field(default_factory=dict)   # physical address -> tag (all 200)
    info: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "format": "dm32cps-backup-v1",
            "created": self.created,
            "model": self.model,
            "firmware": self.firmware,
            "codeplug_range": list(self.codeplug_range) if self.codeplug_range else None,
            "pages": {str(tag): {"address": self.addresses.get(tag), "data": base64.b64encode(data).decode("ascii")}
                      for tag, data in sorted(self.pages.items())},
            "tags_by_addr": {str(addr): tag for addr, tag in sorted(self.tags_by_addr.items())},
            "info": self.info,
        }

    def save(self, path: str) -> None:
        raw = json.dumps(self.to_json(), separators=(",", ":")).encode()
        with gzip.open(path, "wb") as fh:
            fh.write(raw)

    @classmethod
    def load(cls, path: str) -> "RadioBackup":
        with gzip.open(path, "rb") as fh:
            doc = json.loads(fh.read().decode())
        if doc.get("format") != "dm32cps-backup-v1":
            raise ValueError("Not a DM32-CPS backup file")
        b = cls(
            firmware=doc.get("firmware"), model=doc.get("model", ""),
            created=doc.get("created", ""), info=doc.get("info", {}),
        )
        rng = doc.get("codeplug_range")
        b.codeplug_range = tuple(rng) if rng else None
        for tag_s, item in doc.get("pages", {}).items():
            tag = int(tag_s)
            data = base64.b64decode(item["data"])
            if len(data) != p.PAGE or data[-1] != tag:
                raise ValueError(f"corrupt page in backup (tag {tag:#x})")
            b.pages[tag] = data
            if item.get("address") is not None:
                b.addresses[tag] = int(item["address"])
        b.tags_by_addr = {int(k): int(v) for k, v in doc.get("tags_by_addr", {}).items()}
        return b


def read_full_backup(radio, *, progress=None, include_all_live: bool = True) -> RadioBackup:
    """Identify, enter programming mode and read live pages into a backup.

    Only reads: no write frames are generated anywhere in this module.
    """
    info = radio.info or radio.identify()
    if not radio.in_program_mode:
        radio.enter_program_mode()
    where, free = radio.scan_pages()
    tags_by_addr: dict[int, int] = {}
    for tag, addrs in where.items():
        for addr in addrs:
            tags_by_addr[addr] = tag
    start, end = info.codeplug_range
    for addr in range(start, end + 1 - p.PAGE + 1, p.PAGE):
        tags_by_addr.setdefault(addr, p.TAG_FREE)
    backup = RadioBackup(
        firmware=info.firmware, model=info.model, codeplug_range=info.codeplug_range,
        tags_by_addr=tags_by_addr, info={
            "port": info.port, "dsp_version": info.dsp_version,
            "build_date": info.build_date, "contact_limit": info.contact_limit,
            "contacts_range": list(info.contacts_range) if info.contacts_range else None,
            "versions": {str(k): v for k, v in info.versions.items()},
            "g_block": radio.g_block.hex(), "info_blob": info.info_blob,
        },
    )
    wanted = sorted(tag for tag in where if tag not in (p.TAG_STALE, p.TAG_FREE))
    for i, tag in enumerate(wanted):
        addr = where[tag][0]
        page = radio.read_page(addr)
        if page[-1] != tag:
            raise p.ProtocolError(
                f"Page tag changed while reading ({addr:06x}: expected {tag:02x}, got {page[-1]:02x})"
            )
        backup.pages[tag] = page
        backup.addresses[tag] = addr
        if progress:
            progress("Reading radio pages", i + 1, len(wanted))
    return backup


# -- Live comparison & restore planning ------------------------------------

CALIBRATION_CONFIRM_TOKEN = "RESTORE CALIBRATION"


def _classify_tag(tag: int) -> str:
    if tag in p.CALIBRATION_TAGS:
        return "calibration"
    if tag in p.UPLOAD_TAGS:
        return "codeplug"
    return "other"


def _diff_count(a: bytes, b: bytes) -> int:
    return sum(1 for x, y in zip(a, b) if x != y)


@dataclass
class PageDiff:
    tag: int
    category: str            # "codeplug" | "other" | "calibration"
    status: str              # "same" | "different" | "missing_on_radio" | "extra_on_radio"
    backup_address: int | None = None
    radio_address: int | None = None
    diff_bytes: int = 0


@dataclass
class BackupComparison:
    backup_firmware: str | None = None
    radio_firmware: str | None = None
    backup_model: str = ""
    radio_model: str = ""
    pages: list[PageDiff] = field(default_factory=list)
    free_pages: int = 0
    radio_pages: dict[int, bytes] = field(default_factory=dict)
    radio_addresses: dict[int, int] = field(default_factory=dict)
    free_addresses: list[int] = field(default_factory=list)
    duplicate_tags: dict[int, list[int]] = field(default_factory=dict)

    @property
    def calibration_pages(self) -> list[PageDiff]:
        return [d for d in self.pages if d.category == "calibration"]

    @property
    def codeplug_pages(self) -> list[PageDiff]:
        return [d for d in self.pages if d.category == "codeplug"]

    @property
    def other_pages(self) -> list[PageDiff]:
        return [d for d in self.pages if d.category == "other"]

    @property
    def calibration_differs(self) -> bool:
        return any(
            d.category == "calibration" and d.status in ("different", "missing_on_radio")
            for d in self.pages
        )

    def summary(self) -> str:
        lines = [
            f"Backup: firmware {self.backup_firmware or '-'}, model {self.backup_model or '-'}",
            f"Radio:  firmware {self.radio_firmware or '-'}, model {self.radio_model or '-'}",
        ]
        labels = (
            ("Codeplug", self.codeplug_pages),
            ("Other", self.other_pages),
            ("Calibration", self.calibration_pages),
        )
        for label, pages in labels:
            lines.append(f"{label} pages: {len(pages)}")
            for d in pages:
                if d.status == "same":
                    desc = "identical"
                elif d.status == "different":
                    desc = f"differs ({d.diff_bytes} bytes)"
                elif d.status == "missing_on_radio":
                    desc = "missing on radio"
                else:
                    desc = "extra on radio"
                lines.append(f"  tag {d.tag:02x}: {desc}")
        if self.calibration_differs:
            lines.append("CALIBRATION PAGES DIFFER from the backup.")
        elif self.calibration_pages:
            lines.append("Calibration pages match the backup.")
        lines.append(f"Free pages: {self.free_pages}")
        return "\n".join(lines)


def compare_backup_with_radio(
    radio, backup: RadioBackup, *, progress=None
) -> BackupComparison:
    """Compare a .dm32bak backup against the connected radio, read-only."""
    info = radio.info or radio.identify()
    if not radio.in_program_mode:
        radio.enter_program_mode()
    where, free = radio.scan_pages()

    radio_addresses: dict[int, int] = {}
    live_tags: dict[int, int] = {}
    duplicate_tags: dict[int, list[int]] = {}
    for tag, addrs in where.items():
        if tag in (p.TAG_STALE, p.TAG_FREE) or not addrs:
            continue
        if len(addrs) > 1:
            duplicate_tags[tag] = list(addrs)
        radio_addresses[tag] = addrs[0]
        live_tags[tag] = addrs[0]

    tags_to_read = [tag for tag in sorted(backup.pages) if tag in live_tags]
    for tag in sorted(live_tags):
        if tag in p.CALIBRATION_TAGS and tag not in tags_to_read:
            tags_to_read.append(tag)

    radio_pages: dict[int, bytes] = {}
    total = len(tags_to_read)
    for i, tag in enumerate(tags_to_read):
        page = radio.read_page(live_tags[tag])
        radio_pages[tag] = page
        if progress:
            progress("Reading radio pages", i + 1, total)

    pages: list[PageDiff] = []
    for tag in sorted(backup.pages):
        backup_page = backup.pages[tag]
        category = _classify_tag(tag)
        backup_addr = backup.addresses.get(tag)
        if tag in live_tags:
            radio_addr = live_tags[tag]
            diff = _diff_count(backup_page, radio_pages[tag])
            status = "same" if diff == 0 else "different"
            pages.append(PageDiff(tag, category, status, backup_addr, radio_addr, diff))
        else:
            pages.append(PageDiff(tag, category, "missing_on_radio", backup_addr, None, 0))
    for tag in sorted(live_tags):
        if tag in backup.pages:
            continue
        pages.append(
            PageDiff(tag, _classify_tag(tag), "extra_on_radio", None, live_tags[tag], 0)
        )

    return BackupComparison(
        backup_firmware=backup.firmware,
        radio_firmware=info.firmware,
        backup_model=backup.model,
        radio_model=info.model,
        pages=pages,
        free_pages=len(free),
        radio_pages=radio_pages,
        radio_addresses=radio_addresses,
        free_addresses=list(free),
        duplicate_tags=duplicate_tags,
    )


@dataclass
class RestorePlanItem:
    tag: int
    category: str
    address: int
    data: bytes
    kind: str                # "update" | "new"
    diff_bytes: int = 0


@dataclass
class RestorePlan:
    comparison: BackupComparison
    items: list[RestorePlanItem] = field(default_factory=list)
    skipped_calibration: list[int] = field(default_factory=list)
    skipped_identical: list[int] = field(default_factory=list)
    includes_calibration: bool = False

    def summary(self) -> str:
        if not self.items:
            text = "No pages to restore."
        else:
            updates = sum(1 for item in self.items if item.kind == "update")
            news = len(self.items) - updates
            text = f"{len(self.items)} page(s) to restore ({updates} update, {news} new)"
            cal = [item for item in self.items if item.tag in p.CALIBRATION_TAGS]
            if cal:
                text += " including calibration page(s): " + ", ".join(
                    f"{item.tag:02x}" for item in cal
                )
        if self.skipped_calibration:
            text += " [skipped calibration: " + ", ".join(
                f"{tag:02x}" for tag in sorted(self.skipped_calibration)
            ) + "]"
        return text


def plan_backup_restore(
    radio,
    backup: RadioBackup,
    *,
    comparison: BackupComparison | None = None,
    include_other_pages: bool = True,
    include_calibration: bool = False,
    confirm_calibration_token: str = "",
    preserve_live_vfo: bool = True,
    progress=None,
) -> RestorePlan:
    """Build a write plan to restore a backup, skipping calibration by default."""
    if include_calibration and confirm_calibration_token != CALIBRATION_CONFIRM_TOKEN:
        raise ValueError(
            "Calibration restore requires the exact confirmation token "
            f"{CALIBRATION_CONFIRM_TOKEN!r}"
        )
    if comparison is None:
        comparison = compare_backup_with_radio(radio, backup, progress=progress)
    if include_calibration:
        info = getattr(radio, "info", None)
        radio_model = info.model if info is not None else comparison.radio_model
        if backup.model and radio_model and backup.model != radio_model:
            raise p.ProtocolError(
                f"Backup model {backup.model!r} does not match radio model "
                f"{radio_model!r}; refusing calibration restore"
            )

    skipped_calibration: list[int] = []
    skipped_identical: list[int] = []
    candidates: dict[int, tuple[PageDiff, bytes]] = {}
    live_pages = dict(comparison.radio_pages)

    for diff in comparison.pages:
        tag = diff.tag
        if tag in p.CALIBRATION_TAGS:
            if not include_calibration:
                skipped_calibration.append(tag)
                continue
            if diff.status == "same":
                skipped_identical.append(tag)
                continue
            if diff.status not in ("different", "missing_on_radio"):
                continue
        else:
            if diff.category == "other" and not include_other_pages:
                continue
            if diff.status == "same":
                skipped_identical.append(tag)
                continue
            if diff.status not in ("different", "missing_on_radio"):
                continue
        page = backup.pages.get(tag)
        if page is None:
            continue
        if len(page) != p.PAGE:
            raise ValueError(f"page {tag:#x} has invalid size")
        want = bytearray(page)
        want[p.PAGE - 1] = tag
        current = live_pages.get(tag)
        if current is None and tag in comparison.radio_addresses:
            current = radio.read_page(comparison.radio_addresses[tag])
            live_pages[tag] = current
        if current is not None and preserve_live_vfo:
            if tag == p.TAG_SETTINGS:
                # bits 1..5 of 0x80 mirror the radio's live display state
                want[0x80] = (want[0x80] & ~0x3E) | (current[0x80] & 0x3E)
            elif tag == p.TAG_CHANNEL_LAST:
                # live VFO A/B records at the end of the last channel page
                want[0xF9F:0xFFE] = current[0xF9F:0xFFE]
            elif tag == p.TAG_TX_CONTACT_HIGH:
                # live VFO A/B TX-contact selectors
                want[0xFFA:0xFFE] = current[0xFFA:0xFFE]
            elif tag == p.TAG_ZONE_FIRST:
                # live zone/display selection bytes
                want[1:8] = current[1:8]
                if want[1] < 1:
                    want[1] = 1
                if want[3] < 1:
                    want[3] = 1
        if current is not None and bytes(want) == current:
            skipped_identical.append(tag)
            continue
        candidates[tag] = (diff, bytes(want))

    upload_index = {tag: i for i, tag in enumerate(p.UPLOAD_TAGS)}

    def order_key(tag: int) -> tuple[int, int, int]:
        diff = candidates[tag][0]
        if tag in p.CALIBRATION_TAGS:
            return (2, tag, 0)
        if diff.category == "codeplug":
            return (0, upload_index.get(tag, len(upload_index)), tag)
        return (1, tag, 0)

    ordered_tags = sorted(candidates, key=order_key)
    free_queue = list(comparison.free_addresses)
    items: list[RestorePlanItem] = []
    total = len(ordered_tags)
    for i, tag in enumerate(ordered_tags):
        diff, data = candidates[tag]
        if progress:
            progress("Planning restore", i + 1, total)
        if tag in comparison.duplicate_tags:
            raise p.ProtocolError(
                f"Radio has {len(comparison.duplicate_tags[tag])} pages with tag {tag:02x}; "
                "refusing to write"
            )
        if tag in comparison.radio_addresses:
            address = comparison.radio_addresses[tag]
            kind = "update"
            current = live_pages.get(tag)
            item_diff = _diff_count(data, current) if current is not None else diff.diff_bytes
        else:
            if not free_queue:
                raise p.ProtocolError(
                    f"No free page left on the radio for new page {tag:02x}"
                )
            address = free_queue.pop(0)
            kind = "new"
            item_diff = 0
        items.append(
            RestorePlanItem(tag, diff.category, address, data, kind, item_diff)
        )

    includes_calibration = any(item.tag in p.CALIBRATION_TAGS for item in items)
    return RestorePlan(
        comparison=comparison,
        items=items,
        skipped_calibration=skipped_calibration,
        skipped_identical=skipped_identical,
        includes_calibration=includes_calibration,
    )


def execute_backup_restore(
    radio,
    plan: RestorePlan,
    *,
    confirm_calibration_token: str = "",
    progress=None,
) -> int:
    """Write and verify every page in a restore plan."""
    has_calibration = any(item.tag in p.CALIBRATION_TAGS for item in plan.items)
    if has_calibration and (
        not plan.includes_calibration
        or confirm_calibration_token != CALIBRATION_CONFIRM_TOKEN
    ):
        raise ValueError(
            "Refusing to write calibration pages without explicit opt-in and "
            f"{CALIBRATION_CONFIRM_TOKEN!r} confirmation"
        )
    total = len(plan.items)
    for i, item in enumerate(plan.items):
        if progress:
            progress("Writing pages", i + 1, total)
        radio.write_page(
            item.address,
            item.data,
            allow_calibration=(item.tag in p.CALIBRATION_TAGS),
        )
    return total
