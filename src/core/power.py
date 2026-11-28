"""Keep the display awake while music plays (Windows and macOS)."""
import ctypes
import logging
import os
import subprocess
import sys
from typing import Optional

log = logging.getLogger("Lyrify")


class PowerManager:
    """Stops the screen dimming or sleeping while the lyrics are showing."""

    # Windows kernel32 execution state flags
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    ES_DISPLAY_REQUIRED = 0x00000002

    def __init__(self):
        self._is_inhibited = False
        self._is_windows = sys.platform == "win32"
        self._is_macos = sys.platform == "darwin"
        self._caffeinate: Optional[subprocess.Popen] = None

    @property
    def is_inhibited(self) -> bool:
        return self._is_inhibited

    def prevent_sleep(self, enable: bool) -> bool:
        """Enables or disables screen keep-awake state."""
        if self._is_macos:
            return self._prevent_sleep_macos(enable)
        if not self._is_windows:
            self._is_inhibited = enable
            return True

        try:
            if enable:
                flags = self.ES_CONTINUOUS | self.ES_DISPLAY_REQUIRED | self.ES_SYSTEM_REQUIRED
                result = ctypes.windll.kernel32.SetThreadExecutionState(flags)
                self._is_inhibited = (result != 0)
                return self._is_inhibited
            else:
                result = ctypes.windll.kernel32.SetThreadExecutionState(self.ES_CONTINUOUS)
                self._is_inhibited = False
                return True
        except Exception:
            self._is_inhibited = False
            return False

    def _prevent_sleep_macos(self, enable: bool) -> bool:
        """Runs `caffeinate` for as long as this process lives; stops it when not needed."""
        try:
            if enable and self._caffeinate is None:
                self._caffeinate = subprocess.Popen(
                    ["caffeinate", "-dims", "-w", str(os.getpid())],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif not enable and self._caffeinate is not None:
                self._caffeinate.terminate()
                self._caffeinate = None
            self._is_inhibited = enable
            return True
        except Exception:
            log.debug("Could not keep the display awake", exc_info=True)
            self._is_inhibited = False
            return False

    def __del__(self):
        # Reset state upon cleanup
        if self._is_inhibited:
            try:
                self.prevent_sleep(False)
            except Exception:
                pass
