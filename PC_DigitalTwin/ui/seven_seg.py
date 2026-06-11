"""
7-Segment Display Widget — renders 8 digits using QPainter polygons.
Segment geometry matches the S800 board's physical 7-segment layout.
"""

from PyQt5.QtWidgets import QWidget
from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QPainter, QColor, QPolygonF

from core.constants import CHAR_MAP


class SevenSegDisplay(QWidget):
    """Renders 8 digits of 7-segment display using QPainter polygons."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._chars = "________"
        self._dp_flags = 0x00
        self._night_mode = False
        self.setMinimumSize(520, 90)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(),
                           self.sizePolicy().verticalPolicy())

    def update_display(self, chars, dp_hex):
        self._chars = (chars[:8] + "________")[:8]
        try:
            self._dp_flags = int(dp_hex, 16) & 0xFF
        except ValueError:
            self._dp_flags = 0x00
        self.repaint()

    def set_night(self, night):
        if self._night_mode != night:
            self._night_mode = night
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        num_digits = 4 if self._night_mode else 8
        digit_w = w / num_digits
        margin_x = digit_w * 0.06
        margin_y = h * 0.06
        cell_w = digit_w - 2 * margin_x
        cell_h = h - 2 * margin_y

        for i in range(num_digits):
            rx = margin_x + i * digit_w
            cell_rect = QRectF(rx, margin_y, cell_w, cell_h)
            char = self._chars[i] if i < len(self._chars) else '_'
            dp_on = bool(self._dp_flags & (1 << i))
            self._paint_digit(painter, cell_rect, char, dp_on)

    def _paint_digit(self, painter, rect, char, dp_on):
        seg_bits = CHAR_MAP.get(char.upper(), 0x00)
        seg_on = QColor("#FF2020")
        seg_off = QColor("#180000")

        w, h = rect.width(), rect.height()
        x, y = rect.x(), rect.y()
        hs = h * 0.055
        vs = w * 0.045
        gap = vs * 0.6

        segs = {
            'A': [(x + vs + gap, y),
                  (x + w - vs - gap, y),
                  (x + w - vs - 2*gap, y + hs),
                  (x + vs + 2*gap, y + hs)],
            'B': [(x + w - vs, y + gap),
                  (x + w, y + vs + gap),
                  (x + w, y + h/2 - gap),
                  (x + w - vs, y + h/2 - 2*gap)],
            'C': [(x + w - vs, y + h/2 + 2*gap),
                  (x + w, y + h/2 + gap),
                  (x + w, y + h - vs - gap),
                  (x + w - vs, y + h - gap)],
            'D': [(x + vs + 2*gap, y + h - hs),
                  (x + w - vs - 2*gap, y + h - hs),
                  (x + w - vs - gap, y + h),
                  (x + vs + gap, y + h)],
            'E': [(x, y + h/2 + gap),
                  (x + vs, y + h/2 + 2*gap),
                  (x + vs, y + h - gap),
                  (x, y + h - vs - gap)],
            'F': [(x, y + vs + gap),
                  (x + vs, y + gap),
                  (x + vs, y + h/2 - 2*gap),
                  (x, y + h/2 - gap)],
            'G': [(x + vs + gap, y + h/2 - hs/2),
                  (x + w - vs - gap, y + h/2 - hs/2),
                  (x + w - vs - 2*gap, y + h/2 + hs/2),
                  (x + vs + 2*gap, y + h/2 + hs/2)],
        }

        seg_order = ['A', 'B', 'C', 'D', 'E', 'F', 'G']
        for idx, name in enumerate(seg_order):
            pts = segs[name]
            poly = QPolygonF([QPointF(px, py) for px, py in pts])
            color = seg_on if (seg_bits >> idx) & 1 else seg_off
            painter.setBrush(color)
            painter.setPen(Qt.NoPen)
            painter.drawPolygon(poly)

        # Decimal point
        dp_x = x + w + w * 0.04
        dp_y = y + h * 0.85
        dp_r = hs * 0.85
        dp_color = seg_on if dp_on else seg_off
        painter.setBrush(dp_color)
        painter.drawEllipse(QPointF(dp_x, dp_y), dp_r, dp_r)
