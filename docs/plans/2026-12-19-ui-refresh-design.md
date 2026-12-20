# UI refresh: themes, field help, visual cleanup

Date: 2026-12-19 · Branch: `ui-refresh`

## Intent

DM32-CPS works, but the interface reads as generic: teal on blue-black, tiny
all-caps labels, a bordered card around everything, and an Overview full of
"—". It should feel like a calm, trustworthy desktop programming tool that
beginners and experienced DMR users can both use. Beginners need the meaning
of each field and the DMR ideas behind it. Experienced users need a dense,
fast layout with the help switched off.

## Goals

1. **Appearance**: Light, Dark and Follow-system modes; built-in color
   schemes; user-made custom schemes (pick an accent on a light or dark base)
   that can be imported and exported as files; theme changes apply live.
2. **Field help**: every editable field in the channel editor, settings, key
   functions and list dialogs has a plain-English tooltip (what it does, the
   allowed values, and when it matters). A searchable "DMR Basics" glossary
   explains the concepts. One toggle (Help → Show Field Help, also in
   Preferences) turns field tooltips off. It is on by default and the choice
   is remembered.
3. **Visual cleanup**: a neutral graphite (dark) or paper (light) base with a
   single accent; color used only to carry meaning (Analog vs Digital,
   TX-forbidden, validation state, danger); fewer boxes; sentence-case
   section headings; a clearer sidebar radio/connection block; a toolbar that
   separates file actions from radio actions; an Overview that hides unknown
   values instead of listing dashes.
4. **Snapshots**: every Read saves a restorable `.data` snapshot; the
   Backup Radio button goes away (see below).

## Non-goals and anti-goals

- No codec, protocol or radio-write behavior changes in this branch.
- No firmware upgrade, calibration writes or full-page restore in this
  branch (phase 2).
- Anti-goal: a theme or help change that hides or weakens the write
  confirmation, validation or destructive-action prompts.
- Anti-goal: tooltip text that states radio behavior we cannot support.
  Help text must describe a field in terms of what the codec stores and the
  vendor CPS labels. When a detail is unverified, the text stays general.

## Decisions

### Backup / restore: snapshots you can restore (my call)

The vendor CPS has no backup feature. Today's GUI has two backup paths:
the silent copy taken on every **Read from radio**, which holds only the
codeplug pages (the same data as a `.data` file), and **Backup Radio**, which
also grabs calibration-like and vendor pages. Neither can be restored, and a
restore of calibration/vendor pages would be the kind of write this app
deliberately never does and has never tested on hardware. So:

- **Snapshots replace backups in the GUI.** Every successful Read saves the
  codeplug as an ordinary `.data` file named
  `radio-read-YYYYmmdd-HHMMSS.data` in
  `QStandardPaths.AppDataLocation/snapshots` (`~/.local/share/dm32cps/snapshots`).
  An installed package must not write inside its own install directory,
  which is what the old `backups/` path did.
- **Restore = File → Open Snapshot…** (a file dialog opened in the snapshot
  folder) followed by the normal **Write to Radio**, with its dry-run plan,
  confirmation and read-back verification. No new write code.
- The **Backup Radio** toolbar button, menu item and `Ctrl+B` are removed.
- `dm32cps/backup.py` and the CLI `backup` command stay unchanged for the
  full-page dump (calibration included).
- A full-page snapshot plus a calibration restore come back in **phase 2
  together with firmware upgrade**, where they have an obvious job.

### Approaches considered for themes

1. *Swap whole hand-written palettes per scheme*: simple, but every custom
   scheme needs ~40 hand-picked colors; users cannot realistically make one.
2. *Derive a palette from base (light/dark) + accent* (chosen): two hand-tuned
   base palettes; a scheme only supplies an accent (and optional explicit
   overrides). Derived accent/primary/selection/focus colors are adjusted
   until they meet the contrast floors. Custom schemes become one color
   pick.
3. *Native platform style only (no custom stylesheet)*: least work, but
   loses the existing tuned look and custom schemes, and Fusion without a
   stylesheet looks dated on Linux.

### Approaches considered for help

1. *Plain `setToolTip` strings at each call site*: scattered, hard to toggle.
2. *Central help registry + app-wide event filter* (chosen): text lives in
   one module keyed by field id; widgets are tagged with a key; a single
   event filter suppresses those tooltips when help is off. Normal toolbar
   and button tooltips are not affected by the toggle.
3. *Inline help text under every field*: too noisy for experienced users.

