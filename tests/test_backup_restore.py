"""Tests for full-page backup comparison, calibration-guarded restore & CLI."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dm32cps import cli
from dm32cps import protocol as p
from dm32cps.backup import (
    CALIBRATION_CONFIRM_TOKEN, RadioBackup, RestorePlan, compare_backup_with_radio,
    execute_backup_restore, plan_backup_restore, read_full_backup,
)
from dm32cps.image import load_data_bytes
from dm32cps.radio import Dm32Radio
from dm32cps.template import base_template
from tests.fake_radio import FakeRadio, FakeSerial


def make_page(tag: int, fill: int = 0x11) -> bytes:
    body = bytearray(bytes([fill]) * (p.PAGE - 1))
    body.append(tag)
    return bytes(body)


def template_pages() -> dict[int, bytes]:
    cp = load_data_bytes(bytes(base_template()))
    pages = {tag: bytes(data) for tag, data in cp.pages.items()}
    pages[0x02] = make_page(0x02, 0x22)
    pages[0x69] = make_page(0x69, 0x33)
    pages[0x0A] = make_page(0x0A, 0x44)
    pages[0x43] = make_page(0x43, 0x55)
    return pages


class FastRadio(Dm32Radio):
    """Dm32Radio without the per-frame pre-send delay (tests only)."""

    def _send(self, frame: bytes, *, delay: bool = False) -> None:
        super()._send(frame, delay=False)


def make_radio(fake: FakeRadio) -> Dm32Radio:
    radio = FastRadio("/dev/fake", min_copies=2, max_copies=5)
    radio.ser = FakeSerial(fake)
    radio.port = "/dev/fake"
    return radio


def find_addr(fake: FakeRadio, tag: int) -> int:
    for addr, page in fake.pages.items():
        if page[-1] == tag:
            return addr
    raise AssertionError(f"tag {tag:#x} not on fake radio")


def free_addr(fake: FakeRadio, *, exclude: set[int] | None = None) -> int:
    exclude = exclude or set()
    for addr, page in fake.pages.items():
        if page[-1] == p.TAG_FREE and addr not in exclude:
            return addr
    raise AssertionError("no free page on fake radio")


def read_backup(pages: dict[int, bytes] | None = None) -> RadioBackup:
    fake = FakeRadio(template_pages() if pages is None else pages)
    radio = make_radio(fake)
    try:
        return read_full_backup(radio)
    finally:
        radio.close()


def run_cli(argv: list[str], fake: FakeRadio) -> tuple[int, str, str]:
    def factory(port=None, *, progress=None, **kwargs):
        radio = FastRadio(
            port or "/dev/fake", min_copies=2, max_copies=5, progress=progress
        )
        radio.ser = FakeSerial(fake)
        radio.port = port or "/dev/fake"
        return radio

    out, err = io.StringIO(), io.StringIO()
    with mock.patch("dm32cps.cli.Dm32Radio", factory):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


class WritePageCalibrationGuardTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeRadio(template_pages())
        self.radio = make_radio(self.fake)
        self.addCleanup(self.radio.close)
        self.radio.open()
        self.radio.identify()
        self.radio.enter_program_mode()
        self.addr02 = find_addr(self.fake, 0x02)
        self.addr69 = find_addr(self.fake, 0x69)

    def test_write_page_rejects_calibration_tags_by_default(self):
        for tag, addr in ((0x02, self.addr02), (0x69, self.addr69)):
            data = bytearray(self.fake.pages[addr])
            data[0] ^= 0xFF
            data[-1] = tag
            before = bytes(self.fake.pages[addr])
            with self.assertRaises(p.ProtocolError):
                self.radio.write_page(addr, bytes(data))
            self.assertEqual(bytes(self.fake.pages[addr]), before)
        self.assertEqual(self.fake.write_log, [])

    def test_write_page_allow_calibration_true_writes_and_verifies(self):
        data = bytearray(self.fake.pages[self.addr02])
        data[0:4] = b"\xaa\xbb\xcc\xdd"
        self.radio.write_page(self.addr02, bytes(data), allow_calibration=True)
        self.assertEqual(bytes(self.fake.pages[self.addr02]), bytes(data))
        self.assertEqual(self.fake.write_log, [(self.addr02, 0x02)])
        self.assertEqual(self.radio.stats["pages written"], 1)

    def test_allow_calibration_still_enforces_alignment_size_and_bounds(self):
        data = bytes(self.fake.pages[self.addr02])
        with self.assertRaises(p.ProtocolError):
            self.radio.write_page(self.addr02, data[:-1], allow_calibration=True)
        with self.assertRaises(p.ProtocolError):
            self.radio.write_page(self.addr02 + 1, data, allow_calibration=True)
        with self.assertRaises(p.ProtocolError):
            self.radio.write_page(0x0, data, allow_calibration=True)
        self.assertEqual(self.fake.write_log, [])

    def test_allow_calibration_still_checks_ack(self):
        class NakRadio(FakeRadio):
            def handle(self, frame):
                if frame[:1] == b"W":
                    return b"\x15"
                return super().handle(frame)

        fake = NakRadio(template_pages())
        addr = find_addr(fake, 0x02)
        radio = make_radio(fake)
        self.addCleanup(radio.close)
        radio.open()
        radio.identify()
        radio.enter_program_mode()
        with self.assertRaises(p.ProtocolError):
            radio.write_page(addr, bytes(fake.pages[addr]), allow_calibration=True)
        self.assertEqual(fake.write_log, [])


class CompareBackupTests(unittest.TestCase):
    def setUp(self):
        self.backup = read_backup(template_pages())
        self.fake = FakeRadio(template_pages())

        self.addr04 = find_addr(self.fake, 0x04)
        live04 = self.fake.pages[self.addr04]
        live04[0x10] ^= 0xFF
        live04[0x20] ^= 0xFF
        live04[0x30] ^= 0xFF

        self.addr12 = find_addr(self.fake, 0x12)
        self.fake.pages[self.addr12] = bytearray(b"\xff" * p.PAGE)

        self.extra_addr = free_addr(self.fake, exclude={self.addr12})
        self.fake.pages[self.extra_addr] = bytearray(make_page(0x68, 0x55))

        self.radio = make_radio(self.fake)
        self.addCleanup(self.radio.close)
        self.comp = compare_backup_with_radio(self.radio, self.backup)

    def test_compare_identifies_enters_program_mode_and_never_writes(self):
        self.assertIsNotNone(self.radio.info)
        self.assertTrue(self.radio.in_program_mode)
        self.assertEqual(self.fake.write_log, [])
        self.assertFalse(any(f[:1] == b"W" for f in self.fake.frames_seen))

    def test_compare_statuses_categories_and_diff_counts(self):
        by_tag = {d.tag: d for d in self.comp.pages}
        self.assertEqual(by_tag[0x02].category, "calibration")
        self.assertEqual(by_tag[0x02].status, "same")
        self.assertEqual(by_tag[0x02].diff_bytes, 0)

        self.assertEqual(by_tag[0x04].category, "codeplug")
        self.assertEqual(by_tag[0x04].status, "different")
        self.assertEqual(by_tag[0x04].diff_bytes, 3)
        self.assertEqual(by_tag[0x04].radio_address, self.addr04)
        self.assertEqual(by_tag[0x04].backup_address, self.backup.addresses[0x04])

        self.assertEqual(by_tag[0x12].category, "codeplug")
        self.assertEqual(by_tag[0x12].status, "missing_on_radio")
        self.assertIsNone(by_tag[0x12].radio_address)
        self.assertEqual(by_tag[0x12].backup_address, self.addr12)

        self.assertEqual(by_tag[0x68].category, "other")
        self.assertEqual(by_tag[0x68].status, "extra_on_radio")
        self.assertIsNone(by_tag[0x68].backup_address)
        self.assertEqual(by_tag[0x68].radio_address, self.extra_addr)

        self.assertFalse(self.comp.calibration_differs)
        self.assertEqual(self.comp.free_pages, len(self.comp.free_addresses))
        self.assertIn(self.addr12, self.comp.free_addresses)
        self.assertEqual(self.comp.radio_pages[0x02], self.backup.pages[0x02])
        self.assertEqual(self.comp.radio_addresses[0x02], find_addr(self.fake, 0x02))
        self.assertNotIn(0x68, self.comp.radio_pages)

        self.assertIn(0x02, {d.tag for d in self.comp.calibration_pages})
        self.assertIn(0x04, {d.tag for d in self.comp.codeplug_pages})
        self.assertIn(0x68, {d.tag for d in self.comp.other_pages})

        summary = self.comp.summary()
        self.assertIn("Codeplug pages", summary)
        self.assertIn("Other pages", summary)
        self.assertIn("Calibration pages", summary)
        self.assertIn("differs (3 bytes)", summary)
        self.assertIn("missing on radio", summary)
        self.assertIn("extra on radio", summary)
        self.assertIn("Calibration pages match the backup.", summary)

    def test_calibration_differs_when_live_calibration_changes(self):
        addr02 = find_addr(self.fake, 0x02)
        self.fake.pages[addr02][5] ^= 0x01
        radio = make_radio(self.fake)
        self.addCleanup(radio.close)
        comp = compare_backup_with_radio(radio, self.backup)
        by_tag = {d.tag: d for d in comp.pages}
        self.assertEqual(by_tag[0x02].status, "different")
        self.assertEqual(by_tag[0x02].diff_bytes, 1)
        self.assertTrue(comp.calibration_differs)
        self.assertIn("CALIBRATION PAGES DIFFER", comp.summary())
        self.assertEqual(self.fake.write_log, [])

    def test_extra_live_calibration_page_is_read_and_classified(self):
        base = template_pages()
        del base[0x69]
        backup = read_backup(base)
        fake = FakeRadio(template_pages())
        radio = make_radio(fake)
        self.addCleanup(radio.close)
        comp = compare_backup_with_radio(radio, backup)
        by_tag = {d.tag: d for d in comp.pages}
        self.assertEqual(by_tag[0x69].status, "extra_on_radio")
        self.assertEqual(by_tag[0x69].category, "calibration")
        self.assertIn(0x69, comp.radio_pages)
        self.assertEqual(comp.radio_pages[0x69], fake.pages[find_addr(fake, 0x69)])
        self.assertFalse(comp.calibration_differs)


class PlanAndExecuteTests(unittest.TestCase):
    def setUp(self):
        self.backup = read_backup(template_pages())
        self.fake = FakeRadio(template_pages())

        self.addr04 = find_addr(self.fake, 0x04)
        live04 = self.fake.pages[self.addr04]
        live04[0x10] ^= 0xFF
        live04[0x20] ^= 0xFF
        live04[0x30] ^= 0xFF

        self.addr0A = find_addr(self.fake, 0x0A)
        self.fake.pages[self.addr0A][0x15] ^= 0xFF

        self.addr12 = find_addr(self.fake, 0x12)
        self.fake.pages[self.addr12] = bytearray(b"\xff" * p.PAGE)

        self.addr02 = find_addr(self.fake, 0x02)
        self.addr69 = find_addr(self.fake, 0x69)
        self.fake.pages[self.addr02][0x40] ^= 0x0F
        self.fake.pages[self.addr69][0x41] ^= 0x0F

        self.radio = make_radio(self.fake)
        self.addCleanup(self.radio.close)
        self.comp = compare_backup_with_radio(self.radio, self.backup)

    def test_default_plan_skips_calibration_and_orders_pages(self):
        plan = plan_backup_restore(self.radio, self.backup, comparison=self.comp)
        self.assertFalse(plan.includes_calibration)
        self.assertIn(0x02, plan.skipped_calibration)
        self.assertIn(0x69, plan.skipped_calibration)
        self.assertTrue(all(it.tag not in p.CALIBRATION_TAGS for it in plan.items))
        self.assertEqual([it.tag for it in plan.items], [0x04, 0x12, 0x0A])

        items = {it.tag: it for it in plan.items}
        self.assertEqual(items[0x04].category, "codeplug")
        self.assertEqual(items[0x04].kind, "update")
        self.assertEqual(items[0x04].address, self.addr04)
        self.assertEqual(items[0x04].diff_bytes, 3)

        self.assertEqual(items[0x12].category, "codeplug")
        self.assertEqual(items[0x12].kind, "new")
        self.assertEqual(items[0x12].address, self.comp.free_addresses[0])
        self.assertEqual(items[0x12].data, self.backup.pages[0x12])

        self.assertEqual(items[0x0A].category, "other")
        self.assertEqual(items[0x0A].kind, "update")
        self.assertEqual(items[0x0A].diff_bytes, 1)

        self.assertIn(0x03, plan.skipped_identical)
        self.assertIn("calibration", plan.summary().lower())

    def test_codeplug_only_plan_excludes_other_pages(self):
        plan = plan_backup_restore(
            self.radio, self.backup, comparison=self.comp, include_other_pages=False
        )
        self.assertEqual([it.tag for it in plan.items], [0x04, 0x12])

    def test_missing_pages_raise_when_no_free_pages_left(self):
        comp = replace(self.comp, free_addresses=[], free_pages=0)
        with self.assertRaises(p.ProtocolError):
            plan_backup_restore(self.radio, self.backup, comparison=comp)

    def test_include_calibration_requires_exact_token(self):
        with self.assertRaises(ValueError):
            plan_backup_restore(
                self.radio, self.backup, comparison=self.comp,
                include_calibration=True,
            )
        with self.assertRaises(ValueError):
            plan_backup_restore(
                self.radio, self.backup, comparison=self.comp,
                include_calibration=True, confirm_calibration_token="restore calibration",
            )

    def test_include_calibration_rejects_model_mismatch(self):
        bad = RadioBackup(
            firmware=self.backup.firmware, model="OTHER-MODEL",
            codeplug_range=self.backup.codeplug_range,
            pages=dict(self.backup.pages), addresses=dict(self.backup.addresses),
        )
        with self.assertRaises(p.ProtocolError):
            plan_backup_restore(
                self.radio, bad, comparison=self.comp,
                include_calibration=True,
                confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
            )

    def test_include_calibration_empty_backup_model_is_allowed(self):
        no_model = RadioBackup(
            firmware=self.backup.firmware, model="",
            codeplug_range=self.backup.codeplug_range,
            pages=dict(self.backup.pages), addresses=dict(self.backup.addresses),
        )
        plan = plan_backup_restore(
            self.radio, no_model, comparison=self.comp,
            include_calibration=True,
            confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
        )
        self.assertEqual(
            [it.tag for it in plan.items], [0x04, 0x12, 0x0A, 0x02, 0x69]
        )

    def test_include_calibration_plans_differing_calibration_last(self):
        plan = plan_backup_restore(
            self.radio, self.backup, comparison=self.comp,
            include_calibration=True,
            confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
        )
        self.assertTrue(plan.includes_calibration)
        self.assertEqual(plan.skipped_calibration, [])
        self.assertEqual(
            [it.tag for it in plan.items], [0x04, 0x12, 0x0A, 0x02, 0x69]
        )
        items = {it.tag: it for it in plan.items}
        for tag, addr in ((0x02, self.addr02), (0x69, self.addr69)):
            self.assertEqual(items[tag].category, "calibration")
            self.assertEqual(items[tag].kind, "update")
            self.assertEqual(items[tag].address, addr)
            self.assertEqual(items[tag].data, self.backup.pages[tag])
            self.assertEqual(items[tag].diff_bytes, 1)
        self.assertIn("calibration", plan.summary().lower())

    def test_include_calibration_skips_identical_pages(self):
        fake = FakeRadio(template_pages())
        radio = make_radio(fake)
        self.addCleanup(radio.close)
        comp = compare_backup_with_radio(radio, self.backup)
        # Everything is identical: no calibration pages must be planned.
        plan = plan_backup_restore(
            radio, self.backup, comparison=comp,
            include_calibration=True,
            confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
        )
        self.assertEqual(plan.items, [])
        self.assertFalse(plan.includes_calibration)
        self.assertIn(0x02, plan.skipped_identical)
        self.assertIn(0x69, plan.skipped_identical)
        self.assertIn("No pages to restore", plan.summary())

        # Only 0x69 differs; identical 0x02 must not be planned.
        fake.pages[find_addr(fake, 0x69)][0x50] ^= 0x0F
        comp2 = compare_backup_with_radio(radio, self.backup)
        plan2 = plan_backup_restore(
            radio, self.backup, comparison=comp2,
            include_calibration=True,
            confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
        )
        self.assertEqual([it.tag for it in plan2.items], [0x69])
        self.assertIn(0x02, plan2.skipped_identical)
        self.assertTrue(plan2.includes_calibration)

    def test_include_calibration_plans_missing_calibration_as_new(self):
        base = template_pages()
        backup = read_backup(base)
        fake = FakeRadio(template_pages())
        addr02 = find_addr(fake, 0x02)
        fake.pages[addr02] = bytearray(b"\xff" * p.PAGE)
        radio = make_radio(fake)
        self.addCleanup(radio.close)
        comp = compare_backup_with_radio(radio, backup)
        self.assertEqual({d.tag: d for d in comp.pages}[0x02].status, "missing_on_radio")
        self.assertTrue(comp.calibration_differs)
        plan = plan_backup_restore(
            radio, backup, comparison=comp, include_calibration=True,
            confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
        )
        items = {it.tag: it for it in plan.items}
        self.assertIn(0x02, items)
        self.assertEqual(items[0x02].kind, "new")
        self.assertIn(items[0x02].address, comp.free_addresses)
        self.assertTrue(plan.includes_calibration)

    def test_vfo_and_display_bytes_are_preserved(self):
        base = template_pages()
        backup = read_backup(base)
        fake = FakeRadio(template_pages())

        addr04 = backup.addresses[0x04]
        live04 = bytearray(base[0x04])
        live04[0x80] = (live04[0x80] & ~0x3E) | 0x14
        live04[0x10] ^= 0xFF
        fake.pages[addr04] = live04

        addr41 = backup.addresses[0x41]
        live41 = bytearray(base[0x41])
        live41[0xF9F:0xFFE] = bytes([0xA1] * (0xFFE - 0xF9F))
        live41[0x100] ^= 0xFF
        fake.pages[addr41] = live41

        addr43 = backup.addresses[0x43]
        live43 = bytearray(base[0x43])
        live43[0xFFA:0xFFE] = bytes([0xB2] * (0xFFE - 0xFFA))
        live43[0x100] ^= 0xFF
        fake.pages[addr43] = live43

        addr5C = backup.addresses[0x5C]
        live5C = bytearray(base[0x5C])
        live5C[1:8] = bytes([1, 2, 3, 4, 5, 6, 7])
        live5C[0x100] ^= 0xFF
        fake.pages[addr5C] = live5C

        radio = make_radio(fake)
        self.addCleanup(radio.close)
        comp = compare_backup_with_radio(radio, backup)
        plan = plan_backup_restore(radio, backup, comparison=comp)
        items = {it.tag: it for it in plan.items}
        self.assertEqual(set(items), {0x04, 0x41, 0x43, 0x5C})

        expected04 = (base[0x04][0x80] & ~0x3E) | (live04[0x80] & 0x3E)
        self.assertEqual(items[0x04].data[0x80], expected04)
        self.assertEqual(items[0x04].data[0x10], base[0x04][0x10])
        self.assertEqual(items[0x41].data[0xF9F:0xFFE], live41[0xF9F:0xFFE])
        self.assertEqual(items[0x41].data[0x100], base[0x41][0x100])
        self.assertEqual(items[0x41].diff_bytes, 1)
        self.assertEqual(items[0x43].data[0xFFA:0xFFE], live43[0xFFA:0xFFE])
        self.assertEqual(items[0x43].data[0x100], base[0x43][0x100])
        self.assertEqual(items[0x43].diff_bytes, 1)
        self.assertEqual(items[0x5C].data[1:8], bytes([1, 2, 3, 4, 5, 6, 7]))
        self.assertEqual(items[0x5C].data[0x100], base[0x5C][0x100])
        self.assertEqual(items[0x5C].diff_bytes, 1)

        plan_raw = plan_backup_restore(
            radio, backup, comparison=comp, preserve_live_vfo=False
        )
        raw_items = {it.tag: it for it in plan_raw.items}
        for tag in (0x04, 0x41, 0x43, 0x5C):
            self.assertEqual(raw_items[tag].data, backup.pages[tag])

    def test_preservation_skips_pages_that_become_identical(self):
        base = template_pages()
        backup = read_backup(base)
        fake = FakeRadio(template_pages())

        live04 = bytearray(base[0x04])
        live04[0x80] ^= 0x3E
        fake.pages[backup.addresses[0x04]] = live04

        live41 = bytearray(base[0x41])
        live41[0xF9F:0xFFE] = bytes([~b & 0xFF for b in live41[0xF9F:0xFFE]])
        fake.pages[backup.addresses[0x41]] = live41

        live43 = bytearray(base[0x43])
        live43[0xFFA:0xFFE] = bytes([~b & 0xFF for b in live43[0xFFA:0xFFE]])
        fake.pages[backup.addresses[0x43]] = live43

        live5C = bytearray(base[0x5C])
        live5C[1:8] = bytes([1, 2, 3, 4, 5, 6, 7])
        fake.pages[backup.addresses[0x5C]] = live5C

        radio = make_radio(fake)
        self.addCleanup(radio.close)
        comp = compare_backup_with_radio(radio, backup)
        plan = plan_backup_restore(radio, backup, comparison=comp)
        self.assertEqual(plan.items, [])
        for tag in (0x04, 0x41, 0x43, 0x5C):
            self.assertIn(tag, plan.skipped_identical)

        plan_raw = plan_backup_restore(
            radio, backup, comparison=comp, preserve_live_vfo=False
        )
        self.assertEqual(
            {it.tag for it in plan_raw.items}, {0x04, 0x41, 0x43, 0x5C}
        )

    def test_execute_non_calibration_restore_writes_and_verifies(self):
        before02 = bytes(self.fake.pages[self.addr02])
        before69 = bytes(self.fake.pages[self.addr69])
        plan = plan_backup_restore(self.radio, self.backup, comparison=self.comp)
        written = execute_backup_restore(self.radio, plan)
        self.assertEqual(written, len(plan.items))
        for item in plan.items:
            self.assertEqual(bytes(self.fake.pages[item.address]), item.data)
        self.assertEqual(bytes(self.fake.pages[self.addr02]), before02)
        self.assertEqual(bytes(self.fake.pages[self.addr69]), before69)
        self.assertEqual(
            [tag for _, tag in self.fake.write_log], [0x04, 0x12, 0x0A]
        )
        self.assertEqual(self.fake.write_log[0][0], self.addr04)

    def test_execute_refuses_calibration_without_opt_in_or_token(self):
        plan = plan_backup_restore(
            self.radio, self.backup, comparison=self.comp,
            include_calibration=True,
            confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
        )
        self.assertIn(0x02, [it.tag for it in plan.items])
        before02 = bytes(self.fake.pages[self.addr02])
        before69 = bytes(self.fake.pages[self.addr69])

        with self.assertRaises(ValueError):
            execute_backup_restore(self.radio, plan)
        with self.assertRaises(ValueError):
            execute_backup_restore(
                self.radio, plan, confirm_calibration_token="wrong"
            )
        tampered = RestorePlan(
            comparison=plan.comparison,
            items=plan.items,
            skipped_calibration=plan.skipped_calibration,
            skipped_identical=plan.skipped_identical,
            includes_calibration=False,
        )
        with self.assertRaises(ValueError):
            execute_backup_restore(
                self.radio, tampered,
                confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
            )
        self.assertEqual(self.fake.write_log, [])
        self.assertEqual(bytes(self.fake.pages[self.addr02]), before02)
        self.assertEqual(bytes(self.fake.pages[self.addr69]), before69)

    def test_execute_writes_and_verifies_calibration_with_token(self):
        plan = plan_backup_restore(
            self.radio, self.backup, comparison=self.comp,
            include_calibration=True,
            confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN,
        )
        written = execute_backup_restore(
            self.radio, plan, confirm_calibration_token=CALIBRATION_CONFIRM_TOKEN
        )
        self.assertEqual(written, len(plan.items))
        self.assertEqual(
            bytes(self.fake.pages[self.addr02]), self.backup.pages[0x02]
        )
        self.assertEqual(
            bytes(self.fake.pages[self.addr69]), self.backup.pages[0x69]
        )
        self.assertEqual(
            [tag for _, tag in self.fake.write_log],
            [0x04, 0x12, 0x0A, 0x02, 0x69],
        )


class CliBackupRestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.backup = read_backup(template_pages())
        self.path = os.path.join(self.tmp.name, "backup.dm32bak")
        self.backup.save(self.path)

    def test_compare_backup_cli_is_read_only_and_prints_groups(self):
        fake = FakeRadio(template_pages())
        fake.pages[find_addr(fake, 0x04)][0x10] ^= 0xFF
        fake.pages[find_addr(fake, 0x69)][0x20] ^= 0xFF
        rc, out, err = run_cli(
            ["compare-backup", self.path, "--port", "/dev/fake"], fake
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        self.assertIn("Codeplug pages", out)
        self.assertIn("Other pages", out)
        self.assertIn("Calibration pages", out)
        self.assertIn("CALIBRATION PAGES DIFFER", out)
        self.assertIn("differs", out)
        self.assertEqual(fake.write_log, [])
        self.assertFalse(any(f[:1] == b"W" for f in fake.frames_seen))

    def test_restore_dry_run_cli_prints_plan_without_writing(self):
        fake = FakeRadio(template_pages())
        fake.pages[find_addr(fake, 0x04)][0x10] ^= 0xFF
        fake.pages[find_addr(fake, 0x0A)][0x15] ^= 0xFF
        rc, out, err = run_cli(
            ["restore", self.path, "--port", "/dev/fake", "--dry-run"], fake
        )
        self.assertEqual(rc, 0, err)
        self.assertIn("Dry run: nothing written.", out)
        self.assertIn("tag 04", out)
        self.assertIn("tag 0a", out)
        self.assertEqual(fake.write_log, [])
        self.assertFalse(any(f[:1] == b"W" for f in fake.frames_seen))

    def test_restore_include_calibration_without_risk_flag_is_refused(self):
        factory = mock.Mock(side_effect=AssertionError("radio must not be touched"))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("dm32cps.cli.Dm32Radio", factory):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main(["restore", self.path, "--include-calibration"])
        self.assertNotEqual(rc, 0)
        self.assertIn("i-understand-calibration-risk", err.getvalue())
        factory.assert_not_called()

    def test_restore_include_calibration_cli_requires_typed_token(self):
        fake = FakeRadio(template_pages())
        fake.pages[find_addr(fake, 0x02)][0x40] ^= 0x0F
        with mock.patch("builtins.input", return_value="WRONG") as asked:
            rc, out, err = run_cli(
                ["restore", self.path, "--port", "/dev/fake",
                 "--include-calibration", "--i-understand-calibration-risk"],
                fake,
            )
        self.assertNotEqual(rc, 0)
        self.assertEqual(asked.call_count, 1)
        self.assertIn("Calibration confirmation did not match", err)
        self.assertEqual(fake.write_log, [])

    def test_restore_include_calibration_cli_with_yes_writes_calibration(self):
        fake = FakeRadio(template_pages())
        addr04 = find_addr(fake, 0x04)
        addr02 = find_addr(fake, 0x02)
        fake.pages[addr04][0x10] ^= 0xFF
        fake.pages[addr02][0x40] ^= 0x0F
        rc, out, err = run_cli(
            ["restore", self.path, "--port", "/dev/fake", "--yes",
             "--include-calibration", "--i-understand-calibration-risk"],
            fake,
        )
        self.assertEqual(rc, 0, err)
        self.assertIn("Restored and verified", out)
        self.assertEqual(bytes(fake.pages[addr02]), self.backup.pages[0x02])
        self.assertEqual(bytes(fake.pages[addr04]), self.backup.pages[0x04])
        self.assertIn(0x02, [tag for _, tag in fake.write_log])


if __name__ == "__main__":
    unittest.main()
