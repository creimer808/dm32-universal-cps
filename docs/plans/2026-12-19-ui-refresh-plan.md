# UI Refresh Implementation Plan

> **For agentic workers:** Implement only the task you were given. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restorable read snapshots, a live theme engine (light/dark/system +
custom schemes), toggleable field help with a DMR glossary, and a calmer
visual design.

**Architecture:** `ThemeManager` owns the color tokens and re-applies
palette, stylesheet and icon tints on change. A central help registry tags
widgets with help keys, and one app-wide event filter suppresses those
tooltips when help is off. Visual changes are stylesheet and layout edits on
top of the theme tokens.

**Tech Stack:** Python 3.11+, PySide6 6.12 (Fusion), unittest, offscreen Qt.

**Spec:** `docs/plans/2026-12-19-ui-refresh-design.md`

## Global Constraints

- Run tests with `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests`. All must pass. Never weaken or delete existing tests. Adjust a test only when the spec changes the behavior it checks, and say so in the commit message.
- No codec, protocol, radio or image write-path changes.
- Keep every existing keyboard shortcut except `Ctrl+B` (removed).
- Settings use the existing `QSettings("dm32cps", "dm32cps")` instance passed to `MainWindow` (tests pass a temp `QSettings`).
- Commit messages: plain imperative subject, no AI/agent attribution or co-author trailers.
- Contrast floors for every built-in scheme in both bases: text/window ≥ 7; text_secondary/surface ≥ 4.5; muted/surface ≥ 4.5; accent/surface ≥ 3; selection_text/selection ≥ 4.5; primary_text/primary ≥ 4.5; primary_text/primary_hover ≥ 4.5; danger_text/danger_bg ≥ 4.5; warning_text/warning_bg ≥ 4.5; focus/input ≥ 3; border_strong/input ≥ 3.

## Review Focus

1. Imported theme file with a malicious or malformed value (e.g. `"#fff; } QWidget { background: url(/etc/passwd)"`, a 10 MB file, non-JSON). It must be rejected with a message, and the current theme stays unchanged.
2. The system switches light↔dark while the app is open in System mode. All icons, the palette and status pixmaps must re-tint, with no stale dark icons on a light background.
3. Help toggled off while a tooltip is showing, or on a widget created later (dialogs opened after the toggle). Help tooltips must stay off; toolbar tooltips must still work.
4. Snapshot folder missing or not writable. The read must still succeed, and the failure is logged, not raised.
5. Preferences dialog cancelled after a live preview. The previous mode and scheme must be restored exactly.

---

### Task 1: Read snapshots replace Backup Radio (senior dev)

**Files:** Modify `dm32cps/gui/main_window.py`, `tests/test_gui_redesign.py`, `README.md`.

**Interfaces:** Produces `MainWindow.snapshot_dir() -> str` and `MainWindow.act_open_snapshot`.

- [ ] Test `test_read_saves_snapshot_and_backup_action_removed`: `MainWindow` has no `act_backup`; after `_read_radio_start`'s `done` callback runs with a fake codeplug, a `radio-read-*.data` exists in `snapshot_dir()` (patched to a temp dir) and loads with `load_data_file`.
- [ ] Remove `act_backup`, `backup_radio`, and the toolbar/menu/shortcut-list entries. Read saves `save_data_file(cp, path)` into `snapshot_dir()`, inside try/except, and logs the result. Add File → Open Snapshot… (file dialog starting in `snapshot_dir()`). Update the toolbar test that expected `act_backup`.
- [ ] Run the full suite, update README, commit.

### Task 2: Theme engine + Preferences (agent A, worktree)

**Files:** Modify `dm32cps/gui/theme.py`, `dm32cps/gui/icons.py`, `dm32cps/gui/app.py`, `dm32cps/gui/main_window.py` (Edit → Preferences…, `Ctrl+,`; replace `DARK[...]` uses), `dm32cps/gui/pages.py` and `dm32cps/gui/widgets.py` (replace `DARK[...]` uses only). Create `dm32cps/gui/preferences.py`, `tests/test_theme.py`.

