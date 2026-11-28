r"""Start Lyrify when you sign in to Windows or macOS (per-user, no admin needed).

On Windows, uses the standard HKCU ...\CurrentVersion\Run key.
On macOS, uses ~/Library/LaunchAgents/com.lyrify.app.plist.
"""
import logging
import os
import plistlib
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("Lyrify")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Lyrify"
PLIST_LABEL = "com.lyrify.app"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{PLIST_LABEL}.plist"

try:
    import winreg
except ImportError:  # not Windows
    winreg = None


def launch_args() -> list[str]:
    """Program arguments used to launch Lyrify at sign-in."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    script = Path(__file__).resolve().parents[2] / "run_lyrify.py"
    if sys.platform == "win32":
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        interpreter = pythonw if pythonw.exists() else Path(sys.executable)
        return [str(interpreter), str(script)]
    return [sys.executable, str(script)]


def launch_command() -> str:
    """The command Windows should run at sign-in."""
    return " ".join(f'"{arg}"' for arg in launch_args())


def _launchctl(action: str) -> None:
    """Best effort: asks launchd to pick the agent up now instead of at next sign-in."""
    if sys.platform != "darwin":
        return
    try:
        uid = os.getuid()
        if action == "bootstrap":
            subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(PLIST_PATH)],
                           capture_output=True, timeout=5)
        else:
            subprocess.run(["launchctl", "bootout", f"gui/{uid}/{PLIST_LABEL}"],
                           capture_output=True, timeout=5)
    except Exception:
        log.debug("launchctl %s failed", action, exc_info=True)


def is_enabled(key_path: str = RUN_KEY) -> bool:
    if sys.platform == "darwin":
        return PLIST_PATH.exists()
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(value)
    except OSError:
        return False


def set_enabled(enable: bool, key_path: str = RUN_KEY) -> bool:
    """Turns start-at-sign-in on or off. Returns the resulting state."""
    if sys.platform == "darwin":
        if enable:
            PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
            plist_data = {
                "Label": PLIST_LABEL,
                "ProgramArguments": launch_args(),
                "RunAtLoad": True,
            }
            with open(PLIST_PATH, "wb") as fp:
                plistlib.dump(plist_data, fp)
            _launchctl("bootstrap")
        else:
            _launchctl("bootout")
            try:
                PLIST_PATH.unlink()
            except FileNotFoundError:
                pass
        return is_enabled(key_path)

    if winreg is None:
        return False
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        if enable:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
    return is_enabled(key_path)
