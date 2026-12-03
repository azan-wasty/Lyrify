"""Smooth start-up and quit, the Base style, and the neutral accent."""
import re
import time
import types
from pathlib import Path

from src.core.app import AppCoordinator, STYLE_LABELS
from src.models.settings import AppSettings, DisplayStyle

UI = Path(__file__).parent.parent / "src" / "ui"


def test_quit_fades_the_pages_before_destroying_them(monkeypatch):
    js, slept = [], []
    win = types.SimpleNamespace(evaluate_js=lambda code: js.append(code))
    monkeypatch.setattr(time, "sleep", lambda s: slept.append(s))
    AppCoordinator._fade_out([None, win, win], wait=0.2)
    assert len(js) == 2 and "lyrifyClosing" in js[0] and "'closing'" in js[0]
    assert slept == [0.2]


def test_quit_does_not_wait_when_no_page_can_fade(monkeypatch):
    def broken(code):
        raise RuntimeError("window already gone")

    slept = []
    monkeypatch.setattr(time, "sleep", lambda s: slept.append(s))
    AppCoordinator._fade_out([None, types.SimpleNamespace(evaluate_js=broken)])
    assert slept == []


def test_base_style_is_registered_everywhere():
    assert DisplayStyle.BASE.value == "BASE" and STYLE_LABELS["BASE"] == "Base"
    js = (UI / "app.js").read_text(encoding="utf-8")
    assert "BASE: 'style-base'" in js and "case 'BASE'" in js
    css = (UI / "style.css").read_text(encoding="utf-8")
    assert "body.style-base .w .t::before" in css


def test_the_ui_ships_no_service_brand_colour_or_wording():
    for name in ("style.css", "settings.html", "welcome.html", "index.html", "app.js"):
        text = (UI / name).read_text(encoding="utf-8")
        assert not re.search(r"#1db954|#1ed760", text, re.I), name
    html = (UI / "index.html").read_text(encoding="utf-8")
    assert "Play something in Spotify" not in html
    assert AppSettings().highlight_color.lower() not in ("#1db954", "#1ed760")


def test_app_starts_hidden_and_reveals_when_ready():
    assert 'class="booting' in (UI / "index.html").read_text(encoding="utf-8")
    js = (UI / "app.js").read_text(encoding="utf-8")
    assert "function revealApp" in js and "revealApp();" in js and "setTimeout(revealApp" in js
