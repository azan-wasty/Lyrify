"""OS helpers: monitors, fullscreen detection, battery, hotkeys, logging.

Windows and macOS share this module. Anything that needs a platform API is
guarded, so the rest of the app (and the tests) run anywhere.
"""
import ctypes
import logging
import logging.handlers
import os
import socket
import subprocess
import sys
import tempfile
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
PLATFORM_NAME = "macOS" if IS_MACOS else ("Windows" if IS_WINDOWS else sys.platform)
log = logging.getLogger("Lyrify")


# ---------------- logging ----------------
def setup_logging(directory: Path) -> Path:
    """Rotating log file; also catches crashes. Packaged apps have no console, so errors go here."""
    log_dir = Path(directory) / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:                       # settings folder not writable: log to the temp folder instead
        import tempfile
        log_dir = Path(tempfile.gettempdir()) / "Lyrify" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "Lyrify.log"
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=512_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root.handlers):
        root.addHandler(handler)

    def _excepthook(exc_type, exc, tb):
        log.critical("Unhandled error", exc_info=(exc_type, exc, tb))
    sys.excepthook = _excepthook
    threading.excepthook = lambda a: log.critical("Unhandled error in thread %s", a.thread, exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    return log_dir


# ---------------- messages, WebView2, single instance ----------------
MB_OK, MB_YESNO, MB_ICONINFO, MB_ICONWARN, MB_ICONERROR, IDYES = 0x0, 0x4, 0x40, 0x30, 0x10, 6
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"


def _applescript_literal(text: str) -> str:
    """A double-quoted AppleScript string literal, line breaks included."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + escaped.replace("\r\n", "\n").replace("\n", '" & return & "') + '"'


def message_box(text: str, title: str = "Lyrify", flags: int = MB_ICONINFO) -> int:
    """Displays a native message dialog on Windows or macOS."""
    if IS_MACOS:
        try:
            msg, name = _applescript_literal(text), _applescript_literal(title)
            if flags & MB_YESNO:
                script = (f"display dialog {msg} with title {name} "
                          'buttons {"No", "Yes"} default button "Yes"')
                res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=30)
                return IDYES if "button returned:Yes" in res.stdout else 0
            script = f"display dialog {msg} with title {name} buttons {{\"OK\"}} default button \"OK\""
            subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=30)
        except Exception:
            print(f"{title}: {text}")
        return 0
    if not IS_WINDOWS:
        print(f"{title}: {text}")
        return 0
    try:
        return ctypes.windll.user32.MessageBoxW(None, text, title, flags | 0x10000)  # MB_SETFOREGROUND
    except Exception:
        return 0


def webview2_installed() -> bool:
    """The Microsoft Edge WebView2 Runtime draws the lyrics; it ships with Windows 11 and most Windows 10 PCs."""
    if not IS_WINDOWS:
        return True
    import winreg
    guid = r"{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    places = [
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\Microsoft\\EdgeUpdate\\Clients\\" + guid),
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\" + guid),
        (winreg.HKEY_CURRENT_USER, "Software\\Microsoft\\EdgeUpdate\\Clients\\" + guid),
    ]
    for hive, key in places:
        try:
            with winreg.OpenKey(hive, key) as k:
                version, _ = winreg.QueryValueEx(k, "pv")
                if version and version != "0.0.0.0":
                    return True
        except OSError:
            continue
    return False


SHOW_SETTINGS_EVENT = r"Local\LyrifyShowSettings"
SECOND_LAUNCH_SOCKET = Path(tempfile.gettempdir()) / f"lyrify-{getattr(os, 'getuid', lambda: 0)()}.sock"
_second_launch_server: Optional[socket.socket] = None


def signal_running_instance() -> bool:
    """A second launch asks the running copy to open its settings window instead of doing nothing."""
    if IS_MACOS:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(1.0)
                sock.connect(str(SECOND_LAUNCH_SOCKET))
                sock.sendall(b"show-settings")
            return True
        except OSError:
            return False
    if not IS_WINDOWS:
        return False
    k32 = ctypes.windll.kernel32
    k32.OpenEventW.restype = wintypes.HANDLE
    handle = k32.OpenEventW(0x0002, False, SHOW_SETTINGS_EVENT)   # EVENT_MODIFY_STATE
    if not handle:
        return False
    k32.SetEvent(handle)
    k32.CloseHandle(handle)
    return True


def listen_for_second_launch(callback: Callable[[], None]) -> None:
    if IS_MACOS:
        _listen_macos(callback)
        return
    if not IS_WINDOWS:
        return
    k32 = ctypes.windll.kernel32
    k32.CreateEventW.restype = wintypes.HANDLE
    handle = k32.CreateEventW(None, False, False, SHOW_SETTINGS_EVENT)   # auto-reset

    def _wait():
        while True:
            if k32.WaitForSingleObject(handle, 0xFFFFFFFF) == 0:
                try:
                    callback()
                except Exception:
                    log.exception("Opening settings for a second launch failed")
    threading.Thread(target=_wait, daemon=True, name="second-launch").start()


def _listen_macos(callback: Callable[[], None]) -> None:
    """A tiny Unix socket in the temp folder; a second launch connects and asks for settings."""
    global _second_launch_server
    try:
        SECOND_LAUNCH_SOCKET.unlink()
    except OSError:
        pass
    try:
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(SECOND_LAUNCH_SOCKET))
        server.listen(4)
    except OSError:
        log.debug("Could not listen for a second launch", exc_info=True)
        return
    _second_launch_server = server

    def _accept():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.recv(64)
                except OSError:
                    pass
            try:
                callback()
            except Exception:
                log.exception("Opening settings for a second launch failed")
    threading.Thread(target=_accept, daemon=True, name="second-launch").start()


def next_backoff(previous: float, floor: float = 2.0, ceiling: float = 30.0) -> float:
    """Retry delays that grow 2, 4, 8 ... up to 30 s, so a missing device doesn't spin."""
    return min(ceiling, max(floor, previous * 2))


# ---------------- monitors ----------------
class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFOEX(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT), ("rcWork", _RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


def list_monitors() -> List[Dict]:
    """Monitors in screen coordinates, primary first: [{name, x, y, w, h, work:(x,y,w,h), primary, label}]."""
    if IS_MACOS:
        try:
            from AppKit import NSScreen
            screens = NSScreen.screens() or []
            if screens:
                main_h = int(screens[0].frame().size.height)
                found = []
                for idx, sc in enumerate(screens):
                    f = sc.frame()
                    vf = sc.visibleFrame()
                    w, h = int(f.size.width), int(f.size.height)
                    x = int(f.origin.x)
                    # Convert Cocoa bottom-left origin to top-left origin
                    y = main_h - int(f.origin.y + f.size.height)
                    wy = main_h - int(vf.origin.y + vf.size.height)
                    primary = (idx == 0)
                    name = str(sc.localizedName()) if hasattr(sc, "localizedName") else f"Display {idx + 1}"
                    found.append({
                        "name": name,
                        "x": x,
                        "y": y,
                        "w": w,
                        "h": h,
                        "work": (int(vf.origin.x), wy, int(vf.size.width), int(vf.size.height)),
                        "primary": primary,
                        "label": f"{'Main display' if primary else name} ({w}×{h})",
                    })
                return found
        except Exception:
            log.debug("NSScreen query failed, falling back to default screen size", exc_info=True)
        return [{"name": "Primary", "x": 0, "y": 0, "w": 1920, "h": 1080,
                 "work": (0, 25, 1920, 1055), "primary": True, "label": "Main display (1920×1080)"}]

    if not IS_WINDOWS:
        return [{"name": "Primary", "x": 0, "y": 0, "w": 1920, "h": 1080,
                 "work": (0, 0, 1920, 1040), "primary": True, "label": "Main display (1920×1080)"}]
    user32 = ctypes.windll.user32
    old = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    found = []
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(_RECT), wintypes.LPARAM)

    def cb(hmon, hdc, rect, lparam):
        info = _MONITORINFOEX()
        info.cbSize = ctypes.sizeof(_MONITORINFOEX)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            m, wk = info.rcMonitor, info.rcWork
            found.append({
                "name": info.szDevice.replace("\\\\.\\", ""),
                "x": m.left, "y": m.top, "w": m.right - m.left, "h": m.bottom - m.top,
                "work": (wk.left, wk.top, wk.right - wk.left, wk.bottom - wk.top),
                "primary": bool(info.dwFlags & 1),
            })
        return True

    user32.EnumDisplayMonitors(None, None, PROC(cb), 0)
    if old:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))
    found.sort(key=lambda m: (not m["primary"], m["x"], m["y"]))
    for i, m in enumerate(found):
        m["label"] = f"{'Main display' if m['primary'] else 'Display ' + str(i + 1)} ({m['w']}×{m['h']})"
    return found


