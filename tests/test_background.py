"""Background layers: dim and blur must stack, the black background must be black, the wallpaper has its own layer."""
import re
from pathlib import Path

UI = Path(__file__).parent.parent / "src" / "ui"
CSS = (UI / "style.css").read_text(encoding="utf-8")
JS = (UI / "app.js").read_text(encoding="utf-8")
HTML = (UI / "index.html").read_text(encoding="utf-8")


def _rules(css, needle):
    """(selector, body) of every rule whose selector mentions `needle` (comments and extra whitespace removed)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(" ".join(m.group(1).split()), m.group(2)) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css) if needle in m.group(1)]


def test_dim_and_blur_are_composed_in_one_filter_so_they_stack():
    wall = dict(_rules(CSS, ".bg-wall"))[".bg-wall"]
    assert "blur(var(--wall-blur))" in wall and "brightness(calc(1 - var(--wall-dim" in wall
    # exactly one rule gives the album art its filter: nothing later can replace it and drop an effect
    # (the miniplayer has its own, darker treatment for its small window)
    art = [body for sel, body in _rules(CSS, ".bg-blur") if "filter:" in body and "mode-mini" not in sel]
    assert len(art) == 1 and "blur(var(--album-blur))" in art[0] and "brightness(calc(1 - var(--wall-dim" in art[0]
    assert "body.wall-dim" not in CSS and "body.wall-blur" not in CSS


def test_dim_setting_means_how_much_to_darken():
    # 0 = untouched, 0.8 = darkest: brightness is 1 - dim, never the dim value itself
    assert not re.search(r"brightness\(var\(--wall-dim", CSS)
    assert JS.count("'--wall-dim'") == 1 and "'--wall-blur', s.wall_blur" in JS


def test_black_background_is_pure_black():
    rule = dict(_rules(CSS, 'data-fsbg="black"]'))
    assert rule['body.mode-fullscreen[data-fsbg="black"]'].replace(" ", "").replace("\n", "") == "background:#000;"
    assert "opacity:0" in rule['body.mode-fullscreen[data-fsbg="black"] .bg-overlay'].replace(" ", "")


def test_wallpaper_has_its_own_full_screen_layer_for_desktop_and_fullscreen():
    assert 'class="bg-wall"' in HTML
    shown = " ".join(sel for sel, body in _rules(CSS, ".bg-wall") if "opacity: 1" in body)
    assert "body.mode-wallpaper .bg-wall" in shown and 'data-fsbg="wallpaper"] .bg-wall' in shown
    assert "inset:" in dict(_rules(CSS, ".bg-wall"))[".bg-wall"]
    # the page body no longer paints the wallpaper (that left it covering only part of the screen)
    assert not re.search(r"body\.mode-wallpaper\s*\{[^}]*var\(--wall", CSS)
