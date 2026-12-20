"""CPS .data files, radio reads and radio writes."""

from __future__ import annotations

import datetime as _dt
import os
from dataclasses import dataclass, field

from . import protocol as p
from .backup import RadioBackup, read_full_backup
from .codec import MAX_CHANNELS, Codeplug
from .template import base_template

DATA_PAGES = 161
DATA_LEN = DATA_PAGES * p.PAGE

# Fixed slot layout of a CPS .data file produced from a radio read.  Slots
# that are not listed (header, calibration, vendor-only pages) are preserved
# verbatim from the base template.
SLOT_TO_ID_RADIO: dict[int, int] = {
    0x05: 0x04,   # settings
    0x06: 0x67,   # DMR radio IDs
    0x08: 0x11,   # scan lists
    0x09: 0x65,   # roaming zones
    0x0A: 0x66,   # roaming channels
    0x0B: 0x0F,   # RX group lists
    0x0C: 0x03,   # call/two-tone list
    0x0D: 0x10,   # extended settings / encryption keys
    0x0F: 0x42,   # TX contact selectors, channels 1..2047
    0x10: 0x43,   # TX contact selectors, channels 2048+ and VFOs
    0x11: 0x5C,   # zones bank 1
    0x1B: 0x0B,   # talk group index (tagged 0xFF in the disk file)
    0x1C: 0x44,   # talk group bank 1
    0x21: 0x12,   # channel bank 1
}
for _i in range(8):
    SLOT_TO_ID_RADIO[0x12 + _i] = 0x5D + _i          # zone banks 2..9
for _i in range(5):
    SLOT_TO_ID_RADIO[0x1C + _i] = 0x44 + _i          # talk group banks 1..5
for _i in range(48):
    SLOT_TO_ID_RADIO[0x21 + _i] = 0x12 + _i          # channel banks 1..48
ID_TO_SLOT_RADIO: dict[int, int] = {v: k for k, v in SLOT_TO_ID_RADIO.items()}

# Layout used by a freshly created CPS template (blank.data before any
# radio read); a few blocks sit in different slots.
SLOT_TO_ID_BLANK: dict[int, int] = {
    0x04: 0x04, 0x0C: 0x03, 0x0D: 0x10, 0x06: 0x67, 0x08: 0x11, 0x09: 0x65,
    0x0A: 0x66, 0x0B: 0x0F, 0x0F: 0x42, 0x11: 0x5C, 0x1B: 0x0B,
    0x1C: 0x44,
}
for _i in range(48):
    SLOT_TO_ID_BLANK[0x21 + _i] = 0x12 + _i


# -- CPS .data files -------------------------------------------------------

def load_data_bytes(data: bytes) -> Codeplug:
    if len(data) != DATA_LEN:
        raise ValueError(
            f"Unsupported .data length {len(data)} (expected {DATA_LEN} bytes for CPS v1.60)"
        )
    slots = [bytearray(data[i * p.PAGE:(i + 1) * p.PAGE]) for i in range(DATA_PAGES)]
    tagged: dict[int, bytearray] = {}
    for page in slots:
        tag = page[p.PAGE - 1]
        if 1 <= tag <= 0x7C and tag not in tagged:
            tagged[tag] = page
    known_hits = sum(1 for t in tagged if t in p.IMAGE_TAGS)
    layout = SLOT_TO_ID_BLANK if known_hits < 3 else SLOT_TO_ID_RADIO
    pages: dict[int, bytearray] = {}
    for slot, pid in layout.items():
        if pid in tagged:
            pages[pid] = bytearray(tagged[pid])
            continue
        page = slots[slot]
        usable = page[p.PAGE - 1] == pid or any(b not in (0x00, 0xFF) for b in page[:p.PAGE - 1])
        if pid == 0x0B:
            usable = any(b not in (0x00, 0xFF) for b in page[:0x40])
        if usable:
            pg = bytearray(page)
            pg[p.PAGE - 1] = pid
            pages[pid] = pg
    for pid, page in tagged.items():
        if pid not in pages:
            pages[pid] = bytearray(page)
    # Ensure the always-required pages exist so editing works on sparse files.
    fw = data[0x30:0x50].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
    meta = {"firmware": fw, "source": ".data", "loaded_at": _dt.datetime.now().isoformat(timespec="seconds")}
    return Codeplug(pages, meta)


