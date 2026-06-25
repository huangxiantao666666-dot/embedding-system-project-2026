"""
Get Info Panel — static display of *GET responses.
Shows TIME, DATE, ALARM, DISPLAY, FORMAT without scrolling away.
"""

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                             QLabel, QPushButton, QFrame, QGridLayout)
from PyQt5.QtCore import Qt, pyqtSignal


class GetInfoPanel(QWidget):
    """Static panel showing latest *GET query results."""

    refresh_requested = pyqtSignal()  # emitted when "Refresh" clicked

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)

        # Title
        title = QLabel("GET Info")
        title.setStyleSheet("font-weight: bold; color: #333; font-size: 10pt;")
        layout.addWidget(title)

        # Separator
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #CCC;")
        layout.addWidget(line)

        # Info grid
        grid = QGridLayout()
        grid.setVerticalSpacing(3)
        grid.setHorizontalSpacing(8)

        fields = [
            ("TIME:",    "_time"),
            ("DATE:",    "_date"),
            ("ALARM:",   "_alarm"),
            ("DISPLAY:", "_disp"),
            ("FORMAT:",  "_fmt"),
        ]
        for row, (label_text, attr) in enumerate(fields):
            lbl = QLabel(label_text)
            lbl.setStyleSheet("color: #666; font-weight: bold; font-size: 9pt;")
            val = QLabel("--")
            val.setStyleSheet(
                "color: #222; font-size: 9pt; font-family: 'Consolas', monospace;"
                "background: #F5F5F5; padding: 2px 6px; border-radius: 3px;"
            )
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(lbl, row, 0)
            grid.addWidget(val, row, 1)
            setattr(self, attr, val)

        layout.addLayout(grid)
        layout.addStretch()

        # Refresh button
        btn_row = QHBoxLayout()
        refresh_btn = QPushButton("Refresh All")
        refresh_btn.clicked.connect(self.refresh_requested.emit)
        refresh_btn.setStyleSheet(
            "QPushButton { padding: 4px 12px; background: #4A90D9; color: white;"
            "border: none; border-radius: 3px; font-weight: bold; }"
            "QPushButton:hover { background: #357ABD; }"
        )
        refresh_btn.setToolTip("Send *GET:TIME, *GET:DATE, *GET:ALARM, "
                               "*GET:DISPLAY, *GET:FORMAT")
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

    def set_time(self, h, m, s):
        self._time.setText(f"{h:02d}:{m:02d}:{s:02d}")

    def set_date(self, y, m, d):
        self._date.setText(f"{y:04d}-{m:02d}-{d:02d}")

    def set_alarm(self, h, m, s):
        self._alarm.setText(f"{h:02d}:{m:02d}:{s:02d}")

    def set_alarm_off(self):
        self._alarm.setText("OFF")
        self._alarm.setStyleSheet(
            "color: #999; font-size: 9pt; font-family: 'Consolas', monospace;"
            "background: #F5F5F5; padding: 2px 6px; border-radius: 3px;"
        )

    def set_display(self, on):
        self._disp.setText("ON" if on else "OFF")

    def set_format(self, fmt):
        self._fmt.setText(fmt)
