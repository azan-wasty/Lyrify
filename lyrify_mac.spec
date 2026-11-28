# PyInstaller spec for Lyrify on macOS -> dist/Lyrify.app
import os
import re

from PyInstaller.utils.hooks import collect_all, collect_submodules

# one source of truth for the version: src/version.py
with open(os.path.join(SPECPATH, "src", "version.py"), encoding="utf-8") as _fp:
    APP_VERSION = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', _fp.read()).group(1)

datas = [("src/ui", "src/ui")]
binaries = []
hiddenimports = [
    "pystray._darwin",
    "webview.platforms.cocoa",
    "AppKit",
    "Foundation",
    "WebKit",
    "Quartz",
]

for pkg in ("webview",):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

hiddenimports += collect_submodules("syncedlyrics")

a = Analysis(
    ["run_lyrify.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "tkinter", "matplotlib", "winrt", "winsdk", "pyaudiowpatch"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Lyrify",
    icon="assets/Lyrify.icns",
    console=False,
    upx=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Lyrify",
)

app = BUNDLE(
    coll,
    name="Lyrify.app",
    icon="assets/Lyrify.icns",
    bundle_identifier="com.lyrify.app",
    info_plist={
        "CFBundleName": "Lyrify",
        "CFBundleDisplayName": "Lyrify",
        "CFBundleShortVersionString": APP_VERSION,
        "CFBundleVersion": APP_VERSION,
        "LSUIElement": True,
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSAppleEventsUsageDescription": "Lyrify uses AppleScript to read the currently playing song and control playback in Spotify and Apple Music.",
    },
)
