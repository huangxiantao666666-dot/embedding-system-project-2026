#!/usr/bin/env python3
"""
S800 Smart Networked Clock System — Digital Twin PC Application
Python + PyQt5 + pyserial

Entry point: run this file to launch the PC application.
"""

# =============================================================================
#   ██╗  ██╗██╗   ██╗ █████╗ ███╗   ██╗ ██████╗
#   ██║  ██║██║   ██║██╔══██╗████╗  ██║██╔════╝
#   ███████║██║   ██║███████║██╔██╗ ██║██║  ███╗
#   ██╔══██║██║   ██║██╔══██║██║╚██╗██║██║   ██║
#   ██║  ██║╚██████╔╝██║  ██║██║ ╚████║╚██████╔╝
#   ╚═╝  ╚═╝ ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═══╝ ╚═════╝
#
#   ┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
#   ┃  X I A N T A O   D I G I T A L   T W I N    ┃
#   ┃                                              ┃
#   ┃  Huang Xiantao  ·  黄贤涛                    ┃
#   ┃  Copyright (c) 2026  All Rights Reserved      ┃
#   ┃  Licensed under the MIT License               ┃
#   ┃                                              ┃
#   ┃  "Stay hungry, stay foolish." — Steve Jobs    ┃
#   ┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛
# =============================================================================

import sys
import time
import threading
from datetime import datetime, timezone, timedelta, date

import serial
import serial.tools.list_ports
import ntplib
import requests
from astral import LocationInfo
from astral.sun import sun

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QToolBar,
    QComboBox, QPushButton, QLabel, QSplitter, QDockWidget,
    QMessageBox, QAction
)
from PyQt5.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt5.QtGui import QColor

from core.constants import APP_TITLE, APP_VERSION, BAUD_RATE, KEY_LABELS
from core.protocol import ProtocolParser
from core.serial_worker import SerialWorker
from core.voice_engine import VoiceEngine
from core.stats_logger import StatsLogger
from core.agent import S800Agent
from ui.mirror_panel import MirrorPanel
from ui.control_panel import ControlPanel
from ui.log_widget import LogWidget
from ui.get_info_panel import GetInfoPanel
from ui.agent_panel import AgentPanel


class _NtpThread(QThread):
    """Resolve NTP time from a list of servers. Returns first successful response."""
    result_ready = pyqtSignal(object)

    def __init__(self, servers, parent=None):
        super().__init__(parent)
        self._servers = servers

    def run(self):
        last_err = "unknown"
        for srv in self._servers:
            try:
                client = ntplib.NTPClient()
                response = client.request(srv, version=3, timeout=1.5)
                dt = datetime.fromtimestamp(response.tx_time, tz=timezone.utc) + timedelta(hours=8)
                self.result_ready.emit((True, srv, dt, None))
                return
            except Exception as e:
                last_err = str(e)
                continue
        self.result_ready.emit((False, self._servers[0], None, last_err))


