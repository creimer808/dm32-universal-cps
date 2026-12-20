"""In-process fake DM-32UV used by the test-suite (no hardware or pty)."""

from __future__ import annotations

import struct

from dm32cps import protocol as p
from dm32cps.image import load_data_bytes
from dm32cps.template import base_template


class FakeRadio:
    def __init__(self, template_pages: dict[int, bytes] | None = None, *, firmware="DM32.01.L01.048",
                 codeplug_range=(0x001000, 0x0C8FFF), flip_every=0, wrong_tag=False):
        self.firmware = firmware
        self.codeplug_range = codeplug_range
        self.flip_every = flip_every
        self._flip = 0
        self.read_count = 0
        self.write_log: list[tuple[int, int]] = []
        self.s_written = None
        self.frames_seen: list[bytes] = []
        start, end = codeplug_range
        self.pages: dict[int, bytearray] = {}
        for addr in range(start, end + 1 - p.PAGE + 1, p.PAGE):
            page = bytearray(b"\xff" * p.PAGE)
            page[-1] = p.TAG_FREE
            self.pages[addr] = page
        pages = template_pages
        if pages is None:
            cp = load_data_bytes(bytes(base_template()))
            pages = {tag: bytes(page) for tag, page in cp.pages.items()}
        addrs = list(self.pages)
        for i, (tag, data) in enumerate(sorted(pages.items())):
            page = bytearray(data)
            page[-1] = tag
            self.pages[addrs[i]] = page

    # -- V replies ---------------------------------------------------------
    def _v_reply(self, hint: int, idx: int) -> bytes:
        if hint == 0x40:
            blob = bytes([0x03, 0x4E, 0x2D]) + b"\x00" * 29 + b"\x3f" + b"\x00" * 32
            return b"V\x0d\x40" + blob
        start, end = self.codeplug_range
        vals = {
            1: self.firmware.encode(),
            2: bytes.fromhex("00 00 00 00 00 00 15 a4 00 00 15 a4"),
            3: b"2022-06-27",
            4: b"D1.01.01.004",
            5: b"R1.00.01.001",
            6: struct.pack("<II", 0x201000, 0x264FFF),
            7: struct.pack("<II", 0x0C9000, 0x149FFF),
            8: struct.pack("<II", 0x180000, 0x200FFF),
            9: struct.pack("<II", 0x6DC000, 0xFFFFFF),
            10: struct.pack("<II", start, end),
            11: b"C1.00.01.001",
            13: b"",
            14: struct.pack("<II", 0x150000, 0x175FFF),
            15: struct.pack("<II", 0x278000, 0x6DBFFF),
            16: bytes([0xF0, 0x49, 0x02]),
        }
        payload = vals.get(idx, b"")
        return b"V" + bytes([idx, len(payload)]) + payload

    def _read_mem(self, addr: int, length: int) -> bytes:
        self.read_count += 1
        data = bytearray(b"\xff" * length)
        if 0x278000 <= addr < 0x278004:
            data[: min(4, length)] = b"\x01\x00\x00\x00"[: min(4, length)]
        else:
            for base, page in self.pages.items():
                if base <= addr and addr + length <= base + p.PAGE:
                    off = addr - base
                    data = bytearray(page[off:off + length])
                    break
        if self.flip_every and self.read_count % self.flip_every == 0 and length > 16:
            # emulate CH340 bit-7 corruption on one byte
            i = 7
            if data[i] < 0x80:
                data[i] |= 0x80
        return bytes(data)

    def handle(self, frame: bytes) -> bytes | None:
        self.frames_seen.append(frame)
        if frame == p.PSEARCH:
            return b"\x06DP570UV"
        if frame == p.PASSSTA:
            return b"P\x00\x00"
        if frame == p.SYSINFO:
            return b"\x06"
        if frame == p.G_READ:
            return b"S\x00\x00\x00\x00\x01" + b"\xff" * 256
        if frame == p.PRE_PROGRAM:
            return None
        if frame == p.PROGRAM:
            return b"\x06"
        if frame == p.IDENT:
            return b"\xff" * 8
        if frame == p.ACK:
            return b"\x06"
        if frame and frame[0] == ord("V") and len(frame) == 5:
            return self._v_reply(frame[3], frame[4])
        if frame and frame[0] == ord("R") and len(frame) == 6:
            addr = frame[1] | frame[2] << 8 | frame[3] << 16
            length = frame[4] | frame[5] << 8
            return b"W" + frame[1:6] + self._read_mem(addr, length)
        if frame and frame[0] == ord("W") and len(frame) >= 6:
            addr = frame[1] | frame[2] << 8 | frame[3] << 16
            length = frame[4] | frame[5] << 8
            data = frame[6:6 + length]
            if len(data) != length:
                return None
            if addr in self.pages and length == p.PAGE:
                self.pages[addr] = bytearray(data)
                self.write_log.append((addr, data[-1]))
                return b"\x06"
            return b"\x15"
        if frame and frame[0] == ord("S") and len(frame) >= 262:
            self.s_written = frame[6:262]
            return b"\x06"
        return None


