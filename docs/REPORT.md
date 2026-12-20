# DM32-CPS reverse-engineering report

This document records how the Linux CPS was built from the supplied
`BAOFENG_DM-32UV_CPS_v1.60_20260608.zip`, with emphasis on what was observed
in the shipped binary with **REA**, what was inferred from protocol
references, and what was verified on hardware. Raw REA Evidence JSON files
are in [`docs/rea-evidence/`](rea-evidence/).

## 1. Package and binary identity

| Item | Value |
|---|---|
| Download archive | `BAOFENG_DM-32UV_CPS_v1.60_20260608.zip` (11,648,018 bytes) |
| Outer executable | `BAOFENG_DM-32UV_CPS_v1.60_20260608.exe`, SHA-256 `78f9dbce2815057188fd8de6c99b842ba2359745ddd976adef5053293472fd1c` |
| Outer packer/installer | UPX 1.06 stub + Setup2Go `[SETUP_INFO]` payload (embedded ZIP, 22 numbered members) |
| Main application | `DMR CPS.exe` (from archive member 16), SHA-256 `1417faf067e58c6022795e2e61f90671546dc65d8585100b6456baf3fbe28929` |
| Main binary format | PE32 i386 GUI, image base `0x400000`, imports MFC42/MSVCRT/WS2_32/… |
| Companion files | `en.bf`, `cn.bf`, `lang.bf` (INI language tables), `cps.ini`, `autoData.ini`, `PowerOnPicture.exe`, `Convert.exe`, `visa32/64.dll`, `rpdb_win32.dll`, `serial.lib`, `ws2_32.dll`, MFC42/MSVCRT DLLs |

The `.data` codeplug file filters (`Radio Programming User Data files(*.data)`) and
the CPS language/menu tables were located in the binary. The official binary
was also run under Wine 11.23 (see §4) and can save/load `.data` files.

## 2. REA / Ghidra evidence on `DMR CPS.exe`

Environment: REA CLI `rea-agents@6.5.0`, provider `ghidra` (Ghidra 12.1.4,
JDK 21+). Commands used `--provider ghidra`; target materialised at
`/tmp/opencode/dm32/app/DMR_CPS.exe`.

| Evidence | REA Evidence ID | Observation |
|---|---|---|
| Binary overview | `ev_676227527f52ef8013871701df38eb6ce94a669f111a32f156890e023e0e7dbe` | PE32 x86, 6 memory blocks, 8,489 Ghidra procedures, 773 defined strings; `.text` `0x401000-0x4c9000`, `.rdata` `0x4c9000-0x4e5000`. |
| String search `PSEARCH` | `ev_47f35d8797fd88bd5960bcfbc3b4994058131c136e65d64631c1c2cf4d449d81` | Literal `PSEARCH` at `0x4e5ec8`. |
| String search `PASSSTA` | `ev_cbe16c75a04d083f580407f0f87a082015230e6fd78137695fc2d4a6fd51d38b` | Literal `PASSSTA` at `0x4e5ec0`. |
| String search `SYSINFO` | `ev_5adf87def43f15757980441c368347dc06288981f6119905c97201feb9180477` | Literal `SYSINFO` at `0x4e5eb8`. |
| String search `PROGRAM` | `ev_aba502fde94d7e9cdce463bbcb48eeb867520f5276799a8bd0f313914f8cd8e8` | Literal `PROGRAM` at `0x4e6164`; program-data dialog strings (`Radio Programming User Data files(*.data)`) at `0x151b860` etc. |
| Xrefs `PSEARCH` | `ev_411296338a50205bee85f77b877cbba5cbca913f0bf74ce6d93dcb3e8a543dec` | Instructions at `0x41d46e, 0x41ffe6, 0x42cc10, 0x44a2da, 0x44dc0b, 0x452cca, 0x45e67b`. |
| Xrefs `PASSSTA` | `ev_5ef7959cd0b55c5b8d446a4d58b57404f23cdd0251828b5e7286c0723da61f53` | `0x41d62f, 0x4201a7, 0x42ce13, 0x44a3b9`. |
| Xrefs `SYSINFO` | `ev_0935119f20e5962fc8e2c323d95fffc1975340bb418e97cf48207810bc1ec19d` | `0x41d754, 0x4202ce, 0x42cf3a, 0x44a650, 0x44de33, 0x452ed8, 0x45e852`. |
| Xrefs `PROGRAM` | `ev_5dbdd21eb5fd70be10709980bf051bd41e7c3065d085f12f8f5d9ac26fa4986c` | `0x449d1e`. |
| Read bytes at `0x44a280` | `ev_5e17f696f334b0951dfac9a0e15eb0c21a5777143178cc17039600d4820e0e02` | 128 bytes of valid x86 code around the handshake worker (`call 0x48f570` immediately before the PASSSTA/SYSINFO handling). |

