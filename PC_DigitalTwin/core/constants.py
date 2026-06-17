"""
S800 Digital Twin — Constants, character map, LED colors.
Must match Seg7Font[] in main.c exactly for correct 7-segment rendering.
"""

from PyQt5.QtGui import QColor

APP_TITLE = "S800 Smart Networked Clock — Digital Twin"
APP_VERSION = "V1.0"
BAUD_RATE = 115200

# 7-segment font bit patterns — MUST match Seg7Font[] in main.c exactly
# Bit 0=A(top), 1=B(top-right), 2=C(bottom-right), 3=D(bottom),
#     4=E(bottom-left), 5=F(top-left), 6=G(middle)
CHAR_MAP = {
    '0': 0x3F, '1': 0x06, '2': 0x5B, '3': 0x4F, '4': 0x66,
    '5': 0x6D, '6': 0x7D, '7': 0x07, '8': 0x7F, '9': 0x6F,
    'A': 0x77, 'B': 0x7C, 'C': 0x39, 'D': 0x5E, 'E': 0x79,
    'F': 0x71, 'G': 0x3D, 'H': 0x76, 'I': 0x0F, 'J': 0x0E,
    'K': 0x75, 'L': 0x38, 'M': 0x37, 'N': 0x54, 'O': 0x5C,
    'P': 0x73, 'Q': 0x67, 'R': 0x31, 'S': 0x49, 'T': 0x78,
    'U': 0x3E, 'V': 0x1C, 'W': 0x7E, 'X': 0x64, 'Y': 0x6E,
    'Z': 0x59, '_': 0x00, ' ': 0x00,
}

# LED colors (in bright state) — matches §11 (req1.txt):
# LED0=heartbeat, LED1=alarm, LED2=edit, LED3=UART, LED4=sunny, LED5=rain/snow, LED6=hot, LED7=NTP
LED_COLORS_BRIGHT = [
    QColor("#00FF00"),  # LED0: heartbeat green
    QColor("#FF3030"),  # LED1: alarm enable/ringing red
    QColor("#FFDD00"),  # LED2: edit mode yellow
    QColor("#00DDFF"),  # LED3: UART RX/TX cyan
    QColor("#FFAA00"),  # LED4: weather sunny orange
    QColor("#4488FF"),  # LED5: rain/snow blue (1Hz breathing)
    QColor("#FF4444"),  # LED6: high temp red
    QColor("#AA44FF"),  # LED7: NTP sync purple
]

LED_LABELS = [
    "HRT", "ALM", "EDIT", "UART", "SUN", "RAIN", "HOT", "NTP"
]

KEY_LABELS = [
    ("FUNC", "K1"), ("SHIFT", "K2"), ("ADD", "K3"), ("SAVE", "K4"),
    ("DISP", "K5"), ("SPEED", "K6"), ("FORMAT", "K7"), ("EXT", "K8"),
]
