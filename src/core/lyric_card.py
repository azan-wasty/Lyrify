"""Render a shareable lyric card image (PNG) in Lyrify's active style and theme."""
from __future__ import annotations

import base64
import io
import math
import os
import re
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont


CARD_SIZE = (1080, 1080)  # Instagram square


def _parse_hex(color: str, fallback: Tuple[int, int, int] = (167, 139, 250)) -> Tuple[int, int, int]:
    s = str(color or "").strip()
    m = re.match(r"^#?([0-9a-fA-F]{6})$", s)
    if m:
        val = int(m.group(1), 16)
        return (val >> 16) & 255, (val >> 8) & 255, val & 255
    m = re.search(r"rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)", s)
    if m:
        return int(m.group(1)) & 255, int(m.group(2)) & 255, int(m.group(3)) & 255
    return fallback


def _contrast_ink(rgb: Tuple[int, int, int]) -> Tuple[int, int, int]:
    def _lin(v: int) -> float:
        x = v / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])
    return (11, 11, 12) if (lum + 0.05) / 0.05 >= 1.05 / (lum + 0.05) else (255, 255, 255)


def _decode_artwork(data: str) -> Optional[Image.Image]:
    if not data or len(data) < 32:
        return None
    raw = data.split(",", 1)[1] if data.startswith("data:") and "," in data else data
    try:
        img = Image.open(io.BytesIO(base64.b64decode(raw)))
        return img.convert("RGBA")
    except Exception:
        return None


