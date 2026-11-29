"""GitHub Releases updater: version compare, asset pick, checksums, download, helper."""
import hashlib
import io
import json
import subprocess
import sys
import threading

import pytest

from src.core import updates
from src.core.app import AppCoordinator
from src.models.settings import AppSettings


RELEASE = {
    "tag_name": "v1.2.0",
    "html_url": "https://github.com/azan-wasty/Lyrify/releases/tag/v1.2.0",
    "body": "Fixes the thing.",
    "assets": [
        {
            "name": "Lyrify-Setup-1.2.0.exe",
            "browser_download_url": "https://github.com/azan-wasty/Lyrify/releases/download/v1.2.0/Lyrify-Setup-1.2.0.exe",
            "size": 4096,
            "digest": "sha256:" + ("ab" * 32),
        },
        {
            "name": "Lyrify.exe",
            "browser_download_url": "https://github.com/azan-wasty/Lyrify/releases/download/v1.2.0/Lyrify.exe",
            "size": 2048,
            "digest": "sha256:" + ("cd" * 32),
        },
        {
            "name": "SHA256SUMS.txt",
            "browser_download_url": "https://github.com/azan-wasty/Lyrify/releases/download/v1.2.0/SHA256SUMS.txt",
            "size": 80,
        },
        {
            "name": "Lyrify-1.2.0-macOS.dmg",
            "browser_download_url": "https://github.com/azan-wasty/Lyrify/releases/download/v1.2.0/Lyrify-1.2.0-macOS.dmg",
            "size": 5000,
        },
    ],
}


class FakeResp:
    def __init__(self, body, headers=None, url=""):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self._buf = io.BytesIO(data)
        self.headers = headers or {"Content-Length": str(len(data))}
        self.url = url

    def read(self, n=-1):
        return self._buf.read() if n is None or n < 0 else self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, mapping):
        self.mapping = mapping
        self.urls = []

    def open(self, req, timeout=None):
        url = getattr(req, "full_url", req)
        self.urls.append(url)
        if url not in self.mapping:
            raise OSError(f"unexpected {url}")
        item = self.mapping[url]
        return item if hasattr(item, "read") else FakeResp(item, url=url)


def test_version_compare():
    assert updates.version_parts("1.2.3") == (1, 2, 3)
    assert updates.version_parts("v1.0.6") == (1, 0, 6)
    assert updates.is_newer("1.0.7", "1.0.6")
    assert not updates.is_newer("1.0.6", "1.0.6")
    assert not updates.is_newer("1.0.5", "1.0.6")
    assert updates.is_newer("2.0.0", "1.9.9")


def test_repo_rejected():
    r = updates.check_for_update("", "1.0.0")
    assert r["available"] is False
    assert "error" in r
    r = updates.check_for_update("https://evil.example/x", "1.0.0")
    assert r["available"] is False


def test_allowed_urls():
    assert updates.is_allowed_url("https://github.com/azan-wasty/Lyrify/releases/download/v1/x.exe")
    assert updates.is_allowed_url("https://objects.githubusercontent.com/foo")
    assert not updates.is_allowed_url("http://github.com/x")
    assert not updates.is_allowed_url("https://evil.example/Lyrify.exe")


def test_pick_asset_prefers_windows_portable_update():
    asset = updates.pick_asset(RELEASE["assets"], "win32")
    assert asset["name"] == "Lyrify.exe"
    assert updates._asset_kind(asset["name"], "win32") == "replace"
    mac = updates.pick_asset(RELEASE["assets"], "darwin")
    assert mac["name"].endswith(".dmg")


def test_parse_checksums_and_digest():
    text = "aabbccdd" * 8 + "  Lyrify-Setup-1.2.0.exe\n# comment\n"
    parsed = updates.parse_checksums(text)
    assert parsed["Lyrify-Setup-1.2.0.exe"] == ("aabbccdd" * 8)
    assert updates.parse_digest("sha256:" + "ab" * 32) == "ab" * 32
    assert updates.parse_digest("nope") == ""


def test_check_for_update_finds_newer(tmp_path):
    sums = ("ab" * 32) + "  Lyrify-Setup-1.2.0.exe\n"
    opener = FakeOpener({
        "https://api.github.com/repos/azan-wasty/Lyrify/releases/latest": json.dumps(RELEASE),
        RELEASE["assets"][2]["browser_download_url"]: sums,
    })
    r = updates.check_for_update("azan-wasty/Lyrify", "1.0.6", platform="win32", opener=opener)
    assert r["available"] is True
    assert r["latest"] == "1.2.0"
    assert r["can_install"] is True
    assert r["asset"]["name"] == "Lyrify.exe"
    assert r["asset"]["digest"] == "cd" * 32
    assert r["asset"]["kind"] == "replace"


