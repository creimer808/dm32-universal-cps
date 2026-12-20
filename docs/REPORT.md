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
| String search `(*.bin)` | `ev_45889b8fd0120fcecc03bba69958037da79ff574dcd26fd7a4455ada69612983` | Literal `(*.bin)|*.bin||` at `0x4e5ee8`. |
| Xrefs `(*.bin)` (`0x4e5ee8`) | `ev_c94c3b7c26d7e495bfb14f81224be9d0e84bbb719a0240eaa659cbb26347defb` | Six code sites: `0x41f27d, 0x41f40d, 0x41fb1d, 0x41fd2a` (picture/other bin dialogs) and `0x42354d, 0x42391d` (Firmware Upgrade dialog). |
| Strings `Tool_Firmware`, `IDS_UPLOADERROR`, `IDS_PROMPT_UDLOADSUCC`, `BFUV` | `ev_8d2fa4c7b60e8934fa545db9cdeef6aa4fe214367da6dc638ff9b440e3593271`, `ev_7f65c5c97ec3dbc9422a770f38c9c2bf36931cbcf981f2150d5d35a1abbefc5f`, `ev_bf6fe8417bf16bfa1594bfa162a3fe1b119265af550a4443e8fb9fcf9dc686ce`, `ev_4b61c02cdcd63c0237233717be5073eeb81f4519cf7c4bd4dc85544193b373ed` | `Tool_Firmware` at `0x4e6f8c`; `IDS_UPLOADERROR` at `0x4e5f8c` (xrefs `0x42377c, 0x423aec`, `ev_f068bae23e697d2deda94be04468451eeda25842393ba57c7cc0a8d1eaff44ab`); `IDS_PROMPT_UDLOADSUCC` at `0x4e5f9c` (xref `0x424aa3`, `ev_23dd7b3bf1a05306017fc2a30a55c5fa7223c73d47bea31f1c46dea745307f0c`); `BFUV` absent from Ghidra-defined strings (model ID is read dynamically from the radio). |
| Decompile `FUN_00423510`, `FUN_004236f0`, `FUN_004236b0` | `ev_814fc2360910b55f3a4122ce663ad4f72c27b8ee1f3cfe3275dfb8c2371b8890`, `ev_398062da5291dd8777830ad8e820029eed1ae2ad363cb55290df698eeffb9314`, `ev_d13ecc7e78847489d680e20a8c1aaf98537f846628d8fee1c2dc0392ef8c93fc` | Open `.bin` (loads file into `0x200000`-byte buffer, saves basename in `DAT_004e909c`), Generate `.bin` (256-byte `0xFF`-filled header, model string at `0x00`, `END` at `0xFD..0xFF`), Upgrade button (`AfxBeginThread(FUN_00423a40)`). |
| Disassembly `FUN_00423a60` (upgrade worker) | `ev_d229f99f276ec09a3ed6b54864acfbe30d70d0507f379d0f961d7966d85a425c` | Complete 1,339-instruction disassembly of the firmware upgrade protocol worker (`0x423a60–0x424e93`). Note: Ghidra's decompiler elided `0x423e1d–0x424cbd` as unreachable due to calling-convention recovery on `FUN_0048f630`; all protocol facts below come directly from the disassembly. |
| Decompile `FUN_00424ea0` (CRC-16) | `ev_d2d76a327f6e864fdbcaebd222247f52966700cae3344f7c5ee18ebc7f02905e` | CRC-16/XMODEM: init `0x0000`, polynomial `0x1021`, MSB-first, no reflection, no final XOR. |
| Decompile `FUN_0048f400`, `FUN_0048f570`, `FUN_0048f630` | `ev_caf982f83b8f20b4b076ffaea94227d3ce6e56ca926050dbd599a705bc6fa984`, `ev_62d9c1b83380b6f8bd5f9e6fb51e0d6ac2cff2e4e8f136ccf8bffae5293948e9`, `ev_dc1a848659d2b49b64eb171b000ede0dafc0379103148e1cfe4e5dc52fcc5155` | Serial open (`8N1`, no flow control, DTR & RTS enabled in DCB + `EscapeCommFunction(SETDTR/SETRTS)`), serial write (`PurgeComm(PURGE_RXCLEAR)` + `delay_ms` sleep + `WriteFile`), serial read (1 ms poll loop until `expected` bytes or `GetTickCount` timeout). |
| Read bytes `0x4e5490` (format strings) | `ev_965feeaf5191d64dfe07772a839ed2d520627fa9595659165351732eb801a546` | Confirms `cps.ini` keys `[com]` / `port` / `baudrate` / `type`, `IDS_COMM_FAIL`, `IDS_OPEN_FAIL`, and the exact Block 0 length format string `"%d"` at `0x4e5550` (no trailing space). |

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

