# AGENTS.md — LyricFlow

Guidance for any AI agent (or human) working in this repo. Read fully before changing code.

## 1. What we're building

A Windows desktop app: live, **word-by-word synced lyrics** for whatever is playing in Spotify / Apple Music / YouTube Music / browser. Original code, not a fork. We borrow the *architecture and ideas*, not the source.

## 2. Reference analysis (lyrify, ~8.2k LOC)

**Stack:** Python 3.12, `pywebview` (WebView2 window), `winsdk` (Windows media session), `syncedlyrics`, `pystray`, `numpy` + `PyAudioWPatch` (beat detection), Pillow. UI is plain HTML/CSS/JS. Packaged with PyInstaller + Inno Setup.

**Data flow:**
1. `media/gsmtc_provider.py` polls Windows GSMTC → `TrackInfo` (title, artist, album, duration, position, status, thumbnail). Position is extrapolated between polls.
2. `lyrics/service.py` fetches synced LRC: LRCLIB exact `/api/get` → checked `/api/search` → fallback providers (Musixmatch/NetEase/…); disk cache keyed by normalized `artist - title`; "not found" remembered for 3 days; offline-safe.
3. `core/parser.py` parses LRC (line tags, enhanced `<mm:ss.xx>` word tags, plain text) → `LyricsDocument` → `LyricLine` → `LyricWord`.
4. `core/interpolator.py` estimates per-word timing for line-only LRC: syllable heuristic, learns the song's seconds-per-syllable pace, leaves a pause at line end.
5. `core/app.py` (`AppCoordinator`) runs the poll loop, owns settings, windows, hotkeys, tray; `core/bridge.py` exposes a snapshot to JS via `window.pywebview.api` (JS pulls, Python never blocks on JS).
6. `ui/app.js` keeps one persistent element per visible word, computes a layout per style, and lets CSS transitions animate slots. 16 styles. Position is extrapolated client-side from `basePos + (now - baseTime)` plus per-song offset.
7. Extras: tap-to-sync editor (`lyrics/tapsync.py`), palette from album art, mood/genre/beat → look, pin window behind desktop icons (`core/desktop.py`, WorkerW trick), fullscreen/player/album views, screensaver (`.scr`), autostart, update check, single-instance mutex, global hotkeys.

**Privacy model worth keeping:** no accounts, no telemetry; only LRCLIB / MusicBrainz / iTunes art calls, all documented.

## 3. Our scope

**MVP (build first)**
- `MediaProvider` interface + `GSMTCProvider` (Windows) + `MockProvider` (runs anywhere, original demo songs).
- LRC parser + syllable interpolator (own implementation).
- Lyrics service: LRCLIB get/search, disk cache, offline handling, negative cache.
- Local HTTP/bridge → HTML UI with word-by-word highlight, smooth scroll, progress, play/pause/next/prev, per-song offset.
- 4 starter styles (Focus, Stack, Karaoke, Pop), settings (style, font scale, colours, offset), JSON settings store.
- Tray icon, global hotkeys, single instance.
- pytest suite for parser, interpolator, service (mocked HTTP), provider mock, settings.

**Later**
Tap-to-sync editor, album-art palette, beat/mood, desktop-pinned wallpaper mode, more styles, screensaver, installer.

## 4. Layout

```
lyricflow/
  AGENTS.md  README.md  requirements.txt  requirements-dev.txt
  run_lyricflow.py
  src/
    core/      app.py bridge.py config.py parser.py interpolator.py
    media/     base.py gsmtc_provider.py mock_provider.py
    lyrics/    service.py cache.py demo_lyrics.py
    models/    track.py lyrics.py settings.py
    ui/        index.html style.css app.js
  tests/
```

## 5. Rules

- **Original code only.** Do not copy lyrify source. Same ideas, our implementation.
- **No copyrighted lyrics** in repo, tests, or demos. Demo songs must be original.
- **Windows-only code stays isolated** (`gsmtc_provider.py`, tray, hotkeys, desktop pinning) behind try/except imports so everything else imports and tests off Windows. macOS support is in development: don't build, test or ship it yet.
- **No telemetry, no accounts.** Every network call is listed in README's Privacy section.
- **Never block the UI thread.** Python pushes snapshots; JS pulls.
- Keep it light: poll ≤ 4 Hz, animate with CSS transitions, no per-frame Python.
- Type hints, small modules, dataclasses for models.
- Tests must pass (`python -m pytest -q`) before a checkpoint.

## 6. Workflow for the agent

1. Work in stages (see §3 MVP order): models → parser/interpolator → lyrics service → providers → bridge/app → UI → tray/hotkeys → tests → README.
2. After each stage: run tests, then refresh the zip at `/home/claude/lyricflow.zip` and send it.
3. Terse status updates; deliver files directly.


