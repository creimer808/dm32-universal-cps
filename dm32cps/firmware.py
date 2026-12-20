"""DM-32UV firmware image validation and bootloader update protocol.

The host side of the upgrade protocol follows the REA-verified behaviour of
the official CPS v1.60 binary (``DMR_CPS.exe``, ``FUN_00423a60``): YMODEM-CRC
framing over 115200 8N1 with DTR/RTS asserted, a fixed nine-step wire
sequence, and strict fail-closed handling of every error reply.
"""

from __future__ import annotations

import hashlib
import os
import re
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass

import serial

from .protocol import PortAccessError

FW_BAUD = 115200
FW_MODEL_ID = b"BFUV32-V2"
FW_HEADER_LEN = 0x100
FW_HEADER_END = b"END"
FW_APP_BASE = 0x0300C000
FW_FLASH_END = 0x03100000
FW_MAX_BODY_LEN = 0xF4000  # 999_424
FW_MAX_FILE_LEN = FW_HEADER_LEN + FW_MAX_BODY_LEN  # 999_680
FW_STOCK_FILE_LEN = 860_416
FW_STOCK_BODY_LEN = 860_160

SOH = 0x01
STX = 0x02
EOT = 0x04
ACK = 0x06
NAK = 0x15
CAN = 0x18
CRC_REQ = 0x43
PAD_BYTE = 0x1A

DATA_BLOCK_LEN = 1024
SOH_BLOCK_LEN = 128
BLOCK0_LEN = 128

# Payload offsets of the embedded firmware version string in stock images
# (flash addresses minus the application base 0x0300C000).
KNOWN_VERSION_OFFSETS = tuple(
    addr - (FW_APP_BASE - 0x03000000)
    for addr in (0xAB858, 0xADA20, 0xADAA0, 0xAEA44, 0xAEA84)
)

_VERSION_RE = re.compile(rb"DM32\.[0-9A-Z]{2,4}\.[0-9A-Z]{2,4}\.[0-9]{3}")
_FAMILY_RE = re.compile(r"^(DM32\.[0-9A-Z]{2,4})(?:\.|$)")

FW_RECOVERY_HINT = (
    "Radio flash may be erased or incomplete. Power off the radio "
    "(remove and refit the battery if it is unresponsive), hold SK1 + PTT "
    "while powering it on until the LED turns solid green, then connect the "
    "cable and flash the firmware again. The bootloader region "
    "(0x03000000-0x0300BFFF) is untouched."
)


class FirmwareError(Exception):
    """Firmware validation or file error (before talking to the radio)."""


class FirmwareFlashError(Exception):
    """Structured bootloader transfer failure."""

    def __init__(
        self,
        message: str | None = None,
        *,
        step: str = "",
        radio_touched: bool = False,
        block_index: int | None = None,
        received: bytes = b"",
        recovery_hint: str = "",
    ):
        if message is None:
            message = f"Firmware update failed at {step}"
        self.message = message
        self.step = step
        self.radio_touched = bool(radio_touched)
        self.block_index = block_index
        self.received = bytes(received)
        if self.radio_touched:
            self.recovery_hint = recovery_hint or FW_RECOVERY_HINT
        else:
            self.recovery_hint = recovery_hint
        text = self.message
        if self.recovery_hint and self.recovery_hint not in text:
            text = f"{text}\n{self.recovery_hint}"
        super().__init__(text)


class FlashCancelledError(FirmwareFlashError):
    """The user cancelled before Block 0; radio flash was never touched."""

    def __init__(
        self,
        message: str = "Firmware update cancelled before erase; radio flash was not modified.",
        *,
        step: str = "cancel",
        block_index: int | None = None,
        received: bytes = b"",
    ):
        super().__init__(
            message,
            step=step,
            radio_touched=False,
            block_index=block_index,
            received=received,
            recovery_hint="",
        )


