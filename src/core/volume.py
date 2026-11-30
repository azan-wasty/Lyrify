"""System output volume (0-100) for the miniplayer's volume slider.

Windows: the default speakers' endpoint volume through pycaw (Core Audio).
macOS:   `osascript` (no extra packages).
Anywhere else, or if the audio API can't be reached, get_volume() returns None and the
miniplayer simply doesn't show a volume control.
"""
import logging
import subprocess
import sys

log = logging.getLogger("Lyrify")


def _clamp(level) -> int:
    return max(0, min(100, int(round(float(level)))))


# ---------------------------------------------------------------- Windows
def _win_endpoint():
    """The IAudioEndpointVolume of the default output device (pycaw 2024+ and the older API)."""
    import comtypes
    try:
        comtypes.CoInitialize()      # the bridge calls us from worker threads
    except OSError:
        pass                         # this thread already has COM
    from pycaw.pycaw import AudioUtilities
    speakers = AudioUtilities.GetSpeakers()
    endpoint = getattr(speakers, "EndpointVolume", None)
    if endpoint is not None:
        return endpoint
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume
    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def _win_get():
    return _clamp(_win_endpoint().GetMasterVolumeLevelScalar() * 100)


def _win_set(level: int):
    endpoint = _win_endpoint()
    endpoint.SetMasterVolumeLevelScalar(level / 100.0, None)
    if level > 0:
        try:
            endpoint.SetMute(0, None)    # dragging the slider up from zero should be audible
        except Exception:
            pass


# ---------------------------------------------------------------- macOS
def _mac_osascript(script: str) -> str:
    out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=3)
    return out.stdout.strip()


def _mac_get():
    return _clamp(_mac_osascript("output volume of (get volume settings)"))


def _mac_set(level: int):
    _mac_osascript(f"set volume output volume {level}")


# ---------------------------------------------------------------- public
def get_volume():
    """0-100, or None when the system volume can't be read here."""
    try:
        if sys.platform == "win32":
            return _win_get()
        if sys.platform == "darwin":
            return _mac_get()
    except Exception:
        log.debug("Reading the system volume failed", exc_info=True)
    return None


def set_volume(level) -> bool:
    level = _clamp(level)
    try:
        if sys.platform == "win32":
            _win_set(level)
            return True
        if sys.platform == "darwin":
            _mac_set(level)
            return True
    except Exception:
        log.debug("Setting the system volume failed", exc_info=True)
    return False