def test_check_for_update_up_to_date():
    opener = FakeOpener({
        "https://api.github.com/repos/azan-wasty/Lyrify/releases/latest": json.dumps(RELEASE),
        RELEASE["assets"][2]["browser_download_url"]: "",
    })
    r = updates.check_for_update("azan-wasty/Lyrify", "1.2.0", platform="win32", opener=opener)
    assert r["available"] is False
    assert r["latest"] == "1.2.0"


def test_download_and_verify(tmp_path):
    payload = b"L" * 4096
    digest = hashlib.sha256(payload).hexdigest()
    dest = tmp_path / "Lyrify-Setup-1.2.0.exe"
    url = "https://github.com/azan-wasty/Lyrify/releases/download/v1.2.0/Lyrify-Setup-1.2.0.exe"
    opener = FakeOpener({url: FakeResp(payload)})
    seen = []
    path = updates.download_asset(url, dest, expected_size=4096, expected_digest=digest,
                                  progress=lambda d, t: seen.append((d, t)), opener=opener)
    assert path == dest
    assert dest.read_bytes() == payload
    assert seen[-1][0] == 4096
    updates.verify_file(dest, expected_size=4096, expected_digest=digest)


def test_download_rejects_bad_checksum(tmp_path):
    payload = b"L" * 4096
    dest = tmp_path / "setup.exe"
    url = "https://github.com/azan-wasty/Lyrify/releases/download/v1.2.0/Lyrify-Setup-1.2.0.exe"
    opener = FakeOpener({url: FakeResp(payload)})
    with pytest.raises(ValueError, match="checksum"):
        updates.download_asset(url, dest, expected_size=4096, expected_digest="ab" * 32, opener=opener)
    assert not dest.exists()
    assert not dest.with_suffix(dest.suffix + ".part").exists()


def test_download_cancel(tmp_path):
    payload = b"L" * (512 * 1024)
    dest = tmp_path / "setup.exe"
    url = "https://github.com/azan-wasty/Lyrify/releases/download/v1.2.0/Lyrify-Setup-1.2.0.exe"
    opener = FakeOpener({url: FakeResp(payload)})
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        updates.download_asset(url, dest, expected_size=len(payload), cancel=cancel, opener=opener)
    assert not dest.exists()


def test_download_blocks_non_github(tmp_path):
    with pytest.raises(ValueError):
        updates.download_asset("https://evil.example/setup.exe", tmp_path / "x.exe")


def test_install_command_and_helper(tmp_path):
    helper = updates.write_helper(tmp_path, windows=True)
    err = tmp_path / "last-error.txt"
    cmd = updates.install_command(tmp_path / "setup.exe", tmp_path / "Lyrify.exe", "installer", 1234, helper, err)
    assert cmd[0] == "powershell.exe"
    assert "-File" in cmd
    text = helper.read_text(encoding="utf-8")
    assert "/VERYSILENT" in text
    assert "Wait-Process" in text
    sh = updates.write_helper(tmp_path, windows=False)
    cmd = updates.install_command(tmp_path / "a.dmg", tmp_path / "Lyrify.app", "dmg", 9, sh, err)
    assert cmd[0] == "bash"
    assert "open" in sh.read_text(encoding="utf-8")


def test_read_last_error_clears_file(tmp_path):
    path = updates.last_error_path(tmp_path)
    path.write_text("Installer exited with code 1.", encoding="utf-8")
    assert "Installer" in updates.read_last_error(tmp_path)
    assert not path.exists()
    assert updates.read_last_error(tmp_path) == ""


def test_coordinator_check_updates_uses_github(monkeypatch):
    def fake_check(repo, current, platform=None, opener=None):
        return {
            "available": True, "current": current, "latest": "9.9.9",
            "url": "https://github.com/azan-wasty/Lyrify/releases",
            "notes": "hello", "asset": {"name": "Lyrify-Setup-9.9.9.exe", "url": "https://github.com/x",
                                        "size": 10, "digest": "", "kind": "installer"},
            "can_install": True,
        }
    monkeypatch.setattr("src.core.updates.check_for_update", fake_check)
    c = AppCoordinator(settings=AppSettings(mock_mode=True, update_repo="azan-wasty/Lyrify"))
    result = c.check_updates()
    assert result["available"] is True
    assert result["latest"] == "9.9.9"
    assert result["state"] == "available"
    payload = c.settings_payload()
    assert payload["meta"]["update"]["latest"] == "9.9.9"
    # unpackaged (tests): install is offered as the GitHub page, not a silent installer
    assert result["can_install"] is False


def test_helper_relaunches_installed_copy_after_installer(tmp_path):
    """Regression: a portable Lyrify.exe (e.g. in Downloads) must not be relaunched as the old
    version after the installer put the new one in its own folder."""
    text = updates.write_helper(tmp_path, windows=True).read_text(encoding="utf-8")
    assert "Get-InstalledExe" in text
    assert "6E1E5B7A-3C2F-4B8E-9A41-5F2C8D7E0A13" in text
    assert "$Launch = Get-InstalledExe $Target" in text
    assert "Start-Process -FilePath $Launch" in text