@dataclass(frozen=True)
class FirmwareImage:
    path: str
    filename: str
    model_id: str
    file_size: int
    body_size: int
    body: bytes
    file_sha256: str
    body_sha256: str
    detected_version: str | None
    detected_family: str | None
    warnings: tuple[str, ...]
    stx_blocks: int
    soh_blocks: int

    @property
    def total_blocks(self) -> int:
        return self.stx_blocks + self.soh_blocks


@dataclass(frozen=True)
class DataBlockFrame:
    index: int
    seq: int
    kind: int
    frame: bytes


@dataclass(frozen=True)
class TransferPlan:
    image: FirmwareImage
    block0_name: str
    block0_payload: bytes
    block0_frame: bytes
    data_blocks: tuple[DataBlockFrame, ...]


@dataclass(frozen=True)
class FlashResult:
    model_id: str
    blocks_sent: int
    bytes_sent: int
    erase_seconds: float
    total_seconds: float
    eot_reply: bytes


def crc16_xmodem(data: bytes, init: int = 0) -> int:
    """CRC-16/XMODEM: poly 0x1021, MSB-first, no reflection, no xorout."""
    crc = init & 0xFFFF
    for byte in bytes(data):
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def extract_firmware_family(version: str | None) -> str | None:
    if not version:
        return None
    text = str(version).strip()
    match = _FAMILY_RE.match(text)
    return match.group(1) if match else None


def detect_firmware_version(body: bytes) -> str | None:
    body = bytes(body)
    for offset in KNOWN_VERSION_OFFSETS:
        if offset >= len(body):
            continue
        start = max(0, offset - 16)
        end = min(len(body), offset + 64)
        match = _VERSION_RE.search(body, start, end)
        if match:
            return match.group(0).decode("ascii")
    match = _VERSION_RE.search(body)
    return match.group(0).decode("ascii") if match else None


def validate_firmware_bytes(
    data: bytes,
    *,
    filename: str = "firmware.bin",
    path: str = "",
    expected_sha256: str | None = None,
    current_firmware: str | None = None,
    allow_family_mismatch: bool = False,
) -> FirmwareImage:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("firmware data must be bytes")
    data = bytes(data)

    if data.startswith(b"\x7fELF"):
        raise FirmwareError("This is an ELF file, not a DM-32UV firmware image.")
    if len(data) == 659_456 and not data.startswith(FW_MODEL_ID):
        raise FirmwareError(
            "This looks like a CPS .data codeplug file (659,456 bytes), not a firmware .bin image."
        )
    if len(data) <= FW_HEADER_LEN:
        raise FirmwareError(
            f"Firmware file is too small ({len(data)} bytes); expected more than "
            f"{FW_HEADER_LEN} bytes."
        )

    model_raw = data[: len(FW_MODEL_ID)]
    if model_raw != FW_MODEL_ID:
        shown = model_raw.decode("ascii", errors="replace")
        raise FirmwareError(
            f"Unsupported firmware model ID {shown!r}; expected "
            f"{FW_MODEL_ID.decode('ascii')!r} for DM-32UV/DP570UV."
        )

    end_marker = data[0xFD:0x100]
    if end_marker != FW_HEADER_END:
        raise FirmwareError(
            "Firmware header is missing the required END marker at 0xFD..0xFF "
            f"(found {end_marker.hex(' ')})."
        )

    padding = data[len(FW_MODEL_ID):0xFD]
    if padding != b"\xFF" * len(padding):
        bad = next(
            len(FW_MODEL_ID) + i
            for i, value in enumerate(padding)
            if value != 0xFF
        )
        raise FirmwareError(
            f"Firmware header padding is not 0xFF at offset {bad:#x} "
            "(only 0xFF is allowed between the model ID and END)."
        )

    body = data[FW_HEADER_LEN:]
    if not body:
        raise FirmwareError("Firmware image has an empty payload.")
    if len(body) > FW_MAX_BODY_LEN:
        raise FirmwareError(
            f"Firmware payload is too large ({len(body)} bytes); maximum is "
            f"{FW_MAX_BODY_LEN} bytes (0x{FW_MAX_BODY_LEN:X})."
        )
    if body[:16] in (b"\x00" * 16, b"\xFF" * 16):
        raise FirmwareError(
            "Firmware payload starts with a blank/erased 16-byte block; "
            "refusing to flash an empty image."
        )

    file_sha256 = hashlib.sha256(data).hexdigest()
    body_sha256 = hashlib.sha256(body).hexdigest()
    if expected_sha256 is not None:
        expected = str(expected_sha256).strip().lower()
        if expected != file_sha256:
            raise FirmwareError(
                f"SHA-256 mismatch: expected {expected or '(empty)'}, got {file_sha256}."
            )

    warnings: list[str] = []
    if len(data) != FW_STOCK_FILE_LEN:
        warnings.append(
            f"File size {len(data)} bytes differs from the standard stock size "
            f"{FW_STOCK_FILE_LEN} bytes."
        )

    detected_version = detect_firmware_version(body)
    detected_family = extract_firmware_family(detected_version)
    if detected_version is None:
        warnings.append(
            "No firmware version string (DM32.x.y.z) detected in payload "
            "(custom or untagged image)."
        )

    current_family = extract_firmware_family(current_firmware)
    if (
        detected_family is not None
        and current_family is not None
        and detected_family != current_family
    ):
        mismatch = (
            f"Firmware family {detected_family} does not match the radio's "
            f"current firmware family {current_family} ({current_firmware}). "
            "Flashing across hardware families can soft-brick the radio."
        )
        if not allow_family_mismatch:
            raise FirmwareError(mismatch)
        warnings.append(f"WARNING: {mismatch} Allowed by explicit override.")

    stx_blocks, remainder = divmod(len(body), DATA_BLOCK_LEN)
    soh_blocks = (remainder + SOH_BLOCK_LEN - 1) // SOH_BLOCK_LEN if remainder else 0

    return FirmwareImage(
        path=str(path),
        filename=filename or "firmware.bin",
        model_id=model_raw.decode("ascii"),
        file_size=len(data),
        body_size=len(body),
        body=body,
        file_sha256=file_sha256,
        body_sha256=body_sha256,
        detected_version=detected_version,
        detected_family=detected_family,
        warnings=tuple(warnings),
        stx_blocks=stx_blocks,
        soh_blocks=soh_blocks,
    )