def load_data_file(path: str) -> Codeplug:
    with open(path, "rb") as fh:
        return load_data_bytes(fh.read())


def save_data_bytes(codeplug: Codeplug) -> bytes:
    data = base_template()
    fw = str(codeplug.meta.get("firmware") or "").encode("ascii", errors="replace")[:31]
    data[0x30:0x50] = fw.ljust(32, b"\x00")
    for pid, slot in ID_TO_SLOT_RADIO.items():
        page = codeplug.pages.get(pid)
        if page is None:
            continue
        page = bytearray(page)
        if pid == p.TAG_CONTACT_INDEX:
            page[p.PAGE - 1] = p.TAG_FREE
        elif pid == p.TAG_EXTENDED_SETTINGS:
            page[p.PAGE - 1] = p.TAG_STALE
        else:
            page[p.PAGE - 1] = pid
        data[slot * p.PAGE:(slot + 1) * p.PAGE] = page
    return bytes(data)


def save_data_file(codeplug: Codeplug, path: str) -> None:
    blob = save_data_bytes(codeplug)
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(blob)
    os.replace(tmp, path)


# -- Radio read ------------------------------------------------------------

def read_codeplug_from_radio(
    radio,
    *,
    progress=None,
    full_backup: bool = False,
) -> tuple[Codeplug, RadioBackup]:
    """Read the editable codeplug pages from a connected radio.

    When full_backup is True every live page is read (including calibration
    and unknown pages) and returned in the backup; otherwise only the tags
    needed for editing are read.
    """
    if radio.info is None:
        radio.identify()
    if not radio.in_program_mode:
        radio.enter_program_mode()
    where, free = radio.scan_pages()
    info = radio.info
    tags_by_addr: dict[int, int] = {}
    for tag, addrs in where.items():
        for addr in addrs:
            tags_by_addr[addr] = tag
    start, end = info.codeplug_range
    for addr in range(start, end + 1 - p.PAGE + 1, p.PAGE):
        tags_by_addr.setdefault(addr, p.TAG_FREE)
    backup = RadioBackup(
        firmware=info.firmware, model=info.model, codeplug_range=info.codeplug_range,
        tags_by_addr=tags_by_addr,
        info={
            "port": info.port, "dsp_version": info.dsp_version,
            "build_date": info.build_date, "contact_limit": info.contact_limit,
            "contacts_range": list(info.contacts_range) if info.contacts_range else None,
            "versions": {str(k): v for k, v in info.versions.items()},
            "g_block": radio.g_block.hex(), "info_blob": info.info_blob,
        },
    )
    if full_backup:
        wanted_tags = sorted(t for t in where if t not in (p.TAG_STALE, p.TAG_FREE))
    else:
        wanted_tags = sorted(t for t in where if t in p.IMAGE_TAGS)
    for i, tag in enumerate(wanted_tags):
        addr = where[tag][0]
        page = radio.read_page(addr)
        if page[-1] != tag:
            raise p.ProtocolError(
                f"Page tag changed while reading ({addr:06x}: expected {tag:02x}, got {page[-1]:02x})"
            )
        backup.pages[tag] = page
        backup.addresses[tag] = addr
        if progress:
            progress("Reading radio pages", i + 1, len(wanted_tags))
    pages = {tag: bytearray(page) for tag, page in backup.pages.items()
             if tag in p.IMAGE_TAGS or full_backup}
    meta = {
        "firmware": info.firmware or "",
        "model": info.model,
        "port": info.port,
        "build_date": info.build_date,
        "dsp_version": info.dsp_version,
        "contact_limit": info.contact_limit,
        "contacts_range": info.contacts_range,
        "codeplug_range": info.codeplug_range,
        "source": "radio",
        "read_at": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    return Codeplug(pages, meta), backup


# -- Radio write -----------------------------------------------------------

@dataclass
class WritePlanItem:
    tag: int
    address: int
    data: bytes
    kind: str  # "update" or "new"


@dataclass
class WritePlan:
    items: list[WritePlanItem] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)
    free_pages: int = 0

    def summary(self) -> str:
        if not self.items:
            return "No pages differ; nothing to write."
        updates = sum(1 for x in self.items if x.kind == "update")
        news = len(self.items) - updates
        return f"{len(self.items)} page(s) to write ({updates} update, {news} new)"