class FakeSerial:
    """A pyserial.Serial work-alike backed by a FakeRadio."""

    def __init__(self, radio: FakeRadio):
        self.radio = radio
        self.out = bytearray()
        self.inbuf = bytearray()
        self.timeout = 0.5
        self.dtr = False
        self.rts = False
        self.is_open = True
        self.tx_log: list[bytes] = []

    def reset_input_buffer(self):
        self.out.clear()

    def reset_output_buffer(self):
        pass

    def flush(self):
        pass

    def write(self, data: bytes) -> int:
        data = bytes(data)
        self.tx_log.append(data)
        self.inbuf.extend(data)
        self._process()
        return len(data)

    def _process(self):
        while self.inbuf:
            buf = self.inbuf
            # fixed-size ASCII / marker commands
            if buf[0] == 0xFF:
                if len(buf) < 5:
                    return
                frame = bytes(buf[:5])
                del buf[:5]
                r = self.radio.handle(frame)
                if r:
                    self.out.extend(r)
                continue
            if buf[:1] in (b"P", b"S", b"G"):
                # PSEARCH/PASSSTA/PASWORD/SYSINFO/PROGRAM are 7 chars; G/S frames use 6 or 262 bytes
                if buf[:1] == b"G":
                    if len(buf) < 6:
                        return
                    frame = bytes(buf[:6]); del buf[:6]
                    r = self.radio.handle(frame)
                    if r: self.out.extend(r)
                    continue
                if buf[:1] == b"S":
                    if len(buf) < 6:
                        return
                    if buf[:2] == b"S\x00":
                        if len(buf) < 262:
                            return
                        frame = bytes(buf[:262]); del buf[:262]
                    else:
                        if len(buf) < 7:
                            return
                        frame = bytes(buf[:7]); del buf[:7]
                    r = self.radio.handle(frame)
                    if r: self.out.extend(r)
                    continue
                if len(buf) < 7:
                    return
                frame = bytes(buf[:7]); del buf[:7]
                r = self.radio.handle(frame)
                if r: self.out.extend(r)
                continue
            if buf[:1] in (b"V", b"R"):
                if len(buf) < 5 and buf[:1] == b"V":
                    return
                if len(buf) < 6 and buf[:1] == b"R":
                    return
                n = 5 if buf[:1] == b"V" else 6
                frame = bytes(buf[:n]); del buf[:n]
                r = self.radio.handle(frame)
                if r: self.out.extend(r)
                continue
            if buf[:1] == b"W":
                if len(buf) < 6:
                    return
                length = buf[4] | buf[5] << 8
                if len(buf) < 6 + length:
                    return
                frame = bytes(buf[:6 + length]); del buf[:6 + length]
                r = self.radio.handle(frame)
                if r: self.out.extend(r)
                continue
            if buf[:1] == b"\x02":
                del buf[:1]
                r = self.radio.handle(b"\x02")
                if r: self.out.extend(r)
                continue
            if buf[:1] == b"\x06":
                del buf[:1]
                r = self.radio.handle(b"\x06")
                if r: self.out.extend(r)
                continue
            # unknown byte: drop it
            del buf[:1]

    def read(self, n: int = 1) -> bytes:
        n = min(n, len(self.out))
        data = bytes(self.out[:n])
        del self.out[:n]
        return data

    def close(self):
        self.is_open = False
