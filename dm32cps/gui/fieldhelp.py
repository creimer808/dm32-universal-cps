"""Plain-English field help registry and toggleable tooltip controller."""

from __future__ import annotations

import html

from PySide6.QtCore import QEvent, QObject, QSettings, Signal
from PySide6.QtWidgets import QApplication, QFormLayout, QLabel, QToolTip, QWidget


FIELD_HELP: dict[str, tuple[str, str]] = {
    # -- Channel form ------------------------------------------------------
    "channel.name": (
        "Channel name",
        "Name shown on the radio for this channel, up to 16 printable ASCII "
        "characters. Use a short, recognizable name such as a callsign or "
        "repeater name.",
    ),
    "channel.rx_freq": (
        "RX frequency",
        "Receive frequency in MHz, such as 146.52000 (up to five decimals, "
        "10 Hz resolution). The radio listens on this frequency; for a repeater "
        "this is the repeater's output frequency.",
    ),
    "channel.tx_freq": (
        "TX frequency",
        "Transmit frequency in MHz, such as 147.97500. For simplex enter the "
        "same value as RX; for a repeater enter the repeater's input "
        "frequency (RX plus or minus the offset).",
    ),
    "channel.mode": (
        "Channel type",
        "Channel type: Analog, Digital, Fixed Analog or Fixed Digital. Digital "
        "channels use DMR with color code, time slot and contacts; Analog "
        "channels use FM with optional CTCSS/DCS tones. Fixed Analog and Fixed "
        "Digital are vendor channel types whose exact behavior is undocumented; "
        "most channels use Analog or Digital.",
    ),
    "channel.power": (
        "Power",
        "Transmit power: Low, Middle or High. Use the lowest level that "
        "reliably reaches the repeater or other station to save battery; High "
        "is for long range or difficult paths.",
    ),
    "channel.bandwidth": (
        "Bandwidth (kHz)",
        "Channel bandwidth in kHz, 12.5 or 25. Use 12.5 kHz for DMR and "
        "narrowband analog channels; 25 kHz only for wideband analog FM.",
    ),
    "channel.forbid_tx": (
        "Forbid transmit",
        "Prevents the radio from transmitting on this channel, making it "
        "receive-only. Enable it for broadcast, weather or other frequencies "
        "where transmitting is not allowed.",
    ),
    "channel.lone_worker": (
        "Lone worker",
        "Enables the radio's Lone Worker feature on this channel, which is used "
        "to check on a lone operator with alerts. Leave it off unless you have "
        "configured lone worker settings on the radio.",
    ),
    "channel.squelch": (
        "Squelch (0–15)",
        "Squelch level from 0 to 15 on analog channels; higher values require a "
        "stronger signal before audio is heard. Raise it to silence background "
        "noise, or lower it to hear weak stations.",
    ),
    "channel.scan_list": (
        "Scan list",
        "Scan list associated with this channel: None or one of the programmed "
        "scan lists. The list controls which channels the radio steps through "
        "when scanning.",
    ),
    "channel.auto_scan": (
        "Auto scan",
        "Turns on automatic scan behavior for this channel. Leave it off unless "
        "you want the radio to use this channel with its scan list automatically.",
    ),
    "channel.forbid_talkaround": (
        "Forbid talkaround",
        "Blocks the Talkaround function for this channel, so the radio cannot "
        "bypass a repeater by transmitting on the repeater input frequency. "
        "Enable it when talkaround must not be used.",
    ),
    "channel.tx_admit": (
        "TX admit",
        "Controls when the radio may transmit on this channel: Always/Allow TX "
        "transmits immediately, Channel Idle waits for a clear channel, Color "
        "Code Idle waits for no DMR traffic on the color code, and the CTC "
        "options depend on the received tone. Channel Idle is a safe choice to "
        "avoid talking over others.",
    ),
    "channel.vfo_offset": (
        "VFO offset direction",
        "Direction of the VFO frequency offset: None, + (plus) or − (minus). It "
        "is used together with the channel's stored offset value; choose the "
        "shift direction your repeater uses.",
    ),
    "channel.rx_tone": (
        "RX tone",
        "CTCSS or DCS decode tone the radio listens for on analog channels: "
        "None, a CTCSS frequency in Hz (for example 100.0) or a DCS code such as "
        "D023N or D023I. Match the tone your repeater or other stations transmit.",
    ),
    "channel.tx_tone": (
        "TX tone",
        "CTCSS or DCS encode tone sent when transmitting on analog channels: "
        "None, a CTCSS frequency in Hz (for example 100.0) or a DCS code such as "
        "D023N or D023I. Match the tone your repeater requires.",
    ),
    "channel.step": (
        "Tuning step",
        "Tuning step used when adjusting the frequency manually: 2.5 kHz to "
        "100 kHz. Choose the channel spacing used on the band you are programming.",
    ),
    "channel.ptt_id": (
        "PTT ID",
        "When the radio sends a PTT ID: Off, BOT (beginning of transmission), "
        "EOT (end of transmission) or Both. Use the setting your analog or "
        "digital system expects.",
    ),
    "channel.ptt_id_display": (
        "PTT ID display",
        "Show the received station's PTT ID on the radio display when enabled. "
        "Disable it if you prefer the channel name only.",
    ),
    "channel.rx_squelch_mode": (
        "RX squelch mode",
        "How the analog receiver decides to open squelch: Carrier/CTC (tone or "
        "carrier), Optional Signaling, or combinations of CTC and optional "
        "signaling (AND or OR). Leave it on Carrier/CTC unless your system uses "
        "signaling.",
    ),
    "channel.signaling_type": (
        "Signaling type",
        "Type of analog signaling used on this channel: None, DTMF, Two Tone, "
        "Five Tone or BDC1200. Match the signaling system programmed on the radio "
        "and used by the other stations.",
    ),
    "channel.rx_signal": (
        "RX signaling system",
        "Index (0–8) of the signaling system used for received signaling on this "
        "channel. Match it to the signaling type and the systems programmed in "
        "the radio.",
    ),
    "channel.tx_signal": (
        "TX signaling system",
        "Index (0–8) of the signaling system used for transmitted signaling on "
        "this channel. Match it to the signaling type and the systems programmed "
        "in the radio.",
    ),
    "channel.compander": (
        "Compander",
        "Enable the analog audio compander, which compresses and expands voice to "
        "reduce noise. Both ends of the link must use companding, so leave it off "
        "unless the system requires it.",
    ),
    "channel.vox": (
        "VOX",
        "Enable voice-operated transmission on this channel so speaking into the "
        "microphone keys the transmitter. Useful for hands-free accessories; "
        "leave it off for normal PTT use.",
    ),
    "channel.color_code": (
        "Color code",
        "DMR color code from 0 to 15. It must match the repeater or system you "
        "are using; the radio only opens for matching color codes, much like a "
        "digital CTCSS tone.",
    ),
    "channel.time_slot": (
        "Time slot",
        "DMR time slot, Slot 1 or Slot 2, which lets two independent calls share "
        "one frequency. On a repeater use the slot assigned to your talk group; "
        "direct simplex channels normally use Slot 1.",
    ),
    "channel.tx_contact": (
        "TX contact",
        "Digital contact the radio calls when you press PTT on a DMR channel: a "
        "talk group, a private call to a DMR ID, or an all call. Choose the "
        "contact you want to talk to.",
    ),
    "channel.rx_group": (
        "RX group list",
        "RX group list that defines which talk groups this channel receives on "
        "DMR. Choose a list that includes the talk groups you want to monitor, "
        "or None.",
    ),
    "channel.radio_id": (
        "Radio ID",
        "Which programmed radio ID (your DMR ID) this channel uses on the air. "
        "Default uses the radio's default ID; choose another entry only if you "
        "need a different identity on this channel.",
    ),
    "channel.encryption": (
        "Encryption enabled",
        "Enable DMR voice encryption on this channel using the selected key. Only "
        "radios with the same key can decode the audio; check that encryption is "
        "permitted in your band and service (amateur radio rules often forbid it).",
    ),
    "channel.encryption_key": (
        "Encryption key",
        "Encryption key slot used when encryption is enabled. Choose one of the "
        "defined keys; the key type, ID and material are edited on the Encryption "
        "Keys page.",
    ),
    "channel.tdma_direct": (
        "TDMA direct mode",
        "Enables TDMA direct mode for this digital channel. Leave it off unless "
        "you are using direct-mode TDMA operation.",
    ),
    "channel.private_confirm": (
        "Private call confirm",
        "Requests confirmation for private calls on this channel. Enable it if "
        "you want a prompt before a private call is connected or sent.",
    ),
    "channel.short_data_confirm": (
        "Short data confirm",
        "Requests confirmation for short data (text/SMS) messages on this "
        "channel. Enable it if you want a prompt before sending or accepting "
        "short data.",
    ),
    "channel.emergency_indicator": (
        "Emergency indicator",
        "Shows the emergency indicator when an emergency alarm or call is active "
        "on this channel. Enable it when the channel may be used for emergency "
        "signaling.",
    ),
    "channel.emergency_ack": (
        "Emergency ACK",
        "Sends an acknowledgement when an emergency call is received on this "
        "channel. Enable it only if your emergency system expects acknowledgements.",
    ),
    "channel.emergency_system": (
        "Emergency system",
        "Emergency system selector from 0 to 31 for this channel, pointing to a "
        "digital emergency configuration in the codeplug. Leave it at 0 unless "
        "you use emergency systems.",
    ),
    "channel.aprs_rx": (
        "APRS receive",
        "Allow this channel to receive APRS position and status reports. Enable "
        "it only on channels used for APRS.",
    ),
    "channel.aprs_report": (
        "APRS report (DMR)",
        "APRS report mode for this channel: Off or Digital. Choose Digital when "
        "the radio should send APRS position reports over DMR.",
    ),
    "channel.aprs_ptt_analog": (
        "Analog APRS PTT mode",
        "Controls analog APRS PTT behavior on this channel. Enable it only when "
        "you use analog APRS with PTT-triggered reports.",
    ),
    "channel.aprs_ptt_digital": (
        "Digital APRS PTT mode",
        "Controls digital APRS PTT behavior on this channel. Enable it only when "
        "you use digital APRS with PTT-triggered reports.",
    ),
    "channel.aprs_channel": (
        "APRS report channel (0–7)",
        "APRS report channel slot from 0 to 7 associated with this channel. Pick "
        "the report channel slot (Report Channel 1–8 on the radio) used for APRS "
        "reports.",
    ),
    # -- Encryption key dialogs --------------------------------------------
    "encryption.slot": (
        "Key slot",
        "Key slot number from 1 to 32 where this encryption key is stored. "
        "Channels reference encryption keys by slot; choose a free slot for a new "
        "key.",
    ),
    "encryption.name": (
        "Key name",
        "Name for this key slot, up to 10 printable ASCII characters. It is a "
        "label for the codeplug and radio, not part of the encryption itself.",
    ),
    "encryption.type": (
        "Key type",
        "Encryption key type: Off, Custom, ARC4, AES128 or AES256. Choose the "
        "algorithm your other radios use; Off clears the slot and stores no key "
        "material.",
    ),
    "encryption.key_id": (
        "Encryption ID",
        "Encryption ID (key ID) from 1 to 255 stored with this key. It must match "
        "the encryption ID configured on the other radios in your group.",
    ),
    "encryption.material": (
        "Key material",
        "Key material as hexadecimal bytes; length depends on the type (7 bytes "
        "for Custom, 5 for ARC4, 16 for AES128, 32 for AES256). Use Generate "
        "random to create a cryptographically random key; key material is stored "
        "unencrypted in .data files and backups.",
    ),
    "encryption.new_material": (
        "New key material",
        "Replacement key material in hexadecimal for this slot. Rotating replaces "
        "the material in place, so update every radio that uses this slot to the "
        "same new key.",
    ),
    "encryption.show_material": (
        "Show key material",
        "Show key material as plain hexadecimal instead of masking it. Turn it "
        "off again when other people can see your screen.",
    ),
    # -- Zone, scan, contacts, RX groups, radio IDs -------------------------
    "zone.name": (
        "Zone name",
        "Name of the zone, up to 16 printable ASCII characters. Zones group "
        "channels into ordered lists on the radio; use a short name for the area "
        "or purpose.",
    ),
    "list.filter": (
        "Filter available items",
        "Filter the available items by typing part of their name. Matching items "
        "stay in the left list so you can add them.",
    ),
    "list.available": (
        "Available items",
        "Items you can add to the list. Select one or more and use Add to move "
        "them to the selected list.",
    ),
    "list.selected": (
        "Selected items",
        "Items currently in the selected list, in order. Use Move Up/Move Down to "
        "change the order or Remove to send items back.",
    ),
    "scan.name": (
        "Scan list name",
        "Name of the scan list, up to 11 printable ASCII characters. It appears "
        "when choosing scan lists on the radio.",
    ),
    "scan.ctc_mode": (
        "CTC scan mode",
        "How the scanner handles CTC/DCS tone detection: Not Detection CTC, "
        "Detection CTC Non Priority, Detection CTC Priority or Detection CTC. Use "
        "Detection CTC when scanned channels need matching tones.",
    ),
    "scan.tx_mode": (
        "Scan TX mode",
        "Which channel the radio transmits on when you press PTT during a scan: "
        "Current Channel, Last Active Channel or Designed Channel. Current "
        "Channel is the usual choice.",
    ),
    "scan.hang_time": (
        "Hang time",
        "How long the scanner waits on a channel after a transmission before "
        "moving on, from 0 to 255 in units of five. The value is stored as-is and "
        "the exact time unit is unverified.",
    ),
    "contact.slot": (
        "Contact slot",
        "Contact slot from 1 to 800 where this talk group or contact is stored. "
        "Channels reference contacts by slot; choose a free slot when adding a "
        "contact.",
    ),
    "contact.name": (
        "Contact name",
        "Display name for this talk group or contact, up to 16 printable ASCII "
        "characters. It appears on the radio when you call or receive a call.",
    ),
    "contact.dmr_id": (
        "DMR ID",
        "DMR ID this contact calls, from 0 to 16777215. For a talk group enter "
        "the talk group number (for example 91 or 3108); for a private call "
        "enter the other radio's DMR ID.",
    ),
    "contact.call_type": (
        "Call type",
        "Type of DMR contact: Group Call (a talk group), Private Call (one "
        "radio's DMR ID) or All Call (everyone on the system). Use Group Call "
        "for normal talk groups.",
    ),
    "rxgroup.slot": (
        "RX group slot",
        "RX group list slot from 1 to 32. Channels reference RX group lists by "
        "slot; choose a free slot when adding a list.",
    ),
    "rxgroup.name": (
        "RX group name",
        "Name of the RX group list, up to 11 printable ASCII characters. It "
        "appears when choosing a list for a channel.",
    ),
    "rxgroup.raw_id": (
        "Custom DMR ID",
        "Custom DMR ID from 1 to 16776415 to add as a member of this RX group. "
        "Use it for a talk group or ID that is not in the contacts list.",
    ),
    "radio_id.name": (
        "Radio ID name",
        "Name for this radio ID entry, up to 12 printable ASCII characters. It "
        "helps you recognize the entry when selecting an ID for a channel.",
    ),
    "radio_id.dmr_id": (
        "DMR ID",
        "Your DMR ID (radio ID) from 1 to 16776415. It identifies your radio on "
        "the air; use only an ID assigned to you.",
    ),
    # -- Radio settings: display and power ----------------------------------
    "settings.power_on_screen": (
        "Power-on screen",
        "What the radio shows when it powers on: Power On Picture, Custom "
        "Message or Battery Volt. Choose Custom Message to use the two text lines "
        "below.",
    ),
    "settings.power_on_line1": (
        "Power-on text line 1",
        "First line of the custom power-on message, up to 14 printable ASCII "
        "characters. Shown when Power-on screen is set to Custom Message.",
    ),
    "settings.power_on_line2": (
        "Power-on text line 2",
        "Second line of the custom power-on message, up to 14 printable ASCII "
        "characters. Shown when Power-on screen is set to Custom Message.",
    ),
    "settings.allow_reset": (
        "Allow reset via menu",
        "Allows a factory reset of the radio (for example by holding SK1 + SK2 "
        "while turning it on). Baofeng's firmware update guide says to enable "
        "this before updating firmware, because the radio needs a reset "
        "afterwards. A factory reset erases your channels, so read the radio "
        "first to keep a snapshot.",
    ),
    "settings.auto_power_off": (
        "Auto power off",
        "Automatically turns the radio off after the selected idle time: Off, 30, "
        "60, 120, 240 or 480 minutes. Choose Off to keep the radio on until you "
        "switch it off.",
    ),
    "settings.backlight_brightness": (
        "Backlight brightness",
        "Display backlight brightness from 1 (dimmest) to 6 (brightest). Choose "
        "a lower level to save battery or a higher level for bright conditions.",
    ),
    "settings.backlight_duration": (
        "Backlight duration (raw)",
        "How long the display backlight stays on after activity. The value is "
        "stored as-is in the codeplug and its units are unverified; the label "
        "follows the vendor CPS 'Auto Backlight Duration' setting.",
    ),
    "settings.menu_exit_time": (
        "Menu exit time (raw)",
        "How long the menu stays open before returning to the main screen. The "
        "value is stored as-is and its units are unverified; the vendor CPS "
        "label is 'Menu Exit Time'.",
    ),
    "settings.date_format": (
        "Date format",
        "Order used to show the date on the radio: year/month/day or "
        "day/month/year. Change it to match your local convention.",
    ),
    "settings.show_time": (
        "Show time",
        "Show the clock on the radio display when enabled. Disable it if you "
        "prefer a cleaner screen.",
    ),
    "settings.volume_prompt": (
        "Volume change prompt",
        "Show an on-screen prompt when the volume is changed. Disable it if you "
        "prefer the volume to change silently.",
    ),
    "settings.call_color": (
        "Call display color",
        "Display color for call information: White, Black, Orange, Red, Yellow, "
        "Green, Cyan or Blue. Change it for readability in bright or dark "
        "conditions.",
    ),
    "settings.standby_color": (
        "Standby text color",
        "Color for standby text on the display, from the eight available colors. "
        "Change it for readability.",
    ),
    "settings.ch_a_color": (
        "Channel A color",
        "Display color for Channel A's name. Choose one of the eight colors for "
        "readability.",
    ),
    "settings.ch_b_color": (
        "Channel B color",
        "Display color for Channel B's name. Choose one of the eight colors for "
        "readability.",
    ),
    "settings.zone_a_color": (
        "Zone A color",
        "Display color for Zone A's name. Choose one of the eight colors.",
    ),
    "settings.zone_b_color": (
        "Zone B color",
        "Display color for Zone B's name. Choose one of the eight colors.",
    ),
    "settings.tx_backlight_delay": (
        "TX backlight delay (raw)",
        "Delay before the backlight changes during transmit. The value is stored "
        "as-is and its units are unverified; the vendor CPS label is 'TX "
        "Backlight Delay'.",
    ),
    "settings.rx_backlight_delay": (
        "RX backlight delay (raw)",
        "Delay before the backlight changes during receive. The value is stored "
        "as-is and its units are unverified; the vendor CPS label is 'RX "
        "Backlight Delay'.",
    ),
    # -- Radio settings: audio and tones -----------------------------------
    "settings.tone_radio_silent": (
        "Radio silent",
        "Controls the Radio Silent setting; when enabled the radio quiets its "
        "alert tones. Uncheck it if you expect audible tones.",
    ),
    "settings.tone_key": (
        "Key tone",
        "Play a beep when keys are pressed. Turn it off for silent keypad "
        "operation.",
    ),
    "settings.tone_sms": (
        "SMS alert tone",
        "Play an alert tone when an SMS/text message arrives. Leave it on so you "
        "notice new messages.",
    ),
    "settings.tone_group_call": (
        "Group call tone",
        "Play a tone when a group call is received. Leave it on to notice group "
        "calls, or turn it off for quieter operation.",
    ),
    "settings.tone_private_call": (
        "Private call tone",
        "Play a tone when a private call is received. Leave it on to notice "
        "private calls, or turn it off for quieter operation.",
    ),
    "settings.tone_call_end": (
        "Call end tone",
        "Play a tone when a call ends. Turn it off if you prefer not to hear "
        "call-end beeps.",
    ),
    "settings.tone_talk_permit": (
        "Talk permit tone",
        "Play a tone when the radio grants permission to talk. Helpful on DMR "
        "systems where there can be a short delay before transmitting.",
    ),
    "settings.tone_startup": (
        "Startup sound",
        "Play a sound when the radio powers on. Turn it off for silent power-up.",
    ),
    "settings.voice_prompt": (
        "Voice prompt",
        "Speak voice prompts for menus and operations when enabled. Turn it off "
        "for silent operation.",
    ),
    "settings.battery_low_tone": (
        "Battery low tone",
        "Play a warning tone when the battery is low. Leave it enabled so you "
        "notice a low battery before it dies.",
    ),
    "settings.analog_tx_end_tone": (
        "Analog TX end tone",
        "End-of-transmission tone for analog channels: Off, Tone or BDC. Leave "
        "it Off unless your repeater or users expect an end tone.",
    ),
    "settings.power_save": (
        "Power save",
        "Battery-save duty cycle: None or 1:1, 1:2, 1:4. Higher ratios save more "
        "battery but may delay reception.",
    ),
    "settings.weather_alarm": (
        "Weather alarm",
        "Enable the radio's weather alarm feature where supported. Leave it off "
        "if you do not use weather alerts.",
    ),
    "settings.language": (
        "Language",
        "Display and menu language: English or Chinese. Change it to the "
        "language you read most comfortably.",
    ),
    "settings.disable_leds": (
        "Disable LEDs",
        "Disable the radio's indicator LEDs. Useful for quiet or light-sensitive "
        "environments; leave it off for normal LED feedback.",
    ),
    "settings.tbst_tone": (
        "TBST tone",
        "Tone frequency sent by the TBST (tone burst) function: 1000, 1450, 1750 "
        "or 2100 Hz. Choose the tone your repeater expects for access.",
    ),
    "settings.tail_noise_reduction": (
        "Tail noise reduction",
        "Repeater tail-noise reduction filter frequency: None, 120 Hz, 180 Hz or "
        "55 Hz. Choose according to your repeater's squelch tail on analog "
        "channels.",
    ),
    "settings.tot": (
        "TX timeout timer (TOT)",
        "Transmit timeout timer (TOT): Off or 15 to 495 seconds in 5-second "
        "steps. The radio stops transmitting after this limit to protect the "
        "radio and prevent stuck transmissions; lower it if you want shorter "
        "limits.",
    ),
    "settings.tot_prealert": (
        "TOT pre-alert",
        "Warning time in seconds before the transmit timeout timer expires, from "
        "0 to 10. Set it to 0 to disable the pre-alert; a few seconds gives you "
        "time to finish.",
    ),
    "settings.vox_level": (
        "VOX level",
        "Sensitivity/gain level for voice-operated transmit (VOX), from 0 to 5. "
        "Adjust it so your voice keys the transmitter reliably without background "
        "noise triggering it.",
    ),
    "settings.vox_delay": (
        "VOX delay (raw)",
        "How long VOX waits after you stop speaking before releasing transmit. "
        "The value is stored as-is and its units are unverified; the vendor CPS "
        "label is 'VOX Delay Time'.",
    ),
    "settings.analog_mic": (
        "Analog mic level",
        "Microphone gain level for analog channels, from 0 to 7. Adjust it if "
        "your transmitted audio is consistently too quiet or distorted.",
    ),
    "settings.digital_mic": (
        "Digital mic level",
        "Microphone gain level for digital (DMR) channels, from 0 to 7. Adjust "
        "it if your transmitted audio is consistently too quiet or distorted.",
    ),
    # -- Radio settings: calls and signaling -------------------------------
    "settings.group_call_match": (
        "Group call match",
        "Controls whether the radio matches incoming group calls against its "
        "contacts. Leave it enabled to identify group calls.",
    ),
    "settings.private_call_match": (
        "Private call match",
        "Controls whether the radio matches incoming private calls against its "
        "contacts. Leave it enabled to identify private callers.",
    ),
    "settings.call_hold_time": (
        "Call hold time",
        "How long the radio holds a call, from 1 to 60 seconds, before "
        "releasing it. Increase it if calls are dropped too early or decrease it "
        "for faster release.",
    ),
    "settings.active_wait": (
        "Active wait time",
        "How long the radio waits between active call attempts, from 300 to 4800 "
        "milliseconds in 30 ms steps. Adjust it for slower or faster DMR systems.",
    ),
    "settings.active_retries": (
        "Active retries",
        "Number of retries for an active call attempt, from 1 to 8. Increase it "
        "if calls fail to connect; reduce it for faster failure.",
    ),
    "settings.pre_carrier": (
        "Pre-carrier time",
        "Pre-carrier time in milliseconds, from 0 to 8640 in 120 ms steps. The "
        "transmitter keys briefly before audio starts; some analog repeaters need "
        "this delay.",
    ),
    "settings.decode_remote_monitor": (
        "Remote monitor decode",
        "Allow the radio to decode and respond to remote monitor commands on "
        "DMR. Leave it off unless you use remote monitor with authorized radios.",
    ),
    "settings.decode_radio_disable": (
        "Radio disable decode",
        "Allow the radio to decode radio-disable commands on DMR. Leave it off "
        "unless you use remote disable.",
    ),
    "settings.decode_radio_check": (
        "Radio check decode",
        "Allow the radio to decode radio-check commands on DMR. Leave it off "
        "unless you use radio check.",
    ),
    "settings.decode_radio_enable": (
        "Radio enable decode",
        "Allow the radio to decode radio-enable commands on DMR. Leave it off "
        "unless you use remote enable.",
    ),
    "settings.decode_call_alert": (
        "Call alert decode",
        "Allow the radio to decode call-alert notifications on DMR. Leave it off "
        "unless you use call alert.",
    ),
    "settings.sms_format": (
        "SMS format",
        "SMS message format: H-SMS, M-SMS or D-SMS. Choose the format used by "
        "your DMR network or system.",
    ),
    "settings.missed_call_alert": (
        "Missed call alert",
        "Show an alert when a call was missed. Leave it enabled so you notice "
        "unanswered calls.",
    ),
    "settings.remote_monitor_time": (
        "Remote monitor time",
        "Remote monitor time in seconds, from 0 to 120 in 10-second steps. It "
        "sets how long a remote monitor session may run.",
    ),
    # -- Radio settings: GPS, recording, dual watch ------------------------
    "settings.gps_enabled": (
        "GPS enabled",
        "Enable the radio's GPS/GNSS receiver on models that have one. Turn it "
        "off to save battery when you do not need position reporting.",
    ),
    "settings.distance_unit": (
        "Distance unit",
        "Show distances in Metric or Imperial units. Choose the unit you use "
        "locally.",
    ),
    "settings.gps_mode": (
        "GPS mode",
        "Satellite positioning system to use: GPS, BDS (BeiDou) or GPS+BDS for "
        "both. Choose based on the satellites available where you operate.",
    ),
    "settings.speed_unit": (
        "Speed unit",
        "Unit for displayed speed: km/h, mph or knots. Choose the unit you use "
        "locally.",
    ),
    "settings.gps_display_format": (
        "GPS display format",
        "Coordinate format for GPS positions: decimal Degrees or "
        "Degrees/Minutes/Seconds. Choose the format you find easiest to read.",
    ),
    "settings.utc_time_zone": (
        "UTC time zone",
        "UTC offset used to convert GPS time to local time, from UTC−12:00 to "
        "UTC+13:00 (UTC in the middle). Select your local time zone.",
    ),
    "settings.gps_period": (
        "GPS measure period",
        "How often the GPS position is measured in seconds, from 5 to 255. "
        "Shorter periods track movement better but use more battery.",
    ),
    "settings.recording_enabled": (
        "Voice recording enabled",
        "Enable voice recording on radios that support it. Turn it off if you do "
        "not want recordings stored.",
    ),
    "settings.recording_type": (
        "Recording type",
        "Which traffic to record: Receive, Transmit or Receive + Transmit. Choose "
        "the direction you need to review.",
    ),
    "settings.dual_watch": (
        "Dual watch",
        "Dual-watch operating mode: Single, Double Wait or Single Wait. It "
        "controls how the radio checks the main and second channels; leave it on "
        "Single unless you use dual watch.",
    ),
    "settings.only_channel_mode": (
        "Only channel mode",
        "When enabled, limits the radio to channel mode instead of VFO/frequency "
        "operation. Enable it if you want the radio to use only programmed "
        "channels.",
    ),
    "settings.dual_watch_hang": (
        "Dual watch hang time",
        "How long dual watch stays on a channel after activity before resuming, "
        "from 0 to 6500 ms in 500 ms steps. Increase it if you do not want to "
        "miss replies.",
    ),
    # -- Key functions -----------------------------------------------------
    "keys.short_press": (
        "Short press",
        "Function assigned to a short press of a programmable key (SK1, SK2, TK "
        "or P1–P3). Choose None to leave the key unassigned.",
    ),
    "keys.long_press": (
        "Long press",
        "Function assigned to a long press of a programmable key (SK1, SK2, TK "
        "or P1–P3). Choose None to leave the long press unassigned.",
    ),
    "keys.lock_auto": (
        "Automatic keypad lock",
        "Automatically lock the keypad after the lock delay when enabled. Leave "
        "it off to keep the keypad unlocked until you lock it manually.",
    ),
    "keys.lock_knob": (
        "Knob lock",
        "Lock the channel knob so accidental turns do not change channels or "
        "zones. Enable it if the knob is easily bumped.",
    ),
    "keys.lock_side": (
        "Side key lock",
        "Lock the side keys so accidental presses do not trigger their "
        "functions. Enable it if you often bump the side keys.",
    ),
    "keys.lock_delay": (
        "Auto lock delay",
        "Seconds of inactivity before automatic keypad lock activates, from 5 "
        "to 60. Shorter delays lock sooner; longer delays are more convenient.",
    ),
    "keys.long_press_time": (
        "Long press time",
        "How long a key must be held to trigger its long-press function, from 1 "
        "to 5. Higher values require a longer hold.",
    ),
}


