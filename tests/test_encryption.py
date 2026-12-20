"""Tests for encryption key management."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dm32cps import protocol as p
from dm32cps.codec import Codeplug
from dm32cps.encoding import (
    ENCRYPTION_KEY_TYPES, encryption_key_length, generate_encryption_key,
    parse_key_material,
)
from dm32cps.image import (
    execute_write_plan, load_data_bytes, plan_write, read_codeplug_from_radio,
    save_data_bytes,
)
from dm32cps.model import Channel, EncryptionKey
from dm32cps.radio import Dm32Radio
from dm32cps.template import base_template

from tests.fake_radio import FakeRadio, FakeSerial


def make_radio(radio: FakeRadio) -> Dm32Radio:
    r = Dm32Radio("/dev/fake", min_copies=2, max_copies=5)
    r.ser = FakeSerial(radio)
    r.port = "/dev/fake"
    return r


def _key_record(key_id: int, name: bytes, key_type: int, material: bytes) -> bytes:
    rec = bytearray(0x2C)
    rec[0] = key_id
    rec[1:1 + len(name)] = name
    rec[11] = key_type
    rec[12:12 + len(material)] = material
    return bytes(rec)


def _page_with_keys() -> bytearray:
    page = bytearray(b"\x5a" * p.PAGE)
    page[0x300:0x880] = b"\x00" * (0x880 - 0x300)
    page[-1] = p.TAG_EXTENDED_SETTINGS
    page[0:8] = b"EMERG1\x00\x00"
    page[0xB00] = 0x01
    page[0xB01:0xB04] = b"\x0a\x14\x00"
    entries = [
        (1, b"Key One", 4, bytes(range(32))),
        (2, b"ARC 5", 2, b"\x01\x02\x03\x04\x05" + b"\xee" * 27),
        (3, b"AES 16", 3, bytes(range(16)) + b"\xdd" * 16),
        (4, b"Custom 7", 1, b"\x10\x20\x30\x40\x50\x60\x70" + b"\xcc" * 25),
    ]
    for slot, (key_id, name, typ, data) in enumerate(entries, start=1):
        off = 0x300 + (slot - 1) * 0x2C
        page[off:off + 0x2C] = _key_record(key_id, name, typ, data)
    return page


class EncryptionCodecTests(unittest.TestCase):
    def test_types_and_lengths(self):
        self.assertEqual(ENCRYPTION_KEY_TYPES, ["Off", "Custom", "ARC4", "AES128", "AES256"])
        self.assertEqual(
            [encryption_key_length(t) for t in range(5)],
            [0, 7, 5, 16, 32],
        )
        self.assertRaises(ValueError, encryption_key_length, 5)

    def test_decode_keys_layout_and_material_lengths(self):
        cp = Codeplug({p.TAG_EXTENDED_SETTINGS: _page_with_keys()})
        keys = cp.encryption_keys()
        self.assertEqual(len(keys), 32)
        self.assertEqual([k.index for k in keys], list(range(1, 33)))
        self.assertEqual(keys[0], EncryptionKey(index=1, key_id=1, name="Key One", type=4,
                                               key=bytes(range(32))))
        self.assertEqual(keys[1].name, "ARC 5")
        self.assertEqual(keys[1].type, 2)
        self.assertEqual(keys[1].key, b"\x01\x02\x03\x04\x05")
        self.assertEqual(keys[2].key, bytes(range(16)))
        self.assertEqual(keys[3].key, b"\x10\x20\x30\x40\x50\x60\x70")
        self.assertEqual(keys[4].type, 0)
        self.assertEqual(keys[4].key, b"")

    def test_erased_ff_slot_is_inactive(self):
        page = _page_with_keys()
        off = 0x300 + 4 * 0x2C
        page[off:off + 0x2C] = b"\xff" * 0x2C
        cp = Codeplug({p.TAG_EXTENDED_SETTINGS: page})
        key = cp.encryption_key(5)
        self.assertEqual(key.type, 0)
        self.assertEqual(key.key, b"")
        self.assertFalse(any("Encryption key 5" in i for i in cp.validate()))
        self.assertIn(5, [k.index for k in cp.encryption_keys() if k.type == 0])

    def test_unknown_type_preserves_raw_material(self):
        page = _page_with_keys()
        off = 0x300 + 5 * 0x2C
        raw = bytes([0xAB]) * 32
        page[off:off + 0x2C] = _key_record(6, b"Unknown", 9, raw)
        cp = Codeplug({p.TAG_EXTENDED_SETTINGS: page})
        key = cp.encryption_key(6)
        self.assertEqual(key.type, 9)
        self.assertEqual(key.key, raw)

    def test_set_key_encodes_entry_and_preserves_other_page_bytes(self):
        page = _page_with_keys()
        before = bytes(page)
        cp = Codeplug({p.TAG_EXTENDED_SETTINGS: page})
        key = EncryptionKey(index=5, key_id=7, name="AES 256", type=4, key=bytes(range(32)))
        cp.set_encryption_key(key)
        page_after = cp.pages[p.TAG_EXTENDED_SETTINGS]
        self.assertEqual(page_after[:0x300], before[:0x300])
        self.assertEqual(page_after[0x880:], before[0x880:])
        off = 0x300 + 4 * 0x2C
        rec = page_after[off:off + 0x2C]
        self.assertEqual(rec[0], 7)
        self.assertEqual(rec[1:11], b"AES 256\x00\x00\x00")
        self.assertEqual(rec[11], 4)
        self.assertEqual(rec[12:44], bytes(range(32)))
        self.assertEqual(page_after[0x300:off], before[0x300:off])
        self.assertEqual(cp.encryption_key(5), key)

    def test_set_key_zero_pads_material_field(self):
        page = _page_with_keys()
        cp = Codeplug({p.TAG_EXTENDED_SETTINGS: page})
        cp.set_encryption_key(EncryptionKey(index=6, key_id=6, name="Short AES",
                                           type=3, key=b"\xaa" * 16))
        off = 0x300 + 5 * 0x2C
        rec = cp.pages[p.TAG_EXTENDED_SETTINGS][off:off + 0x2C]
        self.assertEqual(rec[12:28], b"\xaa" * 16)
        self.assertEqual(rec[28:44], b"\x00" * 16)

    def test_set_key_validates_inputs(self):
        cp = Codeplug({p.TAG_EXTENDED_SETTINGS: _page_with_keys()})
        good = EncryptionKey(index=5, key_id=5, name="Valid", type=3, key=b"\x00" * 16)
        for bad in [
            EncryptionKey(index=0, key_id=5, name="Valid", type=3, key=b"\x00" * 16),
            EncryptionKey(index=33, key_id=5, name="Valid", type=3, key=b"\x00" * 16),
            EncryptionKey(index=5, key_id=5, name="Valid", type=5, key=b"\x00" * 16),
            EncryptionKey(index=5, key_id=5, name="", type=3, key=b"\x00" * 16),
            EncryptionKey(index=5, key_id=5, name="Too long name", type=3, key=b"\x00" * 16),
            EncryptionKey(index=5, key_id=5, name="Caf\xe9", type=3, key=b"\x00" * 16),
            EncryptionKey(index=5, key_id=5, name="Valid", type=3, key=b"\x00" * 15),
            EncryptionKey(index=5, key_id=0, name="Valid", type=3, key=b"\x00" * 16),
            EncryptionKey(index=5, key_id=256, name="Valid", type=3, key=b"\x00" * 16),
        ]:
            with self.assertRaises(ValueError):
                cp.set_encryption_key(bad)

    def test_clear_key_only_zeroes_cleared_entry(self):
        page = _page_with_keys()
        before = bytes(page)
        cp = Codeplug({p.TAG_EXTENDED_SETTINGS: page})
        cp.clear_encryption_key(2)
        page_after = cp.pages[p.TAG_EXTENDED_SETTINGS]
        off = 0x300 + 1 * 0x2C
        self.assertEqual(page_after[off:off + 0x2C], b"\x00" * 0x2C)
        self.assertEqual(page_after[:off], before[:off])
        self.assertEqual(page_after[off + 0x2C:], before[off + 0x2C:])
        self.assertEqual(cp.encryption_key(2).type, 0)

    def test_channel_encryption_roundtrip_and_validation(self):
        cp = load_data_bytes(bytes(base_template()))
        c = cp.get_channel(1)
        c.mode = 1
        c.encryption = True
        c.encryption_key = 12
        cp.set_channel(c)
        cp2 = load_data_bytes(save_data_bytes(cp))
        c2 = cp2.get_channel(1)
        self.assertTrue(c2.encryption)
        self.assertEqual(c2.encryption_key, 12)
        c.encryption_key = 33
        with self.assertRaises(ValueError):
            cp.set_channel(c)
        # Corrupting a channel record is caught by validation.
        tag, off = Codeplug.channel_location(1)
        cp.pages[tag][off + 0x1E] = 33
        self.assertTrue(any("encryption key index" in issue for issue in cp.validate()))

    def test_validation_reports_bad_active_key(self):
        cp = Codeplug({p.TAG_EXTENDED_SETTINGS: _page_with_keys()})
        off = 0x300
        cp.pages[p.TAG_EXTENDED_SETTINGS][off + 11] = 1
        cp.pages[p.TAG_EXTENDED_SETTINGS][off + 1:off + 11] = b"\x00" * 10
        issues = cp.validate()
        self.assertTrue(any("Encryption key 1" in issue for issue in issues))


class EncryptionImageTests(unittest.TestCase):
    def test_data_file_roundtrip_uses_extended_settings_slot(self):
        cp = load_data_bytes(bytes(base_template()))
        self.assertIn(p.TAG_EXTENDED_SETTINGS, cp.pages)
        key = EncryptionKey(index=3, key_id=3, name="Rotate Me", type=4,
                            key=bytes(range(32)))
        cp.set_encryption_key(key)
        # Sentinel bytes outside the key bank must survive.
        cp.pages[p.TAG_EXTENDED_SETTINGS][0x12] = 0xAB
        cp.pages[p.TAG_EXTENDED_SETTINGS][0xB02] = 0xCD
        blob = save_data_bytes(cp)
        slot = blob[0x0D * p.PAGE:0x0E * p.PAGE]
        self.assertEqual(slot[-1], 0x00)
        cp2 = load_data_bytes(blob)
        self.assertEqual(cp2.encryption_key(3), key)
        self.assertEqual(cp2.pages[p.TAG_EXTENDED_SETTINGS][0x12], 0xAB)
        self.assertEqual(cp2.pages[p.TAG_EXTENDED_SETTINGS][0xB02], 0xCD)
        self.assertEqual(cp2.validate(), [])

    def test_radio_write_and_read_back_key_page(self):
        fake = FakeRadio()
        radio = make_radio(fake)
        radio.identify()
        radio.enter_program_mode()
        cp, _ = read_codeplug_from_radio(radio)
        self.assertIn(p.TAG_EXTENDED_SETTINGS, cp.pages)
        key = EncryptionKey(index=4, key_id=4, name="On Air", type=3,
                            key=b"\x11" * 16)
        cp.set_encryption_key(key)
        channel = cp.get_channel(1)
        channel.name = "ENC CH"
        cp.set_channel(channel)
        plan = plan_write(radio, cp)
        tags = [item.tag for item in plan.items]
        self.assertIn(p.TAG_EXTENDED_SETTINGS, tags)
        # Key page is written before channel pages.
        self.assertLess(tags.index(p.TAG_EXTENDED_SETTINGS),
                        tags.index(p.TAG_CHANNEL_FIRST))
        execute_write_plan(radio, plan)
        self.assertIn(p.TAG_EXTENDED_SETTINGS, [tag for _, tag in fake.write_log])
        cp2, _ = read_codeplug_from_radio(radio)
        self.assertEqual(cp2.encryption_key(4), key)
        self.assertEqual(plan_write(radio, cp2).items, [])
        radio.close()


class EncryptionHelperTests(unittest.TestCase):
    def test_parse_key_material_accepts_hex_with_spaces_and_colons(self):
        self.assertEqual(parse_key_material("01 02:0a FF", 4), b"\x01\x02\x0a\xff")
        for bad in ["", "0", "zz", "00 01 02", "00 01 02 03 04"]:
            with self.assertRaises(ValueError):
                parse_key_material(bad, 4)

    def test_generate_encryption_key_lengths_and_randomness(self):
        for typ, length in [(0, 0), (1, 7), (2, 5), (3, 16), (4, 32)]:
            data = generate_encryption_key(typ)
            self.assertIsInstance(data, bytes)
            self.assertEqual(len(data), length)
        a = generate_encryption_key(4)
        b = generate_encryption_key(4)
        self.assertNotEqual(a, b)
        self.assertRaises(ValueError, generate_encryption_key, 9)


if __name__ == "__main__":
    unittest.main()
