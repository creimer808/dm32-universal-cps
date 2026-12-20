# Packaging and Releases

DM32-CPS ships as native desktop builds for Windows, macOS, and Linux, plus a
Python wheel/sdist. Packaging definitions live under `packaging/`:

- `packaging/scripts/build_icons.py` — generates platform icons from `assets/dm32-cps.svg`
- `packaging/pyinstaller/dm32-cps.spec` — shared PyInstaller spec
- `packaging/windows/installer.iss` — Inno Setup installer
- `packaging/macos/create_dmg.sh` — macOS DMG builder
- `packaging/linux/nfpm.yaml` — `.deb` and `.rpm` definitions
- `packaging/linux/build_appimage.sh` — AppImage builder
- `packaging/arch/PKGBUILD` + `packaging/arch/dm32-cps.install` — Arch Linux package

## Automated releases (GitHub Actions)

### Tagging a release

Push a tag matching `vX.Y.Z`:

```sh
git tag v0.1.0
git push origin v0.1.0
```

The [release workflow](../.github/workflows/release.yml) resolves the version
by stripping the leading `v`, marks `0.x` or `-beta`/`-rc` versions as GitHub
**Pre-releases** automatically, builds every artifact in parallel, attaches them
to a GitHub Release with auto-generated notes, and adds a `SHA256SUMS.txt`.

Artifacts produced:

| Platform | Files |
| --- | --- |
| Windows x64 | `dm32-cps-<version>-windows-x64-setup.exe`, `dm32-cps-<version>-windows-x64-portable.zip` |
| macOS arm64 | `dm32-cps-<version>-macos-arm64.dmg` |
| Linux x86_64 | `.deb`, `.rpm`, `dm32-cps-<version>-linux-x86_64.AppImage` |
| Arch Linux | `.pkg.tar.zst` |
| Python | `dm32_cps-<version>-py3-none-any.whl`, `dm32_cps-<version>.tar.gz` |

### Manual / dry-run builds

Run **Actions → Release → Run workflow**. Leave `version` blank to build the
version in `pyproject.toml`, or enter an explicit version (for example
`0.1.0`). Manual runs upload artifacts to the workflow run but do not publish a
GitHub Release; only `v*` tag pushes publish.

CI (`.github/workflows/ci.yml`) runs the test suite with `pytest` and
`QT_QPA_PLATFORM=offscreen` on Linux (Python 3.11/3.12/3.13), Windows, and
macOS (Python 3.12) for every push to `main` and pull request.

## Building locally

Install the packaging extras first (plus the platform build tools listed
below):

```sh
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip ".[packaging]"
```

Generate icons and build the application with PyInstaller (all platforms):

```sh
python packaging/scripts/build_icons.py --output-dir build/icons
pyinstaller --noconfirm --clean packaging/pyinstaller/dm32-cps.spec
```

Outputs are `dist/dm32-cps/` on Windows/Linux and `dist/DM32-CPS.app` on macOS.
Set `VERSION` to the version you are packaging (for example `0.1.0`).

### Windows (`.exe` installer and portable zip)

Requires [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`iscc` on `PATH`, or
installed at its default location).

```powershell
$env:VERSION = "0.1.0"
python packaging/scripts/build_icons.py --output-dir build/icons
pyinstaller --noconfirm --clean packaging/pyinstaller/dm32-cps.spec
iscc /DMyAppVersion=$env:VERSION packaging/windows/installer.iss
Compress-Archive -Path dist/dm32-cps `
  -DestinationPath "dist/dm32-cps-$env:VERSION-windows-x64-portable.zip"