# Keys whose help text stays deliberately general until verified against the
# radio or the vendor CPS. The integration review clears this set.
NEEDS_REVIEW: frozenset[str] = frozenset({
    "channel.mode",
    "channel.lone_worker",
    "channel.auto_scan",
    "channel.rx_signal",
    "channel.tx_signal",
    "channel.tdma_direct",
    "channel.private_confirm",
    "channel.short_data_confirm",
    "channel.emergency_system",
    "channel.aprs_ptt_analog",
    "channel.aprs_ptt_digital",
    "scan.ctc_mode",
    "scan.hang_time",
    "settings.backlight_duration",
    "settings.menu_exit_time",
    "settings.tx_backlight_delay",
    "settings.rx_backlight_delay",
    "settings.tone_radio_silent",
    "settings.analog_tx_end_tone",
    "settings.power_save",
    "settings.weather_alarm",
    "settings.vox_level",
    "settings.vox_delay",
    "settings.group_call_match",
    "settings.private_call_match",
    "settings.call_hold_time",
    "settings.active_wait",
    "settings.active_retries",
    "settings.sms_format",
    "settings.dual_watch",
    "settings.only_channel_mode",
    "keys.long_press_time",
})


def tooltip_text(key: str) -> str:
    """Return the escaped rich-text tooltip for a help key."""
    title, body = FIELD_HELP[key]
    return f"<b>{html.escape(title)}</b><br>{html.escape(body)}"