def load_firmware_file(
    path: str,
    *,
    expected_sha256: str | None = None,
    current_firmware: str | None = None,
    allow_family_mismatch: bool = False,
) -> FirmwareImage:
    path_str = os.fspath(path)
    try:
        with open(path_str, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        raise FirmwareError(f"Could not read firmware file {path_str}: {exc}") from exc
    return validate_firmware_bytes(
        data,
        filename=os.path.basename(path_str) or "firmware.bin",
        path=path_str,
        expected_sha256=expected_sha256,
        current_firmware=current_firmware,
        allow_family_mismatch=allow_family_mismatch,
    )


def build_transfer_plan(image: FirmwareImage) -> TransferPlan:
    body = bytes(image.body)
    if len(body) != image.body_size:
        raise FirmwareError(
            f"Firmware image body length {len(body)} does not match body_size "
            f"{image.body_size}."
        )

    raw_name = (image.filename or "firmware.bin").encode("ascii", errors="replace")
    raw_name = raw_name.replace(b"\x00", b"_")
    if len(raw_name) > 100:
        raw_name = raw_name[:100]
    size_text = str(image.body_size).encode("ascii")
    if len(raw_name) + 1 + len(size_text) > BLOCK0_LEN:
        raw_name = raw_name[: max(0, BLOCK0_LEN - 1 - len(size_text))]
    block0_name = raw_name.decode("ascii")
    block0_info = raw_name + b"\x00" + size_text
    block0_payload = block0_info.ljust(BLOCK0_LEN, b"\x00")
    block0_frame = (
        b"\x00\xFF"
        + block0_payload
        + struct.pack(">H", crc16_xmodem(block0_payload))
    )

    blocks: list[DataBlockFrame] = []
    offset = 0
    seq = 1
    index = 1
    while offset < len(body):
        remaining = len(body) - offset
        if remaining >= DATA_BLOCK_LEN:
            kind = STX
            chunk = body[offset:offset + DATA_BLOCK_LEN]
            offset += DATA_BLOCK_LEN
        else:
            kind = SOH
            chunk = body[offset:offset + SOH_BLOCK_LEN]
            offset += len(chunk)
            if len(chunk) < SOH_BLOCK_LEN:
                chunk = chunk + bytes([PAD_BYTE]) * (SOH_BLOCK_LEN - len(chunk))
        frame = (
            bytes([seq, (~seq) & 0xFF])
            + chunk
            + struct.pack(">H", crc16_xmodem(chunk))
        )
        blocks.append(DataBlockFrame(index=index, seq=seq, kind=kind, frame=frame))
        seq = (seq + 1) & 0xFF
        index += 1

    return TransferPlan(
        image=image,
        block0_name=block0_name,
        block0_payload=block0_payload,
        block0_frame=block0_frame,
        data_blocks=tuple(blocks),
    )


_FIXED_FRAMES = frozenset({
    b"\x52",                  # wake/init
    b"\x4D\x00\x00\x00\x01",  # model query
    b"\x06",                  # ACK / model-ID request
    b"\x45\x00\x00\x00\x00",  # exit command mode
    b"\x31",                  # start YMODEM
    bytes([SOH]),             # Block 0 prompt / SOH block type
    bytes([STX]),             # STX block type
    bytes([EOT]),             # end of transfer
})


class BootloaderSession:
    """One serial session with the DM-32UV bootloader update mode."""

    def __init__(
        self,
        port: str | None = None,
        *,
        baud: int = FW_BAUD,
        step_timeout: float = 1.0,
        ymodem_timeout: float = 5.0,
        erase_timeout: float = 60.0,
        block_timeout: float = 10.0,
        open_settle: float = 0.5,
        pre_send_delay: float = 0.01,
        init_retries: int = 3,
        trace: Callable[[str, bytes], None] | None = None,
        progress: Callable[[str, int, int], None] | None = None,
        on_phase: Callable[[str, bool], None] | None = None,
        ser=None,
    ):
        self.port = port
        self.baud = baud
        self.step_timeout = step_timeout
        self.ymodem_timeout = ymodem_timeout
        self.erase_timeout = erase_timeout
        self.block_timeout = block_timeout
        self.open_settle = open_settle
        self.pre_send_delay = pre_send_delay
        self.init_retries = init_retries
        self.trace = trace
        self.progress = progress
        self.on_phase = on_phase
        self.ser = ser
        self._owns_ser = False
        self._ready = False
        self._allowed_frames: frozenset[bytes] | None = None

    # -- lifecycle ---------------------------------------------------------

    def open(self) -> None:
        if self.ser is not None and self._ready:
            return
        if self.ser is None:
            if not self.port:
                raise PortAccessError("No serial port specified for firmware update.")
            try:
                self.ser = serial.Serial(
                    self.port,
                    self.baud,
                    bytesize=8,
                    parity="N",
                    stopbits=1,
                    timeout=self.step_timeout,
                    write_timeout=5.0,
                    xonxoff=False,
                    rtscts=False,
                    dsrdtr=False,
                )
            except PermissionError as exc:
                raise PortAccessError(
                    f"Permission denied opening {self.port}. Add your user to the "
                    "uucp group or install the udev rule from the README."
                ) from exc
            except (serial.SerialException, OSError) as exc:
                raise PortAccessError(f"Could not open {self.port}: {exc}") from exc
            self._owns_ser = True
        try:
            try:
                self.ser.dtr = True
                self.ser.rts = True
            except (serial.SerialException, OSError):
                raise
            except Exception:
                pass
            self._ready = True
            if self.open_settle > 0:
                time.sleep(self.open_settle)
            try:
                self.ser.reset_input_buffer()
            except (serial.SerialException, OSError):
                raise
            except Exception:
                pass
        except (serial.SerialException, OSError) as exc:
            if self._owns_ser:
                self._close_serial()
            raise PortAccessError(
                f"Could not configure {self.port or 'serial port'}: {exc}"
            ) from exc

    def _close_serial(self) -> None:
        ser = self.ser
        self.ser = None
        self._ready = False
        self._owns_ser = False
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

    def close(self) -> None:
        self._close_serial()

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        if self._owns_ser:
            self.close()

    # -- callbacks ---------------------------------------------------------

    def _log(self, direction: str, data: bytes) -> None:
        if self.trace:
            try:
                self.trace(direction, data)
            except Exception:
                pass

    def _set_progress(self, message: str, current: int, total: int) -> None:
        if self.progress:
            try:
                self.progress(message, current, total)
            except Exception:
                pass

    def _set_phase(self, phase: str, touched: bool) -> None:
        if self.on_phase:
            try:
                self.on_phase(phase, touched)
            except Exception:
                pass

    # -- low level ---------------------------------------------------------

    def _send_frame(self, frame: bytes) -> None:
        if self.ser is None:
            raise FirmwareError("Serial port is not open.")
        if self._allowed_frames is None or frame not in self._allowed_frames:
            raise FirmwareError(
                "Refusing to transmit unplanned firmware frame: "
                f"{bytes(frame[:16]).hex(' ')}"
            )
        try:
            self.ser.reset_input_buffer()
        except (serial.SerialException, OSError):
            raise
        except Exception:
            pass
        if self.pre_send_delay > 0:
            time.sleep(self.pre_send_delay)
        self._log("TX", frame)
        written = self.ser.write(frame)
        if written is not None and written != len(frame):
            raise OSError(f"Serial short write: {written}/{len(frame)} bytes")
        self.ser.flush()

    def _read_once(self, size: int, deadline: float) -> bytes:
        assert self.ser is not None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return b""
            try:
                self.ser.timeout = min(max(remaining, 0.001), 0.05)
            except Exception:
                pass
            chunk = self.ser.read(size)
            if chunk:
                chunk = bytes(chunk)
                self._log("RX", chunk)
                return chunk
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return b""
            time.sleep(min(0.001, remaining))

    def _recv_exact(self, size: int, timeout: float) -> bytes:
        deadline = time.monotonic() + timeout
        buf = bytearray()
        while len(buf) < size:
            chunk = self._read_once(size - len(buf), deadline)
            if not chunk:
                break
            buf.extend(chunk)
            if buf[0] in (NAK, CAN):
                break
        return bytes(buf)

    def _reply_error(
        self,
        step: str,
        received: bytes,
        expected: str,
        *,
        radio_touched: bool,
        block_index: int | None = None,
        timed_out: bool = False,
    ) -> FirmwareFlashError:
        context = f"block {block_index}" if block_index is not None else f"step {step}"
        if NAK in received:
            if block_index is not None:
                message = f"Bootloader NAKed block {block_index} (0x15)."
            else:
                message = f"Bootloader returned NAK (0x15) at {step}."
        elif CAN in received:
            message = f"Bootloader refused transfer with CAN (0x18) at {context}."
        elif timed_out or not received:
            extra = f" (received {received.hex(' ')})" if received else ""
            message = (
                f"Timed out waiting for bootloader at {context}: "
                f"expected {expected}{extra}."
            )
        else:
            message = (
                f"Unexpected reply from bootloader at {context}: "
                f"{received.hex(' ')} (expected {expected})."
            )
        return FirmwareFlashError(
            message,
            step=step,
            radio_touched=radio_touched,
            block_index=block_index,
            received=received,
        )

    @staticmethod
    def _check_cancel(
        cancel_check: Callable[[], bool] | None,
        step: str,
    ) -> None:
        if cancel_check is not None and cancel_check():
            raise FlashCancelledError(step=step)

    # -- transfer ----------------------------------------------------------

    def flash(
        self,
        image: FirmwareImage,
        *,
        cancel_check: Callable[[], bool] | None = None,
    ) -> FlashResult:
        plan = build_transfer_plan(image)
        self._allowed_frames = frozenset(
            _FIXED_FRAMES
            | {plan.block0_frame}
            | {block.frame for block in plan.data_blocks}
        )
        step = "init"
        block_index: int | None = None
        radio_touched = False
        received = b""
        try:
            if self.ser is None or not self._ready:
                self.open()
            start_time = time.monotonic()

            # Step 1: wake/init. Tolerate up to 8 stray bytes before the ACK.
            ack_seen = False
            attempts = max(1, int(self.init_retries))
            for _attempt in range(attempts):
                self._check_cancel(cancel_check, "init")
                step = "init"
                block_index = None
                received = b""
                self._send_frame(b"\x52")
                deadline = time.monotonic() + self.step_timeout
                attempt_rx = bytearray()
                for _slot in range(9):  # ACK plus up to 8 stray bytes
                    chunk = self._read_once(1, deadline)
                    if not chunk:
                        break
                    byte = chunk[0]
                    attempt_rx.extend(chunk)
                    received = bytes(attempt_rx)
                    if byte == ACK:
                        ack_seen = True
                        break
                    if byte in (NAK, CAN):
                        raise self._reply_error(
                            "init", received, "ACK (0x06)", radio_touched=False
                        )
                if ack_seen:
                    break
            if not ack_seen:
                raise self._reply_error(
                    "init",
                    received,
                    "ACK (0x06)",
                    radio_touched=False,
                    timed_out=True,
                )

            # Drain any late ACKs after the handshake before proceeding.
            drain_delay = 0.2 if self.open_settle > 0 else 0.0
            if drain_delay > 0:
                time.sleep(drain_delay)
            try:
                self.ser.reset_input_buffer()
            except (serial.SerialException, OSError):
                raise
            except Exception:
                pass

            # Step 2: model query (4D 00 00 00 01 -> 4D xx len).
            self._check_cancel(cancel_check, "model-query")
            step = "model-query"
            block_index = None
            received = b""
            self._send_frame(b"\x4D\x00\x00\x00\x01")
            rx = self._recv_exact(3, self.step_timeout)
            received = rx
            if len(rx) < 3:
                raise self._reply_error(
                    "model-query",
                    rx,
                    "3-byte model reply",
                    radio_touched=False,
                    timed_out=True,
                )
            if rx[0] != 0x4D or not (1 <= rx[2] <= 32):
                raise self._reply_error(
                    "model-query",
                    rx,
                    "Mxx with 1 <= model_len <= 32",
                    radio_touched=False,
                )
            model_len = rx[2]

            # Step 3: model ID.
            self._check_cancel(cancel_check, "model-id")
            step = "model-id"
            block_index = None
            received = b""
            self._send_frame(b"\x06")
            rx = self._recv_exact(model_len, self.step_timeout)
            received = rx
            if len(rx) < model_len:
                raise self._reply_error(
                    "model-id",
                    rx,
                    f"{model_len}-byte model ID",
                    radio_touched=False,
                    timed_out=True,
                )
            expected_model = image.model_id.encode("ascii")
            if rx != expected_model:
                if NAK in rx or CAN in rx:
                    raise self._reply_error(
                        "model-id",
                        rx,
                        f"model ID {expected_model.decode('ascii')}",
                        radio_touched=False,
                    )
                raise FirmwareFlashError(
                    f"Radio model ID mismatch: expected "
                    f"{expected_model.decode('ascii')}, got "
                    f"{rx.decode('ascii', errors='replace')}. Refusing to flash.",
                    step="model-id",
                    radio_touched=False,
                    block_index=None,
                    received=rx,
                )

            # Step 4: exit command mode.
            self._check_cancel(cancel_check, "exit-cmd")
            step = "exit-cmd"
            block_index = None
            received = b""
            self._send_frame(b"\x45\x00\x00\x00\x00")
            rx = self._recv_exact(1, self.step_timeout)
            received = rx
            if rx != bytes([ACK]):
                raise self._reply_error(
                    "exit-cmd",
                    rx,
                    "ACK (0x06)",
                    radio_touched=False,
                    timed_out=not rx,
                )

            # Step 5: start YMODEM (31 -> 43).
            self._check_cancel(cancel_check, "start-ymodem")
            step = "start-ymodem"
            block_index = None
            received = b""
            self._send_frame(b"\x31")
            rx = self._recv_exact(1, self.ymodem_timeout)
            received = rx
            if rx != bytes([CRC_REQ]):
                raise self._reply_error(
                    "start-ymodem",
                    rx,
                    "CRC_REQ (0x43)",
                    radio_touched=False,
                    timed_out=not rx,
                )

            # Step 6: Block 0 prompt (01 -> 43).
            self._check_cancel(cancel_check, "soh-block0")
            step = "soh-block0"
            block_index = None
            received = b""
            self._send_frame(bytes([SOH]))
            rx = self._recv_exact(1, self.ymodem_timeout)
            received = rx
            if rx != bytes([CRC_REQ]):
                raise self._reply_error(
                    "soh-block0",
                    rx,
                    "CRC_REQ (0x43)",
                    radio_touched=False,
                    timed_out=not rx,
                )

            # Step 7: Block 0 triggers the erase. Point of no return.
            self._check_cancel(cancel_check, "block0-erase")
            step = "block0-erase"
            block_index = None
            received = b""
            radio_touched = True
            self._set_phase("erase", True)
            erase_start = time.monotonic()
            self._send_frame(plan.block0_frame)
            rx = self._recv_exact(2, self.erase_timeout)
            received = rx
            if rx != bytes([ACK, CRC_REQ]):
                raise self._reply_error(
                    "block0-erase",
                    rx,
                    "ACK + CRC_REQ (06 43)",
                    radio_touched=True,
                    timed_out=len(rx) < 2,
                )
            erase_seconds = time.monotonic() - erase_start

            # Step 8: data blocks. Cancellation is ignored from here on.
            step = "data-blocks"
            self._set_phase("write", True)
            total = len(plan.data_blocks)
            blocks_sent = 0
            for block in plan.data_blocks:
                block_index = block.index
                received = b""
                self._send_frame(bytes([block.kind]))
                rx = self._recv_exact(1, self.block_timeout)
                received = rx
                if rx != bytes([CRC_REQ]):
                    raise self._reply_error(
                        "data-blocks",
                        rx,
                        "CRC_REQ (0x43)",
                        radio_touched=True,
                        block_index=block.index,
                        timed_out=not rx,
                    )
                received = b""
                self._send_frame(block.frame)
                rx = self._recv_exact(1, self.block_timeout)
                received = rx
                if rx != bytes([ACK]):
                    raise self._reply_error(
                        "data-blocks",
                        rx,
                        "ACK (0x06)",
                        radio_touched=True,
                        block_index=block.index,
                        timed_out=not rx,
                    )
                blocks_sent += 1
                self._set_progress("Writing firmware", block.index, total)
            block_index = None

            # Step 9: EOT; reply (or silence) is ignored.
            step = "eot"
            self._set_phase("finish", True)
            received = b""
            self._send_frame(bytes([EOT]))
            deadline = time.monotonic() + self.ymodem_timeout
            eot_reply = self._read_once(1, deadline)

            total_seconds = time.monotonic() - start_time
            return FlashResult(
                model_id=image.model_id,
                blocks_sent=blocks_sent,
                bytes_sent=image.body_size,
                erase_seconds=erase_seconds,
                total_seconds=total_seconds,
                eot_reply=eot_reply[:1],
            )
        except (serial.SerialException, OSError) as exc:
            raise FirmwareFlashError(
                f"Cable disconnected or serial port error at {step}: {exc}",
                step=step,
                radio_touched=radio_touched,
                block_index=block_index,
                received=received,
            ) from exc
        finally:
            self._allowed_frames = None
            if self._owns_ser:
                self.close()
