#!/usr/bin/env python3
"""
Lyrify: word-by-word synced lyrics for Windows.

Settings are saved between runs; command-line options override them for one run.
On Windows it also works as a screensaver when renamed to .scr (/s, /c, /p arguments).
"""
import argparse
import logging
import os
import sys
from pathlib import Path

from src.core.app import AppCoordinator
from src.core.config import ConfigStore
from src.core import autostart, system
from src.core.tray import TrayApp
from src.models.settings import DisplayMode, DisplayStyle

STYLES = [s.value.lower() for s in DisplayStyle]
MODES = {
    "wallpaper": DisplayMode.DESKTOP_WALLPAPER,
    "fullscreen": DisplayMode.FULLSCREEN_AMBIENT,
    "lockscreen": DisplayMode.FULLSCREEN_AMBIENT,
    "overlay": DisplayMode.DESKTOP_OVERLAY,
    "desktop": DisplayMode.DESKTOP_OVERLAY,
}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Lyrify: word-by-word synced lyrics for Windows")
    parser.add_argument("--demo", action="store_true", help="Offline demo mode with the built-in original songs")
    parser.add_argument("--style", choices=STYLES, help="Display style for this run")
    parser.add_argument("--desktop", action="store_true", help="Floating window mode for this run")
    parser.add_argument("--pin", action="store_true", help="Keep the floating window on top")
    parser.add_argument("--mode", choices=list(MODES), help="Display mode for this run (default: saved setting)")
    parser.add_argument("--offset", type=int, help="Global timing offset in milliseconds")
    parser.add_argument("--no-tray", action="store_true", help="No tray icon")
    parser.add_argument("--no-keep-awake", action="store_true", help="Let the display sleep while music plays")
    parser.add_argument("--settings", action="store_true", help="Open the settings window on start")
    return parser.parse_args(argv)


def screensaver_command(argv):
    """Windows calls screensavers with /s (run), /c[:hwnd] (configure) or /p <hwnd> (preview)."""
    if sys.platform != "win32" or not argv:
        return None
    a = argv[0].lower()
    if a.startswith("/s") or a.startswith("-s"):
        return "run"
    if a.startswith("/c") or a.startswith("-c"):
        return "config"
    if a.startswith("/p") or a.startswith("-p"):
        return "preview"
    return None


def _mutex(name: str) -> bool:
    """Returns True if another copy already holds this lock."""
    if sys.platform == "darwin":
        import fcntl
        safe = "".join(c if c.isalnum() else "_" for c in name)
        lock_path = f"/tmp/{safe}.lock"
        fp = open(lock_path, "w")
        try:
            fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            globals().setdefault("_lock_files", []).append(fp)
            return False
        except OSError:
            fp.close()
            return True
    if sys.platform != "win32":
        return False
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    globals().setdefault("_mutexes", []).append(kernel32.CreateMutexW(None, False, name))
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def run_screensaver(cmd: str, store: ConfigStore) -> None:
    if cmd == "preview":
        return   # the tiny preview box in Screen Saver Settings isn't supported
    if cmd == "config":
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, "Lyrify's options live in its tray icon: right-click it and choose Settings.",
            "Lyrify screensaver", 0x40)
        return
    if _mutex(r"Local\LyrifyScreensaver"):
        return
    settings = store.load()
    settings.display_mode = DisplayMode.FULLSCREEN_AMBIENT
    settings.mock_mode = os.environ.get("Lyrify_DEMO") == "1"   # developer switch for testing
    coordinator = AppCoordinator(settings=settings, config=None, screensaver=True)   # never overwrite your settings
    coordinator.launch_window()


def main(argv=None):
    """Runs the app; any failure ends in a readable message, never a silent exit."""
    try:
        _main(argv)
    except SystemExit:
        raise
    except Exception as e:
        logging.getLogger("Lyrify").critical("Lyrify failed to start", exc_info=True)
        system.message_box(
            f"Lyrify ran into a problem and has to close.\n\n{e.__class__.__name__}: {e}\n\n"
            f"Details are in the log folder:\n{_log_dir_hint()}",
            "Lyrify", system.MB_ICONERROR)


