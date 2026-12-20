# Firmware Upgrade, Full-Page Snapshots & Restore Design

Date: 2026-12-19 · Branch: `firmware-upgrade`

## Intent

Add a safe, vendor-compatible **Firmware Upgrade** workflow (`Tools → Firmware Upgrade…` and CLI `firmware`) to DM32-CPS for the Baofeng DM-32UV (DP570UV), paired with **Full-Page Backup & Restore** (`.dm32bak`, calibration pages `0x02`/`0x69` included) so the user can recover completely after the mandatory post-update factory reset (`SK1 + SK2`), without risking their only radio.

## Grounding & Evidence

The host-side firmware upgrade protocol is directly observed in the shipped official CPS v1.60 binary (`DMR_CPS.exe`, SHA-256 `1417faf067e58c6022795e2e61f90671546dc65d8585100b6456baf3fbe28929`) via REA/Ghidra (`FUN_00423510`, `FUN_004236f0`, `FUN_00423a60`, `FUN_00424ea0`, `FUN_0048f400`/`570`/`630`) and cross-checked against community implementations (RadioFoundry, Codeplug Studio #1363, Kraken, `Chicago-Offline/dm32-info`). All REA Evidence IDs and the observed/inferred/unknown boundary are recorded in `docs/REPORT.md` §2 and §3.1 and `docs/rea-evidence/12-*.json`–`28-*.json`.

## Non-Negotiable Safety Rules

1. **No unapproved hardware bootloader traffic**: Nothing is sent to a real radio in bootloader mode without explicit user confirmation.
2. **Full fake-bootloader testing first**: Every protocol path and fault mode (wrong model, bad header, NAK, CAN, timeout at each step, cable unplug mid-transfer, erase timeout, block number wrap, SOH tail, silent EOT) must pass against an in-process fake bootloader before any real-radio test.
3. **Strict image validation & bootloader protection**:
   - Only valid DM-32UV `BFUV32-V2` images are accepted.
   - The bootloader never receives flash addresses from the host (application flash at `0x0300C000..0x03100000` is enforced by the radio's bootloader; the 48 KiB bootloader at `0x03000000..0x0300BFFF` is never touched). Our validator additionally enforces `1 <= body_len <= 0xF4000` (999,424 bytes; max file 999,680 bytes).
   - Hardware family mismatches (e.g. `DM32.00.*` or `DM32.NRF.*` against a `DM32.01.*` radio) are blocked by default.
4. **Pre-flash guardrails**:
   - Display file identity (`BFUV32-V2`), detected version/family, payload size, block count, SHA-256, and the radio's current firmware.
   - Remind the user to enable **Allow Reset** in Radio Settings (and check the currently loaded codeplug's `allow_reset` flag when available).
   - Prompt the user to take a fresh full-page backup (`.dm32bak`) / read snapshot before flashing, with one-click access to take it right from the dialog.
5. **Safe cancellation**: Cancel is enabled and safe **only before Block 0 (erase)** is transmitted (`radio_touched == False`). Once Block 0 is sent, Cancel is disabled until the transfer finishes or fails, because stopping mid-flash leaves the application area erased.
6. **Calibration protection**: Normal `.data` and `.dm32bak` restores never write calibration pages (`0x02`, `0x69`). Calibration restore exists strictly as an opt-in emergency recovery path after a live byte-for-byte dry-run diff shows differences, requiring explicit separate confirmation.

## Design Decisions

### 1. Firmware `.bin` Validation (`dm32cps/firmware.py`)

Because the `BFUV32-V2` 256-byte container carries **no header checksum** and **no length field** (observed in `FUN_004236f0`), validation combines structural checks, flash-bound checks, payload identity extraction, and optional SHA-256 verification:

- **Header (`0x000..0x0FF`)**:
  - Minimum file length `> 0x100` (256 bytes); reject ELF (`\x7fELF`) and CPS `.data` files (`659,456` bytes) with clear messages.
  - `data[0:9] == b"BFUV32-V2"` (model magic).
  - `data[0xFD:0x100] == b"END"` (strictly all 3 bytes, fixing the vendor CPS's `OR` bug).
  - `data[9:0xFD]` must be all `0xFF` padding (rejects corrupt/non-standard headers).
- **Payload (`0x100..EOF`)**:
  - `1 <= body_len <= 0xF4000` (`999,424` bytes; max total file size `999,680` bytes), keeping the image inside `0x0300C000..0x03100000` (1 MiB program flash minus 48 KiB bootloader).
  - Reject all-zero or all-`0xFF` first 16 payload bytes (blank/erased image).
  - Note in warnings (non-fatal) if total file size differs from the standard stock size (`860,416` bytes / `860,160` body).
- **Embedded firmware version & hardware family**:
  - Scan payload for ASCII pattern `DM32\.[0-9A-Z]{2,4}\.[0-9A-Z]{2,4}\.[0-9]{3}` (checking known stock offsets `0xAB858`, `0xADA20`, `0xADAA0`, `0xAEA44`, `0xAEA84` relative to flash base `0x03000000`, i.e. minus `0xC000` in body, then full body scan).
  - Extract family prefix (`DM32.01`, `DM32.00`, `DM32.NRF`, etc.).
  - If the radio's current firmware family is known (e.g. `DM32.01` from `DM32.01.L01.048`) and the file's detected family differs, treat as a **blocking mismatch** unless explicitly overridden (`--allow-family-mismatch` in CLI, explicit danger acknowledgment in GUI). If no version string is found in the payload, show `Unknown (custom/untagged image)` and a clear warning.
- **Digest verification**:
  - Always compute and display SHA-256 of the `.bin` file (and body).
  - Support optional expected SHA-256 verification (`expected_sha256` parameter / CLI `--sha256` / optional GUI field) so users can verify official downloads before flashing.

### 2. Bootloader Wire Protocol & Transfer Engine (`dm32cps/firmware.py`)

Implements the exact REA-verified `DMR_CPS.exe` (`FUN_00423a60`) dialect with safer timeouts and a single guarded send path:

- **Serial settings**: `115200 8N1`, no flow control, `dtr = True`, `rts = True` (matching `FUN_0048f400`). After opening, sleep `0.5 s` and flush input buffer. Before every frame, flush input buffer and sleep `10 ms` (matching `FUN_0048f570`).
- **Precomputed transfer plan (`TransferPlan`)**:
  - Built completely from the validated `FirmwareImage` before opening the port.
  - Block 0 payload (128 bytes): `<ascii_basename>\0<decimal(body_len)>` zero-padded to 128 bytes (`basename` truncated to ≤100 ASCII chars if needed so `<name>\0<size>` always fits). Frame: `00 FF` + 128 B + 2 B big-endian CRC-16/XMODEM (`132` bytes).
  - Data blocks from `body` starting at offset 0, `seq = 1`, wrapping `0xFF → 0x00`:
    - While `remaining >= 1024`: `STX` (`0x02`), frame `seq`, `(~seq) & 0xFF`, 1024 B data, 2 B big-endian CRC-16/XMODEM (`1028` bytes).
    - While `0 < remaining < 1024`: `SOH` (`0x01`), frame `seq`, `(~seq) & 0xFF`, 128 B data (tail padded with `0x1A`), 2 B big-endian CRC-16/XMODEM (`132` bytes).
- **Wire sequence**:
  1. `init`: TX `52` → RX `06` (timeout `1.0 s`; up to 3 attempts before any destructive step, reading past up to 8 stray bytes, then sleeping `0.2 s` and flushing late ACKs).
  2. `model-query`: TX `4D 00 00 00 01` → RX 3 bytes with `rx[0] == 0x4D`, `model_len = rx[2]` (`1 <= model_len <= 32`), timeout `1.0 s`.
  3. `model-id`: TX `06` → RX `model_len` bytes, timeout `1.0 s`. Must match `image.model_id` (`b"BFUV32-V2"`) byte-for-byte; otherwise abort cleanly (`radio_touched = False`).
  4. `exit-cmd`: TX `45 00 00 00 00` → RX `06`, timeout `1.0 s`.
  5. `start-ymodem`: TX `31` → RX `43`, timeout `5.0 s`.
  6. `soh-block0`: TX `01` → RX `43`, timeout `5.0 s`.
  7. `block0-erase`: Check cancel flag one final time. Set **`radio_touched = True`** immediately *before* transmitting Block 0. TX 132-byte Block 0 → RX `06 43`, timeout **`60.0 s`** (observed erase is 12.6–15 s; vendor CPS uses 20 s).
  8. `data-blocks`: For each precomputed block `i` (`1..total`):
     - TX block-type byte (`0x02` or `0x01`) → RX `43`, timeout `10.0 s`.
     - TX precomputed data frame → RX `06`, timeout `10.0 s`.
     - Report progress `("Writing firmware", i, total)`.
  9. `eot`: TX `04` → read up to 1 byte with `5.0 s` timeout, ignore reply/silence (exact match to `FUN_00423a60`).
- **Error policy (strict fail-closed, matching `DMR_CPS.exe`)**:
  - No blind NAK retries during data transfer (vendor CPS aborts immediately; bootloader reportedly sends `0x18 0x18` CAN-CAN on error, and retry support is unverified on hardware).
  - Distinct, structured error classification in `FirmwareFlashError(step, radio_touched, block_index, received, message)`:
    - `0x15` → bootloader NAKed block
    - `0x18` → bootloader refused transfer (`CAN`)
    - Timeout / empty read → timed out waiting for bootloader
    - `serial.SerialException` / `OSError` → cable disconnected or port error
    - Wrong model ID → stopped before erase (`radio_touched=False`)
    - Cancel requested before Block 0 → `FlashCancelledError(radio_touched=False)`
  - Every `radio_touched=True` error includes clear recovery guidance: power off radio (remove/refit battery if unresponsive), hold **SK1 + PTT** while powering on until green LED lights, and flash again — the bootloader region (`0x03000000–0x0300BFFF`) is untouched.

### 3. Full-Page Snapshots & Calibration-Guarded Restore (`dm32cps/backup.py`, `dm32cps/radio.py`)

- **Snapshot storage**:
  - Keep existing automatic `.data` read snapshots (`radio-read-YYYYmmdd-HHMMSS.data`).
  - Add full-page `.dm32bak` snapshots (`radio-full-YYYYmmdd-HHMMSS.dm32bak`) in the same snapshot directory (`~/.local/share/dm32cps/snapshots/`) via `Tools → Full-Page Backup…` and inside the Firmware Upgrade pre-flight checklist, using the existing `RadioBackup` format (`dm32cps-backup-v1`, every live page including `0x02` and `0x69`).
- **Read-only live comparison (`compare_backup_with_radio`)**:
  - Scans the connected radio's live pages and compares every page in the `.dm32bak` against the radio's live page for that tag.
  - Classifies each page into:
    - `category`: `"calibration"` (tags in `CALIBRATION_TAGS` = `{0x02, 0x69}`), `"codeplug"` (tags in `UPLOAD_TAGS`), or `"other"` (remaining live vendor/auxiliary pages such as `0x0A`, `0x65`, `0x66`, etc.).
    - `status`: `"same"`, `"different"` (with exact `diff_bytes` count), `"missing_on_radio"`, or `"extra_on_radio"`.
  - Never writes anything. Lets the user verify after a firmware update + `SK1 + SK2` factory reset whether `0x02`/`0x69` stayed byte-identical (`0 bytes differ`).
- **Restore planning & execution (`plan_backup_restore`, `execute_backup_restore`)**:
  - **Default (`include_calibration=False`)**: Plans writes for differing/missing `"codeplug"` pages (in `UPLOAD_TAGS` order, preserving live VFO/display state unless `preserve_live_vfo=False` — default `True` for safety) and optionally `"other"` non-calibration pages (`include_other_pages: bool = True`). **Strictly skips `CALIBRATION_TAGS` (`0x02`, `0x69`)**.
  - **Calibration restore (`include_calibration=True`)**:
    - Never runs unless explicitly opted into **after** a live comparison shows `0x02`/`0x69` actually differ (if identical, 0 calibration pages are planned).
    - Requires an explicit safety guard parameter (`confirm_calibration_token == "RESTORE CALIBRATION"`) at the API level, CLI flags `--include-calibration --i-understand-calibration-risk` (and interactive prompt unless `--yes`), and in the GUI a separate unchecked danger box + typing `RESTORE CALIBRATION` in a dedicated confirmation prompt.
    - `Dm32Radio.write_page(addr, data, *, allow_calibration: bool = False)` keeps `allow_calibration=False` by default so existing codeplug writes can never touch `0x02`/`0x69`; when `allow_calibration=True`, still verifies aligned 4 KiB page inside `codeplug_range` and performs full read-back byte comparison.
    - Refuses calibration restore if the backup's `model` does not match the connected radio's `model` (e.g. `DP570UV`).

### 4. CLI Interface (`dm32cps/cli.py`)

Three new subcommands alongside existing `info`, `read`, `write`, `backup`, `show`, `verify`:

1. `dm32cps firmware FILE [--port /dev/ttyUSB0] [--dry-run] [--yes] [--sha256 HEX] [--current-firmware VER] [--allow-family-mismatch]`
   - Validates `FILE`, prints summary (model ID `BFUV32-V2`, detected version & family, body size, STX/SOH block count, SHA-256, warnings).
   - `--dry-run` validates and prints the full transfer plan (frame count, Block 0 payload, checks) without touching any serial port.
   - Without `--dry-run`: prints pre-flight reminders (Allow Reset, full-page backup, SK1+PTT green LED instructions), waits for explicit confirmation (unless `--yes`), runs `BootloaderSession.flash()`, prints progress, and prints post-flash `SK1 + SK2` factory-reset + restore reminders (or exact recovery text if it fails).
2. `dm32cps compare-backup FILE [--port /dev/ttyUSB0] [--password PW]`
   - Read-only comparison of a `.dm32bak` against the connected radio, printing separate summaries for Codeplug pages, Other live pages, and Calibration pages (`0x02`/`0x69` with exact differing byte counts).
3. `dm32cps restore FILE [--port /dev/ttyUSB0] [--password PW] [--dry-run] [--yes] [--codeplug-only] [--include-calibration --i-understand-calibration-risk]`
   - Runs live comparison, shows exact write plan, stops on `--dry-run`, prompts for confirmation (separate calibration warning + typing `RESTORE CALIBRATION` when `--include-calibration` is active and calibration pages differ), writes and verifies every page.

### 5. GUI Interface (`dm32cps/gui/`)

- **New top-level `&Tools` menu** in `MainWindow` (between `&Radio` and `&View`):
  - `Full-Page Backup…` — connects to radio, reads all live pages including calibration (`read_full_backup`), saves to `~/.local/share/dm32cps/snapshots/radio-full-YYYYmmdd-HHMMSS.dm32bak` (or user-chosen path via Save dialog defaulting to the snapshots folder), reports page count and whether `0x02`/`0x69` were captured.
  - `Restore Full-Page Backup…` — opens `BackupRestoreDialog` (`dm32cps/gui/backup_dialog.py`):
    1. Pick `.dm32bak` (defaults to snapshots dir); shows backup metadata (date, firmware, model, page counts).
    2. Click **Compare with Radio** (dry-run, read-only) → table showing every page grouped by Codeplug / Other / Calibration with status (`Identical`, `Differs (N bytes)`, `Missing on radio`).
    3. **Restore** button (defaults to non-calibration pages only; Cancel is default button in confirmation).
    4. Separate collapsed/guarded **Calibration recovery** box: disabled if `0x02`/`0x69` are identical; if differing, requires checking an opt-in box and typing `RESTORE CALIBRATION` to include `0x02`/`0x69`.
  - `Firmware Upgrade…` — opens `FirmwareUpgradeDialog` (`dm32cps/gui/firmware_dialog.py`):
    - **Step 1 — Select & Verify Image**: `.bin` file picker, optional expected SHA-256 input, live validation results card showing model ID (`BFUV32-V2`), detected version & family, size & block breakdown, SHA-256, and radio's current firmware (from last radio read, if available). Invalid files or unacknowledged family mismatches keep **Flash** disabled.
    - **Step 2 — Pre-flight Safety Checklist**:
      - **Full-page backup**: indicates whether a full-page backup (`.dm32bak`) was taken this session, with a **Take Full-Page Backup Now…** button right in the dialog (runs while radio is still in normal mode!).
      - **Allow Reset reminder**: reminds user to enable *Allow Reset* in Radio Settings before flashing, and shows the current state (`Enabled` / `Disabled — enable and write settings first!`) if a codeplug is loaded.
    - **Step 3 — Enter Bootloader Mode**: clear numbered steps (power off radio → unplug cable if already attached → hold **SK1 + PTT** while turning on → wait for solid **green LED** → release keys → plug cable in → verify port selector).
    - **Step 4 — Flash & Progress**: **Start Firmware Upgrade** button (with final confirmation modal, Cancel default) → background `QThread` worker running `BootloaderSession.flash()`.
      - **Cancel** button is enabled before Block 0 is sent (`Cancel` cleanly aborts with `radio_touched=False`).
      - Once Block 0 erase starts, Cancel is **disabled** and status switches to `"Erasing application flash (up to 60 s) — do not turn off or unplug the radio…"`, then block-by-block progress bar (`"Writing block N / M (X%)"`).
    - **Step 5 — Result & Recovery**:
      - On success: clear next steps (radio reboots automatically; perform **SK1 + SK2** factory reset and choose OK; then restore codeplug via **Tools → Restore Full-Page Backup…** or **File → Open Snapshot…**).
      - On failure: clearly states whether the radio's flash was touched (`radio_touched`), exact failing step/reason, and if touched, explicit recovery instructions (power off, remove/refit battery if needed, hold **SK1 + PTT** to re-enter green-LED bootloader mode, and retry).
- Disabled while any other radio operation is busy (`_update_actions`), matching existing `act_read`/`act_write` guards.

## Architecture & Module Boundaries

| File | Responsibility |
|---|---|
| `dm32cps/firmware.py` (new) | Pure `.bin` validation (`FirmwareImage`, `validate_firmware_bytes`, `load_firmware_file`), `crc16_xmodem`, precomputed `TransferPlan`, `BootloaderSession` with guarded single send site, `FirmwareFlashError`, `FlashCancelledError`. |
| `dm32cps/backup.py` (modify) | Add `PageDiff`, `BackupComparison`, `RestorePlan`, `compare_backup_with_radio`, `plan_backup_restore`, `execute_backup_restore` with strict calibration gating. |
| `dm32cps/radio.py` (modify) | Add `allow_calibration: bool = False` keyword-only guard to `Dm32Radio.write_page` (default `False` preserves existing safety invariant). |
| `dm32cps/cli.py` (modify) | Add `firmware`, `compare-backup`, and `restore` subcommands. |
| `dm32cps/gui/firmware_dialog.py` (new) | `FirmwareUpgradeDialog` + background worker QThread for bootloader flashing. |
| `dm32cps/gui/backup_dialog.py` (new) | `BackupRestoreDialog` + full-page backup/compare/restore QThread workers. |
| `dm32cps/gui/main_window.py` (modify) | Add `&Tools` menu (`Full-Page Backup…`, `Restore Full-Page Backup…`, `Firmware Upgrade…`), track last full-page backup timestamp/path in session, wire busy-state disabling. |
| `dm32cps/gui/icons.py` (modify) | Add clean theme-tinted icons for firmware upgrade / restore if needed. |
| `tests/fake_bootloader.py` (new) | In-process `FakeBootloader` + `FakeBootloaderSerial` implementing the full DM-32UV bootloader state machine with fault injection (wrong model, bad step 2, timeout at any step, NAK, CAN-CAN, mid-transfer `SerialException` unplug, erase timeout, silent EOT, `0xFF→0x00` seq wrap, SOH tail). |
| `tests/test_firmware.py` (new) | Unit tests for CRC-16/XMODEM, `.bin` header/size/family/SHA-256 validation, Block 0 & STX/SOH framing, full transfer & every fault mode against `FakeBootloader`, cancel before vs. after erase. |
| `tests/test_backup_restore.py` (new) | Unit tests for `compare_backup_with_radio`, `plan_backup_restore`, calibration exclusion by default, calibration opt-in token + diff gate, `Dm32Radio.write_page` calibration guard, CLI `firmware --dry-run`, `compare-backup`, `restore --dry-run`. |
| `tests/test_gui_firmware.py` (new) | Offscreen PySide6 tests for Tools menu, `FirmwareUpgradeDialog` validation/warnings/cancel-gating/fake-bootloader flash & failure recovery text, `BackupRestoreDialog` dry-run diff & calibration gate. |

## Testing Strategy

- All existing 83 tests must remain green (`QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests`).
- Full new test suites (`test_firmware.py`, `test_backup_restore.py`, `test_gui_firmware.py`) run strictly offline against `FakeBootloader` and `FakeRadio` — zero hardware access in tests.
- Real hardware testing (if and when requested later) is strictly gated behind explicit per-step approval from the user in chat.

## Risks and Limitations

- **Unverified on physical bootloader**: While the host protocol is verified byte-for-byte against `DMR_CPS.exe` v1.60, bootloader behavior on this specific radio + CH340 cable (e.g. CH340 bit-7 behavior in bootloader mode, exact erase time, `EOT` response) has not yet been tested on hardware.
- **Unverified calibration write on hardware**: Writing tags `0x02`/`0x69` over `PROGRAM` `W` has never been tested on hardware and is kept strictly opt-in behind live diff + typed confirmation.
- **No cryptographic signature**: Stock `BFUV32-V2` files are unsigned and carry no header checksum; SHA-256 verification relies on the user comparing/supplying the expected digest.
