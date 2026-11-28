from src.core.app import AppCoordinator
from src.audio.capture import AudioAnalyzer
from src.models.settings import AppSettings


def test_long_gap_means_the_pc_slept():
    assert AppCoordinator.woke_from_sleep(100.0, 130.0)
    assert not AppCoordinator.woke_from_sleep(100.0, 100.6)
    assert not AppCoordinator.woke_from_sleep(0.0, 500.0)        # first turn: no previous time


def test_resume_resets_timers_and_restarts_audio():
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    c.bridge.last_poll = 1.0
    c._offline_retry = 999
    c.audio._reopen.clear()
    c._on_resume()
    assert c.bridge.last_poll > 1.0 and c._offline_retry == 0
    assert c.audio._reopen.is_set()


def test_quit_still_exits_when_stop_fails(monkeypatch):
    import src.core.app as app
    c = AppCoordinator(settings=AppSettings(mock_mode=True))
    monkeypatch.setattr(c, "stop", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    exited = []
    monkeypatch.setattr(app.os, "_exit", lambda code: exited.append(code))
    c.quit()
    assert exited == [0]


def test_audio_restart_flag():
    a = AudioAnalyzer()
    a.restart()
    assert a._reopen.is_set()