def _log_dir_hint() -> str:
    default = "~/Library/Application Support/Lyrify/logs" if sys.platform == "darwin" else "%APPDATA%\\Lyrify\\logs"
    return str(globals().get("_LOG_DIR") or default)


def _main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        store = ConfigStore()
    except OSError:                         # settings folder unusable: keep going with a temp one
        import tempfile
        store = ConfigStore(Path(tempfile.gettempdir()) / "Lyrify")
    log_dir = system.setup_logging(store.dir)
    globals()["_LOG_DIR"] = log_dir
    log = logging.getLogger("Lyrify")

    if not system.webview2_installed():
        answer = system.message_box(
            "Lyrify needs the Microsoft Edge WebView2 Runtime to draw the lyrics, and it isn't installed.\n\n"
            "Open the download page now? (It's free, from Microsoft, and takes a minute.)",
            "Lyrify", system.MB_YESNO | system.MB_ICONWARN)
        if answer == system.IDYES:
            if sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", system.WEBVIEW2_URL])
            else:
                os.startfile(system.WEBVIEW2_URL)
        log.error("WebView2 Runtime missing")
        return

    ss = screensaver_command(argv)
    if ss:
        run_screensaver(ss, store)
        return

    args = parse_args(argv)
    if _mutex(r"Local\LyrifySingleInstance"):
        # already running: bring up its settings instead of silently doing nothing
        if not system.signal_running_instance():
            where = "menu bar" if sys.platform == "darwin" else "tray"
            system.message_box(f"Lyrify is already running. Click its icon in the {where} (by the clock).")
        return

    # If start-with-Windows is on, keep it pointing at wherever the app lives now
    try:
        if autostart.is_enabled():
            autostart.set_enabled(True)
    except OSError:
        pass

    settings = store.load()
    if args.style:
        settings.display_style = DisplayStyle[args.style.upper()]
    if args.desktop:
        settings.display_mode = DisplayMode.DESKTOP_OVERLAY
    elif args.mode:
        settings.display_mode = MODES[args.mode]
    if args.pin:
        settings.always_on_top = True
    if args.offset is not None:
        settings.timing_offset_ms = args.offset
    if args.no_keep_awake:
        settings.keep_awake = False
    settings.mock_mode = args.demo or os.environ.get("Lyrify_DEMO") == "1"

    log.info("Starting Lyrify (mode=%s, style=%s, demo=%s)", settings.display_mode.value,
             settings.display_style.value, settings.mock_mode)
    coordinator = AppCoordinator(settings=settings, config=store)
    coordinator.log_dir = log_dir
    system.listen_for_second_launch(coordinator.open_settings_window)

    tray = None
    if not args.no_tray:
        try:
            tray = TrayApp(coordinator)
            tray.start()
        except Exception:
            log.exception("Could not start the tray icon")
            tray = None
            shortcut = "the Lyrify menu bar" if sys.platform == "darwin" else "Ctrl+Alt+O"
            system.message_box(f"Lyrify couldn't add its {system.PLATFORM_NAME} icon, so it'll run without one.\n\n"
                               f"Open Settings from {shortcut} any time (you can quit from there).",
                               "Lyrify", system.MB_ICONWARN)

    if args.settings:
        coordinator._open_on_start = "settings"
    elif not settings.welcomed:
        coordinator._open_on_start = "welcome"
    else:
        from src.core.telemetry import CURRENT_TELEMETRY_NOTICE_VERSION
        if settings.telemetry_notice_version < CURRENT_TELEMETRY_NOTICE_VERSION:
            coordinator._open_on_start = "telemetry_notice"
    try:
        coordinator.launch_window()
    except KeyboardInterrupt:
        coordinator.quit()
    finally:
        if tray:
            tray.stop()


if __name__ == "__main__":
    main()