**Interfaces (produces):**
- `theme.DARK`, `theme.LIGHT`: `dict[str, str]` with identical keys, adding `warning_text`, `mode_digital`, `mode_analog`.
- `@dataclass(frozen=True) class Scheme: name: str; base: str  # "light"|"dark"; accent: str; overrides: dict[str, str]`
- `theme.BUILTIN_SCHEMES: tuple[Scheme, ...]`. Names: "Default", "Teal", "Amber", "Green", "Violet", "High contrast". Each scheme applies to both bases: `base` is the preferred base, and the mode decides the base actually used.
- `theme.derive_colors(scheme: Scheme, base: str) -> dict[str, str]`. It starts from `LIGHT`/`DARK`, sets accent/primary/primary_hover/primary_pressed/selection/focus/link from `scheme.accent`, nudging lightness until the contrast floors pass, then applies `overrides`.
- `theme.parse_scheme_json(data: bytes) -> Scheme`. It raises `ValueError` with a user-readable message. Rules: ≤ 64 KiB, JSON object, `name` 1–40 printable chars, `base` in {light, dark}, `accent` and every override value match `^#[0-9a-fA-F]{6}$`, override keys ⊆ `DARK.keys()`.
- `theme.scheme_to_json(scheme: Scheme) -> bytes`.
- `class ThemeManager(QObject)`: `instance() -> ThemeManager`; `changed = Signal()`; `mode` in {"system", "light", "dark"}; `scheme_name`; `colors() -> dict[str, str]`; `effective_base() -> str`; `set_mode(str)`; `set_scheme(name: str)`; `schemes() -> list[Scheme]` (built-in + user); `save_user_scheme(Scheme)`; `delete_user_scheme(name)`; `import_scheme(path) -> Scheme`; `export_scheme(name, path)`; `apply(app)`. It loads and saves `appearance/mode` and `appearance/scheme` through the injected `QSettings`. User scheme files live in `QStandardPaths.AppConfigLocation/themes/*.json` (overridable via constructor arg `themes_dir` for tests). In system mode it follows `QGuiApplication.styleHints().colorScheme()` and `colorSchemeChanged`.
- `icons.icon(name, role: str | None = None)` and `icons.colored_pixmap(name, role_or_hex, size)` resolve role names via `ThemeManager.instance().colors()`; `icons.bind_icon(obj, name, role=None)` and `icons.bind_pixmap(label, name, role, size)` register weakly and re-apply on `ThemeManager.changed`. Clear the lru caches on change.
- `class PreferencesDialog(QDialog)` in `preferences.py` with an `Appearance` section (mode radios, scheme list with swatches, New…, Import…, Export…, Delete) and a `Help` section containing a `QCheckBox` named `fieldHelpCheck`. Task 3 wires that checkbox. Changes preview live, and Cancel restores the mode and scheme captured on open.

