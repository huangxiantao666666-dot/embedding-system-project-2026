#!/usr/bin/env python3
"""
S800 Smart Networked Clock System — Digital Twin PC Application
Python + PyQt5 + pyserial

Entry point: run this file to launch the PC application.
"""

import sys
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
from ui.mirror_panel import MirrorPanel
from ui.control_panel import ControlPanel
from ui.log_widget import LogWidget


class MainWindow(QMainWindow):
    """Main application window."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(1150, 720)
        self.resize(1200, 780)

        # Dark theme
        self.setStyleSheet(
            "QMainWindow { background-color: #141428; color: #ddd; }"
            "QWidget { background-color: #141428; color: #ddd; }"
            "QLabel { background: transparent; }"
            "QToolBar { background-color: #1c1c3a; border-bottom: 1px solid #333; spacing: 6px; }"
            "QStatusBar { background-color: #1c1c3a; border-top: 1px solid #333; color: #aaa; }"
            "QSplitter::handle { background-color: #333; width: 2px; }"
        )

        # --- Serial Worker ---
        self._serial_worker = SerialWorker()
        self._serial_worker.line_received.connect(self._on_serial_line)
        self._serial_worker.error_occurred.connect(self._on_serial_error)
        self._serial_worker.connected_changed.connect(self._on_connection_changed)
        self._serial_worker.start()

        # Auto Day/Night timer
        self._auto_dn_enabled = False
        self._auto_dn_last_state = None
        self._auto_dn_timer = QTimer()
        self._auto_dn_timer.timeout.connect(self._auto_dn_check)
        self._auto_dn_timer.start(60000)

        # NTP dedup: prevent concurrent syncs
        self._ntp_in_progress = False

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

        # --- Toolbar ---
        self._build_toolbar()

        # --- Central Widget ---
        splitter = QSplitter(Qt.Horizontal)
        splitter.setStyleSheet("QSplitter::handle { background-color: #444; }")

        self._mirror_panel = MirrorPanel()
        self._mirror_panel.key_pressed.connect(self._on_virtual_key)
        splitter.addWidget(self._mirror_panel)

        self._control_panel = ControlPanel(stats_logger=self._stats_logger)
        self._control_panel.command_request.connect(self._send_command)
        self._control_panel.ntp_sync_requested.connect(self._ntp_sync)
        self._control_panel.auto_dn_toggled.connect(self._on_auto_dn_toggled)
        self._control_panel.voice_test_requested.connect(self._on_voice_test)
        self._control_panel.weather_requested.connect(self._weather_fetch)
        splitter.addWidget(self._control_panel)
        splitter.setSizes([520, 560])
        self.setCentralWidget(splitter)

        # --- Log Dock ---
        self._log_widget = LogWidget()
        dock = QDockWidget("Send/Receive Log", self)
        dock.setWidget(self._log_widget)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        dock.setStyleSheet(
            "QDockWidget { color: #ccc; }"
            "QDockWidget::title { background-color: #1c1c3a; padding: 4px; }"
        )
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)

        # --- Status Bar ---
        self._status_conn = QLabel("Disconnected")
        self._status_fmt = QLabel("FMT: --")
        self._status_mode = QLabel("MODE: --")
        self._status_alarm = QLabel("ALARM: --")
        self._status_ntp = QLabel("")
        self._status_uptime = QLabel("")

        self._status_conn.setStyleSheet("color: #FF6666; font-weight: bold; padding: 0 10px;")
        self._status_fmt.setStyleSheet("padding: 0 8px; border-left: 1px solid #444;")
        self._status_mode.setStyleSheet("padding: 0 8px; border-left: 1px solid #444;")
        self._status_alarm.setStyleSheet("padding: 0 8px; border-left: 1px solid #444;")
        self._status_ntp.setStyleSheet("padding: 0 8px; border-left: 1px solid #444; color: #888;")
        self._status_uptime.setStyleSheet("padding: 0 8px; border-left: 1px solid #444; color: #888;")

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
            "QComboBox { background: #222; color: #ddd; padding: 2px 4px; }"
            "QComboBox::drop-down { border: none; }"
        )
        self._refresh_ports()
        toolbar.addWidget(self._port_combo)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setStyleSheet(
            "QPushButton { background: #333; color: #ddd; padding: 3px 8px; border: 1px solid #555; }"
            "QPushButton:hover { background: #444; }"
        )
        refresh_btn.clicked.connect(self._refresh_ports)
        toolbar.addWidget(refresh_btn)

        self._connect_btn = QPushButton("Connect")
        self._connect_btn.setStyleSheet(
            "QPushButton { background: #226622; color: #ddd; font-weight: bold;"
            "  padding: 3px 16px; border: 1px solid #2a2; border-radius: 3px; }"
            "QPushButton:hover { background: #228822; }"
            "QPushButton[connected=\"true\"] { background: #882222; border-color: #a22; }"
        )
        self._connect_btn.clicked.connect(self._toggle_connection)
        toolbar.addWidget(self._connect_btn)

        toolbar.addSeparator()

        self._voice_btn = QPushButton("Voice: ON")
        self._voice_btn.setCheckable(True)
        self._voice_btn.setChecked(True)
        self._voice_btn.setStyleSheet(
            "QPushButton { background: #226622; color: #ddd; font-weight: bold;"
            "  padding: 3px 12px; border: 1px solid #2a2; border-radius: 3px; }"
            "QPushButton:hover { background: #228822; }"
            "QPushButton:checked { background: #882222; border-color: #a22; }"
        )
        self._voice_btn.toggled.connect(self._on_voice_toggled)
        toolbar.addWidget(self._voice_btn)

    # =========================================================================
    # Serial Connection Management
    # =========================================================================

    def _refresh_ports(self):
        current = self._port_combo.currentText()
        self._port_combo.clear()
        ports = [p.device for p in serial.tools.list_ports.comports()]
        if not ports:
            if sys.platform.startswith('win'):
                for i in range(1, 17):
                    name = f"COM{i}"
                    try:
                        s = serial.Serial(name)
                        s.close()
                        ports.append(name)
                    except (OSError, serial.SerialException):
                        pass
        self._port_combo.addItems(ports)
        if current and current in ports:
            self._port_combo.setCurrentText(current)
        if not ports:
            self._log_widget.append_info("No serial ports found")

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
            self._status_conn.setStyleSheet("color: #66FF66; font-weight: bold; padding: 0 10px;")
            self._connect_btn.setText("Disconnect")
            self._connect_btn.setProperty("connected", "true")
            self._connect_btn.setStyleSheet(
                "QPushButton { background: #882222; color: #ddd; font-weight: bold;"
                "  padding: 3px 16px; border: 1px solid #a22; border-radius: 3px; }"
                "QPushButton:hover { background: #aa2222; }"
            )
            QTimer.singleShot(400, self._sync_on_connect)
        else:
            self._stats_logger.log("connection", "disconnect", port)
            self._status_conn.setStyleSheet("color: #FF6666; font-weight: bold; padding: 0 10px;")
            self._status_fmt.setText("FMT: --")
            self._status_mode.setText("MODE: --")
            self._status_alarm.setText("ALARM: --")
            self._status_uptime.setText("")
            self._connect_btn.setText("Connect")
            self._connect_btn.setProperty("connected", "false")
            self._connect_btn.setStyleSheet(
                "QPushButton { background: #226622; color: #ddd; font-weight: bold;"
                "  padding: 3px 16px; border: 1px solid #2a2; border-radius: 3px; }"
                "QPushButton:hover { background: #228822; }"
            )

    def _send_command(self, cmd):
        if not self._serial_worker.is_connected():
            QMessageBox.warning(self, "Not Connected", "Connect to a serial port first.")
            return
        self._serial_worker.enqueue(cmd)
        self._log_widget.append_send(cmd)
        if '*RST' in cmd.upper():
            self._stats_logger.log("reset", "rst_command")

    def _sync_on_connect(self):
        if not self._serial_worker.is_connected():
            return
        for cmd in ["*PING", "*GET:DISPLAY", "*GET:FORMAT"]:
            self._serial_worker.enqueue(cmd + "\r\n")
            self._log_widget.append_send(cmd + "\r\n")
        # Auto-fetch weather on connect so USER2 has data ready
        QTimer.singleShot(600, self._weather_fetch)

    def _on_virtual_key(self, name):
        self._send_command(f"*SET:KEY {name}\r\n")
        if name == "USER1":
            server = self._control_panel._ntp_combo.currentText()
            self._log_widget.append_info(f"Virtual USER1 — triggering NTP sync from {server}")
            self._ntp_sync(server)
        elif name == "USER2":
            self._log_widget.append_info("Virtual USER2 — fetching weather + display")
            self._weather_fetch()

    # =========================================================================
    # Serial Line Dispatch
    # =========================================================================

    def _on_serial_line(self, line):
        parsed = ProtocolParser.parse(line)
        self._log_widget.append_recv(parsed)

        if parsed['type'] == 'event':
            cat = parsed['category']
            data = parsed['data']

            if cat == 'DISP' and isinstance(data, dict):
                self._mirror_panel.update_display(
                    data.get('chars', '________'),
                    data.get('dp_hex', '00')
                )
                # §4.3: Hourly voice chime
                chars = data.get('chars', '________')
                try:
                    h = int(chars[0:2])
                    m = int(chars[2:4])
                    s = int(chars[4:6])
                    if m == 0 and s == 0 and h != self._last_announced_hour:
                        self._last_announced_hour = h
                        self._log_widget.append_info(f"Hourly chime: {h}:00")
                        self._voice_engine.speak(f"现在是北京时间{h}点整")
                except (ValueError, IndexError):
                    pass
            elif cat == 'LED':
                self._mirror_panel.update_leds(data if isinstance(data, int) else 0)
            elif cat == 'MODE':
                night = (data == 'NIGHT')
                self._mirror_panel.set_night(night)
                self._status_mode.setText(f"MODE: {data}")
                color = "#6688FF" if night else "#FFAA33"
                self._status_mode.setStyleSheet(
                    f"color: {color}; padding: 0 8px; border-left: 1px solid #444;"
                )
            elif cat == 'ALARM':
                self._status_alarm.setText("ALARM: ON")
                self._status_alarm.setStyleSheet(
                    "color: #FF4444; padding: 0 8px; border-left: 1px solid #444;"
                )
                self._stats_logger.log("alarm", "start")
                self._voice_engine.speak("闹钟时间到")
            elif cat == 'ALARM_OFF':
                self._status_alarm.setText("ALARM: OFF")
                self._status_alarm.setStyleSheet(
                    "color: #888; padding: 0 8px; border-left: 1px solid #444;"
                )
                self._stats_logger.log("alarm", "stop")
            elif cat == 'EDIT' and isinstance(data, dict):
                if data.get('target') == 'ALARM':
                    self._status_alarm.setText("ALARM: ON")
                    self._status_alarm.setStyleSheet(
                        "color: #FF4444; padding: 0 8px; border-left: 1px solid #444;"
                    )
            elif cat == 'KEY':
                if data == 'USER1':
                    self._mirror_panel.highlight_button('USER1')
                    server = self._control_panel._ntp_combo.currentText()
                    self._log_widget.append_info(f"USER1 pressed — triggering NTP sync from {server}")
                    self._ntp_sync(server)
                elif data == 'USER2':
                    import time
                    now_ms = time.time() * 1000
                    if now_ms - self._last_user2_evt < 800:
                        return  # debounce: ignore repeated USER2 events
                    self._last_user2_evt = now_ms
                    self._mirror_panel.highlight_button('USER2')
                    self._log_widget.append_info("USER2 pressed — fetching weather + display")
                    self._weather_fetch()
                else:
                    self._mirror_panel.highlight_button(data)

        elif parsed['type'] == 'response':
            cat = parsed['category']
            data = parsed['data']
            if cat == 'DISPLAY':
                self._status_mode.setText(f"DISP: {'ON' if data else 'OFF'}")
            elif cat == 'FORMAT':
                self._status_fmt.setText(f"FMT: {data}")
                color = "#FFAA33" if data == 'RIGHT' else "#88AAFF"
                self._status_fmt.setStyleSheet(
                    f"color: {color}; padding: 0 8px; border-left: 1px solid #444;"
                )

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
        """Send time-set commands staggered by 80ms to avoid MCU buffer overflow."""
        def send_next(idx):
            if idx < len(cmds):
                self._serial_worker.enqueue(cmds[idx])
                self._log_widget.append_send(cmds[idx])
                if idx + 1 < len(cmds):
                    QTimer.singleShot(80, lambda: send_next(idx + 1))
        send_next(0)

    def _ntp_sync(self, server="ntp.aliyun.com"):
        if not self._serial_worker.is_connected():
            QMessageBox.warning(self, "Not Connected", "Connect to board first.")
            return
        if self._ntp_in_progress:
            self._log_widget.append_info("NTP sync already in progress — skipped")
            return
        self._ntp_in_progress = True
        self._status_ntp.setText("NTP: syncing...")
        self._status_ntp.setStyleSheet(
            "color: #FFAA33; padding: 0 8px; border-left: 1px solid #444;"
        )

        # 2-second fallback: if NTP doesn't respond, use PC local time
        self._ntp_fallback_timer = QTimer()
        self._ntp_fallback_timer.setSingleShot(True)
        self._ntp_fallback_timer.timeout.connect(self._ntp_fallback_local)
        self._ntp_fallback_timer.start(2000)

        fallbacks = ["ntp.aliyun.com", "cn.pool.ntp.org",
                     "pool.ntp.org", "time.windows.com"]
        servers = [server] + [s for s in fallbacks if s != server]
        self._log_widget.append_info(f"NTP syncing — tries: {' → '.join(servers)}")

        class NtpThread(QThread):
            result_ready = pyqtSignal(object)

            def __init__(self, servers, parent=None):
                super().__init__(parent)
                self._servers = servers

            def run(self):
                last_err = "unknown"
                for srv in self._servers:
                    try:
                        client = ntplib.NTPClient()
                        response = client.request(srv, version=3, timeout=2)
                        dt = datetime.fromtimestamp(response.tx_time, tz=timezone.utc) + timedelta(hours=8)
                        self.result_ready.emit((True, srv, dt, None))
                        return
                    except Exception as e:
                        last_err = str(e)
                        continue
                self.result_ready.emit((False, self._servers[0], None, last_err))

        def on_done(result):
            if not self._ntp_in_progress:
                return  # Fallback already used
            self._ntp_fallback_timer.stop()
            success, srv, dt, err = result
            if success:
                cmds = [
                    f"*SET:DATE YEAR MONTH DATE {dt.year} {dt.month:02d} {dt.day:02d}\r\n",
                    f"*SET:TIME HOUR MIN SEC {dt.hour:02d} {dt.minute:02d} {dt.second:02d}\r\n",
                    "*NTP SYNC\r\n",
                ]
                self._send_ntp_cmds(cmds)
                self._stats_logger.log("timesync", "ntp", srv)
                self._log_widget.append_info(
                    f"NTP synced from {srv}: {dt.strftime('%Y-%m-%d %H:%M:%S')} BJT")
                self._ntp_in_progress = False
                self._status_ntp.setText(f"NTP: {dt.strftime('%H:%M:%S')}")
                self._status_ntp.setStyleSheet(
                    "color: #66FF66; padding: 0 8px; border-left: 1px solid #444;")
            else:
                self._ntp_in_progress = False
                self._stats_logger.log("error", "ntp_fail", err)
                self._log_widget.append_info(f"NTP sync failed: {err}")
                self._status_ntp.setText("NTP: failed")
                self._status_ntp.setStyleSheet(
                    "color: #FF4444; padding: 0 8px; border-left: 1px solid #444;")

        self._ntp_thread = NtpThread(servers)
        self._ntp_thread.result_ready.connect(on_done)
        self._ntp_thread.finished.connect(self._ntp_thread.deleteLater)
        self._ntp_thread.start()

    def _ntp_fallback_local(self):
        """Fallback: use PC local time when NTP doesn't respond within 2 seconds."""
        if not self._ntp_in_progress:
            return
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
            f"NTP timeout (2s) — using PC local time: {now.strftime('%Y-%m-%d %H:%M:%S')}")
        self._status_ntp.setText(f"LOCAL: {now.strftime('%H:%M:%S')}")
        self._status_ntp.setStyleSheet(
            "color: #FFAA33; padding: 0 8px; border-left: 1px solid #444;")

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

    def _auto_dn_check(self):
        if not self._auto_dn_enabled or not self._serial_worker.is_connected():
            return
        now = datetime.now()
        try:
            city = LocationInfo("Beijing", "China", "Asia/Shanghai", 39.9042, 116.4074)
            s = sun(city.observer, date=date.today())
            sr = s["sunrise"].astimezone(city.tzinfo)
            ss = s["sunset"].astimezone(city.tzinfo)
            sr_h, sr_m = sr.hour, sr.minute
            ss_h, ss_m = ss.hour, ss.minute
        except Exception:
            sr_h, sr_m, ss_h, ss_m = 6, 0, 18, 0
        sunrise_mins = sr_h * 60 + sr_m
        sunset_mins = ss_h * 60 + ss_m
        now_mins = now.hour * 60 + now.minute
        state = "DAY" if sunrise_mins <= now_mins < sunset_mins else "NIGHT"
        if state != self._auto_dn_last_state:
            self._auto_dn_last_state = state
            cmd = f"*SET:MODE {state}\r\n"
            self._serial_worker.enqueue(cmd)
            self._log_widget.append_send(cmd)
            self._log_widget.append_info(
                f"Auto Day/Night: switched to {state} "
                f"(sunrise {sr_h:02d}:{sr_m:02d}, sunset {ss_h:02d}:{ss_m:02d})")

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
                    url = "https://wttr.in/Beijing?format=%C+%t"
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

    # Global dark palette
    palette = app.palette()
    palette.setColor(app.palette().Window, QColor("#141428"))
    palette.setColor(app.palette().WindowText, QColor("#ddd"))
    palette.setColor(app.palette().Base, QColor("#1a1a2e"))
    palette.setColor(app.palette().Text, QColor("#ddd"))
    palette.setColor(app.palette().Button, QColor("#2a2a45"))
    palette.setColor(app.palette().ButtonText, QColor("#ddd"))
    palette.setColor(app.palette().Highlight, QColor("#335588"))
    app.setPalette(palette)

    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