### 3.1 Firmware Upgrade protocol (`FUN_00423a60`, YMODEM-CRC dialect)

#### Observed in `DMR_CPS.exe` (REA / Ghidra)

All host-side framing, timeouts, serial settings, header checks and CRC
computation were directly observed in `FUN_00423510`, `FUN_004236f0`,
`FUN_00423a60`, `FUN_00424ea0`, and `FUN_0048f400`/`0048f570`/`0048f630`
(Evidence IDs in §2, JSON in `docs/rea-evidence/12-*.json`–`28-*.json`):

- **Serial port (`FUN_0048f400`, `ev_caf982f8...`)**: 115200 8N1 (baud read
  from `cps.ini` `[com] baudrate`, default `115200`), no hardware or software
  flow control, **DTR and RTS both asserted** (`DCB` `fDtrControl=1`,
  `fRtsControl=1`, plus `EscapeCommFunction(SETDTR)` and `EscapeCommFunction(SETRTS)`).
  Every write (`FUN_0048f570`, `ev_62d9c1b8...`) flushes RX
  (`PurgeComm(PURGE_RXCLEAR)`), sleeps **10 ms**, then transmits.
- **`.bin` container (`FUN_004236f0`, `ev_398062da...`; `FUN_00423a60`,
  `ev_d229f99f...`)**:
  - 256-byte (`0x100`) header, `0xFF`-filled, with the model ID string at
    offset `0x00` and ASCII `END` at `0xFD..0xFF`, followed by the raw
    application payload starting at `0x100`. No checksum or length field is
    stored in the header.
  - Before opening the serial port, `FUN_00423a60` checks
    `buf[0xFD] == 'E' || buf[0xFE] == 'N' || buf[0xFF] == 'D'` (an `OR` in the
    vendor binary; on failure, shows `IDS_UPLOADERROR`).
  - `DMR_CPS.exe` does **not** hardcode `BFUV32-V2` (confirmed by negative
    search `ev_4b61c02c...`), does **not** check a file checksum, does **not**
    enforce a maximum image size (its buffer is 2 MiB), and does **not** check
    hardware/firmware family strings inside the payload.
- **CRC-16 (`FUN_00424ea0`, `ev_d2d76a32...`)**: CRC-16/XMODEM (poly `0x1021`,
  init `0x0000`, MSB-first, no reflection, no final XOR), transmitted
  big-endian (high byte first).
- **Wire sequence (`FUN_00423a60`, `ev_d229f99f...`)**:
  1. Wake/init: TX `52` (`'R'`) → RX `06` (timeout 500 ms).
  2. Model query: TX `4D 00 00 00 01` → RX 3 bytes with `rx[0] == 0x4D`
     (`'M'`), model length `N = rx[2]` (timeout 500 ms).
  3. Model ID: TX `06` → RX `N` bytes (timeout 500 ms); compared byte-for-byte
     against `file[0:N]`. On mismatch, closes port and shows `IDS_ERRORMODEL`.
  4. Exit command mode: TX `45 00 00 00 00` → RX `06` (timeout 500 ms).
  5. Start YMODEM: TX `31` (`'1'`) → RX `43` (`'C'`, timeout 5,000 ms).
  6. Block 0 prompt: TX `01` (`SOH`) → RX `43` (`'C'`, timeout 5,000 ms).
  7. Block 0 (header + flash erase): TX `00 FF` + 128-byte zero-padded payload
     `<basename>\0<decimal(file_len - 0x100)>` (format `"%d"` at `0x4e5550`,
     `ev_965feeaf...`, no trailing space) + 2-byte BE CRC-16 (132 bytes total)
     → RX `06 43` (timeout 20,000 ms).
  8. Data loop (starts at file offset `0x100`, `seq = 1`, wraps `0xFF → 0x00`):
     - If `remaining >= 1024`: TX `02` (`STX`) → RX `43` (timeout 10,000 ms),
       then TX `seq`, `~seq & 0xFF`, 1024 data bytes, 2-byte BE CRC-16 (1028 B)
       → RX `06` (timeout 10,000 ms).
     - Else (`remaining < 1024`): TX `01` (`SOH`) → RX `43` (timeout 10,000 ms),
       then TX `seq`, `~seq & 0xFF`, 128 bytes (tail padded with `0x1A`), 2-byte
       BE CRC-16 (132 B) → RX `06` (timeout 10,000 ms).
     - **No NAK/retry**: any reply other than `0x43` / `0x06` immediately closes
       the port and aborts with `IDS_COMM_FAIL`.
  9. Finish: TX `04` (`EOT`), reads 1 byte (timeout 5,000 ms, return value and
     byte ignored), closes port, shows `IDS_PROMPT_UDLOADSUCC`. No trailing
     zero-blocks are sent (refuting the unverified note in some community docs
     about seven 130-byte zero blocks).
