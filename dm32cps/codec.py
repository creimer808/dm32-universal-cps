"""Parse and encode the DM-32UV codeplug pages into editable models.

Layouts are documented in docs/PROTOCOL.md and were cross-checked against
the official CPS v1.60 output and a live DM32.01.L01.048 radio.
"""

from __future__ import annotations

import copy

from . import protocol as p
from .encoding import (
    CALL_TYPES, CHANNEL_MODES, ENCRYPTION_KEY_LENGTHS, POWER_LEVELS,
    SCAN_CTC_MODES, SCAN_TX_MODES, decode_led_tone, encode_tone, freq_to_hz,
    get_bits, hz_to_freq, name_bytes, put_u16, put_u24, set_bits, text, u16,
    u24,
)
from .model import (
    Channel, EncryptionKey, RadioId, RxGroup, ScanList, Settings, TalkGroup,
    Zone,
)

PAGE = p.PAGE
CHANNEL_SIZE = 48
CHANNEL_PER_PAGE = 85
CHANNELS_ON_FIRST_PAGE = 84
MAX_CHANNELS = 4000
ZONE_SIZE = 145
ZONES_PER_PAGE = 28
ZONE_MEMBERS_MAX = 64
MAX_ZONES = 250
SCAN_SIZE = 57
SCAN_MEMBERS_MAX = 16
MAX_SCANS = 32
SCAN_DEFAULT_OPTS = bytes.fromhex("030600010000000000" + "0a007f")
TALK_GROUP_REC = 24
TALK_GROUPS_PER_PAGE = 170
MAX_TALK_GROUPS = 800
RX_GROUP_REC = 109
RX_GROUP_NAME = 11
RX_GROUP_MEMBERS = 32
MAX_RX_GROUPS = 32
MAX_RADIO_IDS = 250
RADIO_ID_NAME = 12
DMR_ID_MAX = 16776415
ALL_CALL_ID = 0xFFFFFF
ENCRYPTION_KEY_BANK_OFFSET = 0x300
ENCRYPTION_KEY_SIZE = 0x2C
ENCRYPTION_KEY_COUNT = 32
ENCRYPTION_KEY_NAME = 10
ENCRYPTION_KEY_DATA_OFFSET = 0x0C
ENCRYPTION_KEY_DATA_SIZE = 32


def _all_ff(tag: int) -> bytearray:
    page = bytearray(b"\xff" * PAGE)
    page[PAGE - 1] = tag
    return page


def _record_text(raw: bytes) -> str:
    return text(raw)


