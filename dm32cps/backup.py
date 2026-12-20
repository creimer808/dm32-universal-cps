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