def _load_font(family: str, size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fam = (family or "").lower()
    candidates = []
    if "georgia" in fam or "serif" in fam:
        candidates += ["georgiab.ttf" if bold else "georgia.ttf", "Georgia Bold.ttf", "Georgia.ttf"]
    elif "code" in fam or "mono" in fam or "consolas" in fam:
        candidates += ["consolab.ttf" if bold else "consola.ttf", "CascadiaCode.ttf"]
    elif "bahnschrift" in fam:
        candidates += ["bahnschrift.ttf"]
    elif "impact" in fam:
        candidates += ["impact.ttf"]
    elif "arial" in fam:
        candidates += ["ariblk.ttf" if bold else "arial.ttf", "arialbd.ttf" if bold else "arial.ttf"]
    candidates += [
        "seguisb.ttf" if bold else "segoeui.ttf",
        "segoeuib.ttf" if bold else "segoeui.ttf",
        "arialbd.ttf" if bold else "arial.ttf",
        "SFNS.ttf",
        "Helvetica.ttc",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
    ]
    search_dirs = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        Path("/System/Library/Fonts"),
        Path("/Library/Fonts"),
        Path("/usr/share/fonts/truetype/dejavu"),
    ]
    for name in candidates:
        for d in search_dirs:
            path = d / name
            if path.is_file():
                try:
                    return ImageFont.truetype(str(path), size=size)
                except OSError:
                    continue
        try:
            return ImageFont.truetype(name, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _make_background(size: Tuple[int, int], art: Optional[Image.Image], hl: Tuple[int, int, int]) -> Image.Image:
    w, h = size
    if art is not None:
        aw, ah = art.size
        scale = max(w / max(1, aw), h / max(1, ah)) * 1.15
        bg = art.resize((int(aw * scale), int(ah * scale)), Image.Resampling.LANCZOS)
        left = (bg.width - w) // 2
        top = (bg.height - h) // 2
        bg = bg.crop((left, top, left + w, top + h))
        bg = bg.filter(ImageFilter.GaussianBlur(radius=42))
        overlay = Image.new("RGBA", size, (8, 8, 12, 168))
        bg = Image.alpha_composite(bg, overlay)
    else:
        bg = Image.new("RGBA", size, (10, 10, 14, 255))
        glow = Image.new("RGBA", size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse((-w * 0.2, -h * 0.2, w * 0.85, h * 0.85), fill=(*hl, 75))
        gd.ellipse((w * 0.25, h * 0.35, w * 1.25, h * 1.25), fill=(hl[0] // 2, hl[1] // 2, min(255, hl[2] + 35), 55))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
        bg = Image.alpha_composite(bg, glow)
    # subtle vignette & border frame
    frame = Image.new("RGBA", size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rounded_rectangle((36, 36, w - 36, h - 36), radius=34, outline=(*hl, 72), width=2)
    return Image.alpha_composite(bg, frame)


def _rounded_art(art: Image.Image, box_size: int, radius: int = 18) -> Image.Image:
    thumb = art.resize((box_size, box_size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (box_size, box_size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, box_size, box_size), radius=radius, fill=255)
    out = Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    out.paste(thumb, (0, 0), mask)
    return out


def _wrap_words(draw: ImageDraw.ImageDraw, words: list, font, max_w: int, gap: int) -> list:
    rows = []
    cur = []
    cur_w = 0
    for idx, word in enumerate(words):
        bbox = draw.textbbox((0, 0), word, font=font)
        ww = max(1, bbox[2] - bbox[0])
        if cur and cur_w + gap + ww > max_w:
            rows.append(cur)
            cur = [(idx, word, ww)]
            cur_w = ww
        else:
            cur.append((idx, word, ww))
            cur_w += (gap if len(cur) > 1 else 0) + ww
    if cur:
        rows.append(cur)
    return rows


def render_lyric_card(
    line_text: str,
    title: str = "",
    artist: str = "",
    highlight_color: str = "#A78BFA",
    lyric_color: str = "#ffffff",
    font_family: str = "Segoe UI Variable Display",
    slab_shape: str = "sharp",
    uppercase: bool = False,
    style_label: str = "",
    active_word_index: int = -1,
    subline: str = "",
    thumbnail_base64: str = "",
    tilt_deg: float = 0.0,
    size: Tuple[int, int] = CARD_SIZE,
) -> Image.Image:
    """Render a styled PNG-ready RGBA Image showing one lyric line in the active theme."""
    w, h = size
    hl = _parse_hex(highlight_color, (167, 139, 250))
    ink = _parse_hex(lyric_color, (255, 255, 255))
    on_hl = _contrast_ink(hl)
    art = _decode_artwork(thumbnail_base64)
    img = _make_background(size, art, hl)
    draw = ImageDraw.Draw(img)

    # Header: cover thumbnail + title/artist + style pill
    pad = 84
    art_sz = 92
    if art is not None:
        img.alpha_composite(_rounded_art(art, art_sz, radius=18), (pad, pad))
        tx = pad + art_sz + 24
    else:
        tx = pad

    meta_font = _load_font(font_family, 34, bold=True)
    sub_font = _load_font(font_family, 24, bold=False)
    draw.text((tx, pad + 8), (title or "Lyrify")[:44], font=meta_font, fill=(*ink, 245))
    if artist:
        draw.text((tx, pad + 52), artist[:48], font=sub_font, fill=(*ink, 170))

    if style_label:
        pill_font = _load_font(font_family, 20, bold=True)
        label = style_label.upper()
        pb = draw.textbbox((0, 0), label, font=pill_font)
        pw = pb[2] - pb[0] + 28
        ph = 38
        px = w - pad - pw
        py = pad + 18
        draw.rounded_rectangle((px, py, px + pw, py + ph), radius=19, fill=(255, 255, 255, 26), outline=(*hl, 120), width=2)
        draw.text((px + 14, py + 7), label, font=pill_font, fill=(*ink, 220))

    # Lyric line body
    display_text = (line_text or title or "Lyrify").strip()
    if uppercase:
        display_text = display_text.upper()
    words = display_text.split() or [display_text]
    if active_word_index < 0 or active_word_index >= len(words):
        active_word_index = len(words) // 2

    font_size = 92 if len(display_text) <= 24 else 76 if len(display_text) <= 44 else 60
    lyric_font = _load_font(font_family, font_size, bold=True)
    max_text_w = w - pad * 2 - 20
    word_gap = int(font_size * 0.28)
    rows = _wrap_words(draw, words, lyric_font, max_text_w, word_gap)
    while len(rows) > 5 and font_size > 38:
        font_size -= 8
        lyric_font = _load_font(font_family, font_size, bold=True)
        word_gap = int(font_size * 0.28)
        rows = _wrap_words(draw, words, lyric_font, max_text_w, word_gap)

    line_h = int(font_size * 1.38)
    total_h = len(rows) * line_h
    y_start = int((h - total_h) * 0.50)

    slab = (slab_shape or "sharp").lower()
    for r_idx, row in enumerate(rows):
        row_w = sum(ww for _, _, ww in row) + word_gap * (len(row) - 1)
        x = (w - row_w) // 2
        y = y_start + r_idx * line_h
        for idx, word, ww in row:
            if idx == active_word_index:
                if slab == "none":
                    draw.text((x, y), word, font=lyric_font, fill=(*hl, 255))
                else:
                    bx0, by0 = x - 14, y + int(font_size * 0.04)
                    bx1, by1 = x + ww + 14, y + int(font_size * 1.12)
                    if slab == "pill":
                        draw.rounded_rectangle((bx0, by0, bx1, by1), radius=(by1 - by0) // 2, fill=(*hl, 255))
                    else:
                        skew = int(round(math.tan(math.radians(max(-6.0, min(6.0, tilt_deg or -2.0)))) * 20))
                        poly = [
                            (bx0, by0 + 4),
                            (bx1, by0 - max(0, skew)),
                            (bx1 - 2, by1 + min(0, skew)),
                            (bx0 + 2, by1 - 2),
                        ]
                        draw.polygon(poly, fill=(*hl, 255))
                    draw.text((x, y), word, font=lyric_font, fill=(*on_hl, 255))
            else:
                draw.text((x, y), word, font=lyric_font, fill=(*ink, 218 if idx < active_word_index else 155))
            x += ww + word_gap

    # Optional romanization / translation subline
    if subline and subline.strip():
        rom_font = _load_font(font_family, 30, bold=False)
        clean_sub = subline.strip()[:80]
        sb = draw.textbbox((0, 0), clean_sub, font=rom_font)
        sw = sb[2] - sb[0]
        draw.text(((w - sw) // 2, y_start + total_h + 24), clean_sub, font=rom_font, fill=(*ink, 178))

    # Footer branding
    brand_font = _load_font(font_family, 26, bold=True)
    handle_font = _load_font(font_family, 22, bold=False)
    fy = h - pad - 24
    draw.rounded_rectangle((pad, fy + 2, pad + 10, fy + 26), radius=3, fill=(*hl, 255))
    draw.text((pad + 20, fy - 2), "Lyrify", font=brand_font, fill=(*ink, 225))
    handle = "@lyrify.app"
    hb = draw.textbbox((0, 0), handle, font=handle_font)
    draw.text((w - pad - (hb[2] - hb[0]), fy + 1), handle, font=handle_font, fill=(*ink, 145))

    return img


def sanitize_card_filename(artist: str, title: str) -> str:
    raw = f"Lyrify - {artist.strip()} - {title.strip()}" if artist.strip() else f"Lyrify - {title.strip() or 'card'}"
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw).strip(" .")
    return (safe[:120] or "Lyrify - card") + ".png"
