<div align="center">

# Lyrify

**Live, word-by-word lyrics for whatever you're playing, on your Windows desktop.**

Each word lights up the moment it's sung. Works with Spotify, Apple Music, YouTube Music, Tidal and your browser. Free, open source, no account.

[![Download for Windows](https://img.shields.io/badge/Download-Windows%2010%20%2F%2011-1DB954?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/azan-wasty/Lyrify/releases/latest)
[![Tests](https://github.com/azan-wasty/Lyrify/actions/workflows/ci.yml/badge.svg)](https://github.com/azan-wasty/Lyrify/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

</div>

## What it does

- **Lyrics on your desktop.** Lyrify sits behind your desktop icons like a live wallpaper. When music plays the words appear; when it stops, your desktop looks normal again.
- **Word by word, in time.** Real word timing is used when available, with timing estimation for the rest.
- **Emojis that read the line.** "Baby" in a love song isn't a 👶. Turn them off, or pick your own emoji for any word, under Settings, Look.
- **17 lyric styles and artist themes.** Pick a look or let the artist and mood choose one.
- **Your own themes.** Build custom looks, and change or turn off the theme for any artist under Settings, Themes.
- **Five display modes.** Desktop, fullscreen, floating window, miniplayer and lyrics widget.
- **Gets out of the way.** Lyrics fade after playback pauses and stop drawing during games or fullscreen video.
- **Works offline** for songs you have already played.
- **Stays up to date.** Lyrify checks GitHub once a day by default.

Follow [@lyrify.app on Instagram](https://www.instagram.com/lyrify.app/).

## Download and install

1. Open the [latest release](https://github.com/azan-wasty/Lyrify/releases/latest).
2. Download `Lyrify-Setup-<version>.exe` or the portable `Lyrify.exe`.
3. Play a song in Spotify, Apple Music, YouTube Music, Tidal or your browser.

Requires Windows 10 or 11. macOS support is still in development; there is no Mac download yet.

> **"Windows protected your PC"?** Lyrify isn't code-signed yet. Choose **More info**, then **Run anyway**.

## Using it

| Shortcut | |
|---|---|
| `Ctrl+Alt+L` | Show / hide lyrics |
| `Ctrl+Alt+S` | Next style |
| `Ctrl+Alt+Left / Right` | Adjust timing for this song |
| `Ctrl+Alt+O` | Open settings |
| `[` / `]` or `Ctrl` + wheel | Smaller / bigger lyrics (in the Lyrify window) |

In fullscreen or floating modes, use `Space` for play/pause, arrow keys for previous/next, `L` to switch view, `M` for the miniplayer and `F11` to change mode.

## Privacy

No accounts or ads. Lyrify sends an anonymous usage count (on by default) containing only a random install ID, app version, and OS — never track titles, artists, audio, or personal data. You can turn it off in Settings › Behaviour › Privacy or from the first-boot notice. Online lyrics and artist lookups are always on: Lyrify sends track title and artist, and sometimes track duration, to external providers. This cannot be turned off in Lyrify. Update checks are a separate setting. Audio analysis and media-session reading stay on your device.

See the [privacy policy](PRIVACY.md) for providers, data sent and local storage details. Settings and caches stay on your device.

## Run or build from source

```powershell
git clone https://github.com/azan-wasty/Lyrify.git
cd Lyrify
python -m pip install -r requirements-dev.txt
python run_lyrify.py --demo
python run_lyrify.py
python -m pytest -q
powershell -ExecutionPolicy Bypass -File build.ps1
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for development details.

## Website deployment

The static website is in `site/` and is configured for Vercel in `vercel.json`.
Import this repository into Vercel with the repository root as the project root;
no build command is needed. Vercel uses `site/` as the output directory. Add
`lyrify-nine.vercel.app` as the project's domain in Vercel.

## Release signing setup

The release workflow is prepared for SignPath but does not publish a code-signing
claim. Follow [the SignPath setup guide](docs/SIGNPATH_SETUP.md) before creating
signed releases. Add the Code signing policy text only after SignPath approval.

## License

[MIT](LICENSE). Free to use, share and build on.
