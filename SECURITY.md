# Security Policy

## Scope and handling of sensitive data

DM32-CPS reads, edits, and writes radio codeplugs (`.data`), full-page backups (`.dm32bak`), and firmware images (`.bin`). Keep these points in mind:

- **Encryption keys are stored unencrypted** in `.data` and `.dm32bak` files (matching the official CPS format). Masking in the GUI is display-only. Treat codeplugs and backups containing keys as sensitive files.
- **Passwords** (radio read/write passwords) are never persisted to disk or settings by DM32-CPS.
- **Firmware flashing** writes directly to radio flash over serial. Always verify the SHA-256 hash of firmware images and keep a full-page `.dm32bak` backup first.

## Reporting a vulnerability

If you find a security issue — for example, unsafe file parsing, command injection, credential leakage, or a bug that could silently corrupt calibration/flash pages — please report it responsibly:

- Open a GitHub Security Advisory on the repository, or
- Contact the maintainer directly (see commit history for contact email).

Include a minimal reproduction and the affected version/commit. Please avoid posting exploit details publicly until a fix is available.
