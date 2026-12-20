"""Tests for firmware validation and the DM-32UV bootloader engine."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dm32cps.firmware import (
    ACK,
    CAN,
    CRC_REQ,
    EOT,
    FW_MAX_BODY_LEN,
    FW_MAX_FILE_LEN,
    FW_MODEL_ID,
    FW_STOCK_BODY_LEN,
    FW_STOCK_FILE_LEN,
    NAK,
    PAD_BYTE,
    SOH,
    STX,
    BootloaderSession,
    DataBlockFrame,
    FirmwareError,
    FirmwareFlashError,
    FlashCancelledError,
    build_transfer_plan,
    crc16_xmodem,
    detect_firmware_version,
    extract_firmware_family,
    load_firmware_file,
    validate_firmware_bytes,
)
from tests.fake_bootloader import (
    FakeBootloader,
    FakeBootloaderSerial,
    make_test_firmware_bin,
)


def make_header(
    model_id: bytes = FW_MODEL_ID,
    *,
    end: bytes = b"END",
    pad_byte: int = 0xFF,
) -> bytes:
    header = bytearray([pad_byte] * 0x100)
    header[: len(model_id)] = model_id
    header[0xFD:0x100] = end
    return bytes(header)


def pattern(length: int, seed: int = 17) -> bytes:
    return bytes((i * 37 + seed) & 0xFF for i in range(length))


def make_session(fake: FakeBootloader, **kwargs) -> tuple[BootloaderSession, FakeBootloaderSerial]:
    ser = FakeBootloaderSerial(fake)
    options = dict(
        port="/dev/fake",
        step_timeout=0.05,
        ymodem_timeout=0.05,
        erase_timeout=0.05,
        block_timeout=0.05,
        open_settle=0.0,
        pre_send_delay=0.0,
        init_retries=2,
        ser=ser,
    )
    options.update(kwargs)
    return BootloaderSession(**options), ser


class CrcTests(unittest.TestCase):
    def test_crc16_xmodem_vector(self):
        self.assertEqual(crc16_xmodem(b"123456789"), 0x31C3)
        self.assertEqual(crc16_xmodem(b""), 0)
        # Feeding in chunks with the previous result as init is equivalent.
        part = crc16_xmodem(b"1234")
        self.assertEqual(crc16_xmodem(b"56789", init=part), 0x31C3)


class ValidationTests(unittest.TestCase):
    def test_valid_stock_like_image(self):
        body = pattern(FW_STOCK_BODY_LEN)
        data = make_test_firmware_bin(body)
        image = validate_firmware_bytes(data, filename="DM32_L01_048.bin")
        self.assertEqual(image.model_id, "BFUV32-V2")
        self.assertEqual(image.filename, "DM32_L01_048.bin")
        self.assertEqual(image.file_size, FW_STOCK_FILE_LEN)
        self.assertEqual(image.body_size, FW_STOCK_BODY_LEN)
        self.assertEqual(image.stx_blocks, 840)
        self.assertEqual(image.soh_blocks, 0)
        self.assertEqual(image.total_blocks, 840)
        self.assertEqual(image.detected_version, "DM32.01.01.049")
        self.assertEqual(image.detected_family, "DM32.01")
        self.assertEqual(image.file_sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(image.body_sha256, hashlib.sha256(image.body).hexdigest())
        self.assertEqual(image.warnings, ())

    def test_non_stock_valid_size_warns(self):
        data = make_test_firmware_bin(pattern(1000))
        image = validate_firmware_bytes(data, filename="custom.bin")
        self.assertEqual(image.file_size, 1256)
        self.assertEqual(image.body_size, 1000)
        self.assertEqual(image.stx_blocks, 0)
        self.assertEqual(image.soh_blocks, 8)
        self.assertEqual(image.total_blocks, 8)
        self.assertTrue(any("860416" in w or "stock" in w.lower() for w in image.warnings))

    def test_wrong_model_rejected(self):
        data = make_test_firmware_bin(pattern(512), model_id=b"BF1801-V1")
        with self.assertRaisesRegex(FirmwareError, "model ID|BF1801"):
            validate_firmware_bytes(data)

    def test_partial_end_marker_rejected(self):
        data = make_header(end=b"E\xFF\xFF") + pattern(512)
        with self.assertRaisesRegex(FirmwareError, "END"):
            validate_firmware_bytes(data)
        # Missing N/D entirely must not pass the vendor CPS's OR-bug check.
        data = make_header(end=b"E\x00\x00") + pattern(512)
        with self.assertRaisesRegex(FirmwareError, "END"):
            validate_firmware_bytes(data)

    def test_non_ff_header_padding_rejected(self):
        header = bytearray(make_header())
        header[0x20] = 0x00
        with self.assertRaisesRegex(FirmwareError, "padding"):
            validate_firmware_bytes(bytes(header) + pattern(512))

    def test_elf_rejected(self):
        data = b"\x7fELF" + b"\x00" * 400
        with self.assertRaisesRegex(FirmwareError, "ELF"):
            validate_firmware_bytes(data)

    def test_cps_data_length_rejected(self):
        data = b"\x00" * 659_456
        with self.assertRaisesRegex(FirmwareError, r"\.data|codeplug"):
            validate_firmware_bytes(data)

    def test_empty_body_rejected(self):
        with self.assertRaisesRegex(FirmwareError, "too small"):
            validate_firmware_bytes(make_header())

    def test_blank_first_16_payload_bytes_rejected(self):
        for fill in (b"\x00", b"\xFF"):
            body = fill * 16 + pattern(240)
            data = make_header() + body
            with self.assertRaisesRegex(FirmwareError, "blank|erased"):
                validate_firmware_bytes(data)

    def test_oversized_body_rejected(self):
        body = pattern(FW_MAX_BODY_LEN + 1)
        data = make_header() + body
        self.assertEqual(len(data), FW_MAX_FILE_LEN + 1)
        with self.assertRaisesRegex(FirmwareError, "too large"):
            validate_firmware_bytes(data)

    def test_sha256_match_and_mismatch(self):
        data = make_test_firmware_bin(pattern(1024))
        digest = hashlib.sha256(data).hexdigest()
        image = validate_firmware_bytes(data, expected_sha256=digest.upper())
        self.assertEqual(image.file_sha256, digest)
        with self.assertRaisesRegex(FirmwareError, "SHA-256 mismatch"):
            validate_firmware_bytes(data, expected_sha256="0" * 64)

    def test_embedded_version_and_family_extraction(self):
        for version, family in [
            (b"DM32.01.01.049", "DM32.01"),
            (b"DM32.00.01.048", "DM32.00"),
            (b"DM32.NRF.01.049", "DM32.NRF"),
        ]:
            data = make_test_firmware_bin(pattern(2048), version=version)
            image = validate_firmware_bytes(data, allow_family_mismatch=True)
            self.assertEqual(image.detected_version, version.decode())
            self.assertEqual(image.detected_family, family)
        # Full-body scan finds a version away from any known stock offset.
        body = bytearray(pattern(4096))
        body[2000:2000 + 14] = b"DM32.00.01.048"
        self.assertEqual(detect_firmware_version(bytes(body)), "DM32.00.01.048")
        self.assertIsNone(detect_firmware_version(pattern(1024)))
        self.assertEqual(extract_firmware_family("DM32.01.L01.048"), "DM32.01")
        self.assertEqual(extract_firmware_family("DM32.NRF.01.049"), "DM32.NRF")
        self.assertIsNone(extract_firmware_family(None))
        self.assertIsNone(extract_firmware_family("garbage"))

    def test_family_mismatch_blocked_and_overridable(self):
        data = make_test_firmware_bin(pattern(2048), version=b"DM32.00.01.048")
        with self.assertRaisesRegex(FirmwareError, "family|mismatch"):
            validate_firmware_bytes(data, current_firmware="DM32.01.L01.048")
        image = validate_firmware_bytes(
            data,
            current_firmware="DM32.01.L01.048",
            allow_family_mismatch=True,
        )
        self.assertEqual(image.detected_family, "DM32.00")
        self.assertTrue(any("DM32.00" in w and "DM32.01" in w for w in image.warnings))
        # NRF family also blocked against DM32.01.
        nrf = make_test_firmware_bin(pattern(2048), version=b"DM32.NRF.01.049")
        with self.assertRaisesRegex(FirmwareError, "family|mismatch"):
            validate_firmware_bytes(nrf, current_firmware="DM32.01.L01.048")
        # Same family is accepted without warnings.
        same = make_test_firmware_bin(pattern(2048), version=b"DM32.01.02.050")
        ok = validate_firmware_bytes(same, current_firmware="DM32.01.L01.048")
        self.assertEqual(ok.detected_family, "DM32.01")

    def test_untagged_version_warns_but_validates(self):
        data = make_test_firmware_bin(pattern(2048), version=None)
        image = validate_firmware_bytes(data, current_firmware="DM32.01.L01.048")
        self.assertIsNone(image.detected_version)
        self.assertIsNone(image.detected_family)
        self.assertTrue(any("version" in w.lower() for w in image.warnings))

    def test_load_firmware_file(self):
        data = make_test_firmware_bin(pattern(2048))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "firmware_test.bin")
            with open(path, "wb") as handle:
                handle.write(data)
            image = load_firmware_file(path)
            self.assertEqual(image.path, path)
            self.assertEqual(image.filename, "firmware_test.bin")
            self.assertEqual(image.body_size, 2048)
            with self.assertRaises(FirmwareError):
                load_firmware_file(os.path.join(tmp, "missing.bin"))


class TransferPlanTests(unittest.TestCase):
    def test_block0_layout_exact(self):
        body = pattern(1234)
        data = make_test_firmware_bin(body, version=None)
        image = validate_firmware_bytes(bytes(data), filename="DM32_L01_048_20250821.bin")
        plan = build_transfer_plan(image)
        expected_payload = (
            b"DM32_L01_048_20250821.bin\x00" + str(image.body_size).encode("ascii")
        ).ljust(128, b"\x00")
        self.assertEqual(plan.block0_name, "DM32_L01_048_20250821.bin")
        self.assertEqual(plan.block0_payload, expected_payload)
        self.assertEqual(len(plan.block0_frame), 132)
        self.assertEqual(plan.block0_frame[:2], b"\x00\xFF")
        self.assertEqual(plan.block0_frame[2:130], expected_payload)
        expected_crc = crc16_xmodem(expected_payload).to_bytes(2, "big")
        self.assertEqual(plan.block0_frame[130:132], expected_crc)

    def test_block0_long_filename_truncated(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="x" * 180 + ".bin")
        plan = build_transfer_plan(image)
        self.assertLessEqual(len(plan.block0_name), 100)
        self.assertEqual(len(plan.block0_payload), 128)
        name, _sep, size_part = plan.block0_payload.partition(b"\x00")
        self.assertEqual(name, plan.block0_name.encode("ascii"))
        self.assertEqual(int(size_part.split(b"\x00", 1)[0]), image.body_size)

    def test_stock_plan_is_840_stx_blocks(self):
        body = pattern(FW_STOCK_BODY_LEN)
        data = make_test_firmware_bin(body)
        image = validate_firmware_bytes(data, filename="stock.bin")
        plan = build_transfer_plan(image)
        self.assertEqual(len(plan.data_blocks), 840)
        self.assertTrue(all(block.kind == STX for block in plan.data_blocks))
        self.assertTrue(all(len(block.frame) == 1028 for block in plan.data_blocks))
        first = plan.data_blocks[0]
        self.assertEqual(first.index, 1)
        self.assertEqual(first.seq, 1)
        self.assertEqual(first.frame[0:2], bytes([1, 0xFE]))
        self.assertEqual(first.frame[2:6], image.body[0:4])
        self.assertEqual(
            int.from_bytes(first.frame[-2:], "big"),
            crc16_xmodem(first.frame[2:-2]),
        )
        block_256 = plan.data_blocks[255]
        self.assertEqual(block_256.index, 256)
        self.assertEqual(block_256.seq, 0)
        self.assertEqual(block_256.frame[0:2], bytes([0x00, 0xFF]))
        block_840 = plan.data_blocks[-1]
        self.assertEqual(block_840.seq, 840 & 0xFF)

    def test_tail_switches_to_soh_padded_1a(self):
        body = pattern(1024 + 200)
        data = make_test_firmware_bin(body, version=None)
        image = validate_firmware_bytes(data, filename="tail.bin")
        plan = build_transfer_plan(image)
        self.assertEqual(len(plan.data_blocks), 3)
        self.assertEqual([b.kind for b in plan.data_blocks], [STX, SOH, SOH])
        self.assertEqual([b.seq for b in plan.data_blocks], [1, 2, 3])
        self.assertEqual([b.index for b in plan.data_blocks], [1, 2, 3])
        self.assertTrue(all(b.index >= 1 for b in plan.data_blocks))
        self.assertEqual(len(plan.data_blocks[1].frame), 132)
        self.assertEqual(len(plan.data_blocks[2].frame), 132)
        tail = image.body[1024:]
        first_soh_payload = plan.data_blocks[1].frame[2:-2]
        second_soh_payload = plan.data_blocks[2].frame[2:-2]
        self.assertEqual(first_soh_payload, tail[:128])
        self.assertEqual(second_soh_payload, tail[128:] + bytes([PAD_BYTE]) * 56)
        self.assertEqual(
            int.from_bytes(plan.data_blocks[2].frame[-2:], "big"),
            crc16_xmodem(second_soh_payload),
        )
        self.assertEqual(
            plan.data_blocks[2].frame[1], (~3) & 0xFF
        )

    def test_sequence_wrap_ff_to_00(self):
        body = pattern(260 * 1024 + 200)
        data = make_test_firmware_bin(body, version=None)
        image = validate_firmware_bytes(data, filename="wrap.bin")
        self.assertEqual(image.stx_blocks, 260)
        self.assertEqual(image.soh_blocks, 2)
        self.assertEqual(image.total_blocks, 262)
        plan = build_transfer_plan(image)
        self.assertEqual(len(plan.data_blocks), 262)
        self.assertEqual(plan.data_blocks[254].seq, 0xFF)
        self.assertEqual(plan.data_blocks[254].frame[:2], bytes([0xFF, 0x00]))
        self.assertEqual(plan.data_blocks[255].seq, 0x00)
        self.assertEqual(plan.data_blocks[255].frame[:2], bytes([0x00, 0xFF]))
        self.assertEqual(plan.data_blocks[256].seq, 0x01)
        self.assertEqual(plan.data_blocks[256].frame[1], 0xFE)
        self.assertEqual(plan.data_blocks[-1].seq, 262 & 0xFF)
        self.assertEqual(plan.data_blocks[-1].kind, SOH)


class BootloaderFlashTests(unittest.TestCase):
    def test_happy_path_wrap_and_soh_tail(self):
        body_size = 260 * 1024 + 200
        raw_body = pattern(body_size)
        data = make_test_firmware_bin(raw_body)
        image = validate_firmware_bytes(data, filename="wrap_test.bin")
        expected_body = image.body
        plan = build_transfer_plan(image)
        fake = FakeBootloader()
        progress: list[tuple[str, int, int]] = []
        phases: list[tuple[str, bool]] = []
        trace: list[tuple[str, bytes]] = []
        session, ser = make_session(
            fake,
            progress=lambda m, c, t: progress.append((m, c, t)),
            on_phase=lambda p, t: phases.append((p, t)),
            trace=lambda d, b: trace.append((d, b)),
        )

        with session:
            result = session.flash(image)

        self.assertEqual(result.model_id, "BFUV32-V2")
        self.assertEqual(result.blocks_sent, 262)
        self.assertEqual(result.bytes_sent, body_size)
        self.assertGreaterEqual(result.erase_seconds, 0.0)
        self.assertGreaterEqual(result.total_seconds, result.erase_seconds)
        self.assertEqual(result.eot_reply, bytes([0x43]))
        self.assertTrue(ser.dtr)
        self.assertTrue(ser.rts)
        self.assertTrue(fake.erased)
        self.assertEqual(fake.received_body, expected_body)
        self.assertEqual(fake.block0_name, "wrap_test.bin")
        self.assertEqual(fake.block0_body_size, body_size)
        self.assertEqual(fake.blocks_received, 262)
        # Sequence wrap FF -> 00 with complement FF.
        self.assertEqual(fake.seqs[254], (0xFF, 0x00))
        self.assertEqual(fake.seqs[255], (0x00, 0xFF))
        self.assertEqual(fake.kinds[:260], [STX] * 260)
        self.assertEqual(fake.kinds[260:], [SOH, SOH])
        self.assertEqual(fake.protocol_errors, [])

        self.assertEqual(phases, [("erase", True), ("write", True), ("finish", True)])
        self.assertEqual(len(progress), 262)
        self.assertEqual(progress[0], ("Writing firmware", 1, 262))
        self.assertEqual(progress[-1], ("Writing firmware", 262, 262))
        self.assertTrue(any(direction == "TX" for direction, _ in trace))
        self.assertTrue(any(direction == "RX" for direction, _ in trace))

        expected_tx = [
            b"\x52",
            b"\x4D\x00\x00\x00\x01",
            b"\x06",
            b"\x45\x00\x00\x00\x00",
            b"\x31",
            b"\x01",
            plan.block0_frame,
        ]
        for block in plan.data_blocks:
            expected_tx.append(bytes([block.kind]))
            expected_tx.append(block.frame)
        expected_tx.append(bytes([EOT]))
        self.assertEqual(ser.tx_log, expected_tx)

    def test_silent_eot_still_succeeds(self):
        body = pattern(1500)
        data = make_test_firmware_bin(body, version=None)
        image = validate_firmware_bytes(data, filename="silent_eot.bin")
        fake = FakeBootloader(silent_eot=True)
        session, _ser = make_session(fake)
        with session:
            result = session.flash(image)
        self.assertEqual(result.eot_reply, b"")
        self.assertTrue(fake.eot_seen)
        self.assertEqual(fake.received_body, image.body)

    def test_eot_ignores_reply_value(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="eot.bin")
        fake = FakeBootloader(eot_byte=0x06)
        session, _ser = make_session(fake)
        with session:
            result = session.flash(image)
        self.assertEqual(result.eot_reply, b"\x06")

    def test_silent_radio_timeout_at_init(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="silent.bin")
        fake = FakeBootloader(silent=True)
        session, ser = make_session(fake, step_timeout=0.02, init_retries=2)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertEqual(err.step, "init")
        self.assertFalse(err.radio_touched)
        self.assertIsNone(err.block_index)
        self.assertEqual(err.received, b"")
        self.assertEqual(ser.tx_log, [b"\x52", b"\x52"])
        self.assertFalse(fake.erased)

    def test_init_reads_past_stray_bytes_up_to_eight(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="stray.bin")
        fake = FakeBootloader()
        fake.stray_on_init = b"\x00\x01\x02\x03\x04\x05\x7f\x80"  # 8 stray bytes, then ACK
        session, _ser = make_session(fake, init_retries=1)
        with session:
            result = session.flash(image)
        self.assertEqual(result.blocks_sent, image.total_blocks)
        self.assertTrue(fake.erased)

    def test_init_fails_with_nine_stray_bytes(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="stray9.bin")
        fake = FakeBootloader()
        fake.stray_on_init = b"\x00\x01\x02\x03\x04\x05\x7f\x80\x81"  # 9 stray bytes, no ACK
        session, _ser = make_session(fake, init_retries=1, step_timeout=0.02)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        self.assertEqual(ctx.exception.step, "init")
        self.assertFalse(ctx.exception.radio_touched)
        self.assertFalse(fake.erased)

    def test_wrong_model_id_aborts_before_erase(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="model.bin")
        fake = FakeBootloader(model_id=b"BF1801-V1")
        session, _ser = make_session(fake)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertEqual(err.step, "model-id")
        self.assertFalse(err.radio_touched)
        self.assertEqual(err.received, b"BF1801-V1")
        self.assertEqual(err.recovery_hint, "")
        self.assertFalse(fake.erased)

    def test_bad_step2_reply_aborts_before_erase(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="step2.bin")
        fake = FakeBootloader(bad_step2=True)
        session, _ser = make_session(fake)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertEqual(err.step, "model-query")
        self.assertFalse(err.radio_touched)
        self.assertEqual(err.received, b"M\x01\x00")
        self.assertFalse(fake.erased)

    def test_timeout_at_step5_and_step6_before_erase(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="step5.bin")
        for step_name in ("start-ymodem", "soh-block0"):
            fake = FakeBootloader(timeout_on_step=step_name)
            session, _ser = make_session(fake, ymodem_timeout=0.02)
            with session:
                with self.assertRaises(FirmwareFlashError) as ctx:
                    session.flash(image)
            err = ctx.exception
            self.assertEqual(err.step, step_name)
            self.assertFalse(err.radio_touched)
            self.assertFalse(fake.erased)

    def test_erase_timeout_is_touched_and_has_recovery_hint(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="erase.bin")
        fake = FakeBootloader(timeout_on_step="block0-erase")
        session, _ser = make_session(fake, erase_timeout=0.02)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertEqual(err.step, "block0-erase")
        self.assertTrue(err.radio_touched)
        self.assertTrue(fake.erased)
        self.assertIn("SK1 + PTT", err.recovery_hint)
        self.assertIn("SK1 + PTT", str(err))

    def test_erase_delay_reads_causes_erase_timeout(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="erase_delay.bin")
        fake = FakeBootloader(erase_delay_reads=100_000)
        session, _ser = make_session(fake, erase_timeout=0.02)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertEqual(err.step, "block0-erase")
        self.assertTrue(err.radio_touched)
        self.assertIn("SK1 + PTT", err.recovery_hint)

    def test_nak_on_block5(self):
        data = make_test_firmware_bin(pattern(6 * 1024), version=None)
        image = validate_firmware_bytes(data, filename="nak.bin")
        fake = FakeBootloader(nak_on_block=5)
        session, _ser = make_session(fake)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertEqual(err.step, "data-blocks")
        self.assertTrue(err.radio_touched)
        self.assertEqual(err.block_index, 5)
        self.assertEqual(err.received, bytes([NAK]))
        self.assertIn("NAK", str(err))
        self.assertIn("SK1 + PTT", err.recovery_hint)
        self.assertTrue(fake.erased)
        self.assertEqual(fake.blocks_received, 4)

    def test_can_on_block3(self):
        data = make_test_firmware_bin(pattern(5 * 1024), version=None)
        image = validate_firmware_bytes(data, filename="can.bin")
        fake = FakeBootloader(can_on_block=3)
        session, _ser = make_session(fake)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertEqual(err.step, "data-blocks")
        self.assertTrue(err.radio_touched)
        self.assertEqual(err.block_index, 3)
        self.assertEqual(err.received[0], CAN)
        self.assertIn("CAN", str(err))
        self.assertIn("SK1 + PTT", err.recovery_hint)
        self.assertEqual(fake.blocks_received, 2)

    def test_disconnect_on_block4_wrapped_and_touched(self):
        data = make_test_firmware_bin(pattern(6 * 1024), version=None)
        image = validate_firmware_bytes(data, filename="unplug.bin")
        fake = FakeBootloader(disconnect_on_block=4)
        session, _ser = make_session(fake)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertIsInstance(err, FirmwareFlashError)
        self.assertEqual(err.step, "data-blocks")
        self.assertTrue(err.radio_touched)
        self.assertEqual(err.block_index, 4)
        self.assertEqual(err.received, b"")
        self.assertIn("SK1 + PTT", err.recovery_hint)
        self.assertIn("disconnected", str(err).lower())
        self.assertTrue(fake.erased)

    def test_timeout_on_block2(self):
        data = make_test_firmware_bin(pattern(4 * 1024), version=None)
        image = validate_firmware_bytes(data, filename="block_timeout.bin")
        fake = FakeBootloader(timeout_on_block=2)
        session, _ser = make_session(fake, block_timeout=0.02)
        with session:
            with self.assertRaises(FirmwareFlashError) as ctx:
                session.flash(image)
        err = ctx.exception
        self.assertEqual(err.step, "data-blocks")
        self.assertTrue(err.radio_touched)
        self.assertEqual(err.block_index, 2)
        self.assertEqual(err.received, b"")
        self.assertIn("Timed out", str(err))
        self.assertIn("SK1 + PTT", err.recovery_hint)

    def test_cancel_before_block0_at_every_pre_erase_step(self):
        data = make_test_firmware_bin(pattern(512), version=None)
        image = validate_firmware_bytes(data, filename="cancel.bin")
        # Seven cancellation checkpoints: before steps 1..6 and before Block 0.
        for cancel_at in range(1, 8):
            with self.subTest(cancel_at=cancel_at):
                fake = FakeBootloader()
                session, ser = make_session(fake)
                calls = []

                def cancel_check():
                    calls.append(1)
                    return len(calls) >= cancel_at

                with session:
                    with self.assertRaises(FlashCancelledError) as ctx:
                        session.flash(image, cancel_check=cancel_check)
                err = ctx.exception
                self.assertIsInstance(err, FirmwareFlashError)
                self.assertFalse(err.radio_touched)
                self.assertEqual(err.recovery_hint, "")
                self.assertEqual(len(calls), cancel_at)
                self.assertFalse(fake.erased)
                self.assertEqual(fake.received_body, b"")
                self.assertEqual(len(ser.tx_log), cancel_at - 1)
                self.assertNotIn(b"\x00\xFF", ser.tx_log)

    def test_cancel_after_block0_is_ignored(self):
        data = make_test_firmware_bin(pattern(2200), version=None)
        image = validate_firmware_bytes(data, filename="cancel_after.bin")
        fake = FakeBootloader()
        cancelled = {"flag": False}
        checks = []

        def on_phase(phase, touched):
            if phase == "erase" and touched:
                cancelled["flag"] = True

        def cancel_check():
            checks.append(1)
            return cancelled["flag"]

        session, _ser = make_session(
            fake,
            on_phase=on_phase,
            progress=lambda *args: None,
        )
        with session:
            result = session.flash(image, cancel_check=cancel_check)
        self.assertTrue(cancelled["flag"])
        self.assertEqual(result.blocks_sent, image.total_blocks)
        self.assertTrue(fake.erased)
        self.assertEqual(fake.received_body, image.body)
        # No cancellation polling once Block 0 has been transmitted.
        self.assertEqual(len(checks), 7)

    def test_owned_port_is_closed_on_success_and_failure(self):
        data = make_test_firmware_bin(pattern(2200), version=None)
        image = validate_firmware_bytes(data, filename="owned.bin")
        for disconnect in (None, 2):
            with self.subTest(disconnect=disconnect):
                fake = FakeBootloader(disconnect_on_block=disconnect)
                ser = FakeBootloaderSerial(fake)
                with mock.patch("dm32cps.firmware.serial.Serial", return_value=ser):
                    session = BootloaderSession(
                        "/dev/fake",
                        step_timeout=0.05,
                        ymodem_timeout=0.05,
                        erase_timeout=0.05,
                        block_timeout=0.05,
                        open_settle=0.0,
                        pre_send_delay=0.0,
                    )
                    if disconnect is None:
                        with session:
                            session.flash(image)
                    else:
                        with self.assertRaises(FirmwareFlashError):
                            with session:
                                session.flash(image)
                self.assertTrue(ser.closed)

    def test_explicit_close_closes_injected_serial(self):
        fake = FakeBootloader()
        ser = FakeBootloaderSerial(fake)
        session = BootloaderSession(ser=ser, open_settle=0.0)
        session.open()
        self.assertTrue(ser.dtr)
        self.assertTrue(ser.rts)
        session.close()
        self.assertTrue(ser.closed)
        self.assertIsNone(session.ser)

    def test_refuses_unplanned_frame(self):
        fake = FakeBootloader()
        session, ser = make_session(fake)
        session.open()
        with self.assertRaises(FirmwareError):
            session._send_frame(b"\x99\x99")
        self.assertEqual(ser.tx_log, [])
        session.close()


if __name__ == "__main__":
    unittest.main()