class Codeplug:
    """In-memory editable codeplug built from logical 4 KiB pages."""

    def __init__(self, pages: dict[int, bytes | bytearray] | None = None, meta: dict | None = None):
        self.pages: dict[int, bytearray] = {}
        for tag, data in (pages or {}).items():
            if len(data) != PAGE:
                raise ValueError(f"page {tag:#x} has length {len(data)}, expected {PAGE}")
            self.pages[tag] = bytearray(data)
        self.meta: dict = dict(meta or {})
        self.original = {tag: bytes(data) for tag, data in self.pages.items()}

    # -- generic helpers ---------------------------------------------------

    def copy(self) -> "Codeplug":
        return Codeplug(copy.deepcopy(self.pages), copy.deepcopy(self.meta))

    def has_page(self, tag: int) -> bool:
        return tag in self.pages

    def page(self, tag: int) -> bytearray:
        if tag not in self.pages:
            raise KeyError(f"codeplug has no page {tag:#04x}")
        return self.pages[tag]

    def ensure_page(self, tag: int, *, fill: int = 0xFF) -> bytearray:
        if tag not in self.pages:
            page = bytearray([fill] * PAGE)
            page[PAGE - 1] = tag
            self.pages[tag] = page
        return self.pages[tag]

    def changed_pages(self) -> list[int]:
        changed = []
        for tag in sorted(set(self.pages) | set(self.original)):
            new = self.pages.get(tag)
            old = self.original.get(tag)
            if old is None:
                # a newly created page only counts if it is not all-FF data
                if new is not None and any(b != 0xFF for b in new[:PAGE - 1]):
                    changed.append(tag)
            elif new is None or bytes(new) != old:
                changed.append(tag)
        return changed

    # -- channels ----------------------------------------------------------

    @staticmethod
    def channel_location(n: int) -> tuple[int, int]:
        if not 1 <= n <= MAX_CHANNELS:
            raise ValueError(f"channel number {n} out of range")
        if n <= CHANNELS_ON_FIRST_PAGE:
            return p.TAG_CHANNEL_FIRST, 0x10 + CHANNEL_SIZE * (n - 1)
        k = (n - 85) // CHANNEL_PER_PAGE
        return 0x13 + k, CHANNEL_SIZE * ((n - 85) % CHANNEL_PER_PAGE)

    @property
    def channel_count(self) -> int:
        if p.TAG_CHANNEL_FIRST not in self.pages:
            return 0
        count = u16(self.pages[p.TAG_CHANNEL_FIRST], 0)
        return count if count <= MAX_CHANNELS else 0

    def _set_channel_count(self, count: int) -> None:
        page = self.ensure_page(p.TAG_CHANNEL_FIRST, fill=0x00)
        page[PAGE - 1] = p.TAG_CHANNEL_FIRST
        put_u16(page, 0, count)

    @staticmethod
    def tx_contact_location(n: int) -> tuple[int, int]:
        if n < 0x800:
            return p.TAG_TX_CONTACT_LOW, 2 * (n - 1)
        if n in (MAX_CHANNELS + 1, MAX_CHANNELS + 2):
            return p.TAG_TX_CONTACT_HIGH, 0xFFA + 2 * (n - MAX_CHANNELS - 1)
        return p.TAG_TX_CONTACT_HIGH, 2 * (n & 0x7FF)

    def _get_tx_contact(self, n: int) -> int:
        tag, off = self.tx_contact_location(n)
        if tag not in self.pages:
            return 0
        page = self.pages[tag]
        hi, lo = page[off], page[off + 1]
        value = ((hi >> 4) << 8) | lo
        return 0 if value > MAX_TALK_GROUPS else value

    def _set_tx_contact(self, n: int, slot: int, digital: bool) -> None:
        if slot < 0 or slot > MAX_TALK_GROUPS:
            raise ValueError("TX contact slot out of range")
        tag, off = self.tx_contact_location(n)
        page = self.ensure_page(tag, fill=0xFF)
        hi = page[off]
        hi = 0 if hi == 0xFF else hi & 0x0E
        page[off] = ((slot >> 8) << 4) | hi | (1 if digital else 0)
        page[off + 1] = slot & 0xFF

    def _channel_page(self, n: int, *, create: bool = False) -> tuple[bytearray | None, int]:
        tag, off = self.channel_location(n)
        if tag not in self.pages:
            if not create:
                return None, off
            page = self.ensure_page(tag, fill=0xFF)
        else:
            page = self.pages[tag]
        return page, off

    def get_channel(self, n: int) -> Channel:
        page, off = self._channel_page(n)
        if page is None:
            raise KeyError(f"channel {n} not present")
        rec = page[off:off + CHANNEL_SIZE]
        c = Channel(number=n)
        c.name = _record_text(rec[0:16])
        c.rx_hz = freq_to_hz(rec[0x10:0x14])
        c.tx_hz = freq_to_hz(rec[0x14:0x18])
        b = rec[0x18]
        c.mode = (b >> 4) & 0x0F
        c.forbid_tx = bool(b & 0x08)
        c.power = (b >> 1) & 0x03
        c.lone_work = bool(b & 0x01)
        b = rec[0x19]
        c.bandwidth = 25.0 if (b & 0x80) else 12.5
        c.auto_scan = bool(b & 0x40)
        c.scan_list = b & 0x3F
        b = rec[0x1A]
        c.forbid_talkaround = bool(b & 0x80)
        c.tx_admit = (b >> 4) & 0x07
        c.aprs_rx = bool(b & 0x04)
        c.vfo_offset_dir = b & 0x03
        b = rec[0x1B]
        c.emerg_indicator = bool(b & 0x80)
        c.emerg_ack = bool(b & 0x40)
        c.emerg_system = b & 0x1F
        b = rec[0x1C]
        c.squelch = (b >> 4) & 0x0F
        c.aprs_report = (b >> 2) & 0x03
        c.aprs_ptt_analog = bool(b & 0x02)
        c.aprs_ptt_digital = bool(b & 0x01)
        b = rec[0x1D]
        c.private_confirm = bool(b & 0x80)
        c.short_data_confirm = bool(b & 0x40)
        c.tdma_direct = bool(b & 0x20)
        c.timeslot = (b >> 4) & 0x01
        c.color_code = b & 0x0F
        c.encryption_key = rec[0x1E]
        b = rec[0x1F]
        c.encryption = bool(b & 0x40)
        c.rx_group = b & 0x3F
        c.aprs_channel = rec[0x20]
        c.rx_tone = decode_led_tone(rec[0x21:0x23])
        c.tx_tone = decode_led_tone(rec[0x23:0x25])
        b = rec[0x25]
        c.compander = bool(b & 0x80)
        c.vox = bool(b & 0x40)
        c.unknown_25 = b & 0x0F
        b = rec[0x26]
        c.ptt_id_display = bool(b & 0x80)
        c.rx_squelch_mode = (b >> 4) & 0x07
        c.signaling_type = (b >> 1) & 0x07
        b = rec[0x27]
        c.rx_signal = (b >> 4) & 0x0F
        c.tx_signal = b & 0x0F
        c.unknown_28 = rec[0x28]
        b = rec[0x29]
        c.step = (b >> 4) & 0x0F
        c.ptt_id = (b >> 2) & 0x03
        c.unknown_2a = rec[0x2A]
        c.radio_id = rec[0x2B]
        c.vfo_offset = bytes(rec[0x2C:0x30])
        c.tx_contact = self._get_tx_contact(n) if (c.mode & 1 or n <= self.channel_count) else 0
        if not c.digital and n <= self.channel_count:
            # keep whatever contact selector is stored, it is harmless
            c.tx_contact = self._get_tx_contact(n)
        return c

    def _write_channel(self, c: Channel) -> None:
        n = c.number
        if not 1 <= n <= MAX_CHANNELS:
            raise ValueError("channel number out of range")
        if not str(c.name).isascii() or len(c.name) > 16:
            raise ValueError("Channel name must be 1-16 printable ASCII characters")
        if not c.name:
            raise ValueError("Channel name must not be empty")
        name_bytes(c.name, 16)
        if c.rx_hz is None:
            raise ValueError(f"Channel {n}: RX frequency is required")
        if not 0 <= c.mode <= 3:
            raise ValueError("Channel mode out of range")
        if not 0 <= c.power <= 2:
            raise ValueError("Power level out of range")
        if c.bandwidth not in (12.5, 25.0):
            raise ValueError("Bandwidth must be 12.5 or 25 kHz")
        if not 0 <= c.scan_list <= MAX_SCANS:
            raise ValueError("Scan list must be 0 or an existing list")
        if not 0 <= c.rx_group <= MAX_RX_GROUPS:
            raise ValueError("RX group list out of range")
        if not 0 <= c.color_code <= 15:
            raise ValueError("Color code must be 0..15")
        if c.timeslot not in (0, 1):
            raise ValueError("Time slot must be 1 or 2")
        if not 0 <= c.squelch <= 15:
            raise ValueError("Squelch out of range")
        if not 0 <= c.encryption_key <= ENCRYPTION_KEY_COUNT:
            raise ValueError("Encryption key selection must be 0 (none) or 1..32")
        if not 0 <= c.tx_contact <= MAX_TALK_GROUPS:
            raise ValueError("TX contact slot out of range")
        rx_tone_b = encode_tone(c.rx_tone)
        tx_tone_b = encode_tone(c.tx_tone)
        if not c.digital:
            pass
        page, off = self._channel_page(n, create=True)
        assert page is not None
        if page[off:off + CHANNEL_SIZE] in (b"\xff" * CHANNEL_SIZE, b"\x00" * CHANNEL_SIZE):
            # sensible reset of the record before writing fields (exactly CHANNEL_SIZE bytes)
            default_rec = (
                b"\xff" * 16 + b"\x00" * 8
                + bytes.fromhex("000000003000000000ffffffff0000000000000000000000")
            )
            if len(default_rec) != CHANNEL_SIZE:
                raise AssertionError("default channel record has the wrong size")
            page[off:off + CHANNEL_SIZE] = default_rec
        rec = bytearray(page[off:off + CHANNEL_SIZE])
        rec[0:16] = name_bytes(c.name, 16)
        rec[0x10:0x14] = hz_to_freq(c.rx_hz)
        rec[0x14:0x18] = hz_to_freq(c.tx_hz)
        b = rec[0x18]
        b = set_bits(b, 0xF0, 4, c.mode)
        b = set_bits(b, 0x08, 3, int(c.forbid_tx))
        b = set_bits(b, 0x06, 1, c.power)
        b = set_bits(b, 0x01, 0, int(c.lone_work))
        rec[0x18] = b
        b = rec[0x19]
        b = set_bits(b, 0x80, 7, 1 if c.bandwidth == 25.0 else 0)
        b = set_bits(b, 0x40, 6, int(c.auto_scan))
        b = set_bits(b, 0x3F, 0, c.scan_list)
        rec[0x19] = b
        b = rec[0x1A]
        b = set_bits(b, 0x80, 7, int(c.forbid_talkaround))
        b = set_bits(b, 0x70, 4, c.tx_admit)
        b = set_bits(b, 0x04, 2, int(c.aprs_rx))
        b = set_bits(b, 0x03, 0, c.vfo_offset_dir)
        rec[0x1A] = b
        b = rec[0x1B]
        b = set_bits(b, 0x80, 7, int(c.emerg_indicator))
        b = set_bits(b, 0x40, 6, int(c.emerg_ack))
        b = set_bits(b, 0x1F, 0, c.emerg_system)
        rec[0x1B] = b
        b = rec[0x1C]
        b = set_bits(b, 0xF0, 4, c.squelch)
        b = set_bits(b, 0x0C, 2, c.aprs_report)
        b = set_bits(b, 0x02, 1, int(c.aprs_ptt_analog))
        b = set_bits(b, 0x01, 0, int(c.aprs_ptt_digital))
        rec[0x1C] = b
        b = rec[0x1D]
        b = set_bits(b, 0x80, 7, int(c.private_confirm))
        b = set_bits(b, 0x40, 6, int(c.short_data_confirm))
        b = set_bits(b, 0x20, 5, int(c.tdma_direct))
        b = set_bits(b, 0x10, 4, c.timeslot)
        b = set_bits(b, 0x0F, 0, c.color_code)
        rec[0x1D] = b
        rec[0x1E] = c.encryption_key & 0xFF
        b = rec[0x1F]
        b = set_bits(b, 0x40, 6, int(c.encryption))
        b = set_bits(b, 0x3F, 0, c.rx_group)
        rec[0x1F] = b
        rec[0x20] = c.aprs_channel & 0xFF
        rec[0x21:0x23] = rx_tone_b
        rec[0x23:0x25] = tx_tone_b
        b = rec[0x25]
        b = set_bits(b, 0x80, 7, int(c.compander))
        b = set_bits(b, 0x40, 6, int(c.vox))
        b = set_bits(b, 0x0F, 0, c.unknown_25)
        rec[0x25] = b
        b = rec[0x26]
        b = set_bits(b, 0x80, 7, int(c.ptt_id_display))
        b = set_bits(b, 0x70, 4, c.rx_squelch_mode)
        b = set_bits(b, 0x0E, 1, c.signaling_type)
        rec[0x26] = b
        rec[0x27] = ((c.rx_signal & 0x0F) << 4) | (c.tx_signal & 0x0F)
        rec[0x28] = c.unknown_28 & 0xFF
        b = rec[0x29]
        b = set_bits(b, 0xF0, 4, c.step)
        b = set_bits(b, 0x0C, 2, c.ptt_id)
        rec[0x29] = b
        rec[0x2A] = c.unknown_2a & 0xFF
        rec[0x2B] = c.radio_id & 0xFF
        rec[0x2C:0x30] = (c.vfo_offset or b"\x00\x00\x00\x00")[:4].ljust(4, b"\x00")
        page[off:off + CHANNEL_SIZE] = rec
        self._set_tx_contact(n, c.tx_contact, c.digital)

    def set_channel(self, channel: Channel) -> None:
        n = channel.number
        count = self.channel_count
        if n > count + 1:
            raise ValueError("Channels must be created in order")
        if n == count + 1:
            # initialize gap / make sure the page exists
            self._set_channel_count(n)
        self._write_channel(channel)

    def add_channel(self, template: Channel | None = None) -> Channel:
        n = self.channel_count + 1
        if n > MAX_CHANNELS:
            raise ValueError("Maximum 4000 channels")
        if template is not None:
            c = copy.deepcopy(template)
            c.number = n
            c.name = f"NEW-{n}"
        else:
            c = Channel(number=n, name=f"NEW-{n}", rx_hz=146_520_000, tx_hz=146_520_000,
                        mode=0, power=2, bandwidth=12.5)
        # make sure the target record is clear
        tag, off = self.channel_location(n)
        if tag not in self.pages:
            self.pages[tag] = _all_ff(tag)
        else:
            self.pages[tag][PAGE - 1] = tag
        self._set_channel_count(n)
        self._write_channel(c)
        return c

    def delete_channel(self, n: int) -> None:
        count = self.channel_count
        if not 1 <= n <= count:
            raise ValueError("Channel not present")
        zones = self.zones()
        scan_lists = self.scan_lists()
        # shift channel records
        for i in range(n, count):
            src = bytearray(self._raw_channel_record(i + 1))
            dst_page, dst_off = self._channel_page(i, create=True)
            assert dst_page is not None
            dst_page[dst_off:dst_off + CHANNEL_SIZE] = src
        # shift per-channel TX contact selectors
        for i in range(n, count):
            slot = self._get_tx_contact(i + 1)
            digital = self.get_channel(i + 1).digital if i + 1 <= count else False
            self._set_tx_contact(i, slot, digital)
        self._set_tx_contact(count, 0, False)
        # clear last record
        page, off = self._channel_page(count)
        if page is not None:
            page[off:off + CHANNEL_SIZE] = b"\xff" * CHANNEL_SIZE
        self._set_channel_count(count - 1)

        def rebase(members: list[int]) -> list[int]:
            return [x - 1 if x > n else x for x in members if x != n]

        for z in zones:
            z.members = rebase(z.members)
            self.set_zone(z)
        for sl in scan_lists:
            sl.members = rebase(sl.members)
            self.set_scan_list(sl)
            # shift designed/priority channel selectors +0x0F,+0x11,+0x13
        # scan list internal selectors
        if p.TAG_SCAN_LISTS in self.pages:
            page = self.pages[p.TAG_SCAN_LISTS]
            for i in range(1, min(page[0], MAX_SCANS) + 1):
                base = 1 + (i - 1) * SCAN_SIZE
                for rel in (0x0F, 0x11, 0x13):
                    v = u16(page, base + rel)
                    if 0 < v <= count and v != 0xFFFF:
                        nv = 0 if v == n else (v - 1 if v > n else v)
                        put_u16(page, base + rel, nv)
            page[PAGE - 1] = p.TAG_SCAN_LISTS

    def _raw_channel_record(self, n: int) -> bytes:
        page, off = self._channel_page(n)
        if page is None:
            return b"\xff" * CHANNEL_SIZE
        return bytes(page[off:off + CHANNEL_SIZE])

    def channels(self) -> list[Channel]:
        out = []
        for n in range(1, self.channel_count + 1):
            try:
                out.append(self.get_channel(n))
            except ValueError:
                c = Channel(number=n)
                c.name = f"(unreadable channel {n})"
                out.append(c)
        return out

    # -- zones -------------------------------------------------------------

    @staticmethod
    def zone_location(z: int) -> tuple[int, int]:
        if not 1 <= z <= MAX_ZONES:
            raise ValueError(f"zone number {z} out of range")
        bank = p.TAG_ZONE_FIRST + (z - 1) // ZONES_PER_PAGE
        idx = (z - 1) % ZONES_PER_PAGE
        off = (0x10 if bank == p.TAG_ZONE_FIRST else 0) + idx * ZONE_SIZE
        return bank, off

    @property
    def zone_count(self) -> int:
        if p.TAG_ZONE_FIRST not in self.pages:
            return 0
        count = self.pages[p.TAG_ZONE_FIRST][0]
        return count if count <= MAX_ZONES else 0

    def _set_zone_count(self, count: int) -> None:
        page = self.ensure_page(p.TAG_ZONE_FIRST, fill=0xFF)
        if page[0] == 0xFF or page[:16] == b"\xff" * 16:
            page[0:16] = bytes(16)
        page[0] = count
        page[PAGE - 1] = p.TAG_ZONE_FIRST

    def get_zone(self, z: int) -> Zone:
        tag, off = self.zone_location(z)
        if tag not in self.pages:
            raise KeyError(f"zone {z} not present")
        page = self.pages[tag]
        zone = Zone(number=z)
        zone.name = text(page[off:off + 16])
        cnt = min(page[off + 16], ZONE_MEMBERS_MAX)
        members = []
        for i in range(cnt):
            v = u16(page, off + 17 + 2 * i)
            if 1 <= v <= MAX_CHANNELS:
                members.append(v)
        zone.members = members
        return zone

    def set_zone(self, zone: Zone) -> None:
        z = zone.number
        if not 1 <= z <= MAX_ZONES:
            raise ValueError("Zone number out of range")
        if len(zone.name) > 16:
            raise ValueError("Zone name maximum 16 characters")
        name_bytes(zone.name, 16)
        if len(zone.members) > ZONE_MEMBERS_MAX:
            raise ValueError(f"Maximum {ZONE_MEMBERS_MAX} channels per zone")
        seen = set()
        count = self.channel_count
        for m in zone.members:
            if not 1 <= m <= count:
                raise ValueError(f"Zone references missing channel {m}")
            if m in seen:
                raise ValueError(f"Duplicate channel {m} in zone")
            seen.add(m)
        tag, off = self.zone_location(z)
        page = self.ensure_page(tag, fill=0x00 if tag == p.TAG_ZONE_FIRST else 0xFF)
        page[PAGE - 1] = tag
        page[off:off + 16] = name_bytes(zone.name, 16)
        page[off + 16] = len(zone.members)
        for i in range(ZONE_MEMBERS_MAX):
            put_u16(page, off + 17 + 2 * i, zone.members[i] if i < len(zone.members) else 0)

    def zones(self) -> list[Zone]:
        out = []
        for z in range(1, self.zone_count + 1):
            try:
                out.append(self.get_zone(z))
            except (KeyError, ValueError):
                out.append(Zone(number=z, name="", members=[]))
        return out

    def add_zone(self, name: str | None = None) -> Zone:
        z = self.zone_count + 1
        if z > MAX_ZONES:
            raise ValueError("Maximum 250 zones")
        tag, _ = self.zone_location(z)
        if tag != p.TAG_ZONE_FIRST and tag not in self.pages:
            self.pages[tag] = _all_ff(tag)
        zone = Zone(number=z, name=name or f"Zone {z}", members=[])
        self._set_zone_count(z)
        self.set_zone(zone)
        return zone

    def delete_zone(self, z: int) -> None:
        total = self.zone_count
        if not 1 <= z <= total:
            raise ValueError("Zone not present")
        # move raw records
        for i in range(z, total):
            tag_s, off_s = self.zone_location(i + 1)
            rec = bytes(self.pages[tag_s][off_s:off_s + ZONE_SIZE])
            tag_d, off_d = self.zone_location(i)
            page_d = self.ensure_page(tag_d, fill=0xFF if tag_d != p.TAG_ZONE_FIRST else 0x00)
            page_d[off_d:off_d + ZONE_SIZE] = rec
        tag_l, off_l = self.zone_location(total)
        if tag_l in self.pages:
            self.pages[tag_l][off_l:off_l + ZONE_SIZE] = b"\xff" * ZONE_SIZE
        self.pages[p.TAG_ZONE_FIRST][0] = total - 1
        # adjust zone header display pointers where they point past the end
        hdr = self.pages[p.TAG_ZONE_FIRST]
        for zi, pi in ((5, 1), (7, 3)):
            old_zone = hdr[zi]
            if old_zone == z:
                hdr[zi] = min(z, total - 1) if total > 1 else 1
                hdr[pi] = 1
            elif old_zone > z and old_zone <= total:
                hdr[zi] = old_zone - 1

    # -- scan lists --------------------------------------------------------

    @staticmethod
    def scan_location(n: int) -> tuple[int, int]:
        if not 1 <= n <= MAX_SCANS:
            raise ValueError("scan list number out of range")
        return p.TAG_SCAN_LISTS, 1 + (n - 1) * SCAN_SIZE

    @property
    def scan_count(self) -> int:
        if p.TAG_SCAN_LISTS not in self.pages:
            return 0
        count = self.pages[p.TAG_SCAN_LISTS][0]
        return count if count <= MAX_SCANS else 0

    def get_scan_list(self, n: int) -> ScanList:
        tag, off = self.scan_location(n)
        if tag not in self.pages:
            raise KeyError("no scan page")
        page = self.pages[tag]
        rec = page[off:off + SCAN_SIZE]
        sl = ScanList(number=n, name=text(rec[0:11]))
        k = min(rec[0x0B], SCAN_MEMBERS_MAX)
        members = []
        for i in range(k):
            v = u16(rec, 0x18 + 2 * i)
            if 1 <= v <= MAX_CHANNELS:
                members.append(v)
        sl.members = members
        opts = bytes(rec[0x0C:0x18])
        if len(opts) != 12:
            opts = bytes(12)
        sl.opts = opts
        return sl

    def scan_lists(self) -> list[ScanList]:
        out = []
        for n in range(1, self.scan_count + 1):
            try:
                out.append(self.get_scan_list(n))
            except (KeyError, ValueError):
                out.append(ScanList(number=n, name="", members=[], opts=SCAN_DEFAULT_OPTS))
        return out

    def set_scan_list(self, sl: ScanList) -> None:
        n = sl.number
        if not 1 <= n <= MAX_SCANS:
            raise ValueError("Scan list number out of range")
        if len(sl.name) > 11:
            raise ValueError("Scan list name maximum 11 characters")
        name_bytes(sl.name, 11)
        count = self.channel_count
        if len(sl.members) > SCAN_MEMBERS_MAX:
            raise ValueError(f"Maximum {SCAN_MEMBERS_MAX} channels per scan list")
        seen = set()
        for m in sl.members:
            if not 1 <= m <= count:
                raise ValueError(f"Scan list references missing channel {m}")
            if m in seen:
                raise ValueError(f"Duplicate channel {m} in scan list")
            seen.add(m)
        tag, off = self.scan_location(n)
        page = self.ensure_page(tag, fill=0x00)
        page[PAGE - 1] = tag
        opts = bytearray((sl.opts or SCAN_DEFAULT_OPTS)[:12].ljust(12, b"\x00"))
        # designed channel (opts[3:5]) must be one of the members
        designed = opts[3] | opts[4] << 8
        if sl.members and designed not in sl.members:
            opts[3] = sl.members[0] & 0xFF
            opts[4] = sl.members[0] >> 8
        rec = bytearray(SCAN_SIZE)
        rec[0:11] = name_bytes(sl.name, 11)
        rec[0x0B] = len(sl.members)
        rec[0x0C:0x18] = opts
        for i in range(SCAN_MEMBERS_MAX):
            put_u16(rec, 0x18 + 2 * i, sl.members[i] if i < len(sl.members) else 0)
        page[off:off + SCAN_SIZE] = rec

    def add_scan_list(self, name: str | None = None) -> ScanList:
        n = self.scan_count + 1
        if n > MAX_SCANS:
            raise ValueError("Maximum 32 scan lists")
        existing = self.scan_lists()
        opts = existing[0].opts if existing else SCAN_DEFAULT_OPTS
        page = self.ensure_page(p.TAG_SCAN_LISTS, fill=0x00)
        page[PAGE - 1] = p.TAG_SCAN_LISTS
        sl = ScanList(number=n, name=name or f"Scan List {n}", members=[], opts=opts)
        self.set_scan_list(sl)
        page[0] = n
        return sl

    def delete_scan_list(self, n: int) -> None:
        total = self.scan_count
        if not 1 <= n <= total:
            raise ValueError("Scan list not present")
        page = self.pages[p.TAG_SCAN_LISTS]
        for i in range(n, total):
            _, off_s = self.scan_location(i + 1)
            _, off_d = self.scan_location(i)
            page[off_d:off_d + SCAN_SIZE] = page[off_s:off_s + SCAN_SIZE]
        _, off_l = self.scan_location(total)
        page[off_l:off_l + SCAN_SIZE] = bytes(SCAN_SIZE)
        page[0] = total - 1
        # remap channel scan list references
        for ch in range(1, self.channel_count + 1):
            c = self.get_channel(ch)
            old = c.scan_list
            if old >= n:
                c.scan_list = 0 if old == n else old - 1
                # write only the scan-list bits
                ptag, poff = self.channel_location(ch)
                pg = self.pages[ptag]
                pg[poff + 0x19] = (pg[poff + 0x19] & 0xC0) | (c.scan_list & 0x3F)

    # -- talk groups / digital contacts -----------------------------------

    @staticmethod
    def talkgroup_location(slot: int) -> tuple[int, int]:
        if not 1 <= slot <= MAX_TALK_GROUPS:
            raise ValueError("talk group slot out of range")
        tag = p.TAG_TALK_GROUP_FIRST + (slot - 1) // TALK_GROUPS_PER_PAGE
        off = TALK_GROUP_REC * ((slot - 1) % TALK_GROUPS_PER_PAGE)
        return tag, off

    def _contact_index_page(self, *, create: bool = False) -> bytearray | None:
        if p.TAG_CONTACT_INDEX not in self.pages:
            if not create:
                return None
            page = bytearray(b"\xff" * PAGE)
            page[PAGE - 1] = p.TAG_CONTACT_INDEX
            self.pages[p.TAG_CONTACT_INDEX] = page
        return self.pages[p.TAG_CONTACT_INDEX]

    def talkgroups(self) -> dict[int, TalkGroup]:
        """Used talk group slots {slot: TalkGroup} from the index bitmap."""
        index = self._contact_index_page()
        if index is None:
            return {}
        bitmap = index[0x10:0x74]
        if len(bitmap) < 100 or (bitmap == b"\xff" * 100 and index[0:2] == b"\xff\xff"):
            return {}
        used = []
        for k in range(1, MAX_TALK_GROUPS + 1):
            if not (bitmap[(k - 1) // 8] >> ((k - 1) % 8) & 1):
                used.append(k)
        out: dict[int, TalkGroup] = {}
        for slot in used:
            tag, off = self.talkgroup_location(slot)
            if tag not in self.pages:
                continue
            rec = self.pages[tag][off:off + TALK_GROUP_REC]
            if len(rec) < TALK_GROUP_REC:
                continue
            name = text(rec[2:18])
            if not name:
                continue
            out[slot] = TalkGroup(slot=slot, name=name, dmr_id=u24(rec, 0x13),
                                  call_type=rec[0x16])
        return out

    def _write_talkgroup_record(self, tg: TalkGroup) -> None:
        tag, off = self.talkgroup_location(tg.slot)
        page = self.ensure_page(tag, fill=0x00 if tag == p.TAG_TALK_GROUP_FIRST else 0xFF)
        page[PAGE - 1] = tag
        rec = bytearray(page[off:off + TALK_GROUP_REC])
        if rec in (b"\xff" * TALK_GROUP_REC, b"\x00" * TALK_GROUP_REC):
            rec = bytearray(b"\x00" * TALK_GROUP_REC)
            rec[0:2] = b"\xff\xff" if tag != p.TAG_TALK_GROUP_FIRST else b"\x00\x00"
        rec[2:18] = name_bytes(tg.name, 16)
        rec[18] = 0x00
        put_u24(rec, 0x13, tg.dmr_id)
        rec[0x16] = tg.call_type
        if rec[0x17] in (0x00, 0xFF):
            rec[0x17] = 0x00
        page[off:off + TALK_GROUP_REC] = rec

    def _clear_talkgroup_record(self, slot: int) -> None:
        tag, off = self.talkgroup_location(slot)
        if tag in self.pages:
            self.pages[tag][off:off + TALK_GROUP_REC] = b"\x00" * TALK_GROUP_REC

    def rebuild_contact_index(self) -> None:
        tgs = self.talkgroups()
        index = self._contact_index_page(create=True)
        assert index is not None
        index[PAGE - 1] = p.TAG_CONTACT_INDEX
        items = list(tgs.values())
        put_u16(index, 0, len(items))
        put_u16(index, 2, sum(1 for t in items if t.call_type == 4))
        index[4] = sum(1 for t in items if t.call_type == 5)
        bitmap = bytearray(b"\xff" * 100)
        for t in items:
            bitmap[(t.slot - 1) // 8] &= ~(1 << ((t.slot - 1) % 8)) & 0xFF
        index[0x10:0x74] = bitmap
        index[0x100:PAGE - 1] = b"\xff" * (PAGE - 1 - 0x100)

        def entry(t: TalkGroup) -> bytes:
            code = (t.call_type & 0xF) << 4
            return bytes([t.slot & 0xFF, ((t.slot >> 8) & 0xF) | code])

        by_name = sorted(items, key=lambda t: (t.name.encode("latin-1"), t.slot))
        for i, t in enumerate(by_name[:800]):
            if 0x100 + 2 * i + 2 <= 0x740:
                index[0x100 + 2 * i:0x102 + 2 * i] = entry(t)
        by_id = sorted(items, key=lambda t: (t.dmr_id, t.slot))
        for i, t in enumerate(by_id[:736]):
            index[0x740 + 2 * i:0x742 + 2 * i] = entry(t)

    def set_talkgroup(self, tg: TalkGroup) -> None:
        if not 1 <= tg.slot <= MAX_TALK_GROUPS:
            raise ValueError("Talk group slot out of range")
        if not tg.name or len(tg.name) > 16:
            raise ValueError("Talk group name must be 1-16 printable ASCII characters")
        name_bytes(tg.name, 16)
        if tg.call_type not in (3, 4, 5):
            raise ValueError("Call type must be Private, Group or All Call")
        if tg.call_type == 5:
            if not (0 <= tg.dmr_id <= ALL_CALL_ID):
                raise ValueError("Invalid All Call ID")
        elif not 1 <= tg.dmr_id <= DMR_ID_MAX:
            raise ValueError("DMR ID must be 1..16776415")
        others = self.talkgroups()
        for slot, other in others.items():
            if slot != tg.slot and other.dmr_id == tg.dmr_id:
                raise ValueError(f"DMR ID {tg.dmr_id} is already used by slot {slot}")
        self._write_talkgroup_record(tg)
        # mark the slot as used in the index bitmap before rebuilding it
        index = self._contact_index_page(create=True)
        assert index is not None
        bit = 1 << ((tg.slot - 1) % 8)
        byte = (tg.slot - 1) // 8
        index[0x10 + byte] &= ~bit & 0xFF
        self.rebuild_contact_index()

    def add_talkgroup(self, name: str = "New Contact", dmr_id: int = 1, call_type: int = 4) -> TalkGroup:
        used = set(self.talkgroups())
        slot = next((k for k in range(1, MAX_TALK_GROUPS + 1) if k not in used), None)
        if slot is None:
            raise ValueError("No free talk group slot")
        tg = TalkGroup(slot=slot, name=name, dmr_id=dmr_id, call_type=call_type)
        self.set_talkgroup(tg)
        return tg

    def delete_talkgroup(self, slot: int) -> None:
        tgs = self.talkgroups()
        if slot not in tgs:
            raise ValueError("Talk group slot not present")
        index = self._contact_index_page(create=True)
        assert index is not None
        bitmap = index[0x10:0x74]
        bitmap[(slot - 1) // 8] |= 1 << ((slot - 1) % 8)
        index[0x10:0x74] = bitmap
        self._clear_talkgroup_record(slot)
        # channel TX contact references to that slot become None
        for n in range(1, self.channel_count + 1):
            tag, off = self.tx_contact_location(n)
            if tag in self.pages:
                page = self.pages[tag]
                value = ((page[off] >> 4) << 8) | page[off + 1]
                if value == slot:
                    page[off] = (page[off] & 0x0F) | 0
                    page[off + 1] = 0
        self.rebuild_contact_index()

    # -- RX groups ---------------------------------------------------------

    def _rx_page(self, *, create: bool = False) -> bytearray | None:
        if p.TAG_RX_GROUPS not in self.pages:
            if not create:
                return None
            page = bytearray(b"\xff" * PAGE)
            page[0:4] = b"\x00\x00\x00\x00"
            page[PAGE - 1] = p.TAG_RX_GROUPS
            self.pages[p.TAG_RX_GROUPS] = page
        return self.pages[p.TAG_RX_GROUPS]

    @staticmethod
    def rxgroup_location(slot: int) -> int:
        return 0x11 + (slot - 1) * RX_GROUP_REC

    def rxgroups(self) -> dict[int, RxGroup]:
        page = self._rx_page()
        if page is None:
            return {}
        mask = page[0] | page[1] << 8 | page[2] << 16 | page[3] << 24
        if mask in (0, 0xFFFFFFFF):
            return {}
        out = {}
        for slot in range(1, MAX_RX_GROUPS + 1):
            if not (mask >> (slot - 1)) & 1:
                continue
            off = self.rxgroup_location(slot)
            rec = page[off:off + RX_GROUP_REC]
            if len(rec) < RX_GROUP_REC:
                continue
            rg = RxGroup(slot=slot, name=text(rec[:RX_GROUP_NAME]))
            members = []
            for i in range(RX_GROUP_MEMBERS):
                v = u24(rec, RX_GROUP_NAME + 3 * i)
                if 0 < v <= ALL_CALL_ID:
                    members.append(v)
            rg.members = members
            out[slot] = rg
        return out

    def _set_rxgroup_mask(self, slots) -> None:
        page = self._rx_page(create=True)
        assert page is not None
        mask = 0
        for s in slots:
            mask |= 1 << (s - 1)
        page[0] = mask & 0xFF
        page[1] = (mask >> 8) & 0xFF
        page[2] = (mask >> 16) & 0xFF
        page[3] = (mask >> 24) & 0xFF

    def set_rxgroup(self, rg: RxGroup) -> None:
        if not 1 <= rg.slot <= MAX_RX_GROUPS:
            raise ValueError("RX group slot out of range")
        if len(rg.name) > 11:
            raise ValueError("RX group name maximum 11 characters")
        name_bytes(rg.name, RX_GROUP_NAME)
        if len(rg.members) > RX_GROUP_MEMBERS:
            raise ValueError("Maximum 32 members per RX group")
        for m in rg.members:
            if not 1 <= m <= ALL_CALL_ID:
                raise ValueError(f"Invalid DMR ID {m} in RX group")
        page = self._rx_page(create=True)
        assert page is not None
        off = self.rxgroup_location(rg.slot)
        rec = bytearray(RX_GROUP_REC)
        rec[0:RX_GROUP_NAME] = name_bytes(rg.name, RX_GROUP_NAME)
        for i in range(RX_GROUP_MEMBERS):
            put_u24(rec, RX_GROUP_NAME + 3 * i, rg.members[i] if i < len(rg.members) else 0)
        page[off:off + RX_GROUP_REC] = rec
        slots = set(self.rxgroups())
        slots.add(rg.slot)
        self._set_rxgroup_mask(slots)

    def add_rxgroup(self, name: str = "New Group", members=None) -> RxGroup:
        used = set(self.rxgroups())
        slot = next((s for s in range(1, MAX_RX_GROUPS + 1) if s not in used), None)
        if slot is None:
            raise ValueError("Maximum 32 RX groups")
        rg = RxGroup(slot=slot, name=name or f"RX-{slot}", members=list(members or []))
        self.set_rxgroup(rg)
        return rg

    def delete_rxgroup(self, slot: int) -> None:
        groups = self.rxgroups()
        if slot not in groups:
            raise ValueError("RX group not present")
        page = self._rx_page(create=True)
        assert page is not None
        off = self.rxgroup_location(slot)
        page[off:off + RX_GROUP_REC] = b"\xff" * RX_GROUP_REC
        slots = set(groups) - {slot}
        self._set_rxgroup_mask(slots)
        # clear channel references to this group (slots are not renumbered)
        for n in range(1, self.channel_count + 1):
            tag, poff = self.channel_location(n)
            pg = self.pages.get(tag)
            if pg is None:
                continue
            if (pg[poff + 0x1F] & 0x3F) == slot:
                pg[poff + 0x1F] &= 0xC0

    # -- radio IDs ---------------------------------------------------------

    def radio_ids(self) -> list[RadioId]:
        if p.TAG_RADIO_IDS not in self.pages:
            return []
        page = self.pages[p.TAG_RADIO_IDS]
        count = min(page[0], MAX_RADIO_IDS)
        out = []
        for i in range(1, count + 1):
            off = 16 * i
            if off + 16 > PAGE:
                break
            dmr_id = u24(page, off)
            name = text(page[off + 3:off + 3 + RADIO_ID_NAME])
            out.append(RadioId(index=i, dmr_id=dmr_id, name=name))
        return out

    def set_radio_ids(self, entries: list[RadioId]) -> None:
        if len(entries) > MAX_RADIO_IDS:
            raise ValueError("Maximum 250 radio IDs")
        page = self.ensure_page(p.TAG_RADIO_IDS, fill=0x00)
        page[PAGE - 1] = p.TAG_RADIO_IDS
        page[0] = len(entries)
        page[1:16] = bytes(15)
        for i in range(1, MAX_RADIO_IDS + 1):
            off = 16 * i
            if i <= len(entries):
                e = entries[i - 1]
                if not 1 <= e.dmr_id <= DMR_ID_MAX:
                    raise ValueError(f"Radio ID {i}: DMR ID must be 1..{DMR_ID_MAX}")
                if len(e.name) > RADIO_ID_NAME:
                    raise ValueError(f"Radio ID {i}: name maximum {RADIO_ID_NAME} characters")
                rec = bytearray(16)
                put_u24(rec, 0, e.dmr_id)
                rec[3:15] = name_bytes(e.name, RADIO_ID_NAME)
                rec[15] = 0
                page[off:off + 16] = rec
            else:
                page[off:off + 16] = bytes(16)

    def delete_radio_id(self, index: int) -> None:
        ids = self.radio_ids()
        if not 1 <= index <= len(ids):
            raise ValueError("Radio ID not present")
        new_ids = [RadioId(index=i, dmr_id=e.dmr_id, name=e.name)
                   for i, e in enumerate([x for x in ids if x.index != index], 1)]
        self.set_radio_ids(new_ids)
        for n in range(1, self.channel_count + 1):
            tag, off = self.channel_location(n)
            pg = self.pages.get(tag)
            if pg is None:
                continue
            v = pg[off + 0x2B]
            if v == index:
                pg[off + 0x2B] = 0
            elif v > index:
                pg[off + 0x2B] = v - 1

    # -- settings ----------------------------------------------------------

    def get_settings(self) -> Settings:
        if p.TAG_SETTINGS not in self.pages:
            return Settings()
        page = self.pages[p.TAG_SETTINGS]
        s = Settings()
        s.power_on_screen = page[0x00]
        s.power_on_line1 = text(page[0x01:0x0F])
        s.power_on_line2 = text(page[0x0F:0x1D])
        s.allow_reset = bool(page[0x1D] & 1)
        s.auto_power_off = page[0x1E]
        s.tone_flags = page[0x20]
        s.audio_flags = page[0x21]
        s.backlight_brightness = min(page[0x30], 5)
        s.backlight_duration = page[0x31]
        s.menu_exit_time = page[0x32]
        s.display_flags = page[0x33]
        s.call_color = page[0x34] & 0x0F
        s.standby_color = page[0x35] & 0x0F
        s.tx_backlight_delay = page[0x36]
        s.rx_backlight_delay = page[0x37]
        s.ch_a_color = page[0x38] & 0x0F
        s.ch_b_color = page[0x39] & 0x0F
        s.zone_a_color = page[0x3A] & 0x0F
        s.zone_b_color = page[0x3B] & 0x0F
        s.gps_flags = page[0x40]
        s.utc_zone = page[0x41]
        s.gps_period = page[0x42]
        s.record_flags = page[0x45]
        s.call_flags = page[0x60]
        s.call_hold_time = page[0x61]
        s.active_wait = page[0x62]
        s.active_retries = page[0x63]
        s.pre_carrier = page[0x64]
        s.decode_flags = page[0x65]
        s.remote_monitor_time = page[0x66]
        s.name_flags = page[0x67]
        s.display_mode = page[0x80]
        s.dual_watch_hang = page[0x81]
        s.lock_flags = page[0x85] & 0x07
        s.lock_delay = page[0x86]
        s.key_functions = list(page[0x87:0x93])
        s.long_press_time = (page[0x93] & 0x07) + 1
        s.tot = page[0xA0]
        s.tot_prealert = page[0xA1]
        s.vox_level = page[0xA2]
        s.vox_delay = page[0xA3]
        s.power_flags = page[0xA4]
        s.tone_flags2 = page[0xA5]
        s.analog_mic = page[0xA6]
        s.digital_mic = page[0xA7]
        return s

    def set_settings(self, s: Settings, *, preserve_display_state: bool = True) -> None:
        page = self.ensure_page(p.TAG_SETTINGS, fill=0x00)
        page[PAGE - 1] = p.TAG_SETTINGS
        for line, off in ((s.power_on_line1, 0x01), (s.power_on_line2, 0x0F)):
            if len(line) > 14:
                raise ValueError("Power-on text maximum 14 characters")
            if any(not (0x20 <= ord(ch) < 0x7F) for ch in line):
                raise ValueError("Power-on text must be printable ASCII")
            page[off:off + 14] = line.encode("ascii").ljust(14, b"\x00")
        page[0x00] = s.power_on_screen & 0xFF
        page[0x1D] = (page[0x1D] & 0xFE) | int(bool(s.allow_reset))
        page[0x1E] = s.auto_power_off & 0xFF
        page[0x20] = s.tone_flags & 0xFF
        page[0x21] = s.audio_flags & 0xFF
        page[0x30] = max(0, min(5, s.backlight_brightness))
        page[0x31] = s.backlight_duration & 0xFF
        page[0x32] = s.menu_exit_time & 0xFF
        page[0x33] = s.display_flags & 0xFF
        page[0x34] = (page[0x34] & 0xF0) | (s.call_color & 0x0F)
        page[0x35] = (page[0x35] & 0xF0) | (s.standby_color & 0x0F)
        page[0x36] = s.tx_backlight_delay & 0xFF
        page[0x37] = s.rx_backlight_delay & 0xFF
        page[0x38] = (page[0x38] & 0xF0) | (s.ch_a_color & 0x0F)
        page[0x39] = (page[0x39] & 0xF0) | (s.ch_b_color & 0x0F)
        page[0x3A] = (page[0x3A] & 0xF0) | (s.zone_a_color & 0x0F)
        page[0x3B] = (page[0x3B] & 0xF0) | (s.zone_b_color & 0x0F)
        page[0x40] = s.gps_flags & 0xFF
        page[0x41] = s.utc_zone & 0xFF
        page[0x42] = s.gps_period & 0xFF
        page[0x45] = s.record_flags & 0xFF
        page[0x60] = s.call_flags & 0xFF
        page[0x61] = s.call_hold_time & 0xFF
        page[0x62] = s.active_wait & 0xFF
        page[0x63] = s.active_retries & 0xFF
        page[0x64] = s.pre_carrier & 0xFF
        page[0x65] = s.decode_flags & 0xFF
        page[0x66] = s.remote_monitor_time & 0xFF
        page[0x67] = s.name_flags & 0xFF
        if preserve_display_state:
            page[0x80] = (page[0x80] & 0x3E) | (s.display_mode & ~0x3E & 0xFF)
        else:
            page[0x80] = s.display_mode & 0xFF
        page[0x81] = s.dual_watch_hang & 0xFF
        page[0x85] = (page[0x85] & 0xF8) | (s.lock_flags & 0x07)
        page[0x86] = max(5, min(60, s.lock_delay))
        if len(s.key_functions) != 12:
            raise ValueError("key_functions needs 12 entries")
        for i, v in enumerate(s.key_functions):
            if not 0 <= v <= 42:
                raise ValueError("Unsupported key function")
            page[0x87 + i] = v
        page[0x93] = (page[0x93] & 0xF8) | (max(1, min(5, s.long_press_time)) - 1)
        page[0xA0] = s.tot & 0xFF
        page[0xA1] = s.tot_prealert & 0xFF
        page[0xA2] = s.vox_level & 0xFF
        page[0xA3] = s.vox_delay & 0xFF
        page[0xA4] = s.power_flags & 0xFF
        page[0xA5] = s.tone_flags2 & 0xFF
        page[0xA6] = s.analog_mic & 0xFF
        page[0xA7] = s.digital_mic & 0xFF

    # -- encryption keys ---------------------------------------------------

    @staticmethod
    def encryption_key_location(index: int) -> tuple[int, int]:
        if not 1 <= index <= ENCRYPTION_KEY_COUNT:
            raise ValueError("Encryption key slot must be 1..32")
        off = ENCRYPTION_KEY_BANK_OFFSET + (index - 1) * ENCRYPTION_KEY_SIZE
        return p.TAG_EXTENDED_SETTINGS, off

    def _ensure_extended_settings_page(self) -> bytearray:
        if p.TAG_EXTENDED_SETTINGS not in self.pages:
            # Start from the vendor template's Extended Settings page so
            # emergency/lone-worker defaults stay intact.
            from .template import base_template

            raw = base_template()[0x0D * PAGE:(0x0E) * PAGE]
            page = bytearray(raw)
            page[PAGE - 1] = p.TAG_EXTENDED_SETTINGS
            self.pages[p.TAG_EXTENDED_SETTINGS] = page
        return self.pages[p.TAG_EXTENDED_SETTINGS]

    def encryption_key(self, index: int) -> EncryptionKey:
        tag, off = self.encryption_key_location(index)
        page = self.pages.get(tag)
        if page is None:
            return EncryptionKey(index=index)
        rec = page[off:off + ENCRYPTION_KEY_SIZE]
        key_type = rec[11]
        if key_type == 0xFF:
            # Erased/unused slot: the radio may leave this entry all 0xFF.
            return EncryptionKey(index=index)
        raw = bytes(rec[ENCRYPTION_KEY_DATA_OFFSET:
                         ENCRYPTION_KEY_DATA_OFFSET + ENCRYPTION_KEY_DATA_SIZE])
        if key_type in ENCRYPTION_KEY_LENGTHS:
            material = raw[:ENCRYPTION_KEY_LENGTHS[key_type]]
        else:
            material = raw
        return EncryptionKey(
            index=index,
            key_id=rec[0],
            name=text(rec[1:1 + ENCRYPTION_KEY_NAME]),
            type=key_type,
            key=material,
        )

    def encryption_keys(self) -> list[EncryptionKey]:
        return [self.encryption_key(i) for i in range(1, ENCRYPTION_KEY_COUNT + 1)]

    def set_encryption_key(self, key: EncryptionKey) -> None:
        index = int(key.index)
        if not 1 <= index <= ENCRYPTION_KEY_COUNT:
            raise ValueError("Encryption key slot must be 1..32")
        key_type = int(key.type)
        if key_type not in ENCRYPTION_KEY_LENGTHS:
            raise ValueError(f"Unsupported encryption key type {key.type}")
        key_id = int(key.key_id)
        if not 0 <= key_id <= 255:
            raise ValueError("Encryption key ID must be 0..255")
        name_field = name_bytes(key.name or "", ENCRYPTION_KEY_NAME)
        if key_type == 0:
            material = b""
        else:
            if not (key.name or "").strip():
                raise ValueError("Encryption key name is required")
            if not 1 <= key_id <= 255:
                raise ValueError("Encryption key ID must be 1..255")
            material = bytes(key.key)
            expected = ENCRYPTION_KEY_LENGTHS[key_type]
            if len(material) != expected:
                raise ValueError(
                    f"{key.name} requires exactly {expected} byte(s) of key material"
                )
        page = self._ensure_extended_settings_page()
        tag, off = self.encryption_key_location(index)
        rec = bytearray(ENCRYPTION_KEY_SIZE)
        rec[0] = key_id
        rec[1:1 + ENCRYPTION_KEY_NAME] = name_field
        rec[11] = key_type
        rec[ENCRYPTION_KEY_DATA_OFFSET:
            ENCRYPTION_KEY_DATA_OFFSET + len(material)] = material
        page[off:off + ENCRYPTION_KEY_SIZE] = rec

    def clear_encryption_key(self, index: int) -> None:
        tag, off = self.encryption_key_location(index)
        page = self.pages.get(tag)
        if page is None:
            return
        page[off:off + ENCRYPTION_KEY_SIZE] = b"\x00" * ENCRYPTION_KEY_SIZE

    # -- validation --------------------------------------------------------

    def validate(self) -> list[str]:
        issues: list[str] = []
        count = self.channel_count
        if count > MAX_CHANNELS:
            issues.append(f"Suspicious channel count {count}")
        for n in range(1, count + 1):
            try:
                c = self.get_channel(n)
            except Exception as exc:
                issues.append(f"Channel {n}: {exc}")
                continue
            if not c.name:
                issues.append(f"Channel {n} has no name")
            if c.rx_hz is None:
                issues.append(f"Channel {n}: missing RX frequency")
            if c.scan_list > self.scan_count:
                issues.append(f"Channel {n}: references missing scan list {c.scan_list}")
            if c.rx_group and c.rx_group not in self.rxgroups():
                issues.append(f"Channel {n}: references missing RX group {c.rx_group}")
            if c.digital and c.tx_contact and c.tx_contact not in self.talkgroups():
                issues.append(f"Channel {n}: references missing TX contact {c.tx_contact}")
            if c.radio_id and c.radio_id > len(self.radio_ids()):
                issues.append(f"Channel {n}: references missing radio ID {c.radio_id}")
            if not 0 <= c.encryption_key <= ENCRYPTION_KEY_COUNT:
                issues.append(f"Channel {n}: invalid encryption key index {c.encryption_key}")
        for z in self.zones():
            if not z.name:
                issues.append(f"Zone {z.number} has no name")
            for m in z.members:
                if not 1 <= m <= count:
                    issues.append(f"Zone {z.number} references missing channel {m}")
        for sl in self.scan_lists():
            if not sl.name:
                issues.append(f"Scan list {sl.number} has no name")
            for m in sl.members:
                if not 1 <= m <= count:
                    issues.append(f"Scan list {sl.number} references missing channel {m}")
        for slot in self.talkgroups():
            if slot in self.talkgroups():
                pass
        for t in self.talkgroups().values():
            if not t.name:
                issues.append(f"Talk group {t.slot} has no name")
            if t.call_type not in (3, 4, 5):
                issues.append(f"Talk group {t.slot} has invalid call type {t.call_type}")
        for key in self.encryption_keys():
            if key.type == 0:
                continue
            if key.type not in ENCRYPTION_KEY_LENGTHS:
                issues.append(f"Encryption key {key.index} has invalid type {key.type}")
                continue
            if not key.name:
                issues.append(f"Encryption key {key.index} has no name")
            if not 1 <= key.key_id <= 255:
                issues.append(f"Encryption key {key.index} has invalid key ID {key.key_id}")
            expected = ENCRYPTION_KEY_LENGTHS[key.type]
            if len(key.key) != expected:
                issues.append(
                    f"Encryption key {key.index} has {len(key.key)} byte(s) of material "
                    f"(expected {expected})"
                )
        return issues