### Evidence gap and inference boundary

REA's Ghidra auto-analysis did **not** create a procedure entry at `0x44a210`
(the CPS worker function is reachable through an indirect thread start).
`rea function --procedure 0x44a210` returned *"No procedure exists"* and
`rea decompile --file-offset 0x4a210` likewise had no procedure to decompile.
We therefore did not claim REA decompilation of the session loop; the raw
bytes at `0x44a280` were read with REA and the wire behaviour was established
by the public reverse-engineering notes for this exact binary
(`chaffed/CHiRP-DM32UV-Support`, which cites `FUN_0044a210` at `0x44a210`)
plus the live and emulated-radio tests in §3-§5.

## 3. Protocol verified in this work

The wire protocol implemented in `dm32cps/protocol.py` and `dm32cps/radio.py`:

- Serial 115200 8N1, no flow control, 24-bit little-endian addresses.
- Session: `PSEARCH` → `06` + `DP570UV`; `PASSSTA` → `'P'` + write/read password
  flags (`0xA5` set); optional `PASWORD` + `'P' ('R'|'W')` + 8-byte password;
  `SYSINFO` → `06`; V-queries (`V 00 00 40 0D` and `V 00 00 00 01..10,13..16`)
  returning firmware, build date, DSP version, flash ranges and contact limit.
- `G 00 00 00 00 01` → `'S'` + 5-byte header + 256-byte block.
- Enter programming mode: `FF FF FF FF 0C` (no reply), `PROGRAM` → `06`,
  `02` → 8 bytes, `06` → `06`.
- Read `R` + addr(3 LE) + len(2 LE) → `'W'` + echo(5) + data; write
  `W` + addr(3 LE) + len(2 LE) + 4096 data → `06`; block writes to a full
  aligned page erase/rewrite that page.
- Codeplug area is 200 × 4 KiB pages (`0x001000-0x0c8fff`); the last byte of
  each page is its logical block ID (`0x00` stale, `0xFF` free). Channels are
  tags `0x12-0x41`, TX-contact selectors `0x42/0x43`, contacts `0x44-0x48`,
  zones `0x5C-0x64`, plus single blocks `0x04` settings, `0x0B` contact index,
  `0x0F` RX groups, `0x11` scan lists, `0x65/0x66` roaming, `0x67` radio IDs.
- Read reliability: the protocol has no checksums and common CH340 cables flip
  received bit 7. Each block is read repeatedly (at least two copies) and
  merged byte-wise: bit-7-only disagreements pick the clear-bit value; other
  disagreements need a majority. Every written page is read back and compared.

### Official CPS v1.60 as an oracle

The official `DMR CPS.exe` was run under Wine against a pseudo-terminal fake
radio serving synthetic pages. Pressing the vendor "Read data" command
(menu ID 32778) produced exactly:
`PSEARCH`, `PASSSTA`, `SYSINFO`, `V 00 00 40 0D`, `V 00 00 00 01..10,13..16`,
`G 00 00 00 00 01`, `FF FF FF FF 0C`, `PROGRAM`, `02`, `06`, 200 tag probes
(`R <page+0xFFF> 01 00`), then full 4 KiB reads of only the tags present; it
reported **"Read successful!"**. Saving the resulting CPS `.data` file exposed
the fixed 161-page slot layout (see §4). This confirms the command set and
frame layout of this exact CPS version.

## 4. `.data` file layout

A CPS v1.60 `.data` file is 659,456 bytes = 161 × 4096-byte slots. In a file
saved after a radio read, slot pages carry their logical block ID in their
last byte and occupy a fixed slot map partially listed below (observed from a
CPS read/save, cross-checked with `dm32uv-codeplug-studio` notes):

| Slot (page index) | Logical block |
|---|---|
| `0x05` | `0x04` radio settings |
| `0x06` | `0x67` DMR radio IDs |
| `0x08` | `0x11` scan lists |
| `0x09`/`0x0A` | `0x65`/`0x66` roaming zones/channels |
| `0x0B` | `0x0F` RX group lists |
| `0x0C` | `0x03` call/two-tone list |
| `0x0F`/`0x10` | `0x42`/`0x43` TX-contact selectors |
| `0x11`–`0x19` | `0x5C`–`0x64` zone banks 1–9 |
| `0x1B` | `0x0B` contact index (stored with tag byte `0xFF`) |
| `0x1C`–`0x20` | `0x44`–`0x48` contact/talkgroup banks 1–5 |
| `0x21`–`0x50` | `0x12`–`0x41` channel banks 1–48 |

