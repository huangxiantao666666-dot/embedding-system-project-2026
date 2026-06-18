"""
Log Widget — color-coded send/receive log per §24.
QPlainTextEdit, max 1000 lines, [hh:mm:ss.fff] format.
Color scheme: send=blue, reply=green, event=purple, error=red, pong=yellow.
"""

from datetime import datetime

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                             QPlainTextEdit, QPushButton, QFileDialog)
from PyQt5.QtGui import QColor, QTextCursor, QTextCharFormat


class LogWidget(QWidget):
    """Color-coded send/receive log (§24 compliant)."""

    MAX_LINES = 1000

    COLOR_SEND  = QColor("#2266FF")   # blue   — outgoing command
    COLOR_REPLY = QColor("#22AA22")   # green  — board response
    COLOR_EVENT = QColor("#AA44FF")   # purple — *EVT: events
    COLOR_ERROR = QColor("#EE2222")   # red    — error responses
    COLOR_PONG  = QColor("#DDAA00")   # yellow — *PONG heartbeat

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._text = QPlainTextEdit()
        self._text.setReadOnly(True)
        self._text.setMaximumBlockCount(self.MAX_LINES)
        self._text.setStyleSheet(
            "QPlainTextEdit {"
            "  background-color: #FAFAFA; color: #222;"
            "  font-family: 'Consolas', 'Courier New', monospace;"
            "  font-size: 9pt; border: 1px solid #CCC;"
            "}"
        )
        layout.addWidget(self._text)

        btn_row = QHBoxLayout()
        export_btn = QPushButton("Export Log")
        export_btn.clicked.connect(self.export_log)
        export_btn.setStyleSheet("padding: 4px 12px;")
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self._text.clear)
        clear_btn.setStyleSheet("padding: 4px 12px;")
        btn_row.addWidget(export_btn)
        btn_row.addWidget(clear_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def append_recv(self, parsed):
        now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        if parsed['type'] == 'event':
            arrow, color = "~~", self.COLOR_EVENT
        elif parsed['type'] == 'error':
            arrow, color = "<<", self.COLOR_ERROR
        elif parsed['type'] == 'pong':
            arrow, color = "<<", self.COLOR_PONG
        elif parsed['type'] == 'response':
            arrow, color = "<<", self.COLOR_REPLY
        else:
            arrow, color = "<<", self.COLOR_REPLY

        self._append_colored(f"[{now}] {arrow} {parsed['raw']}", color)

    def append_send(self, cmd):
        now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self._append_colored(f"[{now}] >> {cmd.strip()}", self.COLOR_SEND)

    def append_info(self, msg):
        now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self._append_colored(f"[{now}] -- {msg}", QColor("#999999"))

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _append_colored(self, text, color):
        fmt = QTextCharFormat()
        fmt.setForeground(color)
        cursor = self._text.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(text + "\n", fmt)
        self._text.setTextCursor(cursor)

    def export_log(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Log", "s800_log.txt",
            "Text Files (*.txt);;All Files (*)"
        )
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(self._text.toPlainText())
