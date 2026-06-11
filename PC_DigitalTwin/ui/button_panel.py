"""
Virtual Button Panel — K1-K8 grid + USER1/USER2 buttons.
Clicking a virtual button emits key_pressed(name), which the main window
forwards to the board as *SET:KEY <name>.
"""

from PyQt5.QtWidgets import QWidget, QPushButton, QVBoxLayout, QHBoxLayout, QGridLayout
from PyQt5.QtCore import pyqtSignal

from core.constants import KEY_LABELS


class ButtonPanel(QWidget):
    """K1-K8 grid + USER1/USER2 virtual buttons."""
    key_pressed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(6)

        # K1-K8 in 2x4 grid
        grid = QGridLayout()
        grid.setSpacing(4)
        for idx, (name, pos) in enumerate(KEY_LABELS):
            btn = QPushButton(f"{pos}\n{name}")
            btn.setMinimumHeight(48)
            btn.setStyleSheet(
                "QPushButton {"
                "  font-weight: bold; font-size: 10pt;"
                "  background-color: #3a3a5a; color: #ddd;"
                "  border: 2px solid #555; border-radius: 6px;"
                "  padding: 4px;"
                "}"
                "QPushButton:hover { background-color: #4a4a7a; }"
                "QPushButton:pressed { background-color: #6a6aaa; border-color: #888; }"
            )
            btn.clicked.connect(lambda checked, n=name: self._on_click(n))
            grid.addWidget(btn, idx // 4, idx % 4)
        layout.addLayout(grid)

        # USER1 / USER2 row
        row = QHBoxLayout()
        row.setSpacing(8)
        for uname in ("USER1", "USER2"):
            btn = QPushButton(uname)
            btn.setMinimumHeight(36)
            btn.setStyleSheet(
                "QPushButton {"
                "  font-weight: bold; font-size: 9pt;"
                "  background-color: #444444; color: #ccc;"
                "  border: 2px solid #666; border-radius: 5px;"
                "  padding: 4px 12px;"
                "}"
                "QPushButton:hover { background-color: #555555; }"
                "QPushButton:pressed { background-color: #777777; border-color: #999; }"
            )
            btn.clicked.connect(lambda checked, n=uname: self._on_click(n))
            row.addWidget(btn)
        layout.addLayout(row)

    def _on_click(self, name):
        self.key_pressed.emit(name)