Slot 0 holds header metadata; bytes `0x30-0x4F` hold the firmware string
(e.g. `DM32.01.01.047`). A freshly created CPS template uses a few different
slots (`0x04` settings, `0x0D` call list); the loader detects tag-less
templates and falls back to that layout.

**Validation:** a `.data` file generated by `dm32cps` from a live radio backup
was opened by the official CPS v1.60 under Wine (`from_cp.data`):
its channel grid showed all 14 channels with the same names, frequencies,
types, power, bandwidth, tones, colour codes, TX contacts and RX groups that
our decoder produced.

## 5. Hardware validation (Baofeng DM-32UV, firmware `DM32.01.L01.048`)

Device on `/dev/ttyUSB0`: CH340 (`1a86:7523`). `PSEARCH` returned `DP570UV`.
V-queries: firmware `DM32.01.L01.048`, build `2022-06-27`, DSP `D1.01.01.004`,
codeplug `0x001000-0x0c8fff`, contacts range `0x278000-0xffffff` (limit
150,000), no read/write password. Radio settings decoded included boot text
`Welcome` / `DM-32UV`, TOT 120 s, key functions matching the device.

| Test | Result |
|---|---|
| Full live-page backup read | 72 live pages, 200 tag probes (~14 s) + page reads (~73 s), 0 uncorrected errors (`backups/dm32-backup-first.dm32bak`, kept local). |
| Editable codeplug read | 41 pages: 14 channels, 5 zones, 1 scan list, 8 contacts, 5 RX groups, 2 radio IDs; all decoded and passed internal validation. |
| Write plan with unchanged image | After preserving the radio's live VFO records, plan was **0 pages** (no unnecessary writes). |
| Real single-page write + restore | Changed settings power-on line 2 (`DM-32UV` → `DM-32U2`), plan selected only tag `0x04`; `W` write + readback verified; dry-run matched with 0 diffs; restored original `prewrite.data` (same one page), verified 0 diffs. Radio is back to its original settings. |
| Official CPS interop | CPS v1.60 opened our generated `.data` and displayed the live radio's 14 channels correctly. |

### Observations and caveats

- The radio occasionally did not answer `PASSSTA`/`SYSINFO` when a new session
  opened right after a previous one closed (there is no exit command; the
  firmware ends a session by receive timeout). The client now waits ≥2.2 s
  after closing before reopening and retries the handshake.
- In one case after an identify-only probe the radio stopped answering
  `PSEARCH` until it was power-cycled. Root cause was not established (the
  port remained present). Troubleshooting advice: power-cycle the radio.
- The radio's flash translation layer relocates pages between sessions (the
  last-channel page `0x41` moved and its old page became tag `0x00`). The
  client always rescans tags before writing and never assumes saved page
  addresses remain valid.
- VFO A/B records (last channel page `0x41`) and VFO TX contacts (`0x43`
  `0xFFA/0xFFC`) change when the user tunes the radio; the writer preserves
  the radio's live VFO state because this app has no VFO editor.
- Hardware write was exercised on the settings page (`0x04`) only. Channel,
  zone, scan-list, contact, RX-group and radio-ID encoders are covered by the
  emulator test-suite and by the official CPS loading check, but were not
  individually written to this radio during this session.

## 6. Checklist and unknowns

**Answered:** command set and framing; read/write block format; page-tag
memory model; `.data` slot layout; channel/zone/scan/contact/RX-group/radio-ID
record layouts; core settings and key-function offsets; reliability handling
for CH340 bit-7 faults; hardware read and single-page write verification.

**Unresolved / not verified:** CPS decompilation of the session worker via
REA (no auto-defined procedure at `0x44a210`); some raw/undecoded settings
bytes (APRS schedule details, digital emergency systems and lone-worker
settings on the Extended Settings page, DTMF/two-tone/five-tone lists,
roaming pages, 150k CSV phonebook) are preserved untouched; write passwords
untested; other firmware families (NRF/other HW revisions) not
hardware-tested; add/delete edge cases for contacts and zones on real
hardware not exhaustively tested; encryption key writes validated in the
emulator and `.data` round-trips but not yet exercised on hardware.

The encryption key bank on page `0x10` at `0x300` (32 × `0x2C` entries) is
now decoded and editable; its layout is taken from the live radio backup and
the public reverse-engineering references above.
