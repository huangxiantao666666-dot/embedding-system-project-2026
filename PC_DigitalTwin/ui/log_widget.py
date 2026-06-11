"""
Log Widget — color-coded send/receive log with export.
Color scheme: green=send, white=reply, cyan=event, red=error, yellow=pong.
"""

from datetime import datetime

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                             QTextEdit, QPushButton, QFileDialog)
from PyQt5.QtGui import QColor, QTextCursor


class LogWidget(QWidget):
    """Color-coded send/receive log with export."""

    COLOR_SEND = QColor("#33DD33")
    COLOR_REPLY = QColor("#DDDDDD")
    COLOR_EVENT = QColor("#33CCFF")
    COLOR_ERROR = QColor("#FF4444")
    COLOR_PONG = QColor("#FFDD44")

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._text = QTextEdit()
        self._text.setReadOnly(True)
        self._text.setStyleSheet(
            "QTextEdit {"
            "  background-color: #12122a; color: #ddd;"
            "  font-family: 'Consolas', 'Courier New', monospace;"
            "  font-size: 9pt; border: 1px solid #333;"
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

    def append_recv(self, parsed):
        now = datetime.now().strftime("%H:%M:%S")
        if parsed['type'] == 'event':
            tag, color = "EVNT", self.COLOR_EVENT
        elif parsed['type'] == 'error':
            tag, color = "ERR ", self.COLOR_ERROR
        elif parsed['type'] == 'pong':
            tag, color = "PONG", self.COLOR_PONG
        elif parsed['type'] == 'response':
            tag, color = "RPLY", self.COLOR_REPLY
        else:
            tag, color = "RECV", self.COLOR_REPLY

        self._append_colored(f"[{now}] {tag}: {parsed['raw']}", color)

    def append_send(self, cmd):
        now = datetime.now().strftime("%H:%M:%S")
        self._append_colored(f"[{now}] SEND: {cmd.strip()}", self.COLOR_SEND)

    def append_info(self, msg):
        now = datetime.now().strftime("%H:%M:%S")
        self._append_colored(f"[{now}] INFO: {msg}", QColor("#888888"))

    def _append_colored(self, text, color):
        self._text.setTextColor(color)
        self._text.append(text)
        cursor = self._text.textCursor()
        cursor.movePosition(QTextCursor.End)
        self._text.setTextCursor(cursor)

    def export_log(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Log", "s800_log.txt",
            "Text Files (*.txt);;All Files (*)"
        )
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(self._text.toPlainText())
