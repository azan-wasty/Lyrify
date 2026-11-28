/**
 * Lyrify page helpers that don't depend on page state:
 * colour maths for the mood looks, and the original lyrics used by the browser preview.
 */
(function () {
  'use strict';

  function parseColor(c) {
    let m = /^#([0-9a-f]{6})$/i.exec(c);
    if (m) { const n = parseInt(m[1], 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
    m = /rgba?\(([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)/i.exec(c);
    return m ? [+m[1], +m[2], +m[3]] : [255, 45, 111];
  }
  function toHsl([r, g, b]) {
    r /= 255; g /= 255; b /= 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2;
    if (max === min) return [0, 0, l];
    const d = max - min, s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return [h * 60, s, l];
  }
  // each mood re-tunes the album colour instead of replacing it
  function moodColor(base, mood) {
    let [h, s, l] = toHsl(parseColor(base));
    if (mood === 'NEON') { s = 1; l = 0.6; }
    if (mood === 'BRIGHT') { s = Math.max(s, 0.85); l = 0.6; }
    if (mood === 'HEAVY') { h = (h > 180 ? h - 360 : h) * 0.25; s = 0.85; l = 0.5; }   // pull toward red
    if (mood === 'SMOOTH') { s = Math.min(s, 0.75); l = 0.62; }
    if (mood === 'SOFT') { s = Math.min(s, 0.45); l = 0.7; }
    return `hsl(${((h % 360) + 360) % 360} ${Math.round(s * 100)}% ${Math.round(l * 100)}%)`;
  }

  function buildPreviewLyrics() {
    // Original placeholder lines, written for this preview.
    const ICONS = { night: '🌙', tell: '💬', stars: '⭐', burn: '🔥', call: '📞', morning: '☀️', heart: '❤️', wait: '⏳', see: '👁️', home: '🏠' };
    const text = [
      'Hold the night a little longer',
      'Tell me that the stars still burn',
      'Wait for me and I will see you',
      'Call me when the morning comes home',
    ];
    let t = 1.0;
    const lines = text.map(line => {
      const start = t;
      const words = line.split(' ').map(w => {
        const d = 0.32 + Math.min(0.35, w.length * 0.045);
        const word = { text: w, start_time: t, end_time: t + d, icon: ICONS[w.toLowerCase()] || '' };
        t += d;
        return word;
      });
      const ln = { text: line, start_time: start, end_time: t, words };
      t += 1.0;
      return ln;
    });
    return { lines, duration: t + 1 };
  }

  // rotate a colour's hue by `deg` (per-song colour variety)
  function hueShift(color, deg) {
    if (!deg) return color;
    const m = /^hsl\(([\d.]+) ([\d.]+)% ([\d.]+)%\)$/.exec(color);
    const [h, s, l] = m ? [+m[1], +m[2] / 100, +m[3] / 100] : toHsl(parseColor(color));
    return `hsl(${(((h + deg) % 360) + 360) % 360} ${Math.round(s * 100)}% ${Math.round(l * 100)}%)`;
  }

  // lines that repeat (the chorus, a hook): the same words twice or more
  function chorusLines(lines) {
    const norm = t => String(t || '').toLowerCase().replace(/[^a-z0-9\u00c0-\uffff ]+/g, '').replace(/\s+/g, ' ').trim();
    const count = new Map();
    lines.forEach(l => { const k = norm(l.text); if (k.length >= 8) count.set(k, (count.get(k) || 0) + 1); });
    const out = new Set();
    lines.forEach((l, i) => { if ((count.get(norm(l.text)) || 0) >= 2) out.add(i); });
    return out;
  }

  // ---- scripts ----
  // Non-Latin text needs different typography: the tight negative tracking and the heavy
  // weight used for Latin lyrics make Devanagari and Arabic-script text look cramped, and
  // break its joining. Right-to-left lines also have to be laid out in reverse.
  const RX_NONLATIN = /[֐-ࣿऀ-໿ᄀ-ᇿ぀-ヿ㄰-㆏㐀-䶿一-鿿가-힯豈-﫿יִ-﷿ﹰ-﻿ｦ-ﾟ]/;
  const RX_RTL = /[֐-ࣿיִ-﷿ﹰ-﻿]/;
  // scripts whose letters join up or stack marks on a base letter: never draw them letter by letter
  const RX_JOINED = /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿ऀ-໿]/;
  const RX_KANA = /[぀-ヿㇰ-ㇿ]/;
  const RX_HANGUL = /[ᄀ-ᇿ㄰-㆏가-힯]/;
  const RX_HAN = /[㐀-䶿一-鿿豈-﫿]/;
  const infoCache = new Map();

  function scriptInfo(text) {
    text = String(text || '');
    let info = infoCache.get(text);
    if (info) return info;
    const first = /\p{L}/u.exec(text);
    info = {
      rtl: !!first && RX_RTL.test(first[0]),                 // direction comes from the first letter
      nonLatin: RX_NONLATIN.test(text),
      joined: RX_JOINED.test(text),
      lang: RX_KANA.test(text) ? 'ja' : RX_HANGUL.test(text) ? 'ko' : '',
      han: RX_HAN.test(text),
    };
    if (infoCache.size > 4000) infoCache.clear();
    infoCache.set(text, info);
    return info;
  }

  // Han characters alone don't say whether the song is Japanese or Chinese; the rest of the song does
  function songHanLang(lines) {
    let han = false;
    for (const l of lines || []) {
      const i = scriptInfo(l.text);
      if (i.lang === 'ja') return 'ja';
      if (i.han) han = true;
    }
    return han ? 'zh' : '';
  }

  // the units a word may be split into for per-letter effects; joined scripts stay whole
  function letterUnits(text) {
    const info = scriptInfo(text);
    if (info.joined || info.rtl) return [text];
    if (typeof Intl !== 'undefined' && Intl.Segmenter) {
      return Array.from(new Intl.Segmenter(undefined, { granularity: 'grapheme' }).segment(text), s => s.segment);
    }
    return Array.from(text);
  }

  window.WVUtil = { parseColor, toHsl, moodColor, hueShift, chorusLines, buildPreviewLyrics, scriptInfo, songHanLang, letterUnits };
})();