## Design

### Theme engine (`dm32cps/gui/theme.py`, new `dm32cps/gui/preferences.py`)

- `DARK` (graphite) and `LIGHT` (paper) base token dicts with the same keys.
  `DARK` stays exported (tests import it). New tokens: `warning_text`
  (replaces the hard-coded `#fde68a`), `mode_digital`, `mode_analog`.
- `Scheme(name, base, accent, overrides)`; `derive_colors(scheme, base_dict)`.
  Built-in schemes: Default (blue), Teal (the old look), Amber, Green,
  Violet, High contrast (dark and light variants).
- `ThemeManager(QObject)` singleton: `mode` (`system`/`light`/`dark`),
  `scheme`, `colors()`, signal `changed`. In `system` mode it follows
  `QGuiApplication.styleHints().colorScheme()` and its
  `colorSchemeChanged` signal. It applies palette + stylesheet to the app.
- Persistence: `QSettings` keys `appearance/mode`, `appearance/scheme`.
  Custom schemes are JSON files in
  `QStandardPaths.AppConfigLocation/themes/`.
- **Import is untrusted input**: a strict schema (name ≤ 40 printable chars,
  base in {light, dark}, every color `^#[0-9a-fA-F]{6}$`, overrides only for
  known token keys, file ≤ 64 KiB). Anything else is rejected with a clear
  message. Values are never interpolated into the stylesheet unless they
  pass this check.
- Icons: `icons.py` stops importing `DARK`; colors come from
  `ThemeManager.colors()`. Widgets that hold tinted pixmaps re-tint on
  `changed`.
- Preferences dialog (Edit → Preferences…, `Ctrl+,`): **Appearance**
  (mode radio buttons, scheme list with swatches, "New scheme…" with a
  color picker and base choice, Import…, Export…, Delete for user schemes,
  live preview, Cancel reverts) and **Help** (Show field help).

### Field help (new `dm32cps/gui/fieldhelp.py`, `dm32cps/gui/glossary.py`)

- `FIELD_HELP: dict[str, tuple[str, str]]` with key → (title, body).
  `attach(widget, key, label=None)` sets a rich-text tooltip on the field and
  on its form label and tags both with property `dm32HelpKey`.
- `HelpFilter` on `QApplication` swallows `QEvent.ToolTip` for tagged
  widgets when help is off. Setting `help/fieldTips` defaults to true.
- `GLOSSARY` topics: Analog vs Digital, Codeplug, Color code, Time slot,
  Talk group, Private call, All call, Contacts, RX group list, Radio ID,
  Zones, Scan lists, CTCSS/DCS tones, Repeater offset, TX admit criteria,
  Bandwidth, Power, Squelch, Talkaround, Encryption (with a note that
  amateur rules in many countries, including the US, prohibit encryption),
  APRS, and the Read → Edit → Write workflow.
- Help → DMR Basics… opens a searchable topic list and text pane.

### Visual cleanup (stylesheet, `main_window.py`, `pages.py`)

- Radii 4–6 px, lighter borders, sentence-case section titles, no
  rounded-card table containers, header sections in normal case.
- Sidebar: small app name; a **Radio** block with a status dot
  (not connected / identified), the port picker and rescan; the nav list
  grouped as *Codeplug* (Overview … Encryption), *Radio* (Settings, Key
  Functions), *Tools* (Serial Log).
- Toolbar: Open, Save, Undo on the left; Read from Radio and Write to Radio
  on the right, with Write as the visual primary. Validate moves to the
  Radio menu (F7 unchanged) and the Overview.
- Overview: codeplug name and source line, contents rows that open their
  page, radio details only when known, validation results listed.
- Channels table: Mode shown with the `mode_digital`/`mode_analog` colors;
  a TX offset column ("Simplex", "+0.600", "−5.000").

## Constraints

- PySide6 6.12, Python 3.11+, Fusion style; offscreen tests must pass.
- Keep every existing keyboard shortcut except `Ctrl+B`.
- Contrast floors (checked in tests for every built-in scheme in both
  bases): text/window ≥ 7, text_secondary/surface ≥ 4.5 (7 for dark default),
  muted/surface ≥ 4.5, accent/surface ≥ 3, selection_text/selection ≥ 4.5,
  primary_text/primary ≥ 4.5, focus/input ≥ 3, border_strong/input ≥ 3.

## Left to the builder

Exact token values, icon choices, spacing, and the wording of help text
(reviewed by the senior dev for accuracy before merge).
