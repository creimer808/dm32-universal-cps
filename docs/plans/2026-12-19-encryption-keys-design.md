# Encryption Key Management Design

## Goal

Add first-class editing for the DM-32UV encryption key table: view, add, edit,
rotate in place, and clear keys from the GUI, select keys by name on digital
channels, and persist key changes through `.data` save/load and radio writes.

## Verified format

Evidence: the live radio backup (`backups/dm32-backup-first.dm32bak`, tag
`0x10`), the official CPS v1.60 language tables (`PrivacyType`,
`PrivacyList`, `PrivacyExport`), the dmr-tools codeplug layout, and the `qdmr`
DM-32UV implementation.

- Key table lives in logical page `0x10` (Extended Settings) starting at offset
  `0x300`.
- There are 32 entries of `0x2C` bytes, in slots `1..32`.
- Entry layout relative to `0x300 + (slot - 1) * 0x2C`:
  - `+0x00`: key ID (`uint8`, valid `1..255`, default `1`)
  - `+0x01`: name, up to 10 ASCII chars, zero-padded
  - `+0x0B`: type: `0=Off`, `1=Custom`, `2=ARC4`, `3=AES128`, `4=AES256`
  - `+0x0C`: key material, 32-byte field, material left-aligned and zero-padded
- Key material lengths by type: Off `0`, Custom `7`, ARC4 `5`, AES128 `16`,
  AES256 `32` bytes.
- Channel record fields: byte `0x1E` is the 1-based key slot selector
  (`0=none`, `1..32` = slots `1..32`); byte `0x1F` bit `0x40` is the
  encryption enable flag. The channel selector indexes the table slot, not the
  entry's key ID field.
- The rest of page `0x10` (digital emergency systems at `0x000`, unknown
  regions between the key bank and `0xB00`, lone-worker settings at `0xB00`)
  must be preserved byte-for-byte when editing keys.
- In CPS `.data` files the Extended Settings page is at fixed slot `0x0D` and
  is written with tag byte `0x00`, not `0x10`.

## Current gaps in DM32-CPS

- Only channel `encryption` and `encryption_key` are decoded/encoded; the key
  table is not modeled or editable.
- Channel dialog exposes the key index as a raw `0..255` spinbox.
- `UPLOAD_TAGS` omits `0x10`, so page `0x10` is never written to the radio.
- `SLOT_TO_ID_RADIO` / `SLOT_TO_ID_BLANK` omit slot `0x0D`, so page `0x10` is
  not loaded from or saved to `.data` files.

## Data model and codec

Add an `EncryptionKey` dataclass in `dm32cps/model.py`:

- `index: int` — slot number `1..32`
- `key_id: int` — stored key ID `1..255`
- `name: str` — up to 10 characters
- `type: int` — `0..4`
- `key: bytes` — material for the selected type length (empty for Off)

Add constants in `dm32cps/encoding.py` (or `codec.py` alongside other list
constants) for type names and material byte lengths.

Add `Codeplug` methods in `dm32cps/codec.py`:

- `encryption_keys() -> list[EncryptionKey]` returns all 32 slots in index
  order. Inactive slots (`type == 0`) are included so the GUI can add into
  them.
- `encryption_key(index) -> EncryptionKey`
- `set_encryption_key(key)` encodes one entry, preserving all other bytes in
  page `0x10`, validating slot, key ID, name, type and material length. It
  creates page `0x10` if absent. Encoding clears unused bytes in the 32-byte
  material field.
- `clear_encryption_key(index)` sets the slot to Off/empty (`type=0`, zeroed
  name/material, key ID zero) while preserving other bytes and entries.

Decoding tolerates unknown type values by exposing the raw 32-byte material so
untouched pages still round-trip; the editor only accepts the five known
types. Existing stored key IDs are preserved on decode/edit; new keys default
their key ID to the slot number.

Add validation: active keys must have a name of at most 10 chars, a known type,
a valid key ID, and material of the expected length; channel
`encryption_key` must be `0..32`. Do not require an enabled channel to point at
an active key, because existing radio/CPS data contains such combinations and
rejecting them would block unrelated writes.

## Page and file integration

