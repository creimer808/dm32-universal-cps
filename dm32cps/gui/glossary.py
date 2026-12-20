"""Searchable DMR Basics glossary dialog."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QSplitter,
    QTextBrowser, QVBoxLayout, QWidget,
)


GLOSSARY: list[tuple[str, str]] = [
    (
        "Analog vs Digital",
        "Analog channels use FM voice, optionally with CTCSS/DCS tones, and "
        "work with any FM radio on the same frequency. Digital channels use "
        "DMR, which carries voice in time slots with a color code and digital "
        "contacts (talk groups or DMR IDs). Use Analog for FM repeaters and "
        "simplex, and Digital for DMR repeaters and DMR radios.",
    ),
    (
        "Codeplug",
        "A codeplug is the complete set of settings stored in the radio: "
        "channels, zones, scan lists, contacts, radio IDs, encryption keys, "
        "radio settings and key functions. DM32-CPS reads it from the radio or "
        "a .data file, lets you edit it, and writes changed pages back with "
        "verification.",
    ),
    (
        "Color code",
        "A DMR color code is a 0–15 number that acts like a digital CTCSS "
        "tone: a DMR radio only opens for transmissions using its configured "
        "color code. It must match the repeater or the other radios on the "
        "same digital channel and time slot. Color code 1 is common on "
        "amateur DMR systems, but always use the value the system publishes.",
    ),
    (
        "Time slot",
        "DMR divides each 12.5 kHz channel into two alternating time slots, "
        "Slot 1 and Slot 2, so two independent calls can use the same "
        "frequency at once. On a repeater, each talk group is assigned to a "
        "specific time slot; radios on the same talk group must use that slot. "
        "Simplex/direct DMR channels normally use Slot 1.",
    ),
    (
        "Talk group",
        "A talk group is a shared virtual channel on DMR, identified by a "
        "number such as 91 (Worldwide) or 3108 (BrandMeister US). When you "
        "call a talk group, every radio listening to that talk group on the "
        "same repeater and time slot hears you. In DM32-CPS, talk groups are "
        "stored as contacts with call type Group Call.",
    ),
    (
        "Private call",
        "A private call is a DMR call addressed to one radio's DMR ID rather "
        "than to a talk group. It is stored as a contact with call type "
        "Private Call and used as a channel's TX contact or dialled from "
        "contacts. Only the radio with that DMR ID is called.",
    ),
    (
        "All call",
        "An all call is a DMR call addressed to every radio on a repeater or "
        "system, rather than to one talk group or DMR ID. It is stored as a "
        "contact with call type All Call. It is intended for broadcast-style "
        "announcements rather than normal conversation.",
    ),
    (
        "Contacts",
        "Contacts (talk groups and private/all-call entries) are the DMR "
        "destinations you can call, stored in slots 1–800 with a name, DMR ID "
        "and call type. A channel's TX contact chooses who is called when you "
        "press PTT, and RX group lists reference contacts by DMR ID.",
    ),
    (
        "RX group list",
        "An RX group list is a set of DMR IDs (talk groups) that a digital "
        "channel listens to, stored in slots 1–32 with up to 32 members. By "
        "assigning a list to a channel, one channel can receive several talk "
        "groups on its time slot instead of only the TX contact. Choose a list "
        "that contains the talk groups you want to monitor.",
    ),
    (
        "Radio ID",
        "A radio ID is your own DMR ID, an individual number (1–16776415) that "
        "identifies your radio on the air, like a callsign in DMR. Program "
        "your assigned DMR ID into the Radio IDs list and select it for your "
        "channels; never use someone else's ID.",
    ),
    (
        "Zones",
        "A zone is an ordered group of channels that appears as a selectable "
        "list on the radio (up to 64 channels per zone). Zones let you switch "
        "between groups of channels, for example by region or purpose, using "
        "the radio's zone selector. Zone order follows the order of members "
        "in the zone dialog.",
    ),
    (
        "Scan lists",
        "A scan list defines up to 16 channels that the radio steps through in "
        "order when scanning, with options for CTC/DCS detection, scan transmit "
        "channel and hang time. Assign a scan list to a channel and enable "
        "scanning to monitor several channels. Scanning stops on activity "
        "according to the list settings.",
    ),
    (
        "CTCSS/DCS tones",
        "CTCSS is a continuous sub-audible tone (measured in Hz, for example "
        "100.0 Hz) and DCS is a digital code (such as D023N) sent with analog "
        "FM audio. They act as access keys: a repeater or radio with a "
        "matching receive tone opens its squelch, which reduces interference "
        "from other users on the same frequency. Set RX tone (decode) and TX "
        "tone (encode) to match the repeater or other stations; DCS N is "
        "normal and I is inverted.",
    ),
    (
        "Repeater offset",
        "A repeater receives on one frequency and transmits on another, "
        "separated by a fixed offset (for example +0.600 MHz on 2 m or "
        "−5.000 MHz on 70 cm). On a channel, program the repeater's output as "
        "RX frequency and its input as TX frequency; the VFO offset field "
        "describes the shift direction for VFO operation. Check a repeater "
        "directory for the correct frequency pair and tone.",
    ),
    (
        "TX admit criteria",
        "TX admit controls when the radio is allowed to key up: digital "
        "channels offer Always, Channel Idle and Color Code Idle, while analog "
        "channels offer Allow TX, Channel Idle, Match CTC and Non Match CTC. "
        "Channel Idle waits until the channel is not busy, which avoids "
        "talking over other stations; Color Code Idle waits for no DMR "
        "activity on your color code. Use Always/Allow TX only when you need "
        "immediate transmit access.",
    ),
    (
        "Bandwidth",
        "Bandwidth is the width of the channel in kHz: 12.5 kHz or 25 kHz. "
        "DMR channels are 12.5 kHz, and narrowband analog FM usually uses "
        "12.5 kHz; 25 kHz is for legacy wideband analog FM. Using too wide a "
        "setting on a narrow channel can cause interference.",
    ),
    (
        "Power",
        "Power sets the transmit power level (Low, Middle or High) for a "
        "channel. Higher power reaches farther but drains the battery faster "
        "and can cause interference; use the lowest level that works. "
        "Available power levels depend on the radio's band and firmware.",
    ),
    (
        "Squelch",
        "Squelch mutes the analog receiver until the incoming signal is strong "
        "enough (or carries the right tone), so you do not hear continuous "
        "noise. The level ranges from 0 to 15; higher values require stronger "
        "signals. Raise it to cut noise, lower it to hear weak stations.",
    ),
    (
        "Talkaround",
        "Talkaround lets a radio transmit directly on a repeater's input "
        "frequency instead of using the repeater, usually to talk to a nearby "
        "radio when the repeater is not reachable. The channel setting "
        "'Forbid talkaround' blocks that function for the channel. It only "
        "helps when the other station is within direct range.",
    ),
    (
        "Encryption",
        "Encryption scrambles voice so only radios with the same key can "
        "understand it. DM32-CPS supports the codeplug's encryption key slots "
        "(Custom, ARC4, AES128 and AES256) and stores key material unencrypted "
        "in .data files and backups. Amateur radio rules in many countries, "
        "including the United States (FCC 47 CFR §97.113), prohibit "
        "encrypting transmissions to obscure their meaning, so use encryption "
        "only where you are legally permitted.",
    ),
    (
        "APRS",
        "APRS (Automatic Packet Reporting System) sends position, status and "
        "short telemetry messages over radio, usually on 144.390 MHz in North "
        "America. DM32-CPS channels can be configured for receive and/or DMR "
        "digital APRS reporting with one of eight report channel slots. APRS "
        "is separate from voice; check local APRS frequency and path "
        "conventions.",
    ),
    (
        "Read → Edit → Write workflow",
        "DM32-CPS works on a local copy of the codeplug: Read from Radio "
        "downloads it and saves a snapshot, you edit channels and settings "
        "here, then Write to Radio asks for confirmation, writes only changed "
        "pages, and verifies each page read back. Changes are not sent to the "
        "until you write, and Write never touches calibration pages. Keep a "
        "saved .data file as a backup.",
    ),
]


class GlossaryDialog(QDialog):
    """Searchable list of DMR concepts with a text pane."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("DMR Basics")
        self.setMinimumSize(620, 440)
        self.resize(780, 580)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        title = QLabel("DMR Basics")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        subtitle = QLabel(
            "Plain-English explanations of DMR and radio programming terms. "
            "Type in the search box to filter topics."
        )
        subtitle.setObjectName("DialogSubtitle")
        subtitle.setWordWrap(True)
        lay.addWidget(subtitle)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search topics…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search DMR Basics topics")
        lay.addWidget(self.search)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.topic_list = QListWidget()
        self.topic_list.setAccessibleName("DMR Basics topics")
        self.topic_list.setMinimumWidth(200)
        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(False)
        self.view.setAccessibleName("DMR Basics topic text")
        splitter.addWidget(self.topic_list)
        splitter.addWidget(self.view)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        lay.addWidget(splitter, 1)

        for index, (topic, _body) in enumerate(GLOSSARY):
            item = QListWidgetItem(topic)
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.topic_list.addItem(item)

        self.search.textChanged.connect(self._filter)
        self.topic_list.currentRowChanged.connect(self._show_topic)
        if self.topic_list.count():
            self.topic_list.setCurrentRow(0)

    def _filter(self, *_args) -> None:
        needle = self.search.text().strip().casefold()
        current = self.topic_list.currentRow()
        first_visible = None
        current_visible = False
        for row in range(self.topic_list.count()):
            item = self.topic_list.item(row)
            index = int(item.data(Qt.ItemDataRole.UserRole))
            title, body = GLOSSARY[index]
            match = (not needle or needle in title.casefold()
                     or needle in body.casefold())
            item.setHidden(not match)
            if match:
                if first_visible is None:
                    first_visible = row
                if row == current:
                    current_visible = True
        if current_visible:
            self._show_topic(current)
            return
        if first_visible is not None:
            self.topic_list.setCurrentRow(first_visible)
            self._show_topic(first_visible)
            return
        self.topic_list.setCurrentRow(-1)
        self.view.setPlainText("No topics match your search.")

    def _show_topic(self, row: int) -> None:
        if row < 0:
            self.view.clear()
            return
        item = self.topic_list.item(row)
        if item is None or item.isHidden():
            return
        index = int(item.data(Qt.ItemDataRole.UserRole))
        title, body = GLOSSARY[index]
        paragraphs = "".join(
            f"<p>{html.escape(paragraph)}</p>"
            for paragraph in body.split("\n\n")
        )
        self.view.setHtml(
            f"<h3>{html.escape(title)}</h3>{paragraphs}"
        )
