"""
Control Panel — tabbed interface for all serial commands.

Tabs:
  Time/Date — *SET:DATE, *SET:TIME, *SET:ALARM, *GET:* buttons
  Display   — *SET:DISPLAY, *SET:FORMAT, *SET:MODE, *SET:MSG
  System    — PING/RST, NTP sync, Auto Day/Night, Weather, Virtual keys
  Abbrev    — Abbreviation demo, case-mixing demo
  Stats     — E4 data visualization (Matplotlib charts + event log)
"""

from PyQt5.QtWidgets import (
    QWidget, QTabWidget, QGroupBox, QVBoxLayout, QHBoxLayout,
    QGridLayout, QPushButton, QLabel, QLineEdit, QComboBox,
    QCheckBox, QTextEdit, QFileDialog, QMessageBox
)
from PyQt5.QtCore import Qt, pyqtSignal

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
from matplotlib.figure import Figure


class ControlPanel(QTabWidget):
    """Control panel with tabs for all serial commands."""
    command_request = pyqtSignal(str)
    ntp_sync_requested = pyqtSignal(str)
    auto_dn_toggled = pyqtSignal(bool)
    voice_test_requested = pyqtSignal()
    weather_requested = pyqtSignal()

    def __init__(self, parent=None, stats_logger=None):
        super().__init__(parent)
        self._stats_logger = stats_logger
        self.setStyleSheet(
            "QTabWidget::pane { border: 1px solid #444; background-color: #1a1a2e; }"
            "QTabBar::tab { padding: 6px 12px; background: #222240; color: #aaa; }"
            "QTabBar::tab:selected { background: #333370; color: #fff; }"
        )
        self._setup_time_tab()
        self._setup_display_tab()
        self._setup_system_tab()
        self._setup_abbrev_tab()
        self._setup_stats_tab()

    def _make_group(self, title, layout=None):
        group = QGroupBox(title)
        group.setStyleSheet(
            "QGroupBox { font-weight: bold; color: #bbc; border: 1px solid #555;"
            "  border-radius: 4px; margin-top: 12px; padding: 20px 8px 8px 8px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }"
        )
        if layout:
            group.setLayout(layout)
        return group

    def _make_input(self, placeholder, width=72):
        inp = QLineEdit()
        inp.setPlaceholderText(placeholder)
        inp.setMaximumWidth(width)
        inp.setMinimumHeight(26)
        inp.setStyleSheet(
            "QLineEdit { background: #222; color: #ff0; border: 1px solid #555;"
            "  padding: 4px 8px; font-family: Consolas; font-size: 10pt; }"
        )
        return inp

    def _make_btn(self, text, cmd, tooltip=None):
        btn = QPushButton(text)
        if tooltip:
            btn.setToolTip(tooltip)
        btn.setMinimumHeight(26)
        btn.setStyleSheet(
            "QPushButton { background-color: #2a2a55; color: #ddd;"
            "  border: 1px solid #555; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #3a3a77; }"
            "QPushButton:pressed { background-color: #4a4a99; }"
        )
        if cmd:
            full_cmd = cmd if cmd.endswith('\r\n') else cmd + '\r\n'
            btn.clicked.connect(lambda checked, c=full_cmd: self.command_request.emit(c))
        return btn

    # =========================================================================
    # Time/Date Tab
    # =========================================================================

    def _setup_time_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        # --- *SET:DATE ---
        date_layout = QVBoxLayout()
        date_layout.setSpacing(4)

        date_combo = QComboBox()
        date_combo.setStyleSheet("QComboBox { background: #222; color: #ddd; }")
        date_combos = [
            ("Full: YEAR MONTH DATE 2026 06 01",
             "*SET:DATE YEAR MONTH DATE 2026 06 01"),
            ("Year+Month: YEAR MONTH 2026 06",
             "*SET:DATE YEAR MONTH 2026 06"),
            ("Month+Date: MONTH DATE 06 01",
             "*SET:DATE MONTH DATE 06 01"),
            ("Positional: 2026 06 01",
             "*SET:DATE 2026 06 01"),
        ]
        for label, cmd in date_combos:
            date_combo.addItem(label, cmd)
        date_layout.addWidget(QLabel("Preset dropdown:"))
        date_layout.addWidget(date_combo)
        btn_row = QHBoxLayout()
        send_date_preset = QPushButton("Send Preset")
        send_date_preset.setMinimumHeight(26)
        send_date_preset.setStyleSheet(
            "QPushButton { background-color: #2a2a55; color: #ddd;"
            "  border: 1px solid #555; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #3a3a77; }"
        )
        send_date_preset.clicked.connect(
            lambda: self.command_request.emit(date_combo.currentData() + '\r\n'))
        btn_row.addWidget(send_date_preset)
        date_layout.addLayout(btn_row)

        date_man_layout = QHBoxLayout()
        date_man_layout.addWidget(QLabel("Custom: Y="))
        self._date_y = self._make_input("2026", 64)
        date_man_layout.addWidget(self._date_y)
        date_man_layout.addWidget(QLabel("M="))
        self._date_m = self._make_input("06", 52)
        date_man_layout.addWidget(self._date_m)
        date_man_layout.addWidget(QLabel("D="))
        self._date_d = self._make_input("01", 52)
        date_man_layout.addWidget(self._date_d)
        send_custom_date = QPushButton("Send Custom")
        send_custom_date.setMinimumHeight(26)
        send_custom_date.setStyleSheet(
            "QPushButton { background-color: #2a5a2a; color: #ddd;"
            "  border: 1px solid #585; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #3a7a3a; }"
        )
        send_custom_date.clicked.connect(self._send_custom_date)
        date_man_layout.addWidget(send_custom_date)
        date_man_layout.addStretch()
        date_layout.addLayout(date_man_layout)

        layout.addWidget(self._make_group("*SET:DATE", date_layout))

        # --- *SET:TIME ---
        time_layout = QVBoxLayout()
        time_layout.setSpacing(4)
        time_combo = QComboBox()
        time_combo.setStyleSheet("QComboBox { background: #222; color: #ddd; }")
        time_combos = [
            ("Full: HOUR MIN SEC 12 30 45",
             "*SET:TIME HOUR MIN SEC 12 30 45"),
            ("Hour+Min: HOUR MIN 12 30",
             "*SET:TIME HOUR MIN 12 30"),
            ("Hour+Sec: HOUR SEC 12 45",
             "*SET:TIME HOUR SEC 12 45"),
        ]
        for label, cmd in time_combos:
            time_combo.addItem(label, cmd)
        time_layout.addWidget(QLabel("Preset dropdown:"))
        time_layout.addWidget(time_combo)
        btn_row2 = QHBoxLayout()
        send_time_preset = QPushButton("Send Preset")
        send_time_preset.setMinimumHeight(26)
        send_time_preset.setStyleSheet(
            "QPushButton { background-color: #2a2a55; color: #ddd;"
            "  border: 1px solid #555; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #3a3a77; }"
        )
        send_time_preset.clicked.connect(
            lambda: self.command_request.emit(time_combo.currentData() + '\r\n'))
        btn_row2.addWidget(send_time_preset)
        time_layout.addLayout(btn_row2)

        time_man_layout = QHBoxLayout()
        time_man_layout.addWidget(QLabel("Custom: H="))
        self._time_h = self._make_input("12", 52)
        time_man_layout.addWidget(self._time_h)
        time_man_layout.addWidget(QLabel("M="))
        self._time_m = self._make_input("30", 52)
        time_man_layout.addWidget(self._time_m)
        time_man_layout.addWidget(QLabel("S="))
        self._time_s = self._make_input("45", 52)
        time_man_layout.addWidget(self._time_s)
        send_custom_time = QPushButton("Send Custom")
        send_custom_time.setMinimumHeight(26)
        send_custom_time.setStyleSheet(
            "QPushButton { background-color: #2a5a2a; color: #ddd;"
            "  border: 1px solid #585; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #3a7a3a; }"
        )
        send_custom_time.clicked.connect(self._send_custom_time)
        time_man_layout.addWidget(send_custom_time)
        time_man_layout.addStretch()
        time_layout.addLayout(time_man_layout)

        layout.addWidget(self._make_group("*SET:TIME", time_layout))

        # --- *SET:ALARM ---
        alarm_layout = QVBoxLayout()
        alarm_layout.setSpacing(4)
        alarm_combo = QComboBox()
        alarm_combo.setStyleSheet("QComboBox { background: #222; color: #ddd; }")
        alarm_combos = [
            ("Full: HOUR MIN SEC 07 00 00",
             "*SET:ALARM HOUR MIN SEC 07 00 00"),
            ("Hour+Min: HOUR MIN 07 30",
             "*SET:ALARM HOUR MIN 07 30"),
        ]
        for label, cmd in alarm_combos:
            alarm_combo.addItem(label, cmd)
        alarm_layout.addWidget(QLabel("Preset dropdown:"))
        alarm_layout.addWidget(alarm_combo)
        btn_row3 = QHBoxLayout()
        send_alarm_preset = QPushButton("Send Preset")
        send_alarm_preset.setMinimumHeight(26)
        send_alarm_preset.setStyleSheet(
            "QPushButton { background-color: #2a2a55; color: #ddd;"
            "  border: 1px solid #555; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #3a3a77; }"
        )
        send_alarm_preset.clicked.connect(
            lambda: self.command_request.emit(alarm_combo.currentData() + '\r\n'))
        btn_row3.addWidget(send_alarm_preset)
        alarm_layout.addLayout(btn_row3)

        alarm_man_layout = QHBoxLayout()
        alarm_man_layout.addWidget(QLabel("Custom: H="))
        self._alm_h = self._make_input("07", 52)
        alarm_man_layout.addWidget(self._alm_h)
        alarm_man_layout.addWidget(QLabel("M="))
        self._alm_m = self._make_input("00", 52)
        alarm_man_layout.addWidget(self._alm_m)
        alarm_man_layout.addWidget(QLabel("S="))
        self._alm_s = self._make_input("00", 52)
        alarm_man_layout.addWidget(self._alm_s)
        send_custom_alarm = QPushButton("Send Custom")
        send_custom_alarm.setMinimumHeight(26)
        send_custom_alarm.setStyleSheet(
            "QPushButton { background-color: #2a5a2a; color: #ddd;"
            "  border: 1px solid #585; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #3a7a3a; }"
        )
        send_custom_alarm.clicked.connect(self._send_custom_alarm)
        alarm_man_layout.addWidget(send_custom_alarm)
        alarm_man_layout.addStretch()
        alarm_layout.addLayout(alarm_man_layout)

        layout.addWidget(self._make_group("*SET:ALARM", alarm_layout))

        # --- *GET buttons ---
        get_layout = QHBoxLayout()
        for cmd in ["*GET:TIME", "*GET:DATE", "*GET:ALARM", "*GET:DISPLAY", "*GET:FORMAT"]:
            get_layout.addWidget(self._make_btn(cmd, cmd))
        layout.addWidget(self._make_group("*GET Commands", get_layout))

        layout.addStretch()
        self.addTab(tab, "Time/Date")

    def _send_custom_date(self):
        y = self._date_y.text().strip() or self._date_y.placeholderText()
        m = self._date_m.text().strip() or self._date_m.placeholderText()
        d = self._date_d.text().strip() or self._date_d.placeholderText()
        self.command_request.emit(f"*SET:DATE YEAR MONTH DATE {y} {m} {d}\r\n")

    def _send_custom_time(self):
        h = self._time_h.text().strip() or self._time_h.placeholderText()
        m = self._time_m.text().strip() or self._time_m.placeholderText()
        s = self._time_s.text().strip() or self._time_s.placeholderText()
        self.command_request.emit(f"*SET:TIME HOUR MIN SEC {h} {m} {s}\r\n")

    def _send_custom_alarm(self):
        h = self._alm_h.text().strip() or self._alm_h.placeholderText()
        m = self._alm_m.text().strip() or self._alm_m.placeholderText()
        s = self._alm_s.text().strip() or self._alm_s.placeholderText()
        self.command_request.emit(f"*SET:ALARM HOUR MIN SEC {h} {m} {s}\r\n")

    # =========================================================================
    # Display Tab
    # =========================================================================

    def _setup_display_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        disp_layout = QHBoxLayout()
        disp_layout.addWidget(self._make_btn("DISPLAY ON", "*SET:DISPLAY ON"))
        disp_layout.addWidget(self._make_btn("DISPLAY OFF", "*SET:DISPLAY OFF"))
        layout.addWidget(self._make_group("*SET:DISPLAY", disp_layout))

        fmt_layout = QHBoxLayout()
        fmt_layout.addWidget(self._make_btn("FORMAT LEFT", "*SET:FORMAT LEFT"))
        fmt_layout.addWidget(self._make_btn("FORMAT RIGHT", "*SET:FORMAT RIGHT"))
        layout.addWidget(self._make_group("*SET:FORMAT", fmt_layout))

        mode_layout = QHBoxLayout()
        mode_layout.addWidget(self._make_btn("MODE DAY", "*SET:MODE DAY"))
        mode_layout.addWidget(self._make_btn("MODE NIGHT", "*SET:MODE NIGHT"))
        layout.addWidget(self._make_group("*SET:MODE", mode_layout))

        msg_layout = QHBoxLayout()
        self._msg_input = QLineEdit()
        self._msg_input.setPlaceholderText("Enter scroll message text...")
        self._msg_input.setStyleSheet(
            "QLineEdit { background: #222; color: #ddd; border: 1px solid #555; padding: 4px; }"
        )
        self._msg_input.returnPressed.connect(self._send_msg)
        msg_layout.addWidget(self._msg_input)
        msg_send = QPushButton("Send MSG")
        msg_send.setStyleSheet(
            "QPushButton { background-color: #2a2a55; color: #ddd;"
            "  border: 1px solid #555; border-radius: 3px; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #3a3a77; }"
        )
        msg_send.clicked.connect(self._send_msg)
        msg_layout.addWidget(msg_send)
        layout.addWidget(self._make_group("*SET:MSG (Scroll Message)", msg_layout))

        layout.addStretch()
        self.addTab(tab, "Display")

    def _send_msg(self):
        text = self._msg_input.text().strip()
        if text:
            self.command_request.emit(f"*SET:MSG {text}\r\n")
            self._msg_input.clear()

    # =========================================================================
    # System Tab
    # =========================================================================

    def _setup_system_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        # PING + RST
        sys_layout = QHBoxLayout()
        sys_layout.addWidget(self._make_btn("*PING", "*PING"))
        sys_layout.addWidget(self._make_btn("*RST (Reset)", "*RST", "Reset clock to defaults"))
        layout.addWidget(self._make_group("System Commands", sys_layout))

        # NTP Time Sync (E1)
        ntp_layout = QVBoxLayout()
        ntp_row = QHBoxLayout()
        ntp_row.addWidget(QLabel("NTP Server:"))
        self._ntp_combo = QComboBox()
        self._ntp_combo.setStyleSheet("QComboBox { background: #222; color: #ddd; }")
        self._ntp_combo.addItems(["ntp.aliyun.com", "cn.pool.ntp.org", "pool.ntp.org",
                                   "time.windows.com", "time.apple.com"])
        ntp_row.addWidget(self._ntp_combo)
        ntp_layout.addLayout(ntp_row)
        ntp_btn = QPushButton("Sync NTP Time")
        ntp_btn.setMinimumHeight(30)
        ntp_btn.setStyleSheet(
            "QPushButton { background-color: #2a5a5a; color: #ddd; font-weight: bold;"
            "  border: 1px solid #5aa; border-radius: 3px; padding: 6px 16px; }"
            "QPushButton:hover { background-color: #3a7a7a; }"
        )
        ntp_btn.clicked.connect(
            lambda: self.ntp_sync_requested.emit(self._ntp_combo.currentText()))
        ntp_layout.addWidget(ntp_btn)
        ntp_info = QLabel(
            "Click to sync board time from NTP server.\n"
            "USER1 button on board also triggers NTP sync.")
        ntp_info.setStyleSheet("color: #888; font-size: 8pt;")
        ntp_layout.addWidget(ntp_info)
        layout.addWidget(self._make_group("NTP Network Time Sync (E1)", ntp_layout))

        # Voice test (§4.3)
        voice_test_layout = QHBoxLayout()
        test_voice_btn = QPushButton("Test Voice")
        test_voice_btn.setMinimumHeight(28)
        test_voice_btn.setStyleSheet(
            "QPushButton { background-color: #444466; color: #ddd;"
            "  border: 1px solid #668; border-radius: 3px; padding: 4px 14px; }"
            "QPushButton:hover { background-color: #555588; }"
        )
        test_voice_btn.clicked.connect(lambda: self.voice_test_requested.emit())
        voice_test_layout.addWidget(test_voice_btn)
        voice_test_layout.addStretch()
        layout.addWidget(self._make_group("Voice Test (§4.3)", voice_test_layout))

        # Auto Day/Night (E3)
        auto_dn_layout = QVBoxLayout()
        self._auto_dn_cb = QCheckBox("Enable Auto Day/Night Mode")
        self._auto_dn_cb.setStyleSheet(
            "QCheckBox { color: #ddd; font-weight: bold; spacing: 8px; }"
            "QCheckBox::indicator { width: 18px; height: 18px; }"
        )
        self._auto_dn_cb.stateChanged.connect(
            lambda state: self.auto_dn_toggled.emit(state == Qt.Checked))
        auto_dn_layout.addWidget(self._auto_dn_cb)
        auto_dn_info = QLabel(
            "Auto-switches DAY/NIGHT based on Beijing sunrise/sunset times.\n"
            "DAY: full 8-digit display + all LEDs\n"
            "NIGHT: HH.MM only + heartbeat LED only"
        )
        auto_dn_info.setStyleSheet("color: #888; font-size: 8pt;")
        auto_dn_layout.addWidget(auto_dn_info)
        layout.addWidget(self._make_group("Auto Day/Night (E3)", auto_dn_layout))

        # Weather fetch (E2)
        weather_layout = QVBoxLayout()
        weather_btn = QPushButton("Fetch Weather (wttr.in)")
        weather_btn.setMinimumHeight(30)
        weather_btn.setStyleSheet(
            "QPushButton { background-color: #3a5a3a; color: #ddd; font-weight: bold;"
            "  border: 1px solid #5a5; border-radius: 3px; padding: 6px 16px; }"
            "QPushButton:hover { background-color: #4a7a4a; }"
        )
        weather_btn.clicked.connect(lambda: self.weather_requested.emit())
        weather_layout.addWidget(weather_btn)
        weather_info = QLabel(
            "Fetches live weather from wttr.in (Beijing) and sends to board.\n"
            "Board LED5=weather rcvd, LED6=rain/snow, LED7=high temp (>30C).\n"
            "Press USER2 on board to briefly display weather on digital tube."
        )
        weather_info.setStyleSheet("color: #888; font-size: 8pt;")
        weather_layout.addWidget(weather_info)
        layout.addWidget(self._make_group("Weather Fetch (E2)", weather_layout))

        # *SET:KEY grid
        key_group_layout = QVBoxLayout()
        grid = QGridLayout()
        grid.setSpacing(4)
        key_names = ["FUNC", "SHIFT", "ADD", "SAVE", "DISP", "SPEED", "FORMAT", "EXT",
                     "USER1", "USER2"]
        for idx, name in enumerate(key_names):
            btn = self._make_btn(name, f"*SET:KEY {name}")
            grid.addWidget(btn, idx // 5, idx % 5)
        key_group_layout.addLayout(grid)
        layout.addWidget(self._make_group("*SET:KEY (Virtual Buttons)", key_group_layout))

        layout.addStretch()
        self.addTab(tab, "System")

    # =========================================================================
    # Abbrev Tab
    # =========================================================================

    def _setup_abbrev_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        abbrev_layout = QVBoxLayout()
        abbrev_layout.addWidget(QLabel(
            "Enter abbreviated command (e.g., *SET:FOR L for *SET:FORMAT LEFT):"
        ))
        abbrev_input = QLineEdit()
        abbrev_input.setPlaceholderText("e.g., *SET:FOR L  or  *SET:DIS O")
        abbrev_input.setStyleSheet(
            "QLineEdit { background: #222; color: #ddd; border: 1px solid #555; padding: 4px; }"
        )
        abbrev_input.returnPressed.connect(
            lambda: self.command_request.emit(abbrev_input.text() + '\r\n')
        )
        abbrev_layout.addWidget(abbrev_input)
        send_abbrev = self._make_btn("Send Abbreviated", "")
        send_abbrev.clicked.connect(
            lambda: self.command_request.emit(abbrev_input.text() + '\r\n')
        )
        abbrev_layout.addWidget(send_abbrev)
        layout.addWidget(self._make_group("Abbreviation Demo", abbrev_layout))

        # Case-mixing demo
        case_layout = QVBoxLayout()
        case_layout.addWidget(QLabel("Click to send mixed-case commands:"))
        case_templates = [
            ("*set:format Left", "*set:format Left"),
            ("*Set:Mode Day", "*Set:Mode Day"),
            ("*ping", "*ping"),
            ("*get:time", "*get:time"),
            ("*SET:DISPLAY on", "*SET:DISPLAY on"),
            ("*set:MSG Hello", "*set:MSG Hello"),
        ]
        for label, cmd in case_templates:
            case_layout.addWidget(self._make_btn(label, cmd))
        layout.addWidget(self._make_group("Case-Mixing Demo", case_layout))

        layout.addStretch()
        self.addTab(tab, "Abbrev")

    # =========================================================================
    # Stats Tab (E4)
    # =========================================================================

    def _setup_stats_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        refresh_layout = QHBoxLayout()
        refresh_btn = QPushButton("Refresh Statistics")
        refresh_btn.setMinimumHeight(28)
        refresh_btn.setStyleSheet(
            "QPushButton { background-color: #444466; color: #ddd;"
            "  border: 1px solid #668; border-radius: 3px; padding: 4px 14px; }"
            "QPushButton:hover { background-color: #555588; }"
        )

        export_btn = QPushButton("Export CSV")
        export_btn.setMinimumHeight(28)
        export_btn.setStyleSheet(
            "QPushButton { background-color: #445544; color: #ddd;"
            "  border: 1px solid #585; border-radius: 3px; padding: 4px 14px; }"
            "QPushButton:hover { background-color: #557755; }"
        )

        self._stats_info = QLabel("No data yet — connect board to collect events.")
        self._stats_info.setStyleSheet("color: #aaa; font-size: 9pt; padding: 4px;")

        refresh_layout.addWidget(refresh_btn)
        refresh_layout.addWidget(export_btn)
        refresh_layout.addStretch()
        layout.addLayout(refresh_layout)
        layout.addWidget(self._stats_info)

        # Chart: alarm distribution by hour
        self._stats_figure = Figure(figsize=(5, 3.2), dpi=80)
        self._stats_figure.set_facecolor('#1a1a2e')
        self._stats_canvas = FigureCanvasQTAgg(self._stats_figure)
        self._stats_canvas.setMinimumHeight(260)
        layout.addWidget(self._stats_canvas)

        # Event log table
        self._stats_table = QTextEdit()
        self._stats_table.setReadOnly(True)
        self._stats_table.setMinimumHeight(150)
        self._stats_table.setStyleSheet(
            "QTextEdit { background: #111122; color: #bbc; font-size: 8pt;"
            "  font-family: 'Consolas', 'Courier New', monospace; border: 1px solid #444; }"
        )
        layout.addWidget(self._stats_table)

        refresh_btn.clicked.connect(self._refresh_stats)
        export_btn.clicked.connect(self._export_stats)

        self.addTab(tab, "Stats (E4)")

    def _refresh_stats(self):
        if self._stats_logger is None:
            return
        counts = self._stats_logger.get_counts()
        alarm_hours = self._stats_logger.get_alarm_hours()
        total = sum(counts.values())
        if total == 0:
            self._stats_info.setText("No events logged yet.")
            self._stats_figure.clear()
            self._stats_canvas.draw()
            self._stats_table.clear()
            return

        self._stats_info.setText(
            f"Total events: {total}  |  " +
            "  ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
        )

        self._stats_figure.clear()
        ax = self._stats_figure.add_subplot(111)
        ax.set_facecolor('#1a1a2e')
        ax.tick_params(colors='#aaa', labelsize=8)
        ax.spines['bottom'].set_color('#444')
        ax.spines['left'].set_color('#444')
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        ax.set_title("Alarm Distribution by Hour", color='#ddd', fontsize=10)
        ax.set_xlabel("Hour", color='#aaa', fontsize=8)
        ax.set_ylabel("Count", color='#aaa', fontsize=8)

        if alarm_hours:
            hours = [h for h, _ in alarm_hours]
            values = [v for _, v in alarm_hours]
            bars = ax.bar(hours, values, color='#CC4444', alpha=0.8, width=0.8)
            ax.set_xticks(range(0, 24))
            ax.set_xticklabels([f"{h:02d}" for h in range(0, 24)], fontsize=6)
            for bar, val in zip(bars, values):
                if val > 0:
                    ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.1,
                            str(val), ha='center', va='bottom', color='#ccc', fontsize=7)
        else:
            ax.text(0.5, 0.5, "No alarm data yet",
                    transform=ax.transAxes, ha='center', va='center', color='#666')

        self._stats_figure.tight_layout()
        self._stats_canvas.draw()

        # Recent events log
        recent = self._stats_logger.get_recent(50)
        lines = []
        for ts, etype, cat, data in recent:
            cat_str = f" [{cat}]" if cat else ""
            data_str = f" {data}" if data else ""
            lines.append(f"{ts}  {etype:12s}{cat_str:12s}{data_str}")
        self._stats_table.setPlainText("\n".join(lines))

    def _export_stats(self):
        if self._stats_logger is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export CSV", "s800_stats.csv",
            "CSV Files (*.csv);;All Files (*)"
        )
        if path:
            n = self._stats_logger.export_csv(path)
            QMessageBox.information(self, "Export Done",
                                    f"Exported {n} events to {path}")