- **Addresses**: the CPS transmits **no flash addresses**; target placement is
  entirely controlled by the radio's bootloader.

#### Inferred / community-corroborated (radio bootloader side, not observable in `DMR_CPS.exe`)

Cross-checked against RadioFoundry (`hardware-dm32.md` §13, `serial_loader.py`),
`pskillen/codeplug-studio` (#1363, `firmware.md`), `awkaplan/dm32uv-kraken`
(`web/lib/radio.js`, `image.js`), `Chicago-Offline/dm32-info` (`FIRMWARE.md`),
and Baofeng's official guide:

- Bootloader entry: power off, hold **SK1 + PTT**, power on until LED turns
  solid green; some sources note plugging the cable in *after* entering update
  mode avoids hanging the bootloader.
- Bootloader reports `4D 01 09` at step 2 and `BFUV32-V2` at step 3, and
  answers steps 1–3 only once per power-on (cannot probe and restart without a
  power cycle).
- Program flash layout: bootloader at `0x03000000–0x0300BFFF` (48 KiB, never
  touched by the updater); application flashed starting at `0x0300C000` up to
  `0x03100000` (`0xF4000` = 999,424 bytes max body; `999,680` bytes total with
  256-byte header). Stock `DM32_L01_048_20250821.bin` is `860,416` bytes
  (`860,160`-byte body = 840 × 1 KiB STX blocks).
- Block 0 triggers erasure of the application area (`~12.6–15 s` observed in
  community measurements); nothing in flash is modified prior to Block 0.
- Bootloader error signaling: `dm32uv-kraken` (citing `dm32uv-re`) reports the
  bootloader sends `CAN CAN` (`18 18`) on bad CRC or oversized image, rather
  than `NAK` (`15`); whether the bootloader accepts block retransmissions after
  a NAK/error is not confirmed by `DMR_CPS.exe` (which always aborts).
- Hardware families: `DM32.01.*` (ROW), `DM32.00.*` (HR-Vocoder), and
  `DM32.NRF.*` all share the same `BFUV32-V2` header magic and `DP570UV` CPS
  model string; flashing across families causes a soft-brick (recoverable via
  SK1+PTT update mode). Stock images embed their `DM32.<fam>.<subver>.<rev>`
  version string in the payload body.

#### Unknown / unverified on this hardware (`DM32.01.L01.048`, CH340 on `/dev/ttyUSB0`)

- Bootloader interaction on this specific radio and CH340 cable has **not** been
  tested yet (including whether CH340 exhibits the bit-7 RX fault in bootloader
  mode, whether DTR/RTS assertion affects bootloader entry with the cable
  attached, exact erase duration, and whether `EOT` returns `0x43`, `0x06`, or
  reboots immediately).
- Whether the bootloader accepts `0x15` NAK retries or aborts immediately with
  `0x18 0x18` on CRC error.
- Whether flashing stock firmware on this unit preserves calibration pages
  (`0x02`/`0x69`) across the post-update factory reset (SK1 + SK2), and whether
  writing calibration pages back over the stock `PROGRAM` `W` command is even
  accepted by the firmware or safe.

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
for CH340 bit-7 faults; hardware read and single-page write verification;
firmware upgrade host protocol, `.bin` 256-byte header format, CRC-16/XMODEM,
DTR/RTS & timing, block framing, and EOT termination from `DMR_CPS.exe`
(`FUN_00423a60`, `FUN_00424ea0`, `FUN_0048f400`/`570`/`630`).

**Unresolved / not verified:** CPS decompilation of the codeplug session worker
via REA (no auto-defined procedure at `0x44a210`); some raw/undecoded settings
bytes (APRS schedule details, digital emergency systems and lone-worker
settings on the Extended Settings page, DTMF/two-tone/five-tone lists,
roaming pages, 150k CSV phonebook) are preserved untouched; write passwords
untested; other firmware families (NRF/other HW revisions) not
hardware-tested; add/delete edge cases for contacts and zones on real
hardware not exhaustively tested; encryption key writes validated in the
emulator and `.data` round-trips but not yet exercised on hardware; bootloader
interaction on this specific radio and CH340 cable (bit-7 behavior, erase
timing, NAK vs CAN handling, EOT reply); calibration page (`0x02`/`0x69`)
preservation across factory reset and writability over stock `W`.

The encryption key bank on page `0x10` at `0x300` (32 × `0x2C` entries) is
now decoded and editable; its layout is taken from the live radio backup and
the public reverse-engineering references above.