```

Outputs `dist/dm32-cps-<version>-windows-x64-setup.exe` and the portable zip.

### macOS (`.dmg`)

Run on Apple Silicon (`arm64`). `build_icons.py` uses `iconutil` and `sips` to
produce the `.icns` icon.

```sh
VERSION=0.1.0
python packaging/scripts/build_icons.py --output-dir build/icons
pyinstaller --noconfirm --clean packaging/pyinstaller/dm32-cps.spec
bash packaging/macos/create_dmg.sh "${VERSION}"
```

Outputs `dist/dm32-cps-<version>-macos-arm64.dmg`.

### Debian / Ubuntu (`.deb`) and Fedora / RHEL (`.rpm`)

Build the Linux application first, then install
[nfpm](https://github.com/goreleaser/nfpm/releases) and package:

```sh
VERSION=0.1.0
python packaging/scripts/build_icons.py --output-dir build/icons
pyinstaller --noconfirm --clean packaging/pyinstaller/dm32-cps.spec
VERSION="${VERSION}" nfpm package --config packaging/linux/nfpm.yaml --packager deb --target dist/
VERSION="${VERSION}" nfpm package --config packaging/linux/nfpm.yaml --packager rpm --target dist/
```

Or install the built packages directly on the target distro:

```sh
sudo apt install ./dm32-cps_0.1.0_amd64.deb
sudo dnf install ./dm32-cps-0.1.0-1.x86_64.rpm
```

### AppImage

After building the Linux application, install `appimagetool` on `PATH` (set
`APPIMAGE_EXTRACT_AND_RUN=1` on systems without FUSE) and run:

```sh
bash packaging/linux/build_appimage.sh "0.1.0"
chmod +x dist/dm32-cps-0.1.0-linux-x86_64.AppImage
./dist/dm32-cps-0.1.0-linux-x86_64.AppImage
```

Output: `dist/dm32-cps-<version>-linux-x86_64.AppImage`.

### Arch Linux / Omarchy

The `packaging/arch/PKGBUILD` builds and installs the package with pacman from
a local checkout:

```sh
cd packaging/arch
DM32_LOCAL_SRC="$(cd ../.. && pwd)" makepkg -si
```

For a release build, update `pkgver` in `PKGBUILD` (and reset `pkgrel=1`) to
match `pyproject.toml`. `makepkg` refuses to run as root; use a regular user.
The `.pkg.tar.zst` artifact is also built in CI inside an `archlinux:latest`
container.

## Code signing and OS warnings

Release builds are currently **unsigned**:

- **Windows SmartScreen** may show "Windows protected your PC" for a new,
  unsigned installer. Users can click **More info → Run anyway**. To remove the
  warning, add an Authenticode code-signing certificate (`signtool`) and wire
  the certificate/password into the release workflow as repository secrets.
- **macOS Gatekeeper** will block/quarantine an unsigned, unnotarized app with
  "cannot be opened because the developer cannot be verified." Users can
  right-click the app → **Open**, or clear quarantine:
  `xattr -dr com.apple.quarantine /Applications/DM32-CPS.app`. To distribute
  cleanly, sign with a Developer ID Application certificate (`codesign` with
  hardened runtime) and notarize with `notarytool`, storing the credentials as
  GitHub Actions secrets.
- **Linux** packages built by `nfpm`/`makepkg` are not signed with a repository
  key; users should verify the provided `SHA256SUMS.txt` before installing.

## Publishing downstream

### AUR

To publish the Arch package to the AUR, create an `aur` git repository for
`dm32-cps` (or `dm32-cps-bin`) and point its `PKGBUILD` at the GitHub release
tarball or `.pkg.tar.zst` with a valid `sha256sums` entry. Update `pkgver`
and checksums for each release, then `git push` to
`ssh://aur@aur.archlinux.org/dm32-cps.git`. Only publish from a maintainer
account; do not commit release credentials.

### Omarchy (`omarchy-pkgs`)

To make DM32-CPS installable through Omarchy, add a package recipe/PKGBUILD to
the `omarchy-pkgs` repository following its existing package conventions,
referencing the GitHub release source and checksums. Test with the local
Omarchy packaging flow, then open a pull request upstream.

### PyPI

Build and check the distribution locally:

```sh
python -m pip install --upgrade build twine
python -m build
python -m twine check dist/*
```

Publish with `python -m twine upload dist/*` using a PyPI API token (or attach
`pypi` trusted publishing to a tag-triggered workflow later). Only upload the
wheel and sdist (`dist/*.whl`, `dist/*.tar.gz`), never the platform installers.
