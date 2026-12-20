# DM32-CPS

![Status: Beta / Pre-release](https://img.shields.io/badge/status-beta%20%2F%20pre--release-orange)
![Version: v0.1.0](https://img.shields.io/badge/version-v0.1.0-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Built with AI Assistance](https://img.shields.io/badge/built%20with-AI%20assistance-lightgrey)

> **Beta / Pre-release (`v0.1.0`):** DM32-CPS is in active early beta and was **built with AI assistance**. Always read your radio and save a full-page `.dm32bak` backup before writing a codeplug or flashing firmware. Cross-platform builds (Windows, macOS, Linux) are newly introduced—bug reports and hardware test reports are welcome!

A cross-platform programmer (CPS) for **Linux, Windows, and macOS** supporting the **Baofeng DM-32UV / DP570UV** DMR handheld radio. Built by reverse engineering the official Windows **DMR CPS v1.60** package and verifying against real hardware.

![DM32-CPS Overview (Dark)](docs/screenshots/overview.png)

![DM32-CPS Channels (Light)](docs/screenshots/channels-light.png)

## What it does

- **Desktop GUI (PySide6):** Edit channels, zones, scan lists, talk groups, RX group lists, radio IDs, encryption keys, radio settings, and programmable keys with undo, inline validation, plain-English field help, and a built-in DMR glossary.
- **Safe radio read & write:** Reads and writes over USB programming cables on Linux (`/dev/ttyUSB*`, `/dev/ttyACM*`), Windows (`COM*`), and macOS (`/dev/cu.usbserial*`). Every read saves a restorable `.data` snapshot automatically; every write runs a page-diff dry-run first, writes only changed pages, and reads each page back to verify.
- **Full-page backups & firmware flashing:** Dump and compare all live radio pages (`.dm32bak`) with calibration-page (`0x02`/`0x69`) protection, and validate/flash `BFUV32-V2` firmware images through the radio bootloader.
- **Official CPS `.data` compatibility:** Opens and saves standard CPS v1.60 `.data` files, plus CSV import/export for channels and talk groups.
- **Scriptable CLI:** `info`, `read`, `write`, `backup`, `compare-backup`, `restore`, `firmware`, `show`, and `verify`.

For protocol findings, hardware test evidence, and open unknowns, see [`docs/REPORT.md`](docs/REPORT.md).

## Quick start

### Installers & packages

Prebuilt packages are built automatically via GitHub Actions on each release tag (`v*`):

- **Windows (x64):** `.exe` installer (`dm32-cps-*-windows-x64-setup.exe`) and portable `.zip`
- **macOS (Apple Silicon):** `.dmg` disk image (`dm32-cps-*-macos-arm64.dmg`)
- **Arch Linux / Omarchy:** `.pkg.tar.zst` package (`pacman -U ...`) or build locally with `DM32_LOCAL_SRC="$PWD" makepkg -si` inside [`packaging/arch/`](packaging/arch/PKGBUILD)
- **Debian / Ubuntu:** `.deb` package (`sudo apt install ./dm32-cps_*.deb`)
- **Fedora / RHEL / openSUSE:** `.rpm` package (`sudo dnf install ./dm32-cps-*.rpm`)
- **Universal Linux:** `.AppImage` (`chmod +x` and run directly)

See [`docs/PACKAGING.md`](docs/PACKAGING.md) for local build instructions, unsigned-binary notes (Windows SmartScreen / macOS Gatekeeper), and release automation details.

### Requirements (running from source)

- Linux, Windows, or macOS with Python 3.11+
- `pyserial` and `PySide6`
- Baofeng 2-pin K1 USB programming cable (CH340, FTDI, CP210x, or Prolific)

Install dependencies if needed:

```sh
pip install .
```

### USB serial port setup

- **Linux:** Native `.deb`, `.rpm`, and Arch/Omarchy packages install [`packaging/linux/99-dm32-cps.rules`](packaging/linux/99-dm32-cps.rules) automatically. If running from source, either add your user to `uucp` (Arch) / `dialout` (Debian/Ubuntu) or install that udev rule:

```sh
sudo cp packaging/linux/99-dm32-cps.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
# unplug and replug the cable
```

- **Windows:** Plug in the cable and install the CH340/FTDI/CP210x driver if it does not appear as a `COM` port in Device Manager. Make sure no other CPS software has the port open.
- **macOS:** Select the `/dev/cu.*` port (DM32-CPS prefers `/dev/cu.*` automatically). Install the WCH CH340 driver if using a CH340 cable on macOS versions without a built-in driver.

### Run or install

Run straight from a checkout — you can open the bundled demo codeplug right away without a radio connected:

```sh
./tools/dm32-cps examples/demo.data   # GUI with the sample codeplug
./tools/dm32-cps                      # GUI
./tools/dm32cps-cli --help            # CLI (or: python3 -m dm32cps --help)
```

Or install desktop menu entries and `~/.local/bin` launchers (`dm32cps` and `dm32cps-cli`) for your user:

```sh
./tools/install.sh
```

### Basic workflow

1. Connect the programming cable, turn the radio on, and click **Read from Radio** (`Ctrl+R`). A backup snapshot is saved automatically in `~/.local/share/dm32cps/snapshots/`.
2. Edit channels, zones, contacts, and settings across the sidebar pages.
3. Save your work as a `.data` file (`Ctrl+S`) or drag any `.data` file onto the window to open it.
4. Click **Write to Radio** (`Ctrl+W`). Review the diff plan, confirm, and wait for per-page read-back verification.
5. Need to roll back? Choose **File → Open Snapshot…**, pick the earlier snapshot, and write it back.

## Walkthrough & configuration guide

Open [`examples/demo.data`](examples/demo.data) to follow along on your own machine:

```sh
./tools/dm32-cps examples/demo.data
```

The demo file contains 12 fictional channels (analog simplex, CTCSS/DCS repeaters, DMR TS1/TS2 repeaters, Parrot, DMR simplex, an encrypted bench channel, and RX-only NOAA weather), 4 zones, 3 scan lists, 8 talk groups, 3 RX group lists, 2 radio IDs, 3 dummy encryption keys, and pre-configured settings and keys.

> **Tip:** Hover over any form field or label for plain-English help (toggle in **Help → Show Field Help**), or open **Help → DMR Basics…** for a searchable glossary.

### Channels (`Ctrl+2`)

The **Channels** workspace pairs a sortable, filterable table with an inline **Details** inspector on the right (`F6` to toggle).

- **Analog repeaters:** Set Mode to `Analog`, enter RX and TX frequencies (the Offset column calculates the split automatically), choose `25` or `12.5` kHz bandwidth, and set CTCSS/DCS tones in the **Tones** tab.
- **Digital (DMR) channels:** Set Mode to `Digital`, then configure **Color Code**, **Time Slot** (`Slot 1` or `Slot 2`), **TX Contact**, **RX Group**, **Radio ID**, and **TX Admit** in the **DMR** tab.
- **Receive-only channels** (such as weather): Check **Forbid transmit** in the **General** tab.
- **Bulk editing:** Use **More → Import/Export CSV…** to manage large channel lists in a spreadsheet, or **Edit in dialog…** for the full-page editor. Press `Ctrl+Enter` to apply inline edits.

![Channels page with DMR inspector](docs/screenshots/channels.png)

### Every panel & tool

Expand any section below to see the panel and how to configure it.

<details>
<summary><strong>Zones</strong> (<code>Ctrl+3</code>) — organize channels into switchable banks</summary>

Zones control which channels appear together when you turn the radio's zone selector. Click **Add zone** or **Edit…** to name a zone and pick its ordered list of channel numbers. A channel can belong to multiple zones (for example, calling channels in both *Analog Rpts* and *Simplex & Lab*).

![Zones](docs/screenshots/zones.png)

</details>

<details>
<summary><strong>Scan Lists</strong> (<code>Ctrl+4</code>) — choose which channels to scan together</summary>

Create scan lists with the channels you want to monitor, then assign a scan list to individual channels in the **Channels** inspector. Each scan list sets its CTC detection mode, TX channel behavior (current, last active, or designated), and hang time.

![Scan Lists](docs/screenshots/scan-lists.png)

</details>

<details>
<summary><strong>Talk Groups</strong> (<code>Ctrl+5</code>) — digital DMR contacts</summary>

Add DMR contacts with a name, DMR ID, and call type (**Group Call** for talk groups like `9` or `3100`, **Private Call** for Parrot `9990` or individual operators, and **All Call** for `16777215`). DM32-CPS keeps the contact index tables and channel references in sync automatically and supports CSV import/export under **More**.

![Talk Groups](docs/screenshots/talk-groups.png)

</details>

<details>
<summary><strong>RX Group Lists</strong> (<code>Ctrl+6</code>) — listen to multiple talk groups on one channel</summary>

An RX group list lets a digital channel unmute for several talk groups on the same time slot without switching channels. Create a group, add talk group IDs, and assign it in a channel's **DMR** tab.

![RX Group Lists](docs/screenshots/rx-groups.png)

</details>

<details>
<summary><strong>Radio IDs</strong> (<code>Ctrl+7</code>) — your DMR operator ID(s)</summary>

Enter one or more 7-digit DMR IDs with short labels (for example, handheld vs. mobile callsign tags) and select which Radio ID each digital channel transmits with.

![Radio IDs](docs/screenshots/radio-ids.png)

</details>

<details>
<summary><strong>Encryption Keys</strong> (<code>Ctrl+8</code>) — manage the 32 DMR privacy key slots</summary>

Add, edit, rotate in place, or clear keys across slots 1–32 (`Custom`, `ARC4`, `AES128`, `AES256`) with built-in cryptographically random key generation. Key material stays masked by default unless you check **Show key material**, and the table warns which channels reference each key.

*Note: Amateur radio regulations generally prohibit encrypted transmissions. Keys in `examples/demo.data` are dummy values for demonstration only.*

![Encryption Keys](docs/screenshots/encryption-keys.png)

</details>

<details>
<summary><strong>Radio Settings</strong> (<code>Ctrl+9</code>) — display, audio, calls, GPS and recording</summary>

Organized into four tabs: **Display & Power** (startup text, Allow Reset, auto power-off, backlight, screen colors), **Audio & Tones** (beeps, TOT timeout, VOX, mic gains), **Calls & Signaling** (call hold, decode permissions, SMS), and **GPS & Recording** (GPS mode, UTC offset, dual watch, recording). Changes stay pending until you click **Apply changes** or **Revert**.

![Radio Settings](docs/screenshots/radio-settings.png)

</details>

<details>
<summary><strong>Key Functions</strong> (<code>Ctrl+0</code>) — side keys, programmable keys and keypad lock</summary>

Assign short-press and long-press actions for **SK1**, **SK2**, **TK**, **P1**, **P2**, and **P3**, plus automatic keypad lock, knob lock, side-key lock, lock delay, and long-press duration. Click **Apply changes** when finished.

![Key Functions](docs/screenshots/key-functions.png)

</details>

<details>
<summary><strong>Serial Log</strong> (<code>Ctrl+Shift+L</code>) — session trace and troubleshooting</summary>

Shows timestamped radio reads, writes, CH340 bit-7 corrections, validation checks, and snapshot paths. Use **Copy log** when filing a bug report.

![Serial Log](docs/screenshots/serial-log.png)

</details>

<details>
<summary><strong>Full-Page Backup & Restore</strong> (<strong>Tools</strong> menu) — complete radio snapshots</summary>

Use **Tools → Full-Page Backup…** to save every live page (including calibration pages `0x02` and `0x69`) to a `.dm32bak` file. **Tools → Restore Full-Page Backup…** compares the backup against the radio in read-only mode first and blocks writing calibration pages unless you explicitly opt in and type `RESTORE CALIBRATION`.

![Restore Full-Page Backup](docs/screenshots/backup-restore.png)

</details>

<details>
<summary><strong>Firmware Upgrade</strong> (<strong>Tools</strong> menu) — validated bootloader flashing</summary>

**Tools → Firmware Upgrade…** validates `BFUV32-V2` firmware `.bin` files (optional SHA-256 check and firmware-family guard), walks through the pre-flight checklist (**Allow Reset** enabled + full-page backup taken), explains how to enter bootloader mode (`SK1 + PTT` on power-on), and flashes with progress tracking.

![Firmware Upgrade](docs/screenshots/firmware-upgrade.png)

</details>

<details>
<summary><strong>Preferences & DMR Basics</strong> (<code>Ctrl+,</code> and <strong>Help</strong> menu)</summary>

Switch between **System**, **Light**, and **Dark** themes, choose from built-in color schemes, or create and import/export custom accent schemes as JSON. You can also toggle field-help tooltips or open **Help → DMR Basics…** to search common radio programming terms.

![Preferences](docs/screenshots/preferences.png)

![DMR Basics Glossary](docs/screenshots/dmr-basics.png)

</details>

## Keyboard shortcuts

Press `F1` in the app at any time to view this list.

| Action | Shortcut |
| --- | --- |
| Open `.data` / Save / Save As | `Ctrl+O` / `Ctrl+S` / `Ctrl+Shift+S` |
| Undo codeplug edit | `Ctrl+Z` |
| Read from radio / Write to radio | `Ctrl+R` / `Ctrl+W` |
| Rescan serial ports | `F5` |
| Filter list / Edit selected / Delete | `Ctrl+F` / `Enter` or `F2` / `Delete` |
| Copy selected table row (TSV) | `Ctrl+C` |
| Apply inline channel edits | `Ctrl+Enter` |
| Validate codeplug | `F7` |
| Toggle sidebar / channel details | `F9` / `F6` |
| Jump to pages (Overview … Key Functions) | `Ctrl+1` … `Ctrl+9`, `Ctrl+0` |
| Serial Log / Preferences / Help / Quit | `Ctrl+Shift+L` / `Ctrl+,` / `F1` / `Ctrl+Q` |

*Note: `Ctrl+W` writes to the radio rather than closing the window.*

## CLI reference

Serial ports are auto-detected across Linux, Windows, and macOS; pass `--port` explicitly when multiple adapters are connected (for example `--port /dev/ttyUSB0`, `--port COM3`, or `--port /dev/cu.usbserial-0001`).

```sh
# Identify a connected radio
python3 -m dm32cps info

# Read codeplug to .data (and optionally save a full-page .dm32bak backup)
python3 -m dm32cps read -o codeplug.data --backup radio.dm32bak

# Inspect or validate a .data file (and optionally export CSVs)
python3 -m dm32cps show examples/demo.data --csv-dir csv-out
python3 -m dm32cps verify examples/demo.data

# Write a codeplug (dry-run first, then write)
python3 -m dm32cps write codeplug.data --dry-run
python3 -m dm32cps write codeplug.data --yes

# Full-page backup, read-only compare, and guarded restore
python3 -m dm32cps backup -o radio-full.dm32bak
python3 -m dm32cps compare-backup radio-full.dm32bak
python3 -m dm32cps restore radio-full.dm32bak --dry-run

# Validate and flash firmware (dry-run does not open a serial port)
python3 -m dm32cps firmware update.bin --dry-run --current-firmware DM32.01.L01.048
python3 -m dm32cps firmware update.bin --sha256 <expected-hex>
```

## Safety and limitations

- **Unofficial software:** Always read your radio and save a full-page `.dm32bak` backup before writing a codeplug or flashing firmware.
- **Hardware test coverage:** Real-hardware testing was performed on firmware `DM32.01.L01.048` (`DP570UV`). Other DM-32UV firmware families share the `DP570UV` model string and may differ; double-check generated `.data` files in the official CPS if unsure.
- **Preserved areas:** VFO A/B records, roaming lists, DTMF/2-tone/5-tone lists, digital emergency systems, lone-worker settings, and the 50k/150k CSV phonebook are preserved untouched on write. Calibration pages (`0x02`, `0x69`) are never written by normal codeplug writes.
- **Encryption keys:** Stored unencrypted inside `.data` and `.dm32bak` files (matching the official CPS format). Protect files containing real keys.
- **USB cables:** Some CH340 clones flip bit 7 on received bytes. DM32-CPS detects and corrects this automatically, though an FTDI cable is more reliable. If a radio stops responding after a session, power-cycle it and check the cable.
- **Compliance:** Only transmit on frequencies and modes you are licensed to use.

## Issues & contributing

- **Found a bug or have an idea?** Open a [Bug Report](.github/ISSUE_TEMPLATE/bug_report.md) or [Feature Request](.github/ISSUE_TEMPLATE/feature_request.md). Please include your radio firmware string (`dm32cps info`), cable chip, and relevant Serial Log lines (with any personal DMR IDs, passwords, or keys removed).
- **Want to contribute?** See [`CONTRIBUTING.md`](CONTRIBUTING.md) for local setup, guidelines, and pull request expectations.
- **Security issue?** See [`SECURITY.md`](SECURITY.md).

Run the test suite locally (uses in-process fake radio and bootloader emulators, no hardware needed):

```sh
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

## Credits and license

Protocol documentation and layouts were reconstructed from the official DMR CPS v1.60 package and cross-checked against public community specs; see [`CREDITS.md`](CREDITS.md) and [`docs/REPORT.md`](docs/REPORT.md).

Licensed under the **MIT License** — see [`LICENSE`](LICENSE).
