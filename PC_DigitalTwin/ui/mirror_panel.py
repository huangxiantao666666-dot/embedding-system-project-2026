"""
Digital Twin Mirror Panel — combines 7SEG + LED + Buttons into one panel.
This is the core "mirror" that visually replicates the S800 board's front panel.
"""

from datetime import datetime

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                             QLabel, QFrame)
from PyQt5.QtCore import pyqtSignal

from .seven_seg import SevenSegDisplay
from .led_array import LedArray
from .button_panel import ButtonPanel


class MirrorPanel(QWidget):
    """Digital twin mirror: 8x7SEG + 8xLED + 8xButtons + USER1/USER2."""
    key_pressed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Title + sync status
        hdr = QHBoxLayout()
        title = QLabel("Digital Twin — S800 Mirror")
        title.setStyleSheet("font-weight: bold; font-size: 12pt; color: #888;")
        hdr.addWidget(title)
        hdr.addStretch()
        self._sync_label = QLabel("Waiting for heartbeat...")
        self._sync_label.setStyleSheet("font-size: 8pt; color: #FF6666;")
        hdr.addWidget(self._sync_label)
        layout.addLayout(hdr)

        # 7-Segment Display
        seg_frame = QFrame()
        seg_frame.setFrameStyle(QFrame.Box | QFrame.Plain)
        seg_frame.setStyleSheet(
            "QFrame { background-color: #0a0a0a; border: 2px solid #333; border-radius: 6px; }")
        seg_layout = QVBoxLayout(seg_frame)
        seg_layout.setContentsMargins(4, 4, 4, 4)
        self.seven_seg = SevenSegDisplay()
        seg_layout.addWidget(self.seven_seg)
        layout.addWidget(seg_frame)

        # LEDs
        led_frame = QFrame()
        led_frame.setFrameStyle(QFrame.Box | QFrame.Plain)
        led_frame.setStyleSheet(
            "QFrame { background-color: #111118; border: 2px solid #333; border-radius: 6px; }")
        led_layout = QVBoxLayout(led_frame)
        led_layout.setContentsMargins(4, 2, 4, 2)
        self.led_array = LedArray()
        led_layout.addWidget(self.led_array)
        layout.addWidget(led_frame)

        # Buttons
        btn_frame = QFrame()
        btn_frame.setFrameStyle(QFrame.Box | QFrame.Plain)
        btn_frame.setStyleSheet(
            "QFrame { background-color: #16162a; border: 2px solid #333; border-radius: 6px; }")
        btn_layout = QVBoxLayout(btn_frame)
        btn_layout.setContentsMargins(4, 4, 4, 4)
        self.button_panel = ButtonPanel()
        self.button_panel.key_pressed.connect(self.key_pressed.emit)
        btn_layout.addWidget(self.button_panel)
        layout.addWidget(btn_frame)

    def update_display(self, chars, dp_hex):
        self.seven_seg.update_display(chars, dp_hex)
        now = datetime.now().strftime("%H:%M:%S")
        self._sync_label.setText(f"DISP @ {now}")
        self._sync_label.setStyleSheet("font-size: 8pt; color: #66FF66;")

    def update_leds(self, state):
        self.led_array.update_leds(state)

    def set_night(self, night):
        self.seven_seg.set_night(night)
        self.led_array.set_night(night)

    def highlight_button(self, name):
        self.button_panel.highlight_button(name)
