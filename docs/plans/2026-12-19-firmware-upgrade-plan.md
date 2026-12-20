# Firmware Upgrade, Full-Page Snapshots & Restore Implementation Plan

> **For agentic workers:** Implement your assigned task strictly within your worktree, following TDD (tests first, verify pass, commit with the repo's configured git user and no AI attribution or co-author trailers, never push).

**Goal:** Add a safe, REA-verified Baofeng DM-32UV Firmware Upgrade flow (core protocol, `.bin` validator, fake bootloader, CLI, and GUI Tools menu) paired with full-page `.dm32bak` snapshots and calibration-guarded restore.

**Architecture:** Three focused, cleanly separated workstreams: (1) pure firmware `.bin` validator, CRC-16/XMODEM, precomputed YMODEM-CRC bootloader engine, and in-process `FakeBootloader` (`dm32cps/firmware.py`, `tests/fake_bootloader.py`, `tests/test_firmware.py`); (2) full-page live comparison & calibration-guarded restore plus `compare-backup`/`restore` CLI (`dm32cps/backup.py`, `dm32cps/radio.py`, `dm32cps/cli.py`, `tests/test_backup_restore.py`); (3) CLI `firmware` command and PySide6 `&Tools` menu dialogs (`dm32cps/gui/firmware_dialog.py`, `dm32cps/gui/backup_dialog.py`, `dm32cps/gui/main_window.py`, `dm32cps/gui/icons.py`, `tests/test_gui_firmware.py`).

**Tech Stack:** Python 3.11+, PySide6 6.12, pyserial, stdlib `unittest`.

**Spec:** [`docs/plans/2026-12-19-firmware-upgrade-design.md`](2026-12-19-firmware-upgrade-design.md)

## Global Constraints

- Python 3.11+, PySide6 6.12 (Fusion style, theme-token aware via `ThemeManager`), `pyserial`, stdlib `unittest` only (no new third-party dependencies).
- Commit with the repository's configured git identity only; **no AI attribution or `Co-authored-by` trailers**; never push.
- Never open or write to a physical serial port during tests; all protocol and GUI tests run strictly against `FakeBootloader` and `FakeRadio` with `QT_QPA_PLATFORM=offscreen`.
- Existing 83 tests must continue to pass untouched; keep every existing keyboard shortcut intact.
- Normal writes (`Dm32Radio.write_page`, `plan_write`, `plan_backup_restore` default) must **never** write `CALIBRATION_TAGS` (`0x02`, `0x69`).
- All confirmation modals default to **Cancel**.

## Review Focus

1. **Cable disconnect mid-transfer (`SerialException` / `OSError` / empty read)**: `BootloaderSession.flash()` must wrap serial transport exceptions into `FirmwareFlashError(radio_touched=True, ...)` with explicit `SK1 + PTT` recovery instructions instead of leaking raw pyserial errors, and must always close the port it opened.
2. **Block sequence wrap (`0xFF → 0x00`) and non-1024-aligned tail**: Images > 255 KiB must wrap `seq` from `0xFF` to `0x00` (complement `0xFF`), and tails `< 1024` bytes must switch to `SOH` (`0x01`) 128-byte blocks padded with `0x1A` (exact `DMR_CPS.exe` `FUN_00423a60` behavior).
3. **Cancel boundary (`radio_touched` lock)**: Cancelling during steps 1–6 (before Block 0) must abort cleanly with `FlashCancelledError(radio_touched=False)` and zero flash modifications; once Block 0 is sent (`radio_touched=True`), cancel requests must be ignored (and the GUI Cancel button disabled).
4. **Cross-family `.bin` and malformed headers**: A `BFUV32-V2` file with a `DM32.00.*` or `DM32.NRF.*` payload version string must be rejected by default when `current_firmware` is `DM32.01.*`; a file with only `'E'` at `0xFD` (missing `'N'`, `'D'`), non-`0xFF` header padding, `\x7fELF`, `.data` length, blank first 16 payload bytes, or body > `0xF4000` must be rejected.
5. **Calibration restore token & diff gate**: `plan_backup_restore(..., include_calibration=True)` must refuse without exact `confirm_calibration_token="RESTORE CALIBRATION"`, must plan 0 calibration writes when live `0x02`/`0x69` are byte-identical, and must refuse when backup `model` differs from radio `model`.

---

## Wave 1 (Parallel Worktrees: Tasks 1 & 2)

### Task 1: Firmware Validator, Bootloader Protocol Engine & Fake Bootloader

**Files:**
- Create: `dm32cps/firmware.py`
- Create: `tests/fake_bootloader.py`
- Create: `tests/test_firmware.py`

**Interfaces:**
- Consumes: `dm32cps.protocol.PortAccessError`, `serial.Serial`, `serial.SerialException`
- Produces (exported from `dm32cps/firmware.py`):
  - Constants:
    - `FW_BAUD = 115200`
    - `FW_MODEL_ID = b"BFUV32-V2"`
    - `FW_HEADER_LEN = 0x100`
    - `FW_HEADER_END = b"END"`
    - `FW_APP_BASE = 0x0300C000`
    - `FW_FLASH_END = 0x03100000`
    - `FW_MAX_BODY_LEN = 0xF4000` (`999_424`)
    - `FW_MAX_FILE_LEN = FW_HEADER_LEN + FW_MAX_BODY_LEN` (`999_680`)
    - `FW_STOCK_FILE_LEN = 860_416`
    - `FW_STOCK_BODY_LEN = 860_160`
    - `SOH = 0x01`, `STX = 0x02`, `EOT = 0x04`, `ACK = 0x06`, `NAK = 0x15`, `CAN = 0x18`, `CRC_REQ = 0x43`, `PAD_BYTE = 0x1A`
  - Exceptions:
    - `FirmwareError(Exception)` — validation or file errors (before talking to radio)
    - `FirmwareFlashError(Exception)` — fields: `step: str`, `radio_touched: bool`, `block_index: int | None`, `received: bytes`, `recovery_hint: str`
    - `FlashCancelledError(FirmwareFlashError)` — always `radio_touched=False`
  - Dataclasses:
    - `FirmwareImage`: `path: str`, `filename: str`, `model_id: str`, `file_size: int`, `body_size: int`, `body: bytes`, `file_sha256: str`, `body_sha256: str`, `detected_version: str | None`, `detected_family: str | None`, `warnings: tuple[str, ...]`, `stx_blocks: int`, `soh_blocks: int` (property `total_blocks -> int`)
    - `DataBlockFrame`: `index: int` (1-based), `seq: int` (`0..255`), `kind: int` (`STX` or `SOH`), `frame: bytes` (`seq`, `~seq`, payload, BE CRC16)
    - `TransferPlan`: `image: FirmwareImage`, `block0_name: str`, `block0_payload: bytes` (128 B), `block0_frame: bytes` (132 B), `data_blocks: tuple[DataBlockFrame, ...]`
    - `FlashResult`: `model_id: str`, `blocks_sent: int`, `bytes_sent: int`, `erase_seconds: float`, `total_seconds: float`, `eot_reply: bytes`
  - Pure functions:
    - `crc16_xmodem(data: bytes, init: int = 0) -> int`
    - `extract_firmware_family(version: str | None) -> str | None` (e.g. `"DM32.01.L01.048"` → `"DM32.01"`, `"DM32.NRF.01.049"` → `"DM32.NRF"`)
    - `detect_firmware_version(body: bytes) -> str | None`
    - `validate_firmware_bytes(data: bytes, *, filename: str = "firmware.bin", path: str = "", expected_sha256: str | None = None, current_firmware: str | None = None, allow_family_mismatch: bool = False) -> FirmwareImage`
    - `load_firmware_file(path: str, *, expected_sha256: str | None = None, current_firmware: str | None = None, allow_family_mismatch: bool = False) -> FirmwareImage`
    - `build_transfer_plan(image: FirmwareImage) -> TransferPlan`
  - Bootloader transport:
    - `BootloaderSession(port: str | None = None, *, baud: int = FW_BAUD, step_timeout: float = 1.0, ymodem_timeout: float = 5.0, erase_timeout: float = 60.0, block_timeout: float = 10.0, open_settle: float = 0.5, pre_send_delay: float = 0.01, init_retries: int = 3, trace: Callable[[str, bytes], None] | None = None, progress: Callable[[str, int, int], None] | None = None, on_phase: Callable[[str, bool], None] | None = None, ser=None)`
      - Supports context manager (`__enter__`/`__exit__`), `open()`, `close()` (only closes port it opened itself unless `close()` called explicitly).
      - `flash(image: FirmwareImage, *, cancel_check: Callable[[], bool] | None = None) -> FlashResult`: builds `TransferPlan`, runs exact 9-step CPS v1.60 sequence through a single guarded `_send_frame()` helper, checks `cancel_check` before each pre-erase step (steps 1–7 before sending Block 0), sets `radio_touched=True` and calls `on_phase("erase", True)` right before transmitting Block 0, ignores `cancel_check` once `radio_touched=True`, wraps any `SerialException`/`OSError` into `FirmwareFlashError`.
  - Produces (exported from `tests/fake_bootloader.py`):
    - `FakeBootloader(model_id=b"BFUV32-V2", *, silent=False, bad_step2=False, nak_on_block=None, can_on_block=None, timeout_on_step=None, timeout_on_block=None, disconnect_on_block=None, erase_delay_reads=0, silent_eot=False, eot_byte=0x43)`
    - `FakeBootloaderSerial(bootloader: FakeBootloader)` — pyserial-compatible object (`dtr`, `rts`, `timeout`, `write_timeout`, `write`, `read`, `flush`, `reset_input_buffer`, `close`, plus `tx_log: list[bytes]`) that raises `serial.SerialException("device disconnected")` when `disconnect_on_block` triggers.
    - `make_test_firmware_bin(body: bytes, *, model_id: bytes = b"BFUV32-V2", version: bytes | None = b"DM32.01.01.049") -> bytes` helper for tests.

- [ ] **Step 1: Write `tests/fake_bootloader.py` and `tests/test_firmware.py` covering:**
  - `crc16_xmodem(b"123456789") == 0x31C3` and `crc16_xmodem(b"") == 0`.
  - Header/payload validation: valid stock-like image, non-stock valid size warning, wrong model (`BF1801-V1`), missing/partial `END` (`E\xff\xff` must fail!), non-`0xFF` padding in `0x09..0xFC`, `\x7fELF`, `.data` file (659,456 B), empty body, blank 16 bytes (`0x00*16` and `0xFF*16`), oversized body (`0xF4001`), SHA-256 match/mismatch, embedded version extraction (`DM32.01.01.049`, `DM32.00.01.048`, `DM32.NRF.01.049`), family mismatch blocked by default and allowed with `allow_family_mismatch=True`.
  - `build_transfer_plan`: exact Block 0 layout (`<name>\0<decimal_body_len>` zero-padded, BE CRC), stock 840-block STX plan, non-1024-aligned tail switching to 128-byte SOH blocks padded with `0x1A`, >256-block sequence wrap `0xFF → 0x00` with complement `0xFF`.
  - Full `BootloaderSession.flash()` against `FakeBootloaderSerial` (fast timeouts `0.05 s`, `open_settle=0`, `pre_send_delay=0`):
    - Happy path with >256 blocks + SOH tail (e.g. `260 * 1024 + 200` bytes) — verify reassembled body matches byte-for-byte, `dtr == True` and `rts == True`, exact step bytes (`52`, `4D 00 00 00 01`, `06`, `45 00 00 00 00`, `31`, `01`, Block 0, STX/SOH blocks, `04`), silent EOT still succeeds.
    - Failure modes: silent radio (`timeout`), wrong model (`BF1801-V1` → `radio_touched=False`), bad step 2 reply (`radio_touched=False`), timeout at step 5/6/7 (erase timeout → `radio_touched=True`), NAK (`0x15`) on block 5 (`radio_touched=True`, `block_index=5`, recovery hint mentions `SK1 + PTT`), CAN (`0x18`) on block 3 (`radio_touched=True`), cable unplug (`SerialException`) on block 4 (`radio_touched=True`), cancel before Block 0 (`FlashCancelledError`, `radio_touched=False`, bootloader never erased), cancel requested *after* Block 0 is ignored and flash completes.
- [ ] **Step 2: Run `python3 -m unittest tests.test_firmware -v` and confirm failure (module missing).**
- [ ] **Step 3: Implement `dm32cps/firmware.py`.**
- [ ] **Step 4: Run `python3 -m unittest tests.test_firmware -v` and full existing test suite to confirm all pass.**
- [ ] **Step 5: Commit `dm32cps/firmware.py`, `tests/fake_bootloader.py`, `tests/test_firmware.py`.**

---

### Task 2: Full-Page Backup Comparison, Calibration-Guarded Restore & CLI (`compare-backup`, `restore`)

**Files:**
- Modify: `dm32cps/radio.py` (add `allow_calibration: bool = False` guard to `write_page`)
- Modify: `dm32cps/backup.py` (add live comparison, restore planning, restore execution)
- Modify: `dm32cps/cli.py` (add `compare-backup` and `restore` subcommands)
- Create: `tests/test_backup_restore.py`

**Interfaces:**
- Consumes: `dm32cps.protocol` (`PAGE`, `CALIBRATION_TAGS`, `UPLOAD_TAGS`, `TAG_FREE`, `TAG_STALE`, `TAG_SETTINGS`, `TAG_ZONE_FIRST`, `TAG_CHANNEL_LAST`, `TAG_TX_CONTACT_HIGH`, `ProtocolError`), `dm32cps.radio.Dm32Radio`, `tests.fake_radio` (`FakeRadio`, `FakeSerial`)
- Produces:
  - In `dm32cps/radio.py`:
    - `Dm32Radio.write_page(self, addr: int, data: bytes, *, allow_calibration: bool = False) -> None`: unchanged behavior when `allow_calibration=False` (refuses `CALIBRATION_TAGS`); when `allow_calibration=True`, permits `CALIBRATION_TAGS` while keeping all alignment, `codeplug_range`, ACK, and full read-back byte comparison checks.
  - In `dm32cps/backup.py`:
    - `CALIBRATION_CONFIRM_TOKEN = "RESTORE CALIBRATION"`
    - `PageDiff`: `tag: int`, `category: str` (`"codeplug"`, `"other"`, `"calibration"`), `status: str` (`"same"`, `"different"`, `"missing_on_radio"`, `"extra_on_radio"`), `backup_address: int | None`, `radio_address: int | None`, `diff_bytes: int`
    - `BackupComparison`: `backup_firmware: str | None`, `radio_firmware: str | None`, `backup_model: str`, `radio_model: str`, `pages: list[PageDiff]`, `free_pages: int`, `radio_pages: dict[int, bytes]`, `radio_addresses: dict[int, int]`, `free_addresses: list[int]`; helper properties `calibration_pages`, `codeplug_pages`, `other_pages`, `calibration_differs -> bool`, `summary() -> str`
    - `RestorePlanItem`: `tag: int`, `category: str`, `address: int`, `data: bytes`, `kind: str` (`"update"` or `"new"`), `diff_bytes: int`
    - `RestorePlan`: `comparison: BackupComparison`, `items: list[RestorePlanItem]`, `skipped_calibration: list[int]`, `skipped_identical: list[int]`, `includes_calibration: bool`; `summary() -> str`
    - `compare_backup_with_radio(radio, backup: RadioBackup, *, progress=None) -> BackupComparison` (strictly read-only: identifies if needed, enters program mode if needed, scans pages, reads every live page in backup + calibration tags on radio, computes exact byte diff counts; never writes).
    - `plan_backup_restore(radio, backup: RadioBackup, *, comparison: BackupComparison | None = None, include_other_pages: bool = True, include_calibration: bool = False, confirm_calibration_token: str = "", preserve_live_vfo: bool = True, progress=None) -> RestorePlan`:
      - If `include_calibration=True`: raises `ValueError` unless `confirm_calibration_token == CALIBRATION_CONFIRM_TOKEN`; raises `ProtocolError` if `backup.model` and `radio.info.model` are both non-empty and differ; only includes `CALIBRATION_TAGS` entries whose status is `"different"` or `"missing_on_radio"` (never writes identical calibration pages).
      - Normal pages ordered by `UPLOAD_TAGS` first, then sorted remaining `"other"` tags, then sorted `"calibration"` tags last (only if opted in).
      - Preserves live VFO/display bytes on `0x04`/`0x41`/`0x43`/`0x5C` when `preserve_live_vfo=True` (matching `image.plan_write`).
    - `execute_backup_restore(radio, plan: RestorePlan, *, confirm_calibration_token: str = "", progress=None) -> int`:
      - Double-checks: if any item has `item.tag in CALIBRATION_TAGS`, requires `plan.includes_calibration and confirm_calibration_token == CALIBRATION_CONFIRM_TOKEN`, else raises `ValueError`.
      - Calls `radio.write_page(item.address, item.data, allow_calibration=(item.tag in CALIBRATION_TAGS))`.
  - In `dm32cps/cli.py`:
    - `compare-backup FILE [--port /dev/ttyUSB0] [--password PW]`
    - `restore FILE [--port /dev/ttyUSB0] [--password PW] [--dry-run] [--yes] [--codeplug-only] [--include-calibration] [--i-understand-calibration-risk]`
      - `--include-calibration` without `--i-understand-calibration-risk` exits non-zero with a clear explanation.

- [ ] **Step 1: Write `tests/test_backup_restore.py` covering:**
  - `Dm32Radio.write_page()` still rejects `0x02` and `0x69` by default, and writes + read-back verifies `0x02` when `allow_calibration=True`.
  - `compare_backup_with_radio()` on a `FakeRadio` with identical calibration (`0x02`), modified settings (`0x04`), missing channel page, and extra page — verifies zero writes, exact `diff_bytes`, and `calibration_differs` False vs True.
  - `plan_backup_restore()` default skips `0x02`/`0x69` even when they differ on the radio; restores differing codeplug + other pages and allocates free pages for missing ones.
  - `plan_backup_restore(..., include_calibration=True)` rejects missing/wrong `confirm_calibration_token`, rejects model mismatch, skips identical `0x02`, and plans `0x02` when it differs + valid token.
  - `execute_backup_restore()` writes and verifies non-calibration pages cleanly; refuses calibration items without token; writes & verifies `0x02` with token.
  - CLI `compare-backup` and `restore --dry-run` and `restore --include-calibration` (without `--i-understand-calibration-risk` refused) tested by patching `Dm32Radio` with `FakeRadio`.
- [ ] **Step 2: Run `python3 -m unittest tests.test_backup_restore -v` and confirm failure.**
- [ ] **Step 3: Implement changes in `dm32cps/radio.py`, `dm32cps/backup.py`, `dm32cps/cli.py`.**
- [ ] **Step 4: Run `python3 -m unittest tests.test_backup_restore tests.test_suite -v` and confirm all pass.**
- [ ] **Step 5: Commit `dm32cps/radio.py`, `dm32cps/backup.py`, `dm32cps/cli.py`, `tests/test_backup_restore.py`.**

---

## Wave 2 (After Wave 1 Merges into `firmware-upgrade`: Task 3)

### Task 3: CLI `firmware` Command & GUI Tools Menu (`Firmware Upgrade…`, `Full-Page Backup…`, `Restore Full-Page Backup…`)

**Files:**
- Modify: `dm32cps/cli.py` (add `firmware` subcommand)
- Modify: `dm32cps/gui/icons.py` (add `"firmware"` and `"restore"` SVG paths)
- Create: `dm32cps/gui/firmware_dialog.py` (`FirmwareUpgradeDialog`, `FirmwareFlashWorker`)
- Create: `dm32cps/gui/backup_dialog.py` (`BackupRestoreDialog`)
- Modify: `dm32cps/gui/main_window.py` (add `&Tools` menu between `&Radio` and `&View` with `Full-Page Backup…`, `Restore Full-Page Backup…`, `Firmware Upgrade…`; session full-backup tracking; busy-state gating)
- Create: `tests/test_gui_firmware.py`

**Interfaces:**
- Consumes:
  - `dm32cps.firmware`: `FirmwareError`, `FirmwareFlashError`, `FlashCancelledError`, `FirmwareImage`, `FlashResult`, `BootloaderSession`, `load_firmware_file`, `build_transfer_plan`
  - `dm32cps.backup`: `CALIBRATION_CONFIRM_TOKEN`, `RadioBackup`, `BackupComparison`, `RestorePlan`, `read_full_backup`, `compare_backup_with_radio`, `plan_backup_restore`, `execute_backup_restore`
  - `tests.fake_bootloader`: `FakeBootloader`, `FakeBootloaderSerial`, `make_test_firmware_bin`
  - `tests.fake_radio`: `FakeRadio`, `FakeSerial`
- Produces:
  - CLI `firmware FILE [--port /dev/ttyUSB0] [--dry-run] [--yes] [--sha256 HEX] [--current-firmware VER] [--allow-family-mismatch]`
    - Validates `FILE`, prints summary + SHA-256 + warnings; `--dry-run` prints transfer plan (`blocks`, `Block 0`, `0x0300C000..`, zero serial I/O) and returns 0.
    - Without `--dry-run`: prints pre-flight checklist (Allow Reset, full-page backup, SK1+PTT green LED), prompts `[y/N]` unless `--yes`, runs `BootloaderSession.flash()`, prints post-flash `SK1 + SK2` reset + restore instructions or exact recovery text on error.
  - `MainWindow` `&Tools` menu:
    - `self.act_full_backup` ("Full-Page Backup…") → reads all live pages including `0x02`/`0x69`, saves `.dm32bak` to `snapshot_dir()` (via Save dialog defaulting to `snapshot_dir()/radio-full-YYYYmmdd-HHMMSS.dm32bak`), records `self.last_full_backup_path`.
    - `self.act_restore_backup` ("Restore Full-Page Backup…") → opens `BackupRestoreDialog`.
    - `self.act_firmware_upgrade` ("Firmware Upgrade…") → opens `FirmwareUpgradeDialog`.
  - `FirmwareUpgradeDialog(parent, *, port, available_ports_fn, radio_info, codeplug, last_full_backup_path, snapshot_dir, on_take_backup=None, session_factory=None)`:
    - `session_factory` defaults to `BootloaderSession` (injectable for offscreen tests against `FakeBootloaderSerial`!).
    - Shows `.bin` picker, optional SHA-256 check field, validation summary (model ID `BFUV32-V2`, detected version & family, size/blocks, SHA-256, radio's current firmware), Allow Reset status/reminder, Full-Page Backup reminder + button, SK1+PTT green-LED instructions, port picker, Start Upgrade button, Cancel button (disabled once `on_phase("erase", True)` fires!), progress bar, and explicit success/recovery banner.
    - Family mismatch disables Start unless explicit mismatch override checkbox is checked.
  - `BackupRestoreDialog(parent, *, port, snapshot_dir, radio_factory=None)`:
    - `radio_factory` defaults to `Dm32Radio` (injectable for offscreen tests against `FakeRadio`!).
    - Lets user open a `.dm32bak`, click **Compare with Radio** (dry-run, read-only), inspects per-page diff table grouped/labelled by category (`Codeplug`, `Other`, `Calibration`), restores non-calibration pages with Cancel-default confirmation, and gates calibration (`0x02`/`0x69`) behind an unchecked opt-in box + typing `RESTORE CALIBRATION` (disabled when calibration pages are identical).

- [ ] **Step 1: Write `tests/test_gui_firmware.py` covering:**
  - CLI `firmware --dry-run` on valid `.bin`, invalid `.bin`, SHA-256 mismatch, and cross-family mismatch (exit codes + output text).
  - `MainWindow` has `&Tools` menu with `Full-Page Backup…`, `Restore Full-Page Backup…`, `Firmware Upgrade…`, all disabled while a radio task is busy.
  - `FirmwareUpgradeDialog`:
    - Rejects invalid `.bin` (keeps Start disabled, displays clear error).
    - Accepts valid `BFUV32-V2` `.bin`, displays model ID, detected version, SHA-256, radio's current firmware, Allow Reset warning when `allow_reset=False`, and backup prompt when no backup taken yet.
    - Blocks cross-family `.bin` (`DM32.00.*` vs `DM32.01.L01.048`) until explicit override checkbox is checked.
    - Runs full flash against `FakeBootloaderSerial` via `session_factory`: verifies Cancel becomes disabled during erase/transfer, progress reaches 100%, and success message mentions `SK1 + SK2` factory reset + restore.
    - Runs failed flash (NAK / disconnect mid-transfer) against `FakeBootloaderSerial`: verifies recovery message explicitly states flash was modified and gives `SK1 + PTT` green LED re-flash instructions.
    - Runs wrong-model failure (`radio_touched=False`): verifies message explicitly states radio flash was NOT modified.
  - `BackupRestoreDialog`:
    - Runs dry-run `Compare with Radio` against `FakeRadio`: displays calibration status (`Identical` vs `Differs`), disables calibration opt-in when identical, enables opt-in only when `0x02` differs, refuses calibration restore without exact `RESTORE CALIBRATION` text, and restores non-calibration pages cleanly without touching `0x02`.
- [ ] **Step 2: Run `QT_QPA_PLATFORM=offscreen python3 -m unittest tests.test_gui_firmware -v` and confirm failure.**
- [ ] **Step 3: Implement CLI `firmware`, icons, `firmware_dialog.py`, `backup_dialog.py`, and `main_window.py` Tools menu.**
- [ ] **Step 4: Run `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v` and confirm every test passes.**
- [ ] **Step 5: Commit all Task 3 changes.**