class MainWindow(QMainWindow):
    """Main application window."""

    _ntp_requested = pyqtSignal(str)  # bounce NTP requests to main thread

    def __init__(self):
        super().__init__()
        self._ntp_requested.connect(self._ntp_sync)
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(1150, 720)
        self.resize(1200, 780)

        # Light theme
        self.setStyleSheet(
            "QMainWindow { background-color: #F5F5F5; color: #333; }"
            "QWidget { background-color: #F5F5F5; color: #333; }"
            "QLabel { background: transparent; }"
            "QToolBar { background-color: #E8E8E8; border-bottom: 1px solid #CCC; spacing: 6px; }"
            "QStatusBar { background-color: #E8E8E8; border-top: 1px solid #CCC; color: #555; }"
            "QSplitter::handle { background-color: #CCC; width: 2px; }"
        )

        # --- Serial Worker ---
        self._serial_worker = SerialWorker()
        self._serial_worker.line_received.connect(self._on_serial_line)
        self._serial_worker.error_occurred.connect(self._on_serial_error)
        self._serial_worker.connected_changed.connect(self._on_connection_changed)
        self._serial_worker.start()

        # Auto Day/Night timer (enabled by default, uses astral sun calculation)
        self._auto_dn_enabled = True
        self._auto_dn_last_state = None
        self._online_sun = None  # None → use astral; set by online query: (sr_h,sr_m,ss_h,ss_m)
        self._board_date = None  # (year, month, day) from board EDIT DATE / *GET:DATE
        self._auto_dn_timer = QTimer()
        self._auto_dn_timer.timeout.connect(self._auto_dn_check)
        self._auto_dn_timer.start(60000)

        # Edit mode tracking: block auto D/N during board-side editing
        self._board_editing = False
        self._last_edit_key_ms = 0

        # NTP dedup: prevent concurrent syncs
        self._ntp_in_progress = False
        self._ntp_thread = None

        # Track pending *GET to disambiguate TIME vs ALARM (both HH.MM.SS).
        # FIFO queue so batch sends map correctly to in-order responses.
        self._pending_gets = []

        # Response-wait mechanism: GET tools block until serial reply arrives
        self._resp_event = threading.Event()
        self._resp_data = None
        self._resp_lock = threading.Lock()

        # Weather fetch dedup
        self._wx_in_progress = False
        self._last_user2_evt = 0

        # Voice engine (§4.3)
        self._last_announced_hour = -1
        self._voice_engine = VoiceEngine()
        self._voice_engine.voice_error.connect(
            lambda msg: self._log_widget.append_info(f"VOICE: {msg}"))
        self._voice_engine.start()

        # Statistics logger (E4)
        self._stats_logger = StatsLogger()

        # AI Agent (LangGraph + DeepSeek)
        self._agent = None
        try:
            self._agent = S800Agent(
                send_command=self._send_command,
                send_and_wait=self._send_and_wait,
                trigger_ntp=self._ntp_sync,
                trigger_weather=self._weather_fetch,
            )
        except Exception as e:
            self._safe_log(f"Agent init failed: {e}")

        # --- Toolbar ---
        self._build_toolbar()

        # --- Central Widget ---
        splitter = QSplitter(Qt.Horizontal)
        splitter.setStyleSheet("QSplitter::handle { background-color: #CCC; }")

        self._mirror_panel = MirrorPanel()
        self._mirror_panel.key_pressed.connect(self._on_virtual_key)
        self._mirror_panel.flip_requested.connect(self._on_flip_display)
        splitter.addWidget(self._mirror_panel)

        self._control_panel = ControlPanel(stats_logger=self._stats_logger)
        self._control_panel.command_request.connect(self._send_command)
        self._control_panel.ntp_sync_requested.connect(self._ntp_sync)
        self._control_panel.auto_dn_toggled.connect(self._on_auto_dn_toggled)
        self._control_panel.voice_test_requested.connect(self._on_voice_test)
        self._control_panel.weather_requested.connect(self._weather_fetch)
        self._control_panel.sun_query_requested.connect(self._on_sun_online_query)
        splitter.addWidget(self._control_panel)
        splitter.setSizes([520, 560])
        self.setCentralWidget(splitter)

        # --- Log Dock (left: scrolling log, right: GET info) ---
        self._log_widget = LogWidget()
        self._get_info_panel = GetInfoPanel()
        self._get_info_panel.refresh_requested.connect(self._refresh_all_get)

        log_splitter = QSplitter(Qt.Horizontal)
        log_splitter.addWidget(self._log_widget)
        log_splitter.addWidget(self._get_info_panel)
        log_splitter.setSizes([620, 240])

        dock = QDockWidget("Send/Receive Log", self)
        dock.setWidget(log_splitter)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        dock.setStyleSheet(
            "QDockWidget { color: #444; }"
            "QDockWidget::title { background-color: #E0E0E0; padding: 4px; }"
        )
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)

        # --- Agent Chat Dock ---
        self._agent_panel = AgentPanel(self._agent)
        agent_dock = QDockWidget("AI Agent Chat", self)
        agent_dock.setWidget(self._agent_panel)
        agent_dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        agent_dock.setStyleSheet(
            "QDockWidget { color: #444; }"
            "QDockWidget::title { background-color: #E0E0E0; padding: 4px; }"
        )
        self.addDockWidget(Qt.RightDockWidgetArea, agent_dock)

        # --- Status Bar ---
        self._status_conn = QLabel("Disconnected")
        self._status_fmt = QLabel("FMT: --")
        self._status_mode = QLabel("MODE: --")
        self._status_alarm = QLabel("ALARM: --")
        self._status_ntp = QLabel("")
        self._status_uptime = QLabel("")

        self._status_conn.setStyleSheet("color: #CC3333; font-weight: bold; padding: 0 10px;")
        self._status_fmt.setStyleSheet("padding: 0 8px; border-left: 1px solid #CCC;")
        self._status_mode.setStyleSheet("padding: 0 8px; border-left: 1px solid #CCC;")
        self._status_alarm.setStyleSheet("padding: 0 8px; border-left: 1px solid #CCC;")
        self._status_ntp.setStyleSheet("padding: 0 8px; border-left: 1px solid #CCC; color: #888;")
        self._status_uptime.setStyleSheet("padding: 0 8px; border-left: 1px solid #CCC; color: #888;")

        self.statusBar().addWidget(self._status_conn)
        self.statusBar().addWidget(self._status_fmt)
        self.statusBar().addWidget(self._status_mode)
        self.statusBar().addWidget(self._status_alarm)
        self.statusBar().addWidget(self._status_ntp)
        self.statusBar().addWidget(self._status_uptime)

    # =========================================================================
    # Toolbar
    # =========================================================================

    def _build_toolbar(self):
        toolbar = self.addToolBar("Serial")
        toolbar.setMovable(False)

        toolbar.addWidget(QLabel("COM: "))

        self._port_combo = QComboBox()
        self._port_combo.setMinimumWidth(100)
        self._port_combo.setStyleSheet(
            "QComboBox { background: #FFF; color: #333; padding: 2px 4px; border: 1px solid #BBB; }"
            "QComboBox::drop-down { border: none; }"
        )
        self._refresh_ports()
        toolbar.addWidget(self._port_combo)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setStyleSheet(
            "QPushButton { background: #E8E8E8; color: #333; padding: 3px 8px; border: 1px solid #BBB; }"
            "QPushButton:hover { background: #DDD; }"
        )
        refresh_btn.clicked.connect(self._refresh_ports)
        toolbar.addWidget(refresh_btn)

        self._connect_btn = QPushButton("Connect")
        self._connect_btn.setStyleSheet(
            "QPushButton { background: #28A745; color: #FFF; font-weight: bold;"
            "  padding: 3px 16px; border: 1px solid #1E7E34; border-radius: 3px; }"
            "QPushButton:hover { background: #218838; }"
            "QPushButton[connected=\"true\"] { background: #DC3545; border-color: #BD2130; }"
        )
        self._connect_btn.clicked.connect(self._toggle_connection)
        toolbar.addWidget(self._connect_btn)

        toolbar.addSeparator()

        self._voice_btn = QPushButton("Voice: ON")
        self._voice_btn.setCheckable(True)
        self._voice_btn.setChecked(True)
        self._voice_btn.setStyleSheet(
            "QPushButton { background: #28A745; color: #FFF; font-weight: bold;"
            "  padding: 3px 12px; border: 1px solid #1E7E34; border-radius: 3px; }"
            "QPushButton:hover { background: #218838; }"
            "QPushButton:checked { background: #6C757D; border-color: #545B62; }"
        )
        self._voice_btn.toggled.connect(self._on_voice_toggled)
        toolbar.addWidget(self._voice_btn)

    # =========================================================================
    # Serial Connection Management
    # =========================================================================

    def _safe_log(self, msg):
        """Log to widget if available (may not exist during early init)."""
        if hasattr(self, '_log_widget') and self._log_widget is not None:
            self._log_widget.append_info(msg)

    def _refresh_ports(self):
        current = self._port_combo.currentText()
        self._port_combo.clear()

        # Collect ports with descriptions for USB detection
        port_list = list(serial.tools.list_ports.comports())

        if not port_list:
            if sys.platform.startswith('win'):
                for i in range(1, 17):
                    name = f"COM{i}"
                    try:
                        s = serial.Serial(name)
                        s.close()
                        port_list.append(name)
                    except (OSError, serial.SerialException):
                        pass

        ports = [p.device if hasattr(p, 'device') else p for p in port_list]
        self._port_combo.addItems(ports)

        if not ports:
            self._safe_log("No serial ports found")
            return

        # Restore previous selection if still available
        if current and current in ports:
            self._port_combo.setCurrentText(current)
            return

        # Auto-select USB serial device on first scan
        usb_keywords = ['USB', 'STLink', 'XDS100', 'Stellaris', 'Tiva',
                        'TM4C', 'ICDI', 'Debug', 'JTAG', 'Virtual COM']
        for p in port_list:
            desc = ""
            hwid = ""
            if hasattr(p, 'description'):
                desc = (p.description or "")
            if hasattr(p, 'hwid'):
                hwid = (p.hwid or "")
            combined = f"{desc} {hwid}".upper()
            for kw in usb_keywords:
                if kw.upper() in combined:
                    self._port_combo.setCurrentText(p.device)
                    self._safe_log(
                        f"Auto-selected USB serial: {p.device} ({desc})")
                    return

        # Fallback: pick the first port
        self._port_combo.setCurrentText(ports[0])

    def _toggle_connection(self):
        if self._serial_worker.is_connected():
            self._serial_worker.disconnect()
        else:
            port = self._port_combo.currentText()
            if not port:
                QMessageBox.warning(self, "No Port", "Select a COM port first.")
                return
            try:
                self._serial_worker.connect_port(port)
                self._log_widget.append_info(f"Connected to {port}")
            except serial.SerialException as e:
                QMessageBox.critical(self, "Connection Failed", str(e))
                self._log_widget.append_info(f"Connection failed: {e}")

    def _on_connection_changed(self, connected, port):
        if connected:
            self._stats_logger.log("connection", "connect", port)
            self._status_conn.setText(f"Connected: {port}")
            self._status_conn.setStyleSheet("color: #28A745; font-weight: bold; padding: 0 10px;")
            self._connect_btn.setText("Disconnect")
            self._connect_btn.setProperty("connected", "true")
            self._connect_btn.setStyleSheet(
                "QPushButton { background: #DC3545; color: #FFF; font-weight: bold;"
                "  padding: 3px 16px; border: 1px solid #BD2130; border-radius: 3px; }"
                "QPushButton:hover { background: #C82333; }"
            )
            QTimer.singleShot(100, self._sync_on_connect)
        else:
            self._stats_logger.log("connection", "disconnect", port)
            self._status_conn.setStyleSheet("color: #CC3333; font-weight: bold; padding: 0 10px;")
            self._status_fmt.setText("FMT: --")
            self._status_mode.setText("MODE: --")
            self._status_alarm.setText("ALARM: --")
            self._status_uptime.setText("")
            self._connect_btn.setText("Connect")
            self._connect_btn.setProperty("connected", "false")
            self._connect_btn.setStyleSheet(
                "QPushButton { background: #28A745; color: #FFF; font-weight: bold;"
                "  padding: 3px 16px; border: 1px solid #1E7E34; border-radius: 3px; }"
                "QPushButton:hover { background: #218838; }"
            )

    def _send_command(self, cmd):
        if not self._serial_worker.is_connected():
            QMessageBox.warning(self, "Not Connected", "Connect to a serial port first.")
            return
        self._serial_worker.enqueue(cmd)
        self._log_widget.append_send(cmd)
        # Track pending *GET to disambiguate TIME vs ALARM (both return HH.MM.SS)
        upper = cmd.upper()
        if '*GET:ALARM' in upper:
            self._pending_gets.append('ALARM')
        elif '*GET:TIME' in upper:
            self._pending_gets.append('TIME')
        elif '*GET:DATE' in upper:
            self._pending_gets.append('DATE')
        if '*RST' in cmd.upper():
            self._stats_logger.log("reset", "rst_command")

    def _send_and_wait(self, cmd, timeout=3.0):
        """Send a command and block until the board replies. Returns parsed response
        dict or None on timeout. Used by agent GET tools so the LLM sees the result."""
        with self._resp_lock:
            self._resp_event.clear()
            self._resp_data = None
        self._send_command(cmd)
        if self._resp_event.wait(timeout):
            with self._resp_lock:
                return self._resp_data
        self._log_widget.append_info(f"Timeout waiting for response: {cmd.strip()}")
        return None

    def _sync_on_connect(self):
        if not self._serial_worker.is_connected():
            return
        self._serial_worker.enqueue("*PING\r\n")
        self._log_widget.append_send("*PING\r\n")
        for cmd in ["*GET:DISPLAY", "*GET:FORMAT", "*GET:DATE",
                    "*GET:TIME", "*GET:ALARM"]:
            self._send_command(cmd + "\r\n")
        # Auto-fetch weather on connect so USER2 has data ready
        QTimer.singleShot(600, self._weather_fetch)
        # Auto Day/Night: sync immediately on connect
        QTimer.singleShot(800, self._auto_dn_check)

    def _refresh_all_get(self):
        """Send all *GET commands to refresh the info panel."""
        if not self._serial_worker.is_connected():
            return
        self._log_widget.append_info("Refreshing all GET info...")
        for cmd in ["*GET:DISPLAY", "*GET:FORMAT", "*GET:DATE",
                    "*GET:TIME", "*GET:ALARM"]:
            self._send_command(cmd + "\r\n")

    def _on_virtual_key(self, name):
        self._send_command(f"*SET:KEY {name}\r\n")
        self._stats_logger.log("key", name)
        if name == "USER1":
            server = self._control_panel._ntp_combo.currentText()
            self._log_widget.append_info(f"Virtual USER1 — triggering NTP sync from {server}")
            self._ntp_sync(server)
        elif name == "USER2":
            self._log_widget.append_info("Virtual USER2 — fetching weather + display")
            self._weather_fetch()

    def _on_flip_display(self, flipped):
        """Forward flip toggle to board: RIGHT=reversed, LEFT=normal."""
        cmd = "*SET:FORMAT RIGHT\r\n" if flipped else "*SET:FORMAT LEFT\r\n"
        self._send_command(cmd)

    # =========================================================================
    # Serial Line Dispatch
    # =========================================================================

    def _on_serial_line(self, line):
        parsed = ProtocolParser.parse(line)
        self._log_widget.append_recv(parsed)

        # Signal waiting agent GET tool — only for responses, not events
        if parsed['type'] in ('response', 'pong'):
            with self._resp_lock:
                if not self._resp_event.is_set():
                    self._resp_data = parsed
                    self._resp_event.set()

        if parsed['type'] == 'event':
            cat = parsed['category']
            data = parsed['data']

            if cat == 'DISP' and isinstance(data, dict):
                self._mirror_panel.update_display(
                    data.get('chars', '________'),
                    data.get('dp_hex', '00')
                )
                # §4.3: Hourly voice chime + auto day/night check
                chars = data.get('chars', '________')
                # Recover from edit idle timeout (board exits edit after 10s)
                if self._board_editing and self._last_edit_key_ms > 0:
                    if int(time.time() * 1000) - self._last_edit_key_ms > 10000:
                        self._board_editing = False
                        self._last_edit_key_ms = 0
                # Auto D/N: use the board's real time (g_now), not display chars
                # which change when DISP cycles through TIME/DATE/ALARM/YEAR.
                if not self._board_editing:
                    h = data.get('hour')
                    m = data.get('minute')
                    s = data.get('second')
                    if h is not None and m is not None and s is not None:
                        self._get_info_panel.set_time(h, m, s)
                        self._auto_dn_check(board_h=h, board_m=m)
                        # Hourly chime: use s<=2 window so a single suppressed DISP
                        # (board cooldown) doesn't skip the hour boundary entirely.
                        if m == 0 and s <= 2 and h != self._last_announced_hour:
                            self._last_announced_hour = h
                            self._log_widget.append_info(f"Hourly chime: {h}:00")
                            self._voice_engine.speak(f"现在是上海时间{h}点整")
            elif cat == 'LED':
                self._mirror_panel.update_leds(data if isinstance(data, int) else 0)
            elif cat == 'MODE':
                night = (data == 'NIGHT')
                self._mirror_panel.set_night(night)
                self._status_mode.setText(f"MODE: {data}")
                color = "#6688FF" if night else "#FFAA33"
                self._status_mode.setStyleSheet(
                    f"color: {color}; padding: 0 8px; border-left: 1px solid #CCC;"
                )
            elif cat == 'ALARM':
                self._status_alarm.setText("ALARM: ON")
                self._status_alarm.setStyleSheet(
                    "color: #FF4444; padding: 0 8px; border-left: 1px solid #CCC;"
                )
                self._stats_logger.log("alarm", "start")
                self._voice_engine.speak("闹钟时间到")
            elif cat == 'ALARM_OFF':
                self._status_alarm.setText("ALARM: OFF")
                self._status_alarm.setStyleSheet(
                    "color: #888; padding: 0 8px; border-left: 1px solid #CCC;"
                )
                self._stats_logger.log("alarm", "stop")
            elif cat == 'EDIT' and isinstance(data, dict):
                if data.get('target') == 'DATE':
                    try:
                        parts = data.get('value', '').split('.')
                        if len(parts) == 3:
                            self._board_date = (int(parts[0]), int(parts[1]), int(parts[2]))
                            self._get_info_panel.set_date(int(parts[0]), int(parts[1]), int(parts[2]))
                    except (ValueError, IndexError):
                        pass
                if data.get('target') == 'ALARM':
                    self._status_alarm.setText("ALARM: ON")
                    self._status_alarm.setStyleSheet(
                        "color: #FF4444; padding: 0 8px; border-left: 1px solid #CCC;"
                    )
                    try:
                        parts = data.get('value', '').split('.')
                        if len(parts) == 3:
                            self._get_info_panel.set_alarm(int(parts[0]), int(parts[1]), int(parts[2]))
                    except (ValueError, IndexError):
                        pass
            elif cat == 'KEY':
                self._stats_logger.log("key", data)
                self._mirror_panel.highlight_button(data)
                if data == 'USER1':
                    server = self._control_panel._ntp_combo.currentText()
                    self._log_widget.append_info(f"USER1 pressed — triggering NTP sync from {server}")
                    self._ntp_sync(server)
                elif data == 'USER2':
                    now_ms = time.time() * 1000
                    if now_ms - self._last_user2_evt < 800:
                        return  # debounce: ignore repeated USER2 events
                    self._last_user2_evt = now_ms
                    self._mirror_panel.highlight_button('USER2')
                    self._log_widget.append_info("USER2 pressed — fetching weather + display")
                    self._weather_fetch()
                else:
                    self._mirror_panel.highlight_button(data)
                # Track board edit mode: block auto D/N during editing
                if data in ('FUNC', 'SHIFT', 'ADD'):
                    self._board_editing = True
                    self._last_edit_key_ms = int(time.time() * 1000)
                elif data == 'SAVE':
                    self._board_editing = False
                    self._last_edit_key_ms = 0

        elif parsed['type'] == 'response':
            cat = parsed['category']
            data = parsed['data']
            if cat == 'DISPLAY':
                on = bool(data)
                self._status_mode.setText(f"DISP: {'ON' if on else 'OFF'}")
                self._get_info_panel.set_display(on)
            elif cat == 'FORMAT':
                self._status_fmt.setText(f"FMT: {data}")
                self._mirror_panel.sync_format(data)
                color = "#FFAA33" if data == 'RIGHT' else "#88AAFF"
                self._status_fmt.setStyleSheet(
                    f"color: {color}; padding: 0 8px; border-left: 1px solid #CCC;"
                )
                self._get_info_panel.set_format(data)
            elif cat == 'OK_DATE' and isinstance(data, str):
                try:
                    yr, mo, dy = int(data[0:4]), int(data[5:7]), int(data[8:10])
                    self._board_date = (yr, mo, dy)
                    self._get_info_panel.set_date(yr, mo, dy)
                except (ValueError, IndexError):
                    pass
            elif cat == 'OK_TIME' and isinstance(data, str):
                try:
                    h, m, s = int(data[0:2]), int(data[3:5]), int(data[6:8])
                    pending = self._pending_gets.pop(0) if self._pending_gets else None
                    if pending == 'ALARM':
                        self._get_info_panel.set_alarm(h, m, s)
                    else:
                        self._get_info_panel.set_time(h, m, s)
                except (ValueError, IndexError):
                    pass
            elif cat == 'OK':
                # Plain OK (no payload) — consume pending if any
                if self._pending_gets:
                    self._pending_gets.pop(0)

        elif parsed['type'] == 'pong':
            self._status_uptime.setText(f"Up: {parsed['data']}s")

    def _on_serial_error(self, msg):
        self._log_widget.append_info(f"ERROR: {msg}")
        self._stats_logger.log("error", "serial", msg)
        if any(kw in msg.lower() for kw in ['disconnected', 'device', 'access denied', 'nonexistent']):
            if self._serial_worker.is_connected():
                self._serial_worker.disconnect()

    # =========================================================================
    # NTP Time Sync (E1)
    # =========================================================================

    def _send_ntp_cmds(self, cmds):
        """Enqueue time-set commands. Serial worker paces them with 80ms gaps."""
        for cmd in cmds:
            self._serial_worker.enqueue(cmd)
            self._log_widget.append_send(cmd)

    def _on_ntp_done(self, result):
        """Handle NTP response — runs in main thread via Qt auto-connection."""
        if not self._ntp_in_progress:
            return
        self._ntp_fallback_timer.stop()
        success, srv, dt, err = result
        if success:
            delta_ms = int((datetime.now() - self._ntp_start_ms).total_seconds() * 1000)
            cmds = [
                f"*SET:DATE YEAR MONTH DATE {dt.year} {dt.month:02d} {dt.day:02d}\r\n",
                f"*SET:TIME HOUR MIN SEC {dt.hour:02d} {dt.minute:02d} {dt.second:02d}\r\n",
                "*NTP SYNC\r\n",
            ]
            self._send_ntp_cmds(cmds)
            self._stats_logger.log("timesync", srv, f"{delta_ms}ms", delta_ms=delta_ms)
            self._log_widget.append_info(
                f"NTP synced from {srv}: {dt.strftime('%Y-%m-%d %H:%M:%S')} BJT ({delta_ms}ms)")
            self._ntp_in_progress = False
            self._status_ntp.setText(f"NTP: {dt.strftime('%H:%M:%S')}")
            self._status_ntp.setStyleSheet(
                "color: #66FF66; padding: 0 8px; border-left: 1px solid #CCC;")
        else:
            self._ntp_in_progress = False
            self._stats_logger.log("error", "ntp_fail", err)
            self._log_widget.append_info(f"NTP sync failed: {err}")
            self._status_ntp.setText("NTP: failed")
            self._status_ntp.setStyleSheet(
                "color: #FF4444; padding: 0 8px; border-left: 1px solid #CCC;")

    def _ntp_sync(self, server="ntp.aliyun.com"):
        if not self._serial_worker.is_connected():
            QMessageBox.warning(self, "Not Connected", "Connect to board first.")
            return
        if self._ntp_in_progress:
            self._log_widget.append_info("NTP sync already in progress — skipped")
            return

        # Bounce to main thread if called from worker (e.g. agent tool)
        if QThread.currentThread() != QApplication.instance().thread():
            self._ntp_requested.emit(server)
            return

        self._ntp_in_progress = True
        self._ntp_start_ms = datetime.now()
        self._status_ntp.setText("NTP: syncing...")
        self._status_ntp.setStyleSheet(
            "color: #FFAA33; padding: 0 8px; border-left: 1px solid #CCC;"
        )

        fallbacks = ["ntp.aliyun.com", "cn.pool.ntp.org",
                     "pool.ntp.org", "time.windows.com"]
        servers = [server] + [s for s in fallbacks if s != server]
        self._log_widget.append_info(f"NTP syncing — tries: {' → '.join(servers)}")

        self._ntp_thread = _NtpThread(servers)
        self._ntp_thread.result_ready.connect(self._on_ntp_done)
        self._ntp_thread.finished.connect(self._ntp_thread.deleteLater)
        self._ntp_thread.start()

        # 8-second fallback: if all 4 NTP servers fail (1.5s each), use PC time
        self._ntp_fallback_timer = QTimer()
        self._ntp_fallback_timer.setSingleShot(True)
        self._ntp_fallback_timer.timeout.connect(self._ntp_fallback_local)
        self._ntp_fallback_timer.start(8000)

    def _ntp_fallback_local(self):
        """Fallback: use PC local time when NTP doesn't respond within 8 seconds."""
        if not self._ntp_in_progress:
            return
        if self._ntp_thread and self._ntp_thread.isRunning():
            self._ntp_thread.terminate()
        self._ntp_in_progress = False
        now = datetime.now()
        cmds = [
            f"*SET:DATE YEAR MONTH DATE {now.year} {now.month:02d} {now.day:02d}\r\n",
            f"*SET:TIME HOUR MIN SEC {now.hour:02d} {now.minute:02d} {now.second:02d}\r\n",
            "*NTP SYNC\r\n",
        ]
        self._send_ntp_cmds(cmds)
        self._stats_logger.log("timesync", "local_fallback")
        self._log_widget.append_info(
            f"NTP timeout (8s) — using PC local time: {now.strftime('%Y-%m-%d %H:%M:%S')}")
        self._status_ntp.setText(f"LOCAL: {now.strftime('%H:%M:%S')}")
        self._status_ntp.setStyleSheet(
            "color: #FFAA33; padding: 0 8px; border-left: 1px solid #CCC;")

    # =========================================================================
    # Auto Day/Night (E3)
    # =========================================================================

    def _on_auto_dn_toggled(self, enabled):
        self._auto_dn_enabled = enabled
        if enabled:
            self._auto_dn_last_state = None
            self._log_widget.append_info("Auto Day/Night mode enabled")
        else:
            self._log_widget.append_info("Auto Day/Night mode disabled")

    def _auto_dn_check(self, board_h=None, board_m=None):
        if board_h is not None:
            now_h, now_m = board_h, board_m
        else:
            now = datetime.now()
            now_h, now_m = now.hour, now.minute
        online = self._online_sun is not None

        if online:
            sr_h, sr_m, ss_h, ss_m = self._online_sun
        else:
            try:
                city = LocationInfo("Shanghai", "China", "Asia/Shanghai", 31.2304, 121.4737)
                if self._board_date:
                    yr, mo, dy = self._board_date
                    calc_date = date(yr, mo, dy)
                else:
                    calc_date = date.today()
                s = sun(city.observer, date=calc_date)
                sr = s["sunrise"].astimezone(city.tzinfo)
                ss = s["sunset"].astimezone(city.tzinfo)
                sr_h, sr_m = sr.hour, sr.minute
                ss_h, ss_m = ss.hour, ss.minute
            except Exception:
                sr_h, sr_m, ss_h, ss_m = 6, 0, 18, 0

        # Always push sun times to control panel (with date info)
        calc_date = None
        if self._board_date:
            yr, mo, dy = self._board_date
            calc_date = (yr, mo, dy)
        self._control_panel.update_sun_times(sr_h, sr_m, ss_h, ss_m, online, calc_date)

        if not self._auto_dn_enabled or not self._serial_worker.is_connected():
            return

        sunrise_mins = sr_h * 60 + sr_m
        sunset_mins = ss_h * 60 + ss_m
        now_mins = now_h * 60 + now_m
        state = "DAY" if sunrise_mins <= now_mins < sunset_mins else "NIGHT"
        if state != self._auto_dn_last_state:
            self._auto_dn_last_state = state
            cmd = f"*SET:MODE {state}\r\n"
            self._serial_worker.enqueue(cmd)
            self._log_widget.append_send(cmd)
            src = "online" if online else "astral"
            self._log_widget.append_info(
                f"Auto Day/Night: switched to {state} "
                f"(sunrise {sr_h:02d}:{sr_m:02d}, sunset {ss_h:02d}:{ss_m:02d}, {src})")

    # =========================================================================
    # Online Sun Query (E3)
    # =========================================================================

    def _on_sun_online_query(self):
        """Fetch sunrise/sunset from sunrise-sunset.org API, replace astral calc."""
        self._log_widget.append_info("Fetching sunrise/sunset online...")

        class SunQueryThread(QThread):
            result_ready = pyqtSignal(object)

            def run(self):
                try:
                    url = ("https://api.sunrise-sunset.org/json"
                           "?lat=39.9042&lng=116.4074&formatted=0")
                    resp = requests.get(url, timeout=8)
                    data = resp.json()
                    if data.get("status") != "OK":
                        self.result_ready.emit(("fail", "API returned error"))
                        return
                    sr_utc = data["results"]["sunrise"]  # e.g. "2026-06-17T21:39:00+00:00"
                    ss_utc = data["results"]["sunset"]
                    # Parse ISO 8601 UTC → Shanghai time (UTC+8)
                    from datetime import datetime as dt
                    sr_dt = dt.fromisoformat(sr_utc)
                    ss_dt = dt.fromisoformat(ss_utc)
                    bjt = timezone(timedelta(hours=8))
                    sr_bjt = sr_dt.astimezone(bjt)
                    ss_bjt = ss_dt.astimezone(bjt)
                    self.result_ready.emit(("ok", sr_bjt.hour, sr_bjt.minute,
                                            ss_bjt.hour, ss_bjt.minute))
                except Exception as e:
                    self.result_ready.emit(("fail", str(e)))

        def on_done(result):
            if result[0] == "ok":
                _, sr_h, sr_m, ss_h, ss_m = result
                self._online_sun = (sr_h, sr_m, ss_h, ss_m)
                self._log_widget.append_info(
                    f"Online sun: sunrise {sr_h:02d}:{sr_m:02d}, "
                    f"sunset {ss_h:02d}:{ss_m:02d} (Shanghai time)")
                self._auto_dn_check()
            else:
                self._log_widget.append_info(f"Online sun query failed: {result[1]}")

        self._sun_thread = SunQueryThread()
        self._sun_thread.result_ready.connect(on_done)
        self._sun_thread.finished.connect(self._sun_thread.deleteLater)
        self._sun_thread.start()

    # =========================================================================
    # Voice (§4.3)
    # =========================================================================

    def _on_voice_toggled(self, checked):
        self._voice_engine.set_enabled(checked)
        self._voice_btn.setText("Voice: ON" if checked else "Voice: OFF")

    def _on_voice_test(self):
        self._voice_engine.speak("语音测试，S800智能联网时钟系统")
        self._log_widget.append_info("Voice test triggered")

    # =========================================================================
    # Weather Fetch (E2)
    # =========================================================================

    def _weather_fetch(self):
        if not self._serial_worker.is_connected():
            QMessageBox.warning(self, "Not Connected", "Connect to board first.")
            return
        if self._wx_in_progress:
            self._log_widget.append_info("Weather fetch already in progress — skipped")
            return
        self._wx_in_progress = True
        self._log_widget.append_info("Fetching weather from wttr.in...")

        class WeatherThread(QThread):
            result_ready = pyqtSignal(object)

            def run(self):
                try:
                    url = "https://wttr.in/Shanghai?format=%C+%t"
                    resp = requests.get(url, headers={"User-Agent": "S800-Clock/1.0"}, timeout=5)
                    raw = resp.text.strip().strip('"')
                    parts = raw.split()
                    cond = parts[0].upper() if parts else "SUN"
                    temp_str = parts[-1].replace("°C", "").replace("+", "") if len(parts) > 1 else "20"
                    temp = int(temp_str) if temp_str.lstrip("-").isdigit() else 20
                    # Map wttr.in codes to protocol codes: SUN/CLD/OVC/RAI/SNO/FOG
                    c = cond
                    if "CLEAR" in c or "FAIR" in c:
                        wtype = "SUN"
                    elif "SUN" in c:
                        wtype = "SUN"
                    elif "OVERCAST" in c or "GLOOM" in c:
                        wtype = "OVC"
                    elif "CLOUD" in c:
                        wtype = "CLD"
                    elif "RAIN" in c or "DRIZZLE" in c or "SHOWER" in c or "THUNDER" in c:
                        wtype = "RAI"
                    elif "SNOW" in c or "ICE" in c or "HAIL" in c or "BLIZZARD" in c:
                        wtype = "SNO"
                    elif "FOG" in c or "MIST" in c or "HAZE" in c:
                        wtype = "FOG"
                    else:
                        wtype = "SUN"
                    self.result_ready.emit((True, wtype, temp, raw, None))
                except Exception as e:
                    self.result_ready.emit((False, "SUN", 20, "", str(e)))

        def on_done_wx(result):
            self._wx_in_progress = False
            success, wtype, temp, raw, err = result
            if success:
                self._stats_logger.log("weather", "fetch", f"{wtype} {temp}C")
                cmd = f"*SET:WEA {temp} {wtype}\r\n"
                self._serial_worker.enqueue(cmd)
                self._log_widget.append_send(cmd)
                self._log_widget.append_info(
                    f"Weather: {raw} → {wtype} {temp}°C → *SET:WEA {temp} {wtype}")
            else:
                self._log_widget.append_info(f"Weather fetch failed: {err}")

        self._log_widget.append_info("Weather fetch started (background)...")
        self._wx_thread = WeatherThread()
        self._wx_thread.result_ready.connect(on_done_wx)
        self._wx_thread.finished.connect(self._wx_thread.deleteLater)
        self._wx_thread.start()

    # =========================================================================
    # Shutdown
    # =========================================================================

    def closeEvent(self, event):
        self._voice_engine.stop()
        self._serial_worker.stop()
        self._serial_worker.wait(2000)
        event.accept()


# =============================================================================
# Entry Point
# =============================================================================

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    # Light palette
    palette = app.palette()
    palette.setColor(app.palette().Window, QColor("#F5F5F5"))
    palette.setColor(app.palette().WindowText, QColor("#333333"))
    palette.setColor(app.palette().Base, QColor("#FFFFFF"))
    palette.setColor(app.palette().Text, QColor("#333333"))
    palette.setColor(app.palette().Button, QColor("#E8E8E8"))
    palette.setColor(app.palette().ButtonText, QColor("#333333"))
    palette.setColor(app.palette().Highlight, QColor("#0078D7"))
    app.setPalette(palette)

    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