def monitor_rect(index: int) -> Tuple[int, int, int, int]:
    mons = list_monitors()
    m = mons[index] if 0 <= index < len(mons) else mons[0]
    return m["x"], m["y"], m["w"], m["h"]


# ---------------- fullscreen apps / battery ----------------
def fullscreen_app_running() -> bool:
    """True while a game, fullscreen video or presentation has the screen."""
    if IS_MACOS:
        return _macos_fullscreen_app()
    if not IS_WINDOWS:
        return False
    state = ctypes.c_int(0)
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
    except Exception:
        return False
    # 2 = busy (fullscreen app), 3 = D3D fullscreen, 4 = presentation mode
    return state.value in (2, 3, 4)


def _macos_fullscreen_app() -> bool:
    """A layer-0 window of the frontmost app that fills a whole screen (no permissions needed)."""
    try:
        import Quartz
        from AppKit import NSScreen, NSWorkspace

        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is None or front.processIdentifier() == os.getpid():
            return False
        pid = front.processIdentifier()
        screens = [(int(s.frame().size.width), int(s.frame().size.height)) for s in (NSScreen.screens() or [])]
        if not screens:
            return False
        windows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID) or []
        for w in windows:
            if w.get("kCGWindowOwnerPID") != pid or int(w.get("kCGWindowLayer", 1)) != 0:
                continue
            bounds = w.get("kCGWindowBounds") or {}
            width, height = int(bounds.get("Width", 0)), int(bounds.get("Height", 0))
            if any(width >= sw - 2 and height >= sh - 2 for sw, sh in screens):
                return True
        return False
    except Exception:
        log.debug("Fullscreen detection failed", exc_info=True)
        return False


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]


