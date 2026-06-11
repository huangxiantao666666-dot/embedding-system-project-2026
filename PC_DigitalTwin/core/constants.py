"""
S800 Digital Twin — Constants, character map, LED colors, sunrise table.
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

# LED colors (in bright state)
LED_COLORS_BRIGHT = [
    QColor("#00FF00"),  # LED0: heartbeat green
    QColor("#FF3030"),  # LED1: alarm enable red
    QColor("#FF3030"),  # LED2: alarm ringing red (blinking)
    QColor("#FFDD00"),  # LED3: edit mode yellow
    QColor("#00DDFF"),  # LED4: UART RX cyan
    QColor("#00DDFF"),  # LED5: UART TX cyan
    QColor("#FF8800"),  # LED6: FORMAT RIGHT orange
    QColor("#FF44FF"),  # LED7: fast scroll magenta
]

LED_LABELS = [
    "HRT", "ALM", "RING", "EDIT", "RX", "TX", "FMT", "SPD"
]

# Beijing sunrise/sunset times (approximate, by month) for auto day/night
# Format: (sunrise_h, sunrise_m, sunset_h, sunset_m)
BEIJING_SUN_TIMES = {
    1: (7, 30, 17, 0), 2: (7, 0, 17, 45), 3: (6, 15, 18, 15),
    4: (5, 30, 18, 45), 5: (4, 55, 19, 15), 6: (4, 45, 19, 45),
    7: (5, 0, 19, 45), 8: (5, 25, 19, 15), 9: (5, 50, 18, 25),
    10: (6, 20, 17, 30), 11: (6, 50, 16, 55), 12: (7, 20, 16, 50),
}

KEY_LABELS = [
    ("FUNC", "K1"), ("SHIFT", "K2"), ("ADD", "K3"), ("SAVE", "K4"),
    ("DISP", "K5"), ("SPEED", "K6"), ("FORMAT", "K7"), ("EXT", "K8"),
]
