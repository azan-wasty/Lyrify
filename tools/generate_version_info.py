"""Generate PyInstaller's Windows version resource from the canonical app version."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.version import APP_VERSION


def version_info_text(version: str) -> str:
    parts = version.split(".")
    if not 1 <= len(parts) <= 4 or any(not part.isdigit() for part in parts):
        raise ValueError(f"APP_VERSION must contain one to four numeric components: {version!r}")
    version_tuple = tuple(int(part) for part in parts) + (0,) * (4 - len(parts))
    file_version = repr(version_tuple)
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={file_version}, prodvers={file_version}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'Lyrify'),
        StringStruct('FileDescription', 'Lyrify'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'Lyrify'),
        StringStruct('OriginalFilename', 'Lyrify.exe'),
        StringStruct('ProductName', 'Lyrify'),
        StringStruct('ProductVersion', '{version}'),
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def main() -> None:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "version_info.txt"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(version_info_text(APP_VERSION), encoding="utf-8")


if __name__ == "__main__":
    main()
