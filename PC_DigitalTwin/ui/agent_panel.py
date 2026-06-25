"""
Agent Chat Panel — natural language interface for S800 board control.

Chat-style UI with message bubbles. Agent queries run in a background
thread to keep the GUI responsive.
"""

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QScrollArea, QLabel,
    QLineEdit, QPushButton, QSizePolicy, QApplication,
)
from PyQt5.QtCore import Qt, pyqtSignal, QThread, QSize
from PyQt5.QtGui import QFont


class _WrapLabel(QLabel):
    """QLabel whose sizeHint returns a narrow width, forcing word-wrap to
    calculate correct height from the layout-constrained width."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setMinimumWidth(0)

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def sizeHint(self):
        return QSize(0, super().sizeHint().height())


class _AgentThread(QThread):
    """Run agent.query_with_trace() off the main thread."""
    result_ready = pyqtSignal(object)  # (success: bool, data: trace_list or error_str)

    def __init__(self, agent, text, parent=None):
        super().__init__(parent)
        self._agent = agent
        self._text = text

    def run(self):
        try:
            trace = self._agent.query_with_trace(self._text)
            self.result_ready.emit((True, trace))
        except Exception as e:
            self.result_ready.emit((False, str(e)))


class AgentPanel(QWidget):
    """Chat panel for interacting with the S800 AI agent."""

    agent_query_requested = pyqtSignal(str)

    def __init__(self, agent=None, parent=None):
        super().__init__(parent)
        self._agent = agent
        self._thread = None
        self._thinking = False
        self._thinking_label = None
        self.setMinimumWidth(280)
        self.setMinimumHeight(400)

        self._setup_ui()

    def set_agent(self, agent):
        self._agent = agent
        if agent:
            self._add_system_message("Agent ready. Try: 'set time to 3pm' or 'sync NTP'.")

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header
        header = QLabel("S800 AI Agent")
        header.setAlignment(Qt.AlignCenter)
        header.setStyleSheet(
            "background: #0078D7; color: #FFF; font-weight: bold;"
            " font-size: 11pt; padding: 6px;"
        )
        layout.addWidget(header)

        # Scrollable message area
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setStyleSheet(
            "QScrollArea { background: #FAFAFA; border: none; }"
            "QScrollBar:vertical { width: 8px; background: #F0F0F0; }"
            "QScrollBar::handle:vertical { background: #CCC; border-radius: 4px; }"
        )

        self._msg_container = QWidget()
        self._msg_container.setStyleSheet("background: #FAFAFA;")
        self._msg_layout = QVBoxLayout(self._msg_container)
        self._msg_layout.setAlignment(Qt.AlignTop)
        self._msg_layout.setSpacing(6)
        self._msg_layout.setContentsMargins(8, 8, 8, 8)

        self._scroll.setWidget(self._msg_container)
        layout.addWidget(self._scroll, 1)

        # Input area
        input_layout = QHBoxLayout()
        input_layout.setContentsMargins(6, 4, 6, 6)
        input_layout.setSpacing(6)

        self._input = QLineEdit()
        self._input.setPlaceholderText("Type a command... (e.g., sync NTP)")
        self._input.setMinimumHeight(32)
        self._input.setStyleSheet(
            "QLineEdit { background: #FFF; color: #333; border: 1px solid #CCC;"
            "  border-radius: 4px; padding: 4px 10px; font-size: 10pt; }"
            "QLineEdit:focus { border-color: #0078D7; }"
        )
        self._input.returnPressed.connect(self._send)
        input_layout.addWidget(self._input)

        self._send_btn = QPushButton("Send")
        self._send_btn.setMinimumHeight(32)
        self._send_btn.setMinimumWidth(60)
        self._send_btn.setStyleSheet(
            "QPushButton { background: #0078D7; color: #FFF; font-weight: bold;"
            "  border: 1px solid #005A9E; border-radius: 4px; padding: 4px 14px; }"
            "QPushButton:hover { background: #106EBE; }"
            "QPushButton:disabled { background: #AAA; border-color: #999; }"
        )
        self._send_btn.clicked.connect(self._send)
        input_layout.addWidget(self._send_btn)

        layout.addLayout(input_layout)

        self._add_system_message(
            "Configure DeepSeek API key in .env, then connect to board.\n"
            "Examples: 'set time to 14:30', 'switch to night mode', "
            "'sync NTP from pool.ntp.org'"
        )

    # ------------------------------------------------------------------
    # Message rendering
    # ------------------------------------------------------------------

    def _add_system_message(self, text):
        lbl = _WrapLabel(text)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            "background: #F0F0F0; color: #888; font-size: 8pt;"
            " border-radius: 6px; padding: 6px 10px;"
        )
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._msg_layout.addWidget(lbl)
        self._scroll_to_bottom()

    def _add_user_message(self, text):
        lbl = _WrapLabel(text)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setStyleSheet(
            "background: #0078D7; color: #FFF; font-size: 9pt;"
            " border-radius: 8px; padding: 8px 12px;"
        )
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        container = QHBoxLayout()
        container.addStretch()
        container.addWidget(lbl, 3)
        self._msg_layout.addLayout(container)
        self._scroll_to_bottom()

    def _add_agent_message(self, text):
        lbl = _WrapLabel(text)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setStyleSheet(
            "background: #E8F5E9; color: #2E7D32; font-size: 9pt;"
            " border: 1px solid #C8E6C9; border-radius: 8px; padding: 8px 12px;"
        )
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        container = QHBoxLayout()
        container.addWidget(lbl, 3)
        container.addStretch()
        self._msg_layout.addLayout(container)
        self._scroll_to_bottom()

    def _add_error_message(self, text):
        lbl = _WrapLabel(f"Error: {text}")
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setStyleSheet(
            "background: #FFEBEE; color: #C62828; font-size: 9pt;"
            " border: 1px solid #FFCDD2; border-radius: 8px; padding: 8px 12px;"
        )
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        container = QHBoxLayout()
        container.addWidget(lbl, 3)
        container.addStretch()
        self._msg_layout.addLayout(container)
        self._scroll_to_bottom()

    def _scroll_to_bottom(self):
        vsb = self._scroll.verticalScrollBar()
        vsb.setValue(vsb.maximum())

    # ------------------------------------------------------------------
    # Send / threading
    # ------------------------------------------------------------------

    def _send(self):
        text = self._input.text().strip()
        if not text or self._thinking:
            return
        if self._agent is None:
            self._add_error_message("Agent not configured. Check .env file.")
            return

        self._input.clear()
        self._add_user_message(text)
        self._set_thinking(True)

        self._thread = _AgentThread(self._agent, text)
        self._thread.result_ready.connect(self._on_result)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.start()

    def _on_result(self, result):
        self._set_thinking(False)
        success, data = result
        if not success:
            self._add_error_message(data)
            return
        # data is a trace list: [(kind, detail), ...]
        for kind, detail in data:
            if kind == "thinking":
                self._add_thinking(detail)
            elif kind == "tool_call":
                name, args = detail
                self._add_tool_call(name, args)
            elif kind == "tool_result":
                name, result_text = detail
                self._add_tool_result(name, result_text)
            elif kind == "response":
                self._add_agent_message(detail)

    # ------------------------------------------------------------------
    # Trace entry renderers
    # ------------------------------------------------------------------

    def _add_thinking(self, text):
        lbl = _WrapLabel(text)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setStyleSheet(
            "background: #FFF8E1; color: #795548; font-size: 8pt; font-style: italic;"
            " border: 1px solid #FFE082; border-radius: 6px; padding: 6px 10px;"
        )
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        container = QHBoxLayout()
        container.addWidget(QLabel("Thinking"), 0)
        container.addWidget(lbl, 1)
        self._msg_layout.addLayout(container)
        self._scroll_to_bottom()

    def _add_tool_call(self, name, args):
        args_str = ", ".join(
            f"{k}={v}" for k, v in args.items()
        ) if args else ""
        text = f"{name}({args_str})"
        lbl = _WrapLabel(text)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setStyleSheet(
            "background: #E3F2FD; color: #1565C0; font-size: 8pt;"
            " border: 1px solid #90CAF9; border-radius: 6px;"
            " padding: 5px 10px; font-family: Consolas, monospace;"
        )
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        container = QHBoxLayout()
        container.addWidget(QLabel("Exec"), 0)
        container.addWidget(lbl, 1)
        self._msg_layout.addLayout(container)
        self._scroll_to_bottom()

    def _add_tool_result(self, name, text):
        lbl = _WrapLabel(text)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setStyleSheet(
            "background: #F3F3F3; color: #666; font-size: 8pt;"
            " border: 1px solid #DDD; border-radius: 6px; padding: 4px 10px;"
        )
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        container = QHBoxLayout()
        indent = QLabel("")
        indent.setFixedWidth(20)
        container.addWidget(indent)
        container.addWidget(lbl, 1)
        self._msg_layout.addLayout(container)
        self._scroll_to_bottom()

    def _set_thinking(self, thinking):
        self._thinking = thinking
        self._send_btn.setEnabled(not thinking)
        self._input.setEnabled(not thinking)
        if thinking:
            self._thinking_label = QLabel("Thinking...")
            self._thinking_label.setWordWrap(True)
            self._thinking_label.setStyleSheet(
                "background: #FFF9C4; color: #F57F17; font-size: 8pt;"
                " border-radius: 6px; padding: 4px 10px;"
            )
            self._thinking_label.setAlignment(Qt.AlignCenter)
            self._msg_layout.addWidget(self._thinking_label)
            self._scroll_to_bottom()
        elif self._thinking_label is not None:
            self._thinking_label.deleteLater()
            self._thinking_label = None
