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
    QCheckBox, QTextEdit, QFileDialog, QMessageBox, QScrollArea,
    QSizePolicy
)
from PyQt5.QtCore import Qt, pyqtSignal, QTimer

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
from matplotlib.figure import Figure


class ControlPanel(QTabWidget):
    """Control panel with tabs for all serial commands."""
    command_request = pyqtSignal(str)
    ntp_sync_requested = pyqtSignal(str)
    auto_dn_toggled = pyqtSignal(bool)
    sun_query_requested = pyqtSignal()
    voice_test_requested = pyqtSignal()
    weather_requested = pyqtSignal()

    def __init__(self, parent=None, stats_logger=None):
        super().__init__(parent)
        self._stats_logger = stats_logger
        self.setStyleSheet(
            "QTabWidget::pane { border: 1px solid #CCC; background-color: #F5F5F5; }"
            "QTabBar::tab { padding: 6px 12px; background: #DDD; color: #555; }"
            "QTabBar::tab:selected { background: #0078D7; color: #FFF; }"
        )
        self._setup_time_tab()
        self._setup_display_tab()
        self._setup_system_tab()
        self._setup_abbrev_tab()
        self._setup_stats_tab()

    def _make_group(self, title, layout=None):
        group = QGroupBox(title)
        group.setStyleSheet(
            "QGroupBox { font-weight: bold; color: #555; border: 1px solid #CCC;"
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
            "QLineEdit { background: #FFF; color: #333; border: 1px solid #BBB;"
            "  padding: 4px 8px; font-family: Consolas; font-size: 10pt; }"
        )
        return inp

    def _make_btn(self, text, cmd, tooltip=None):
        btn = QPushButton(text)
        if tooltip:
            btn.setToolTip(tooltip)
        btn.setMinimumHeight(26)
        btn.setStyleSheet(
            "QPushButton { background-color: #E8E8E8; color: #333;"
            "  border: 1px solid #BBB; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #DDD; }"
            "QPushButton:pressed { background-color: #CCC; }"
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
        date_combo.setStyleSheet("QComboBox { background: #FFF; color: #333; border: 1px solid #BBB; }")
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
            "QPushButton { background-color: #E8E8E8; color: #333;"
            "  border: 1px solid #BBB; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #DDD; }"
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
            "QPushButton { background-color: #D4EDDA; color: #155724;"
            "  border: 1px solid #28A745; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #C3E6CB; }"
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
        time_combo.setStyleSheet("QComboBox { background: #FFF; color: #333; border: 1px solid #BBB; }")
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
            "QPushButton { background-color: #E8E8E8; color: #333;"
            "  border: 1px solid #BBB; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #DDD; }"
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
            "QPushButton { background-color: #D4EDDA; color: #155724;"
            "  border: 1px solid #28A745; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #C3E6CB; }"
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
        alarm_combo.setStyleSheet("QComboBox { background: #FFF; color: #333; border: 1px solid #BBB; }")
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
            "QPushButton { background-color: #E8E8E8; color: #333;"
            "  border: 1px solid #BBB; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #DDD; }"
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
            "QPushButton { background-color: #D4EDDA; color: #155724;"
            "  border: 1px solid #28A745; border-radius: 3px; padding: 5px 14px; }"
            "QPushButton:hover { background-color: #C3E6CB; }"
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
            "QLineEdit { background: #FFF; color: #333; border: 1px solid #BBB; padding: 4px; }"
        )
        self._msg_input.returnPressed.connect(self._send_msg)
        msg_layout.addWidget(self._msg_input)
        msg_send = QPushButton("Send MSG")
        msg_send.setStyleSheet(
            "QPushButton { background-color: #E8E8E8; color: #333;"
            "  border: 1px solid #BBB; border-radius: 3px; padding: 4px 12px; }"
            "QPushButton:hover { background-color: #DDD; }"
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
        self._ntp_combo.setStyleSheet("QComboBox { background: #FFF; color: #333; border: 1px solid #BBB; }")
        self._ntp_combo.addItems(["ntp.aliyun.com", "cn.pool.ntp.org", "pool.ntp.org",
                                   "time.windows.com", "time.apple.com"])
        ntp_row.addWidget(self._ntp_combo)
        ntp_layout.addLayout(ntp_row)
        ntp_btn = QPushButton("Sync NTP Time")
        ntp_btn.setMinimumHeight(30)
        ntp_btn.setStyleSheet(
            "QPushButton { background-color: #D1ECF1; color: #0C5460; font-weight: bold;"
            "  border: 1px solid #17A2B8; border-radius: 3px; padding: 6px 16px; }"
            "QPushButton:hover { background-color: #BEE5EB; }"
        )
        ntp_btn.clicked.connect(
            lambda: self.ntp_sync_requested.emit(self._ntp_combo.currentText()))
        ntp_layout.addWidget(ntp_btn)
        ntp_info = QLabel(
            "Click to sync board time from NTP server.\n"
            "USER1 button on board also triggers NTP sync.")
        ntp_info.setStyleSheet("color: #666; font-size: 8pt;")
        ntp_layout.addWidget(ntp_info)
        layout.addWidget(self._make_group("NTP Network Time Sync (E1)", ntp_layout))

        # Voice test (§4.3)
        voice_test_layout = QHBoxLayout()
        test_voice_btn = QPushButton("Test Voice")
        test_voice_btn.setMinimumHeight(28)
        test_voice_btn.setStyleSheet(
            "QPushButton { background-color: #E8E8E8; color: #333;"
            "  border: 1px solid #BBB; border-radius: 3px; padding: 4px 14px; }"
            "QPushButton:hover { background-color: #DDD; }"
        )
        test_voice_btn.clicked.connect(lambda: self.voice_test_requested.emit())
        voice_test_layout.addWidget(test_voice_btn)
        voice_test_layout.addStretch()
        layout.addWidget(self._make_group("Voice Test (§4.3)", voice_test_layout))

        # Auto Day/Night (E3)
        auto_dn_layout = QVBoxLayout()
        self._auto_dn_cb = QCheckBox("Enable Auto Day/Night Mode")
        self._auto_dn_cb.setChecked(True)
        self._auto_dn_cb.setStyleSheet(
            "QCheckBox { color: #ddd; font-weight: bold; spacing: 8px; }"
            "QCheckBox::indicator { width: 18px; height: 18px; }"
        )
        self._auto_dn_cb.stateChanged.connect(
            lambda state: self.auto_dn_toggled.emit(state == Qt.Checked))
        auto_dn_layout.addWidget(self._auto_dn_cb)

        # Sun times display
        self._sun_times_label = QLabel("Sunrise: --:--  Sunset: --:--  [calculating...]")
        self._sun_times_label.setStyleSheet(
            "color: #FFAA33; font-weight: bold; font-size: 10pt; padding: 2px 0;")
        auto_dn_layout.addWidget(self._sun_times_label)

        # Online query button
        sun_online_btn = QPushButton("Query Online (sunrise-sunset.org)")
        sun_online_btn.setStyleSheet(
            "QPushButton { background: #0078D7; color: #FFF; padding: 4px 12px;"
            "  border: 1px solid #005A9E; border-radius: 3px; font-weight: bold; }"
            "QPushButton:hover { background: #106EBE; }")
        sun_online_btn.clicked.connect(self.sun_query_requested.emit)
        auto_dn_layout.addWidget(sun_online_btn)

        auto_dn_info = QLabel(
            "Offline: astral (Shanghai lat/lon).  Online: sunrise-sunset.org API."
        )
        auto_dn_info.setStyleSheet("color: #666; font-size: 8pt;")
        auto_dn_layout.addWidget(auto_dn_info)
        layout.addWidget(self._make_group("Auto Day/Night (E3)", auto_dn_layout))

        # Weather fetch (E2)
        weather_layout = QVBoxLayout()
        weather_btn = QPushButton("Fetch Weather (wttr.in)")
        weather_btn.setMinimumHeight(30)
        weather_btn.setStyleSheet(
            "QPushButton { background-color: #D4EDDA; color: #155724; font-weight: bold;"
            "  border: 1px solid #28A745; border-radius: 3px; padding: 6px 16px; }"
            "QPushButton:hover { background-color: #C3E6CB; }"
        )
        weather_btn.clicked.connect(lambda: self.weather_requested.emit())
        weather_layout.addWidget(weather_btn)
        weather_info = QLabel(
            "Fetches live weather from wttr.in (Shanghai) and sends to board.\n"
            "Board LED5=weather rcvd, LED6=rain/snow, LED7=high temp (>30C).\n"
            "Press USER2 on board to briefly display weather on digital tube."
        )
        weather_info.setStyleSheet("color: #666; font-size: 8pt;")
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
            "QLineEdit { background: #FFF; color: #333; border: 1px solid #BBB; padding: 4px; }"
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
    # Stats Tab (§28)
    # =========================================================================

    def _setup_stats_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        refresh_layout = QHBoxLayout()
        refresh_btn = QPushButton("Refresh Statistics")
        refresh_btn.setMinimumHeight(28)
        refresh_btn.setStyleSheet(
            "QPushButton { background-color: #E8E8E8; color: #333;"
            "  border: 1px solid #BBB; border-radius: 3px; padding: 4px 14px; }"
            "QPushButton:hover { background-color: #DDD; }"
        )

        export_btn = QPushButton("Export CSV")
        export_btn.setMinimumHeight(28)
        export_btn.setStyleSheet(
            "QPushButton { background-color: #E8E8E8; color: #333;"
            "  border: 1px solid #28A745; border-radius: 3px; padding: 4px 14px; }"
            "QPushButton:hover { background-color: #DDD; }"
        )

        self._stats_info = QLabel("Loading statistics...")
        self._stats_info.setStyleSheet(
            "color: #444; font-size: 8pt; padding: 2px 4px;"
            " background: #FAFAFA; border: 1px solid #EEE; border-radius: 2px;"
        )

        clear_btn = QPushButton("Clear Data")
        clear_btn.setMinimumHeight(28)
        clear_btn.setStyleSheet(
            "QPushButton { background-color: #FFF0F0; color: #CC4444;"
            "  border: 1px solid #CC4444; border-radius: 3px; padding: 4px 14px; }"
            "QPushButton:hover { background-color: #FFE0E0; }"
        )
        clear_btn.clicked.connect(self._clear_stats)

        refresh_layout.addWidget(refresh_btn)
        refresh_layout.addWidget(export_btn)
        refresh_layout.addWidget(clear_btn)
        refresh_layout.addStretch()
        layout.addLayout(refresh_layout)
        layout.addWidget(self._stats_info)

        # Chart 1: Alarm distribution by hour
        self._fig_alarm = Figure(figsize=(5.5, 2.4), dpi=100)
        self._fig_alarm.set_facecolor('#FFFFFF')
        self._canvas_alarm = FigureCanvasQTAgg(self._fig_alarm)
        self._canvas_alarm.setMinimumSize(300, 120)
        self._canvas_alarm.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self._canvas_alarm, stretch=3)

        # Chart 2: NTP delta (round-trip time)
        self._fig_ntp = Figure(figsize=(5.5, 2.0), dpi=100)
        self._fig_ntp.set_facecolor('#FFFFFF')
        self._canvas_ntp = FigureCanvasQTAgg(self._fig_ntp)
        self._canvas_ntp.setMinimumSize(300, 100)
        self._canvas_ntp.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self._canvas_ntp, stretch=2)

        # Chart 3: Key press heatmap (horizontal bar)
        self._fig_key = Figure(figsize=(5.5, 1.8), dpi=100)
        self._fig_key.set_facecolor('#FFFFFF')
        self._canvas_key = FigureCanvasQTAgg(self._fig_key)
        self._canvas_key.setMinimumSize(300, 100)
        self._canvas_key.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self._canvas_key, stretch=2)

        # Event log table
        self._stats_table = QTextEdit()
        self._stats_table.setReadOnly(True)
        self._stats_table.setMinimumHeight(60)
        self._stats_table.setMaximumHeight(120)
        self._stats_table.setStyleSheet(
            "QTextEdit { background: #FFF; color: #333; font-size: 8pt;"
            "  font-family: 'Consolas', 'Courier New', monospace; border: 1px solid #CCC; }"
        )
        layout.addWidget(self._stats_table)

        refresh_btn.clicked.connect(self._refresh_stats)
        export_btn.clicked.connect(self._export_stats)

        self.addTab(tab, "Stats (§28)")

        # Defer initial draw until widget is laid out
        QTimer.singleShot(800, self._refresh_stats)
        # Auto-refresh every 5s while tab is visible
        self._stats_timer = QTimer()
        self._stats_timer.timeout.connect(self._stats_auto_refresh)
        self._stats_timer.start(5000)
        # Refresh on tab switch
        self.currentChanged.connect(self._on_stats_tab_switch)

        # Show placeholder immediately so tab isn't blank
        self._draw_empty_placeholders()

    def _on_stats_tab_switch(self, idx):
        if self.tabText(idx).startswith("Stats"):
            QTimer.singleShot(100, self._refresh_stats)

    def _stats_auto_refresh(self):
        if self.currentIndex() >= 0 and self.tabText(self.currentIndex()).startswith("Stats"):
            self._refresh_stats()

    def _clear_stats(self):
        if self._stats_logger is None:
            return
        reply = QMessageBox.question(
            self, "Clear Data",
            "Delete all statistics data?\nThis cannot be undone.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes:
            self._stats_logger.clear()
            self._refresh_stats()

    @staticmethod
    def _axes_style(ax, title, xlabel, ylabel):
        ax.set_facecolor('#F8F8F8')
        ax.tick_params(colors='#666', labelsize=9)
        ax.spines['bottom'].set_color('#CCC')
        ax.spines['left'].set_color('#CCC')
        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        ax.set_title(title, color='#333', fontsize=12, fontweight='bold')
        ax.set_xlabel(xlabel, color='#666', fontsize=10)
        ax.set_ylabel(ylabel, color='#666', fontsize=10)

    def _draw_empty_placeholders(self):
        """Show placeholder axes on all three charts immediately (before DB query)."""
        for fig, title, xlabel, ylabel, msg in [
            (self._fig_alarm, "Alarm Distribution by Hour", "Hour", "Count",
             "Loading..."),
            (self._fig_ntp, "NTP Sync Round-Trip Time", "Sync #", "Delta (ms)",
             "Loading..."),
            (self._fig_key, "Key Press Distribution", "Count", "",
             "Loading..."),
        ]:
            fig.clear()
            ax = fig.add_subplot(111)
            self._axes_style(ax, title, xlabel, ylabel)
            ax.text(0.5, 0.5, msg, transform=ax.transAxes,
                    ha='center', va='center', color='#999', fontsize=10)
            fig.tight_layout()
            fig.canvas.draw()

    def _draw_empty_chart(self, fig, title, xlabel, ylabel, msg):
        """Draw a chart with axes and a 'no data' placeholder message."""
        fig.clear()
        ax = fig.add_subplot(111)
        self._axes_style(ax, title, xlabel, ylabel)
        ax.text(0.5, 0.5, msg, transform=ax.transAxes,
                ha='center', va='center', color='#999', fontsize=10)
        fig.tight_layout()
        fig.canvas.draw()

    def update_sun_times(self, sr_h, sr_m, ss_h, ss_m, online, date_tuple=None):
        src = "online" if online else "astral"
        date_str = ""
        if date_tuple:
            yr, mo, dy = date_tuple
            date_str = f"  (for {yr}-{mo:02d}-{dy:02d})"
        text = (f"Sunrise: {sr_h:02d}:{sr_m:02d}  Sunset: {ss_h:02d}:{ss_m:02d}"
                f"  [{src}]{date_str}")
        self._sun_times_label.setText(text)
        if online:
            self._sun_times_label.setStyleSheet(
                "color: #66FF66; font-weight: bold; font-size: 10pt; padding: 2px 0;")
        else:
            self._sun_times_label.setStyleSheet(
                "color: #FFAA33; font-weight: bold; font-size: 10pt; padding: 2px 0;")

    def _refresh_stats(self):
        if self._stats_logger is None:
            return
        counts = self._stats_logger.get_counts()
        total = sum(counts.values())

        self._stats_info.setText(
            f"Total events: {total}  |  " +
            "  ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
            if total else "No events yet — connect board and press keys"
        )

        # --- Chart 1: Alarm distribution by hour ---
        self._fig_alarm.clear()
        alarm_hours = self._stats_logger.get_alarm_hours()
        ax1 = self._fig_alarm.add_subplot(111)
        self._axes_style(ax1, "Alarm Distribution by Hour", "Hour", "Count")
        if alarm_hours:
            hours = [h for h, _ in alarm_hours]
            values = [v for _, v in alarm_hours]
            ax1.bar(hours, values, color='#CC4444', alpha=0.8, width=0.8)
            ax1.set_xticks(range(0, 24))
            ax1.set_xticklabels([f"{h:02d}" for h in range(0, 24)], fontsize=8)
            for bar, val in zip(ax1.patches, values):
                if val > 0:
                    ax1.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.1,
                             str(val), ha='center', va='bottom', color='#333', fontsize=9)
        else:
            ax1.text(0.5, 0.5, "No alarm data yet\nTrigger an alarm to collect data",
                     transform=ax1.transAxes, ha='center', va='center', color='#999', fontsize=9)
        self._fig_alarm.tight_layout()
        self._canvas_alarm.draw_idle()

        # --- Chart 2: NTP delta (scatter + line) ---
        self._fig_ntp.clear()
        ntp_deltas = self._stats_logger.get_ntp_deltas()
        ax2 = self._fig_ntp.add_subplot(111)
        self._axes_style(ax2, "NTP Sync Round-Trip Time", "Sync #", "Delta (ms)")
        if ntp_deltas:
            xs = list(range(1, len(ntp_deltas) + 1))
            ys = [d for _, _, d in ntp_deltas]
            labels = [cat for _, cat, _ in ntp_deltas]
            ax2.plot(xs, ys, 'o-', color='#17A2B8', markersize=6, linewidth=1.5)
            for i, (x, y, lbl) in enumerate(zip(xs, ys, labels)):
                ax2.annotate(lbl, (x, y), textcoords="offset points",
                             xytext=(0, 8), ha='center', fontsize=8, color='#666')
        else:
            ax2.text(0.5, 0.5, "No NTP sync data yet\nRun a sync to collect data",
                     transform=ax2.transAxes, ha='center', va='center', color='#999', fontsize=9)
        self._fig_ntp.tight_layout()
        self._canvas_ntp.draw_idle()

        # --- Chart 3: Key press bar chart ---
        self._fig_key.clear()
        key_counts = self._stats_logger.get_key_counts()
        ax3 = self._fig_key.add_subplot(111)
        self._axes_style(ax3, "Key Press Distribution", "Count", "")
        if key_counts:
            names = [k for k, _ in key_counts]
            vals = [v for _, v in key_counts]
            colors = ['#FF6B6B' if n.startswith('USER') else '#4ECDC4' for n in names]
            ax3.barh(names, vals, color=colors, alpha=0.85, height=0.6)
            for bar, val in zip(ax3.patches, vals):
                ax3.text(bar.get_width() + 0.1, bar.get_y() + bar.get_height()/2,
                         str(val), va='center', color='#333', fontsize=10)
        else:
            ax3.text(0.5, 0.5, "No key press data yet\nPress keys on board or panel",
                     transform=ax3.transAxes, ha='center', va='center', color='#999', fontsize=9)
        self._fig_key.tight_layout()
        self._canvas_key.draw_idle()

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