def attach(widget: QWidget, key: str, label: QWidget | None = None) -> None:
    """Attach field help to a widget (and optionally its form label)."""
    text = tooltip_text(key)
    widget.setToolTip(text)
    widget.setProperty("dm32HelpKey", key)
    if label is not None:
        label.setToolTip(text)
        label.setProperty("dm32HelpKey", key)


def add_row(form: QFormLayout, label_text: str, widget: QWidget, key: str) -> None:
    """Add a labelled row to a form with field help on both label and widget."""
    label = QLabel(label_text)
    attach(widget, key, label)
    form.addRow(label, widget)


class HelpController(QObject):
    """Application-wide field-help toggle backed by QSettings."""

    changed = Signal(bool)
    _instance: HelpController | None = None

    def __init__(self, settings: QSettings | None = None,
                 parent: QObject | None = None):
        super().__init__(parent)
        self._settings = settings
        self._enabled = self._read_enabled()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    @classmethod
    def instance(cls, settings: QSettings | None = None) -> HelpController:
        if cls._instance is None:
            cls._instance = cls(settings)
        elif settings is not None and settings is not cls._instance._settings:
            cls._instance._settings = settings
            enabled = cls._instance._read_enabled()
            if enabled != cls._instance._enabled:
                cls._instance._enabled = enabled
                if not enabled:
                    QToolTip.hideText()
                cls._instance.changed.emit(enabled)
        return cls._instance

    def _settings_obj(self) -> QSettings:
        if self._settings is None:
            self._settings = QSettings("dm32cps", "dm32cps")
        return self._settings

    def _read_enabled(self) -> bool:
        raw = self._settings_obj().value("help/fieldTips", True)
        if isinstance(raw, str):
            return raw.strip().lower() not in {"0", "false", "no", "off", ""}
        return bool(raw)

    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        was_enabled = self._enabled
        self._enabled = enabled
        self._settings_obj().setValue("help/fieldTips", enabled)
        if not enabled:
            QToolTip.hideText()
        if enabled != was_enabled:
            self.changed.emit(enabled)

    def eventFilter(self, obj, event) -> bool:
        if (not self._enabled
                and event.type() == QEvent.Type.ToolTip
                and isinstance(obj, QWidget)
                and obj.property("dm32HelpKey")):
            return True
        return super().eventFilter(obj, event)
