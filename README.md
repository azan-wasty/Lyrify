<div align="center">

# Lyrify

**Live, word-by-word lyrics for whatever you're playing, right on your Windows or Mac desktop.**

Each word lights up the moment it's sung. On Windows it works with Spotify, Apple Music, YouTube Music, Tidal and your browser; on a Mac, with Spotify and the Music app. Free, open source, no account.

[![Download for Windows](https://img.shields.io/badge/Download-Windows%2010%20%2F%2011-1DB954?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/azan-wasty/Lyrify/releases/latest)
[![Download for macOS](https://img.shields.io/badge/Download-macOS-1DB954?style=for-the-badge&logo=apple&logoColor=white)](https://github.com/azan-wasty/Lyrify/releases/latest)

[![Tests](https://github.com/azan-wasty/Lyrify/actions/workflows/ci.yml/badge.svg)](https://github.com/azan-wasty/Lyrify/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

<img src="docs/media/hero.gif" alt="Lyrify lighting up lyrics word by word" width="720">

<sub>Shown with the built-in demo songs.</sub>

</div>

---

## What it does

- **Lyrics on your desktop.** Lyrify lives behind your desktop icons, like a live wallpaper. When music plays, the words appear; when it stops, your desktop looks normal again. No windows to manage; it sits in the tray (the menu bar on a Mac).
- **Word by word, in time.** It uses real word timing where available and estimates the rest from each song's singing pace. If a song is off, tap along once to sync it perfectly, and it remembers.
- **16 styles + Artist Themes.** Ship, Fisheye, Fisheye Visual, Visual, Pop, Stamp, Line, Orbit, Inkblot, Squeeze, Remold, Constellation, Branches, Web, Code and Code Visual — plus bespoke artist-reactive lyric animations (Arctic Monkeys, The Neighbourhood, The Weeknd, Frank Ocean, Billie Eilish, Tame Impala, Daft Punk, Kendrick Lamar, Radiohead, and more).
- **Mood that follows the music.** It listens to the beat (on your PC only) and reads the song's speed and genre, then picks a look: Neon for rap and EDM, Bright for pop, Heavy for rock, Smooth for R&B, Soft for ballads. Words pulse on the beat.
- **Never the same twice.** Variety gives every song its own style, colour shift, tilt and motion, and Lively gives the chorus a look of its own.
- **Miniplayer.** A small always-on-top window with the cover, controls, a seekable song bar and the line being sung. Pick it under Settings › Mode, in the tray menu, or press <kbd>M</kbd>. Drag its edges to resize it; the size and spot are remembered. Turn on **Miniplayer over everything** (Settings › Display, or the tray) to keep it floating above the desktop, fullscreen lyrics and your other apps while another mode is showing.
- **Fullscreen views.** Lyrics, a now-playing card, or the album cover filling the screen with the lyrics on top. Real play, pause and skip controls for your music app.
- **Gets out of the way.** The lyrics fade out 10 seconds after you pause or close your music app (adjustable), and come back when you press play.
- **Light enough to leave on.** About 3% of one CPU core when music is paused. It steps aside during games and fullscreen video, and has a frame-rate setting for laptops.
- **Works offline** for songs you've played before, because lyrics are saved as you listen.

<table>
<tr>
<td><img src="docs/media/player.png" alt="Fullscreen player view"><br><sub><b>Player</b>: now-playing card with controls</sub></td>
<td><img src="docs/media/album-art.png" alt="Album art view"><br><sub><b>Album art</b>: the cover fills the screen</sub></td>
</tr>
<tr>
<td><img src="docs/media/constellation.png" alt="Constellation style"><br><sub><b>Constellation</b>: words become stars</sub></td>
<td><img src="docs/media/code.png" alt="Code Visual style"><br><sub><b>Code Visual</b>: the line types itself out</sub></td>
</tr>
</table>

## Download & Install

### Option 1: Standalone Windows App (Recommended)
1. Download directly from the [**Lyrify Releases**](https://github.com/azan-wasty/Lyrify/releases/latest) page:
   - [**`Lyrify.exe`**](https://github.com/azan-wasty/Lyrify/releases/latest/download/Lyrify.exe) — portable single-file app with embedded icon (just double-click to run).
   - **`Lyrify-Setup-1.0.2.exe`** — guided Windows installer (per-user, no admin rights needed, optional Start with Windows & Screensaver).
2. Play a song in Spotify, Apple Music, YouTube Music, or your browser.

> **"Windows protected your PC"?** Lyrify isn't code-signed yet, so Windows SmartScreen may show a warning on new downloads. Click **More info** › **Run anyway**.

### Option 2: macOS app
1. Download **`Lyrify-<version>-macOS.dmg`** from the [**Releases**](https://github.com/azan-wasty/Lyrify/releases/latest) page, open it and drag **Lyrify** into Applications. The release is built for Apple silicon; on an Intel Mac, run from source (below).
2. Open Lyrify. It lives in the menu bar and has no Dock icon.
3. Play a song in **Spotify** or the **Music** app. The first time, macOS asks whether Lyrify may control them; choose **OK** (System Settings › Privacy & Security › Automation if you need to change it later). Lyrify only reads the current song and sends play, pause and skip.

> **"Lyrify can't be opened because Apple cannot check it"?** Lyrify isn't notarized yet. Right-click the app, choose **Open**, then **Open** again. Or run `xattr -dr com.apple.quarantine /Applications/Lyrify.app` once.

What's different on a Mac: only Spotify and Music are followed (not browsers), the beat-reactive mood uses the song's tempo and genre tags instead of listening to the audio, shortcuts use <kbd>⌘</kbd><kbd>⌥</kbd> instead of <kbd>Ctrl</kbd><kbd>Alt</kbd>, and there's no screensaver.

### Option 3: Run or Bundle from Source
Requirements: **Windows 10 or 11** with **Microsoft Edge WebView2 Runtime** (built into Windows 11) and **Python 3.11+**.

```powershell
git clone https://github.com/azan-wasty/Lyrify.git
cd Lyrify
pip install -r requirements.txt
python run_lyrify.py            # live mode (Spotify / Apple Music / browser)
python run_lyrify.py --demo     # offline demo mode with built-in original songs
```

To bundle your own **`dist\Lyrify.exe`** and **`dist\Lyrify.scr`**:
```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

On **macOS** (12 or later, Python 3.11+):
```bash
git clone https://github.com/azan-wasty/Lyrify.git
cd Lyrify
python3 -m pip install -r requirements-mac.txt
python3 run_lyrify.py --demo     # offline demo songs
python3 run_lyrify.py            # Spotify / Music
bash build_mac.sh                # dist/Lyrify.app and dist/Lyrify-<version>-macOS.dmg
```

## Using it

Click the **tray icon** (by the clock) for Settings: style, mood, colours, fonts, position, monitor, background, frame rate and more.

| Shortcut (works anywhere) | |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>L</kbd> | Show / hide the lyrics |
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>S</kbd> | Next style |
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>←</kbd> / <kbd>→</kbd> | Words earlier / later for this song (remembered) |
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd> | Open settings |

On a Mac the same shortcuts use <kbd>⌘</kbd>+<kbd>⌥</kbd> (Command + Option).

In fullscreen, the floating window or the miniplayer: <kbd>Space</kbd> play/pause, <kbd>←</kbd>/<kbd>→</kbd> previous/next, <kbd>L</kbd> switch view, <kbd>M</kbd> miniplayer on/off, <kbd>F11</kbd> change mode, <kbd>1</kbd>–<kbd>9</kbd> styles. Click or drag the song bar to jump to a point in the song (<kbd>←</kbd>/<kbd>→</kbd> on the focused bar skip 5 s).

**Lyrics wrong or out of sync?** Settings › This song lets you pick another version, paste your own, or open tap-to-sync: press <kbd>Space</kbd> on every word as it's sung.

**Screensaver:** tick it in the installer, or right-click `Lyrify.scr` › Install.

## Privacy

No accounts, no ads, no telemetry. What Lyrify does:

| What | Why | What's sent |
|---|---|---|
| Reads the media session Windows shares (on a Mac, asks Spotify or Music through AppleScript) | to know the song and its position | nothing |
| Listens to the audio that's playing (Windows only) | beat and tempo for the mood looks | nothing (analysed in memory, never saved) |
| [LRCLIB](https://lrclib.net) | synced lyrics | song title and artist |
| [MusicBrainz](https://musicbrainz.org) | genre tags for the mood | artist |
| Apple iTunes search | sharp album covers (can be turned off) | song title and artist |
| GitHub | update check and installer download (only if you turn it on or tap Check / Install) | nothing personal |

Everything else stays on your computer: in `%APPDATA%\Lyrify` and `%USERPROFILE%\.lyrify` on Windows, and in `~/Library/Application Support/Lyrify` and `~/.lyrify` on a Mac.

## FAQ

**Does every song have lyrics?** Most popular songs do. When LRCLIB has none, Lyrify says so, and you can paste lyrics and tap-sync them.

**What about songs that aren't in English?** Spanish, Hindi, Korean, Japanese, Chinese, Urdu and Arabic are all handled: word timing counts syllables per script (Hangul blocks, kana, Chinese characters, accented Latin letters), Japanese and Chinese lines are cut into short chunks so the highlight still moves word by word, and right-to-left lines (Urdu, Arabic, Hebrew) read from the right. The weak spot is the lyrics data, not the display. Coverage for Hindi, Urdu and K-pop varies between lyric sources, and your player may give the title in native script while the lyrics database lists it romanized, so some songs won't match. When that happens, use **tap-to-sync** (Settings › This song): paste the lyrics, then press <kbd>Space</kbd> on each word. Lyrify remembers the result. Estimated timing for Japanese, Chinese and Urdu is rougher than for English, so tap-to-sync is also the way to make those perfect.

**Can it show on the lock screen?** Windows doesn't let apps draw on the real lock screen. The screensaver and fullscreen modes give you the same look.

**Will it slow my PC down?** Paused, it uses about 3% of one core. While words animate it uses more (30 fps on the desktop by default); set Frame rate to Battery for less. It stops drawing during games and fullscreen video.

**Multiple monitors?** Pick a monitor, or "All displays", in Settings › Display.

## Build from source

On a Mac, see the macOS steps under *Download & Install* above.

```powershell
git clone https://github.com/azan-wasty/Lyrify.git
cd Lyrify
python -m pip install -r requirements-dev.txt
python run_lyrify.py --demo          # try it with the demo songs
python -m pytest -q                     # run the tests
powershell -ExecutionPolicy Bypass -File build.ps1   # exe, screensaver and installer (needs Inno Setup 6)
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for how it fits together and how to add a style.

## Credits

Lyrics from [LRCLIB](https://lrclib.net), genres from [MusicBrainz](https://musicbrainz.org). Built with [pywebview](https://pywebview.flowrl.com), [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch), [pystray](https://github.com/moses-palmer/pystray), NumPy and Pillow. Lyrics belong to their writers; Lyrify bundles none and only shows what's fetched for the song you're playing.

## License

[MIT](LICENSE). Free to use, share and build on.