"""Regression tests for the shared motion/readability fixes and style upgrades."""
from pathlib import Path

from src.core.app import STYLE_LABELS
from src.models.settings import AppSettings

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "src" / "ui"
JS = (UI / "app.js").read_text(encoding="utf-8")
CSS = (UI / "style.css").read_text(encoding="utf-8")
SETTINGS_HTML = (UI / "settings.html").read_text(encoding="utf-8")


def test_mood_multiplies_style_duration_instead_of_overriding():
    fn = JS[JS.index("function motionFor"):JS.index("function writeVars")]
    assert "MOOD_TEMPO" in fn
    assert "Math.round(base[0] * mult)" in fn
    # No early mood returns before the style switch
    before_switch = fn[:fn.index("switch (style)")]
    assert "mood === 'soft'" not in before_switch
    assert "mood === 'smooth'" not in before_switch
    assert "mood === 'neon'" not in before_switch
    assert "mood === 'heavy'" not in before_switch


def test_scroll_blur_and_far_line_opacity_and_enlarge():
    fn = JS[JS.index("function scrollLayout"):JS.index("function notesLayout")]
    assert "baseS * 1.12" in fn
    assert "0.40" in fn
    assert "0.6 : 1.5" in fn


def test_notes_and_code_handle_rtl():
    notes = JS[JS.index("function notesLayout"):JS.index("function editorialLayout")]
    assert "lineRtl" in notes and "rightEdge" in notes and "hdrText" in notes
    code = JS[JS.index("function codeLayout"):JS.index("function lineWords")]
    assert "lineRtl" in code and "rightCol" in code and "code_show_comments" in code


def test_constellation_branches_web_upgrades():
    assert "name: 'Orion'" in JS and "revealAll" in JS
    assert "cname:" not in JS and "constellation-name" not in CSS
    assert "br-curve" in JS and "leaf-bud" in JS and "leaf-bud" in CSS
    assert "web-dot" in JS and "spoke-pulse" in JS and "spokePulse" in CSS


def test_fisheye_has_optical_curvature():
    assert "fxTilt" in JS and "fxCurveDir" in JS
    assert "perspective: 720px" in CSS and "rotateX(var(--fx-tilt" in CSS
    assert "scaleX(" in JS and "translateY(" in JS


def test_code_editorial_notes_messages_visual_upgrades():
    assert "code:panel" in JS and "code:hline" in JS and "code-dots" in CSS and "code-gdiv" in CSS
    assert "ed:kicker" in JS and "ed:num" in JS and "ed:bar" in JS and "ed-kicker" in CSS
    assert "notes-back" in JS and "notes-foot" in JS and "repeating-linear-gradient" in CSS
    assert "msg:hdr" in JS and "msg-av" in CSS and "msg-live" in CSS


def test_style_labels_and_settings_toggles():
    assert STYLE_LABELS["VISUAL"] == "Stack"
    s = AppSettings()
    assert s.base_next_line is True
    assert s.code_show_comments is True
    assert 'data-setting="base_next_line"' in SETTINGS_HTML
    assert 'data-setting="code_show_comments"' in SETTINGS_HTML
    assert "Base, Notes, Editorial" in SETTINGS_HTML


def test_read_along_and_kinetic_style_upgrades():
    assert "messageSideForLine" in JS and "msg-typing" in JS
    assert "pickEditorialSerifIndex" in JS and "FILLER_WORDS" in JS
    assert "codeTokenKind" in JS
    assert "Math.max(0, wi - 4)" in JS and "stamp-ring" in JS and "stamp-shake" in JS
    assert "holdSpan >= 0.25" in JS
    assert "rm-reused" in JS and "rm-joined" in JS
    assert "orbit:ring" in JS and "orbit-ring" in CSS
    assert "tiltDamp" in JS and "DEPTH_FADE" in JS
    assert "nextline:" in JS and "next-line-preview" in CSS
