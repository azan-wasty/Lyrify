r"""Start Lyrify when you sign in to Windows or macOS (per-user, no admin needed).

On Windows, uses the standard HKCU ...\CurrentVersion\Run key.
On macOS, uses ~/Library/LaunchAgents/com.lyrify.app.plist.
"""
import logging
import plistlib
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


def mac_plist() -> dict:
    """The LaunchAgent that starts Lyrify when you sign in."""
    return {
        "Label": PLIST_LABEL,
        "ProgramArguments": launch_args(),
        "RunAtLoad": True,
        "ProcessType": "Interactive",
        "LimitLoadToSessionType": "Aqua",      # only in a normal graphical login, never over SSH
    }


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
        # launchd reads ~/Library/LaunchAgents at the next sign-in. We deliberately don't
        # `launchctl bootstrap` now (RunAtLoad would start a second copy that just pops
        # open Settings) or `bootout` on disable (that would stop the running app).
        if enable:
            PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(PLIST_PATH, "wb") as fp:
                plistlib.dump(mac_plist(), fp)
        else:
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