def on_battery() -> bool:
    if IS_MACOS:
        try:
            out = subprocess.check_output(["pmset", "-g", "batt"], text=True, timeout=1.5)
            return "Battery Power" in out
        except Exception:
            return False
    if not IS_WINDOWS:
        return False
    st = _SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return False
    return st.ACLineStatus == 0


def system_reduce_motion() -> bool:
    """Windows 'Animation effects' off or macOS Reduce Motion -> the user wants less motion."""
    if IS_MACOS:
        try:
            from AppKit import NSWorkspace
            return bool(NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion())
        except Exception:
            return False
    if not IS_WINDOWS:
        return False
    enabled = wintypes.BOOL(True)
    SPI_GETCLIENTAREAANIMATION = 0x1042
    if ctypes.windll.user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0):
        return not enabled.value
    return False


# ---------------- global hotkeys ----------------
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
VK = {"L": 0x4C, "S": 0x53, "O": 0x4F, "LEFT": 0x25, "RIGHT": 0x27}
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012

HOTKEY_MODS_LABEL = "⌘⌥" if IS_MACOS else "Ctrl+Alt"
# (label, Windows modifiers, Windows virtual key, macOS virtual key code)
DEFAULT_HOTKEYS = {
    "toggle": (f"{HOTKEY_MODS_LABEL}L", MOD_CONTROL | MOD_ALT, VK["L"], 37),
    "next_style": (f"{HOTKEY_MODS_LABEL}S", MOD_CONTROL | MOD_ALT, VK["S"], 1),
    "settings": (f"{HOTKEY_MODS_LABEL}O", MOD_CONTROL | MOD_ALT, VK["O"], 31),
    "earlier": (f"{HOTKEY_MODS_LABEL}←", MOD_CONTROL | MOD_ALT, VK["LEFT"], 123),
    "later": (f"{HOTKEY_MODS_LABEL}→", MOD_CONTROL | MOD_ALT, VK["RIGHT"], 124),
}


def hotkey_labels() -> List[str]:
    """The shortcut labels shown in Settings and the menu, for this OS."""
    return [spec[0] for spec in DEFAULT_HOTKEYS.values()]


# Carbon is deprecated but still the only way to register a system-wide
# shortcut on macOS without asking for Accessibility permission.
CARBON_PATH = "/System/Library/Frameworks/Carbon.framework/Carbon"
kEventClassKeyboard, kEventHotKeyPressed = 0x6B657962, 5
kEventParamDirectObject, typeEventHotKeyID = 0x2D2D2D2D, 0x686B6964
MAC_MOD_CMD, MAC_MOD_OPTION = 0x0100, 0x0800
HOTKEY_SIGNATURE = 0x4C595246            # 'LYRF'

_EVENT_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


class _EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


def _carbon():
    """Loads Carbon once (macOS only); raises when it isn't available."""
    lib = getattr(_carbon, "_lib", None)
    if lib is not None:
        return lib
    lib = ctypes.CDLL(CARBON_PATH)
    lib.GetApplicationEventTarget.restype = ctypes.c_void_p
    lib.InstallEventHandler.restype = ctypes.c_int32
    lib.InstallEventHandler.argtypes = [ctypes.c_void_p, _EVENT_HANDLER, ctypes.c_ulong,
                                        ctypes.POINTER(_EventTypeSpec), ctypes.c_void_p,
                                        ctypes.POINTER(ctypes.c_void_p)]
    lib.RegisterEventHotKey.restype = ctypes.c_int32
    lib.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _EventHotKeyID,
                                        ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    lib.GetEventParameter.restype = ctypes.c_int32
    lib.GetEventParameter.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                      ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
    lib.UnregisterEventHotKey.restype = ctypes.c_int32
    lib.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
    lib.RemoveEventHandler.restype = ctypes.c_int32
    lib.RemoveEventHandler.argtypes = [ctypes.c_void_p]
    _carbon._lib = lib
    return lib


