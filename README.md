# DM32-CPS

A Linux-native programmer (CPS) for the **Baofeng DM-32UV / DP570UV** DMR
handheld, built by reverse engineering the official Windows **DMR CPS v1.60**
package with [REA](https://github.com/morluto/rea) and testing against real
hardware.

![Overview (dark)](docs/screenshots/dashboard.png)

![Channels (light)](docs/screenshots/channels-light.png)

## Features

- **Desktop GUI** (PySide6) with a keyboard-friendly layout:
  - Light, Dark or Follow-system appearance and six built-in color schemes;
    make your own scheme from any accent color and import/export it as a
    JSON file (**Edit → Preferences…**, `Ctrl+,`).
  - Plain-English help on every field (hover a field or its label) and a
    searchable **Help → DMR Basics…** glossary for color codes, time slots,
    talk groups, RX group lists, tones, offsets and more. Experienced users
    can turn field help off in **Help → Show Field Help** or Preferences.
- **Radio read / write / snapshots** over the USB programming cable (CH340,
  FTDI, CP210x — anything that creates `/dev/ttyUSB*` or `/dev/ttyACM*`):
  - Read the codeplug from the radio (identify, scan pages, read, validate).
  - Write a codeplug with a **dry-run plan** and explicit confirmation:
    only pages that differ are written, in the vendor CPS order, and each
    page is read back and byte-compared after writing.
  - Every read saves a restorable `.data` snapshot in
    `~/.local/share/dm32cps/snapshots/` (**File → Open Snapshot…**, then
    **Write to Radio** to restore).
  - Full live-page dump (`.dm32bak`, calibration included) from the CLI.
  - Read/write passwords supported by the protocol (prompted when needed).
- **Codeplug editing**:
  - Channels: name, RX/TX frequency, Analog/Digital, power, bandwidth, tones
    (CTCSS/DCS), scan list, squelch, TX admit, talkaround, DMR colour code,
    time slot, TX contact, RX group, radio ID, encryption flag/index, APRS
    and signaling options.
  - Encryption keys: view, add, edit, rotate in place and clear the 32 DMR
    key slots (Custom/ARC4/AES128/AES256), with masked material, CSPRNG
    generation, named key selection per channel and channel-usage warnings.
  - Zones (ordered channel membership), scan lists (members + CTC/TX modes +
    hang time), talk groups / digital contacts (with automatic index tables
    and channel-reference maintenance), RX group lists, radio IDs.
  - Radio settings (display, power-on text, colours, tones, TOT, VOX, call
    and decode options, GPS/APRS-related options, recording) and the six
    programmable keys + keypad lock settings.
  - Undo stack, structural validation, search/filter for channels.
  - CSV import/export for channels and talk groups.
- **CPS `.data` file compatibility**: opens `.data` files saved by the
  official CPS v1.60 and saves `.data` files that the official CPS loads
  (verified by opening a generated file in the vendor application under Wine).
- **CLI** for scripting: `info`, `read`, `write` (`--dry-run`), `backup`,
  `show`, `verify`.

See [`docs/REPORT.md`](docs/REPORT.md) for what was verified with REA, what
was tested on a real DM32.01.L01.048 radio, and what remains unknown.

## Requirements

- Linux with Python 3.11+
- `pyserial` and `PySide6` (already installed on this machine)
- The Baofeng USB programming cable connected to the radio's 2-pin K1 jack
  and the radio switched on.

### Serial port permissions

The CH340 cable appears as `/dev/ttyUSB0` and is normally owned by
`root:uucp` with mode `660`. Either add your user to `uucp` or install a
udev rule:

```udev
# /etc/udev/rules.d/99-dm32-ch340.rules
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ATTRS{idProduct}=="7523", MODE="0660", GROUP="uucp", TAG+="uaccess"
```

```sh
sudo udevadm control --reload-rules && sudo udevadm trigger
# then unplug and replug the cable
```

A quick temporary alternative is `sudo chmod 666 /dev/ttyUSB0`.

## Running

From this directory:

```sh
./tools/dm32-cps                 # GUI
./tools/dm32-cps file.data       # GUI with a .data file
./tools/dm32cps-cli --help       # CLI (or: python3 -m dm32cps --help)
```

Install desktop shortcuts and `~/.local/bin` wrappers for the current user:

```sh
./tools/install.sh
# GUI: dm32cps        CLI: dm32cps-cli
```

The app is also launched as **DM32-CPS** from the desktop's application
launcher after `install.sh`.

### Typical workflow

1. Connect the radio, switch it on, click **Read from radio** in the sidebar
   (or press `Ctrl+R`). Every read also saves a snapshot of what was on the
   radio in `~/.local/share/dm32cps/snapshots/`.
2. Edit channels/zones/contacts/settings in the tabs.
3. Optionally **Save** or **Save As** a `.data` file (`Ctrl+S`).
4. Click **Write to radio…** (`Ctrl+W`). The app first reads and compares
   pages, shows exactly which pages will be written, asks for confirmation,
   then writes and verifies each page.
5. To undo a write, choose **File → Open Snapshot…**, pick the snapshot
   taken before the change, and **Write to radio** again.

### Desktop interface

The PySide6 window uses a standard menu bar (**File**, **Edit**, **Radio**,
**View**, **Help**) and a toolbar with file actions on the left and the radio
actions (**Read from Radio**, **Write to Radio**) on the right; it collapses to
icons on narrow windows. The sidebar shows the radio connection state and
serial port above the page list, grouped into *Codeplug*, *Radio* and *Tools*.

- **Overview** lists what the codeplug contains (click a row to open that
  page), the radio's details once it has been read, and validation results.
- The **Channels** table colors the Mode column (Digital/Analog) and shows
  the repeater offset (`Simplex`, `+0.600`, `−5.000`).

- **Channels** is a list-and-inspector workspace: select a channel to edit its
  fields on the right without reopening a dialog, or use **Edit in dialog…**
  for the complete form. Click column headers to sort, type in **Filter** to
  narrow the list, and use the context menu or toolbar for duplicate/delete.
- **Radio Settings** and **Key Functions** keep edits in the form until you
  choose **Apply changes** (or **Revert**). The Apply bar shows when there are
  unapplied edits, and unapplied edits survive edits made on other pages until
  you apply, revert, undo, or close.
- **Encryption Keys** masks key material by default; **Show key material**
  reveals it and preserves the selected row. All destructive actions name the
  key/channel/contact they remove and default to **Cancel**.
- **Write to Radio…** first compares pages and shows the exact page list, then
  writes and verifies. **Cancel** is the default button in the confirmation.
- On narrow tiled windows (around 800×700) the navigation pane collapses to an
  icon rail and the channel details pane hides automatically; **F9**/**F6**, the
  sidebar toggle, or the **View** menu bring them back without losing state.
- Window geometry, last page, pane visibility, splitter width, recent files,
  and the last opened `.data` file are restored on the next launch. Radio
  passwords, encryption key material, and unsaved changes are never persisted.
- Drag a `.data` file onto the window to open it. If a filtered channel is
  edited so its name no longer matches the filter, the filter clears with an
  inline explanation so the edited channel stays in view.

Keyboard shortcuts (also listed in **Help → Keyboard Shortcuts**, `F1`):

| Action | Shortcut |
| --- | --- |
| Open `.data` / Save / Save As | `Ctrl+O` / `Ctrl+S` / `Ctrl+Shift+S` |
| Undo codeplug change | `Ctrl+Z` (text fields keep their own undo) |
| Read from radio / Write to radio | `Ctrl+R` / `Ctrl+W` |
| Rescan serial ports | `F5` |
| Filter current list | `Ctrl+F` |
| Edit selected item / focus channel editor | `Enter` or `F2` |
| Delete selected table item | `Delete` (confirmation required) |
| Copy selected table row (TSV) | `Ctrl+C` |
| Apply changes in channel editor | `Ctrl+Enter` |
| Validate codeplug | `F7` |
| Toggle navigation pane / channel details | `F9` / `F6` |
| Pages: Overview, Channels, Zones, Scan Lists, Talk Groups, RX Groups, Radio IDs, Encryption, Settings, Key Functions | `Ctrl+1` … `Ctrl+9`, `Ctrl+0` |
| Serial Log | `Ctrl+Shift+L` |
| Preferences | `Ctrl+,` |
| Keyboard shortcuts / Quit | `F1` / `Ctrl+Q` |

`Ctrl+W` is kept as **Write to Radio** for compatibility with this project's
existing workflow; it does not close the window.

### CLI examples

```sh
python3 -m dm32cps info --port /dev/ttyUSB0
python3 -m dm32cps read --port /dev/ttyUSB0 -o codeplug.data --backup radio.dm32bak
python3 -m dm32cps show codeplug.data --csv-dir csv-out
python3 -m dm32cps write codeplug.data --dry-run
python3 -m dm32cps write codeplug.data --yes
python3 -m dm32cps backup --port /dev/ttyUSB0 -o radio-full.dm32bak
```

`write` refuses to proceed if the codeplug has validation issues and will
not write pages unless their tags are in the safe upload list; calibration-
like pages (`0x02`, `0x69`) are never written.

## Project layout

```
dm32cps/
  protocol.py     wire constants, frames, copy merging / bit-7 handling
  radio.py        pyserial session, handshake, block read/write/verify
  backup.py       full live-page backups (.dm32bak, gzip JSON)
  encoding.py     BCD frequency, CTC/DCS tones, text and value lists
  model.py        dataclasses for channels, zones, scans, contacts, settings
  codec.py        parse/encode logical 4 KiB codeplug pages
  image.py        CPS .data load/save, radio read/write planning
  csvio.py        CSV import/export
  template.py     compressed base .data slot template (no user data)
  cli.py          command line interface
  gui/            PySide6 application (theme, pages, dialogs, main window)
tests/
  fake_radio.py   in-process fake DM-32UV radio (protocol + fault injection)
  test_suite.py   unit, codec, CSV, image and radio tests
tools/
  dm32-cps        GUI launcher
  dm32cps-cli     CLI launcher wrapper (installed by install.sh)
  install.sh      user-level desktop/CLI installation
docs/
  REPORT.md       REA findings, validation evidence, limitations
  rea-evidence/   raw REA Evidence JSON from the CPS binary analysis
```

## Testing

```sh
python3 -m unittest discover -s tests -v
python3 -m dm32cps verify codeplug.data
```

The test-suite uses an in-process fake radio; it covers frame framing, BCD
and tone encoders, page copy merging with simulated CH340 bit-7 faults,
channel/zone/scan/contact/RX-group/radio-ID editing, settings, CSV
round-trips, `.data` save/load, write planning, new-page allocation, dry-run
safety and backup round-trips. Offscreen GUI tests cover the channel
list/inspector workflow, filter/selection preservation, dirty Apply bars,
inline validation, dialog defaults, cancellation, shortcuts, narrow-window
adaptation, theme contrast, and session persistence.

## Safety and limitations

- This is **unofficial software**. Read the radio before writing so a
  snapshot exists, and keep a CLI `backup` (`.dm32bak`) of every live page. The real-hardware write path was tested by changing one
  settings page and restoring it; channel/contact/zone writes and the
  encryption key page are validated in the emulator and through the official
  CPS loading a generated `.data` file, but have not each been exercised on
  hardware.
- VFO A/B records are **not editable** and are preserved from the connected
  radio on write. Roaming pages, DTMF/two-tone/five-tone lists, digital
  emergency systems, lone-worker settings, the 50k/150k CSV phonebook and
  some APRS schedule fields are preserved untouched. Key edits only touch the
  encryption key bank inside the Extended Settings page.
- Encryption keys are stored unencrypted in `.data` files and `.dm32bak`
  backups; masking in the GUI is display-only. Protect those files accordingly.
- `.data` compatibility targets the CPS v1.60 161-slot layout (radio-read
  files and tag-less blank templates are both handled).
- Only firmware `DM32.01.L01.048` was available for hardware testing. Other
  DM-32UV firmware families report the same `DP570UV` model string and may
  differ; verify in the official CPS before writing.
- If the radio stops answering after a session, power-cycle it and check the
  cable. Some CH340 clones corrupt received bytes (bit-7); DM32-CPS corrects
  and reports these automatically, but an FTDI cable is more reliable.
- Do not transmit on frequencies you are not licensed to use. You are
  responsible for compliance with local radio regulations.

## Credits and license

Protocol knowledge and layouts come from the supplied official CPS v1.60
package and public reverse-engineering references; see
[`CREDITS.md`](CREDITS.md) and [`docs/REPORT.md`](docs/REPORT.md).
Licensed under the GNU General Public License v3.0 or later — see `LICENSE`.
