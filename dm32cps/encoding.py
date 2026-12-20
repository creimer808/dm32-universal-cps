"""Field encodings shared by the codeplug codec (frequency, tone, text)."""

from __future__ import annotations

import re
import secrets

from . import protocol as p

CTCSS_TENTHS = [
    670, 693, 719, 744, 770, 797, 825, 854, 885, 915, 948, 974, 1000, 1035,
    1072, 1109, 1148, 1188, 1230, 1273, 1318, 1365, 1413, 1462, 1514, 1567,
    1598, 1622, 1655, 1679, 1713, 1738, 1773, 1799, 1835, 1862, 1899, 1928,
    1966, 1995, 2035, 2065, 2107, 2181, 2257, 2291, 2336, 2418, 2503, 2541,
]
CTCSS_SET = set(CTCSS_TENTHS)

DCS_CODES = (
    "023 025 026 031 032 036 043 047 051 053 054 065 071 072 073 074 114 115 "
    "116 122 125 131 132 134 143 145 152 155 156 162 165 172 174 205 212 223 "
    "225 226 243 244 245 246 251 252 255 261 263 265 266 271 274 306 311 315 "
    "325 331 332 343 346 351 356 364 365 371 411 412 413 423 431 432 445 446 "
    "452 454 455 462 464 465 466 503 506 516 523 526 532 546 565 606 612 624 "
    "627 631 632 654 662 664 703 712 723 731 732 734 743 754"
).split()
DCS_SET = set(DCS_CODES)

POWER_LEVELS = ["Low", "Middle", "High"]
CHANNEL_MODES = ["Analog", "Digital", "Fixed Analog", "Fixed Digital"]
STEPS = ["2.5K", "5K", "6.25K", "10K", "12.5K", "25K", "50K", "100K"]
PTT_ID_MODES = ["Off", "BOT", "EOT", "Both"]
SIGNALING_TYPES = ["None", "DTMF", "Two Tone", "Five Tone", "BDC1200"]
RX_SQUELCH_MODES = [
    "Carrier/CTC", "Optional Signaling", "CTC & Optional Signaling",
    "CTC | Optional Signaling",
]
TX_ADMIT_ANALOG = ["Allow TX", "Channel Idle", "Match CTC", "Non Match CTC"]
TX_ADMIT_DIGITAL = ["Always", "Channel Idle", "Color Code Idle"]
APRS_REPORT_MODES = ["Off", "Digital"]
CALL_TYPES = ["Private Call", "Group Call", "All Call"]  # stored 3,4,5
SCAN_CTC_MODES = [
    "Not Detection CTC", "Detection CTC Non Priority",
    "Detection CTC Priority", "Detection CTC",
]
SCAN_TX_MODES = ["Current Channel", "Last Active Channel", "Designed Channel"]
KEY_FUNCTIONS = [
    "None", "Power Select", "Volt", "Talkaround", "Digital Encrypt", "Call",
    "VOX", "V/M", "Alarm", "One Touch Call 1", "One Touch Call 2",
    "One Touch Call 3", "One Touch Call 4", "One Touch Call 5", "SMS",
    "Contacts", "Zone Up", "Zone Down", "Scan", "Record Switch",
    "Previous Record", "Next Record", "FM Radio", "FM Search",
    "GPS Information", "Monitor", "Switch Main Channel", "Lone Work",
    "Keypad Lock", "Nuisance Channel Delete", "TBST Send", "APRS Send",
    "Channel Type", "Display Mode", "CTC Scan", "CTC Setting", "Silent Tone",
    "Roaming", "Sub-PTT", "Analog Scramble Switch", "One Key Scan Freq",
    "Flashlight", "Man Down Alarm",
]
POWER_ON_SCREENS = ["Power On Picture", "Custom Message", "Battery Volt"]
COLORS = ["White", "Black", "Orange", "Red", "Yellow", "Green", "Cyan", "Blue"]
AUTO_POWER_OFF = ["Off", "30 min", "60 min", "120 min", "240 min", "480 min"]
TAIL_MODES = ["None", "120 Hz", "180 Hz", "55 Hz"]
TBST_TONES = ["1000 Hz", "1450 Hz", "1750 Hz", "2100 Hz"]
POWER_SAVE = ["None", "1:1", "1:2", "1:4"]
VOX_DELAY = ["0.3", "0.5", "1.0", "1.5", "2.0", "3.0", "5.0"]  # stored = index+3
UTC_ZONES = [f"UTC {h:+d}:00" for h in range(-12, 14)]
UTC_ZONES[12] = "UTC"
GPS_MODES = ["GPS", "BDS", "GPS+BDS"]
SPEED_UNITS = ["km/h", "mph", "knots"]
DISTANCE_UNITS = ["Metric", "Imperial"]
DATE_FORMATS = ["yyyy/m/d", "d/m/yyyy"]
ENCRYPTION_KEY_TYPES = ["Off", "Custom", "ARC4", "AES128", "AES256"]
ENCRYPTION_KEY_LENGTHS = {0: 0, 1: 7, 2: 5, 3: 16, 4: 32}