class HotkeyListener:
    """Registers system-wide shortcuts.

    Windows needs them read from the thread that registered them, so they get
    their own thread; macOS uses Carbon hotkeys on the app's main run loop.
    """

    def __init__(self, handlers: Dict[str, Callable[[], None]]):
        self.handlers = handlers
        self.thread_id = 0
        self.registered: List[str] = []
        self.failed: List[str] = []
        self._thread: Optional[threading.Thread] = None
        self._mac_refs: List[ctypes.c_void_p] = []
        self._mac_ids: Dict[int, Callable[[], None]] = {}
        self._mac_handler = None
        self._mac_handler_ref: Optional[ctypes.c_void_p] = None
        self._mac_carbon = None

    def start(self) -> None:
        if self._thread or self._mac_refs:
            return
        if IS_MACOS:
            self._start_macos()
        elif IS_WINDOWS:
            ready = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True, name="hotkeys")
            self._thread.start()
            ready.wait(2)

    @staticmethod
    def _run_handler(handler: Callable[[], None]) -> None:
        try:
            handler()
        except Exception:
            log.exception("Hotkey handler failed")

    # ---- macOS ----
    def _start_macos(self) -> None:
        try:
            carbon = self._mac_carbon = _carbon()
            spec = _EventTypeSpec(kEventClassKeyboard, kEventHotKeyPressed)

            def _on_hotkey(_call_ref, event, _user_data):
                hk = _EventHotKeyID()
                status = carbon.GetEventParameter(
                    event, kEventParamDirectObject, typeEventHotKeyID, None,
                    ctypes.sizeof(hk), None, ctypes.byref(hk))
                if status == 0:
                    handler = self._mac_ids.get(hk.id)
                    if handler:
                        # Carbon calls us on the Cocoa main thread; some window calls wait
                        # for that same thread, so run the action somewhere else.
                        threading.Thread(target=self._run_handler, args=(handler,),
                                         daemon=True, name="hotkey-action").start()
                return 0

            self._mac_handler = _EVENT_HANDLER(_on_hotkey)
            target = carbon.GetApplicationEventTarget()
            handler_ref = ctypes.c_void_p()
            if carbon.InstallEventHandler(target, self._mac_handler, 1, ctypes.byref(spec),
                                          None, ctypes.byref(handler_ref)) != 0:
                raise OSError("InstallEventHandler failed")
            self._mac_handler_ref = handler_ref

            for i, (name, (label, _mods, _vk, keycode)) in enumerate(DEFAULT_HOTKEYS.items(), start=1):
                if name not in self.handlers:
                    continue
                ref = ctypes.c_void_p()
                status = carbon.RegisterEventHotKey(
                    keycode, MAC_MOD_CMD | MAC_MOD_OPTION,
                    _EventHotKeyID(HOTKEY_SIGNATURE, i), target, 0, ctypes.byref(ref))
                if status == 0:
                    self._mac_refs.append(ref)
                    self._mac_ids[i] = self.handlers[name]
                    self.registered.append(label)
                else:
                    self.failed.append(label)   # another app already owns it
            if self.failed:
                log.warning("Hotkeys already in use by another app: %s", ", ".join(self.failed))
        except Exception:
            log.warning("Global hotkeys aren't available on this Mac", exc_info=True)
            self.failed = [label for name, (label, *_rest) in DEFAULT_HOTKEYS.items() if name in self.handlers]

    # ---- Windows ----
    def _run(self, ready: threading.Event) -> None:
        user32 = ctypes.windll.user32
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        ids = {}
        for i, (name, (label, mods, vk, _keycode)) in enumerate(DEFAULT_HOTKEYS.items(), start=1):
            if name not in self.handlers:
                continue
            if user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                ids[i] = name
                self.registered.append(label)
            else:
                self.failed.append(label)   # another app already owns it
        if self.failed:
            log.warning("Hotkeys already in use by another app: %s", ", ".join(self.failed))
        ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    self.handlers[ids[msg.wParam]]()
                except Exception:
                    log.exception("Hotkey handler failed")
        for i in ids:
            user32.UnregisterHotKey(None, i)

    def stop(self) -> None:
        if IS_MACOS:
            if self._mac_carbon is not None:
                for ref in self._mac_refs:
                    try:
                        self._mac_carbon.UnregisterEventHotKey(ref)
                    except Exception:
                        pass
                if self._mac_handler_ref is not None:
                    try:
                        self._mac_carbon.RemoveEventHandler(self._mac_handler_ref)
                    except Exception:
                        pass
            self._mac_refs = []
            self._mac_ids = {}
            self._mac_handler = None
            self._mac_handler_ref = None
            return
        if self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            self.thread_id = 0
            self._thread = None
