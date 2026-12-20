"""CSV import/export helpers for channels and talk groups."""

from __future__ import annotations

import csv
from io import StringIO

from .codec import Codeplug
from .encoding import (
    CALL_TYPES, CHANNEL_MODES, POWER_LEVELS, format_mhz, parse_mhz,
)
from .model import Channel, TalkGroup

CHANNEL_COLUMNS = [
    "Number", "Name", "RX_MHz", "TX_MHz", "Mode", "Power", "Bandwidth_kHz",
    "Scan_List", "TX_Contact", "RX_Group", "Radio_ID", "Color_Code",
    "Timeslot", "RX_Tone", "TX_Tone", "Forbid_TX", "Squelch", "Step",
]
TALKGROUP_COLUMNS = ["Slot", "Name", "DMR_ID", "Call_Type"]


def _bool(value: str) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "y", "on")


def export_channels_csv(cp: Codeplug) -> str:
    tgs = cp.talkgroups()
    out = StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CHANNEL_COLUMNS)
    for c in cp.channels():
        tg = tgs.get(c.tx_contact)
        w.writerow([
            c.number, c.name, format_mhz(c.rx_hz), format_mhz(c.tx_hz),
            CHANNEL_MODES[c.mode] if c.mode < len(CHANNEL_MODES) else c.mode,
            POWER_LEVELS[c.power] if c.power < 3 else c.power,
            c.bandwidth, c.scan_list,
            f"{tg.slot}:{tg.name}" if tg else (c.tx_contact if c.digital else 0),
            c.rx_group if c.rx_group else 0,
            c.radio_id if c.radio_id else 0,
            c.color_code, c.timeslot + 1, c.rx_tone, c.tx_tone,
            int(c.forbid_tx), c.squelch, c.step,
        ])
    return out.getvalue()


def import_channels_csv(cp: Codeplug, text: str) -> int:
    reader = csv.DictReader(StringIO(text))
    if not reader.fieldnames or "Name" not in reader.fieldnames:
        raise ValueError("CSV must have a header row with at least a Name column")
    changed = 0
    for row_no, row in enumerate(reader, 2):
        try:
            if not any((v or "").strip() for v in row.values()):
                continue
            name = (row.get("Name") or "").strip()
            if not name:
                raise ValueError("Name is required")
            num_s = (row.get("Number") or "").strip()
            if num_s:
                num = int(num_s)
                if 1 <= num <= cp.channel_count:
                    c = cp.get_channel(num)
                elif num == cp.channel_count + 1:
                    c = Channel(number=num)
                    cp._set_channel_count(num)
                else:
                    raise ValueError(f"Channel number {num} would leave a gap")
            else:
                c = Channel(number=cp.channel_count + 1)
                cp._set_channel_count(c.number)
            old_mode = c.mode
            c.name = name
            if (row.get("RX_MHz") or "").strip():
                c.rx_hz = parse_mhz(row["RX_MHz"])
            if (row.get("TX_MHz") or "").strip():
                c.tx_hz = parse_mhz(row["TX_MHz"])
            elif c.tx_hz is None:
                c.tx_hz = c.rx_hz
            if (row.get("Mode") or "").strip():
                v = row["Mode"].strip()
                if v in CHANNEL_MODES:
                    c.mode = CHANNEL_MODES.index(v)
                else:
                    c.mode = int(v)
                if (c.mode & 1) and not (old_mode & 1):
                    c.tx_contact = 0
            if (row.get("Power") or "").strip():
                v = row["Power"].strip()
                c.power = POWER_LEVELS.index(v) if v in POWER_LEVELS else int(v)
            if (row.get("Bandwidth_kHz") or "").strip():
                c.bandwidth = float(row["Bandwidth_kHz"])
            if (row.get("Scan_List") or "").strip():
                c.scan_list = int(row["Scan_List"])
            if (row.get("TX_Contact") or "").strip():
                v = row["TX_Contact"].strip()
                c.tx_contact = int(v.split(":")[0]) if v not in ("", "0") else 0
            elif not c.digital:
                c.tx_contact = 0
            if (row.get("RX_Group") or "").strip():
                c.rx_group = int(row["RX_Group"])
            if (row.get("Radio_ID") or "").strip():
                c.radio_id = int(row["Radio_ID"])
            if (row.get("Color_Code") or "").strip():
                c.color_code = int(row["Color_Code"])
            if (row.get("Timeslot") or "").strip():
                c.timeslot = max(0, min(1, int(row["Timeslot"]) - 1))
            if (row.get("RX_Tone") or "").strip():
                c.rx_tone = row["RX_Tone"].strip()
            if (row.get("TX_Tone") or "").strip():
                c.tx_tone = row["TX_Tone"].strip()
            if (row.get("Forbid_TX") or "").strip():
                c.forbid_tx = _bool(row["Forbid_TX"])
            if (row.get("Squelch") or "").strip():
                c.squelch = int(row["Squelch"])
            if (row.get("Step") or "").strip():
                c.step = int(row["Step"])
            cp._write_channel(c)
            changed += 1
        except Exception as exc:
            raise ValueError(f"CSV row {row_no}: {exc}") from None
    return changed


def export_talkgroups_csv(cp: Codeplug) -> str:
    out = StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(TALKGROUP_COLUMNS)
    for slot, tg in sorted(cp.talkgroups().items()):
        w.writerow([slot, tg.name, tg.dmr_id, CALL_TYPES[tg.call_type - 3]])
    return out.getvalue()


def import_talkgroups_csv(cp: Codeplug, text: str) -> int:
    reader = csv.DictReader(StringIO(text))
    if not reader.fieldnames or "Name" not in reader.fieldnames:
        raise ValueError("CSV must have a header row with Name and DMR_ID columns")
    changed = 0
    for row_no, row in enumerate(reader, 2):
        try:
            if not any((v or "").strip() for v in row.values()):
                continue
            name = (row.get("Name") or "").strip()
            dmr_id = int((row.get("DMR_ID") or "0").strip() or 0)
            ct = (row.get("Call_Type") or "Group Call").strip()
            call_type = (CALL_TYPES.index(ct) + 3) if ct in CALL_TYPES else int(ct)
            slot_s = (row.get("Slot") or "").strip()
            if slot_s:
                slot = int(slot_s)
            else:
                used = set(cp.talkgroups())
                slot = next((k for k in range(1, 801) if k not in used), None)
                if slot is None:
                    raise ValueError("No free talk group slot")
            cp.set_talkgroup(TalkGroup(slot=slot, name=name, dmr_id=dmr_id, call_type=call_type))
            changed += 1
        except Exception as exc:
            raise ValueError(f"CSV row {row_no}: {exc}") from None
    return changed