def encryption_key_length(key_type: int) -> int:
    try:
        return ENCRYPTION_KEY_LENGTHS[int(key_type)]
    except (KeyError, ValueError):
        raise ValueError(f"Unsupported encryption key type {key_type}") from None


def parse_key_material(value: str, expected_len: int,
                       what: str = "Key material") -> bytes:
    """Parse hex key material (spaces/colons allowed) of an exact byte length."""
    cleaned = re.sub(r"[\s:]", "", str(value))
    if not cleaned and expected_len == 0:
        return b""
    if len(cleaned) != expected_len * 2:
        raise ValueError(
            f"{what} must be exactly {expected_len} byte(s) ({expected_len * 2} hex digits)"
        )
    if len(cleaned) % 2:
        raise ValueError(f"{what} must contain whole bytes")
    try:
        return bytes.fromhex(cleaned)
    except ValueError:
        raise ValueError(f"{what} must contain hexadecimal digits only") from None


def generate_encryption_key(key_type: int) -> bytes:
    """Generate cryptographically random key material for the given key type."""
    length = encryption_key_length(key_type)
    return secrets.token_bytes(length) if length else b""


def get_bits(value: int, mask: int, shift: int = 0) -> int:
    return (value & mask) >> shift


def set_bits(orig: int, mask: int, shift: int, value: int) -> int:
    return (orig & ~mask & 0xFF) | ((value << shift) & mask)


def text(raw: bytes) -> str:
    """Decode a fixed name field: stops at first NUL or 0xFF."""
    cut = len(raw)
    for stop in (b"\x00", b"\xff"):
        pos = raw.find(stop)
        if pos >= 0:
            cut = min(cut, pos)
    return raw[:cut].decode("latin-1", errors="replace")


def _check_printable(value: str, what: str = "Name") -> bytes:
    try:
        data = value.encode("ascii")
    except UnicodeEncodeError:
        raise ValueError(f"{what} must contain printable ASCII only") from None
    if any(b < 0x20 or b > 0x7E for b in data):
        raise ValueError(f"{what} must contain printable ASCII only")
    return data


def name_bytes(value: str, length: int) -> bytes:
    data = _check_printable(value)
    if len(data) > length:
        raise ValueError(f"Name too long (maximum {length} characters)")
    return data.ljust(length, b"\x00")


def freq_to_hz(raw: bytes) -> int | None:
    """Decode 4-byte little-endian packed BCD, 10 Hz units, to Hz."""
    if len(raw) != 4 or raw in (b"\xff\xff\xff\xff", b"\x00\x00\x00\x00"):
        return None
    value = 0
    for byte in reversed(raw):
        hi, lo = byte >> 4, byte & 0x0F
        if hi > 9 or lo > 9:
            raise ValueError(f"invalid BCD frequency {raw.hex(' ')}")
        value = value * 100 + hi * 10 + lo
    hz = value * 10
    if not 0 < hz <= 999_999_990:
        raise ValueError(f"frequency out of range {raw.hex(' ')}")
    return hz


