"""Serial transport and DM-32UV programming session.

Reads are repeated (two or more copies) and merged byte-by-byte, because the
protocol has no checksums and common CH340 cables flip bit 7 on received
bytes. Writes are always read back and compared.
"""

from __future__ import annotations

import collections
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import serial
from serial.tools import list_ports

from . import protocol as p

INIT_DELAY = 0.5
CLEAR_BUFFER_DELAY = 0.2
PSEARCH_READ_DELAY = 0.15
PRE_SEND_DELAY = 0.01
REPLY_TIMEOUT = 0.5
BLOCK_TIMEOUT = 5.0
REOPEN_GUARD = 2.2  # seconds the radio needs after a session ends
_last_close_time = 0.0


@dataclass
class RadioInfo:
    port: str = ""
    model: str = ""
    firmware: str | None = None
    build_date: str | None = None
    dsp_version: str | None = None
    versions: dict[int, str] = field(default_factory=dict)
    codeplug_range: tuple[int, int] | None = None
    contacts_range: tuple[int, int] | None = None
    contact_limit: int | None = None
    write_password_set: bool = False
    read_password_set: bool = False
    info_blob: str = ""
    write_protected_tags: tuple[int, ...] = ()

    def summary(self) -> str:
        parts = [f"{self.model or 'DM-32UV'} on {self.port or '?'}"]
        if self.firmware:
            parts.append(f"firmware {self.firmware}")
        if self.codeplug_range:
            parts.append(f"codeplug {self.codeplug_range[0]:#08x}-{self.codeplug_range[1]:#08x}")
        return " | ".join(parts)


# USB-UART bridge chips commonly found in Baofeng programming cables.
USB_UART_VIDS: dict[int, str] = {
    0x1A86: "WCH CH340/CH341",
    0x0403: "FTDI",
    0x10C4: "Silicon Labs CP210x",
    0x067B: "Prolific PL2303",
}

_DESCRIPTION_HINTS = (
    "ch340", "ch341", "ftdi", "ft232", "cp210", "silicon labs",
    "prolific", "pl2303", "usb-serial", "usb serial", "usb uart", "wch",
)
_WINDOWS_COM_RE = re.compile(r"^COM\d+$", re.IGNORECASE)


def _normalize_platform(platform: str | None = None) -> str:
    value = (platform if platform is not None else sys.platform).lower()
    if value.startswith("win"):
        return "win32"
    if value == "darwin" or value.startswith("mac"):
        return "darwin"
    if value.startswith("linux"):
        return "linux"
    return value


def is_preferred_usb_port(
    device: str,
    vid: int | None = None,
    description: str = "",
    platform: str | None = None,
) -> bool:
    """Return True if *device* looks like a USB programming-cable adapter."""
    plat = _normalize_platform(platform)
    dev = (device or "").strip()
    if not dev:
        return False
    desc = (description or "").lower()
    try:
        vid_int = int(vid) if vid is not None else None
    except (TypeError, ValueError):
        vid_int = None
    known_vid = vid_int in USB_UART_VIDS if vid_int is not None else False
    hint_description = any(hint in desc for hint in _DESCRIPTION_HINTS)

    if plat == "win32":
        if not _WINDOWS_COM_RE.match(dev):
            return False
        if vid_int is not None:
            return known_vid
        if desc:
            if hint_description:
                return True
            if any(x in desc for x in ("communications port", "bluetooth", "printer")):
                return False
        return True

    if plat == "darwin":
        low = dev.lower()
        if not low.startswith("/dev/cu."):
            return False
        if known_vid:
            return True
        return (
            low.startswith((
                "/dev/cu.usbserial", "/dev/cu.wchusbserial",
                "/dev/cu.slab_usbtoUART".lower(), "/dev/cu.usbmodem",
            ))
            or hint_description
        )

    if plat == "linux":
        if known_vid:
            return True
        if any(part in dev for part in ("ttyUSB", "ttyACM", "serial/by-id")):
            return True
        return hint_description

    # Unknown platform: fall back to known VID or USB-looking patterns.
    return known_vid or hint_description