- Add `TAG_EXTENDED_SETTINGS = 0x10` in `protocol.py`, keeping
  `TAG_EMERGENCY_KEYS` as an alias.
- Add `TAG_EXTENDED_SETTINGS` to `UPLOAD_TAGS` before channel pages, so key
  material is written before channels that reference it.
- Map slot `0x0D` to page `0x10` in both `SLOT_TO_ID_RADIO` and
  `SLOT_TO_ID_BLANK`.
- In `save_data_bytes`, write slot `0x0D` with trailing tag byte `0x00`, while
  all other mapped pages keep their existing convention. Loading already maps
  slot `0x0D` back to page `0x10` and normalizes its tag byte.
- Radio reads, backups, and write planning continue to use existing paths;
  adding `0x10` to `UPLOAD_TAGS` makes changed key pages detectable, writable
  and read-back verified.

## GUI

### Encryption page

Add a sidebar page **Encryption** (`EncryptionPage` in
`dm32cps/gui/pages.py`) showing the 32 slots in a table:

- Slot, Name, Type, Key status, Used by channels.

Key material is masked by default (`••••••`); a "Show key material" toggle
reveals hex after an explicit action. Actions:

- **Add key…**: chooses an inactive slot (default first free), default name
  `Key N`, type AES256, key ID defaulting to the slot, material entry and a
  **Generate random** button.
- **Edit key…**: edits name, type, key ID and material of an active slot.
- **Rotate key…**: in-place rotation of the selected active key. Shows the
  channels currently referencing the slot, generates new random material of
  the same type by default (`secrets.token_bytes`), allows pasting replacement
  material instead, and keeps slot, name, type and key ID unchanged so all
  referencing channels switch automatically.
- **Clear key**: confirms with the list of channels affected, then clears the
  entry. Channel references are left untouched for the user to fix.

Use a `EncryptionKeyDialog` in `dm32cps/gui/dialogs.py` for add/edit and a
shared material widget for hex validation, masking/reveal, and generation.
Material input accepts hex bytes (spaces/colons optional) and enforces the
exact byte length for the selected type. All mutations go through
`ctx.apply_change(...)` so undo works.

### Channel dialog

Replace the raw key-index spinbox in the DMR tab with a selector:

- `None` plus annotated key slots (`1: Encrypt 1`, …), including a
  `(missing)` entry when an existing channel references an inactive/unknown
  slot.
- Enabled only for digital channels, like the other DMR controls.
- Keep the existing encryption checkbox.

Security: keys are never written to CSV exports or status/log messages; UI
masks them by default; backups and `.data` files remain plaintext, which is
stated on the Encryption page and in the README.

## Out of scope

- CLI commands for editing/rotating keys.
- CSV import/export of key material.
- Bulk reassignment of channels to a different key slot.
- Editing digital emergency systems, APRS settings or lone-worker bytes on
  page `0x10`.

## Testing

- Synthetic page `0x10` fixtures covering all key types and lengths, offsets,
  names, key IDs, unknown type preservation, clear/edit/add operations, and
  byte-for-byte preservation of unrelated page `0x10` bytes.
- `.data` round-trip: keys load from slot `0x0D` (including tag byte `0x00`),
  changes survive `save_data_bytes` / `load_data_bytes`, unrelated template
  data untouched.
- Radio emulator: changed page `0x10` appears in `plan_write`, is written and
  read back; unchanged page `0x10` is not written.
- Channel encryption flag/index round-trip and range validation.
- GUI helpers for hex parsing/length validation and random generation without
  requiring a display.
- Run `python3 -m unittest discover -s tests -v` plus an offscreen import/smoke
  test of the GUI module.

## Risks and assumptions

- The layout is taken from the existing radio backup and public reverse
  engineering; writing page `0x10` to hardware has not yet been tested on this
  radio. Users should keep a fresh `.dm32bak` backup before writing keys.
- Key ID is exposed as metadata matching the official CPS column; channel
  lookup uses slot index as documented. Keeping existing key IDs untouched
  avoids changing radio behavior.
- Key material is stored unencrypted in `.data` files and backups; masking is
  UI-only.