def _fix_zone_header(want: bytearray, codeplug: Codeplug) -> bytearray:
    zones = codeplug.zones()
    count = len(zones)
    for pos_off, zone_off in ((1, 5), (3, 7)):
        z = want[zone_off]
        if not 1 <= z <= count:
            z = 1
            want[zone_off] = z
        if not 1 <= want[pos_off] <= max(1, len(zones[z - 1].members) if zones else 1):
            want[pos_off] = 1
    return want


def plan_write(radio, codeplug: Codeplug, *, progress=None) -> WritePlan:
    """Scan and compare pages; produce a list of W frames to send."""
    if radio.info is None:
        radio.identify(writing=True)
    if not radio.in_program_mode:
        radio.enter_program_mode()
    where, free = radio.scan_pages()
    free_queue = list(free)
    plan = WritePlan(free_pages=len(free))
    tags = list(p.UPLOAD_TAGS)
    for i, tag in enumerate(tags):
        if progress:
            progress("Comparing pages", i + 1, len(tags))
        page = codeplug.pages.get(tag)
        if page is None:
            continue
        if len(page) != p.PAGE:
            raise ValueError(f"page {tag:#x} has invalid size")
        want = bytearray(page)
        want[p.PAGE - 1] = tag
        addrs = where.get(tag, [])
        if len(addrs) > 1:
            raise p.ProtocolError(
                f"Radio has {len(addrs)} pages with tag {tag:02x}; refusing to write"
            )
        existing = addrs[0] if addrs else None
        data_part = bytes(want[:p.PAGE - 1])
        if existing is None and data_part == b"\xff" * (p.PAGE - 1):
            plan.skipped.append(tag)
            continue
        current = radio.read_page(existing) if existing is not None else None
        if current is not None and current == bytes(want):
            plan.skipped.append(tag)
            continue
        if tag == p.TAG_ZONE_FIRST and current is not None:
            # keep the radio's live zone/display selection bytes
            base = bytearray(want)
            base[1:8] = current[1:8]
            want = _fix_zone_header(base, codeplug)
        elif tag == p.TAG_SETTINGS and current is not None:
            # bits 1..5 of 0x80 mirror the radio's live display state
            want[0x80] = (want[0x80] & ~0x3E) | (current[0x80] & 0x3E)
        elif tag == p.TAG_CHANNEL_LAST and current is not None:
            # VFO A/B records live at the end of the last channel page and
            # change whenever the user tunes the radio; this app has no VFO
            # editor, so keep the radio's live VFO state.
            want[0xF9F:0xFFE] = current[0xF9F:0xFFE]
        elif tag == p.TAG_TX_CONTACT_HIGH and current is not None:
            # VFO A/B TX-contact selectors live at 0xFFA/0xFFC
            want[0xFFA:0xFFE] = current[0xFFA:0xFFE]
        if current is not None and current == bytes(want):
            plan.skipped.append(tag)
            continue
        if existing is not None:
            plan.items.append(WritePlanItem(tag, existing, bytes(want), "update"))
        else:
            if not free_queue:
                raise p.ProtocolError("No free page left on the radio for new data")
            addr = free_queue.pop(0)
            plan.items.append(WritePlanItem(tag, addr, bytes(want), "new"))
    plan.free_pages = len(free_queue)
    return plan


def execute_write_plan(radio, plan: WritePlan, *, progress=None) -> int:
    for i, item in enumerate(plan.items):
        if progress:
            progress("Writing pages", i + 1, len(plan.items))
        radio.write_page(item.address, item.data)
    return len(plan.items)


def write_codeplug_to_radio(
    radio, codeplug: Codeplug, *, dry_run: bool = False, progress=None
) -> WritePlan:
    if radio.info is None:
        radio.identify(writing=True)
    if not radio.in_program_mode:
        radio.enter_program_mode()
    plan = plan_write(radio, codeplug, progress=progress)
    if not dry_run:
        execute_write_plan(radio, plan, progress=progress)
    return plan


def backup_from_codeplug(codeplug: Codeplug) -> RadioBackup:
    b = RadioBackup(firmware=codeplug.meta.get("firmware") or None,
                    model=codeplug.meta.get("model", ""),
                    codeplug_range=tuple(codeplug.meta["codeplug_range"]) if codeplug.meta.get("codeplug_range") else None)
    b.pages = {tag: bytes(page) for tag, page in codeplug.pages.items()}
    return b
