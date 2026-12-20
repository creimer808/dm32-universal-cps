"""Editable data model for a DM-32UV codeplug."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Channel:
    number: int = 1
    name: str = ""
    rx_hz: int | None = None
    tx_hz: int | None = None
    mode: int = 0                    # 0 analog, 1 digital, 2 fixed analog, 3 fixed digital
    power: int = 2                   # 0 low, 1 middle, 2 high
    bandwidth: float = 12.5          # 12.5 or 25 kHz
    forbid_tx: bool = False
    lone_work: bool = False
    auto_scan: bool = False
    scan_list: int = 0               # 0 none, 1..32
    forbid_talkaround: bool = False
    tx_admit: int = 0
    aprs_rx: bool = False
    vfo_offset_dir: int = 0
    emerg_indicator: bool = False
    emerg_ack: bool = False
    emerg_system: int = 0
    squelch: int = 0                 # 0..9 (stored nibble allows 15)
    aprs_report: int = 0
    aprs_ptt_analog: bool = False
    aprs_ptt_digital: bool = False
    private_confirm: bool = False
    short_data_confirm: bool = False
    tdma_direct: bool = False
    timeslot: int = 0                # 0 = Slot 1, 1 = Slot 2
    color_code: int = 0
    encryption_key: int = 0
    encryption: bool = False
    rx_group: int = 0                # 0 none, 1..32
    aprs_channel: int = 0            # index 0..7
    rx_tone: str = "None"
    tx_tone: str = "None"
    compander: bool = False
    vox: bool = False
    unknown_25: int = 0
    ptt_id_display: bool = False
    rx_squelch_mode: int = 0
    signaling_type: int = 0
    rx_signal: int = 0
    tx_signal: int = 0
    unknown_28: int = 0
    step: int = 0
    ptt_id: int = 0
    unknown_2a: int = 0
    radio_id: int = 0
    vfo_offset: bytes = b"\x00\x00\x00\x00"
    tx_contact: int = 0              # physical talkgroup slot, 0 none

    @property
    def digital(self) -> bool:
        return bool(self.mode & 1)

    @property
    def tx_blocked(self) -> bool:
        return self.forbid_tx

    def display_name(self) -> str:
        return self.name or f"Channel {self.number}"


@dataclass
class Zone:
    number: int = 1
    name: str = ""
    members: list[int] = field(default_factory=list)


@dataclass
class ScanList:
    number: int = 1
    name: str = ""
    members: list[int] = field(default_factory=list)
    opts: bytes = bytes(12)          # raw option bytes +0x0C..+0x17

    @property
    def ctc_mode(self) -> int:
        return self.opts[0] & 0x0F

    @property
    def tx_mode(self) -> int:
        return self.opts[0] >> 4

    @property
    def hang_time(self) -> int:
        return self.opts[1]


@dataclass
class TalkGroup:
    slot: int = 1                    # physical slot 1..800
    name: str = ""
    dmr_id: int = 1
    call_type: int = 4               # 3 private, 4 group, 5 all call


@dataclass
class RxGroup:
    slot: int = 1                    # 1..32
    name: str = ""
    members: list[int] = field(default_factory=list)  # DMR IDs


@dataclass
class RadioId:
    index: int = 1                   # 1-based entry number
    dmr_id: int = 1
    name: str = ""


@dataclass
class EncryptionKey:
    index: int = 1                   # 1-based slot, 1..32
    key_id: int = 0                  # stored key ID, 1..255 when active
    name: str = ""
    type: int = 0                    # 0 Off, 1 Custom, 2 ARC4, 3 AES128, 4 AES256
    key: bytes = b""                 # material length depends on type


@dataclass
class Settings:
    """Editable radio settings from logical block 0x04."""

    power_on_screen: int = 0         # 0x00
    power_on_line1: str = ""         # 0x01, 14 chars
    power_on_line2: str = ""         # 0x0F, 14 chars
    allow_reset: bool = True         # 0x1D bit 0
    auto_power_off: int = 0          # 0x1E
    tone_flags: int = 0x7F           # 0x20
    audio_flags: int = 0x40          # 0x21
    backlight_brightness: int = 5    # 0x30 stored 0..5 (shown +1)
    backlight_duration: int = 0x04   # 0x31
    menu_exit_time: int = 0          # 0x32
    display_flags: int = 0           # 0x33
    call_color: int = 0              # 0x34 low nibble
    standby_color: int = 0           # 0x35 low nibble
    tx_backlight_delay: int = 0      # 0x36
    rx_backlight_delay: int = 0      # 0x37
    ch_a_color: int = 0              # 0x38
    ch_b_color: int = 0              # 0x39
    zone_a_color: int = 0            # 0x3A
    zone_b_color: int = 0            # 0x3B
    gps_flags: int = 0               # 0x40
    utc_zone: int = 12               # 0x41
    gps_period: int = 5              # 0x42 stored = seconds - 5
    record_flags: int = 0            # 0x45
    call_flags: int = 0              # 0x60
    call_hold_time: int = 1          # 0x61
    active_wait: int = 1             # 0x62 stored position+1
    active_retries: int = 1          # 0x63 stored position+1
    pre_carrier: int = 0             # 0x64
    decode_flags: int = 0            # 0x65
    remote_monitor_time: int = 1     # 0x66 step 10 s
    name_flags: int = 0              # 0x67
    display_mode: int = 0            # 0x80 (bits 1..5 are radio state; preserved on write)
    dual_watch_hang: int = 0         # 0x81 step 500 ms
    lock_flags: int = 0              # 0x85 bits 0..2 (manual/auto, knob, side)
    lock_delay: int = 5              # 0x86 seconds 5..60
    key_functions: list[int] = field(default_factory=lambda: [0] * 12)  # 0x87..0x92
    long_press_time: int = 3         # 0x93 stored 0..4, shown 1..5
    tot: int = 0                     # 0xA0 stored steps (0 off, value*5 s)
    tot_prealert: int = 0            # 0xA1
    vox_level: int = 1               # 0xA2
    vox_delay: int = 3               # 0xA3 stored index+3
    power_flags: int = 0             # 0xA4
    tone_flags2: int = 0             # 0xA5
    analog_mic: int = 3              # 0xA6
    digital_mic: int = 3             # 0xA7
