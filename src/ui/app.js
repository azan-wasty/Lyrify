/**
 * Lyrify — word-by-word lyric stage.
 *
 * Each visible word is a persistent, keyed element. On every word change we
 * compute a layout for the current style and let CSS transitions glide the
 * words to their new slots, so the stack moves instead of being redrawn.
 */
(function () {
  'use strict';

  // ---------- State ----------
  let lyrics = null;
  let track = null;
  let style = 'SHIP';
  let mode = 'FULLSCREEN_AMBIENT';
  let alwaysOnTop = false;
  let demoMode = false;
  let basePos = 0;
  let baseTime = performance.now();
  let playing = false;
  let duration = 0;
  let offsetMs = 0;
  let stateVersion = -1;
  let syncing = false;
  let layoutKey = '';
  let standalone = false;
  let hideTimer = null;
  let unit = 100;
  let currentTrackId = '';
  let lastPos = 0;
  // background effects + the instrumental-break icon (see "Background effects" below)
  const fx = { cur: null, prev: null, fadeAt: 0, effect: '', key: '', t: 0, last: 0, dirty: true, animating: false, bands: null, lvl: 0 };
  let ilOn = false;
  let deskIconOn = false;

  const body = document.getElementById('appBody');
  // The floating miniplayer window loads this same page with #view=mini (a fragment: a ?query on a file:// URL can make WebView2 look for a file that does not exist): it stays in the
  // miniplayer look whatever the main window's display mode is.
  const forcedMini = new URLSearchParams(location.hash.replace(/^#/, '')).get('view') === 'mini'
    || new URLSearchParams(location.search).get('view') === 'mini';
  if (forcedMini) body.classList.add('mini-overlay');
  // The lyrics widget window loads this page with #view=widget: transparent, always on top, lyrics only.
  const forcedWidget = new URLSearchParams(location.hash.replace(/^#/, '')).get('view') === 'widget';
  if (forcedWidget) body.classList.add('widget-overlay');
  const forcedIcon = new URLSearchParams(location.hash.replace(/^#/, '')).get('view') === 'icon';
  if (forcedIcon) { body.classList.add('icon-overlay'); body.classList.remove('booting'); }
  const stageEl = document.getElementById('stage');
  const sublineEl = document.getElementById('subline');
  const sublineRomEl = document.getElementById('sublineRom');
  const sublineTrEl = document.getElementById('sublineTr');
  const stageW = () => (stageEl && stageEl.clientWidth) || innerWidth;
  // the lyrics live above the now-bar, so everything is sized from the height that is really left
  const stageH = () => (stageEl && stageEl.clientHeight) || innerHeight;
  const stack = document.getElementById('stack');
  const drift = document.getElementById('drift');
  const trackTitle = document.getElementById('nowTitle');
  const trackArtist = document.getElementById('nowArtist');
  const albumArt = document.getElementById('nowArt');
  const nowBar = document.getElementById('nowBar');
  const wgTitle = document.getElementById('wgTitle');
  const wgArtist = document.getElementById('wgArtist');
  const miniTitle = document.getElementById('miniTitle');
  const miniArtist = document.getElementById('miniArtist');
  const miniArt = document.getElementById('miniArt');
  const miniLyricText = document.getElementById('miniLyricText');
  // every seek bar (the now-bar's and the miniplayer's) is driven by the same code
  const seekTracks = Array.from(document.querySelectorAll('.nb-track')).map(el => ({
    el, fill: el.querySelector('.nb-fill'), thumb: el.querySelector('.nb-thumb'),
    cur: el.parentElement.querySelector('.t-cur'), tot: el.parentElement.querySelector('.t-tot'),
  }));
  const segs = document.querySelectorAll('.seg');            // (older builds had one button per style)
  const styleSelect = document.getElementById('styleSelect');
  const coverView = document.getElementById('coverView');
  const coverFull = document.getElementById('coverFull');
  const coverTitle = document.getElementById('coverTitle');
  const coverArtist = document.getElementById('coverArtist');
  const spArt = document.getElementById('spArt');
  const spTitle = document.getElementById('spTitle');
  const spArtist = document.getElementById('spArtist');
  const ilArt = document.getElementById('ilArt');
  const btnPin = document.getElementById('btnPinToggle');
  const btnMode = document.getElementById('btnModeToggle');
  const btnDemo = document.getElementById('btnDemoToggle');
  const demoBadge = document.getElementById('demoBadge');

  const { moodColor, hueShift, chorusLines, buildPreviewLyrics, scriptInfo, songHanLang, letterUnits } = window.WVUtil;   // util.js
  let hanLang = '';                    // 'ja' or 'zh' for this song, so Han characters get the right glyph shapes
  const api = () => (window.pywebview && window.pywebview.api) || null;
  const call = (name, ...args) => { const a = api(); if (a && a[name]) a[name](...args).catch(() => { }); };

  // ---------- Sizing ----------
  const measureCtx = document.createElement('canvas').getContext('2d');
  let FONT_FAMILY = '"Segoe UI Variable Display", "Segoe UI", sans-serif';
  // Fonts forced by individual styles (the CSS rules below set the same stacks / weights / tracking)
  const NOTES_FONT = '"Georgia", "Cascadia Mono", Consolas, serif';
  const EDITORIAL_FONT = '"Segoe UI Variable Display", "Bahnschrift", "Helvetica Neue", "Segoe UI", sans-serif';
  const EDITORIAL_SERIF_FONT = '"Georgia", "Times New Roman", serif';
  const MESSAGES_FONT = '"Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, Roboto, "Helvetica Neue", Arial, sans-serif';
  const SCROLL_FONT = '"Segoe UI Variable Display", "Segoe UI", system-ui, -apple-system, sans-serif';
  const NOTES_METRICS = { family: NOTES_FONT, weight: 600, track: -0.01, noUpper: true, pad: 0.14 };
  const EDITORIAL_METRICS = { family: EDITORIAL_FONT, weight: 800, track: -0.04, pad: 0.14 };
  const EDITORIAL_SERIF_METRICS = { family: EDITORIAL_SERIF_FONT, weight: 700, track: -0.01, italic: true, serif: true, pad: 0.16 };
  const MESSAGES_METRICS = { family: MESSAGES_FONT, weight: 500, track: -0.01, noUpper: true, pad: 0.10 };
  const SCROLL_METRICS = { family: SCROLL_FONT, weight: 700, track: -0.02, pad: 0.14 };
  const BASE_METRICS = { weight: 700, track: 0 };
  const widthCache = new Map();
  let cfg = {};                       // saved settings + live state from Python
  const isUpper = () => !!cfg.uppercase || !!(cfg.artist_style && cfg.artist_upper);
  const caps = t => (isUpper() ? String(t).toUpperCase() : t);
  // Width of a word as the CSS really draws it, in em: the glyphs at the weight the page uses (variety /
  // artist weight, 700 for non-Latin), the per-letter tracking from .w, the .06em padding each side of .t,
  // and, when the word has an icon, the icon and the flex gap in front of it. Layouts that put words side by
  // side (Line, Orbit, ...) depend on this matching the DOM, or words overlap / drift apart.
  function bodyNum(prop, dflt) {
    const v = parseFloat(body.style.getPropertyValue(prop));
    return Number.isFinite(v) ? v : dflt;
  }
  function emWidth(text, icon, opts) {
    text = (opts && opts.noUpper) ? String(text) : caps(text);
    const nl = scriptInfo(text).nonLatin;
    const family = (opts && opts.family) || FONT_FAMILY;
    const weight = (opts && opts.weight != null) ? opts.weight : (nl ? 700 : bodyNum('--v-weight', 800));
    const track = (opts && opts.track != null) ? opts.track : (nl ? 0 : -0.035 + bodyNum('--v-spacing', 0));
    const pad = (opts && opts.pad != null) ? opts.pad : 0.12;
    const italic = !!(opts && opts.italic);
    const key = weight + '|' + track + '|' + pad + '|' + (italic ? 'i' : '') + '|' + family + '|' + (icon ? 'i|' : '|') + text;
    let w = widthCache.get(key);
    if (w === undefined) {
      measureCtx.font = `${italic ? 'italic ' : ''}${weight} 100px ${family}`;
      w = measureCtx.measureText(text).width / 100 + track * Array.from(text).length + pad;
      if (icon) w += 0.18 + 1.2;                       // flex gap + an emoji is about 1.2em wide
      widthCache.set(key, w);
    }
    return Math.max(w, 0.72);
  }

  // One base size does not suit every style: Pop/Inkblot/Squeeze show a single hero word, while
  // graph/line/code styles draw many smaller words. Each value calibrates font_scale = 1.0 to its frame.
  const STYLE_ZOOM = {
    CONSTELLATION: 1.65, BRANCHES: 1.5, WEB: 1.4, LINE: 1.25, BASE: 1.25, CODE: 1.15, CODE_VISUAL: 1.15,
    MESSAGES: 1.25, SCROLL: 1.25, NOTES: 1.25, EDITORIAL: 1.25,
  };

  function styleScale(s = style) {
    const map = cfg && cfg.style_scales;
    const v = map && typeof map === 'object' ? Number(map[s]) : NaN;
    return Number.isFinite(v) && v >= 0.4 && v <= 1.8 ? v : 1;
  }

  function computeUnit() {
    const floating = mode === 'DESKTOP_OVERLAY';
    const widget = mode === 'DESKTOP_WIDGET';
    const w = stageW();
    unit = widget
      ? Math.min(w * 0.12, stageH() * 0.3) * (cfg.font_scale || 1)          // follows the widget's own size
      : Math.min(w * (floating ? 0.13 : 0.105), stageH() * (floating ? 0.22 : 0.16)) * (cfg.font_scale || 1);
    unit *= (STYLE_ZOOM[style] || 1) * styleScale();
    document.documentElement.style.setProperty('--u', unit + 'px');
    layoutKey = '';
  }
  addEventListener('resize', computeUnit);

  // The now-bar changes height as the window narrows (it wraps onto two rows). Measure it and
  // hand the number to CSS, so the lyrics, cover and idle message never slide underneath it.
  function syncBarHeight() {
    const h = body.classList.contains('mode-wallpaper') || body.classList.contains('mode-mini') || !nowBar ||
      (body.classList.contains('mode-fullscreen') && body.dataset.layout === 'split')
      ? 0 : Math.ceil(nowBar.getBoundingClientRect().height);
    if (h === lastBarH) return;
    lastBarH = h;
    document.documentElement.style.setProperty('--nb-h', h + 'px');
    computeUnit();
  }
  let lastBarH = -1;
  if (window.ResizeObserver && nowBar) new ResizeObserver(syncBarHeight).observe(nowBar);

  // ---------- Style / mode ----------
  const STYLE_CLASS = {
    SHIP: 'style-ship', FISHEYE: 'style-fisheye', FISHEYE_VISUAL: 'style-fisheye-visual', VISUAL: 'style-visual',
    POP: 'style-pop', STAMP: 'style-stamp', LINE: 'style-line', ORBIT: 'style-orbit',
    INKBLOT: 'style-inkblot', SQUEEZE: 'style-squeeze', REMOLD: 'style-remold',
    CONSTELLATION: 'style-constellation', BRANCHES: 'style-branches', WEB: 'style-web',
    CODE: 'style-code', CODE_VISUAL: 'style-code style-code-visual',
    MESSAGES: 'style-messages', SCROLL: 'style-scroll', NOTES: 'style-notes', EDITORIAL: 'style-editorial',
    BASE: 'style-base',
  };

  function setStyle(s, notify = true) {
    if (!STYLE_CLASS[s]) s = 'SHIP';
    style = s;
    // a style may use more than one class (Code Visual = the Code look + icons)
    Object.values(STYLE_CLASS).forEach(c => body.classList.remove(...c.split(' ')));
    body.classList.add(...STYLE_CLASS[s].split(' '));
    segs.forEach(b => b.classList.toggle('active', b.dataset.style === s));
    if (styleSelect && styleSelect.value !== s) styleSelect.value = s;
    computeUnit();                                  // each style has its own size
    if (notify) call('set_display_style', s);
  }

  const MODES = ['DESKTOP_WALLPAPER', 'FULLSCREEN_AMBIENT', 'DESKTOP_OVERLAY', 'MINIPLAYER', 'DESKTOP_WIDGET', 'NONE'];
  let modeBeforeMini = 'FULLSCREEN_AMBIENT';
  let wallpaperLoaded = false;
  let wallpaperRev = 0;

  async function loadWallpaper() {
    const a = api();
    const rev = (cfg && cfg.wallpaper_rev) || 0;       // bumps when the wallpaper changes (slideshow)
    if (rev !== wallpaperRev) { wallpaperRev = rev; wallpaperLoaded = false; }
    if (wallpaperLoaded || !a || !a.get_wallpaper) return;
    wallpaperLoaded = true;
    try {
      const url = await a.get_wallpaper();
      if (url) document.documentElement.style.setProperty('--wall', `url("${url}")`);
    } catch (_) { wallpaperLoaded = false; }
  }

  // ---------- Start / quit fades, mode-change settle ----------
  let revealed = false, switchTimer = 0;
  function revealApp() {                              // first lyrics are ready: ease the window in
    if (revealed) return;
    revealed = true;
    requestAnimationFrame(() => requestAnimationFrame(() => body.classList.remove('booting')));
  }
  setTimeout(revealApp, 1500);                        // never stay hidden if the first sync is slow
  window.lyrifyClosing = () => body.classList.add('closing');     // Python calls this just before the window goes

  function setMode(m, notify = true) {
    if (forcedMini) { m = 'MINIPLAYER'; notify = false; }
    if (forcedWidget) { m = 'DESKTOP_WIDGET'; notify = false; }
    if (!MODES.includes(m)) m = 'DESKTOP_WALLPAPER';
    if (revealed && m !== mode) {
      body.classList.add('switching');
      clearTimeout(switchTimer);
      switchTimer = setTimeout(() => body.classList.remove('switching'), 460);
    }
    if (m === 'MINIPLAYER' && mode !== 'MINIPLAYER') modeBeforeMini = mode;
    mode = m;
    body.classList.toggle('mode-wallpaper', m === 'DESKTOP_WALLPAPER');
    body.classList.toggle('mode-fullscreen', m === 'FULLSCREEN_AMBIENT');
    body.classList.toggle('mode-floating', m === 'DESKTOP_OVERLAY');
    body.classList.toggle('mode-mini', m === 'MINIPLAYER');
    body.classList.toggle('mode-widget', m === 'DESKTOP_WIDGET');
    body.classList.toggle('mode-none', m === 'NONE');
    if (m === 'DESKTOP_WALLPAPER' || cfg.fullscreen_bg === 'wallpaper') loadWallpaper();
    if (m === 'MINIPLAYER') miniLine = -2;           // redraw the current line in the new view
    document.querySelectorAll('[data-mode-pick]').forEach(b => b.classList.toggle('active', b.dataset.modePick === m));
    const [ax] = anchor();
    document.documentElement.style.setProperty('--ox', ((ax - 0.5) * innerWidth) + 'px');
    lastBarKey = '';
    syncBarHeight();
    computeUnit();
    syncDeskIcon();
    if (notify) call('set_display_mode', m);
  }

  function setPin(on, notify = true) {
    alwaysOnTop = on;
    btnPin.classList.toggle('active', on);
    const miniPin = document.getElementById('miniPin');
    if (miniPin) miniPin.classList.toggle('on', on);
    if (notify) call('toggle_always_on_top', on);
  }

  function setDemo(on) {
    demoMode = on;
    demoBadge.textContent = on ? 'DEMO' : 'LIVE';
    demoBadge.classList.toggle('demo-active', on);
    if (btnDemo) btnDemo.classList.toggle('demo', on);
  }

  function revealChrome() {
    body.classList.add('controls-revealed');
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => body.classList.remove('controls-revealed'), 2600);
  }
  addEventListener('mousemove', revealChrome);
  document.addEventListener('mouseleave', () => body.classList.remove('controls-revealed'));

  // ---------- Palette ----------
  let lastPalette = null;
  function onAccentColor(col) {
    const m = /^#?([0-9a-f]{6})$/i.exec((col || '').trim());
    let r, g, b;
    if (m) {
      const n = parseInt(m[1], 16); r = (n >> 16) & 255; g = (n >> 8) & 255; b = n & 255;
    } else {
      const rgb = /rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)/i.exec(col || '');
      if (!rgb) return '#0b0b0c';
      r = +rgb[1]; g = +rgb[2]; b = +rgb[3];
    }
    const lin = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    const L = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    return (L + 0.05) / 0.05 >= 1.05 / (L + 0.05) ? '#0b0b0c' : '#ffffff';
  }
  function applyPalette(p) {
    if (p) lastPalette = p;
    const root = document.documentElement.style;
    const hasArt = body.classList.contains('has-art') && lastPalette && lastPalette.highlight;
    if (cfg.artist_style) {
      // Artist themes keep their signature font, weight, tilt, slab and CSS effects, while cover art
      // determines their accent colours (--hl / --hl2) on top of the theme when artwork is available.
      if (cfg.artist_hl) root.setProperty('--artist-hl', cfg.artist_hl);
      let activeHl = cfg.artist_hl || '#A78BFA';
      if (hasArt) {
        const base = lastPalette.highlight;
        const hl = variant && variant.hue ? hueShift(base, variant.hue) : base;
        const hl2 = lastPalette.secondary && lastPalette.secondary !== base
          ? (variant && variant.hue ? hueShift(lastPalette.secondary, variant.hue) : lastPalette.secondary)
          : hueShift(hl, 35);
        root.setProperty('--hl', hl);
        root.setProperty('--hl2', hl2);
        activeHl = hl;
      } else if (cfg.artist_hl) {
        root.setProperty('--hl', cfg.artist_hl);
        root.setProperty('--hl2', hueShift(cfg.artist_hl, 35));
      }
      root.setProperty('--on-hl', onAccentColor(activeHl));
      if (cfg.artist_lyric) root.setProperty('--lyric', cfg.artist_lyric);
      else root.removeProperty('--lyric');
      root.removeProperty('--secondary');
      return;
    }
    root.removeProperty('--artist-hl');
    if (cfg.auto_theme === false) {
      root.setProperty('--hl', cfg.highlight_color);
      root.setProperty('--hl2', hueShift(cfg.highlight_color, 35));
      root.setProperty('--on-hl', onAccentColor(cfg.highlight_color));
      root.setProperty('--lyric', cfg.lyric_color);
      root.setProperty('--secondary', cfg.secondary_color);
    } else {
      root.removeProperty('--lyric');
      root.removeProperty('--secondary');
      const base = (lastPalette && lastPalette.highlight) || '#A78BFA';
      const hl = variant && variant.hue ? hueShift(base, variant.hue) : base;
      const hl2 = lastPalette && lastPalette.secondary && lastPalette.secondary !== base
        ? (variant && variant.hue ? hueShift(lastPalette.secondary, variant.hue) : lastPalette.secondary)
        : hueShift(hl, 35);
      root.setProperty('--hl', hl);
      root.setProperty('--hl2', hl2);
      root.setProperty('--on-hl', onAccentColor(hl));
    }
  }

  // ---------- Mood ----------
  function activeMood() {
    return cfg.auto_mood === 'full' && cfg.mood ? cfg.mood : '';
  }
  const BEAT_GAIN = { NEON: 1, HEAVY: 1, BRIGHT: 0.8, SMOOTH: 0.35, SOFT: 0 };
  const beat = { period: 0, last: 0, conf: 0, dropAt: 0, lastDropSeen: null };
  const pitch = { norm: 0.5, target: null, hasLive: false, lastAt: 0, lastVar: -1 };
  function applyBeat(b) {
    fx.bands = b && Array.isArray(b.bands) && b.bands.length ? b.bands : null;   // for the reactive icon and the effects
    if (b && typeof b.pitch_norm === 'number') {
      pitch.target = b.pitch_norm;
      pitch.hasLive = true;
    } else {
      pitch.hasLive = false;
    }
    if (!b || !b.bpm || !b.period || b.beat_age == null) { beat.period = 0; return; }
    const now = performance.now();
    const fresh = now - b.beat_age * 1000;
    const per = b.period * 1000;
    if (beat.period && Math.abs(per - beat.period) / beat.period < 0.12) {
      // same tempo, re-estimated: glide the period and nudge the phase instead of restarting the pulse
      beat.period += (per - beat.period) * 0.25;
      const predicted = beat.last + Math.round((fresh - beat.last) / beat.period) * beat.period;
      const err = fresh - predicted;
      beat.last = predicted + err * 0.3;
    } else {
      beat.last = fresh;                    // a new song or a half / double-time correction
      beat.period = per;
    }
    beat.conf = b.confidence || 0;
    if (b.drop_age != null && b.drop_age < 0.6 && beat.lastDropSeen !== Math.round(now / 1000 - b.drop_age)) {
      beat.lastDropSeen = Math.round(now / 1000 - b.drop_age);
      triggerDrop();
    }
  }
  let dropTimer = 0;
  function triggerDrop() {
    const m = activeMood() || 'BRIGHT';
    if (cfg.auto_mood === 'off' || reduceMotion() || !(m === 'NEON' || m === 'HEAVY')) return;
    body.classList.remove('drop'); void body.offsetWidth; body.classList.add('drop');
    clearTimeout(dropTimer); dropTimer = setTimeout(() => body.classList.remove('drop'), 520);
  }
  let lastBeatVar = -1, gainNow = -1, gainAt = 0;
  function beatFrame(now) {
    let v = 0;
    if (beat.period && cfg.auto_mood && cfg.auto_mood !== 'off' && beat.conf >= 0.2 && !reduceMotion()) {
      const since = ((now - beat.last) % beat.period + beat.period) % beat.period;
      const target = (BEAT_GAIN[activeMood() || 'BRIGHT'] ?? 0.8) * (cfg.beat_strength ?? 1);
      // a mood change eases the pulse strength over about half a second instead of jumping
      const dt = Math.min(250, Math.max(0, now - gainAt));
      gainNow = gainNow < 0 ? target : gainNow + (target - gainNow) * (1 - Math.exp(-dt / 220));
      gainAt = now;
      v = Math.exp(-since / 110) * gainNow;           // sharp attack on the beat, ~0.1 s decay
    } else {
      gainNow = -1;
    }
    if (Math.abs(v - lastBeatVar) > 0.01 || (v === 0 && lastBeatVar !== 0)) {
      lastBeatVar = v;
      stack.style.setProperty('--beat', v.toFixed(3));
    }
    // Vocal pitch register (TV Girl: guy voice -> blue, girl voice/sample -> pink)
    if (cfg.artist_pitch) {
      let target = pitch.hasLive && pitch.target != null ? pitch.target : null;
      if (target == null) {
        // Fallback when audio capture is unavailable (demo / macOS / muted): alternate cleanly every two lines
        const li = lastLoc && typeof lastLoc.li === 'number' ? lastLoc.li : 0;
        target = (Math.floor(li / 2) % 2 === 0) ? 0.16 : 0.86;
      }
      const dt = pitch.lastAt ? Math.min(250, Math.max(0, now - pitch.lastAt)) : 16;
      pitch.lastAt = now;
      pitch.norm += (target - pitch.norm) * (1 - Math.exp(-dt / (pitch.hasLive ? 130 : 320)));
      if (Math.abs(pitch.norm - pitch.lastVar) > 0.01) {
        pitch.lastVar = pitch.norm;
        document.documentElement.style.setProperty('--pitch', pitch.norm.toFixed(3));
        body.dataset.pitch = pitch.norm < 0.46 ? 'low' : pitch.norm > 0.54 ? 'high' : 'mid';
      }
    } else if (pitch.lastVar >= 0) {
      pitch.lastVar = -1;
      pitch.lastAt = 0;
      document.documentElement.style.removeProperty('--pitch');
      delete body.dataset.pitch;
    }
  }

  // ---------- Settings from Python ----------
  const POSITIONS = {
    center: [0.5, 0.5], top: [0.5, 0.24], bottom: [0.5, 0.76],
    'top-left': [0.3, 0.24], 'top-right': [0.7, 0.24], 'bottom-left': [0.3, 0.76], 'bottom-right': [0.7, 0.76],
  };
  function anchor() {
    if (mode === 'FULLSCREEN_AMBIENT') return POSITIONS.center;
    if (cfg.position === 'custom') return [cfg.custom_x ?? 0.5, cfg.custom_y ?? 0.5];
    return POSITIONS[cfg.position] || POSITIONS.center;
  }
  function reduceMotion() {
    return cfg.reduce_motion === 'on' || (cfg.reduce_motion !== 'off' && !!cfg.system_reduce_motion)
      || (!!cfg.screensaver && false);
  }
  let baseStyle = 'SHIP';
  let appliedFont = '', appliedUpper = false;
  let pendingStyle = '', pendingLine = -1, lastLoc = null;
  function applySettings(s) {
    const prev = cfg;
    cfg = s;
    const root = document.documentElement.style;
    // a known artist's own font, capitals and slab shape win while their song plays
    const family = (s.artist_style && s.artist_font) || s.font_family;
    if (family && family !== appliedFont) {
      appliedFont = family;
      FONT_FAMILY = `"${family}", "Segoe UI Variable Display", "Segoe UI", sans-serif`;
      root.setProperty('--font', FONT_FAMILY);
      widthCache.clear(); rawCache.clear();
    }
    const upper = !!s.uppercase || !!(s.artist_style && s.artist_upper);
    if (upper !== appliedUpper) { appliedUpper = upper; widthCache.clear(); rawCache.clear(); }
    body.classList.toggle('upper', upper);
    body.dataset.slab = (s.artist_style && s.artist_slab) || s.slab_shape || 'sharp';
    root.setProperty('--wall-dim', s.wall_dim ?? 0.35);            // read inside one filter with the blur, so they add up
    root.setProperty('--wall-blur', s.wall_blur ? '14px' : '0px');
    root.setProperty('--album-blur', (s.album_blur ?? 18) + 'px');
    root.setProperty('--widget-op', s.widget_opacity ?? 1);
    root.setProperty('--widget-backdrop', s.widget_backdrop ?? 0);
    root.setProperty('--di-scale', s.icon_scale ?? 1);
    body.classList.toggle('widget-locked', !!s.widget_locked);
    body.classList.toggle('widget-noinfo', s.widget_show_info === false);
    body.classList.toggle('album-bg', !!s.album_background);
    body.dataset.fsbg = s.fullscreen_bg || 'black';
    body.dataset.splitbg = s.split_bg || 'follow';
    fx.dirty = true;
    setLayout(s.fullscreen_layout || 'lyrics');
    applyArt();
    if (!forcedMini && !forcedWidget && (s.fullscreen_bg === 'wallpaper' || mode === 'DESKTOP_WALLPAPER')) loadWallpaper();
    root.setProperty('--motion', s.motion ?? 1);
    body.classList.toggle('reduce-motion', reduceMotion());
    body.classList.toggle('lowpower', !!(s.battery_saver && s.on_battery));
    body.classList.toggle('lyrics-hidden', !!s.hidden);
    const [ax] = anchor();
    root.setProperty('--ox', ((ax - 0.5) * innerWidth) + 'px');
    offsetMs = (s.timing_offset_ms || 0) + (s.song_offset_ms || 0);
    baseStyle = s.display_style || baseStyle;
    const mood = activeMood();
    body.dataset.mood = mood ? mood.toLowerCase() : '';
    const moodStyle = mood && (s.shuffle || 'off') === 'off' && s.mood_styles ? moodStyleFor(mood) : '';
    if (moodStyle && STYLE_CLASS[moodStyle]) {
      if (style === moodStyle) pendingStyle = '';
      else if (playing && lastLoc && lastLoc.kind === 'word' && s.mood_source !== 'you' && prev.mood !== s.mood) {
        // the mood was just worked out mid-song: change style at the next line, not under the sung word
        pendingStyle = moodStyle; pendingLine = lastLoc.li;
      } else { pendingStyle = ''; setStyle(moodStyle, false); }
    } else if ((s.shuffle || 'off') === 'off' || s.display_style !== prev.display_style || s.shuffle !== prev.shuffle
      || (prev.mood && !mood)) {
      setStyle(baseStyle, false);
    }
    applyPalette();
    computeUnit();
    applyArtistTheme(s);
    syncDeskIcon();
  }

  // ---------- Artist Theme ----------
  // Colour comes from applyPalette, font / capitals / slab from applySettings; this sets the
  // data-artist hook the CSS effects hang off, and the artist's weight and tilt.
  let _lastArtistStyle = '';
  function applyArtistTheme(s) {
    const artistStyle = s.artist_style || '';
    if (artistStyle) {
      body.dataset.artist = artistStyle;
      if (s.artist_weight) body.style.setProperty('--v-weight', s.artist_weight);
      if (s.artist_tilt != null) body.style.setProperty('--v-tilt', Number(s.artist_tilt).toFixed(2) + 'deg');
    } else {
      delete body.dataset.artist;
      if (_lastArtistStyle) applyVariant();        // hand the song's own weight and tilt back
    }
    _lastArtistStyle = artistStyle;
  }

  // ---------- Variety: per-song randomness so a session doesn't repeat itself ----------
  let variant = null;
  const recentStyles = [];
  let moodPick = { key: '', style: '', chorus: '' };
  let chorus = new Set();
  const rnd = (a, b) => a + Math.random() * (b - a);
  const pick = arr => arr[Math.floor(Math.random() * arr.length)];

  function makeVariant() {
    const level = cfg.variety || 'subtle';
    if (level === 'off') return { level, tilt: 0, hue: 0, weight: 800, spacing: 0, motion: 1, enter: [0, 1], dir: 1, drift: 0, scatter: 1 };
    const lively = level === 'lively';
    return {
      level,
      tilt: rnd(-1, 1) * (lively ? 3.5 : 1.8),                       // slab tilt, degrees
      hue: rnd(-1, 1) * (lively ? 22 : 10),                          // colour shift, degrees of hue
      weight: pick(lively ? [700, 800, 900] : [800, 800, 900]),
      spacing: rnd(-0.015, lively ? 0.02 : 0.01),                    // extra letter spacing, em
      motion: rnd(lively ? 0.75 : 0.88, lively ? 1.3 : 1.12),         // how far / fast words travel
      enter: lively ? pick([[0, 1], [0, -1], [1, 0], [-1, 0]]) : pick([[0, 1], [0, 1], [0, -1]]),
      dir: Math.random() < 0.5 ? 1 : -1,                             // Orbit turn / Squeeze push direction
      drift: Math.floor(Math.random() * 3),                          // which Ship drift path
      scatter: rnd(0.7, lively ? 1.5 : 1.15),                        // how wildly Stamp scatters
    };
  }
  function applyVariant() {
    const st = body.style;
    const art = !!cfg.artist_style;                // an artist's weight and tilt win over the variety roll
    st.setProperty('--v-tilt', (art && cfg.artist_tilt != null ? Number(cfg.artist_tilt) : (variant ? variant.tilt : 0)).toFixed(2) + 'deg');
    st.setProperty('--v-weight', art && cfg.artist_weight ? cfg.artist_weight : (variant ? variant.weight : 800));
    st.setProperty('--v-spacing', (variant ? variant.spacing : 0).toFixed(3) + 'em');
    body.dataset.drift = variant ? variant.drift : 0;
    applyPalette();
  }
  function poolFor(mood) {
    const p = (cfg.mood_styles || {})[mood];
    return (Array.isArray(p) ? p : [p]).filter(x => STYLE_CLASS[x]);
  }
  // one style per song (and mood) from the mood's pool, avoiding the last few used
  function moodStyleFor(mood) {
    const key = currentTrackId + '|' + mood + '|' + (cfg.variety || '');
    if (moodPick.key !== key) {
      const pool = poolFor(mood);
      let first = '';
      if (pool.length && (cfg.variety || 'subtle') === 'off') first = pool[0];
      else if (pool.length) {
        const fresh = pool.filter(x => !recentStyles.includes(x));
        first = pick(fresh.length ? fresh : pool);
      }
      const others = pool.filter(x => x !== first);
      const freshOthers = others.filter(x => !recentStyles.includes(x));
      moodPick = { key, style: first, chorus: freshOthers.length ? pick(freshOthers) : others.length ? pick(others) : first };
      if (first) {
        recentStyles.push(first);
        while (recentStyles.length > Math.min(3, Math.max(1, pool.length - 1))) recentStyles.shift();
      }
    }
    return moodPick.style;
  }
  // Lively: the chorus gets its own style from the pool so verse and chorus feel different
  function chorusSwitch(loc) {
    if ((cfg.variety || 'subtle') !== 'lively' || !activeMood() || (cfg.shuffle || 'off') !== 'off' || loc.kind !== 'word') return;
    moodStyleFor(activeMood());
    const want = chorus.has(loc.li) ? moodPick.chorus : moodPick.style;
    if (want && STYLE_CLASS[want] && want !== style) setStyle(want, false);
  }

  // ---------- Fullscreen views: lyrics / cover art / miniplayer ----------
  let layout = 'lyrics';
  function setLayout(next, animate) {
    if (next === 'player') next = 'art';
    if (next !== 'lyrics' && next !== 'art' && next !== 'split') next = 'lyrics';
    if (next === layout) return;
    layout = next;
    body.dataset.layout = next;
    if (coverView) coverView.hidden = (next !== 'art');
    document.querySelectorAll('[data-layout-pick]').forEach(b => b.classList.toggle('on', b.dataset.layoutPick === next));
    syncBarHeight();
    computeUnit();
    syncDeskIcon();                  // the split view gives the lyrics a narrower stage
    fx.dirty = true;
    layoutKey = '';
  }
  document.querySelectorAll('[data-layout-pick]').forEach(b => b.addEventListener('click', () => {
    setLayout(b.dataset.layoutPick, true);
    call('set_setting', 'fullscreen_layout', b.dataset.layoutPick);
  }));
  function cycleLayout() {
    const next = layout === 'lyrics' ? 'split' : layout === 'split' ? 'art' : 'lyrics';
    setLayout(next, true);
    call('set_setting', 'fullscreen_layout', next);
  }
  // ---------- Background effects: drift / fluid / aurora / pulse ----------
  // The album cover is redrawn every frame on a small canvas that takes the place of the blurred cover
  // (CSS gives it the same blur, dim and saturation, so those settings still apply). The old and the new
  // cover cross-fade on the canvas, so a song change never dips. Effects move only while a song plays;
  // Reduce motion and the battery saver keep the still blurred cover.
  const fxCanvas = document.getElementById('bgFx');
  const fxCtx = fxCanvas ? fxCanvas.getContext('2d') : null;
  let fxSeq = 0;
  const rgba = (c, a = 1) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;

  // average colour and a few vivid colours of a cover (for the aurora glow); falls back to the palette
  function liftCol(c, minVal = 138) {
    const mx = Math.max(c[0], c[1], c[2], 1);
    const k = mx < minVal ? minVal / mx : 1;
    const avg = (c[0] + c[1] + c[2]) / 3;
    return [0, 1, 2].map(i => Math.min(255, Math.max(0, Math.round(c[i] * k + (c[i] * k - avg * k) * 0.25))));
  }
  function fxScene(img) {
    const sc = { img, avg: [36, 36, 46], cols: [], glow: [] };
    try {
      const c = document.createElement('canvas'); c.width = c.height = 8;
      const x = c.getContext('2d', { willReadFrequently: true });
      x.drawImage(img, 0, 0, 8, 8);
      const d = x.getImageData(0, 0, 8, 8).data;
      let r = 0, g = 0, b = 0; const px = [];
      for (let i = 0; i < 64; i++) {
        const R = d[i * 4], G = d[i * 4 + 1], B = d[i * 4 + 2];
        r += R; g += G; b += B;
        px.push({ c: [R, G, B], s: (Math.max(R, G, B) - Math.min(R, G, B)) * (0.4 + Math.max(R, G, B) / 400) });
      }
      sc.avg = [r / 64, g / 64, b / 64];
      px.sort((a, z) => z.s - a.s);
      for (const p of px) {
        if (sc.cols.every(q => Math.hypot(q[0] - p.c[0], q[1] - p.c[1], q[2] - p.c[2]) > 55)) sc.cols.push(p.c);
        if (sc.cols.length >= 4) break;
      }
    } catch (_) { /* a cover the canvas may not read: use the average / palette below */ }
    if (!sc.cols.length) sc.cols = [sc.avg];
    for (let i = 0; sc.cols.length < 4; i++) sc.cols.push(sc.cols[i % sc.cols.length]);
    sc.glow = sc.cols.map(c => liftCol(c, 150));
    return sc;
  }
  function fxSetSrc(src) {
    const seq = ++fxSeq;
    if (!src) { fx.cur = fx.prev = null; fx.dirty = true; return; }
    const img = new Image();
    img.onload = () => {
      if (seq !== fxSeq) return;                         // a newer cover arrived meanwhile
      fx.prev = fx.cur; fx.cur = fxScene(img); fx.fadeAt = performance.now(); fx.dirty = true;
    };
    img.src = src;
  }
  // one cover-fitted copy of the image, centred on (cx, cy), `size` px on its short side
  function fxCover(ctx, img, cx, cy, size, rot, a) {
    const iw = img.naturalWidth || 1, ih = img.naturalHeight || 1, k = size / Math.min(iw, ih);
    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, a));
    ctx.translate(cx, cy); ctx.rotate(rot);
    ctx.drawImage(img, -iw * k / 2, -ih * k / 2, iw * k, ih * k);
    ctx.restore();
  }
  function ripplePixels(sc, W, H) {
    if (sc._ripW === W && sc._ripH === H && sc._ripSrc !== undefined) return sc._ripSrc;
    sc._ripW = W; sc._ripH = H; sc._ripSrc = null;
    try {
      const c = document.createElement('canvas');
      c.width = W; c.height = H;
      const x = c.getContext('2d', { willReadFrequently: true });
      fxCover(x, sc.img, W / 2, H / 2, Math.max(W, H) * 1.08, 0, 1);
      sc._ripSrc = x.getImageData(0, 0, W, H).data;
    } catch (_) { sc._ripSrc = null; }
    return sc._ripSrc;
  }
  // t: seconds of effect time; kick: 0..1 on every beat; lvl: 0..1 how loud the music is; ga: fade-in 0..1
  function fxDraw(ctx, W, H, effect, sc, t, kick, lvl, ga) {
    const m = Math.max(W, H), img = sc.img;
    const cols = (sc.glow && sc.glow.length) ? sc.glow : sc.cols;
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = ga;
    ctx.fillStyle = rgba(sc.avg.map((v, i) => Math.min(255, v * 0.72 + cols[0][i] * 0.14)));
    ctx.fillRect(0, 0, W, H);
    if (effect === 'drift' || effect === 'pulse') {
      // a slow pan and zoom, with a bigger copy drifting the other way behind it
      const beatZoom = effect === 'pulse' ? kick * 0.075 + lvl * 0.04 : 0;
      const z = 1.3 + 0.05 * Math.sin(t * 0.11) + beatZoom;
      fxCover(ctx, img, W / 2 + Math.cos(t * 0.06) * W * 0.12, H / 2 + Math.sin(t * 0.08) * H * 0.1, m * z * 1.45, -t * 0.02, ga * 0.35);
      fxCover(ctx, img, W / 2 + Math.sin(t * 0.07) * W * 0.07, H / 2 + Math.cos(t * 0.05) * H * 0.07, m * z, Math.sin(t * 0.03) * 0.05, ga);
      if (effect === 'pulse') {                        // a soft flash of the cover's colour from the middle on each beat
        ctx.globalCompositeOperation = 'lighter';
        const g = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, m * 0.75);
        g.addColorStop(0, rgba(cols[0], 0.38 * kick * ga)); g.addColorStop(1, rgba(cols[0], 0));
        ctx.globalAlpha = 1; ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
      }
    } else if (effect === 'fluid') {
      // four big copies of the cover swirl around the middle, turning at different speeds: liquid colour
      for (let i = 0; i < 4; i++) {
        const ph = i * 1.7 + 0.6, ang = t * (0.09 + i * 0.037) * (i % 2 ? -1 : 1) + ph;
        const cx = W / 2 + Math.cos(ang) * W * (0.22 + 0.06 * i) + Math.sin(t * 0.13 + ph) * W * 0.05;
        const cy = H / 2 + Math.sin(ang * 1.3) * H * (0.28 + 0.05 * i);
        const size = m * (0.95 + i * 0.22 + kick * 0.05 + lvl * 0.06) * (1 + 0.06 * Math.sin(t * 0.2 + ph));
        fxCover(ctx, img, cx, cy, size, ang * 0.8 + t * 0.05, ga * (i === 0 ? 1 : 0.7 - i * 0.1));
      }
    } else if (effect === 'aurora') {
      // sweeping polar aurora ribbons and luminous blooms in the cover's own vivid palette
      fxCover(ctx, img, W / 2 + Math.sin(t * 0.05) * W * 0.06, H / 2, m * 1.25, Math.sin(t * 0.04) * 0.05, ga * 0.45);
      ctx.globalCompositeOperation = 'screen';
      for (let i = 0; i < 5; i++) {
        const c = cols[i % cols.length], c2 = cols[(i + 1) % cols.length], ph = i * 1.45;
        const cx = W * (0.5 + 0.32 * Math.sin(t * (0.14 + i * 0.03) + ph));
        const cy = H * (0.22 + i * 0.14 + 0.14 * Math.cos(t * (0.11 + i * 0.025) + ph));
        const ang = -0.35 + i * 0.2 + 0.18 * Math.sin(t * 0.09 + ph);
        const rw = m * (0.9 + 0.15 * Math.sin(t * 0.18 + ph)) * (1 + lvl * 0.22 + kick * 0.12);
        const rh = m * (0.24 + 0.06 * Math.cos(t * 0.22 + ph)) * (1 + lvl * 0.18);
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(ang);
        ctx.scale(1, rh / Math.max(1, rw));
        const g = ctx.createRadialGradient(0, 0, 0, 0, 0, rw);
        g.addColorStop(0, rgba(c, (0.72 + kick * 0.18) * ga));
        g.addColorStop(0.45, rgba(c2, 0.44 * ga));
        g.addColorStop(1, rgba(c2, 0));
        ctx.globalAlpha = 1;
        ctx.fillStyle = g;
        ctx.fillRect(-rw, -rw, rw * 2, rw * 2);
        ctx.restore();
      }
    } else if (effect === 'prism') {
      // refracted chromatic crystal shafts spanning the album cover
      fxCover(ctx, img, W / 2, H / 2, m * (1.22 + kick * 0.04), Math.sin(t * 0.04) * 0.06, ga * 0.56);
      ctx.globalCompositeOperation = 'lighter';
      const chroma = [[255, 95, 130], [95, 225, 255], cols[0], cols[1], [255, 210, 110], cols[2]];
      for (let i = 0; i < 6; i++) {
        const c = chroma[i % chroma.length];
        const ang = t * (0.11 + (i % 3) * 0.04) * (i % 2 ? -1 : 1) + i * 0.52;
        const bw = m * (0.18 + (i % 3) * 0.07 + 0.05 * Math.sin(t * 0.35 + i)) * (1 + lvl * 0.28 + kick * 0.18);
        const shift = (i - 2.5) * m * 0.055;
        ctx.save();
        ctx.translate(W / 2 + Math.cos(t * 0.15 + i) * W * 0.08, H / 2 + Math.sin(t * 0.12 + i) * H * 0.08);
        ctx.rotate(ang);
        const g = ctx.createLinearGradient(shift - bw, 0, shift + bw, 0);
        g.addColorStop(0, rgba(c, 0));
        g.addColorStop(0.5, rgba(c, (0.42 + kick * 0.24) * ga));
        g.addColorStop(1, rgba(c, 0));
        ctx.globalAlpha = 1;
        ctx.fillStyle = g;
        ctx.fillRect(shift - bw, -m * 1.4, bw * 2, m * 2.8);
        ctx.restore();
      }
      const flare = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, m * (0.42 + kick * 0.2));
      flare.addColorStop(0, rgba([255, 255, 255], (0.28 + kick * 0.25) * ga));
      flare.addColorStop(0.4, rgba(cols[0], (0.34 + lvl * 0.16) * ga));
      flare.addColorStop(1, rgba(cols[0], 0));
      ctx.globalAlpha = 1; ctx.fillStyle = flare; ctx.fillRect(0, 0, W, H);
    } else if (effect === 'vinyl') {
      // slow-spinning cover disc in the centre with radial vinyl grooves and a beat halo
      const rDisc = Math.min(W, H) * (0.42 + kick * 0.02 + lvl * 0.015);
      ctx.save();
      ctx.beginPath(); ctx.arc(W / 2, H / 2, rDisc, 0, Math.PI * 2); ctx.clip();
      fxCover(ctx, img, W / 2, H / 2, rDisc * 2.1, t * 0.35, ga);
      ctx.restore();
      ctx.strokeStyle = rgba([255, 255, 255], 0.09 * ga);
      ctx.lineWidth = Math.max(1, m * 0.004);
      for (let k = 1; k <= 4; k++) {
        ctx.beginPath(); ctx.arc(W / 2, H / 2, rDisc * (0.35 + k * 0.15), 0, Math.PI * 2); ctx.stroke();
      }
      ctx.globalCompositeOperation = 'lighter';
      const halo = ctx.createRadialGradient(W / 2, H / 2, rDisc * 0.85, W / 2, H / 2, rDisc * 1.45);
      halo.addColorStop(0, rgba(cols[0], (0.32 + kick * 0.22) * ga));
      halo.addColorStop(1, rgba(cols[0], 0));
      ctx.fillStyle = halo; ctx.fillRect(0, 0, W, H);
    } else if (effect === 'ripple') {
      // true pixel-level concentric liquid wave displacement directly on the album cover
      const src = ripplePixels(sc, W, H);
      if (src) {
        if (!fx.ripCanvas || fx.ripCanvas.width !== W || fx.ripCanvas.height !== H) {
          fx.ripCanvas = document.createElement('canvas');
          fx.ripCanvas.width = W; fx.ripCanvas.height = H;
          fx.ripCtx = fx.ripCanvas.getContext('2d');
          fx.ripImg = fx.ripCtx.createImageData(W, H);
        }
        const dst = fx.ripImg.data;
        const cx = W * (0.5 + 0.06 * Math.sin(t * 0.42)), cy = H * (0.5 + 0.06 * Math.cos(t * 0.37));
        const freq = 0.24 * (300 / W);
        const amp = (6.5 + kick * 6.0 + lvl * 3.5) * (W / 300);
        const spd = t * 4.4;
        for (let y = 0; y < H; y++) {
          const dy = y - cy;
          const row = y * W;
          for (let x = 0; x < W; x++) {
            const dx = x - cx;
            const dist = Math.sqrt(dx * dx + dy * dy);
            const ph = dist * freq - spd;
            const wave = Math.sin(ph) + 0.32 * Math.sin(dist * freq * 1.9 - spd * 1.45);
            const falloff = 1 / (1 + dist * 0.0028);
            const disp = wave * amp * falloff;
            const inv = dist > 0.5 ? disp / dist : 0;
            const sx = Math.max(0, Math.min(W - 1, (x - dx * inv) | 0));
            const sy = Math.max(0, Math.min(H - 1, (y - dy * inv) | 0));
            const si = (sy * W + sx) << 2;
            const di = (row + x) << 2;
            const crest = Math.cos(ph) * falloff * (14 + kick * 20);
            dst[di] = src[si] + crest;
            dst[di + 1] = src[si + 1] + crest;
            dst[di + 2] = src[si + 2] + crest;
            dst[di + 3] = 255;
          }
        }
        fx.ripCtx.putImageData(fx.ripImg, 0, 0);
        ctx.globalAlpha = ga;
        ctx.drawImage(fx.ripCanvas, 0, 0, W, H);
      } else {
        fxCover(ctx, img, W / 2, H / 2, m * 1.15, 0, ga);
      }
    } else if (effect === 'ember') {
      // luminous cover base + bottom heat wash + crisp multi-scale rising glowing embers
      fxCover(ctx, img, W / 2, H / 2, m * 1.2, Math.sin(t * 0.03) * 0.03, ga * 0.48);
      const heat = ctx.createLinearGradient(0, H, 0, H * 0.2);
      heat.addColorStop(0, rgba(cols[0], (0.58 + kick * 0.16) * ga));
      heat.addColorStop(0.55, rgba(cols[1], 0.24 * ga));
      heat.addColorStop(1, rgba(cols[0], 0));
      ctx.globalCompositeOperation = 'screen';
      ctx.globalAlpha = 1; ctx.fillStyle = heat; ctx.fillRect(0, 0, W, H);
      ctx.globalCompositeOperation = 'lighter';
      for (let i = 0; i < 28; i++) {
        const c = cols[i % cols.length];
        const seed = (i * 0.6180339887) % 1;
        const driftX = 0.045 * Math.sin(t * (0.55 + (i % 5) * 0.11) + i * 1.9);
        const px = W * ((0.06 + 0.88 * seed + driftX + 1) % 1);
        const py = H * (1.12 - ((t * (0.075 + (i % 6) * 0.024) + seed * 1.24) % 1.24));
        const isOrb = i % 4 === 0;
        const r = m * (isOrb ? 0.095 : 0.022 + (i % 3) * 0.014) * (1 + kick * 0.35 + lvl * 0.22);
        const g = ctx.createRadialGradient(px, py, 0, px, py, r);
        g.addColorStop(0, rgba([255, 245, 220], (isOrb ? 0.55 : 0.92) * ga));
        g.addColorStop(0.32, rgba(c, (isOrb ? 0.45 : 0.72) * ga));
        g.addColorStop(1, rgba(c, 0));
        ctx.fillStyle = g; ctx.fillRect(px - r, py - r, r * 2, r * 2);
      }
    }
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
  }
  // is the blurred cover showing at all in the current view? (the effect takes its place)
  function albumBgVisible() {
    if (!body.classList.contains('has-art')) return false;
    if (mode === 'FULLSCREEN_AMBIENT') return (layout === 'split' && cfg.split_bg === 'album') || cfg.fullscreen_bg === 'album';
    if (mode === 'DESKTOP_WALLPAPER') return !!cfg.album_background;
    return false;
  }
  function fxWanted() {
    const e = cfg.bg_effect || 'none';
    if (e === 'none' || !fxCtx || cfg.hidden || reduceMotion() || body.classList.contains('lowpower')) return '';
    return albumBgVisible() ? e : '';
  }
  // 0..1 right on each beat, fading over ~0.12 s (nothing without a steady tempo, or with beat effects off)
  function fxKick(now) {
    if (!beat.period || cfg.auto_mood === 'off' || beat.conf < 0.2) return 0;
    const since = ((now - beat.last) % beat.period + beat.period) % beat.period;
    return Math.exp(-since / 120) * Math.min(1.5, cfg.beat_strength ?? 1);
  }
  function fxFrame(now) {
    const e = fxWanted();
    if (e !== fx.effect) {
      fx.effect = e; fx.dirty = true;
      body.classList.toggle('bgfx-on', !!e);
      bgLayers.forEach(l => { l.style.visibility = e ? 'hidden' : ''; });   // the still layers rest while the canvas runs
    }
    if (!e) { fx.animating = false; return; }
    const live = playing || standalone;
    const fading = !!fx.cur && now - fx.fadeAt < 1500;
    fx.animating = live || fading;
    if (!fx.animating && !fx.dirty) return;
    // a small canvas for the swirling effects, a bigger crisp canvas for cover & optical effects
    const blur = cfg.album_blur ?? 18;
    const wide = e === 'drift' || e === 'pulse' || e === 'vinyl';
    const opti = e === 'aurora' || e === 'prism' || e === 'ember';
    const base = e === 'ripple' ? (blur < 6 ? 320 : 264) : wide ? (blur < 6 ? 640 : 384) : opti ? 384 : 128;
    const fxBlur = e === 'ripple' ? Math.min(blur, 4)
      : e === 'prism' ? Math.min(blur, 8)
      : e === 'ember' ? Math.min(blur, 5)
      : e === 'aurora' ? Math.max(10, Math.min(22, blur * 0.85))
      : (wide ? blur : Math.max(24, blur * 0.8));
    const key = e + '|' + innerWidth + '|' + innerHeight + '|' + base + '|' + blur;
    if (key !== fx.key) {
      fx.key = key;
      fxCanvas.width = base;
      fxCanvas.height = Math.max(16, Math.round(base * innerHeight / Math.max(1, innerWidth)));
      fxCanvas.style.setProperty('--fx-blur', fxBlur + 'px');
    }
    const dt = fx.last ? Math.min(0.1, (now - fx.last) / 1000) : 0.016;
    fx.last = now;
    const kick = live ? fxKick(now) : 0;
    let target = 0;
    if (live) {
      if (fx.bands) { for (const v of fx.bands) target += v; target /= fx.bands.length; } else target = 0.3 + 0.25 * Math.min(1, kick);
    }
    fx.lvl += (target - fx.lvl) * (1 - Math.exp(-dt / 0.25));
    if (live) fx.t += dt * (cfg.motion ?? 1) * (1 + 0.35 * fx.lvl);       // time runs a little faster when the music is loud
    fx.dirty = false;
    const W = fxCanvas.width, H = fxCanvas.height;
    fxCtx.globalCompositeOperation = 'source-over'; fxCtx.globalAlpha = 1;
    fxCtx.fillStyle = '#000'; fxCtx.fillRect(0, 0, W, H);
    const a = fx.cur ? Math.min(1, (now - fx.fadeAt) / 1400) : 0, ease = a * a * (3 - 2 * a);
    if (fx.prev && ease < 1) fxDraw(fxCtx, W, H, e, fx.prev, fx.t, kick, fx.lvl, 1);
    else if (ease >= 1) fx.prev = null;
    if (fx.cur) fxDraw(fxCtx, W, H, e, fx.cur, fx.t, kick, fx.lvl, ease);
  }

  // ---------- Instrumental break: the cover with a music-reactive icon ----------
  // Shown in the fullscreen lyrics and split views while nobody is singing (before the first line, in a long
  // gap, or for a song with no lyrics). The bars follow the real spectrum when Lyrify can hear the music;
  // otherwise they dance to the tempo (or a gentle pattern), so they are never dead.
  const ilEl = document.getElementById('interlude');
  const deskIconEl = document.getElementById('deskIcon');
  const diArt = document.getElementById('diArt');
  const ilBars = Array.from(document.querySelectorAll('.il-eq u, .di-eq u'));
  const ilVals = ilBars.map(() => 0);
  const ilNote = document.getElementById('ilNote');
  let ilAnimating = false, ilLast = 0;
  function interludeWanted(loc) {
    if (!cfg.interlude_view || !loc || cfg.hidden) return false;
    const live = playing || standalone;
    const NOTE_ONLY = /^(?=.*[♪♫♬♩🎵🎶])[♪♫♬♩🎵🎶\s\uFE0F]+$/u;
    // the "no lyrics" placeholder is not lyrics, whatever the reason it was made
    if (lyrics && lyrics.source === 'Online lookups disabled') return live;
    if (loc.kind === 'word') return NOTE_ONLY.test(loc.words.map(w => w.text).join(' '));
    if (loc.kind === 'gap') return loc.until > 1.4;                 // the last moment before a line shows its first word instead
    // no lyrics at all (looking, none found, instrumental, offline, untimed, outro): every view shows the icon
    return live && !!(track && track.title);
  }
  function deskIconWanted() {
    if (cfg.hidden || forcedMini || forcedWidget) return false;
    if (forcedIcon) return true;
    if (!cfg.interlude_always_on) return false;
    return mode === 'DESKTOP_OVERLAY' || mode === 'FULLSCREEN_AMBIENT';
  }
  function syncDeskIcon() {
    const on = deskIconWanted();
    if (on !== deskIconOn) {
      deskIconOn = on;
      body.classList.toggle('desk-icon-on', on);
      if (on && !forcedIcon) applyDeskIconPos();
    }
    body.classList.toggle('icon-only-dock', !!forcedIcon && !cfg.interlude_always_on);
  }
  function applyDeskIconPos() {
    if (!deskIconEl || forcedIcon) return;
    const w0 = deskIconEl.offsetWidth, h0 = deskIconEl.offsetHeight;
    if (!w0 || !h0) { requestAnimationFrame(applyDeskIconPos); return; }
    try {
      const saved = JSON.parse(localStorage.getItem('lyrify.deskIconPos') || 'null');
      if (saved && typeof saved.x === 'number' && typeof saved.y === 'number') {
        const sc = cfg.icon_scale || 1;
        const w = w0 * sc, h = h0 * sc;
        const left = Math.max(8, Math.min(innerWidth - w - 8, saved.x * innerWidth));
        const top = Math.max(8, Math.min(innerHeight - h - 8, saved.y * innerHeight));
        deskIconEl.style.left = left + 'px';
        deskIconEl.style.top = top + 'px';
        deskIconEl.style.bottom = 'auto';
        deskIconEl.style.right = 'auto';
        deskIconEl.style.transformOrigin = 'top left';
      }
    } catch (_) { }
  }
  if (deskIconEl) {
    addEventListener('resize', () => { if (!forcedIcon) applyDeskIconPos(); });
    let dragPid = null, dragOffX = 0, dragOffY = 0;
    deskIconEl.addEventListener('pointerdown', e => {
      if (e.button !== 0 || e.target.closest('button, .nb-track')) return;
      if (forcedIcon) {
        if (cfg.platform !== 'macos') {
          e.preventDefault();
          e.stopPropagation();
          call('begin_drag', 'icon');
        }
        return;
      }
      dragPid = e.pointerId;
      const r = deskIconEl.getBoundingClientRect();
      dragOffX = e.clientX - r.left;
      dragOffY = e.clientY - r.top;
      deskIconEl.classList.add('dragging');
      deskIconEl.style.transformOrigin = 'top left';
      try { deskIconEl.setPointerCapture(e.pointerId); } catch (_) { }
      e.preventDefault();
      e.stopPropagation();
    });
    deskIconEl.addEventListener('pointermove', e => {
      if (dragPid !== e.pointerId) return;
      const sc = cfg.icon_scale || 1;
      const w = (deskIconEl.offsetWidth || 168) * sc, h = (deskIconEl.offsetHeight || 168) * sc;
      const left = Math.max(8, Math.min(innerWidth - w - 8, e.clientX - dragOffX));
      const top = Math.max(8, Math.min(innerHeight - h - 8, e.clientY - dragOffY));
      deskIconEl.style.left = left + 'px';
      deskIconEl.style.top = top + 'px';
      deskIconEl.style.bottom = 'auto';
      deskIconEl.style.right = 'auto';
    });
    const endDrag = e => {
      if (dragPid !== e.pointerId) return;
      dragPid = null;
      deskIconEl.classList.remove('dragging');
      try { deskIconEl.releasePointerCapture(e.pointerId); } catch (_) { }
      const r = deskIconEl.getBoundingClientRect();
      try {
        localStorage.setItem('lyrify.deskIconPos', JSON.stringify({
          x: r.left / Math.max(1, innerWidth),
          y: r.top / Math.max(1, innerHeight),
        }));
      } catch (_) { }
    };
    deskIconEl.addEventListener('wheel', e => {
      if ((!e.ctrlKey && !forcedIcon) || !e.deltaY) return;
      e.preventDefault();
      e.stopPropagation();
      const next = Math.max(0.6, Math.min(1.8, +((cfg.icon_scale || 1) + (e.deltaY < 0 ? 0.05 : -0.05)).toFixed(2)));
      cfg.icon_scale = next;
      document.documentElement.style.setProperty('--di-scale', next);
      call('set_setting', 'icon_scale', next);
      if (!forcedIcon) showToast(`Icon size ${Math.round(next * 100)}%`);
    }, { passive: false });
    deskIconEl.addEventListener('pointerup', endDrag);
    deskIconEl.addEventListener('pointercancel', endDrag);
  }
  function ilFrame(now) {
    ilAnimating = false;
    if ((!ilEl || !ilOn) && (!deskIconEl || !deskIconOn)) return;
    const live = playing || standalone, calm = reduceMotion();
    ilAnimating = live && !calm;
    const dt = ilLast ? Math.min(0.1, (now - ilLast) / 1000) : 0.016;
    ilLast = now;
    const kick = calm ? 0 : fxKick(now), bands = live && !calm ? fx.bands : null;
    let sum = 0;
    ilBars.forEach((u, n) => {
      const i = n % 8;                             // two sets of 8 bars: the stage and the miniplayer
      let target;
      if (!live) target = 0.12;
      else if (calm) target = 0.35;
      else if (bands) target = Math.min(1, bands[Math.min(i, bands.length - 1)] * 1.05 + (i < 3 ? kick * 0.22 : 0));
      else {
        const env = Math.sin(((i + 1) / (9)) * Math.PI);
        target = 0.15 + 0.85 * env * (0.4 * Math.min(1, kick) + 0.6 * Math.abs(Math.sin(now / 1000 * (4.5 + i * 0.7) + i * 0.9)));
      }
      ilVals[n] += (target - ilVals[n]) * (1 - Math.exp(-dt / (target > ilVals[n] ? 0.045 : 0.16)));   // quick up, soft down
      sum += ilVals[n];
      const sc = 0.1 + 0.9 * ilVals[n];
      if (Math.abs(sc - (u._sc ?? -1)) > 0.008) { u._sc = sc; u.style.transform = `scaleY(${sc.toFixed(3)})`; }
    });
    const pulse = live && !calm ? Math.min(1, 0.6 * Math.min(1, kick) + 0.7 * (sum / Math.max(1, ilBars.length))) : 0;
    if (ilEl) ilEl.style.setProperty('--il-pulse', pulse.toFixed(3));
    if (deskIconEl) deskIconEl.style.setProperty('--il-pulse', pulse.toFixed(3));
    // the split view's cover leans in with the beat too
    document.documentElement.style.setProperty('--beat-cover', pulse.toFixed(3));
  }

  // ---------- Back from minimised ----------
  // The webview can throw away what it had drawn while the window was minimised (the effect canvas, the
  // blurred layers), and nothing redraws a still picture on its own. So draw the background again.
  function repaintBackground() {
    if (document.hidden) return;
    fx.dirty = true; fx.key = ''; fx.last = 0;
    wallpaperLoaded = false;
    if (!forcedMini && !forcedWidget && (cfg.fullscreen_bg === 'wallpaper' || mode === 'DESKTOP_WALLPAPER')) loadWallpaper();
    const front = bgLayers[bgFront];
    if (front && bgSrc) { front.src = bgSrc; front.classList.add('show'); }
    const layers = [document.getElementById('bgWall'), fxCanvas, ...bgLayers].filter(Boolean);
    layers.forEach(l => { l.style.display = 'none'; });
    void body.offsetWidth;
    layers.forEach(l => { l.style.display = ''; });
    layoutKey = '';
    computeUnit();
  }
  window.lyrifyRestored = repaintBackground;          // Python calls this when the window comes back
  document.addEventListener('visibilitychange', repaintBackground);
  addEventListener('focus', repaintBackground);
  addEventListener('resize', () => { fx.dirty = true; });
  if (fxCanvas) fxCanvas.addEventListener('contextrestored', repaintBackground);

  // Two stacked background layers: the new cover fades in on top of the old one, which stays
  // opaque underneath until the fade has finished (so a song change never dips to black).
  const bgLayers = [document.getElementById('bgBlur'), document.getElementById('bgBlur2')].filter(Boolean);
  let bgFront = 0, bgSrc = '', bgSeq = 0, bgTimer = 0;
  function setBackground(src) {
    if (!bgLayers.length || src === bgSrc) return;
    bgSrc = src;
    fxSetSrc(src);
    const seq = ++bgSeq;
    if (!src) { bgLayers.forEach(l => l.classList.remove('show')); return; }
    const pre = new Image();
    let done = false;
    const commit = () => {
      if (done || seq !== bgSeq) return;               // once only; and not if a newer cover arrived meanwhile
      done = true;
      const front = bgLayers[bgFront], back = bgLayers[(bgFront + 1) % bgLayers.length];
      if (back === front) { front.src = src; front.classList.add('show'); return; }
      back.classList.add('instant');
      back.classList.remove('show');
      back.src = src;
      back.style.zIndex = '1'; front.style.zIndex = '0';
      void back.offsetWidth;                           // start the fade from the hidden state
      back.classList.remove('instant');
      back.classList.add('show');
      bgFront = (bgFront + 1) % bgLayers.length;
      clearTimeout(bgTimer);
      bgTimer = setTimeout(() => {                     // the old cover is fully covered now
        if (seq !== bgSeq) return;
        front.classList.add('instant'); front.classList.remove('show');
      }, 1800);
    };
    pre.onload = commit; pre.onerror = commit;
    pre.src = src;
    if (pre.decode) pre.decode().then(commit, commit);
  }
  // a cover that changes in place (thumbnail, then the sharp one) fades in instead of popping
  function swapImage(img, src) {
    if (!img) return;
    if (!src) { img.removeAttribute('src'); img.dataset.src = ''; return; }
    if (img.dataset.src === src) return;
    const had = !!img.dataset.src;
    img.dataset.src = src;
    img.src = src;
    if (had) { img.classList.remove('art-swap'); void img.offsetWidth; img.classList.add('art-swap'); }
  }
  function applyArt() {
    const sharp = cfg.art_hd || '';
    let thumb = track && track.thumbnail_base64 && track.thumbnail_base64.length > 20 ? track.thumbnail_base64 : '';
    if (thumb && !/^(data:|https?:)/.test(thumb)) thumb = 'data:image/jpeg;base64,' + thumb;   // macOS sends bare base64
    const src = sharp || thumb;
    if (src) document.documentElement.style.setProperty('--art', `url("${src}")`);
    else document.documentElement.style.removeProperty('--art');
    body.classList.toggle('has-art', !!src);
    setBackground(src);
    for (const img of [albumArt, coverFull, miniArt, spArt, ilArt, diArt]) swapImage(img, src);
    body.classList.toggle('art-soft', !sharp);
  }
  document.querySelectorAll('[data-cmd]').forEach(b => b.addEventListener('click', () => {
    if (b.dataset.cmd === 'toggle_playback') {
      basePos += playing ? (performance.now() - baseTime) / 1000 : 0;
      baseTime = performance.now();
      playing = !playing;
      body.classList.toggle('is-playing', playing);
    }
    call(b.dataset.cmd);
  }));
  document.getElementById('btnSettings').addEventListener('click', () => call('open_settings'));
  if (styleSelect) {
    styleSelect.innerHTML = Object.keys(STYLE_CLASS).map(k => `<option value="${k}">${k.charAt(0) + k.slice(1).toLowerCase().replace('_', ' ')}</option>`).join('');
    styleSelect.addEventListener('change', () => setStyle(styleSelect.value));
  }

  // ---------- Shuffle ----------
  let lastShuffleLine = -1;
  function pickShuffle() {
    const pool = (cfg.shuffle_pool && cfg.shuffle_pool.length ? cfg.shuffle_pool : Object.keys(STYLE_CLASS))
      .filter(x => STYLE_CLASS[x]);
    const choices = pool.length > 1 ? pool.filter(x => x !== style) : pool;
    setStyle(choices[Math.floor(Math.random() * choices.length)], false);
  }

  // ---------- Status messages (finding lyrics / none found) ----------
  let statusUntil = 0;

  // ---------- Track ----------
  function applyTrack(t) {
    track = t;
    const titleStr = t.display_title || t.title || 'Waiting for music';
    const artistStr = t.display_artist || t.artist || '';
    if (trackTitle) trackTitle.textContent = titleStr;
    if (trackArtist) trackArtist.textContent = artistStr;
    if (wgTitle) wgTitle.textContent = titleStr;
    if (wgArtist) wgArtist.textContent = artistStr;
    if (miniTitle) miniTitle.textContent = titleStr;
    if (miniArtist) miniArtist.textContent = artistStr;
    if (coverTitle) coverTitle.textContent = titleStr;
    if (coverArtist) coverArtist.textContent = artistStr;
    if (spTitle) spTitle.textContent = titleStr;
    if (spArtist) spArtist.textContent = artistStr;
    duration = t.duration || 0;
    const id = t.track_id || (t.artist + ' - ' + t.title);
    applyArt();
    if (id !== currentTrackId) {          // new song: take its position as-is
      currentTrackId = id;
      statusUntil = performance.now() + 6000;
      variant = makeVariant();
      applyVariant();
      applyPalette();
      if (cfg.shuffle === 'song') pickShuffle();
      playing = t.status === 'PLAYING';
      basePos = t.position || 0;
      baseTime = performance.now();
      lastPos = 0;
    }
  }

  // Blend a reported position into our own clock. Small drift is eased in over
  // several polls; only real jumps (seek, pause, buffering) snap.
  function correctClock(reported, isPlaying) {
    const now = performance.now();
    const predicted = basePos + (playing ? (now - baseTime) / 1000 : 0);
    const drift = reported - predicted;
    if (now < seekUntil) {
      // Right after a seek the player still reports where we jumped from. Hold our own
      // position until it agrees, then go back to normal corrections.
      if (Math.abs(drift) < 0.75) { seekUntil = 0; basePos = predicted; baseTime = now; }
      playing = isPlaying;
      return;
    }
    if (!isPlaying || !playing || Math.abs(drift) > 0.6) {
      basePos = reported;
      if (Math.abs(drift) > 0.6) lastPos = 0; // allow a backwards seek
      if (Math.abs(drift) > 2 && playing) snapUntil = now + 500;   // a real seek, not a stutter
    } else {
      basePos = predicted + drift * 0.12;
    }
    baseTime = now;
    playing = isPlaying;
  }

  // ---------- Backend sync ----------
  async function syncFullState() {
    const a = api();
    if (!a) return;
    try {
      const st = await a.get_state();
      if (!st) return;
      stateVersion = st.version;
      const s = st.settings || {};
      if (s.display_mode) setMode(s.display_mode, false);
      if (typeof s.always_on_top === 'boolean') setPin(s.always_on_top, false);
      if (typeof s.mock_mode === 'boolean') setDemo(s.mock_mode);
      applySettings(s);
      if (st.track && st.track.title) applyTrack(st.track);
      if (st.palette) applyPalette(st.palette);
      lyrics = st.lyrics || null;
      hanLang = lyrics && lyrics.lines ? songHanLang(lyrics.lines) : '';
      chorus = lyrics && lyrics.lines ? chorusLines(lyrics.lines) : new Set();
      // if most of the song repeats there's no verse/chorus contrast to show
      if (lyrics && lyrics.lines && chorus.size > lyrics.lines.length * 0.6) chorus = new Set();
      if (cfg.variety && (!variant || variant.level !== cfg.variety)) { variant = makeVariant(); applyVariant(); }
      layoutKey = '';
    } catch (e) {
      console.warn('get_state failed', e);
    }
  }

  async function pollPlayback() {
    const a = api();
    if (syncing || !a) return;
    syncing = true;
    try {
      const pb = await a.get_playback();
      if (pb) {
        if (pb.version !== stateVersion) await syncFullState();
        correctClock(pb.position, pb.status === 'PLAYING');
        body.classList.toggle('is-playing', pb.status === 'PLAYING');
        applyBeat(pb.status === 'PLAYING' ? pb.beat : null);
      }
    } catch (_) { /* transient during track changes */ }
    finally { syncing = false; }
  }

  // The bridge can already be up when this script runs (a slow start, such as at sign-in), and then
  // 'pywebviewready' has already fired and is never heard: so also look for it, once, as soon as it exists.
  let bridgeStarted = false;
  async function startBridge() {
    if (bridgeStarted) return;
    bridgeStarted = true;
    standalone = false;
    await syncFullState();
    revealApp();
    // fast while playing (smooth timing), slow while paused or hidden
    (function loop() { pollPlayback().finally(() => setTimeout(loop, playing && !cfg.hidden ? 150 : 600)); })();
  }
  const bridgeUp = () => { const a = api(); return !!(a && a.get_playback); };
  addEventListener('pywebviewready', startBridge);
  if (bridgeUp()) startBridge();
  else {
    let tries = 0;
    const waitForBridge = setInterval(() => {
      if (bridgeUp()) { clearInterval(waitForBridge); startBridge(); }
      else if (++tries > 240) clearInterval(waitForBridge);      // a plain browser tab: stay in the demo
    }, 250);
  }

  // ---------- Timeline lookup ----------
  function locate(pos) {
    const lines = lyrics && lyrics.lines;
    const src = lyrics && lyrics.source;
    if (src === 'Loading') return { kind: 'status', text: 'Finding lyrics…' };
    if (src === 'Instrumental') return performance.now() < statusUntil ? { kind: 'status', text: 'Instrumental' } : { kind: 'none' };
    if (src === 'None') return performance.now() < statusUntil ? { kind: 'status', text: 'No lyrics found \u2014 try another version in Settings' } : { kind: 'none' };
    if (src === 'Offline') return performance.now() < statusUntil ? { kind: 'status', text: 'Offline \u2014 lyrics will appear when you\u2019re back online' } : { kind: 'none' };
    if (!lines || !lines.length) return { kind: 'none' };
    if (lyrics && lyrics.is_synced === false && lyrics.has_word_sync === false && lines.every(l => !l.start_time)) {
      return performance.now() < statusUntil ? { kind: 'status', text: 'These lyrics have no timing yet' } : { kind: 'none' };
    }

    if (pos < lines[0].start_time) {
      return { kind: 'gap', next: lines[0], nextIdx: 0, until: lines[0].start_time - pos };
    }
    let li = 0;                                   // the last line that has started
    for (let lo = 0, hi = lines.length - 1; lo <= hi;) {
      const mid = (lo + hi) >> 1;
      if (lines[mid].start_time <= pos) { li = mid; lo = mid + 1; } else hi = mid - 1;
    }
    const line = lines[li];
    const words = line.words && line.words.length ? line.words : [{ text: line.text, start_time: line.start_time, end_time: line.end_time }];
    const next = lines[li + 1];

    // long instrumental gap after the line has finished
    const lineEnd = Math.max(line.end_time || 0, words[words.length - 1].end_time || 0);
    if (next && pos > lineEnd + 1.2 && next.start_time - pos > 0.9) {
      return { kind: 'gap', next, nextIdx: li + 1, until: next.start_time - pos };
    }

    // outro: the last line is over and the music carries on
    if (!next && pos > lineEnd + 1.2) return { kind: 'none' };

    let wi = 0;
    for (let w = 0; w < words.length; w++) { if (pos >= words[w].start_time) wi = w; else break; }
    const wEnd = wi + 1 < words.length ? words[wi + 1].start_time : (words[wi].end_time || words[wi].start_time + 0.6);
    const span = Math.max(0.05, wEnd - words[wi].start_time);
    const prog = Math.min(1, Math.max(0, (pos - words[wi].start_time) / span));
    return { kind: 'word', li, words, wi, prog, next, lineEnded: pos > lineEnd };
  }

  // ---------- Layout per style ----------
  // Each slot: { key, text, icon, role: past|active|ghost, s, x, y, z, r, o, italic, wipe }
  // Styles keep the words near the chosen position, but let them flow and pan naturally:
  // the block of words is what gets centred (loosely), not each sung word.

  function slot(li, wi, w, role, extra) {
    return Object.assign({ key: li + ':' + wi, text: w.text, icon: style === 'BASE' ? '' : (w.icon || ''), role, s: 1, x: 0, y: 0, r: 0, o: 1, italic: false }, extra);
  }

  // Visible area in stack coordinates (0 = screen centre): above the taskbar on the
  // desktop, and inside the lens box for the fisheye styles (the filter clips outside it).
  function safeArea() {
    const H = stageH();
    let top = -H / 2, bottom = H / 2;
    if (mode === 'DESKTOP_WALLPAPER' && screen.height && screen.availHeight < screen.height) {
      const r = H / screen.height;
      const availTop = screen.availTop || 0;
      top += availTop * r;
      bottom -= (screen.height - availTop - screen.availHeight) * r;
    }
    if (style === 'FISHEYE' || style === 'FISHEYE_VISUAL') {
      top = Math.max(top, -H * 0.42);
      bottom = Math.min(bottom, H * 0.42);
    }
    // Ship's 3D drift tilts the wall, so its outer rows need extra headroom
    const margin = H * (style === 'SHIP' ? 0.09 : 0.045);
    top += margin; bottom -= margin;
    const [, ay] = anchor();
    const want = -H / 2 + ay * H;                       // where the chosen position puts the sung word
    const centre = Math.max(top + unit * 0.6, Math.min(bottom - unit * 0.6, want));
    return { top, bottom, centre: (top < bottom) ? centre : (top + bottom) / 2 };
  }

  const rowH = s => unit * s;   // visual row height incl. slab

  // Vertical stack around the sung word: rows above grow upward, rows below grow
  // downward. If a side doesn't fit it shrinks; the sung word never moves.
  function stackAroundActive(slots, gap, loose = 0.8) {
    const area = safeArea();
    const ai = slots.findIndex(s => s.role === 'active');
    if (ai < 0) return slots;
    const a = slots[ai];
    const maxActive = area.bottom - area.top;
    if (rowH(a.s) > maxActive) a.s = maxActive / unit;
    a.y = area.centre;

    const side = (list, dir) => {
      if (!list.length) return;
      const room = dir < 0 ? (a.y - rowH(a.s) / 2) - area.top : area.bottom - (a.y + rowH(a.s) / 2);
      const need = list.reduce((sum, s) => sum + rowH(s.s) * (1 + gap), 0);
      const k = need > room ? Math.max(0.2, room / need) : 1;
      let edge = a.y + dir * rowH(a.s) / 2;
      list.forEach(s => {
        s.s *= k;
        const h = rowH(s.s);
        edge += dir * h * gap;
        s.y = edge + dir * h / 2;
        edge += dir * h;
      });
    };
    side(slots.slice(0, ai).reverse(), -1);  // nearest first, going up
    side(slots.slice(ai + 1), 1);            // nearest first, going down
    // let the stack settle where it naturally balances: move the whole block toward centring the
    // block itself (by `loose`), so the sung word rides up and down with the wall instead of being nailed
    const minT = Math.min(...slots.map(q => q.y - rowH(q.s) / 2));
    const maxB = Math.max(...slots.map(q => q.y + rowH(q.s) / 2));
    let shift = (area.centre - (minT + maxB) / 2) * loose;
    shift = Math.max(area.top - minT, Math.min(area.bottom - maxB, shift));
    if (area.top - minT > area.bottom - maxB) shift = 0;      // doesn't fit either way: keep the sung word put
    slots.forEach(q => { q.y += shift; });
    return slots;
  }

  // 0..1 pseudo-random from an integer, stable per word
  const hash01 = n => { const x = Math.sin(n * 12.9898 + 78.233) * 43758.5453; return x - Math.floor(x); };

  const ICON_STYLES = new Set(['VISUAL', 'FISHEYE_VISUAL', 'POP', 'STAMP']);
  function maxWordWidth() {
    const [ax] = anchor();
    const w = stageW();
    // a word is centred on the anchor, so it can be at most twice the distance to the nearer edge
    const room = 2 * Math.min(ax, 1 - ax) * w * 0.92;
    const icon = ICON_STYLES.has(style) ? unit * 1.1 : 0;   // room for the icon beside the word
    return Math.max(unit * 1.5, Math.min(w * ((cfg.max_width_pct || 78) / 100), room - icon, unit * 7.2));
  }

  function layoutFor(loc) {
    const area = safeArea();
    if (ilOn) return [];                          // the icon stands in; any status message goes under it
    if (loc.kind === 'status') {
      return [{ key: 'status:' + loc.text, text: loc.text, icon: '', role: 'ghost', s: 0.34, x: 0, y: area.centre, r: 0, o: 0.75 }];
    }
    if (layout === 'player' && body.classList.contains('mode-fullscreen')) return [];   // the card is the whole view
    if (loc.kind === 'none') {
      if (mode === 'DESKTOP_WALLPAPER') return [];          // plain desktop until music plays
      const label = track && track.title ? track.title : 'Play something';
      return [{ key: 'idle:' + label, text: label, icon: '', role: 'ghost', s: 0.42, x: 0, y: area.centre, r: 0, o: 0.8 }];
    }
    if (loc.kind === 'gap') {
      if (style === 'MESSAGES') return messagesLayout(loc, area);
      if (loc.until > 1.4 || !loc.next) return [];
      const w = (loc.next.words && loc.next.words[0]) || { text: loc.next.text };
      return [slot(loc.nextIdx, 0, w, 'ghost', { s: 0.6, y: area.centre, o: 0.55 })];
    }

    const { li, words: W, wi, prog } = loc;
    const showGhost = wi + 1 < W.length && prog > 0.55;
    // Urdu, Arabic, Hebrew: the line is read from the right, so styles that lay words out
    // side by side start at the right edge and move left
    const lineRtl = scriptInfo(W.map(w => w.text).join(' ')).rtl;
    const maxW = maxWordWidth();
    const fit = (text, lo, hi) => Math.max(lo, Math.min(hi, maxW / (emWidth(text) * unit)));
    const wordSpan = k => {
      const end = k + 1 < W.length ? W[k + 1].start_time : (W[k].end_time || W[k].start_time + 0.6);
      return Math.max(0.08, end - W[k].start_time);
    };
    const slots = [];

    switch (style) {
      case 'SHIP': {
        // justified typographic wall: every row scaled to the same column width, with depth fade on older rows
        const DEPTH_FADE = [1.0, 0.78, 0.58, 0.46];
        for (let k = Math.max(0, wi - 3); k < wi; k++) {
          const d = wi - k;
          slots.push(slot(li, k, W[k], 'past', {
            s: fit(W[k].text, 0.35, 1.02),
            o: DEPTH_FADE[Math.min(d, DEPTH_FADE.length - 1)],
          }));
        }
        slots.push(slot(li, wi, W[wi], 'active', { s: fit(W[wi].text, 0.35, 1.02) }));
        if (showGhost) slots.push(slot(li, wi + 1, W[wi + 1], 'ghost', { s: fit(W[wi + 1].text, 0.28, 0.65) * 0.72, o: 0.52 }));
        return stackAroundActive(slots, -0.06, 0.85);
      }

      case 'FISHEYE':
      case 'FISHEYE_VISUAL': {
        // convex lens stack: centre word stays sharp & bold, outer letters/rows bend around the glass
        const SCALE = [1.08, 0.72, 0.48];
        const OPAC = [1, 0.90, 0.52];
        for (let d = 2; d >= 1; d--) {
          const k = wi - d;
          if (k >= 0) slots.push(slot(li, k, W[k], 'past', {
            kind: 'fx', s: SCALE[d], o: OPAC[d], italic: d === 2, z: -55 * d,
            fxTilt: d === 1 ? 16 : 28, fxCurveDir: -1,
          }));
        }
        slots.push(slot(li, wi, W[wi], 'active', {
          kind: 'fx', s: Math.min(SCALE[0], fit(W[wi].text, 0.45, SCALE[0])), r: -1.5, z: 36,
          fxTilt: 0, fxCurveDir: 0,
        }));
        for (let d = 1; d <= 2; d++) {
          const k = wi + d;
          if (k < W.length && (d === 1 || prog > 0.4)) {
            slots.push(slot(li, k, W[k], 'ghost', {
              kind: 'fx', s: SCALE[d] * 0.92, o: d === 1 ? 0.78 : 0.48, z: -55 * d,
              fxTilt: d === 1 ? -16 : -28, fxCurveDir: 1,
            }));
          }
        }
        return stackAroundActive(slots, 0.02, 0.4);   // the glass stays put; words flow through it
      }

      case 'INKBLOT':
      case 'SQUEEZE': {
        const s = fit(W[wi].text, 0.55, 1.12);
        slots.push(slot(li, wi, W[wi], 'active', {
          s, y: area.centre, wpx: emWidth(W[wi].text, W[wi].icon) * unit * s,
          span: wordSpan(wi), li,
        }));
        return slots;
      }

      case 'REMOLD':
        return [];

      case 'POP': {
        // one word at a time: scale hero size by how long the word is held
        const span = wordSpan(wi);
        const holdBoost = Math.max(0.84, Math.min(1.22, 0.86 + (span - 0.25) * 0.34));
        const s = fit(W[wi].text, 0.52, 1.12 * holdBoost);
        const [jx, jy] = jitter(li, wi, emWidth(W[wi].text) * unit * s, unit * s, area, 0.82, 0.3);
        slots.push(slot(li, wi, W[wi], 'active', { s, x: jx, y: area.centre + jy, span }));
        return slots;
      }

      case 'STAMP': {
        // each word slams onto the centre; at most 4 earlier words stay scattered around it
        const rx = Math.min(innerWidth * 0.34, unit * 4.0);
        const ry = (area.bottom - area.top) * 0.34;
        for (let k = Math.max(0, wi - 4); k < wi; k++) {
          const ang = k * 2.39996 + li * 0.7;          // golden angle spreads them evenly
          const rad = 0.72 + 0.28 * hash01(li * 97 + k);
          slots.push(slot(li, k, W[k], 'past', {
            s: Math.min(0.42, fit(W[k].text, 0.25, 0.42)),
            x: Math.cos(ang) * rx * rad, y: area.centre + Math.sin(ang) * ry * rad,
            r: (hash01(li * 31 + k) - 0.5) * 28 * (variant ? variant.scatter : 1), o: 0.48,
          }));
        }
        const ss = fit(W[wi].text, 0.5, 1.05);
        const [jx, jy] = jitter(li, wi, emWidth(W[wi].text) * unit * ss, unit * ss, area, 0.7, 0.3);
        // brief ink impact ring behind the newly stamped word
        slots.push({
          key: `ring:${li}:${wi}`, kind: 'ring', text: '', icon: '', role: 'active',
          x: jx, y: area.centre + jy, s: ss, r: 0, o: 0.75,
        });
        slots.push(slot(li, wi, W[wi], 'active', {
          s: ss, x: jx, y: area.centre + jy, r: (hash01(li * 13 + wi) - 0.5) * 10,
        }));
        return slots;
      }

      case 'LINE':
      case 'BASE': {
        // the whole line; the slab wipes across each word while it is sung (Base: plain, no effects)
        const maxRow = stageW() * 0.84;
        const icn = w => style === 'BASE' ? '' : w.icon;      // Base shows no icons
        const longest = W.reduce((m, w) => Math.max(m, emWidth(w.text, icn(w))), 0);
        const s = Math.min(0.62, Math.max(0.36, maxRow / (unit * Math.max(4, longest * 3))));
        const space = unit * s * 0.42;
        const rows = [[]];
        let rowW = 0;
        W.forEach((w, k) => {
          const wpx = emWidth(w.text, icn(w)) * unit * s;
          if (rowW > 0 && rowW + space + wpx > maxRow) { rows.push([]); rowW = 0; }
          rows[rows.length - 1].push({ k, wpx });
          rowW += (rowW > 0 ? space : 0) + wpx;
        });
        const lineH = unit * s * 1.22;
        const activeRow = rows.findIndex(r => r.some(c => c.k === wi));
        let rowY0 = area.centre - (rows.length - 1) * lineH / 2;
        const ay = rowY0 + activeRow * lineH, pad = lineH * 0.6;
        if (ay < area.top + pad) rowY0 += area.top + pad - ay;
        if (ay > area.bottom - pad) rowY0 -= ay - (area.bottom - pad);
        rows.forEach((row, ri) => {
          const total = row.reduce((sum, c) => sum + c.wpx, 0) + space * (row.length - 1);
          let x = lineRtl ? total / 2 : -total / 2;
          row.forEach(c => {
            const role = c.k < wi ? 'past' : c.k === wi ? 'active' : 'ghost';
            slots.push(slot(li, c.k, W[c.k], role, {
              s, x: lineRtl ? x - c.wpx / 2 : x + c.wpx / 2, y: rowY0 + ri * lineH,
              o: role === 'ghost' ? 0.62 : 1, wipe: role === 'active' ? wordSpan(c.k) : 0,
            }));
            x += (lineRtl ? -1 : 1) * (c.wpx + space);
          });
        });
        // Read-ahead dim next line (always for Line reference style, optional toggle for Base)
        const showNextLine = loc.next && loc.next.text && (style === 'LINE' || cfg.base_next_line !== false);
        if (showNextLine) {
          const nextText = loc.next.text;
          const ns = Math.min(s * 0.68, maxRow / Math.max(1, emWidth(nextText, '') * unit));
          const nextY = Math.min(area.bottom - unit * ns * 0.7, rowY0 + rows.length * lineH + unit * ns * 0.25);
          slots.push({
            key: `nextline:${li + 1}`, kind: 'nextline', text: nextText, icon: '', role: 'ghost',
            s: Math.max(0.24, ns), x: 0, y: nextY, r: 0, o: 0.48,
          });
        }
        return slots;
      }

      case 'ORBIT': {
        // the line rides a carousel that turns to bring the sung word to the front
        const R = Math.min(innerWidth * 0.34, unit * 3.6);
        const sOf = (w, k) => k === wi ? fit(w.text, 0.45, 0.96) : Math.min(0.68, fit(w.text, 0.32, 0.68));
        const half = k => emWidth(W[k].text, W[k].icon) * unit * sOf(W[k], k) / 2;
        const gap = unit * 0.38;
        // faint elliptical ring so the 3D carousel path is immediately readable
        slots.push({
          key: 'orbit:ring', kind: 'orbitring', text: '', icon: '', role: 'past',
          x: 0, y: area.centre, w: R * 2.1, h: R * 0.42, s: 1, r: 0, o: 0.42,
        });
        const P = th => 900 / (900 - (Math.cos(th) - 1) * R);
        const edge = (k, th) => Math.sin(th) * R * P(th) - half(k) * P(th);
        const ang = new Array(W.length).fill(0);
        let outer = half(wi);
        for (let k = wi + 1; k < W.length; k++) {
          let lo = ang[k - 1], hi = 1.6;
          for (let i = 0; i < 14; i++) { const m = (lo + hi) / 2; if (edge(k, m) < outer + gap) lo = m; else hi = m; }
          ang[k] = hi; outer = Math.sin(hi) * R * P(hi) + half(k) * P(hi);
          if (hi >= 1.6) { for (let j = k + 1; j < W.length; j++) ang[j] = 9; break; }
        }
        outer = half(wi);
        for (let k = wi - 1; k >= 0; k--) {
          let lo = -ang[k + 1], hi = 1.6;
          for (let i = 0; i < 14; i++) { const m = (lo + hi) / 2; if (edge(k, m) < outer + gap) lo = m; else hi = m; }
          ang[k] = -hi; outer = Math.sin(hi) * R * P(hi) + half(k) * P(hi);
          if (hi >= 1.6) { for (let j = k - 1; j >= 0; j--) ang[j] = -9; break; }
        }
        const spinOff = wi === 0 ? 0.35 : 0;   // brief spin lead-in at the start of each new line
        W.forEach((w, k) => {
          const th = (ang[k] + spinOff) * (variant ? variant.dir : 1) * (lineRtl ? -1 : 1);
          if (Math.abs(th) > 1.45) return;
          const c = Math.cos(th);
          const role = k < wi ? 'past' : k === wi ? 'active' : 'ghost';
          slots.push(slot(li, k, w, role, {
            s: sOf(w, k),
            x: Math.sin(th) * R, z: (c - 1) * R, y: area.centre,
            o: role === 'active' ? 1 : Math.max(0.45, c * c * 0.85),
          }));
        });
        return slots;
      }

      case 'CONSTELLATION':
      case 'BRANCHES':
      case 'WEB':
        return graphLayout(loc, area);

      case 'CODE':
      case 'CODE_VISUAL':
        return codeLayout(loc, area);

      case 'MESSAGES':
        return messagesLayout(loc, area);

      case 'SCROLL':
        return scrollLayout(loc, area);

      case 'NOTES':
        return notesLayout(loc, area);

      case 'EDITORIAL':
        return editorialLayout(loc, area);

      default: {
        // VISUAL: the two words before the sung word gather above it, the next one waits below
        if (wi >= 2) slots.push(slot(li, wi - 2, W[wi - 2], 'past', { s: Math.min(0.62, fit(W[wi - 2].text, 0.38, 0.62)), italic: true, r: -2.5 }));
        if (wi >= 1) slots.push(slot(li, wi - 1, W[wi - 1], 'past', { s: fit(W[wi - 1].text, 0.52, 0.98) }));
        slots.push(slot(li, wi, W[wi], 'active', { s: Math.min(0.9, fit(W[wi].text, 0.48, 0.9)), r: -2 }));
        if (showGhost) slots.push(slot(li, wi + 1, W[wi + 1], 'ghost', { s: 0.56, o: 0.45 }));
        return stackAroundActive(slots, 0.04, 0.85);
      }
    }
  }

  // ---------- Graph styles: Constellation, Branches, Web ----------
  // Real astronomical constellation templates (star coordinates in constellation-local units + edges)
  const CONSTELLATIONS = [
    { name: 'Orion',
      stars: [[-1.6, -2.0], [1.6, -1.8], [0.8, 0.0], [0.0, 0.2], [-0.8, 0.4], [1.4, 2.1], [-1.5, 2.2], [0.0, -2.6]],
      edges: [[0, 1], [0, 4], [1, 2], [2, 3], [3, 4], [4, 6], [2, 5], [5, 6], [0, 7], [1, 7]],
    },
    { name: 'Ursa Major',
      stars: [[-3.4, -0.9], [-2.1, -1.2], [-0.9, -0.6], [0.2, 0.1], [0.5, 1.4], [2.2, 1.3], [2.5, -0.1]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 3]],
    },
    { name: 'Cassiopeia',
      stars: [[-3.2, -0.6], [-1.6, 1.0], [0.0, -0.4], [1.5, 1.1], [3.1, -0.8]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 4]],
    },
    { name: 'Cygnus',
      stars: [[0.0, -2.6], [0.0, -0.4], [0.0, 2.2], [-2.2, -0.2], [2.2, -0.6]],
      edges: [[0, 1], [1, 2], [3, 1], [1, 4]],
    },
    { name: 'Leo',
      stars: [[-2.0, -1.8], [-2.8, -1.1], [-2.6, -0.1], [-1.4, 0.3], [-1.6, 1.5], [0.8, 1.3], [2.8, 0.6], [1.1, -0.3]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [7, 3]],
    },
    { name: 'Lyra',
      stars: [[-1.6, -1.8], [-0.4, -0.6], [1.1, -0.4], [1.3, 1.3], [-0.3, 1.1]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 1]],
    },
    { name: 'Scorpius',
      stars: [[-2.4, -1.6], [-2.7, -0.4], [-2.1, 0.7], [-1.1, -0.4], [0.0, 0.6], [0.9, 1.7], [2.1, 1.8], [2.7, 0.8], [2.0, 0.2]],
      edges: [[0, 3], [1, 3], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [7, 8]],
    },
    { name: 'Pegasus',
      stars: [[-1.5, -1.3], [1.3, -1.4], [1.4, 1.2], [-1.4, 1.3], [2.9, -2.2], [-2.8, 2.1]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 0], [1, 4], [3, 5]],
    },
    { name: 'Taurus',
      stars: [[-2.6, -2.1], [-1.1, -0.7], [0.0, 0.4], [-1.2, 1.0], [-2.8, 1.6], [1.4, -0.3], [2.8, -1.5]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 4], [2, 5], [5, 6]],
    },
    { name: 'Gemini',
      stars: [[-1.3, -2.2], [1.3, -2.1], [-1.0, -0.6], [1.0, -0.5], [-1.5, 1.4], [0.0, 0.8], [1.5, 1.5]],
      edges: [[0, 2], [2, 4], [1, 3], [3, 6], [2, 3], [2, 5], [3, 5]],
    },
    { name: 'Draco',
      stars: [[-3.1, 1.2], [-2.2, 0.0], [-1.0, 1.0], [0.2, -0.3], [1.3, 0.8], [2.2, -0.4], [3.0, -1.3], [1.9, -1.6]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [7, 5]],
    },
    { name: 'Aquila',
      stars: [[0.0, -2.2], [0.0, -0.4], [-2.3, 0.4], [2.3, 0.2], [0.0, 2.0], [-1.1, -1.2], [1.1, -1.2]],
      edges: [[0, 1], [1, 4], [2, 5], [5, 1], [1, 6], [6, 3]],
    },
    { name: 'Corona Borealis',
      stars: [[-2.6, -0.8], [-1.8, 0.5], [-0.7, 1.3], [0.5, 1.3], [1.7, 0.6], [2.6, -0.7]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5]],
    },
    { name: 'Delphinus',
      stars: [[-0.5, -1.5], [0.9, -1.2], [0.7, 0.2], [-0.7, 0.0], [-1.9, 1.5], [-2.5, 2.2]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 0], [3, 4], [4, 5]],
    },
    { name: 'Crux',
      stars: [[0.0, -2.2], [0.0, 2.2], [-1.6, -0.3], [1.7, -0.1], [1.1, 1.1]],
      edges: [[0, 1], [2, 3], [3, 4]],
    },
    { name: 'Sagittarius',
      stars: [[-1.6, -0.6], [-0.2, -1.8], [1.2, -0.6], [1.6, 1.2], [-1.4, 1.2], [-2.6, 0.2], [2.6, 0.2]],
      edges: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 0], [0, 5], [5, 4], [2, 6], [6, 3]],
    },
    { name: 'Andromeda',
      stars: [[-2.8, 0.6], [-1.2, -0.2], [0.4, -0.9], [2.2, -1.5], [-1.0, 1.2], [0.8, 1.0], [2.5, 0.4]],
      edges: [[0, 1], [1, 2], [2, 3], [1, 4], [4, 5], [5, 6]],
    },
    { name: 'Triangulum',
      stars: [[-2.0, 0.8], [0.2, -1.6], [1.8, 0.9], [2.8, 1.6]],
      edges: [[0, 1], [1, 2], [2, 0], [2, 3]],
    },
  ];
  function constellationPoints(li, n) {
    const tpl = CONSTELLATIONS[Math.floor(hash01(li * 31 + 7) * CONSTELLATIONS.length)];
    const m = tpl.stars.length;
    const rot = (hash01(li * 19 + 5) - 0.5) * 0.45;
    const cs = Math.cos(rot), sn = Math.sin(rot);
    const pts = [];
    for (let k = 0; k < n; k++) {
      const tile = Math.floor(k / m);
      const idx = k % m;
      const [sx, sy] = tpl.stars[idx];
      // If a lyric line has more words than stars in this constellation, tile smoothly to the right
      const ox = tile * 6.8;
      const oy = (tile % 2 ? 1.2 : 0);
      const x = sx * cs - sy * sn + ox;
      const y = sx * sn + sy * cs + oy;
      pts.push({ x, y, parent: k > 0 ? k - 1 : -1, tpl, tile, idx });
    }
    return pts;
  }
  // Positions are in "steps" (about one word apart); the view pans so the sung word stays centred.
  function graphPoints(kind, li, wi, n) {
    if (kind === 'CONSTELLATION') return constellationPoints(li, n);
    if (kind === 'WEB') {
      // the sung word is the hub; earlier words sit on rings around it, newest closest
      const pts = [];
      for (let k = 0; k < n; k++) {
        const back = wi - k;
        if (back <= 0) { pts.push({ x: 0, y: 0, parent: -1 }); continue; }
        const ring = Math.floor((back - 1) / 6);
        const ang = back * 2.39996 + li * 0.9;          // golden angle keeps them spread out
        const r = 1.7 + ring * 1.15;
        pts.push({ x: Math.cos(ang) * r * 1.35, y: Math.sin(ang) * r * 0.85, parent: back <= 6 ? wi : -2, ring });
      }
      return pts;
    }
    const pts = [{ x: 0, y: 0, parent: -1 }];
    let ang = hash01(li * 7 + 3) * Math.PI * 2;
    for (let k = 1; k < n; k++) {
      let parent = k - 1, len;
      if (kind === 'BRANCHES') {
        if (k >= 3 && k % 3 === 0) parent = k - 2;    // a fork every few words
        ang = -Math.PI / 2 + (k % 2 ? 0.65 : -0.65) * (0.75 + hash01(li * 29 + k) * 0.5);
        len = 1.35 + hash01(li * 41 + k) * 0.5;
      } else {
        ang += (hash01(li * 131 + k) - 0.5) * 2.4;     // a wandering path, like a star chart
        len = 1.5 + hash01(li * 17 + k) * 1.2;
      }
      pts.push({ x: pts[parent].x + Math.cos(ang) * len, y: pts[parent].y + Math.sin(ang) * len, parent });
    }
    return pts;
  }

  function lineSlot(key, a, b, o) {
    const dx = b.x - a.x, dy = b.y - a.y;
    return {
      key, kind: 'line', text: '', icon: '', role: 'past', x: a.x, y: a.y, s: 1, r: 0, o,
      len: Math.hypot(dx, dy), ang: Math.atan2(dy, dx) * 180 / Math.PI
    };
  }

  const graphCam = { li: -1, style: '', unit: 0, x: 0, y: 0 };
  // a small, stable offset per word that still keeps it on screen
  function jitter(li, wi, wpx, hpx, area, ax, ay) {
    const roomX = Math.max(0, innerWidth * 0.46 - wpx / 2);
    const roomY = Math.max(0, Math.min(area.centre - area.top, area.bottom - area.centre) - hpx / 2);
    return [Math.min(roomX, unit * ax) * (hash01(li * 71 + wi * 7) * 2 - 1),
    Math.min(roomY, unit * ay) * (hash01(li * 37 + wi * 11) * 2 - 1)];
  }
  function graphLayout(loc, area) {
    const { li, words: W, wi } = loc;
    const pts = graphPoints(style, li, wi, W.length);
    const step = unit * (style === 'WEB' ? 0.95 : 0.85);
    const p0 = pts[wi];
    // centre the sung *word* (its star sits just above it): the node block is ~1.73em tall,
    // the star's centre is .35em from its top, so the word's middle is ~.52em below the star
    const lift = unit * 0.6 * 0.38;
    const Q = k => ({ x: (pts[k].x - pts[0].x) * step, y: (pts[k].y - pts[0].y) * step });
    const a = Q(wi);
    if (graphCam.li !== li || graphCam.style !== style || graphCam.unit !== unit) {
      Object.assign(graphCam, { li, style, unit, x: a.x, y: a.y });       // new line: frame its first star
    } else {
      // pan only as far as needed to keep the sung star inside the middle of the screen
      const dx = innerWidth * 0.15, dy = Math.max(unit * 0.3, (area.bottom - area.top) * 0.14);
      graphCam.x = Math.max(a.x - dx, Math.min(a.x + dx, graphCam.x));
      graphCam.y = Math.max(a.y - dy, Math.min(a.y + dy, graphCam.y));
    }
    const P = k => { const q = Q(k); return { x: q.x - graphCam.x, y: area.centre - lift + q.y - graphCam.y }; };
    void p0;
    const slots = [];
    // older stars that have panned out of view fade away instead of sitting half-cut at the edge
    const halfW = innerWidth * 0.5 - unit * 0.8;        // room for half a word, so none is cut at the edge
    const onScreen = k => { const q = P(k); return Math.abs(q.x) < halfW && q.y > area.top + unit * 0.2 && q.y < area.bottom - unit * 0.35; };
    const fade = k => (k !== wi && !onScreen(k)) ? 0 : Math.max(0.45, 1 - (wi - k) * (style === 'WEB' ? 0.06 : 0.05));
    // connector lines join the stars/nodes, not the node blocks
    const nodeFs = style === 'WEB' ? 0.76 : style === 'BRANCHES' ? 0.78 : 0.72;     // matches .style-* .w font-size
    const PS = k => { const q = P(k); return { x: q.x, y: q.y - 0.57 * unit * nodeFs * (k === wi ? 0.6 : 0.3) }; };
    // lines first so the nodes and words sit on top
    if (style === 'CONSTELLATION' && pts.length) {
      const tpl = pts[0].tpl;
      const revealAll = wi >= W.length - 1 || !!loc.lineEnded;
      const tiles = Math.floor(wi / tpl.stars.length) + 1;
      for (let t = 0; t < tiles; t++) {
        const base = t * tpl.stars.length;
        for (const [ea, eb] of tpl.edges) {
          const ka = base + ea, kb = base + eb;
          if (revealAll || (ka <= wi && kb <= wi)) {
            const pA = ka < pts.length ? PS(ka) : {
              x: (tpl.stars[ea][0] + t * 6.8 - pts[0].x) * step - graphCam.x,
              y: area.centre - lift + (tpl.stars[ea][1] - pts[0].y) * step - graphCam.y,
            };
            const pB = kb < pts.length ? PS(kb) : {
              x: (tpl.stars[eb][0] + t * 6.8 - pts[0].x) * step - graphCam.x,
              y: area.centre - lift + (tpl.stars[eb][1] - pts[0].y) * step - graphCam.y,
            };
            const edgeO = (ka <= wi && kb <= wi) ? 0.68 * Math.min(fade(ka), fade(kb)) : 0.42;
            slots.push(lineSlot(`${li}:ce${t}:${ea}-${eb}`, pA, pB, edgeO));
          }
        }
        if (t > 0 && base <= wi) {
          slots.push(lineSlot(`${li}:cb${t}`, PS(base - 1), PS(base), 0.45 * Math.min(fade(base - 1), fade(base))));
        }
      }
    } else if (style === 'BRANCHES') {
      for (let k = 1; k <= wi; k++) {
        const p = pts[k];
        if (p.parent >= 0) {
          const pA = PS(p.parent), pB = PS(k);
          const dx = pB.x - pA.x, dy = pB.y - pA.y;
          const dist = Math.hypot(dx, dy);
          const sl = lineSlot(`${li}:br${k}`, pA, pB, 0.72 * Math.min(fade(k), fade(p.parent)));
          sl.curved = true;
          sl.thickness = Math.max(1.8, 5.2 - (k / Math.max(1, W.length)) * 3.0);
          sl.ctrlBend = (k % 2 ? 1 : -1) * Math.min(36, dist * 0.22);
          slots.push(sl);
        }
      }
    } else {
      for (let k = 0; k <= wi; k++) {
        const p = pts[k];
        if (style === 'WEB') {
          if (k === wi) continue;
          if (p.parent === wi) {
            const spoke = lineSlot(`${li}:sp${k}`, PS(wi), PS(k), 0.58 * fade(k));
            if (k === wi - 1) spoke.pulse = true;      // pulse spoke to the previous word
            slots.push(spoke);
          }
          const prev = k - 1;
          if (prev >= 0 && pts[prev].ring === p.ring && prev !== wi) {
            slots.push(lineSlot(`${li}:rg${k}`, PS(prev), PS(k), 0.34 * Math.min(fade(k), fade(prev))));
          }
        } else if (p.parent >= 0) {
          slots.push(lineSlot(`${li}:ln${k}`, PS(p.parent), PS(k), 0.6 * Math.min(fade(k), fade(p.parent))));
        }
      }
    }
    const STAR_GLYPHS = ['\u2726', '\u2736', '\u2727', '\u2729', '\u22C6'];
    for (let k = 0; k <= wi; k++) {
      const q = P(k);
      const active = k === wi;
      const starGlyph = style === 'CONSTELLATION'
        ? (active ? '\u2736' : STAR_GLYPHS[(k + li) % STAR_GLYPHS.length])
        : style === 'BRANCHES' ? '' : style === 'WEB' ? '' : '\u2726';
      slots.push(slot(li, k, W[k], active ? 'active' : 'past', {
        node: true, nodeKind: style === 'BRANCHES' ? 'leaf' : style === 'WEB' ? 'dot' : 'star',
        starGlyph, x: q.x, y: q.y, s: active ? 0.6 : 0.34, o: active ? 1 : fade(k),
      }));
    }
    return slots;
  }

  // ---------- Code styles: the line types itself out like code ----------
  const MONO_FAMILY = '"Cascadia Code", "Cascadia Mono", Consolas, "SF Mono", Menlo, "Liberation Mono", "DejaVu Sans Mono", "Courier New", monospace';
  let monoCW = 0;
  function monoAdvance() {          // the real character width (em) of the code font, so columns line up
    if (!monoCW) {
      measureCtx.font = `600 100px ${MONO_FAMILY}`;
      monoCW = measureCtx.measureText('MMMMMMMMMM').width / 1000;
      if (!(monoCW > 0.3 && monoCW < 0.9)) monoCW = 0.6;
    }
    return monoCW;
  }
  function codeTokenKind(wordText, i, r) {
    const raw = String(wordText || '');
    const clean = raw.replace(/[^a-zA-Z0-9]/g, '');
    if (/^\d+$/.test(clean)) return 'num';
    if (chorus && chorus.has(r) && clean.length >= 2) return 'kw';       // repeated chorus words -> keywords
    if (i > 0 && /^[A-Z]/.test(raw) && !/^I$/.test(clean)) return 'str'; // capitalized names -> strings
    if (raw.endsWith('!') || raw.endsWith('?') || i === 0 && /^(let|run|come|go|hold|stay|feel|love|say|see|make|take|call|tell|dance|wait)$/i.test(clean)) return 'fn';
    return 'id';
  }
  function codeLayout(loc, area) {
    const { li, words: W, wi } = loc;
    const all = (lyrics && lyrics.lines) || [];
    const first = Math.max(0, li - 3);
    const rows = [];
    for (let r = first; r <= li; r++) {
      const ws = r === li ? W : ((all[r] && all[r].words && all[r].words.length) ? all[r].words : [{ text: all[r] ? all[r].text : '' }]);
      const lineRtl = scriptInfo(ws.map(w => w.text).join(' ')).rtl;
      rows.push({ idx: r, ws, lineRtl, indent: (chorus && chorus.has(r)) ? 4 : 0 });
    }
    const tokText = (w, i, r) => {
      const kind = codeTokenKind(w.text, i, r);
      const t = caps(w.text);
      return { kind, t: kind === 'str' ? `"${t}"` : kind === 'fn' ? `${t}()` : t };
    };
    const longest = rows.reduce((m, row) => Math.max(m, row.indent + row.ws.reduce((n, w, i) => n + tokText(w, i, row.idx).t.length + 1, 0)), 14);
    const CW = monoAdvance();
    const extraCommentCols = (style === 'CODE_VISUAL' || (style === 'CODE' && cfg.code_show_comments !== false)) ? 6 : 2;
    const cols = longest + 6 + extraCommentCols;
    const sW = Math.min((maxWordWidth() * 1.25) / (unit * CW * cols), (stageW() * 0.88) / (unit * CW * cols));
    const sH = (area.bottom - area.top) * 0.74 / (unit * 1.62 * Math.max(3, rows.length));
    const s = Math.max(0.11, Math.min(0.42, sW, sH));
    const em = unit * s;
    const lineH = em * 1.62;
    const codeW = CW * em * cols;
    const left = -codeW / 2;
    const padX = em * 1.15;
    const barH = em * 2.15;
    const padBot = em * 1.35;
    const bodyH = rows.length * lineH;
    const panelW = Math.min(stageW() * 0.92, codeW + padX * 2);
    const panelH = bodyH + barH + padBot;
    const panelTop = Math.max(area.top + em * 0.25, Math.min(area.bottom - panelH - em * 0.25, area.centre - panelH / 2));
    const bodyTop = panelTop + barH;
    const rawSlug = ((track && (track.display_title || track.title)) || 'track')
      .toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 22) || 'track';
    const fileName = `${rawSlug}.lyrics.js`;
    const showComments = style === 'CODE_VISUAL' || (style === 'CODE' && cfg.code_show_comments !== false);
    const gutterX = left + 4.15 * CW * em;
    const slots = [{
      key: 'code:panel', kind: 'codepanel', text: '', icon: '', role: 'active',
      fileName, meta: `Ln ${li + 1}, Col ${wi + 1}`,
      x: 0, y: panelTop + panelH / 2, w: panelW, h: panelH, s: 1, r: 0, o: 1,
      gutterX: gutterX + panelW / 2,
    }];
    rows.forEach((row, ri) => {
      const current = row.idx === li;
      const y = bodyTop + ri * lineH + lineH / 2;
      if (current) {
        slots.push({
          key: 'code:hline', kind: 'codehline', text: '', icon: '', role: 'active',
          x: 0, y, w: panelW - 2, h: lineH * 0.96, s: 1, r: 0, o: 1,
        });
      }
      slots.push({
        key: `g${row.idx}`, kind: 'gutter', text: String(row.idx + 1).padStart(3, ' '), icon: '', role: current ? 'active' : 'past',
        x: left, y, s, r: 0, o: current ? 0.92 : 0.45
      });
      if (row.indent > 0 && !row.lineRtl) {
        slots.push({
          key: `ig${row.idx}`, kind: 'indentguide', text: '', icon: '', role: 'past',
          x: left + 5.1 * CW * em, y, w: 1, h: lineH, s: 1, r: 0, o: current ? 0.55 : 0.25,
        });
      }
      if (row.lineRtl) {
        let rightCol = cols - row.indent - 2;
        row.ws.forEach((w, i) => {
          if (current && i > wi) return;
          const tk = tokText(w, i, row.idx);
          const tokCols = tk.t.length;
          rightCol -= tokCols;
          const active = current && i === wi;
          slots.push(Object.assign(slot(row.idx, i, { text: tk.t, icon: '' }, active ? 'active' : 'past', {
            tok: tk.kind, x: left + rightCol * CW * em, y, s, o: current ? 1 : 0.56,
            wipe: active ? Math.max(0.12, (W[i + 1] ? W[i + 1].start_time : (W[i].end_time || W[i].start_time + 0.5)) - W[i].start_time) : 0,
            chars: tk.t.length,
          })));
          if (active) {
            slots.push({ key: 'caret', kind: 'caret', text: '', icon: '', role: 'active', x: left + rightCol * CW * em - em * 0.1, y, s, r: 0, o: 1 });
            if (showComments && w.icon) {
              slots.push({
                key: `c${row.idx}:${i}`, kind: 'gutter', comment: true, text: `// ${w.icon}`, icon: '', role: 'past',
                x: left + Math.max(5, rightCol - 6) * CW * em, y, s, r: 0, o: 0.9
              });
            }
          }
          rightCol -= 1;
        });
      } else {
        let col = 5.4 + row.indent;
        row.ws.forEach((w, i) => {
          if (current && i > wi) return;
          const tk = tokText(w, i, row.idx);
          const active = current && i === wi;
          slots.push(Object.assign(slot(row.idx, i, { text: tk.t, icon: '' }, active ? 'active' : 'past', {
            tok: tk.kind, x: left + col * CW * em, y, s, o: current ? 1 : 0.56,
            wipe: active ? Math.max(0.12, (W[i + 1] ? W[i + 1].start_time : (W[i].end_time || W[i].start_time + 0.5)) - W[i].start_time) : 0,
            chars: tk.t.length,
          })));
          col += tk.t.length + 1;
          if (active) {
            slots.push({ key: 'caret', kind: 'caret', text: '', icon: '', role: 'active', x: left + (col - 1) * CW * em + em * 0.08, y, s, r: 0, o: 1 });
            if (showComments && w.icon) {
              slots.push({
                key: `c${row.idx}:${i}`, kind: 'gutter', comment: true, text: `// ${w.icon}`, icon: '', role: 'past',
                x: left + (col + 0.6) * CW * em, y, s, r: 0, o: 0.9
              });
            }
          }
        });
      }
    });
    return slots;
  }

  // Split line-synced text into synthetic word timings so multi-line styles wrap & animate cleanly
  function lineWords(r, loc) {
    const all = (lyrics && lyrics.lines) || [];
    if (loc && r === loc.li && loc.words && loc.words.length > 1) return loc.words;
    const ln = all[r];
    if (ln && ln.words && ln.words.length > 1) return ln.words;
    const raw = (loc && r === loc.li && loc.words && loc.words.length === 1)
      ? loc.words[0].text : ((ln && ln.text) || '');
    const start = (ln && ln.start_time) || 0;
    const end = (ln && ln.end_time) || (all[r + 1] && all[r + 1].start_time) || (start + 2.5);
    const parts = String(raw).trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return [];
    const step = Math.max(0.08, (end - start) / parts.length);
    return parts.map((text, idx) => ({ text, start_time: start + idx * step, end_time: start + (idx + 1) * step }));
  }

  function resolveTimedLoc(loc) {
    if (!loc || loc.kind !== 'word' || loc.words.length !== 1) return loc;
    const parts = lineWords(loc.li, loc);
    if (parts.length <= 1) return loc;
    const t = loc.prog * parts.length;
    const wi = Math.min(parts.length - 1, Math.floor(t));
    const prog = Math.min(1, Math.max(0, t - wi));
    return Object.assign({}, loc, { words: parts, wi, prog });
  }

  function fitLineScale(linesList, maxRow, metricsFn, lo, hi, rowGapEm, maxH) {
    let s = hi;
    for (let pass = 0; pass < 4; pass++) {
      const em = unit * s;
      const space = em * rowGapEm;
      let worstW = 0, totalRows = 0;
      for (const ws of linesList) {
        let rw = 0, rows = 1;
        for (let k = 0; k < ws.length; k++) {
          const m = typeof metricsFn === 'function' ? metricsFn(k, ws[k].text) : metricsFn;
          const wpx = emWidth(ws[k].text, ws[k].icon, m) * em;
          worstW = Math.max(worstW, wpx);
          if (rw > 0 && rw + space + wpx > maxRow) { rows++; rw = wpx; }
          else rw += (rw > 0 ? space : 0) + wpx;
        }
        totalRows += rows;
      }
      let next = s;
      if (worstW > maxRow * 0.96) next = Math.min(next, s * (maxRow * 0.96 / worstW));
      const estH = totalRows * em * 1.44 + Math.max(0, linesList.length - 1) * em * 0.5;
      if (maxH && estH > maxH) next = Math.min(next, s * (maxH / estH));
      if (Math.abs(next - s) < 0.005) break;
      s = Math.max(lo, next);
    }
    return Math.max(lo, Math.min(hi, s));
  }

  // ---------- Messages style: iMessage-style chat thread ----------
  function messageSideForLine(r) {
    const all = (lyrics && lyrics.lines) || [];
    let side = 'left';
    for (let i = 1; i <= r; i++) {
      const prev = all[i - 1], cur = all[i];
      if (!prev || !cur) continue;
      const gap = (cur.start_time || 0) - (prev.end_time || prev.start_time || 0);
      const sectionChange = chorus && chorus.has(i) !== chorus.has(i - 1);
      if (gap > 1.6 || sectionChange) side = side === 'left' ? 'right' : 'left';
    }
    return side;
  }
  function messagesLayout(loc, area) {
    if (loc.kind === 'gap') {
      const side = messageSideForLine(loc.nextIdx || 0);
      return [{
        key: 'msg:typing', kind: 'bubble', side, typing: true, active: true, past: false,
        text: '', icon: '', role: 'active',
        x: side === 'left' ? -unit * 1.4 : unit * 1.4, y: area.centre,
        w: unit * 1.15, h: unit * 0.62, s: 1, r: 0, o: 0.92,
      }];
    }
    const { li, words: W, wi } = resolveTimedLoc(loc);
    const first = Math.max(0, li - 2);
    const colW = Math.min(stageW() * 0.84, unit * 6.8);
    const maxBubbleW = Math.min(colW * 0.82, unit * 5.2);
    const visLines = [];
    for (let r = first; r <= li; r++) visLines.push(r === li ? W : lineWords(r, loc));
    const areaH = (area.bottom - area.top) * 0.88;
    const s = fitLineScale(visLines, maxBubbleW * 0.78, MESSAGES_METRICS, 0.20, 0.44, 0.34, areaH * 0.72);
    const em = unit * s;
    const space = em * 0.34;
    const lineH = em * 1.32;
    const padX = em * 0.78, padY = em * 0.48, gapY = em * 0.58;

    const bubbles = [];
    for (let i = 0; i < visLines.length; i++) {
      const r = first + i, ws = visLines[i];
      if (!ws.length) continue;
      const lineRtl = scriptInfo(ws.map(w => w.text).join(' ')).rtl;
      const rows = [[]];
      let rw = 0;
      ws.forEach((w, k) => {
        const wpx = emWidth(w.text, w.icon, MESSAGES_METRICS) * em;
        if (rw > 0 && rw + space + wpx > maxBubbleW - padX * 2) { rows.push([]); rw = 0; }
        rows[rows.length - 1].push({ k, wpx, w });
        rw += (rw > 0 ? space : 0) + wpx;
      });
      const contentW = Math.max(em * 1.6, ...rows.map(row =>
        row.reduce((sum, c) => sum + c.wpx, 0) + space * Math.max(0, row.length - 1)
      ));
      const bw = Math.min(maxBubbleW, contentW + padX * 2);
      const bh = rows.length * lineH + padY * 2;
      bubbles.push({ r, ws, rows, contentW, bw, bh, lineRtl, side: messageSideForLine(r) });
    }
    const totalH = bubbles.reduce((sum, b) => sum + b.bh, 0) + gapY * Math.max(0, bubbles.length - 1);
    const hdrH = Math.max(38, em * 1.9);
    const stackH = totalH + hdrH;
    let cy = Math.max(area.top + hdrH, Math.min(area.bottom - totalH, area.centre - stackH / 2 + hdrH));
    const slots = [];
    const contactName = (track && (track.display_artist || track.artist || track.display_title || track.title)) || 'Now Playing';
    const trackName = (track && (track.display_title || track.title)) || 'Live Lyrics';
    slots.push({
      key: 'msg:hdr', kind: 'msghdr', text: '', icon: '', role: 'active',
      contact: contactName.slice(0, 26), sub: trackName.slice(0, 32),
      initial: (contactName.trim()[0] || '♫').toUpperCase(),
      x: 0, y: cy - hdrH * 0.62, w: colW, h: Math.max(34, em * 1.55), s: 1, r: 0, o: 0.96,
    });
    bubbles.forEach(b => {
      const bx = b.side === 'left' ? -colW / 2 + b.bw / 2 : colW / 2 - b.bw / 2;
      const by = cy + b.bh / 2;
      const isCur = b.r === li;
      const dist = li - b.r;
      const bo = isCur ? 1 : dist === 1 ? 0.74 : 0.48;
      slots.push({
        key: `mb:${b.r}`, kind: 'bubble', side: b.side, active: isCur, past: !isCur,
        text: '', icon: '', role: isCur ? 'active' : 'past',
        x: bx, y: by, w: b.bw, h: b.bh, s: 1, r: 0, o: bo,
      });
      const contentTop = cy + padY + lineH / 2;
      b.rows.forEach((row, rowi) => {
        const rowTotal = row.reduce((sum, c) => sum + c.wpx, 0) + space * Math.max(0, row.length - 1);
        let wx = b.lineRtl ? bx + rowTotal / 2 : bx - b.contentW / 2;
        const wy = contentTop + rowi * lineH;
        row.forEach(c => {
          const role = !isCur ? 'past' : c.k < wi ? 'past' : c.k === wi ? 'active' : 'ghost';
          slots.push(slot(b.r, c.k, c.w, role, {
            msgSide: b.side, s,
            x: b.lineRtl ? wx - c.wpx / 2 : wx + c.wpx / 2, y: wy,
            o: !isCur ? bo : 1,
          }));
          wx += (b.lineRtl ? -1 : 1) * (c.wpx + space);
        });
      });
      cy += b.bh + gapY;
    });
    return slots;
  }

  // ---------- Scroll style: Apple Music / BetterLyrics multi-line depth scroll ----------
  function scrollLayout(loc, area) {
    const rloc = resolveTimedLoc(loc);
    const { li, words: W, wi } = rloc;
    const all = (lyrics && lyrics.lines) || [];
    const maxRow = Math.min(stageW() * 0.80, unit * 7.2);
    const first = Math.max(0, li - 2), last = Math.min(all.length - 1, li + 2);
    const visLines = [];
    for (let r = first; r <= last; r++) visLines.push(r === li ? W : lineWords(r, rloc));
    const baseS = fitLineScale(visLines, maxRow, SCROLL_METRICS, 0.24, 0.50, 0.38, (area.bottom - area.top) * 0.62);
    const wordSpan = k => {
      const end = k + 1 < W.length ? W[k + 1].start_time : (W[k].end_time || W[k].start_time + 0.6);
      return Math.max(0.08, end - W[k].start_time);
    };
    const lines = [];
    for (let i = 0; i < visLines.length; i++) {
      const r = first + i, ws = visLines[i];
      if (!ws.length) continue;
      const d = Math.abs(r - li);
      const ls = d === 0 ? baseS * 1.12 : d === 1 ? baseS * 0.82 : baseS * 0.70;
      const lo = d === 0 ? 1 : d === 1 ? 0.64 : 0.40;
      const blur = d === 0 ? 0 : d === 1 ? 0.6 : 1.5;
      const lineRtl = scriptInfo(ws.map(w => w.text).join(' ')).rtl;
      const em = unit * ls;
      const space = em * 0.38;
      const rows = [[]];
      let rw = 0;
      ws.forEach((w, k) => {
        const wpx = emWidth(w.text, w.icon, SCROLL_METRICS) * em;
        if (rw > 0 && rw + space + wpx > maxRow) { rows.push([]); rw = 0; }
        rows[rows.length - 1].push({ k, wpx, w });
        rw += (rw > 0 ? space : 0) + wpx;
      });
      const lineH = em * 1.28;
      lines.push({ r, d, ls, lo, blur, lineRtl, rows, space, lineH, h: rows.length * lineH });
    }
    const ai = lines.findIndex(l => l.r === li);
    if (ai < 0) return [];
    const gap = unit * baseS * 0.64;
    const ys = new Array(lines.length).fill(area.centre);
    let edge = lines[ai].h / 2;
    for (let i = ai - 1; i >= 0; i--) {
      edge += gap + lines[i].h / 2;
      ys[i] = area.centre - edge;
      edge += lines[i].h / 2;
    }
    edge = lines[ai].h / 2;
    for (let i = ai + 1; i < lines.length; i++) {
      edge += gap + lines[i].h / 2;
      ys[i] = area.centre + edge;
      edge += lines[i].h / 2;
    }
    const slots = [];
    lines.forEach((L, idx) => {
      const cy = ys[idx];
      if (cy + L.h / 2 < area.top - unit * 0.4 || cy - L.h / 2 > area.bottom + unit * 0.4) return;
      const rowY0 = cy - (L.rows.length - 1) * L.lineH / 2;
      L.rows.forEach((row, ri) => {
        const total = row.reduce((sum, c) => sum + c.wpx, 0) + L.space * Math.max(0, row.length - 1);
        let x = L.lineRtl ? total / 2 : -total / 2;
        row.forEach(c => {
          const role = L.r < li ? 'past' : L.r > li ? 'ghost' : (c.k < wi ? 'past' : c.k === wi ? 'active' : 'ghost');
          slots.push(slot(L.r, c.k, c.w, role, {
            s: L.ls, x: L.lineRtl ? x - c.wpx / 2 : x + c.wpx / 2, y: rowY0 + ri * L.lineH,
            o: L.r === li ? (role === 'ghost' ? 0.68 : 1) : L.lo,
            blur: L.blur,
            wipe: role === 'active' ? wordSpan(c.k) : 0,
          }));
          x += (L.lineRtl ? -1 : 1) * (c.wpx + L.space);
        });
      });
    });
    return slots;
  }

  // ---------- Notes style: Apple Notes confessional journal card ----------
  function notesLayout(loc, area) {
    const rloc = resolveTimedLoc(loc);
    const { li, words: W, wi } = rloc;
    const first = Math.max(0, li - 2);
    const cardMaxW = Math.min(stageW() * 0.84, unit * 6.8);
    const visLines = [];
    for (let r = first; r <= li; r++) visLines.push(r === li ? W : lineWords(r, rloc));
    const areaH = (area.bottom - area.top) * 0.86;
    const s = fitLineScale(visLines, cardMaxW * 0.80, NOTES_METRICS, 0.20, 0.42, 0.40, areaH * 0.72);
    const em = unit * s;
    const space = em * 0.40;
    const lineH = em * 1.48;
    const maxRow = cardMaxW * 0.82;

    const blocks = [];
    let maxUsedW = em * 8;
    for (let i = 0; i < visLines.length; i++) {
      const r = first + i, ws = visLines[i];
      if (!ws.length) continue;
      const lineRtl = scriptInfo(ws.map(w => w.text).join(' ')).rtl;
      const rows = [[]];
      let rw = 0;
      ws.forEach((w, k) => {
        const wpx = emWidth(w.text, '', NOTES_METRICS) * em;
        if (rw > 0 && rw + space + wpx > maxRow) { rows.push([]); rw = 0; }
        rows[rows.length - 1].push({ k, wpx, w });
        rw += (rw > 0 ? space : 0) + wpx;
        maxUsedW = Math.max(maxUsedW, rw);
      });
      blocks.push({ r, rows, lineRtl, h: Math.max(1, rows.length) * lineH });
    }
    const padX = em * 1.35, padTop = em * 2.05, padBot = em * 1.35, gap = em * 0.48;
    const cardW = Math.min(cardMaxW, Math.max(maxRow * 0.92, maxUsedW) + padX * 2);
    const bodyH = blocks.reduce((sum, b) => sum + b.h, 0) + gap * Math.max(0, blocks.length - 1);
    const cardH = bodyH + padTop + padBot;
    const cardTop = Math.max(area.top, Math.min(area.bottom - cardH, area.centre - cardH / 2));
    const cardY = cardTop + cardH / 2;
    let cy = cardTop + padTop;
    const leftEdge = -cardW / 2 + padX;
    const rightEdge = cardW / 2 - padX;
    const hdrDate = new Date().toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    const hdrTitle = ((track && (track.display_title || track.title)) || 'Notes').slice(0, 32);
    const hdrArtist = ((track && (track.display_artist || track.artist)) || '').slice(0, 28);
    const wordTotal = W.length;
    const slots = [{
      key: 'notes:sheet', kind: 'sheet', text: '', icon: '', role: 'active',
      hdrText: `${hdrTitle}  ·  ${hdrDate}`,
      hdrArtist,
      hdrMeta: `Line ${li + 1} · ${Math.min(wi + 1, wordTotal)}/${wordTotal} words`,
      x: 0, y: cardY, w: cardW, h: cardH, s: 1, r: 0, o: 1,
    }];
    blocks.forEach(b => {
      const isCur = b.r === li;
      b.rows.forEach((row, ri) => {
        const y = cy + ri * lineH + lineH / 2;
        let x = b.lineRtl ? rightEdge : leftEdge;
        row.forEach(c => {
          const role = !isCur ? 'past' : c.k < wi ? 'past' : c.k === wi ? 'active' : 'ghost';
          const cx = b.lineRtl ? x - c.wpx / 2 : x + c.wpx / 2;
          slots.push(slot(b.r, c.k, { text: c.w.text, icon: '' }, role, {
            s, x: cx, y,
            o: !isCur ? (b.r === li - 1 ? 0.65 : 0.45) : (role === 'ghost' ? 0.14 : 1),
            chars: Array.from(c.w.text).length,
          }));
          if (isCur && c.k === wi) {
            const caretX = b.lineRtl ? x - c.wpx - space * 0.25 : x + c.wpx + space * 0.35;
            slots.push({ key: 'caret', kind: 'caret', text: '', icon: '', role: 'active', x: caretX, y, s: s * 0.92, r: 0, o: 1 });
          }
          x += (b.lineRtl ? -1 : 1) * (c.wpx + space);
        });
      });
      cy += b.h + gap;
    });
    return slots;
  }

  // ---------- Editorial style: Swiss magazine poster typography ----------
  const FILLER_WORDS = new Set(['a','an','the','and','or','but','if','in','on','at','to','for','of','by','as','is','am','are','was','were','be','been','it','my','me','we','us','you','your','he','him','she','her','they','them','so','no','up','do','oh','ah','ooh','yeah']);
  function pickEditorialSerifIndex(words) {
    let best = -1, bestLen = 0;
    words.forEach((w, k) => {
      const text = String(w.text || '');
      if (scriptInfo(text).nonLatin) return;
      const clean = text.toLowerCase().replace(/[^a-z']/g, '');
      const len = clean.length;
      if (len < 3) return;
      const score = FILLER_WORDS.has(clean) ? len * 0.25 : len;
      if (score > bestLen) { bestLen = score; best = k; }
    });
    return best;
  }
  const editorialSerif = (k, text, chosenIdx) => {
    if (chosenIdx !== undefined) return k === chosenIdx;
    return !scriptInfo(text || '').nonLatin && Array.from(text || '').length >= 5;
  };
  const editorialMetrics = (k, text, chosenIdx) => editorialSerif(k, text, chosenIdx) ? EDITORIAL_SERIF_METRICS : EDITORIAL_METRICS;
  function editorialLayout(loc, area) {
    const rloc = resolveTimedLoc(loc);
    const { li, words: W, wi } = rloc;
    const all = (lyrics && lyrics.lines) || [];
    const maxRow = Math.min(stageW() * 0.80, unit * 7.0);
    const serifIdx = pickEditorialSerifIndex(W);
    const isChorus = !!(chorus && chorus.has(li));
    const s = fitLineScale([W], maxRow, (k, text) => editorialMetrics(k, text, serifIdx), 0.24, 0.54, 0.38, (area.bottom - area.top) * 0.66);
    const em = unit * s;
    const space = em * 0.38;
    const lineH = em * 1.30;
    const lineRtl = scriptInfo(W.map(w => w.text).join(' ')).rtl;
    const rows = [[]];
    let rw = 0;
    W.forEach((w, k) => {
      const m = editorialMetrics(k, w.text, serifIdx);
      const isSerif = m === EDITORIAL_SERIF_METRICS;
      const wsScale = isSerif ? s * 1.16 : s;
      const wpx = emWidth(w.text, '', m) * (unit * wsScale);
      if (rw > 0 && rw + space + wpx > maxRow) { rows.push([]); rw = 0; }
      rows[rows.length - 1].push({ k, wpx, s: wsScale, isSerif });
      rw += (rw > 0 ? space : 0) + wpx;
    });
    const blockH = rows.length * lineH;
    const kickerH = em * 0.85;
    const ruleGap = em * 0.62;
    const hasPrev = li > 0 && all[li - 1] && all[li - 1].text;
    const totalH = blockH + kickerH + (hasPrev ? em * 1.05 : ruleGap);
    let topY = Math.max(area.top + em * 0.3, Math.min(area.bottom - totalH - em * 0.3, area.centre - totalH / 2));
    const slots = [];
    const edArtist = ((track && (track.display_artist || track.artist)) || 'LYRIFY').toUpperCase().slice(0, 26);
    const edTag = isChorus ? 'CHORUS' : 'VERSE';
    const edNum = String(li + 1).padStart(2, '0');
    const ruleW = maxRow * 0.92;
    // Swiss magazine masthead / kicker line
    slots.push({
      key: 'ed:kicker', kind: 'edkicker', text: '', icon: '', role: 'active',
      num: edNum, artist: edArtist, tag: edTag,
      x: 0, y: topY + em * 0.16, w: ruleW, h: Math.max(20, em * 0.55), s: 1, r: 0, o: 0.9,
    });
    topY += kickerH * 0.78;
    // Big translucent editorial issue numeral behind the spread
    slots.push({
      key: 'ed:num', kind: 'ednum', text: edNum, icon: '', role: 'past',
      x: lineRtl ? -ruleW * 0.42 : ruleW * 0.42, y: topY + blockH * 0.48,
      s: Math.min(1.65, Math.max(0.9, s * 2.9)), r: 0, o: 0.16,
    });
    // Vertical margin rule on verses for magazine column rhythm
    if (!isChorus) {
      slots.push({
        key: 'ed:bar', kind: 'edbar', text: '', icon: '', role: 'active',
        x: lineRtl ? maxRow * 0.48 : -maxRow * 0.48, y: topY + (hasPrev ? em * 1.05 : ruleGap) + blockH / 2,
        w: 4, h: blockH * 0.88, s: 1, r: 0, o: 0.9,
      });
    }
    if (hasPrev) {
      const prev = all[li - 1].text;
      const ps = Math.min(0.22, (maxRow * 0.92) / Math.max(1, emWidth(prev, '', EDITORIAL_METRICS) * unit));
      slots.push(slot(li - 1, 0, { text: prev, icon: '' }, 'past', {
        s: ps, x: isChorus ? 0 : (lineRtl ? maxRow * 0.44 - emWidth(prev, '', EDITORIAL_METRICS) * unit * ps / 2 : -maxRow * 0.44 + emWidth(prev, '', EDITORIAL_METRICS) * unit * ps / 2),
        y: topY + em * 0.25, o: 0.54,
      }));
      slots.push({
        key: 'ed:rule', kind: 'edrule', text: '', icon: '', role: 'active',
        x: 0, y: topY + em * 0.65, w: ruleW, h: 1.5, s: 1, r: 0, o: 0.85,
      });
      topY += em * 1.05;
    } else {
      slots.push({
        key: 'ed:rule', kind: 'edrule', text: '', icon: '', role: 'active',
        x: 0, y: topY, w: ruleW, h: 1.5, s: 1, r: 0, o: 0.78,
      });
      topY += ruleGap;
    }
    const rowY0 = topY + lineH / 2;
    rows.forEach((row, ri) => {
      const total = row.reduce((sum, c) => sum + c.wpx, 0) + space * Math.max(0, row.length - 1);
      // Vary alignment: verses lean to the reading edge, choruses sit bold & centred
      let x = isChorus
        ? (lineRtl ? total / 2 : -total / 2)
        : (lineRtl ? maxRow * 0.44 : -maxRow * 0.44);
      row.forEach(c => {
        const role = c.k < wi ? 'past' : c.k === wi ? 'active' : 'ghost';
        slots.push(slot(li, c.k, { text: W[c.k].text, icon: '' }, role, {
          s: c.s, x: lineRtl ? x - c.wpx / 2 : x + c.wpx / 2, y: rowY0 + ri * lineH,
          o: role === 'ghost' ? 0.68 : 1, serif: c.isSerif, italic: c.isSerif,
        }));
        x += (lineRtl ? -1 : 1) * (c.wpx + space);
      });
    });
    return slots;
  }

  // How a word arrives and departs, per style
  function enterState(sl) {
    if (reduceMotion()) return { o: 0 };
    const m = (cfg.motion ?? 1) * (variant ? variant.motion : 1);
    const [ex, ey] = variant ? variant.enter : [0, 1];
    const dir = variant ? variant.dir : 1;
    const R = Math.min(innerWidth * 0.34, unit * 3.6) * m;
    if (sl.kind === 'line') return { len: 0 };                 // lines draw themselves in
    if (sl.kind === 'bubble') return { y: sl.y + unit * 0.42, s: 0.94, o: 0 };
    if (sl.kind === 'ring') return { s: sl.s * 0.5, o: 0.85 };
    if (sl.kind === 'caret' || sl.kind === 'gutter' || sl.kind === 'sheet' || sl.kind === 'edrule' || sl.kind === 'edkicker' || sl.kind === 'edbar' || sl.kind === 'ednum' || sl.kind === 'codepanel' || sl.kind === 'codehline' || sl.kind === 'indentguide' || sl.kind === 'msghdr' || sl.kind === 'orbitring' || sl.tok) return { o: 0 };
    if (sl.node) return { s: sl.s * 0.4, o: 0 };
    const sqDir = (sl.li != null ? (sl.li % 2 === 0 ? 1 : -1) : 1) * dir;
    switch (style) {
      case 'POP': return { s: sl.s * 0.35, o: 0 };
      case 'INKBLOT': return { s: sl.s * 0.92, x: sl.x + dir * (sl.wpx || 0) * 0.16, o: 0 };
      case 'SQUEEZE': return { sx: 0.001, x: sl.x + sqDir * (sl.wpx || 0) / 2, o: 1 };
      case 'STAMP': return { s: sl.s * 2.6, o: 0, r: sl.r + 18 * dir };
      case 'BASE': return { o: 0 };                              // plain: fade in, nothing else
      case 'LINE':
      case 'SCROLL': return { y: sl.y + unit * 0.3, o: 0 };
      case 'MESSAGES': return { y: sl.y + unit * 0.42, o: 0 };
      case 'NOTES': return { o: 0 };
      case 'EDITORIAL': return { y: sl.y + unit * 0.22, o: 0 };
      case 'ORBIT': return { x: sl.x + dir * R * 0.9, z: -R, o: 0 };
      default: return { x: sl.x + ex * unit * 0.55 * m, y: sl.y + ey * unit * 0.55 * m, s: sl.s * (1 - 0.1 * m), o: 0 };
    }
  }

  function leaveState(el) {
    const num = v => parseFloat(el.style.getPropertyValue(v)) || 0;
    if (reduceMotion()) return {};
    const m = (cfg.motion ?? 1) * (variant ? variant.motion : 1);
    const [ex, ey] = variant ? variant.enter : [0, 1];
    const dir = variant ? variant.dir : 1;
    const R = Math.min(innerWidth * 0.34, unit * 3.6);
    if (el.classList.contains('msg-bubble')) return { '--y': (num('--y') - unit * 0.45) + 'px' };
    if (el.classList.contains('stamp-ring')) return { '--s': num('--s') * 1.9, '--o': 0 };
    if (!el.classList.contains('w') || el.classList.contains('node') || el.classList.contains('tok')) return {};   // just fade
    const sqDir = (lastLoc && lastLoc.li % 2 === 0 ? 1 : -1) * dir;
    switch (style) {
      case 'POP': return { '--s': num('--s') * 1.28 };
      case 'INKBLOT': return { '--s': num('--s') * 1.06 };
      case 'SQUEEZE': return { '--sx': 0.001, '--x': (num('--x') - sqDir * (parseFloat(el.dataset.w) || 0) / 2) + 'px' };
      case 'STAMP': return { '--s': num('--s') * 0.8 };
      case 'BASE': return {};
      case 'LINE':
      case 'SCROLL':
      case 'MESSAGES': return { '--y': (num('--y') - unit * 0.4) + 'px' };
      case 'NOTES':
      case 'EDITORIAL': return { '--y': (num('--y') - unit * 0.25) + 'px' };
      case 'ORBIT': return { '--x': (num('--x') - dir * R * 0.9) + 'px', '--z': -R + 'px' };
      default: return { '--x': (num('--x') - ex * unit * 0.9 * m) + 'px', '--y': (num('--y') - ey * unit * 0.9 * m) + 'px' };
    }
  }

  // ---------- Goo (ink / clay) blur, only while a morph is happening ----------
  let gooRaf = 0;
  function startGoo(peakPx, ms) {
    const blur = document.getElementById('gooBlur');
    if (!blur || reduceMotion() || body.classList.contains('lowpower')) return;
    cancelAnimationFrame(gooRaf);
    body.classList.add('morphing');
    const t0 = performance.now();
    const step = () => {
      const p = (performance.now() - t0) / ms;
      if (p >= 1) {
        blur.setAttribute('stdDeviation', '0');
        body.classList.remove('morphing');   // crisp text and no filter cost at rest
        return;
      }
      blur.setAttribute('stdDeviation', (peakPx * Math.sin(Math.PI * p)).toFixed(2));
      gooRaf = requestAnimationFrame(step);
    };
    gooRaf = requestAnimationFrame(step);
  }

  // ---------- Remold: the old word's letters rearrange into the new word ----------
  const remold = { el: null, slab: null, txt: null, letters: [], key: '' };
  const rawCache = new Map();
  function rawEm(text) {            // unclamped width in em at the remold weight
    let w = rawCache.get(text);
    if (w === undefined) {
      measureCtx.font = `${scriptInfo(text).nonLatin ? 700 : 800} 100px ${FONT_FAMILY}`;
      w = measureCtx.measureText(text).width / 100;
      rawCache.set(text, w);
    }
    return w;
  }

  function layoutLetters(units) {
    const text = units.join('');
    const track = scriptInfo(text).nonLatin ? 0 : -0.035;     // matches the CSS letter-spacing
    const total = rawEm(text) + track * Math.max(0, units.length - 1);
    const xs = [];
    for (let j = 0; j < units.length; j++) {
      const left = rawEm(units.slice(0, j).join('')) + track * j;
      xs.push(left + rawEm(units[j]) / 2 - total / 2);
    }
    return { xs, total };
  }

  function setLetter(el, x, scale, blurEm, opacity) {
    el.style.setProperty('--lx', x + 'em');
    el.style.setProperty('--ls', scale);
    el.style.setProperty('--lb', blurEm + 'em');
    el.style.opacity = opacity;
  }

  function clearRemold() {
    if (!remold.el) return;
    const el = remold.el;
    el.style.opacity = 0;
    setTimeout(() => el.remove(), 400);
    Object.assign(remold, { el: null, slab: null, txt: null, letters: [], key: '' });
  }

  function renderRemold(loc) {
    if (loc.kind !== 'word') { clearRemold(); return false; }
    if (!remold.el) {
      const el = document.createElement('div'); el.className = 'rm';
      const slab = document.createElement('div'); slab.className = 'rm-slab';
      const txt = document.createElement('div'); txt.className = 'rm-txt';
      el.append(slab, txt);
      stack.appendChild(el);
      Object.assign(remold, { el, slab, txt, letters: [], key: '' });
    }
    const key = loc.li + ':' + loc.wi;
    if (remold.key === key) return true;
    const first = !remold.key;
    remold.key = key;

    const text = caps(loc.words[loc.wi].text);
    const area = safeArea();
    const maxW = maxWordWidth();
    const s = Math.max(0.2, Math.min(1.12, maxW / (Math.max(rawEm(text), 0.6) * unit), (area.bottom - area.top) * 0.82 / unit));
    remold.el.style.fontSize = (unit * s) + 'px';
    remold.el.style.setProperty('--y', area.centre + 'px');

    const units = letterUnits(text);              // graphemes; a joined-script word stays one piece
    const { xs, total } = layoutLetters(units);
    remold.slab.style.width = (total + 0.16) + 'em';

    // match each new letter to the closest unused old letter with the same character
    const old = remold.letters, n = old.length, m = units.length;
    const used = new Array(n).fill(false);
    const next = [];
    for (let j = 0; j < m; j++) {
      const ch = units[j];
      const pj = m > 1 ? j / (m - 1) : 0.5;
      let best = -1, bestD = 1e9;
      for (let i = 0; i < n; i++) {
        if (used[i] || old[i].ch.toLowerCase() !== ch.toLowerCase()) continue;
        const d = Math.abs((n > 1 ? i / (n - 1) : 0.5) - pj);
        if (d < bestD) { bestD = d; best = i; }
      }
      if (best >= 0 && bestD < 0.5) {
        used[best] = true;                      // same letter: slide it to its new spot & briefly highlight reused letters
        const L = old[best];
        L.ch = ch; L.el.textContent = ch; L.x = xs[j];
        L.el.classList.remove('rm-reused'); void L.el.offsetWidth; L.el.classList.add('rm-reused');
        setLetter(L.el, xs[j], 1, 0, 1);
        next.push(L);
      } else {
        // new letter (or joined-script whole word): clean rise & crossfade
        const el = document.createElement('span');
        const isJoined = scriptInfo(text).nonLatin && units.length === 1;
        el.className = 'rm-l' + (isJoined ? ' rm-joined' : '');
        el.textContent = ch;
        const fromX = n && !isJoined ? old[Math.round(pj * (n - 1))].x : xs[j];
        setLetter(el, fromX, first ? 1 : (isJoined ? 0.96 : 0.2), first || isJoined ? 0 : 0.06, 0);
        if (isJoined) el.style.setProperty('--ly', '0.28em');
        el.style.transition = 'none';
        remold.txt.appendChild(el);
        void el.offsetWidth;
        el.style.transition = '';
        if (isJoined) el.style.setProperty('--ly', '0em');
        setLetter(el, xs[j], 1, 0, 1);
        next.push({ ch, el, x: xs[j] });
      }
    }
    // leftover old letters melt into the nearest new position
    old.forEach((L, i) => {
      if (used[i]) return;
      const j = Math.round((n > 1 ? i / (n - 1) : 0.5) * Math.max(0, m - 1));
      setLetter(L.el, xs[Math.max(0, Math.min(m - 1, j))] || 0, 0.2, 0.06, 0);
      setTimeout(() => L.el.remove(), 520);
    });
    remold.letters = next;
    // no full-word blur here: only the sprouting / melting letters soften, so text stays readable
    return true;
  }

  // ---------- Motion engine ----------
  // CSS transitions render at the screen's full refresh rate (144 frames a second on a 144 Hz screen)
  // for as long as anything moves, which while someone is singing is nearly always. Instead we tween
  // the layout variables ourselves at a capped rate (60 fps by default, 30 on battery) and draw nothing
  // at all while nothing moves.
  const UNITS = { x: 'px', y: 'px', z: 'px', s: '', r: 'deg', o: '', sx: '', len: 'px', ang: 'deg', w: 'px', h: 'px' };
  const moving = new Set();
  function bezier(x1, y1, x2, y2) {
    const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
    const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    const fx = t => ((ax * t + bx) * t + cx) * t, fy = t => ((ay * t + by) * t + cy) * t;
    const dfx = t => (3 * ax * t + 2 * bx) * t + cx;
    return x => {
      if (x <= 0) return 0;
      if (x >= 1) return 1;
      let t = x;
      for (let i = 0; i < 6; i++) { const d = fx(t) - x, dd = dfx(t); if (Math.abs(d) < 1e-4 || !dd) break; t -= d / dd; }
      return fy(Math.min(1, Math.max(0, t)));
    };
  }
  const EASE = {
    glide: bezier(.22, 1, .36, 1), spring: bezier(.34, 1.56, .64, 1), slam: bezier(.2, 1.9, .45, 1),
    squeeze: bezier(.68, 0, .22, 1.18), hard: bezier(.6, 0, .2, 1), out: bezier(0, 0, .58, 1), in: bezier(.42, 0, 1, 1),
  };
  // Mood scales the style's own duration rather than replacing it, preserving each style's character
  const MOOD_TEMPO = { heavy: 0.62, neon: 0.80, bright: 0.90, smooth: 1.28, soft: 1.45 };
  // [movement ms, movement easing, fade ms, fade delay ms] per style / mood
  function motionFor(el, leaving) {
    const mood = body.dataset.mood;
    if (el.classList.contains('caret')) return [180, EASE.glide, 180];
    if (el.classList.contains('ln')) return [550, EASE.glide, 400];
    if (style === 'BASE') return [320, EASE.glide, 260];       // plain and calm, whatever the mood
    let base;
    switch (style) {
      case 'POP': base = leaving ? [350, EASE.in, 300] : [620, EASE.spring, 220]; break;
      case 'STAMP': base = el.classList.contains('active') && !leaving ? [420, EASE.slam, 120] : [620, EASE.spring, 220]; break;
      case 'SQUEEZE': base = leaving ? [460, EASE.squeeze, 150, 340] : [460, EASE.squeeze, 200]; break;
      case 'LINE': base = [450, EASE.glide, 300]; break;
      case 'SCROLL': base = [580, EASE.spring, 380]; break;
      case 'MESSAGES': base = [440, EASE.spring, 260]; break;
      case 'NOTES': base = [300, EASE.glide, 200]; break;
      case 'EDITORIAL': base = [420, EASE.glide, 280]; break;
      case 'ORBIT': base = [600, EASE.glide, 450]; break;
      case 'INKBLOT': base = [620, EASE.glide, 500]; break;
      default: base = leaving ? [420, EASE.glide, 300] : [520, EASE.glide, 380]; break;
    }
    const mult = MOOD_TEMPO[mood] || 1;
    const ease = (mood === 'heavy' && style !== 'POP' && style !== 'STAMP' && style !== 'SQUEEZE') ? EASE.hard : base[1];
    return [Math.round(base[0] * mult), ease, Math.round(base[2] * mult), Math.round((base[3] || 0) * mult)];
  }
  function writeVars(el, v) {
    for (const k in v) {
      if (v[k] === undefined || !(k in UNITS)) continue;
      el.style.setProperty('--' + k, UNITS[k] ? (+v[k]).toFixed(2) + UNITS[k] : (+v[k]).toFixed(4));
    }
  }
  function setNow(el, vals) {
    el._v = Object.assign(el._v || {}, vals);
    writeVars(el, vals);
  }
  function animateTo(el, vals, leaving, becomingActive) {
    const cur = Object.assign({}, el._v || {});
    for (const k in vals) if (cur[k] === undefined) cur[k] = vals[k];
    let changed = false;
    for (const k in vals) if (Math.abs(cur[k] - vals[k]) > 1e-3) changed = true;
    if (!changed && !el._tw) { setNow(el, vals); return 0; }
    if (el._tw && !leaving) {
      // already heading there: let it finish instead of restarting (a restart would re-run a slow fade)
      let same = true;
      for (const k in vals) if (el._tw.to[k] === undefined || Math.abs(el._tw.to[k] - vals[k]) > 1e-3) { same = false; break; }
      if (same) return Math.max(0, el._tw.t0 + Math.max(el._tw.dur, el._tw.odur + (el._tw.odelay || 0)) - performance.now());
    }
    let [dur, ease, odur, odelay = 0] = motionFor(el, leaving);
    if (becomingActive) { odur = Math.min(odur, 140); odelay = 0; }   // the sung word is readable at once
    if (reduceMotion()) {
      // calmer: positions snap, only the fade animates
      const snap = Object.assign({}, vals); delete snap.o;
      setNow(el, snap);
      el._tw = { from: cur, to: Object.assign({}, cur, snap, { o: vals.o ?? cur.o }), t0: performance.now(), dur: 1, ease: EASE.out, odur: 250 };
    } else {
      el._tw = { from: cur, to: Object.assign({}, cur, vals), t0: performance.now(), dur, ease, odur, odelay };
    }
    el.classList.add('mv');                  // own graphics layer only while it moves
    moving.add(el);
    return Math.max(dur, odur + odelay);
  }
  function stepMotion(now) {
    moving.forEach(el => {
      const tw = el._tw;
      if (!tw || !el.isConnected) { moving.delete(el); el.classList.remove('mv'); return; }
      const p = Math.min(1, (now - tw.t0) / tw.dur), po = Math.min(1, Math.max(0, now - tw.t0 - (tw.odelay || 0)) / tw.odur);
      const e = tw.ease(p), eo = EASE.out(po);
      const v = {};
      for (const k in tw.to) {
        const a = tw.from[k], b = tw.to[k];
        v[k] = a === undefined ? b : a + (b - a) * (k === 'o' ? eo : e);
      }
      el._v = v;
      writeVars(el, v);
      if (p >= 1 && po >= 1) { el._tw = null; moving.delete(el); el.classList.remove('mv'); }
    });
  }
  function slotVals(sl) {
    const v = { x: sl.x || 0, y: sl.y || 0, z: sl.z || 0, s: sl.s, r: sl.r || 0, o: sl.o, sx: sl.sx == null ? 1 : sl.sx };
    if (sl.len != null) { v.len = sl.len; v.ang = sl.ang; }
    if (sl.w != null) { v.w = sl.w; v.h = sl.h; }
    return v;
  }
  function cssToNums(obj) {           // leaveState speaks CSS ("--y": "120px"); the engine wants numbers
    const out = {};
    for (const k in obj) out[k.replace(/^--/, '')] = parseFloat(obj[k]);
    return out;
  }

  // Ship's slow 3D drift, computed here at 30 fps instead of a CSS animation at full refresh rate
  let lastDrift = 0;
  function driftFrame(now) {
    if (style !== 'SHIP' || reduceMotion() || body.classList.contains('lowpower')) {
      if (lastDrift) { drift.style.transform = ''; lastDrift = 0; }
      return false;
    }
    if (now - lastDrift < 33) return true;
    lastDrift = now;
    const m = (cfg.motion ?? 1) * (variant ? variant.motion : 1);
    // Reduce tilt while a long word is active so wide text stays comfortable to read
    const curText = (lastLoc && lastLoc.kind === 'word' && lastLoc.words && lastLoc.words[lastLoc.wi]) ? lastLoc.words[lastLoc.wi].text : '';
    const tiltDamp = curText.length >= 10 ? 0.45 : curText.length >= 7 ? 0.65 : 1;
    const k = variant ? variant.drift : 0;
    const t = now / 1000;
    const speeds = [[0.17, 0.11], [0.13, 0.09], [0.21, 0.15]][k] || [0.17, 0.11];
    const rx = Math.sin(t * speeds[0] * 2 * Math.PI / 3) * 13 * m * tiltDamp;
    const ry = Math.sin(t * speeds[1] * 2 * Math.PI / 3 + k) * 19 * m * tiltDamp;
    const rz = Math.sin(t * 0.05 * 2 * Math.PI + k * 2) * 2.5 * m * tiltDamp;
    const tz = -30 - 25 * Math.sin(t * 0.07 * 2 * Math.PI);
    drift.style.transform = `rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg) rotateZ(${rz.toFixed(2)}deg) translateZ(${tz.toFixed(1)}px)`;
    return true;
  }

  // frame-rate cap: battery 30, balanced 60, smooth = the screen's own rate
  function targetFps() {
    if (cfg.screensaver) return 60;
    if (cfg.battery_saver && cfg.on_battery) return 30;
    // a window attached to the desktop costs about twice as much per frame as a normal one,
    // so Balanced draws the desktop at 30 fps and fullscreen / floating at 60
    if ((cfg.frame_rate || 'balanced') === 'balanced') return mode === 'DESKTOP_WALLPAPER' ? 30 : 60;
    return { battery: 30, smooth: 1000 }[cfg.frame_rate] || 60;
  }

  // ---------- Keyed DOM reconciliation ----------
  const live = new Map(); // key -> element

  function makeWord(sl) {
    const el = document.createElement('div');
    if (sl.kind === 'line') {          // connector lines and curved tapering branches
      if (sl.curved) {
        el.className = 'ln br-curve';
        const ns = 'http://www.w3.org/2000/svg';
        const svg = document.createElementNS(ns, 'svg');
        svg.setAttribute('class', 'br-svg');
        svg.setAttribute('viewBox', '0 -40 100 80');
        svg.setAttribute('preserveAspectRatio', 'none');
        const path = document.createElementNS(ns, 'path');
        const bend = Math.max(-34, Math.min(34, sl.ctrlBend || 16));
        path.setAttribute('d', `M 0 0 Q 50 ${bend} 100 0`);
        path.setAttribute('stroke-width', String(sl.thickness || 3));
        svg.appendChild(path);
        el.appendChild(svg);
      } else {
        el.className = 'ln' + (sl.pulse ? ' spoke-pulse' : '');
      }
      return el;
    }
    if (sl.kind === 'caret') {
      el.className = 'caret';
      return el;
    }
    if (sl.kind === 'ring') {
      el.className = 'stamp-ring';
      return el;
    }
    if (sl.kind === 'orbitring') {
      el.className = 'orbit-ring';
      return el;
    }
    if (sl.kind === 'nextline') {
      el.className = 'next-line-preview';
      el.textContent = sl.text;
      const info = scriptInfo(sl.text);
      if (info.rtl) el.dir = 'rtl';
      return el;
    }
    if (sl.kind === 'bubble') {
      el.className = 'msg-bubble ' + (sl.side === 'right' ? 'msg-right' : 'msg-left') + (sl.typing ? ' msg-typing' : '');
      if (sl.typing) el.innerHTML = '<i></i><i></i><i></i>';
      return el;
    }
    if (sl.kind === 'msghdr') {
      el.className = 'msg-header';
      const av = document.createElement('span'); av.className = 'msg-av'; av.textContent = sl.initial || '♫';
      const meta = document.createElement('div'); meta.className = 'msg-hmeta';
      const name = document.createElement('b'); name.textContent = sl.contact || 'Now Playing';
      const sub = document.createElement('span'); sub.textContent = sl.sub || '';
      meta.append(name, sub);
      const pill = document.createElement('em'); pill.className = 'msg-live'; pill.textContent = 'LIVE';
      el.append(av, meta, pill);
      return el;
    }
    if (sl.kind === 'codepanel') {
      el.className = 'code-panel';
      const bar = document.createElement('div'); bar.className = 'code-titlebar';
      const dots = document.createElement('span'); dots.className = 'code-dots';
      dots.innerHTML = '<i class="r"></i><i class="y"></i><i class="g"></i>';
      const tab = document.createElement('span'); tab.className = 'code-tab'; tab.textContent = sl.fileName || 'lyrics.js';
      const meta = document.createElement('span'); meta.className = 'code-meta'; meta.textContent = sl.meta || '';
      bar.append(dots, tab, meta);
      const div = document.createElement('div'); div.className = 'code-gdiv';
      el.append(bar, div);
      return el;
    }
    if (sl.kind === 'codehline') {
      el.className = 'code-hline';
      return el;
    }
    if (sl.kind === 'indentguide') {
      el.className = 'code-iguide';
      return el;
    }
    if (sl.kind === 'sheet') {
      el.className = 'notes-sheet';
      const hdr = document.createElement('div');
      hdr.className = 'notes-hdr';
      const left = document.createElement('span'); left.className = 'notes-back'; left.textContent = '‹ Notes';
      const title = document.createElement('span'); title.className = 'notes-title'; title.textContent = sl.hdrText || 'Notes';
      const sub = document.createElement('span'); sub.className = 'notes-artist'; sub.textContent = sl.hdrArtist || '';
      hdr.append(left, title, sub);
      const foot = document.createElement('div');
      foot.className = 'notes-foot';
      foot.textContent = sl.hdrMeta || '';
      el.append(hdr, foot);
      return el;
    }
    if (sl.kind === 'edrule') {
      el.className = 'ed-rule';
      return el;
    }
    if (sl.kind === 'edkicker') {
      el.className = 'ed-kicker';
      const left = document.createElement('span'); left.className = 'ed-kleft';
      const num = document.createElement('b'); num.textContent = sl.num || '01';
      const art = document.createElement('em'); art.textContent = sl.artist || 'LYRIFY';
      left.append(num, art);
      const tag = document.createElement('span'); tag.className = 'ed-ktag'; tag.textContent = sl.tag || 'VERSE';
      el.append(left, tag);
      return el;
    }
    if (sl.kind === 'edbar') {
      el.className = 'ed-bar';
      return el;
    }
    if (sl.kind === 'ednum') {
      el.className = 'ed-num';
      el.textContent = sl.text || '01';
      return el;
    }
    el.className = 'w' + (sl.node ? ' node' : '') + (sl.tok ? ' tok tok-' + sl.tok : '') +
      (sl.msgSide ? ' msg-w-' + sl.msgSide : '') + (sl.serif ? ' serif' : '') +
      (sl.kind === 'gutter' ? ' tok gutter' + (sl.comment ? ' comment' : '') : '');
    if (sl.kind !== 'gutter') {
      // right script, direction and glyph variant for this word (see .w.nl / .w.rtl in the CSS)
      const info = scriptInfo(sl.text);
      if (info.nonLatin) el.classList.add('nl');
      if (info.rtl) { el.classList.add('rtl'); el.dir = 'rtl'; }
      const lang = info.lang || (info.han ? hanLang : '');
      if (lang) el.lang = lang;
    }
    if (sl.node) {
      if (sl.nodeKind === 'leaf') {
        const leaf = document.createElement('span');
        leaf.className = 'leaf-bud';
        el.appendChild(leaf);
      } else if (sl.nodeKind === 'dot') {
        const dot = document.createElement('span');
        dot.className = 'web-dot';
        el.appendChild(dot);
      } else {
        const star = document.createElement('span');
        star.className = 'star';
        star.textContent = sl.starGlyph || '\u2726';
        el.appendChild(star);
      }
    }
    const t = document.createElement('span');
    t.className = 't';
    if (sl.kind === 'fx') {
      // Fisheye: strong optical barrel curvature — centre stays bold & sharp, edges curve & shrink noticeably
      const chars = letterUnits(sl.text), n = chars.length;
      const curveDir = sl.fxCurveDir || 0;
      chars.forEach((ch, i) => {
        const u = n > 1 ? (i / (n - 1)) * 2 - 1 : 0;      // -1 left .. +1 right
        const absU = Math.abs(u);
        const bend = absU > 0.2 ? (absU - 0.2) / 0.8 : 0;
        const c = document.createElement('span');
        c.className = 'lc';
        const fs = 1.08 - 0.42 * Math.pow(bend, 1.65);
        const dy = (curveDir === 0 ? 0.14 : 0.22 * curveDir) * bend * bend;
        const rot = u * bend * (curveDir === 0 ? 6.5 : 10 * curveDir);
        const sx = 1.0 - 0.16 * bend * bend;
        c.style.fontSize = fs.toFixed(3) + 'em';
        c.style.transform = `translateY(${dy.toFixed(3)}em) rotate(${rot.toFixed(2)}deg) scaleX(${sx.toFixed(3)})`;
        c.textContent = ch;
        t.appendChild(c);
      });
    } else {
      t.textContent = sl.text;
    }
    el.appendChild(t);
    if (sl.icon) {
      const ic = document.createElement('span');
      ic.className = 'ic';
      ic.textContent = sl.icon;
      el.appendChild(ic);
    }
    return el;
  }

  function place(el, sl, immediate) {
    if (immediate || sl.kind === 'caret') setNow(el, slotVals(sl));   // a text cursor snaps, it doesn't glide
    else animateTo(el, slotVals(sl), false, sl.role === 'active' && !el.classList.contains('active'));
    if (sl.kind === 'bubble') {
      el.classList.toggle('is-active', !!sl.active);
      el.classList.toggle('is-past', !!sl.past);
      el.classList.toggle('msg-left', sl.side === 'left');
      el.classList.toggle('msg-right', sl.side === 'right');
      return;
    }
    if (sl.kind === 'sheet') {
      const title = el.querySelector('.notes-title');
      if (title && sl.hdrText && title.textContent !== sl.hdrText) title.textContent = sl.hdrText;
      const art = el.querySelector('.notes-artist');
      if (art && sl.hdrArtist !== undefined && art.textContent !== sl.hdrArtist) art.textContent = sl.hdrArtist;
      const foot = el.querySelector('.notes-foot');
      if (foot && sl.hdrMeta !== undefined && foot.textContent !== sl.hdrMeta) foot.textContent = sl.hdrMeta;
      return;
    }
    if (sl.kind === 'codepanel') {
      const tab = el.querySelector('.code-tab');
      if (tab && sl.fileName && tab.textContent !== sl.fileName) tab.textContent = sl.fileName;
      const meta = el.querySelector('.code-meta');
      if (meta && sl.meta !== undefined && meta.textContent !== sl.meta) meta.textContent = sl.meta;
      const gdiv = el.querySelector('.code-gdiv');
      if (gdiv && sl.gutterX != null) gdiv.style.left = sl.gutterX + 'px';
      return;
    }
    if (sl.kind === 'msghdr') {
      const av = el.querySelector('.msg-av');
      if (av && sl.initial && av.textContent !== sl.initial) av.textContent = sl.initial;
      const name = el.querySelector('.msg-hmeta b');
      if (name && sl.contact && name.textContent !== sl.contact) name.textContent = sl.contact;
      const sub = el.querySelector('.msg-hmeta span');
      if (sub && sl.sub !== undefined && sub.textContent !== sl.sub) sub.textContent = sl.sub;
      return;
    }
    if (sl.kind === 'edkicker') {
      const num = el.querySelector('.ed-kleft b');
      if (num && sl.num && num.textContent !== sl.num) num.textContent = sl.num;
      const art = el.querySelector('.ed-kleft em');
      if (art && sl.artist && art.textContent !== sl.artist) art.textContent = sl.artist;
      const tag = el.querySelector('.ed-ktag');
      if (tag && sl.tag && tag.textContent !== sl.tag) tag.textContent = sl.tag;
      return;
    }
    if (sl.kind === 'ednum') {
      if (sl.text && el.textContent !== sl.text) el.textContent = sl.text;
      return;
    }
    if (sl.kind === 'edrule' || sl.kind === 'edbar' || sl.kind === 'codehline' || sl.kind === 'indentguide' || sl.kind === 'ring' || sl.kind === 'orbitring' || sl.kind === 'nextline') return;
    if (sl.fxTilt != null) el.style.setProperty('--fx-tilt', sl.fxTilt + 'deg');
    else el.style.removeProperty('--fx-tilt');
    el.style.setProperty('--wipe', (sl.wipe || 0.2) + 's');
    el.style.setProperty('--blur', (sl.blur || 0) + 'px');
    if (sl.chars) el.style.setProperty('--chars', sl.chars);
    if (sl.wpx) el.dataset.w = sl.wpx;
    el.classList.toggle('active', sl.role === 'active');
    el.classList.toggle('past', sl.role === 'past');
    el.classList.toggle('ghost', sl.role === 'ghost');
    el.classList.toggle('italic', !!sl.italic);
    el.classList.toggle('serif', !!sl.serif);
  }

  let snapUntil = 0;       // after a seek, words jump to their place instead of gliding from the old line
  let seekUntil = 0;       // just seeked: ignore the player's old position until it catches up
  let lastActiveKey = '';
  function render(slots) {
    const snap = performance.now() < snapUntil;
    const keep = new Set(slots.map(s => s.key));
    const activeSlot = slots.find(s => s.role === 'active');
    const activeKey = activeSlot ? activeSlot.key : '';
    if (style === 'INKBLOT' && activeKey && lastActiveKey && activeKey !== lastActiveKey) {
      const holdSpan = activeSlot && activeSlot.span != null ? activeSlot.span : 0.4;
      if (holdSpan >= 0.25) startGoo(unit * 0.07, Math.min(620, Math.max(260, holdSpan * 900)));
    }
    if (style === 'STAMP' && activeKey && lastActiveKey && activeKey !== lastActiveKey && !reduceMotion()) {
      stack.classList.remove('stamp-shake'); void stack.offsetWidth; stack.classList.add('stamp-shake');
    }
    lastActiveKey = activeKey;

    live.forEach((el, key) => {
      if (keep.has(key)) return;
      live.delete(key);
      if (snap) { moving.delete(el); el.remove(); return; }
      el.classList.add('leaving');
      const ms = animateTo(el, Object.assign(cssToNums(leaveState(el)), { o: 0 }), true);
      setTimeout(() => el.remove(), (ms || 0) + 40);
    });

    slots.forEach(sl => {
      let el = live.get(sl.key);
      // the same key can change kind (e.g. a "next line" preview word becoming a star or a code token):
      // elements are built per kind, so rebuild instead of reusing the wrong structure
      const kind = sl.kind || (sl.node ? 'node' : sl.tok ? 'tok' : 'w');
      // so does an emoji that was changed or switched off in Settings
      const emoji = sl.comment ? sl.text : (sl.icon || '');
      if (el && (el.dataset.kind !== kind || el.dataset.emoji !== emoji)) { el.remove(); live.delete(sl.key); el = null; }
      if (!el) {
        el = makeWord(sl);
        el.dataset.kind = kind;
        el.dataset.emoji = emoji;
        // start from the style's entry state (below / scaled / faded...), then glide in
        place(el, snap ? sl : Object.assign({}, sl, enterState(sl), { role: sl.role === 'active' ? 'ghost' : sl.role }), true);
        if (!snap) el.classList.toggle('ghost', sl.role === 'active' || sl.role === 'ghost');
        stack.appendChild(el);
        void el.offsetWidth;          // so the slab / colour change below still fades in
        live.set(sl.key, el);
      }
      place(el, sl, snap);
    });
  }

  function update(pos) {
    const splitStyle = style === 'MESSAGES' || style === 'SCROLL' || style === 'NOTES' || style === 'EDITORIAL';
    let loc = locate(pos);
    if (splitStyle) loc = resolveTimedLoc(loc);
    lastLoc = loc;
    if (pendingStyle && (loc.kind !== 'word' || loc.li !== pendingLine)) {
      const next = pendingStyle; pendingStyle = '';
      if (STYLE_CLASS[next] && next !== style) setStyle(next, false);
    }
    chorusSwitch(loc);
    if (cfg.shuffle === 'line' && loc.kind === 'word' && loc.li !== lastShuffleLine) {
      if (lastShuffleLine !== -1) pickShuffle();
      lastShuffleLine = loc.li;
    }
    const il = interludeWanted(loc);
    if (il !== ilOn) { ilOn = il; body.classList.toggle('interlude-on', il); }
    syncDeskIcon();
    const note = il && loc.kind === 'status' ? loc.text : '';
    if (ilNote && ilNote.textContent !== note) ilNote.textContent = note;
    const key = loc.kind === 'status' ? `status|${loc.text}` : loc.kind === 'word'
      ? `${loc.li}|${loc.wi}|${loc.prog > 0.55 ? 1 : 0}|${loc.prog > 0.4 ? 1 : 0}|${loc.lineEnded ? 1 : 0}`
      : loc.kind === 'gap' ? `gap|${loc.nextIdx}|${loc.until <= 1.4 ? 1 : 0}` : `none|${track && track.title}`;
    const full = key + '|' + style + '|' + unit + (il ? '|il' : '');
    if (full === layoutKey) return loc;
    layoutKey = full;
    const slots = layoutFor(loc);
    const remoldShown = style === 'REMOLD' ? renderRemold(loc) : (clearRemold(), false);
    body.classList.toggle('has-words', (slots.length > 0 || remoldShown) && loc.kind !== 'none');
    render(slots);
    return loc;
  }

  // ---------- Frame timing (reported to Python for diagnostics) ----------
  let perfLast = 0, perfStart = 0, perfFrames = 0, perfLong = 0, perfWorst = 0, perfOverflow = -1e9, perfCentreOff = 0;
  function perfSample() {
    const now = performance.now();
    if (perfLast) {
      const dt = now - perfLast;
      perfFrames++;
      if (dt > 25) perfLong++;
      if (dt > perfWorst) perfWorst = dt;
    } else perfStart = now;
    perfLast = now;
    // every 15th frame: how far does any settled, visible word stick out of the safe area?
    if (perfFrames % 15 === 0) {
      const { top, bottom, centre } = safeArea();
      const cy = stageH() / 2;
      if (remold.el && remold.txt.children.length && remold.letters.length) {
        // Remold draws loose letters: measure the settled word as a whole
        const rs = remold.letters.map(L => L.el.getBoundingClientRect());
        const settled = remold.letters.every(L => L.el.getAnimations().length === 0);
        const t = Math.min(...rs.map(r => r.top)), b = Math.max(...rs.map(r => r.bottom));
        perfOverflow = Math.max(perfOverflow, b - (cy + bottom), (cy + top) - t);
        if (settled) perfCentreOff = Math.max(perfCentreOff, Math.abs((t + b) / 2 - (cy + centre)));
      }
      stack.querySelectorAll('.w:not(.leaving)').forEach(el => {
        if (parseFloat(getComputedStyle(el).opacity) < 0.3) return;
        const r = el.getBoundingClientRect();
        perfOverflow = Math.max(perfOverflow, r.bottom - (cy + bottom), (cy + top) - r.top);
        if (el.classList.contains('active') && el.getAnimations().length === 0) {  // settled, not mid-glide
          perfCentreOff = Math.max(perfCentreOff, Math.abs((r.top + r.bottom) / 2 - (cy + centre)));
        }
      });
    }
    if (now - perfStart > 10000) {
      call('report_perf', { fps: Math.round(perfFrames / ((now - perfStart) / 1000)), long_frames: perfLong, worst_ms: Math.round(perfWorst), overflow_px: Math.round(perfOverflow), centre_off_px: Math.round(perfCentreOff), style, variety: variant ? `${variant.level} enter=${variant.enter} dir=${variant.dir} drift=${variant.drift} hue=${Math.round(variant.hue)}` : 'none', words: stack.querySelectorAll('.w').length });
      perfStart = now; perfFrames = 0; perfLong = 0; perfWorst = 0; perfOverflow = -1e9; perfCentreOff = 0;
    }
  }

  // ---------- Frame loop ----------
  // Draw every frame only while something can change; otherwise check 4x a second.
  // (A paused song with a still word on screen used ~13% of a core before this.)
  // How long until something needs drawing: 0 = next frame (at the capped rate), otherwise sleep.
  function nextWake(loc, pos, drifting) {
    if (cfg.hidden) return 400;
    if (moving.size || body.classList.contains('controls-revealed') || body.classList.contains('morphing') ||
      body.classList.contains('drop') || remold.el && remold.letters.some(L => L.el.getAnimations().length)) return 0;
    if (fx.animating || ilAnimating) return 0;       // an animated background / the reactive icon redraw every frame
    if (!playing && !standalone) return 250;
    if (drifting || lastBeatVar > 0 || (beat.period && cfg.auto_mood && cfg.auto_mood !== 'off' && beat.conf >= 0.2 && !reduceMotion())) return 0;
    if (loc && loc.kind === 'word' && (style === 'LINE' || style === 'SCROLL' || style === 'NOTES' || style === 'MESSAGES' || style === 'EDITORIAL' || style === 'CODE' || style === 'CODE_VISUAL')) return 0;   // wipe / typing
    // nothing animating: sleep until the next word (or the next point where the layout changes)
    if (loc && loc.kind === 'word') {
      const w = loc.words, i = loc.wi;
      const start = w[i].start_time, next = i + 1 < w.length ? w[i + 1].start_time : (w[i].end_time || start + 0.6);
      const span = Math.max(0.05, next - start);
      const marks = [start + span * 0.4, start + span * 0.55, next].filter(t => t > pos);
      if (marks.length) return Math.max(0, Math.min(250, (Math.min(...marks) - pos) * 1000 - 8));
    }
    return 120;
  }
  // An error in one frame must never stop the animation for good: log it (rarely) and carry on.
  let lastErrorAt = 0;
  function reportError(msg) {
    const now = performance.now();
    if (now - lastErrorAt < 5000) return;
    lastErrorAt = now;
    call('report_error', 'lyrics: ' + msg);
  }
  addEventListener('error', e => reportError(e.message));
  addEventListener('unhandledrejection', e => reportError(String(e.reason)));
  function tick() {
    let wake = 0;
    try {
      wake = frame();
    } catch (e) {
      reportError((e && e.stack) || String(e));
      wake = 100;
    } finally {
      const fps = targetFps();
      if (wake > 0) setTimeout(() => requestAnimationFrame(tick), wake);
      else if (fps >= 120) requestAnimationFrame(tick);
      else setTimeout(() => requestAnimationFrame(tick), Math.max(0, 1000 / fps - 4));
    }
  }
  function frame() {
    let pos = basePos + (playing ? (performance.now() - baseTime) / 1000 : 0) + offsetMs / 1000;
    if (standalone && duration && pos > duration) { basePos = 0; baseTime = performance.now(); pos = 0; }
    if (duration > 0) pos = Math.min(pos, duration);
    // never tick backwards on tiny corrections (that is what makes words flicker)
    if (playing && pos < lastPos && lastPos - pos < 0.6) pos = lastPos;
    lastPos = pos;
    if (duration > 0 && !seeking) paintBars(pos);
    const now = performance.now();
    fxFrame(now);                                  // also clears the effect when this view has no album background
    let loc = null, drifting = false;
    if (mode === 'MINIPLAYER') {
      loc = locate(pos);
      miniFrame(loc, pos);
      const il = interludeWanted(loc);
      if (il !== ilOn) { ilOn = il; body.classList.toggle('interlude-on', il); layoutKey = ''; }
      syncDeskIcon();
      ilFrame(now);
    } else if (!cfg.hidden) {
      loc = update(pos);
      stepMotion(now);
      beatFrame(now);
      drifting = (playing || standalone) && driftFrame(now);
      progressFrame(loc);
      sublineFrame(loc);
      ilFrame(now);
    }
    if (cfg.debug) perfSample();
    const wake = mode === 'MINIPLAYER' ? (playing || standalone ? 66 : 250) : nextWake(loc, pos, drifting);
    body.classList.toggle('idle', wake > 0 && !playing);
    return wake;
  }

  // Line's wipe and Code's typing follow the song's position (instead of CSS animations)
  function progressFrame(loc) {
    if (!loc || loc.kind !== 'word') return;
    const el = live.get(loc.li + ':' + loc.wi);
    if (!el) return;
    if (style === 'LINE' || style === 'SCROLL') el.style.setProperty('--wp', loc.prog.toFixed(3));
    else if (style === 'NOTES') {
      const n = Math.max(1, parseInt(el.style.getPropertyValue('--chars')) || 1);
      const tp = Math.ceil(loc.prog * n) / n;
      el.style.setProperty('--tp', tp.toFixed(3));
    } else if (style === 'CODE' || style === 'CODE_VISUAL') {
      const n = Math.max(1, parseInt(el.style.getPropertyValue('--chars')) || 1);
      const tp = Math.ceil(loc.prog * n) / n;
      el.style.setProperty('--tp', tp.toFixed(3));
      const caret = live.get('caret');                          // the cursor sits after the last typed character
      if (caret) {
        const sc = parseFloat(el.style.getPropertyValue('--s')) || 1;
        caret.style.setProperty('--cadj', ((1 - tp) * n * monoAdvance() * unit * sc).toFixed(2) + 'px');
      }
    }
  }

  // ---------- Screensaver: any real input ends it ----------
  let ssStart = null;
  addEventListener('mousemove', e => {
    if (!cfg.screensaver) return;
    if (!ssStart) { ssStart = [e.screenX, e.screenY]; return; }
    if (Math.hypot(e.screenX - ssStart[0], e.screenY - ssStart[1]) > 12) call('exit_screensaver');
  });
  ['keydown', 'mousedown', 'wheel', 'touchstart'].forEach(ev => addEventListener(ev, () => { if (cfg.screensaver) call('exit_screensaver'); }));

  // ---------- Controls ----------
  segs.forEach(b => b.addEventListener('click', () => setStyle(b.dataset.style)));
  btnPin.addEventListener('click', () => setPin(!alwaysOnTop));
  btnMode.addEventListener('click', () => setMode(MODES[(MODES.indexOf(mode) + 1) % MODES.length]));
  btnDemo.addEventListener('click', () => { setDemo(!demoMode); call('toggle_mock_mode', demoMode); });

  // ---------- Romanization & translation subline ----------
  let lastSubKey = '';
  function sublineFrame(loc) {
    if (!sublineEl || !sublineRomEl || !sublineTrEl) return;
    const line = loc && loc.kind === 'word' && lyrics && lyrics.lines ? lyrics.lines[loc.li] : null;
    const rom = (cfg.show_romanization && line && line.romanized) ? line.romanized : '';
    const tr = (cfg.show_translation && line && line.translation) ? line.translation : '';
    const key = rom + '\n' + tr;
    if (key === lastSubKey) return;
    lastSubKey = key;
    if (!rom && !tr) {
      sublineEl.hidden = true;
      sublineRomEl.textContent = '';
      sublineTrEl.textContent = '';
      return;
    }
    sublineRomEl.textContent = rom;
    sublineRomEl.hidden = !rom;
    sublineTrEl.textContent = tr;
    sublineTrEl.hidden = !tr;
    sublineEl.hidden = false;
    sublineEl.classList.remove('in'); void sublineEl.offsetWidth; sublineEl.classList.add('in');
  }

  // ---------- Miniplayer: the current line, filling in as it is sung ----------
  let miniLine = -2, miniShown = '';
  function miniFrame(loc, pos) {
    if (!miniLyricText) return;
    let text = '', idx = -1, prog = 0;
    if (loc && loc.kind === 'word') {
      const line = lyrics.lines[loc.li];
      text = caps((line && line.text) || loc.words.map(w => w.text).join(' '));
      idx = loc.li;
      const start = loc.words[0].start_time;
      const end = Math.max(loc.words[loc.words.length - 1].end_time || 0, start + 0.5);
      prog = Math.max(0, Math.min(1, (pos - start) / (end - start)));
    } else if (loc && loc.kind === 'gap') { text = '\u266a'; idx = -1; }
    else if (loc && loc.kind === 'status') { text = loc.text; idx = -3; }
    if (idx !== miniLine || text !== miniShown) {
      miniLine = idx; miniShown = text;
      miniLyricText.textContent = text;
      miniLyricText.classList.remove('in'); void miniLyricText.offsetWidth; miniLyricText.classList.add('in');
    }
    miniLyricText.style.setProperty('--lp', idx >= 0 ? prog.toFixed(3) : '1');
  }

  // ---------- Seek bars: click, drag or arrow keys ----------
  let seeking = false;
  let lastBarKey = '';
  const fmtClock = s => { const m = Math.floor(s / 60), sec = Math.floor(s % 60); return `${m}:${sec < 10 ? '0' : ''}${sec}`; };
  function paintBars(sec) {
    if (!duration) return;
    const pct = Math.max(0, Math.min(100, (sec / duration) * 100)) + '%';
    const cur = fmtClock(Math.max(0, sec)), tot = fmtClock(duration);
    const key = pct + '|' + cur + '|' + tot + '|' + seekTracks.length;
    if (key === lastBarKey) return;
    lastBarKey = key;
    if (deskIconEl) deskIconEl.style.setProperty('--di-prog', pct);
    for (const t of seekTracks) {
      if (t.fill) t.fill.style.width = pct;
      if (t.thumb) t.thumb.style.setProperty('--pct', pct);
      if (t.cur) t.cur.textContent = cur;
      if (t.tot) t.tot.textContent = tot;
      t.el.setAttribute('aria-valuemax', Math.round(duration));
      t.el.setAttribute('aria-valuenow', Math.round(sec));
    }
  }
  function commitSeek(sec) {
    if (!duration) return;
    basePos = Math.max(0, Math.min(duration, sec));
    baseTime = performance.now();
    lastPos = 0;
    snapUntil = performance.now() + 500;
    seekUntil = performance.now() + 1500;
    paintBars(basePos);
    call('seek', basePos);
  }
  for (const t of seekTracks) {
    const el = t.el;
    const timeAt = x => {
      const r = el.getBoundingClientRect();
      if (!r.width || !duration) return 0;
      return Math.max(0, Math.min(1, (x - r.left) / r.width)) * duration;
    };
    let pid = null;
    el.addEventListener('pointerdown', e => {
      if (!duration || e.button !== 0) return;
      pid = e.pointerId;
      seeking = true;
      el.classList.add('dragging');
      try { el.setPointerCapture(e.pointerId); } catch (_) { }
      paintBars(timeAt(e.clientX));
      e.preventDefault();
      e.stopPropagation();
    });
    el.addEventListener('pointermove', e => {
      if (!seeking || e.pointerId !== pid) return;
      paintBars(timeAt(e.clientX));
    });
    const finish = (e, commit) => {
      if (!seeking || e.pointerId !== pid) return;
      seeking = false; pid = null;
      el.classList.remove('dragging');
      try { el.releasePointerCapture(e.pointerId); } catch (_) { }
      if (commit) commitSeek(timeAt(e.clientX));
      else lastBarKey = '';
    };
    el.addEventListener('pointerup', e => finish(e, true));
    el.addEventListener('pointercancel', e => finish(e, false));
    el.addEventListener('lostpointercapture', e => { if (seeking && e.pointerId === pid) finish(e, true); });
    el.addEventListener('keydown', e => {
      if (!duration) return;
      const step = e.shiftKey ? 15 : 5;
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault(); e.stopPropagation();
        commitSeek(basePos + (playing ? (performance.now() - baseTime) / 1000 : 0) + (e.key === 'ArrowRight' ? step : -step));
      } else if (e.key === 'Home' || e.key === 'End') {
        e.preventDefault(); e.stopPropagation();
        commitSeek(e.key === 'Home' ? 0 : duration);
      }
    });
  }

  // ---------- Frameless window: resize from the edges ----------
  // pywebview's frameless windows have no OS border to grab, so the page provides eight
  // invisible edges. They resize the real window through Python.
  const rzLayer = document.getElementById('rzLayer');
  const RESIZE_MIN = { mini: [280, 140], float: [360, 260], widget: [220, 90] };
  let rzDrag = null, rzQueued = null, rzFrame = 0;
  function flushResize() {
    rzFrame = 0;
    const want = rzQueued;
    rzQueued = null;
    if (!want) return;
    call(forcedWidget ? 'resize_widget' : forcedMini ? 'resize_miniplayer' : 'resize_window', want.w, want.h, want.anchor);
  }
  if (rzLayer) {
    for (const zone of rzLayer.querySelectorAll('.rz')) {
      const edge = zone.dataset.rz;
      zone.addEventListener('pointerdown', e => {
        const mini = body.classList.contains('mode-mini');
        const widget = body.classList.contains('mode-widget');
        if (widget && body.classList.contains('widget-locked')) return;
        if (!(mini || widget || body.classList.contains('mode-floating')) || e.button !== 0) return;
        const [minW, minH] = RESIZE_MIN[widget ? 'widget' : mini ? 'mini' : 'float'];
        rzDrag = { edge, minW, minH, sx: e.screenX, sy: e.screenY, w: innerWidth, h: innerHeight, pid: e.pointerId };
        body.classList.add('resizing');
        const cursor = /^(n|s)$/.test(edge) ? 'ns-resize' : /^(e|w)$/.test(edge) ? 'ew-resize'
          : /^(nw|se)$/.test(edge) ? 'nwse-resize' : 'nesw-resize';
        body.style.cursor = cursor;
        try { zone.setPointerCapture(e.pointerId); } catch (_) { }
        e.preventDefault();
        e.stopPropagation();
      });
      zone.addEventListener('pointermove', e => {
        if (!rzDrag || e.pointerId !== rzDrag.pid) return;
        if (!(e.buttons & 1)) { end(e); return; }
        const dx = e.screenX - rzDrag.sx;
        const dy = e.screenY - rzDrag.sy;
        const hasW = edge.includes('w'), hasE = edge.includes('e');
        const hasN = edge.includes('n'), hasS = edge.includes('s');
        const w = Math.round(Math.max(rzDrag.minW, rzDrag.w + (hasE ? dx : hasW ? -dx : 0)));
        const h = Math.round(Math.max(rzDrag.minH, rzDrag.h + (hasS ? dy : hasN ? -dy : 0)));
        // the side opposite the one being dragged is the corner that stays put
        rzQueued = { w, h, anchor: (hasW ? 'e' : 'w') + (hasN ? 's' : 'n') };
        if (!rzFrame) rzFrame = requestAnimationFrame(flushResize);
      });
      const end = e => {
        if (!rzDrag || e.pointerId !== rzDrag.pid) return;
        rzDrag = null;
        body.classList.remove('resizing');
        body.style.removeProperty('cursor');
        try { zone.releasePointerCapture(e.pointerId); } catch (_) { }
      };
      zone.addEventListener('pointerup', end);
      zone.addEventListener('pointercancel', end);
      zone.addEventListener('lostpointercapture', end);
    }
  }

  // The window is frameless with "easy drag": pressing anywhere starts moving the whole window.
  // Controls must keep their own presses, or dragging a seek bar would drag the window instead.
  const canDragWindow = () => forcedMini || forcedWidget || forcedIcon
    || body.classList.contains('mode-mini') || body.classList.contains('mode-floating');
  const NO_WINDOW_DRAG = '.nb-track, .now-bar button, .now-bar select, .now-bar label, .mini button, .rz, .wg-bar, .desk-icon button, .desk-icon .nb-track, .mode-dock button, .art-mode-bar button, .wall-mode-dock button';
  ['mousedown', 'touchstart'].forEach(type => addEventListener(type, e => {
    if (e.target && e.target.closest && e.target.closest(NO_WINDOW_DRAG)) e.stopImmediatePropagation();
    // in-DOM music icon handles its own drag without moving the floating lyrics window
    else if (!forcedIcon && e.target && e.target.closest && e.target.closest('.desk-icon')) e.stopImmediatePropagation();
    // a locked widget cannot be dragged anywhere
    else if (forcedWidget && body.classList.contains('widget-locked')) e.stopImmediatePropagation();
    else if (!canDragWindow() && !cfg.screensaver) e.stopImmediatePropagation();
  }, { capture: true }));

  // lyrics widget buttons (they only exist in the widget window's chrome)
  if (forcedWidget) {
    const step = d => {
      const next = Math.max(0.4, Math.min(1.8, +(styleScale() + d).toFixed(2)));
      const map = Object.assign({}, cfg.style_scales || {}, { [style]: next });
      cfg.style_scales = map;
      computeUnit();
      call('set_setting', 'style_scales', map);
    };
    const on = (id, fn) => { const el = document.getElementById(id); if (el) el.addEventListener('click', fn); };
    on('wgSmaller', () => step(-0.1));
    on('wgBigger', () => step(0.1));
    on('wgLock', () => call('set_setting', 'widget_locked', !cfg.widget_locked));
    on('wgSettings', () => call('open_settings'));
    on('wgClose', () => { body.style.visibility = 'hidden'; call('close_widget'); });
  }

  // mode switcher buttons (in now-bar, miniplayer, widget, cover-art hover, and wallpaper corner)
  document.querySelectorAll('[data-mode-pick]').forEach(b => {
    b.addEventListener('click', () => {
      const target = b.dataset.modePick;
      if (!target || target === mode) return;
      if (forcedMini || forcedWidget || forcedIcon) {
        if (forcedMini || forcedWidget) body.style.visibility = 'hidden';
        call('set_display_mode', target);
      } else {
        setMode(target, true);
      }
    });
  });

  // miniplayer buttons
  const miniPinBtn = document.getElementById('miniPin');
  if (miniPinBtn) miniPinBtn.addEventListener('click', () => setPin(!alwaysOnTop));
  const miniSettingsBtn = document.getElementById('miniSettings');
  if (miniSettingsBtn) miniSettingsBtn.addEventListener('click', () => call('open_settings'));
  const miniExpandBtn = document.getElementById('miniExpand');
  if (miniExpandBtn) miniExpandBtn.addEventListener('click', () => setMode(modeBeforeMini === 'MINIPLAYER' ? 'FULLSCREEN_AMBIENT' : modeBeforeMini));
  const miniCloseBtn = document.getElementById('miniClose');
  if (miniCloseBtn && forcedMini) {
    miniCloseBtn.hidden = false;
    miniCloseBtn.addEventListener('click', () => {
      document.body.style.visibility = 'hidden';       // no flash while the window closes
      call('close_miniplayer');
    });
  }

  // ---------- Lyric size: [ and ] or Ctrl + mouse wheel ----------
  let sizeWanted = 0, sizeAt = 0, toastTimer = 0;
  function showToast(text) {
    let el = document.getElementById('toast');
    if (!el) { el = document.createElement('div'); el.id = 'toast'; el.setAttribute('role', 'status'); body.appendChild(el); }
    el.textContent = text;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 1200);
  }
  function nudgeSize(d) {
    // quick presses build on the last value asked for, before Python has sent it back
    const from = performance.now() - sizeAt < 800 ? sizeWanted : styleScale();
    sizeWanted = Math.max(0.4, Math.min(1.8, +(from + d).toFixed(2)));
    sizeAt = performance.now();
    const map = Object.assign({}, cfg.style_scales || {}, { [style]: sizeWanted });
    cfg.style_scales = map;
    computeUnit();
    call('set_setting', 'style_scales', map);
    showToast(`Style size ${Math.round(sizeWanted * 100)}%`);
  }
  addEventListener('wheel', e => {
    if (!e.ctrlKey || mode === 'MINIPLAYER' || !e.deltaY) return;
    e.preventDefault();                               // size the lyrics, don't zoom the page
    nudgeSize(e.deltaY < 0 ? 0.05 : -0.05);
  }, { passive: false });

  addEventListener('keydown', e => {
    const k = e.key;
    // leave Ctrl / Alt / Cmd combinations (the global hotkeys) and keys typed into a control alone
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
    if (k === '[' || k === ']') nudgeSize(k === ']' ? 0.05 : -0.05);
    else if (k === ',') document.getElementById('btnSettings').click();
    else if (k === 'a' || k === 'A') { setLayout('art', true); call('set_setting', 'fullscreen_layout', 'art'); }
    else if (k === '1') setStyle('SHIP');
    else if (k === '2') setStyle('FISHEYE');
    else if (k === '3') setStyle('FISHEYE_VISUAL');
    else if (k === '4') setStyle('VISUAL');
    else if (k === '5') setStyle('POP');
    else if (k === '6') setStyle('STAMP');
    else if (k === '7') setStyle('LINE');
    else if (k === '8') setStyle('ORBIT');
    else if (k === '9') setStyle('INKBLOT');
    else if (k === '0') setStyle('SQUEEZE');
    else if (k === '-') setStyle('REMOLD');
    else if (k === 'b' || k === 'B') setStyle('BASE');
    else if (k === 'F11' || k === 'Tab') { e.preventDefault(); btnMode.click(); }
    else if (k === 't' || k === 'T') btnPin.click();
    else if (k === 'l' || k === 'L') cycleLayout();
    else if (k === 'm' || k === 'M') setMode(mode === 'MINIPLAYER' ? (modeBeforeMini === 'MINIPLAYER' ? 'FULLSCREEN_AMBIENT' : modeBeforeMini) : 'MINIPLAYER');
    else if (k === 'd' || k === 'D') btnDemo.click();
    else if (e.code === 'Space') {
      e.preventDefault();
      basePos += playing ? (performance.now() - baseTime) / 1000 : 0;
      baseTime = performance.now();
      playing = !playing;
      call('toggle_playback');
    }
    else if (k === 'ArrowRight' || k === 'n' || k === 'N') call('next_track');
    else if (k === 'ArrowLeft' || k === 'p' || k === 'P') call('prev_track');
  });

  // ---------- Standalone browser preview (no Python backend) ----------
  // (preview lyrics live in util.js)
  // ---------- Miniplayer volume (system output volume) ----------
  const volWrap = document.getElementById('miniVolWrap');
  const volSlider = document.getElementById('miniVol');
  const volMute = document.getElementById('miniMute');
  if (volWrap && volSlider && volMute) {
    let volDragging = false, volBeforeMute = 40, volSentAt = 0, volTimer = 0, volPending = null;
    const paintVol = v => {
      volSlider.value = v;
      volSlider.style.setProperty('--v', v + '%');
      volWrap.dataset.level = v === 0 ? '0' : v < 35 ? '1' : v < 70 ? '2' : '3';
    };
    const pushVol = () => { volTimer = 0; if (volPending !== null) { volSentAt = performance.now(); call('set_volume', volPending); volPending = null; } };
    const sendVol = v => {                              // at most ~15 updates a second while dragging
      paintVol(v); volPending = v;
      if (performance.now() - volSentAt > 65) pushVol();
      else if (!volTimer) volTimer = setTimeout(pushVol, 70);
    };
    const loadVol = async () => {
      const a = api();
      if (!a || !a.get_volume || volDragging) return;
      try {
        const v = await a.get_volume();
        if (typeof v === 'number' && v >= 0) { volWrap.hidden = false; paintVol(Math.round(v)); }
        else volWrap.hidden = true;                     // this system's volume can't be read: no slider
      } catch (_) { /* try again on the next tick */ }
    };
    volSlider.addEventListener('input', () => sendVol(+volSlider.value));
    volSlider.addEventListener('pointerdown', e => { volDragging = true; e.stopPropagation(); });
    volWrap.addEventListener('mousedown', e => e.stopPropagation());   // dragging the slider must not drag the window
    addEventListener('pointerup', () => { if (volDragging) { volDragging = false; pushVol(); } });
    volMute.addEventListener('click', () => {
      const cur = +volSlider.value;
      if (cur > 0) { volBeforeMute = cur; sendVol(0); } else sendVol(volBeforeMute || 40);
    });
    // follows the volume keys and other apps while the miniplayer is on screen
    let volPoll = 0;
    const startVolPolling = () => {
      if (volPoll || !bridgeUp()) return;
      loadVol();
      volPoll = setInterval(() => { if (body.classList.contains('mode-mini')) loadVol(); }, 2500);
    };
    addEventListener('pywebviewready', startVolPolling);
    const volWait = setInterval(() => { if (bridgeUp()) { clearInterval(volWait); startVolPolling(); } }, 400);
    setTimeout(() => clearInterval(volWait), 60000);
  }

  if (forcedMini) setMode('MINIPLAYER', false);      // the overlay is usable before the first sync arrives
  if (forcedWidget) setMode('DESKTOP_WIDGET', false);
  setStyle('SHIP', false);
  computeUnit();
  requestAnimationFrame(tick);

  setTimeout(() => {
    if (api()) return;
    standalone = true;
    const prev = buildPreviewLyrics();
    applyTrack({ title: 'Preview', artist: 'Lyrify', duration: prev.duration, position: 0, status: 'PLAYING' });
    lyrics = { lines: prev.lines };
    layoutKey = '';
  }, 500);
})();