"""
7-Segment Display Widget — renders 8 digits using QPainter polygons.
Segment geometry matches the S800 board's physical 7-segment layout.
Supports horizontal mirror mode for "behind the display" viewing.
"""

from PyQt5.QtWidgets import QWidget
from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QPainter, QColor, QPolygonF

from core.constants import CHAR_MAP

# 180-degree rotation: A↔D (top↔bottom), B↔E, C↔F, G stays.
# Seg bits: 0=A, 1=B, 2=C, 3=D, 4=E, 5=F, 6=G
_ROT180_MAP = [
    0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38,
    0x01, 0x09, 0x11, 0x19, 0x21, 0x29, 0x31, 0x39,
    0x02, 0x0A, 0x12, 0x1A, 0x22, 0x2A, 0x32, 0x3A,
    0x03, 0x0B, 0x13, 0x1B, 0x23, 0x2B, 0x33, 0x3B,
    0x04, 0x0C, 0x14, 0x1C, 0x24, 0x2C, 0x34, 0x3C,
    0x05, 0x0D, 0x15, 0x1D, 0x25, 0x2D, 0x35, 0x3D,
    0x06, 0x0E, 0x16, 0x1E, 0x26, 0x2E, 0x36, 0x3E,
    0x07, 0x0F, 0x17, 0x1F, 0x27, 0x2F, 0x37, 0x3F,
    0x40, 0x48, 0x50, 0x58, 0x60, 0x68, 0x70, 0x78,
    0x41, 0x49, 0x51, 0x59, 0x61, 0x69, 0x71, 0x79,
    0x42, 0x4A, 0x52, 0x5A, 0x62, 0x6A, 0x72, 0x7A,
    0x43, 0x4B, 0x53, 0x5B, 0x63, 0x6B, 0x73, 0x7B,
    0x44, 0x4C, 0x54, 0x5C, 0x64, 0x6C, 0x74, 0x7C,
    0x45, 0x4D, 0x55, 0x5D, 0x65, 0x6D, 0x75, 0x7D,
    0x46, 0x4E, 0x56, 0x5E, 0x66, 0x6E, 0x76, 0x7E,
    0x47, 0x4F, 0x57, 0x5F, 0x67, 0x6F, 0x77, 0x7F,
]


def _rot180_seg_bits(bits):
    """180-degree rotate a 7-segment pattern byte (6↔9, etc.)."""
    return _ROT180_MAP[bits & 0x7F]


class SevenSegDisplay(QWidget):
    """Renders 8 digits of 7-segment display using QPainter polygons."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._chars = "________"
        self._dp_flags = 0x00
        self._night_mode = False
        self._mirror = False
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

    def set_mirror(self, mirror):
        if self._mirror != mirror:
            self._mirror = mirror
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        num_digits = 8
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
        if self._mirror:
            seg_bits = _rot180_seg_bits(seg_bits)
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