def hz_to_freq(hz: int | None) -> bytes:
    if hz is None:
        return b"\xff\xff\xff\xff"
    if not (0 < hz <= 999_999_990):
        raise ValueError("Frequency out of range")
    tenths = int(round(hz / 10))
    if abs(tenths * 10 - hz) > 0:
        raise ValueError("Frequency resolution is 10 Hz")
    digits = f"{tenths:08d}"
    be = bytes(((int(digits[i]) << 4) | int(digits[i + 1])) for i in range(0, 8, 2))
    return be[::-1]


_MHZ_RE = re.compile(r"^\d{1,3}(?:\.\d{1,5})?$")


def parse_mhz(value: str | float) -> int:
    s = str(value).strip()
    if not _MHZ_RE.match(s):
        raise ValueError("Use a frequency such as 145.50000 (max five decimals)")
    whole, _, frac = s.partition(".")
    tenths = int(whole) * 100_000 + int((frac + "00000")[:5])
    if not 0 < tenths <= 99_999_999:
        raise ValueError("Frequency out of range (0 - 999.99999 MHz)")
    return tenths * 10


def format_mhz(hz: int | None) -> str:
    if hz is None:
        return ""
    return f"{hz / 1_000_000:.5f}"


def decode_led_tone(raw: bytes) -> str:
    """Decode 2-byte little-endian CTC/DCS word to 'None', '67.0', 'D023N'."""
    if len(raw) != 2:
        raise ValueError("tone needs 2 bytes")
    value = raw[0] | raw[1] << 8
    if value in (0x0000, 0xFFFF):
        return "None"
    if value & 0x8000:
        inverted = bool(value & 0x4000)
        code = value & 0x0FFF
        hundreds, tens, ones = (code >> 8) & 0xF, (code >> 4) & 0xF, code & 0xF
        return f"D{hundreds}{tens}{ones}{'I' if inverted else 'N'}"
    digits = f"{value:04x}"
    if any(c not in "0123456789" for c in digits):
        return "Unknown"
    return f"{int(digits, 10) / 10:.1f}"


def encode_tone(value: str) -> bytes:
    s = str(value).strip()
    if not s or s.lower() == "none":
        return b"\xff\xff"
    m = re.match(r"^D([0-7])([0-7])([0-7])([NI])$", s, re.I)
    if m:
        code = m.group(1) + m.group(2) + m.group(3)
        if code not in DCS_SET:
            raise ValueError(f"Unknown DCS code D{code}")
        inv = m.group(4).upper() == "I"
        word = 0x8000 | (0x4000 if inv else 0) | int(code, 16)
        return bytes([word & 0xFF, word >> 8])
    try:
        freq = float(s)
    except ValueError:
        raise ValueError("Tone must be None, a CTCSS frequency, or DNNN[N/I]") from None
    tenths = int(round(freq * 10))
    if abs(freq * 10 - tenths) > 1e-6 or tenths not in CTCSS_SET:
        raise ValueError(f"Unsupported CTCSS tone {s}")
    word = int(f"{tenths:04d}", 16)
    return bytes([word & 0xFF, word >> 8])


def u16(data: bytes | bytearray, off: int) -> int:
    return data[off] | data[off + 1] << 8


def put_u16(data: bytearray, off: int, value: int) -> None:
    if not 0 <= value <= 0xFFFF:
        raise ValueError("u16 out of range")
    data[off] = value & 0xFF
    data[off + 1] = (value >> 8) & 0xFF


def u24(data: bytes | bytearray, off: int) -> int:
    return data[off] | data[off + 1] << 8 | data[off + 2] << 16


def put_u24(data: bytearray, off: int, value: int) -> None:
    if not 0 <= value <= 0xFFFFFF:
        raise ValueError("u24 out of range")
    data[off] = value & 0xFF
    data[off + 1] = (value >> 8) & 0xFF
    data[off + 2] = (value >> 16) & 0xFF
