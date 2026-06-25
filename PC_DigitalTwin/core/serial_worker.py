"""
S800 Serial Worker — background thread for serial I/O.
Reads lines from the board, sends commands from a queue.
"""

import queue
import threading

import serial

from PyQt5.QtCore import QThread, pyqtSignal

from .constants import BAUD_RATE


class SerialWorker(QThread):
    """Background serial I/O thread. Reads lines, sends commands from queue."""
    line_received = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    connected_changed = pyqtSignal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._serial = None
        self._running = False
        self._send_queue = queue.Queue()
        self._lock = threading.Lock()
        self._port_name = ""

    def connect_port(self, port_name):
        with self._lock:
            try:
                self._serial = serial.Serial(port_name, BAUD_RATE, timeout=0.1)
                self._port_name = port_name
            except serial.SerialException as e:
                raise e
        self.connected_changed.emit(True, port_name)

    def disconnect(self):
        with self._lock:
            if self._serial and self._serial.is_open:
                try:
                    self._serial.close()
                except Exception:
                    pass
            self._serial = None
            self._port_name = ""
        self.connected_changed.emit(False, "")

    def is_connected(self):
        with self._lock:
            return self._serial is not None and self._serial.is_open

    def enqueue(self, cmd):
        self._send_queue.put(cmd)

    def run(self):
        self._running = True
        while self._running:
            with self._lock:
                ser = self._serial
            if ser and ser.is_open:
                try:
                    while ser.in_waiting > 0:
                        line_bytes = ser.readline()
                        if not line_bytes:
                            break
                        line = line_bytes.decode('ascii', errors='replace').strip()
                        if line:
                            self.line_received.emit(line)
                except serial.SerialException as e:
                    self.error_occurred.emit(f"Serial error: {e}")
                    self.disconnect()
                except Exception as e:
                    self.error_occurred.emit(f"Unexpected error: {e}")

                # Drain send queue — pace sends so the board has time to
                # process each command before the next one arrives.
                while not self._send_queue.empty():
                    try:
                        cmd = self._send_queue.get_nowait()
                        with self._lock:
                            if self._serial and self._serial.is_open:
                                self._serial.write(cmd.encode('ascii', errors='replace'))
                                self._serial.flush()
                        # Small gap between consecutive commands
                        if not self._send_queue.empty():
                            self.msleep(80)
                    except queue.Empty:
                        break
                    except serial.SerialException as e:
                        self.error_occurred.emit(f"Write error: {e}")
                    except Exception as e:
                        self.error_occurred.emit(f"Send error: {e}")

            self.msleep(3)

    def stop(self):
        self._running = False
        self.disconnect()
