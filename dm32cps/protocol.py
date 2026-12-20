"""DM-32UV serial protocol constants and pure frame helpers.

The protocol is documented in docs/PROTOCOL.md as well as by
infamy/DM32-Protocol-Spec and chaffed/CHiRP-DM32UV-Support (see CREDITS.md).
Every byte here is derived from the shipped CPS v1.60 binary, its traffic
captures and the radio firmware observations recorded in those sources.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence

BAUD = 115200
PAGE = 0x1000
MODEL_ID = b"DP570UV"

# Some CH340 programming cables corrupt bytes received from the radio by
# setting bit 7 (0 -> 1). Nothing else has been observed.
LINK_FAULT = 0x80

PSEARCH = b"PSEARCH"
PASSSTA = b"PASSSTA"
PASWORD = b"PASWORD"
SYSINFO = b"SYSINFO"
PROGRAM = b"PROGRAM"
PRE_PROGRAM = b"\xff\xff\xff\xff\x0c"
IDENT = b"\x02"
ACK = b"\x06"
G_READ = b"G\x00\x00\x00\x00\x01"
S_WRITE = b"S\x00\x00\x00\x00\x01"
V_INFO_BLOB = b"V\x00\x00\x40\x0d"

PASSWORD_SET = 0xA5

# V query indexes the CPS sends (12 is skipped).
V_INDEXES = tuple(i for i in range(1, 17) if i != 12)
V_FIRMWARE = 1
V_BUILD_DATE = 3
V_DSP_VERSION = 4
V_CODEPLUG_RANGE = 10
V_CONTACTS_RANGE = 15
V_CONTACT_LIMIT = 16

# Logical page IDs in the main codeplug area.
TAG_FREE = 0xFF
TAG_STALE = 0x00
TAG_CALIBRATION = 0x02
TAG_CALL_LIST = 0x03
TAG_SETTINGS = 0x04
TAG_DTMF = 0x06
TAG_QUICK_TEXT = 0x0A
TAG_CONTACT_INDEX = 0x0B
TAG_RX_GROUPS = 0x0F
TAG_EXTENDED_SETTINGS = 0x10
TAG_EMERGENCY_KEYS = TAG_EXTENDED_SETTINGS
TAG_SCAN_LISTS = 0x11
TAG_CHANNEL_FIRST = 0x12
TAG_CHANNEL_LAST = 0x41
TAG_TX_CONTACT_LOW = 0x42
TAG_TX_CONTACT_HIGH = 0x43
TAG_TALK_GROUP_FIRST = 0x44
TAG_TALK_GROUP_LAST = 0x48
TAG_ZONE_FIRST = 0x5C
TAG_ZONE_LAST = 0x64
TAG_ROAM_ZONES = 0x65
TAG_ROAM_CHANNELS = 0x66
TAG_RADIO_IDS = 0x67

# Tags the CPS reads and writes.  Calibration-like pages are read for
# backups but must never be written.
CALIBRATION_TAGS = frozenset({0x02, 0x69})

# Order used when uploading: lists before what refers to them, channels
# before zones, mirrors the vendor CPS update order.
UPLOAD_TAGS: tuple[int, ...] = (
    (0x03, 0x04, 0x06, TAG_RADIO_IDS)
    + tuple(range(TAG_TALK_GROUP_FIRST, TAG_TALK_GROUP_LAST + 1))
    + (TAG_CONTACT_INDEX, TAG_RX_GROUPS, TAG_SCAN_LISTS, TAG_EXTENDED_SETTINGS)
    + tuple(range(TAG_CHANNEL_FIRST, TAG_CHANNEL_LAST + 1))
    + (TAG_TX_CONTACT_LOW, TAG_TX_CONTACT_HIGH)
    + tuple(range(TAG_ZONE_FIRST, TAG_ZONE_LAST + 1))
)

# Tags that make up the editable codeplug image.
IMAGE_TAGS: tuple[int, ...] = (
    tuple((0x02, 0x03, 0x04, 0x06, 0x0A, 0x0B, 0x0F, TAG_EXTENDED_SETTINGS, 0x11))
    + tuple(range(0x12, 0x49))
    + tuple(range(0x5C, 0x68))
)


class ProtocolError(Exception):
    """The radio did not answer as the protocol requires."""


class PortAccessError(ProtocolError):
    """The serial port could not be opened (permissions, busy, missing)."""


def marker_ok(got: int, want: int) -> bool:
    """Accept a one-byte marker with the known CH340 bit-7 fault."""
    return got in (want, want | LINK_FAULT)


def clear_ascii(data: bytes) -> bytes:
    """Undo the bit-7 link fault in data known to be 7-bit ASCII."""
    return bytes(b & 0x7F for b in data)


def decode_ascii(data: bytes) -> str:
    return clear_ascii(data).split(b"\x00", 1)[0].decode("ascii", errors="replace").rstrip("\x7f ")


def read_frame(addr: int, length: int) -> bytes:
    if not 0 <= addr < 1 << 24:
        raise ValueError(f"address {addr:#x} does not fit in 24 bits")
    if not 0 < length <= 0xFFFF:
        raise ValueError(f"length {length} out of range")
    return b"R" + struct.pack("<I", addr)[:3] + struct.pack("<H", length)


def write_frame(addr: int, data: bytes) -> bytes:
    if not 0 <= addr < 1 << 24:
        raise ValueError(f"address {addr:#x} does not fit in 24 bits")
    if len(data) != PAGE:
        raise ValueError("writes must be exactly one 4 KiB page")
    if addr % PAGE:
        raise ValueError("writes must be aligned to a 4 KiB page")
    return b"W" + struct.pack("<I", addr)[:3] + struct.pack("<H", PAGE) + bytes(data)


def v_query(index: int) -> bytes:
    return b"V\x00\x00\x00" + bytes([index])


def password_frame(direction: str, password: bytes) -> bytes:
    """'P' + 'R'|'W' + 8 password bytes (ASCII, 0xFF padded)."""
    if direction not in ("R", "W"):
        raise ValueError("direction must be 'R' or 'W'")
    pw = password[:8]
    if len(pw) < 8:
        pw = pw + b"\xff" * (8 - len(pw))
    return b"P" + direction.encode() + pw


def parse_range(body: bytes) -> tuple[int, int] | None:
    """Parse a V flash range reply: (start, inclusive end)."""
    if len(body) < 8:
        return None
    start, end = struct.unpack("<II", body[:8])
    return start, end


def parse_contact_limit(body: bytes) -> int | None:
    if len(body) < 3:
        return None
    return body[0] | body[1] << 8 | body[2] << 16


def merge_copies(copies: Sequence[bytes], stats=None) -> bytes | None:
    """Merge copies of one block, or return None when more are needed.

    * Identical copies -> returned as-is.
    * Bytes that differ only in bit 7 -> the bit-7-clear value wins, because
      the CH340 fault only ever sets bit 7.
    * Any other disagreement requires a strict majority of at least 3.
    """
    if len(copies) < 2:
        return None
    first = copies[0]
    if all(c == first for c in copies[1:]):
        return bytes(first)
    out = bytearray(first)
    corrected = other = 0
    quorum = len(copies) // 2 + 1
    for i, column in enumerate(zip(*copies, strict=True)):
        distinct = set(column)
        if len(distinct) == 1:
            out[i] = column[0]
            continue
        if len({b & ~LINK_FAULT for b in distinct}) == 1:
            out[i] = min(column) & ~LINK_FAULT
            corrected += 1
            continue
        counts = {}
        for value in column:
            counts[value] = counts.get(value, 0) + 1
        value, count = max(counts.items(), key=lambda kv: kv[1])
        if count < quorum:
            return None
        out[i] = value
        other += 1
    if stats is not None:
        if corrected:
            stats["bit-7 errors corrected"] = stats.get("bit-7 errors corrected", 0) + corrected
        if other:
            stats["other disagreements"] = stats.get("other disagreements", 0) + other
    return bytes(out)