- [ ] Write `tests/test_theme.py`: `test_light_dark_keys_match`, `test_contrast_floors_all_schemes` (every BUILTIN × both bases, using the floors above), `test_parse_rejects_injection` (the Review Focus #1 string, oversize, non-JSON, unknown key → `ValueError`), `test_roundtrip_json`, `test_system_mode_follows_color_scheme` (call the manager's scheme-changed slot with Light/Dark and assert `effective_base()` and the `changed` emission), `test_icons_retint_on_change` (a bound QAction icon pixmap color changes after `set_mode`), `test_preferences_cancel_restores`, `test_mode_persists` (new manager on the same QSettings reads it back).
- [ ] Run them and confirm they fail. Implement. Run the full suite and confirm it passes. Commit.

### Task 3: Field help + DMR Basics (agent B, worktree)

**Files:** Create `dm32cps/gui/fieldhelp.py`, `dm32cps/gui/glossary.py`, `tests/test_fieldhelp.py`. Modify `dm32cps/gui/dialogs.py`, `dm32cps/gui/pages.py`, `dm32cps/gui/main_window.py` (Help menu only).

**Interfaces (produces):**
- `fieldhelp.FIELD_HELP: dict[str, tuple[str, str]]` (key → (title, body)); keys like `"channel.color_code"`, `"settings.tot"`.
- `fieldhelp.attach(widget: QWidget, key: str, label: QWidget | None = None) -> None`: it sets a rich-text tooltip `<b>title</b><br>body` (escape the text with `html.escape`), sets the property `dm32HelpKey` on the widget and the label, and raises `KeyError` for unknown keys.
- `fieldhelp.add_row(form: QFormLayout, label_text: str, widget: QWidget, key: str) -> None`: it creates the label, calls `attach`, and calls `form.addRow`.
- `class HelpController(QObject)`: `instance()`; `enabled() -> bool`; `set_enabled(bool)`; `changed = Signal(bool)`. It installs an event filter on `QApplication` that returns True for `QEvent.ToolTip` on widgets with `dm32HelpKey` while help is disabled. The setting `help/fieldTips` defaults to True.
- `glossary.GLOSSARY: list[tuple[str, str]]` (topic, body) and `class GlossaryDialog(QDialog)` with a search `QLineEdit`, a topic `QListWidget` and a `QTextBrowser`.
- MainWindow: Help → "Show Field Help" (checkable, synced with `HelpController`), Help → "DMR Basics…".

**Content rules:** Each body is 1–3 sentences: what the field does, its allowed values, and when a user would change it. Ground the field meaning in the codec (`dm32cps/codec.py`, `dm32cps/model.py`), in the vendor labels in `/tmp/opencode/dm32/app/en.bf`, and in standard DMR/amateur practice. Never invent radio behavior. If unsure, write general text and add the key to `fieldhelp.NEEDS_REVIEW: frozenset[str]`. The encryption glossary entry must state that amateur rules in many countries (including the US, FCC §97.113) prohibit encrypting transmissions.

- [ ] Write `tests/test_fieldhelp.py`: `test_attach_unknown_key_raises`; `test_every_form_field_has_help` (open `ChannelDialog`, `SettingsPage`, `KeysPage` and each list dialog, then assert that every visible `QLineEdit/QComboBox/QSpinBox/QCheckBox` inside a QFormLayout or checkbox grid has `dm32HelpKey`); `test_toggle_blocks_tooltip_event` (send `QHelpEvent(QEvent.ToolTip)` to a tagged widget: consumed when disabled, not consumed when enabled; an untagged button is never consumed); `test_toggle_applies_to_widgets_created_later`; `test_setting_persists`; `test_glossary_search_filters`; `test_escaping` (a body containing `<` renders literally).
- [ ] Run them and confirm they fail. Implement the mechanism. Replace `addRow` calls with `add_row`, and call `attach` for checkboxes, then write the content. Run the full suite and confirm it passes. Commit.

### Task 4: Visual cleanup (agent C, after Task 2 merges)

**Files:** Modify `dm32cps/gui/theme.py` (stylesheet only), `dm32cps/gui/main_window.py`, `dm32cps/gui/pages.py`, `dm32cps/gui/widgets.py`, `tests/test_gui_redesign.py`.

**Consumes:** `ThemeManager`, `icons.bind_*`, and color roles from Task 2.

- [ ] Tests: `test_toolbar_groups` (toolbar order: open, save, undo, a spacer widget, read, write; validate not in the toolbar but in the Radio menu with F7); `test_nav_groups` (nav has non-selectable section headers "Codeplug", "Radio", "Tools", and `Ctrl+1..0` still map to the same pages); `test_overview_hides_unknown_radio_rows` (no radio → no "—" labels visible in the radio section); `test_channel_offset_column` (simplex → "Simplex"; 147.375/147.975 → "+0.600"; 447.100/442.100 → "−5.000").
- [ ] Stylesheet: radii 4 px for inputs/buttons and 6 px for panels; sentence-case `SectionTitle` (no uppercase transform, base size, weight 600, text_secondary); header sections in normal case at base size; `AppTitle` in `text` color, not accent; a `QPushButton#Primary`-style emphasis for the Write toolbar button via `objectName`.
- [ ] Sidebar: replace the large wordmark with a small title; add a Radio block (status dot label `RadioStatusDot` with property `state` = `offline`/`online`, the port combo and rescan) and grouped nav. Overview: contents rows open their page on click, radio rows hide when unknown with one line "Read from a radio to see its details", and the validation result is listed. Channels: Mode text uses `mode_digital`/`mode_analog`, plus the Offset column.
- [ ] Run the full suite and confirm it passes. Take screenshots at 1280×820 in Light and Dark with `python3 -m dm32cps.gui.app sample.data --screenshot out.png --page N` (save to the scratch dir, not the repo). Commit.

### Task 5: Integration review (senior dev)

- [ ] Merge the worktrees, resolve conflicts, and run the full suite.
- [ ] Review the help text for accuracy against the codec and vendor labels, and clear `NEEDS_REVIEW`.
- [ ] Take screenshots in both modes, update `docs/screenshots` and README, and commit.