def available_ports(platform: str | None = None) -> list[str]:
    """Serial ports sorted with plausible programming-cable ports first."""
    plat = _normalize_platform(platform)
    entries: list[tuple[str, int | None, str]] = []
    for info in list_ports.comports():
        device = str(getattr(info, "device", "") or "")
        if not device:
            continue
        vid = getattr(info, "vid", None)
        description = str(getattr(info, "description", "") or "")
        entries.append((device, vid, description))

    if plat == "darwin":
        # pyserial lists both /dev/tty.* and /dev/cu.* nodes for the same
        # adapter. The tty node blocks waiting for carrier; drop duplicates.
        cu_suffixes = {
            device[len("/dev/cu."):]
            for device, _, _ in entries
            if device.startswith("/dev/cu.")
        }
        entries = [
            (device, vid, description)
            for device, vid, description in entries
            if not (
                device.startswith("/dev/tty.")
                and device[len("/dev/tty."):] in cu_suffixes
            )
        ]

    entries.sort(key=lambda item: (
        0 if is_preferred_usb_port(
            item[0], vid=item[1], description=item[2], platform=plat
        ) else 1,
        item[0],
    ))
    return [device for device, _, _ in entries]


def preferred_port(ports: list[str] | None = None,
                   platform: str | None = None) -> str | None:
    """Pick the best serial port candidate, or None when none are available."""
    plat = _normalize_platform(platform)
    if ports is None:
        candidates = available_ports(platform=plat)
    else:
        candidates = [
            str(port).strip() for port in ports if port and str(port).strip()
        ]
    if not candidates:
        return None
    for port in candidates:
        if is_preferred_usb_port(port, platform=plat):
            return port
    return candidates[0]


def default_port_placeholder(platform: str | None = None) -> str:
    plat = _normalize_platform(platform)
    if plat == "win32":
        return "COM3"
    if plat == "darwin":
        return "/dev/cu.usbserial-0001"
    return "/dev/ttyUSB0"


def is_hotplug_port(port: str, platform: str | None = None) -> bool:
    """True when *port* is a USB serial device that can appear/disappear."""
    plat = _normalize_platform(platform)
    dev = (port or "").strip()
    if not dev:
        return False
    if plat == "win32":
        return _WINDOWS_COM_RE.match(dev) is not None
    if plat == "darwin":
        low = dev.lower()
        return dev.startswith("/dev/cu.") and low.startswith((
            "/dev/cu.usb", "/dev/cu.wchusb", "/dev/cu.slab",
        ))
    if plat == "linux":
        return dev.startswith(("/dev/ttyUSB", "/dev/ttyACM"))
    return False


def port_permission_hint(port: str, platform: str | None = None) -> str:
    """OS-specific guidance when a serial port cannot be opened."""
    plat = _normalize_platform(platform)
    device = (port or "the serial port").strip()
    if plat == "win32":
        return (
            f"Cannot open {device}: access denied. Close any other application "
            "using the COM port (for example the official CPS or a serial "
            "terminal), or reinstall the CH340/FTDI USB-serial driver."
        )
    if plat == "darwin":
        return (
            f"Permission denied opening {device}. Select the /dev/cu.* port "
            "(not /dev/tty.*) and make sure the CH340/FTDI USB-serial driver "
            "is installed."
        )
    return (
        f"Permission denied opening {device}. Add your user to the 'uucp' or "
        "'dialout' group (then log out and back in), or install the udev "
        "rule from the README."
    )