def test_helper_env_resets_pyinstaller_state():
    """Regression: the relaunched exe must not inherit the dying process's unpack folder."""
    env = updates.clean_child_env({"PATH": "x", "_MEIPASS2": r"C:\Temp\_MEI123", "_PYI_APPLICATION_HOME_DIR": "y"})
    assert "_MEIPASS2" not in env
    assert not any(k.startswith("_PYI") for k in env)
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert env["PATH"] == "x"


def test_helper_waits_for_all_lyrify_processes(tmp_path):
    text = updates.write_helper(tmp_path, windows=True).read_text(encoding="utf-8-sig")
    assert "Wait-ForApp" in text
    assert "installer.log" in text


def test_helper_never_throws_when_the_app_is_already_gone(tmp_path):
    """Regression: `Get-Process -Name Lyrify` throws when nothing matches, and
    $ErrorActionPreference = "Stop" turned that into "the update never applies"."""
    text = updates.write_helper(tmp_path, windows=True).read_text(encoding="utf-8-sig")
    assert "Get-Process -Name $name -ErrorAction SilentlyContinue" in text
    assert 'Get-Process -Name "Lyrify")' not in text


@pytest.mark.skipif(sys.platform != "win32", reason="the update helper is Windows-only")
def test_helper_replaces_the_exe_when_no_process_is_running(tmp_path):
    """End to end: the real PowerShell helper, with Lyrify already closed, must swap the
    binary, stamp applied.txt, clear the payload and leave no error behind."""
    work = tmp_path / "updates"
    work.mkdir()
    payload = work / "Lyrify.exe"
    target = tmp_path / "UpdateTarget.exe"
    payload.write_bytes(b"MZ" + b"new-build" * 4096)
    target.write_bytes(b"MZ" + b"old-build" * 4096)
    expected = payload.read_bytes()
    helper = updates.write_helper(work, windows=True)
    error_file = work / "last-error.txt"
    started_file = work / "helper-started.txt"

    cmd = updates.install_command(payload, target, "replace", 0, helper, error_file, started_file)
    cmd.append("-NoLaunch")
    subprocess.run(cmd, timeout=180, check=True)

    assert target.read_bytes() == expected
    assert started_file.is_file()
    assert not error_file.exists()
    assert updates.read_applied(tmp_path)          # the stamp the next launch reads
    assert not payload.exists()
    log = (work / "apply-update.log").read_text(encoding="utf-8", errors="replace")
    assert "FAILED" not in log
    assert "replaced" in log


def test_applied_stamp_is_read_once(tmp_path):
    path = updates.applied_path(tmp_path)
    path.write_text("2026-01-01T00:00:00\n", encoding="utf-8")
    assert updates.read_applied(tmp_path).startswith("2026-01-01")
    assert updates.read_applied(tmp_path) == ""


def test_package_version_matches_app_version():
    import src
    from src.version import APP_VERSION
    assert src.__version__ == APP_VERSION


def test_cmd_fallback_helper_is_plain_batch(tmp_path):
    helper = updates.write_helper(tmp_path, windows=True, flavor="cmd")
    assert helper.name == "apply-update.cmd"
    text = helper.read_text(encoding="utf-8")
    assert "powershell" not in text.lower()                 # the point of the fallback
    assert "STARTED" in text and "applied.txt" in text       # reports in and leaves the success stamp
    assert "/VERYSILENT" in text and "copy /y" in text       # both update kinds
    cmd = updates.install_command(tmp_path / "a.exe", tmp_path / "Lyrify.exe", "replace", 7,
                                  helper, tmp_path / "err.txt", tmp_path / "started.txt")
    assert cmd[:3] == ["cmd.exe", "/d", "/c"] and cmd[3] == str(helper) and cmd[-1].endswith("started.txt")


def test_powershell_helper_is_not_started_detached():
    # DETACHED_PROCESS + CREATE_NO_WINDOW contradict each other and let the console host
    # exit without running the script (the "update helper didn't start, exit code 0" report).
    detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    for breakaway in (True, False):
        flags = updates._windows_flags(breakaway)
        assert not flags & detached
        assert flags & 0x08000000                           # CREATE_NO_WINDOW
        assert bool(flags & 0x01000000) is breakaway


def test_helper_output_is_kept_for_diagnosis(tmp_path):
    assert updates.read_helper_output(tmp_path) == ""
    updates.helper_log_path(tmp_path).write_text("powershell: file is blocked\n", encoding="utf-8")
    assert "blocked" in updates.read_helper_output(tmp_path)


class _Proc:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def test_wait_for_helper_sees_the_started_file(tmp_path):
    started = tmp_path / "helper-started.txt"
    started.write_text("x")
    assert AppCoordinator._wait_for_helper(_Proc(None), started, timeout=2) is True


def test_wait_for_helper_gives_up_when_it_exits_silently(tmp_path):
    # exit code 0 and no stamp: the helper never ran its script
    assert AppCoordinator._wait_for_helper(_Proc(0), tmp_path / "helper-started.txt", timeout=10) is False