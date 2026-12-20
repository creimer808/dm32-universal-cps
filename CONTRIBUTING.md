# Contributing to DM32-CPS

Contributions are welcome — bug fixes, codeplug/protocol improvements, UI polish, documentation, and hardware test reports on other firmware versions.

## Setup

Clone the repository and make sure Python 3.11+, `pyserial`, and `PySide6` are installed:

```sh
git clone https://github.com/creimer808/dm32-universal-cps.git
cd dm32-universal-cps
```

Run the app directly from the checkout:

```sh
./tools/dm32-cps examples/demo.data
./tools/dm32cps-cli --help
```

## Running tests

Run the full unit, protocol, and offscreen GUI test suite before opening a PR:

```sh
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

You can also validate a `.data` file from the CLI:

```sh
python3 -m dm32cps verify examples/demo.data
```

All tests use in-process `FakeRadio` and `FakeBootloader` emulators so no physical radio is required.

## Guidelines

- **Keep changes focused.** One bug fix or feature per pull request makes review much easier.
- **Protect hardware safety.** Never relax calibration page guards (`0x02`, `0x69`), dry-run checks, write verification, or firmware validation checks without a clear reason and thorough tests.
- **Be honest about hardware testing.** Note in your PR whether a change was tested only against the emulators/official CPS or also on a physical radio (and which firmware version).
- **Add tests.** Include unit or offscreen GUI tests for new behavior and bug fixes.
- **Never commit personal radio data.** `.data` and `.dm32bak` files can contain real DMR IDs, callsigns, and unencrypted encryption keys. Only fictional demo fixtures belong in the repository.

## Opening a pull request

1. Create a branch from `main`.
2. Make your changes and run the full test suite.
3. Open a pull request explaining what changed, why, and how it was tested.