class Dm32Radio:
    """One serial session with a DM-32UV (or DP570UV rebadge)."""

    def __init__(
        self,
        port: str | None = None,
        *,
        baud: int = p.BAUD,
        min_copies: int = 2,
        max_copies: int = 5,
        trace: Callable[[str, bytes], None] | None = None,
        progress: Callable[[str, int, int], None] | None = None,
    ):
        self.port = port
        self.baud = baud
        self.min_copies = max(2, min_copies)
        self.max_copies = max(self.min_copies, max_copies)
        self.trace = trace
        self.progress = progress
        self.ser: serial.Serial | None = None
        self.info: RadioInfo | None = None
        self.in_program_mode = False
        self.stats: collections.Counter = collections.Counter()
        self.info_blob = b""
        self.g_block = b""

    # -- lifecycle ---------------------------------------------------------

    def open(self) -> None:
        global _last_close_time
        if self.ser is not None:
            return
        # The radio's programming session ends by timeout after the port is
        # closed (there is no exit command). Give it time to come back before
        # starting a new session, otherwise PASSSTA/SYSINFO can be missed.
        remaining = REOPEN_GUARD - (time.monotonic() - _last_close_time)
        if remaining > 0:
            time.sleep(remaining)
        if not self.port:
            ports = available_ports()
            if not ports:
                raise p.PortAccessError("No serial ports found. Plug in the programming cable.")
            self.port = preferred_port(ports) or ports[0]
        try:
            self.ser = serial.Serial(
                self.port, self.baud, bytesize=8, parity="N", stopbits=1,
                timeout=REPLY_TIMEOUT, write_timeout=BLOCK_TIMEOUT,
            )
        except PermissionError as exc:
            raise p.PortAccessError(port_permission_hint(self.port)) from exc
        except serial.SerialException as exc:
            message = str(exc).lower()
            if ("permission" in message or "access is denied" in message
                    or "access denied" in message):
                raise p.PortAccessError(port_permission_hint(self.port)) from exc
            raise p.PortAccessError(f"Could not open {self.port}: {exc}") from exc
        try:
            self.ser.dtr = True
            self.ser.rts = True
        except Exception:
            pass
        time.sleep(INIT_DELAY)
        self.ser.reset_input_buffer()
        time.sleep(CLEAR_BUFFER_DELAY)
        self.ser.reset_input_buffer()

    def close(self) -> None:
        global _last_close_time
        if self.ser is not None:
            try:
                self.ser.close()
            finally:
                self.ser = None
                self.in_program_mode = False
                _last_close_time = time.monotonic()

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    # -- low level ---------------------------------------------------------

    def _log(self, direction: str, data: bytes) -> None:
        if self.trace:
            try:
                self.trace(direction, data)
            except Exception:
                pass

    def _send(self, frame: bytes, *, delay: bool = True) -> None:
        if self.ser is None:
            raise p.ProtocolError("port is not open")
        if delay:
            time.sleep(PRE_SEND_DELAY)
        try:
            self.ser.reset_input_buffer()
        except Exception:
            pass
        self._log("TX", frame)
        self.ser.write(frame)
        self.ser.flush()

    def _recv_exact(self, n: int, timeout: float) -> bytes:
        assert self.ser is not None
        deadline = time.monotonic() + timeout
        buf = bytearray()
        while len(buf) < n:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.ser.timeout = min(remaining, 0.2)
            chunk = self.ser.read(n - len(buf))
            if chunk:
                buf.extend(chunk)
        data = bytes(buf)
        if data:
            self._log("RX", data)
        return data

    def _drain(self) -> None:
        time.sleep(0.05)
        if self.ser is not None:
            try:
                self.ser.reset_input_buffer()
            except Exception:
                pass

    def _xfer(self, frame: bytes, n: int, timeout: float, what: str) -> bytes:
        self._send(frame)
        resp = self._recv_exact(n, timeout)
        if len(resp) != n:
            raise p.ProtocolError(
                f"{what}: expected {n} bytes, got {len(resp)}: {resp.hex(' ') or 'no reply'}"
            )
        return resp

    # -- handshake / identify ---------------------------------------------

    def _psearch(self) -> bytes:
        last = b""
        for attempt in range(5):
            self._send(p.PSEARCH)
            time.sleep(PSEARCH_READ_DELAY)
            last = self._recv_exact(8, REPLY_TIMEOUT)
            if len(last) == 8 and p.marker_ok(last[0], 0x06):
                return last
            self.stats["PSEARCH retries"] += 1
            self._drain()
        raise p.ProtocolError(
            f"No reply from the radio after 5 PSEARCH attempts (last: "
            f"{last.hex(' ') or 'nothing'}). Is the radio on and connected?"
        )

    def _query_v(self, frame: bytes, agree: int = 3, tries: int = 12) -> tuple[bytes, bytes]:
        seen: collections.Counter = collections.Counter()
        for _ in range(tries):
            self._send(frame)
            hdr = self._recv_exact(3, REPLY_TIMEOUT)
            if len(hdr) != 3:
                self.stats["bad V replies"] += 1
                self._drain()
                continue
            n = hdr[2]
            body = self._recv_exact(n, REPLY_TIMEOUT) if n else b""
            if len(body) != n or not p.marker_ok(hdr[0], ord("V")):
                self.stats["bad V replies"] += 1
                self._drain()
                continue
            key = hdr + body
            seen[key] += 1
            reply, count = seen.most_common(1)[0]
            if count >= agree:
                if len(seen) > 1:
                    self.stats["V replies corrected"] += 1
                return reply[:3], reply[3:]
        raise p.ProtocolError(f"No consistent reply to V query {frame.hex(' ')}")

    def identify(self, *, writing: bool = False, password: str | None = None) -> RadioInfo:
        """PSEARCH / PASSSTA / SYSINFO / V queries (no programming mode)."""
        self.open()
        self._set_progress("Connecting")
        resp = self._psearch()
        model = p.decode_ascii(resp[1:8])
        if not any(x in model for x in ("DP570", "DM32", "DM-32")):
            raise p.ProtocolError(
                f"Radio identifies as {model!r}, not as a Baofeng DM-32UV/DP570UV"
            )
        pw = b""
        for attempt in range(5):
            self._send(p.PASSSTA)
            pw = self._recv_exact(3, REPLY_TIMEOUT)
            if len(pw) == 3 and p.marker_ok(pw[0], ord("P")):
                break
            self.stats["PASSSTA retries"] += 1
            self._drain()
            if attempt == 1:
                time.sleep(0.3)
        else:
            raise p.ProtocolError(f"PASSSTA: expected 3 bytes, got {len(pw)}: {pw.hex(' ') or 'no reply'}")
        info = RadioInfo(
            port=self.port or "",
            model=model,
            write_password_set=pw[1] == p.PASSWORD_SET,
            read_password_set=pw[2] == p.PASSWORD_SET,
        )
        need_pw = info.write_password_set if writing else info.read_password_set
        if need_pw:
            if not password:
                kind = "write" if writing else "read"
                raise p.ProtocolError(f"This radio requires a {kind} password.")
            ack = self._xfer(p.PASWORD, 1, REPLY_TIMEOUT, "PASWORD")
            if not p.marker_ok(ack[0], 0x06):
                raise p.ProtocolError(f"PASWORD not acknowledged: {ack.hex(' ')}")
            ok = self._xfer(p.password_frame("W" if writing else "R", password.encode("ascii")),
                            1, REPLY_TIMEOUT, "password")
            if ok[0] != 0x06:
                raise p.ProtocolError("The radio rejected the password.")
        ack = b""
        for attempt in range(5):
            self._send(p.SYSINFO)
            ack = self._recv_exact(1, REPLY_TIMEOUT)
            if len(ack) == 1 and p.marker_ok(ack[0], 0x06):
                break
            self.stats["SYSINFO retries"] += 1
            self._drain()
            if attempt == 1:
                time.sleep(0.3)
        else:
            raise p.ProtocolError(f"SYSINFO not acknowledged: {ack.hex(' ') or 'no reply'}")

        self._set_progress("Reading radio information")
        hdr, blob = self._query_v(p.V_INFO_BLOB)
        self.info_blob = blob
        info.info_blob = blob.hex(" ")
        bodies: dict[int, bytes] = {}
        for i in p.V_INDEXES:
            hdr, body = self._query_v(p.v_query(i))
            bodies[i] = body
            info.versions[i] = p.decode_ascii(body) if i in (1, 3, 4, 5, 11) else body.hex(" ")
        info.firmware = p.decode_ascii(bodies.get(p.V_FIRMWARE, b"")) or None
        info.build_date = p.decode_ascii(bodies.get(p.V_BUILD_DATE, b"")) or None
        info.dsp_version = p.decode_ascii(bodies.get(p.V_DSP_VERSION, b"")) or None
        rng = p.parse_range(bodies.get(p.V_CODEPLUG_RANGE, b""))
        if rng is None or (rng[0] | rng[1]) >> 24 or rng[0] >= rng[1]:
            raise p.ProtocolError(f"Radio reported an invalid codeplug range: {rng}")
        info.codeplug_range = rng
        info.contacts_range = p.parse_range(bodies.get(p.V_CONTACTS_RANGE, b""))
        info.contact_limit = p.parse_contact_limit(bodies.get(p.V_CONTACT_LIMIT, b""))
        self.info = info
        self._set_progress("Identified", 1, 1)
        return info

    def _set_progress(self, message: str, current: int = 0, total: int = 0) -> None:
        if self.progress:
            try:
                self.progress(message, current, total)
            except Exception:
                pass

    # -- programming mode --------------------------------------------------

    def enter_program_mode(self) -> None:
        if self.info is None:
            raise p.ProtocolError("identify() must succeed first")
        self._set_progress("Entering programming mode")
        resp = self._xfer(p.G_READ, 0x106, REPLY_TIMEOUT, "G")
        if not p.marker_ok(resp[0], ord("S")):
            raise p.ProtocolError(f"Bad G reply header: {resp[:6].hex(' ')}")
        self.g_block = resp[6:]
        self._send(p.PRE_PROGRAM)
        time.sleep(0.01)
        ack = self._xfer(p.PROGRAM, 1, REPLY_TIMEOUT, "PROGRAM")
        if not p.marker_ok(ack[0], 0x06):
            raise p.ProtocolError(f"Radio refused programming mode: {ack.hex(' ')}")
        ident = self._xfer(p.IDENT, 8, REPLY_TIMEOUT, "02")
        if len(ident) != 8:
            raise p.ProtocolError("Bad identification reply")
        ack = self._xfer(p.ACK, 1, REPLY_TIMEOUT, "06")
        if not p.marker_ok(ack[0], 0x06):
            raise p.ProtocolError(f"Radio did not acknowledge: {ack.hex(' ')}")
        self.in_program_mode = True

    # -- block reads / writes ---------------------------------------------

    def _read_copy(self, addr: int, length: int, timeout: float) -> bytes | None:
        frame = p.read_frame(addr, length)
        self._send(frame)
        resp = self._recv_exact(6 + length, timeout)
        if len(resp) == 6 + length and resp[0] == ord("W") and resp[1:6] == frame[1:6]:
            return resp[6:]
        self.stats["bad R replies"] += 1
        self._drain()
        return None

    def read_block(
        self,
        addr: int,
        length: int,
        *,
        timeout: float | None = None,
        min_copies: int | None = None,
        max_copies: int | None = None,
        tries: int | None = None,
    ) -> bytes:
        """Read a block reliably, merging repeated copies."""
        if not self.in_program_mode:
            raise p.ProtocolError("not in programming mode")
        if timeout is None:
            timeout = BLOCK_TIMEOUT if length > 256 else REPLY_TIMEOUT
        min_copies = self.min_copies if min_copies is None else max(2, min_copies)
        max_copies = self.max_copies if max_copies is None else max(min_copies, max_copies)
        tries = tries or (max_copies + 4)
        good: list[bytes] = []
        for _ in range(tries):
            data = self._read_copy(addr, length, timeout)
            if data is None:
                continue
            good.append(data)
            if len(good) == 1:
                continue
            merged = p.merge_copies(good, self.stats)
            if merged is not None and len(good) >= min_copies:
                return merged
            if merged is not None and len(good) >= max_copies:
                return merged
            if len(good) >= max_copies:
                # Try merging one last time; otherwise keep collecting.
                merged = p.merge_copies(good, self.stats)
                if merged is not None:
                    return merged
                good = good[:1]
        raise p.ProtocolError(
            f"Read at {addr:06x} ({length} bytes) failed after {tries} tries "
            f"({len(good)} good replies)"
        )

    def scan_pages(self) -> tuple[dict[int, list[int]], list[int]]:
        """Read the tag byte of every page in the codeplug area.

        Returns ({tag: [page addresses]}, [free page addresses]).
        """
        if self.info is None or self.info.codeplug_range is None:
            raise p.ProtocolError("identify() must succeed first")
        start, end = self.info.codeplug_range
        pages = list(range(start, end + 1 - p.PAGE + 1, p.PAGE))
        where: dict[int, list[int]] = collections.defaultdict(list)
        free: list[int] = []
        total = len(pages)
        for i, addr in enumerate(pages):
            tag = self.read_block(addr + p.PAGE - 1, 1, min_copies=2, max_copies=5, tries=8)[0]
            if 0x80 <= tag < 0xFF:
                raise p.ProtocolError(
                    f"Implausible page tag {tag:02x} at {addr:06x}. The cable may be corrupting data."
                )
            where[tag].append(addr)
            if tag == p.TAG_FREE:
                free.append(addr)
            self._set_progress("Scanning pages", i + 1, total)
        free = where.pop(p.TAG_FREE, [])
        return dict(where), free

    def read_page(self, addr: int) -> bytes:
        return self.read_block(addr, p.PAGE, timeout=BLOCK_TIMEOUT)

    def write_page(self, addr: int, data: bytes, *, allow_calibration: bool = False) -> None:
        """Write one aligned 4 KiB page and verify it by reading back."""
        if not self.in_program_mode:
            raise p.ProtocolError("not in programming mode")
        if self.info is None or self.info.codeplug_range is None:
            raise p.ProtocolError("identify() must succeed first")
        start, end = self.info.codeplug_range
        if len(data) != p.PAGE or addr % p.PAGE or addr < start or addr + p.PAGE - 1 > end:
            raise p.ProtocolError(f"Refusing unsafe write at {addr:06x}")
        if not allow_calibration and data[-1] in p.CALIBRATION_TAGS:
            raise p.ProtocolError(f"Refusing to write calibration-like page tag {data[-1]:02x}")
        frame = p.write_frame(addr, data)
        self._send(frame)
        ack = self._recv_exact(1, BLOCK_TIMEOUT)
        if len(ack) != 1 or not p.marker_ok(ack[0], 0x06):
            raise p.ProtocolError(
                f"Radio did not acknowledge write at {addr:06x}: {ack.hex(' ') or 'no reply'}"
            )
        time.sleep(0.05)
        readback = self.read_block(addr, p.PAGE, timeout=BLOCK_TIMEOUT)
        if readback != bytes(data):
            diff = sum(1 for a, b in zip(readback, data) if a != b)
            raise p.ProtocolError(
                f"Page at {addr:06x} did not read back as written ({diff} bytes differ)"
            )
        self.stats["pages written"] += 1
