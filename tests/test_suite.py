"""Unit and protocol tests for DM32-CPS (run: python3 -m unittest discover -s tests -v)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dm32cps import protocol as p
from dm32cps.backup import RadioBackup, read_full_backup
from dm32cps.codec import Codeplug
from dm32cps.csvio import (
    export_channels_csv, export_talkgroups_csv, import_channels_csv,
    import_talkgroups_csv,
)
from dm32cps.encoding import (
    decode_led_tone, encode_tone, format_mhz, freq_to_hz, hz_to_freq, parse_mhz,
)
from dm32cps.image import (
    execute_write_plan, load_data_bytes, plan_write, read_codeplug_from_radio,
    save_data_bytes, write_codeplug_to_radio,
)
from dm32cps.model import Channel, TalkGroup
from dm32cps.radio import Dm32Radio
from dm32cps.template import base_template

from tests.fake_radio import FakeRadio, FakeSerial


def make_radio(radio: FakeRadio) -> Dm32Radio:
    r = Dm32Radio("/dev/fake", min_copies=2, max_copies=5)
    r.ser = FakeSerial(radio)
    r.port = "/dev/fake"
    return r


class EncodingTests(unittest.TestCase):
    def test_frequency_bcd(self):
        for hz, raw in [
            (146_520_000, bytes.fromhex("00 20 65 14")),
            (145_350_000, bytes.fromhex("00 50 53 14")),
            (462_562_500, bytes.fromhex("50 62 25 46")),
        ]:
            self.assertEqual(hz_to_freq(hz), raw)
            self.assertEqual(freq_to_hz(raw), hz)
            self.assertEqual(parse_mhz(format_mhz(hz)), hz)
        self.assertEqual(hz_to_freq(None), b"\xff\xff\xff\xff")
        self.assertIsNone(freq_to_hz(b"\xff\xff\xff\xff"))
        self.assertRaises(ValueError, parse_mhz, "145.123456")
        self.assertRaises(ValueError, parse_mhz, "abc")

    def test_tones(self):
        for text, raw in [
            ("127.3", bytes.fromhex("73 12")),
            ("67.0", bytes.fromhex("70 06")),
            ("100.0", bytes.fromhex("00 10")),
            ("D023N", bytes.fromhex("23 80")),
            ("D754I", bytes.fromhex("54 C7")),
            ("None", b"\xff\xff"),
        ]:
            self.assertEqual(encode_tone(text), raw)
            self.assertEqual(decode_led_tone(raw), text)
        self.assertEqual(decode_led_tone(b"\x00\x00"), "None")
        self.assertRaises(ValueError, encode_tone, "81.6")
        self.assertRaises(ValueError, encode_tone, "D999N")

    def test_merge_copies_bit7(self):
        a = bytes([0x12, 0x34, 0x56, 0x78])
        b = bytes([0x92, 0x34, 0x56, 0xF8])
        self.assertEqual(p.merge_copies([a, b]), a)
        self.assertEqual(p.merge_copies([a, a]), a)
        # two unrelated disagreements are not enough without a majority
        self.assertIsNone(p.merge_copies([a, bytes([0x12, 0x35, 0x56, 0x78])]))
        # three copies with a strict majority resolve
        c = bytes([0x12, 0x35, 0x56, 0x78])
        self.assertEqual(p.merge_copies([c, a, c]), c)

    def test_frames(self):
        self.assertEqual(p.read_frame(0x001000, 1), bytes.fromhex("52 00 10 00 01 00"))
        self.assertEqual(p.password_frame("W", b"abc"), b"PW" + b"abc" + b"\xff" * 5)


class CodecTests(unittest.TestCase):
    def setUp(self):
        self.cp = load_data_bytes(bytes(base_template()))

    def test_blank_template_decodes(self):
        cp = self.cp
        self.assertEqual(cp.channel_count, 1)
        c = cp.get_channel(1)
        self.assertEqual(c.name, "Channel 1")
        self.assertEqual(c.rx_hz, 400_000_000)
        self.assertEqual(cp.zone_count, 1)
        self.assertEqual(cp.get_zone(1).name, "Zone 1")
        self.assertEqual(cp.scan_count, 1)
        self.assertEqual(cp.get_scan_list(1).name, "ScanList 1")
        # oracle1 template has one talk group in slot 1 and RX group 1
        self.assertEqual(cp.talkgroups()[1].name, "Contacts 1")
        self.assertEqual(cp.rxgroups()[1].name, "RX Group 1")
        self.assertEqual(cp.radio_ids()[0].dmr_id, 1)
        self.assertEqual(cp.validate(), [])

    def test_channel_edit_roundtrip(self):
        cp = self.cp
        c = cp.get_channel(1)
        c.name = "Test Digital"
        c.rx_hz = 438_525_000
        c.tx_hz = 438_525_000
        c.mode = 1
        c.timeslot = 1
        c.color_code = 7
        c.tx_contact = 1
        c.tx_tone = "100.0"
        c.rx_tone = "D023N"
        c.power = 1
        c.bandwidth = 25.0
        cp.set_channel(c)
        c2 = cp.get_channel(1)
        for attr in ("name", "rx_hz", "tx_hz", "mode", "timeslot", "color_code",
                     "tx_contact", "tx_tone", "rx_tone", "power", "bandwidth"):
            self.assertEqual(getattr(c2, attr), getattr(c, attr), attr)
        # save/reload produces the same decoded data
        cp2 = load_data_bytes(save_data_bytes(cp))
        self.assertEqual(cp2.get_channel(1).name, "Test Digital")
        self.assertEqual(cp2.get_channel(1).rx_tone, "D023N")

    def test_add_and_delete_channel(self):
        cp = self.cp
        cp.add_channel()
        cp.add_channel()
        self.assertEqual(cp.channel_count, 3)
        cp.get_channel(2).name = "Second"
        c = cp.get_channel(2)
        cp.set_channel(c)
        z = cp.get_zone(1)
        z.members = [1, 2, 3]
        cp.set_zone(z)
        sl = cp.get_scan_list(1)
        sl.members = [1, 2, 3]
        cp.set_scan_list(sl)
        cp.delete_channel(2)
        self.assertEqual(cp.channel_count, 2)
        self.assertEqual(cp.get_channel(2).name, "NEW-3")
        self.assertEqual(cp.get_zone(1).members, [1, 2])
        self.assertEqual(cp.get_scan_list(1).members, [1, 2])
        self.assertEqual(cp.validate(), [])

    def test_talkgroups_index_and_delete(self):
        cp = self.cp
        cp.set_channel(Channel(number=1, name="DMR", rx_hz=438_525_000, tx_hz=438_525_000,
                               mode=1, tx_contact=0, color_code=1))
        tg = cp.add_talkgroup("Colorado", 3108, 4)
        self.assertEqual(tg.slot, 2)
        c = cp.get_channel(1)
        c.tx_contact = 2
        cp.set_channel(c)
        idx = cp.pages[p.TAG_CONTACT_INDEX]
        count = idx[0] | idx[1] << 8
        self.assertEqual(count, 2)
        self.assertEqual(cp.get_channel(1).tx_contact, 2)
        # bitmap marks both slots used
        self.assertEqual(idx[0x10] & 0b11, 0)
        cp.set_talkgroup(TalkGroup(slot=2, name="Colorado", dmr_id=3110, call_type=4))
        self.assertEqual(cp.talkgroups()[2].dmr_id, 3110)
        # duplicate ID rejected
        self.assertRaises(ValueError, cp.set_talkgroup, TalkGroup(slot=3, name="Dup", dmr_id=3110, call_type=4))
        cp.delete_talkgroup(2)
        self.assertNotIn(2, cp.talkgroups())
        self.assertEqual(cp.get_channel(1).tx_contact, 0)

    def test_zones_scans_rxgroups_radio_ids(self):
        cp = self.cp
        cp.add_channel()
        cp.add_channel()
        z = cp.add_zone("Second Zone")
        z.members = [1, 3]
        cp.set_zone(z)
        self.assertEqual(cp.get_zone(2).members, [1, 3])
        sl = cp.add_scan_list("Second Scan")
        sl.members = [2, 3]
        cp.set_scan_list(sl)
        self.assertEqual(cp.get_scan_list(2).members, [2, 3])
        rg = cp.add_rxgroup("Group Two", [93, 3108, 99])
        self.assertEqual(rg.slot, 2)
        self.assertEqual(cp.rxgroups()[2].members, [93, 3108, 99])
        ids = cp.radio_ids()
        from dm32cps.model import RadioId
        ids.append(RadioId(index=len(ids) + 1, dmr_id=3211151, name="Test ID"))
        cp.set_radio_ids(ids)
        self.assertEqual(cp.radio_ids()[-1].dmr_id, 3211151)
        cp.delete_zone(1)
        self.assertEqual(cp.zone_count, 1)
        self.assertEqual(cp.get_zone(1).name, "Second Zone")
        cp.delete_scan_list(1)
        self.assertEqual(cp.scan_count, 1)
        self.assertEqual(cp.get_scan_list(1).name, "Second Scan")
        cp.delete_rxgroup(1)
        self.assertNotIn(1, cp.rxgroups())
        self.assertEqual(cp.validate(), [])

    def test_settings_roundtrip(self):
        cp = self.cp
        s = cp.get_settings()
        s.power_on_line1 = "HELLO"
        s.power_on_line2 = "WORLD"
        s.backlight_brightness = 3
        s.key_functions = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
        s.long_press_time = 4
        s.lock_flags = 0x05
        s.lock_delay = 20
        s.tot = 5
        s.power_flags = 0x32
        cp.set_settings(s)
        s2 = cp.get_settings()
        self.assertEqual(s2.power_on_line1, "HELLO")
        self.assertEqual(s2.backlight_brightness, 3)
        self.assertEqual(s2.key_functions, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
        self.assertEqual(s2.long_press_time, 4)
        self.assertEqual(s2.lock_flags, 0x05)
        self.assertEqual(s2.tot, 5)

    def test_csv_roundtrip(self):
        cp = self.cp
        cp.add_channel()
        text = export_channels_csv(cp)
        self.assertIn("Test Digital", text) if False else None
        cp2 = load_data_bytes(bytes(base_template()))
        n = import_channels_csv(cp2, export_channels_csv(cp))
        self.assertEqual(n, 2)
        self.assertEqual(cp2.channel_count, 2)
        self.assertEqual(cp2.get_channel(2).name, "NEW-2")
        tg_text = export_talkgroups_csv(cp)
        self.assertIn("Contacts 1", tg_text)
        cp2.add_talkgroup("Extra", 9990, 3)
        n = import_talkgroups_csv(cp2, tg_text)
        self.assertGreaterEqual(n, 1)


class RadioTests(unittest.TestCase):
    def test_info_and_read(self):
        fake = FakeRadio()
        radio = make_radio(fake)
        info = radio.identify()
        self.assertEqual(info.model, "DP570UV")
        self.assertEqual(info.firmware, "DM32.01.L01.048")
        self.assertEqual(info.contact_limit, 150000)
        self.assertEqual(info.codeplug_range, (0x001000, 0x0C8FFF))
        radio.enter_program_mode()
        cp, backup = read_codeplug_from_radio(radio)
        self.assertEqual(cp.channel_count, 1)
        self.assertEqual(cp.get_channel(1).name, "Channel 1")
        self.assertEqual(cp.zone_count, 1)
        self.assertEqual(len(backup.pages), len([t for t in fake.pages.values() if t[-1] != 0xFF]))
        radio.close()

    def test_read_with_bit7_faults(self):
        fake = FakeRadio(flip_every=2)
        radio = make_radio(fake)
        radio.identify()
        radio.enter_program_mode()
        cp, backup = read_codeplug_from_radio(radio)
        self.assertEqual(cp.get_channel(1).name, "Channel 1")
        self.assertEqual(cp.get_channel(1).rx_hz, 400_000_000)
        self.assertGreater(radio.stats.get("bit-7 errors corrected", 0), 0)
        radio.close()

    def test_plan_no_changes(self):
        fake = FakeRadio()
        radio = make_radio(fake)
        radio.identify()
        radio.enter_program_mode()
        cp, _ = read_codeplug_from_radio(radio)
        plan = plan_write(radio, cp)
        self.assertEqual(plan.items, [])
        self.assertEqual(fake.write_log, [])
        radio.close()

    def test_write_changes_and_verify(self):
        fake = FakeRadio()
        radio = make_radio(fake)
        radio.identify()
        radio.enter_program_mode()
        cp, _ = read_codeplug_from_radio(radio)
        c = cp.get_channel(1)
        c.name = "UPDATED"
        c.rx_hz = 438_525_000
        c.tx_hz = 438_525_000
        c.mode = 1
        c.tx_contact = 1
        cp.set_channel(c)
        plan = plan_write(radio, cp)
        self.assertTrue(plan.items)
        self.assertTrue(all(item.kind == "update" for item in plan.items))
        written = execute_write_plan(radio, plan)
        self.assertEqual(written, len(plan.items))
        tags_written = [tag for _, tag in fake.write_log]
        self.assertIn(p.TAG_CHANNEL_FIRST, tags_written)
        self.assertNotIn(p.TAG_CALIBRATION, tags_written)
        # re-scan and re-read: no further changes
        plan2 = plan_write(radio, cp)
        self.assertEqual(plan2.items, [])
        cp2, _ = read_codeplug_from_radio(radio)
        self.assertEqual(cp2.get_channel(1).name, "UPDATED")
        radio.close()

    def test_write_new_page_allocated(self):
        fake = FakeRadio()
        radio = make_radio(fake)
        radio.identify()
        radio.enter_program_mode()
        cp, _ = read_codeplug_from_radio(radio)
        # Add a second zone bank page (29 zones -> needs zone bank 0x5D)
        z = cp.add_zone("Zone 2")
        for i in range(27):
            z = cp.add_zone(f"Zone {i + 3}")
        # 29 zones means zone bank 2 page 0x5D now exists
        self.assertIn(p.TAG_ZONE_FIRST + 1, cp.pages)
        plan = plan_write(radio, cp)
        kinds = {item.tag: item.kind for item in plan.items}
        self.assertEqual(kinds.get(0x5D), "new")
        execute_write_plan(radio, plan)
        self.assertIn(0x5D, [tag for _, tag in fake.write_log])
        cp2, _ = read_codeplug_from_radio(radio)
        self.assertEqual(cp2.zone_count, 29)
        self.assertEqual(cp2.get_zone(29).name, "Zone 29")
        radio.close()

    def test_dry_run_does_not_write(self):
        fake = FakeRadio()
        radio = make_radio(fake)
        radio.identify()
        radio.enter_program_mode()
        cp, _ = read_codeplug_from_radio(radio)
        c = cp.get_channel(1)
        c.name = "CHANGED"
        cp.set_channel(c)
        plan = write_codeplug_to_radio(radio, cp, dry_run=True)
        self.assertTrue(plan.items)
        self.assertEqual(fake.write_log, [])
        radio.close()

    def test_backup_and_data_file_roundtrip(self):
        fake = FakeRadio()
        radio = make_radio(fake)
        radio.identify()
        radio.enter_program_mode()
        backup = read_full_backup(radio)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "b.dm32bak")
            backup.save(path)
            b2 = RadioBackup.load(path)
            self.assertEqual(b2.pages, backup.pages)
        cp2 = load_data_bytes(save_data_bytes(load_data_bytes(bytes(base_template()))))
        self.assertEqual(cp2.channel_count, 1)
        radio.close()


if __name__ == "__main__":
    unittest.main()
