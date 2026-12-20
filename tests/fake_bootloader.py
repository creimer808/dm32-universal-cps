"""In-process fake DM-32UV bootloader used by the test-suite (no hardware)."""

from __future__ import annotations

import serial

from dm32cps.firmware import (
    ACK,
    CAN,
    CRC_REQ,
    EOT,
    FW_MODEL_ID,
    NAK,
    SOH,
    STX,
    crc16_xmodem,
)


class FakeBootloader:
    """State machine mirroring the DM-32UV bootloader update protocol."""

    def __init__(
        self,
        model_id: bytes = FW_MODEL_ID,
        *,
        silent: bool = False,
        bad_step2: bool = False,
        nak_on_block=None,
        can_on_block=None,
        timeout_on_step=None,
        timeout_on_block=None,
        disconnect_on_block=None,
        erase_delay_reads: int = 0,
        silent_eot: bool = False,
        eot_byte: int = CRC_REQ,
    ):
        self.model_id = bytes(model_id)
        self.silent = silent
        self.bad_step2 = bad_step2
        self.nak_on_block = nak_on_block
        self.can_on_block = can_on_block
        self.timeout_on_step = timeout_on_step
        self.timeout_on_block = timeout_on_block
        self.disconnect_on_block = disconnect_on_block
        self.erase_delay_reads = erase_delay_reads
        self.silent_eot = silent_eot
        self.eot_byte = eot_byte

        self.state = "init"
        self.erased = False
        self.block0_payload: bytes | None = None
        self.block0_name: str | None = None
        self.block0_body_size: int | None = None
        self.blocks_received = 0
        self.seqs: list[tuple[int, int]] = []
        self.kinds: list[int] = []
        self.eot_seen = False
        self.eot_reply_sent = False
        self.protocol_errors: list[str] = []
        self.stray_on_init = b""

        self._raw_body = bytearray()
        self._pending_kind: int | None = None
        self._rx_for_host = bytearray()
        self._erase_delay_remaining: int | None = None

    @property
    def received_body(self) -> bytes:
        if self.block0_body_size is not None:
            return bytes(self._raw_body[: self.block0_body_size])
        return bytes(self._raw_body)

    @property
    def body(self) -> bytes:
        return self.received_body

    # -- wire handling -----------------------------------------------------

    @staticmethod
    def _step_matches(configured, name: str, number: int) -> bool:
        if configured is None:
            return False
        if isinstance(configured, int):
            return configured == number
        text = str(configured).strip().lower()
        if text == name:
            return True
        if text.isdigit():
            return int(text) == number
        return False

    def _reply(self, data: bytes) -> None:
        if data:
            self._rx_for_host.extend(data)

    def _take_rx(self, size: int) -> bytes:
        size = max(0, int(size))
        data = bytes(self._rx_for_host[:size])
        del self._rx_for_host[: len(data)]
        return data

    def _clear_rx(self) -> None:
        self._rx_for_host.clear()

    def poll(self) -> None:
        if self._erase_delay_remaining is not None:
            self._erase_delay_remaining -= 1
            if self._erase_delay_remaining <= 0:
                self._erase_delay_remaining = None
                self._rx_for_host.extend(bytes([ACK, CRC_REQ]))

    def handle(self, frame: bytes) -> None:
        frame = bytes(frame)
        if self.silent:
            return

        state = self.state
        if state == "init":
            if frame != b"\x52":
                self._fail("init", frame)
            if self._step_matches(self.timeout_on_step, "init", 1):
                return
            self._reply(self.stray_on_init + bytes([ACK]))
            self.state = "model-query"
            return

        if state == "model-query":
            if frame != b"\x4D\x00\x00\x00\x01":
                self._fail("model-query", frame)
            if self._step_matches(self.timeout_on_step, "model-query", 2):
                return
            if self.bad_step2:
                self._reply(b"M\x01\x00")
            else:
                self._reply(b"M\x01" + bytes([len(self.model_id)]))
            self.state = "model-id"
            return

        if state == "model-id":
            if frame != b"\x06":
                self._fail("model-id", frame)
            if self._step_matches(self.timeout_on_step, "model-id", 3):
                return
            self._reply(self.model_id)
            self.state = "exit-cmd"
            return

        if state == "exit-cmd":
            if frame != b"\x45\x00\x00\x00\x00":
                self._fail("exit-cmd", frame)
            if self._step_matches(self.timeout_on_step, "exit-cmd", 4):
                return
            self._reply(bytes([ACK]))
            self.state = "start-ymodem"
            return

        if state == "start-ymodem":
            if frame != b"\x31":
                self._fail("start-ymodem", frame)
            if self._step_matches(self.timeout_on_step, "start-ymodem", 5):
                return
            self._reply(bytes([CRC_REQ]))
            self.state = "soh-block0"
            return

        if state == "soh-block0":
            if frame != bytes([SOH]):
                self._fail("soh-block0", frame)
            if self._step_matches(self.timeout_on_step, "soh-block0", 6):
                return
            self._reply(bytes([CRC_REQ]))
            self.state = "block0"
            return

        if state == "block0":
            if len(frame) != 132 or frame[:2] != b"\x00\xFF":
                self._fail("block0", frame)
            payload = frame[2:130]
            crc = frame[130:132]
            if int.from_bytes(crc, "big") != crc16_xmodem(payload):
                self._reply(bytes([CAN, CAN]))
                return
            name_bytes, _sep, rest = payload.partition(b"\x00")
            self.block0_payload = bytes(payload)
            self.block0_name = name_bytes.decode("ascii", errors="replace")
            size_part = rest.split(b"\x00", 1)[0]
            try:
                self.block0_body_size = int(size_part.decode("ascii"))
            except (ValueError, UnicodeDecodeError):
                self.block0_body_size = None
            self.erased = True
            self.state = "data-type"
            if self._step_matches(self.timeout_on_step, "block0-erase", 7):
                return
            if self.erase_delay_reads > 0:
                self._erase_delay_remaining = int(self.erase_delay_reads)
            else:
                self._reply(bytes([ACK, CRC_REQ]))
            return

        if state == "data-type":
            if frame == bytes([EOT]):
                self.eot_seen = True
                self.state = "done"
                if self.silent_eot or self._step_matches(self.timeout_on_step, "eot", 9):
                    return
                self._reply(bytes([self.eot_byte]))
                self.eot_reply_sent = True
                return
            if frame not in (bytes([STX]), bytes([SOH])):
                self._fail("data-type", frame)
            self._pending_kind = frame[0]
            self.state = "data-frame"
            self._reply(bytes([CRC_REQ]))
            return

        if state == "data-frame":
            kind = self._pending_kind
            payload_len = 1024 if kind == STX else 128
            if len(frame) != 2 + payload_len + 2:
                self._fail("data-frame", frame)
            seq = frame[0]
            complement = frame[1]
            payload = frame[2:2 + payload_len]
            crc = frame[-2:]
            if complement != ((~seq) & 0xFF):
                self._reply(bytes([CAN, CAN]))
                return
            if int.from_bytes(crc, "big") != crc16_xmodem(payload):
                self._reply(bytes([CAN, CAN]))
                return
            block_index = self.blocks_received + 1
            if self.disconnect_on_block == block_index:
                raise serial.SerialException("device disconnected")
            if self.nak_on_block == block_index:
                self._reply(bytes([NAK]))
                return
            if self.can_on_block == block_index:
                self._reply(bytes([CAN, CAN]))
                return
            if self.timeout_on_block == block_index:
                return
            self.blocks_received += 1
            self.seqs.append((seq, complement))
            self.kinds.append(kind)
            self._raw_body.extend(payload)
            self._pending_kind = None
            self.state = "data-type"
            self._reply(bytes([ACK]))
            return

        self._fail("done", frame)

    def _fail(self, state: str, frame: bytes) -> None:
        message = (
            f"FakeBootloader protocol error in state {state!r}: "
            f"unexpected frame {bytes(frame[:16]).hex(' ')} (len {len(frame)})"
        )
        self.protocol_errors.append(message)
        raise AssertionError(message)


