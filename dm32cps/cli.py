"""Command line interface for DM32-CPS (and GUI launcher)."""

from __future__ import annotations

import argparse
import datetime as _dt
import os
import sys

from . import APP_NAME, __version__
from .backup import (
    CALIBRATION_CONFIRM_TOKEN, RadioBackup, compare_backup_with_radio,
    execute_backup_restore, plan_backup_restore, read_full_backup,
)
from .csvio import export_channels_csv, export_talkgroups_csv
from .firmware import (
    FW_APP_BASE, FW_FLASH_END, BootloaderSession, FirmwareError, FirmwareFlashError,
    build_transfer_plan, load_firmware_file,
)
from .image import (
    execute_write_plan, load_data_file, plan_write, read_codeplug_from_radio,
    save_data_file,
)
from .radio import Dm32Radio, preferred_port


def _progress_printer():
    last = [0]

    def cb(message, current=0, total=0):
        if total and current == total:
            end = "\n" if last[0] != 0 else ""
            print(f"\r{message}: {current}/{total}{end}", end="", flush=True)
            last[0] = total if end == "" else 0
            if end:
                last[0] = 0
    return cb


def _print_info(port: str | None, password: str | None, as_json: bool = False) -> int:
    radio = Dm32Radio(port)
    try:
        with radio:
            info = radio.identify(password=password)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if as_json:
        import json
        print(json.dumps({
            "port": info.port, "model": info.model, "firmware": info.firmware,
            "build_date": info.build_date, "dsp_version": info.dsp_version,
            "codeplug_range": [f"{info.codeplug_range[0]:#x}", f"{info.codeplug_range[1]:#x}"] if info.codeplug_range else None,
            "contacts_range": [f"{info.contacts_range[0]:#x}", f"{info.contacts_range[1]:#x}"] if info.contacts_range else None,
            "contact_limit": info.contact_limit,
            "read_password_set": info.read_password_set,
            "write_password_set": info.write_password_set,
        }, indent=2))
    else:
        print(f"Model:          {info.model}")
        print(f"Port:           {info.port}")
        print(f"Firmware:       {info.firmware or '-'}")
        print(f"Build date:     {info.build_date or '-'}")
        print(f"DSP version:    {info.dsp_version or '-'}")
        if info.codeplug_range:
            print(f"Codeplug range: {info.codeplug_range[0]:#08x} - {info.codeplug_range[1]:#08x}")
        if info.contacts_range:
            print(f"Contacts range: {info.contacts_range[0]:#08x} - {info.contacts_range[1]:#08x}")
        if info.contact_limit:
            print(f"Contact limit:  {info.contact_limit:,}")
        print(f"Passwords:      read={'yes' if info.read_password_set else 'no'} write={'yes' if info.write_password_set else 'no'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] == "gui":
        from .gui.app import main as gui_main
        return gui_main(argv[1:] if argv and argv[0] == "gui" else argv)

    parser = argparse.ArgumentParser(prog="dm32cps", description=f"{APP_NAME} {__version__} - cross-platform programmer for the Baofeng DM-32UV")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    port_help = (
        "serial port of the programming cable (default: auto-detect; "
        "e.g. COM3, /dev/ttyUSB0, /dev/cu.usbserial-*)"
    )

    p_info = sub.add_parser("info", help="identify a connected radio")
    p_info.add_argument("--port", default=None, help=port_help)
    p_info.add_argument("--password")
    p_info.add_argument("--json", action="store_true")

    p_read = sub.add_parser("read", help="read the codeplug from the radio")
    p_read.add_argument("--port", default=None, help=port_help)
    p_read.add_argument("--password")
    p_read.add_argument("-o", "--output", help="save CPS .data file")
    p_read.add_argument("--backup", help="save every live page to a .dm32bak backup")
    p_read.add_argument("--full-backup", action="store_true", help="also read non-codeplug live pages")

    p_write = sub.add_parser("write", help="write a CPS .data file to the radio")
    p_write.add_argument("file")
    p_write.add_argument("--port", default=None, help=port_help)
    p_write.add_argument("--password")
    p_write.add_argument("--dry-run", action="store_true", help="only show which pages would be written")
    p_write.add_argument("--yes", action="store_true", help="confirm writing without prompting")

    p_backup = sub.add_parser("backup", help="back up every live codeplug page")
    p_backup.add_argument("--port", default=None, help=port_help)
    p_backup.add_argument("--password")
    p_backup.add_argument("-o", "--output", help="backup path (.dm32bak)")

    p_compare = sub.add_parser(
        "compare-backup",
        help="compare a .dm32bak backup with the connected radio (read-only)",
    )
    p_compare.add_argument("file")
    p_compare.add_argument("--port", default=None, help=port_help)
    p_compare.add_argument("--password")

    p_restore = sub.add_parser("restore", help="restore a .dm32bak backup to the radio")
    p_restore.add_argument("file")
    p_restore.add_argument("--port", default=None, help=port_help)
    p_restore.add_argument("--password")
    p_restore.add_argument("--dry-run", action="store_true", help="only show which pages would be written")
    p_restore.add_argument("--yes", action="store_true", help="confirm writing without prompting")
    p_restore.add_argument("--codeplug-only", action="store_true", help="skip non-codeplug 'other' live pages")
    p_restore.add_argument("--include-calibration", action="store_true",
                           help="also restore differing calibration pages (dangerous)")
    p_restore.add_argument("--i-understand-calibration-risk", action="store_true",
                           help="acknowledge the risk of writing calibration pages")

    p_firmware = sub.add_parser(
        "firmware", help="validate and flash a DM-32UV firmware .bin image"
    )
    p_firmware.add_argument("file")
    p_firmware.add_argument("--port", default=None, help=port_help)
    p_firmware.add_argument("--dry-run", action="store_true",
                            help="validate and show the transfer plan without opening a serial port")
    p_firmware.add_argument("--yes", action="store_true",
                            help="confirm flashing without prompting")
    p_firmware.add_argument("--sha256", help="expected SHA-256 of the firmware .bin file")
    p_firmware.add_argument("--current-firmware",
                            help="firmware version currently on the radio (e.g. DM32.01.L01.048)")
    p_firmware.add_argument("--allow-family-mismatch", action="store_true",
                            help="allow flashing across hardware firmware families (dangerous)")

    p_show = sub.add_parser("show", help="summarise a .data file")
    p_show.add_argument("file")
    p_show.add_argument("--csv-dir", help="export channels.csv and talkgroups.csv into this directory")

    p_verify = sub.add_parser("verify", help="validate a .data file")
    p_verify.add_argument("file")

    args = parser.parse_args(argv)

    if args.cmd == "info":
        return _print_info(args.port, args.password, args.json)

    if args.cmd == "firmware":
        try:
            image = load_firmware_file(
                args.file,
                expected_sha256=args.sha256,
                current_firmware=args.current_firmware,
                allow_family_mismatch=args.allow_family_mismatch,
            )
        except FirmwareError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Firmware file:  {image.path or image.filename}")
        print(f"Model ID:       {image.model_id}")
        print(f"Version:        {image.detected_version or 'Unknown (custom/untagged image)'}")
        print(f"Family:         {image.detected_family or 'Unknown'}")
        print(f"Body size:      {image.body_size} bytes (file {image.file_size} bytes)")
        print(
            f"Blocks:         {image.total_blocks} total "
            f"({image.stx_blocks} STX, {image.soh_blocks} SOH)"
        )
        print(f"SHA-256:        {image.file_sha256}")
        for warning in image.warnings:
            print(f"warning: {warning}")

        plan = build_transfer_plan(image)
        if args.dry_run:
            print(
                f"Block 0:        {plan.block0_name} "
                f"(body {image.body_size} bytes, {len(plan.block0_frame)}-byte frame)"
            )
            print(
                f"Flash range:    0x{FW_APP_BASE:08X}..0x{FW_FLASH_END:08X} "
                "(bootloader 0x03000000-0x0300BFFF untouched)"
            )
            print(
                f"Total frames:   {1 + len(plan.data_blocks)} "
                f"(1 Block 0 + {len(plan.data_blocks)} data blocks)"
            )
            print("Dry run: no serial port was opened.")
            return 0

        print("\nPre-flight checklist:")
        print("  - Enable 'Allow Reset' in Radio Settings before flashing, because a")
        print("    factory reset (SK1 + SK2) is required afterwards.")
        print("  - Take a full-page backup (.dm32bak) first: dm32cps backup -o radio-full.dm32bak")
        print("  - Power off the radio, hold SK1 + PTT while turning it on, wait for the")
        print("    solid green LED, release the keys, then connect the USB cable.")
        if not args.yes:
            try:
                reply = input("Flash firmware to the radio? [y/N] ")
            except EOFError:
                reply = ""
            if reply.strip().lower() not in ("y", "yes"):
                print("Cancelled; nothing written.")
                return 0

        port = args.port or preferred_port()
        if not port:
            print(
                "error: No serial port found. Plug in the programming cable "
                "or pass --port.",
                file=sys.stderr,
            )
            return 1
        session = BootloaderSession(port, progress=_progress_printer())
        try:
            result = session.flash(image)
        except FirmwareFlashError as exc:
            print(f"error: {exc.message}", file=sys.stderr)
            if exc.recovery_hint:
                print(f"Recovery: {exc.recovery_hint}", file=sys.stderr)
            return 1
        except Exception as exc:  # noqa: BLE001 - surface port/protocol errors
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(
            f"Firmware flashed successfully to {result.model_id} "
            f"({result.blocks_sent} blocks, {result.bytes_sent} bytes, "
            f"{result.total_seconds:.1f} s)."
        )
        print("Next steps:")
        print("  - The radio restarts automatically. Perform a factory reset: hold SK1 + SK2")
        print("    and choose OK.")
        print("  - Restore your codeplug with Tools → Restore Full-Page Backup… in the GUI")
        print("    or `dm32cps restore radio-full.dm32bak`.")
        return 0

    if args.cmd == "show":
        try:
            cp = load_data_file(args.file)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"File:      {args.file}")
        print(f"Firmware:  {cp.meta.get('firmware') or '-'}")
        print(f"Channels:  {cp.channel_count}")
        print(f"Zones:     {cp.zone_count}")
        print(f"Scan lists:{cp.scan_count}")
        print(f"Contacts:  {len(cp.talkgroups())} (slots {sorted(cp.talkgroups())})")
        print(f"RX groups: {len(cp.rxgroups())}")
        print(f"Radio IDs: {len(cp.radio_ids())}")
        print("\nChannels:")
        for c in cp.channels():
            mode = "DMR" if c.digital else "FM"
            rx = f"{c.rx_hz / 1e6:.5f}" if c.rx_hz else "-"
            tx = f"{c.tx_hz / 1e6:.5f}" if c.tx_hz else "-"
            print(f"  {c.number:4d}  {c.name:<16} {mode:<3} RX {rx:>10} TX {tx:>10}")
        if args.csv_dir:
            os.makedirs(args.csv_dir, exist_ok=True)
            with open(os.path.join(args.csv_dir, "channels.csv"), "w", encoding="utf-8") as fh:
                fh.write(export_channels_csv(cp))
            with open(os.path.join(args.csv_dir, "talkgroups.csv"), "w", encoding="utf-8") as fh:
                fh.write(export_talkgroups_csv(cp))
            print(f"\nCSV files written to {args.csv_dir}")
        issues = cp.validate()
        if issues:
            print(f"\nValidation issues ({len(issues)}):")
            for issue in issues:
                print(f"  - {issue}")
        else:
            print("\nValidation: no issues found")
        return 0

    if args.cmd == "verify":
        cp = load_data_file(args.file)
        issues = cp.validate()
        if issues:
            for issue in issues:
                print(f"issue: {issue}")
            return 1
        print("OK: no validation issues found")
        return 0

    if args.cmd == "read":
        radio = Dm32Radio(args.port, progress=_progress_printer())
        try:
            radio.open()
            info = radio.identify(password=args.password)
            radio.enter_program_mode()
            cp, backup = read_codeplug_from_radio(radio, progress=_progress_printer(),
                                                  full_backup=args.full_backup)
            if args.output:
                save_data_file(cp, args.output)
                print(f"Saved {args.output}")
            if args.backup:
                backup.save(args.backup)
                print(f"Saved backup {args.backup} ({len(backup.pages)} pages)")
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        finally:
            radio.close()
        print(f"Read {cp.channel_count} channels, {cp.zone_count} zones, {cp.scan_count} scan lists, "
              f"{len(cp.talkgroups())} contacts from {info.model} ({info.firmware})")
        return 0

    if args.cmd == "backup":
        out = args.output or f"dm32-backup-{_dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.dm32bak"
        radio = Dm32Radio(args.port, progress=_progress_printer())
        try:
            radio.open()
            info = radio.identify(password=args.password)
            radio.enter_program_mode()
            backup = read_full_backup(radio, progress=_progress_printer())
            backup.save(out)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        finally:
            radio.close()
        print(f"Saved {len(backup.pages)} live pages from {info.firmware} to {out}")
        return 0

    if args.cmd == "write":
        try:
            cp = load_data_file(args.file)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        issues = cp.validate()
        if issues:
            print("Validation issues:", file=sys.stderr)
            for issue in issues:
                print(f"  - {issue}", file=sys.stderr)
            print("Refusing to write a codeplug with validation issues.", file=sys.stderr)
            return 1
        radio = Dm32Radio(args.port, progress=_progress_printer())
        try:
            radio.open()
            info = radio.identify(writing=True, password=args.password)
            radio.enter_program_mode()
            plan = plan_write(radio, cp, progress=_progress_printer())
            print(f"Plan for {info.firmware}: {plan.summary()}")
            for item in plan.items:
                print(f"  tag {item.tag:02x}  addr {item.address:06x}  {item.kind}")
            if args.dry_run:
                print("Dry run: nothing written.")
                return 0
            if not plan.items:
                return 0
            if not args.yes:
                reply = input("Write these pages to the radio? [y/N] ").strip().lower()
                if reply not in ("y", "yes"):
                    print("Cancelled; nothing written.")
                    return 0
            execute_write_plan(radio, plan, progress=_progress_printer())
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        finally:
            radio.close()
        print(f"Wrote and verified {len(plan.items)} page(s) to the radio.")
        return 0

    if args.cmd == "compare-backup":
        try:
            backup = RadioBackup.load(args.file)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        radio = Dm32Radio(args.port, progress=_progress_printer())
        try:
            radio.open()
            radio.identify(password=args.password)
            comparison = compare_backup_with_radio(
                radio, backup, progress=_progress_printer()
            )
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        finally:
            radio.close()
        print(comparison.summary())
        return 0

    if args.cmd == "restore":
        if args.include_calibration and not args.i_understand_calibration_risk:
            print(
                "error: --include-calibration requires --i-understand-calibration-risk; "
                "writing calibration pages (0x02/0x69) is dangerous and can leave the "
                "radio unusable.",
                file=sys.stderr,
            )
            return 1
        try:
            backup = RadioBackup.load(args.file)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        radio = Dm32Radio(args.port, progress=_progress_printer())
        try:
            radio.open()
            info = radio.identify(writing=True, password=args.password)
            radio.enter_program_mode()
            comparison = compare_backup_with_radio(
                radio, backup, progress=_progress_printer()
            )
            print(comparison.summary())
            token = ""
            if args.include_calibration:
                if comparison.calibration_differs and not args.yes and not args.dry_run:
                    try:
                        typed = input(
                            "Calibration pages differ. Type RESTORE CALIBRATION "
                            "to include them in the restore: "
                        ).strip()
                    except EOFError:
                        typed = ""
                    if typed != CALIBRATION_CONFIRM_TOKEN:
                        print(
                            "Calibration confirmation did not match; cancelled.",
                            file=sys.stderr,
                        )
                        return 1
                token = CALIBRATION_CONFIRM_TOKEN
            plan = plan_backup_restore(
                radio, backup, comparison=comparison,
                include_other_pages=not args.codeplug_only,
                include_calibration=args.include_calibration,
                confirm_calibration_token=token,
                progress=_progress_printer(),
            )
            print(f"Restore plan for {info.firmware or info.model}: {plan.summary()}")
            for item in plan.items:
                print(
                    f"  tag {item.tag:02x}  addr {item.address:06x}  "
                    f"{item.kind}  ({item.diff_bytes} bytes differ)"
                )
            if args.dry_run:
                print("Dry run: nothing written.")
                return 0
            if not plan.items:
                print("No pages to restore; nothing written.")
                return 0
            if not args.yes:
                reply = input("Restore these pages to the radio? [y/N] ").strip().lower()
                if reply not in ("y", "yes"):
                    print("Cancelled; nothing written.")
                    return 0
            written = execute_backup_restore(
                radio, plan, confirm_calibration_token=token,
                progress=_progress_printer(),
            )
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        finally:
            radio.close()
        print(f"Restored and verified {written} page(s) to the radio.")
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
