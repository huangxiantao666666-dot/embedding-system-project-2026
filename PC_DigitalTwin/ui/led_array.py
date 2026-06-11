"""
LED Array Widget — renders 8 LEDs as colored circles with labels.
Matches the S800 board's 8 physical LEDs.
"""

from PyQt5.QtWidgets import QWidget
from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QPainter, QColor, QFont, QRadialGradient

from core.constants import LED_COLORS_BRIGHT, LED_LABELS


class LedArray(QWidget):
    """Renders 8 LEDs as colored circles with labels."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = 0x00
        self._night_mode = False
        self.setMinimumSize(480, 56)
        self.setMaximumHeight(70)

    def update_leds(self, state):
        self._state = state & 0xFF
        self.update()

    def set_night(self, night):
        if self._night_mode != night:
            self._night_mode = night
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        spacing = w / 8
        r = min(spacing * 0.30, 17)

        font = QFont("Consolas", 7)
        painter.setFont(font)

        for i in range(8):
            led_on = bool(self._state & (1 << i))
            if self._night_mode and i != 0:
                led_on = False

            cx = spacing * i + spacing / 2
            cy = h * 0.38
            label_y = h * 0.78

            bright = LED_COLORS_BRIGHT[i]
            if led_on:
                color = bright
                glow = QRadialGradient(cx, cy, r * 2.8)
                glow.setColorAt(0, QColor(bright.red(), bright.green(), bright.blue(), 160))
                glow.setColorAt(0.4, QColor(bright.red(), bright.green(), bright.blue(), 80))
                glow.setColorAt(1, QColor(0, 0, 0, 0))
                painter.setBrush(glow)
            else:
                color = QColor(bright.red() // 5, bright.green() // 5, bright.blue() // 5)
                painter.setBrush(color)

            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(cx, cy), r, r)

            # Inner highlight
            if led_on:
                painter.setBrush(QColor(255, 255, 255, 100))
                painter.drawEllipse(QPointF(cx - r*0.25, cy - r*0.25), r*0.4, r*0.4)

            # Label
            painter.setPen(QColor("#CCCCCC"))
            painter.drawText(QRectF(cx - spacing/2 + 2, label_y, spacing - 4, h - label_y),
                             Qt.AlignHCenter | Qt.AlignTop, LED_LABELS[i])