class FakeBootloaderSerial:
    """A pyserial.Serial work-alike backed by a FakeBootloader."""

    def __init__(self, bootloader: FakeBootloader):
        self.bootloader = bootloader
        self.dtr = False
        self.rts = False
        self.timeout = 1.0
        self.write_timeout = 1.0
        self.is_open = True
        self.closed = False
        self.tx_log: list[bytes] = []

    def write(self, data: bytes) -> int:
        if self.closed:
            raise serial.SerialException("port is closed")
        data = bytes(data)
        self.tx_log.append(data)
        self.bootloader.handle(data)
        return len(data)

    def read(self, size: int = 1) -> bytes:
        if self.closed:
            raise serial.SerialException("port is closed")
        self.bootloader.poll()
        return self.bootloader._take_rx(size)

    def reset_input_buffer(self) -> None:
        self.bootloader._clear_rx()

    def reset_output_buffer(self) -> None:
        pass

    def flush(self) -> None:
        if self.closed:
            raise serial.SerialException("port is closed")

    def close(self) -> None:
        self.closed = True
        self.is_open = False

    @property
    def in_waiting(self) -> int:
        return len(self.bootloader._rx_for_host)


def make_test_firmware_bin(
    body: bytes,
    *,
    model_id: bytes = b"BFUV32-V2",
    version: bytes | None = b"DM32.01.01.049",
) -> bytes:
    """Build a BFUV32-V2 .bin container with an optional embedded version."""
    data = bytearray(body)
    if version is not None and len(data) >= len(version):
        stock_offset = 0xAB858 - 0xC000
        if len(data) >= stock_offset + len(version):
            offset = stock_offset
        else:
            offset = 0
        data[offset:offset + len(version)] = version
    header = bytearray(b"\xFF" * 0x100)
    header[: len(model_id)] = model_id
    header[0xFD:0x100] = b"END"
    return bytes(header) + bytes(data)
