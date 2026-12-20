# Credits and sources

DM32-CPS is an independent, unofficial implementation. It is not affiliated
with or endorsed by Baofeng.

The protocol facts and data layouts implemented here were reconstructed from
the user-supplied official **DMR CPS v1.60 (2026-06-08)** package and from the
following public reverse-engineering references, which were used as
cross-checks:

- **[chaffed/CHiRP-DM32UV-Support](https://github.com/chaffed/CHiRP-DM32UV-Support)**
  (GPL-3.0) — `docs/PROTOCOL.md`, reverse engineered from this exact CPS
  v1.60 binary with Ghidra, and the CHIRP DM-32UV driver. Source of the
  session sequence, page write rules and many field offsets.
- **[infamy/DM32-Protocol-Spec](https://github.com/infamy/DM32-Protocol-Spec)**
  (MIT) — data-structure documentation, memory layout, serial captures and
  block inventory.
- **[infamy/NeonPlug](https://github.com/infamy/NeonPlug)** — reference
  browser CPS whose protocol code validates the spec (no code copied).
- **[e1ioan/dm32uv-codeplug-studio](https://github.com/e1ioan/dm32uv-codeplug-studio)**
  (MIT) — `.data` layout notes used to cross-check our own CPS disk-layout
  experiments.
- **[RadioFoundry specifications](https://radiofoundry.org/docs/spec/dm32-stock-codeplug.html)**
  — stock codeplug notes used as an additional cross-check.

Analysis tooling:

- **[REA (Reverse Engineer Anything)](https://github.com/morluto/rea)** (MIT)
  with Ghidra 12.1.4 was used to inspect the official `DMR CPS.exe` binary.
  The raw REA Evidence JSON files are kept in `docs/rea-evidence/` and
  summarised in `docs/REPORT.md`.
- Wine 11.23 was used to run the official CPS v1.60 against an emulated radio
  to validate the `.data` layout and protocol behaviour.

`dm32cps/template.py` embeds a base `.data` slot template derived from a
blank file saved by the official CPS; it contains no user data. The
vocabulary lists (channel modes, power levels, key functions, etc.) follow
the CPS language file (`en.bf`) and the protocol references above.

The official Baofeng CPS package is not redistributed in this repository.
