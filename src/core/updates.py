"""GitHub Releases updates: version check, download, checksum verify, install and relaunch.

Network calls go only to GitHub. Nothing personal is sent. The installer is launched
from a helper process so Lyrify can exit first and start again afterwards.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from src.version import APP_NAME, APP_VERSION

GITHUB_API = "https://api.github.com"
ALLOWED_HOSTS = frozenset({
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})
REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
UA = f"{APP_NAME}/{APP_VERSION}"
CHUNK = 256 * 1024

ProgressFn = Callable[[int, int], None]


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_allowed_url(newurl):
            raise urllib.error.URLError(f"blocked redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def is_allowed_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and host in ALLOWED_HOSTS


def version_parts(v: str) -> tuple:
    nums = tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])
    return nums or (0,)


def is_newer(latest: str, current: str) -> bool:
    return version_parts(latest) > version_parts(current)


def parse_digest(value: str) -> str:
    text = (value or "").strip().lower()
    if text.startswith("sha256:"):
        text = text[7:]
    elif text.startswith("sha256-"):
        text = text[7:]
    hex_only = re.sub(r"[^0-9a-f]", "", text)
    return hex_only if len(hex_only) == 64 else ""


def parse_checksums(text: str) -> dict:
    """Parse GNU coreutils / Get-FileHash SHA256SUMS lines into {filename: hex}."""
    out = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
        if not m:
            continue
        out[Path(m.group(2).strip()).name] = m.group(1).lower()
    return out


def pick_asset(assets: list, platform: Optional[str] = None) -> Optional[dict]:
    """Choose the installer (preferred) or portable binary for this OS."""
    platform = (platform or sys.platform).lower()
    names = [(a, str(a.get("name") or "")) for a in assets if isinstance(a, dict)]

    def _find(*preds):
        for asset, name in names:
            lower = name.lower()
            if all(p(lower) for p in preds):
                return asset
        return None

    if platform.startswith("win"):
        portable = _find(lambda n: n == "lyrify.exe")
        if portable:
            return portable
        setup = _find(lambda n: n.endswith(".exe"), lambda n: "setup" in n)
        if setup:
            return setup
        return None
    if platform == "darwin":
        return _find(lambda n: n.endswith(".dmg"))
    return None


def asset_digest(asset: dict, checksums: Optional[dict] = None) -> str:
    digest = parse_digest(str(asset.get("digest") or ""))
    if digest:
        return digest
    name = str(asset.get("name") or "")
    if checksums and name in checksums:
        return checksums[name]
    return ""


def default_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_SafeRedirect)


def _get_json(url: str, opener: urllib.request.OpenerDirector, timeout: float = 8) -> dict:
    if not is_allowed_url(url):
        raise ValueError("blocked url")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get_text(url: str, opener: urllib.request.OpenerDirector, timeout: float = 8) -> str:
    if not is_allowed_url(url):
        raise ValueError("blocked url")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/plain"})
    with opener.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def check_for_update(repo: str, current: str, platform: Optional[str] = None,
                     opener: Optional[urllib.request.OpenerDirector] = None) -> dict:
    repo = (repo or "").strip().strip("/")
    current = (current or "").lstrip("v")
    if not REPO_RE.fullmatch(repo):
        return {"available": False, "current": current,
                "error": "No release page set. Add your GitHub repo (owner/name) in Settings › About."}
    opener = opener or default_opener()
    url = f"{GITHUB_API}/repos/{repo}/releases/latest"
    try:
        data = _get_json(url, opener)
    except Exception as e:
        return {"available": False, "current": current,
                "error": f"Couldn't reach GitHub ({e.__class__.__name__})."}

    latest = str(data.get("tag_name") or data.get("name") or "").lstrip("v")
    html_url = data.get("html_url") or f"https://github.com/{repo}/releases"
    assets = list(data.get("assets") or [])
    checksums: dict = {}
    for asset in assets:
        name = str(asset.get("name") or "").lower()
        if name in {"sha256sums.txt", "sha256sums", "checksums.txt"}:
            src = asset.get("browser_download_url") or ""
            try:
                checksums = parse_checksums(_get_text(src, opener))
            except Exception:
                checksums = {}
            break

    chosen = pick_asset(assets, platform)
    payload = None
    if chosen and is_allowed_url(str(chosen.get("browser_download_url") or "")):
        payload = {
            "name": chosen.get("name") or "",
            "url": chosen.get("browser_download_url"),
            "size": int(chosen.get("size") or 0),
            "digest": asset_digest(chosen, checksums),
            "kind": _asset_kind(str(chosen.get("name") or ""), platform),
        }

    available = is_newer(latest, current)
    notes = str(data.get("body") or "").strip()
    if len(notes) > 600:
        notes = notes[:597] + "…"
    return {
        "available": available,
        "current": current,
        "latest": latest,
        "url": html_url,
        "notes": notes,
        "asset": payload,
        "can_install": bool(available and payload),
    }


def _asset_kind(name: str, platform: Optional[str] = None) -> str:
    lower = name.lower()
    platform = (platform or sys.platform).lower()
    if "setup" in lower and lower.endswith(".exe"):
        return "installer"
    if lower.endswith(".dmg"):
        return "dmg"
    if platform.startswith("win") and lower.endswith(".exe"):
        return "replace"
    return "open"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_file(path: Path, expected_size: int = 0, expected_digest: str = "") -> None:
    if not path.is_file():
        raise ValueError("Download is missing.")
    size = path.stat().st_size
    if expected_size and size != expected_size:
        raise ValueError(f"Download size mismatch ({size} bytes, expected {expected_size}).")
    if size < 1024:
        raise ValueError("Download is too small to be an installer.")
    digest = parse_digest(expected_digest)
    if digest:
        got = sha256_file(path)
        if got != digest:
            raise ValueError("Installer checksum did not match. The file was not installed.")


def download_asset(url: str, dest: Path, expected_size: int = 0, expected_digest: str = "",
                   progress: Optional[ProgressFn] = None, cancel: Optional[threading.Event] = None,
                   opener: Optional[urllib.request.OpenerDirector] = None) -> Path:
    if not is_allowed_url(url):
        raise ValueError("Download URL is not a GitHub release asset.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    if part.exists():
        try:
            part.unlink()
        except OSError:
            pass
    opener = opener or default_opener()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/octet-stream"})
    hasher = hashlib.sha256()
    written = 0
    try:
        with opener.open(req, timeout=30) as resp, part.open("wb") as out:
            total = expected_size or int(resp.headers.get("Content-Length") or 0)
            while True:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Update download was cancelled.")
                chunk = resp.read(CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                hasher.update(chunk)
                written += len(chunk)
                if progress:
                    progress(written, total)
        if expected_size and written != expected_size:
            raise ValueError(f"Download size mismatch ({written} bytes, expected {expected_size}).")
        digest = parse_digest(expected_digest)
        if digest and hasher.hexdigest() != digest:
            raise ValueError("Installer checksum did not match. The file was not installed.")
        if written < 1024:
            raise ValueError("Download is too small to be an installer.")
        os.replace(part, dest)
        return dest
    except Exception:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        raise


def frozen_app_path() -> Optional[Path]:
    if getattr(sys, "frozen", False):
        return Path(sys.executable)
    return None


def updates_dir(base: Optional[Path] = None) -> Path:
    if base is None:
        from src.core.config import config_dir
        base = config_dir()
    path = Path(base) / "updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def last_error_path(base: Optional[Path] = None) -> Path:
    return updates_dir(base) / "last-error.txt"


def read_last_error(base: Optional[Path] = None) -> str:
    path = last_error_path(base)
    try:
        text = path.read_text(encoding="utf-8").strip()
        path.unlink()
        return text
    except OSError:
        return ""


HELPER_PS1 = r'''param(
  [Parameter(Mandatory=$true)][string]$Payload,
  [Parameter(Mandatory=$true)][string]$Target,
  [Parameter(Mandatory=$true)][int]$PidToWait,
  [Parameter(Mandatory=$true)][string]$Mode,
  [Parameter(Mandatory=$true)][string]$ErrorFile
)
$ErrorActionPreference = "Stop"
$LogFile = Join-Path (Split-Path -Parent $Payload) "apply-update.log"
function Log([string]$msg) {
  try { Add-Content -LiteralPath $LogFile -Value ("{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg) -Encoding utf8 } catch {}
}
function Get-InstalledExe([string]$Fallback) {
  # The installer always writes to its own folder, which may not be where the running copy
  # (e.g. a portable Lyrify.exe in Downloads) lives. Relaunch the copy that was just installed.
  $dir = $null
  try {
    $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E1E5B7A-3C2F-4B8E-9A41-5F2C8D7E0A13}_is1"
    $dir = (Get-ItemProperty -LiteralPath $key -ErrorAction Stop).InstallLocation
  } catch {}
  if (-not $dir) { $dir = Join-Path $env:LOCALAPPDATA "Programs\Lyrify" }
  $exe = Join-Path $dir "Lyrify.exe"
  if (Test-Path -LiteralPath $exe) { return $exe }
  return $Fallback
}
function Fail([string]$msg) {
  Log "FAILED: $msg"
  Set-Content -LiteralPath $ErrorFile -Value $msg -Encoding utf8
  if (Test-Path -LiteralPath $Target) {
    Start-Process -FilePath $Target
  }
  exit 1
}
try {
  Log "helper started: mode=$Mode payload=$Payload target=$Target pid=$PidToWait"
  $proc = Get-Process -Id $PidToWait -ErrorAction SilentlyContinue
  if ($proc) { Wait-Process -Id $PidToWait -Timeout 90 -ErrorAction SilentlyContinue }
  # A single-file build also has a bootloader process that outlives the app for a moment and
  # keeps Lyrify.exe locked. Wait until no Lyrify process is left (up to 30 s) before installing.
  for ($n = 0; $n -lt 60; $n++) {
    if (-not (Get-Process -Name "Lyrify" -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Milliseconds 500
  }
  Start-Sleep -Seconds 1
  $Launch = $Target
  if ($Mode -eq "installer") {
    $InstallLog = Join-Path (Split-Path -Parent $Payload) "installer.log"
    $p = Start-Process -FilePath $Payload -ArgumentList @("/VERYSILENT","/NORESTART","/SUPPRESSMSGBOXES","/CLOSEAPPLICATIONS","/FORCECLOSEAPPLICATIONS","/LOG=`"$InstallLog`"") -Wait -PassThru
    if ($p.ExitCode -ne 0) { Fail "Installer exited with code $($p.ExitCode). See $InstallLog" }
    Log "installer exit code $($p.ExitCode)"
    $Launch = Get-InstalledExe $Target
  } elseif ($Mode -eq "replace") {
    $copied = $false
    for ($n = 0; $n -lt 20; $n++) {
      try { Copy-Item -LiteralPath $Payload -Destination $Target -Force; $copied = $true; break }
      catch { Start-Sleep -Seconds 1 }
    }
    if (-not $copied) { Fail "Could not replace Lyrify.exe (file in use)." }
  } else {
    Fail "Unknown update mode $Mode"
  }
  Log "launching $Launch"
  if (Test-Path -LiteralPath $Launch) {
    Start-Process -FilePath $Launch
  }
  Remove-Item -LiteralPath $Payload -Force -ErrorAction SilentlyContinue
  if (Test-Path -LiteralPath $ErrorFile) { Remove-Item -LiteralPath $ErrorFile -Force -ErrorAction SilentlyContinue }
} catch {
  Fail $_.Exception.Message
}
'''

HELPER_SH = r'''#!/bin/bash
set -euo pipefail
PAYLOAD="$1"
TARGET="$2"
PID_TO_WAIT="$3"
MODE="$4"
ERROR_FILE="$5"
fail() {
  printf '%s\n' "$1" > "$ERROR_FILE"
  open -a "$TARGET" 2>/dev/null || true
  exit 1
}
if kill -0 "$PID_TO_WAIT" 2>/dev/null; then
  while kill -0 "$PID_TO_WAIT" 2>/dev/null; do sleep 1; done
fi
sleep 1
if [ "$MODE" = "dmg" ]; then
  open "$PAYLOAD" || fail "Could not open the downloaded disk image."
else
  fail "Unknown update mode $MODE"
fi
'''


def write_helper(directory: Path, windows: Optional[bool] = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    if windows is None:
        windows = sys.platform == "win32"
    if windows:
        path = directory / "apply-update.ps1"
        path.write_text(HELPER_PS1, encoding="utf-8")
        return path
    path = directory / "apply-update.sh"
    path.write_text(HELPER_SH, encoding="utf-8", newline="\n")
    try:
        path.chmod(path.stat().st_mode | 0o111)
    except OSError:
        pass
    return path


def install_command(payload: Path, target: Path, mode: str, pid: int, helper: Path,
                    error_file: Path) -> list:
    if helper.suffix.lower() == ".ps1":
        return [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-WindowStyle", "Hidden", "-File", str(helper),
            "-Payload", str(payload),
            "-Target", str(target),
            "-PidToWait", str(pid),
            "-Mode", mode,
            "-ErrorFile", str(error_file),
        ]
    return ["bash", str(helper), str(payload), str(target), str(pid), mode, str(error_file)]


def clean_child_env(env: Optional[dict] = None) -> dict:
    """Environment for the update helper, and so for the Lyrify it relaunches.

    A single-file PyInstaller exe unpacks itself into a temp folder and tells its children where
    it is through environment variables. A relaunched Lyrify.exe that inherits them reuses that
    folder, which is deleted as soon as this process exits, so the new copy silently fails to
    start. Dropping them (and asking the bootloader to reset) makes it a fresh top-level launch.
    """
    out = dict(os.environ if env is None else env)
    for key in list(out):
        if key == "_MEIPASS2" or key.startswith("_PYI"):
            out.pop(key, None)
    out["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return out


def spawn_installer(payload: Path, target: Path, mode: str, directory: Path,
                    pid: Optional[int] = None) -> list:
    """Start the helper that waits for this process, applies the update, and relaunches."""
    helper = write_helper(directory, windows=sys.platform == "win32")
    error_file = last_error_path(directory.parent if directory.name == "updates" else directory)
    cmd = install_command(payload, target, mode, pid or os.getpid(), helper, error_file)
    kwargs: dict[str, Any] = {"close_fds": True, "env": clean_child_env()}
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
        kwargs["stdin"] = subprocess.DEVNULL
        kwargs["stdout"] = subprocess.DEVNULL
        kwargs["stderr"] = subprocess.DEVNULL
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, **kwargs)
    return cmd


def idle_status(current: str = APP_VERSION, extra: Optional[dict] = None) -> dict:
    status = {
        "state": "idle",
        "current": current,
        "latest": "",
        "url": "",
        "notes": "",
        "available": False,
        "can_install": False,
        "progress": 0.0,
        "bytes": 0,
        "total": 0,
        "error": "",
        "asset_name": "",
        "kind": "",
    }
    if extra:
        status.update(extra)
    return status
