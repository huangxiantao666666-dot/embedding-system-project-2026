"""
Voice Engine — Windows TTS via PowerShell subprocess (§4.3 self-designed feature).

Each speak() call spawns an independent PowerShell process that runs
asynchronously — no COM threading, no pyttsx3, no blocking the GUI.
"""

import subprocess

from PyQt5.QtCore import QThread, pyqtSignal


class VoiceEngine(QThread):
    """Text-to-speech engine using Windows SAPI via PowerShell subprocess."""

    voice_error = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._enabled = True
        self._active_processes = []

    def set_enabled(self, enabled):
        self._enabled = enabled
        if not enabled:
            self._cancel_all()

    def is_enabled(self):
        return self._enabled

    def speak(self, text):
        if not self._enabled:
            return
        safe = text.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$s.Speak('{}')".format(safe)
        )
        try:
            proc = subprocess.Popen(
                ['powershell', '-Command', ps],
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            self._active_processes.append(proc)
            self._cleanup_procs()
        except Exception as e:
            self.voice_error.emit(f"Voice TTS failed: {e}")

    def _cleanup_procs(self):
        self._active_processes = [p for p in self._active_processes if p.poll() is None]

    def _cancel_all(self):
        for p in self._active_processes:
            try:
                p.kill()
            except Exception:
                pass
        self._active_processes.clear()

    def run(self):
        self.exec_()

    def stop(self):
        self._enabled = False
        self._cancel_all()
        self.quit()
        self.wait(2000)
