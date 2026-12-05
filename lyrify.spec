# PyInstaller spec for Lyrify -> dist/Lyrify.exe (single file, no console window)
# Build with:  powershell -ExecutionPolicy Bypass -File build.ps1
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [("src/ui", "src/ui")]
binaries = []
hiddenimports = [
    "pystray._win32",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "clr",
    # only the WinRT namespaces Lyrify actually uses
    "winrt.windows.media.control",
    "winrt.windows.storage.streams",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
]

for pkg in ("webview", "clr_loader", "pythonnet", "pyaudiowpatch", "pycaw", "comtypes"):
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
    excludes=["pytest", "tkinter", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Lyrify",
    icon="assets/Lyrify.ico",
    version="assets/version_info.generated.txt",
    console=False,
    upx=False,
    runtime_tmpdir=None,
)
