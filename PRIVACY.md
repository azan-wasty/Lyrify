Lyrify Privacy Policy
=====================

Lyrify is a desktop lyrics application. It has no accounts, advertising,
analytics or telemetry, and does not operate a server that receives song data.

Online lyrics and artist lookups are disabled by default. You can enable or
disable them in Settings. The installer also offers this choice. When disabled,
Lyrify uses built-in and previously cached lyrics and does not make new
track-related requests. A request already in progress when you disable the
setting may finish. Disabling lookups does not delete existing local caches.

When online lookups are enabled, Lyrify sends:

- Song title, artist and (for some LRCLIB requests) duration to LRCLIB and
  fallback lyric providers used by the app: Musixmatch, NetEase, Megalobiz and
  Genius. These providers return lyrics.
- Artist name to MusicBrainz when artist-theme metadata is not already cached.
- Song title and artist to Apple's iTunes Search API when high-resolution cover
  art is enabled. If a match is found, Lyrify downloads the cover image from
  Apple's image host.
- On supported macOS builds, Spotify artwork may be downloaded from the image
  URL supplied by Spotify's local media session.

Each provider receives the request from your device and may process it under its
own privacy policy. Lyrify does not send song data to its own server. You can
also disable high-resolution cover art separately in Settings.

Update checks are controlled separately from online lyrics and artist lookups.
When enabled, Lyrify contacts GitHub Releases to check for a newer version.
GitHub receives ordinary connection information such as your IP address and an
application User-Agent/version; track title, artist and audio are not sent.
Downloading an update sends the normal request information to GitHub. Lyrify
only opens Microsoft's WebView2 download page if the runtime is missing and you
choose to open that page.

Playback information and audio analysis are read and processed locally. Lyrics,
artist metadata, artwork references and settings may be cached on your device.
On Windows, settings are stored under `%APPDATA%\Lyrify` and lyrics under
`%USERPROFILE%\.Lyrify`. On macOS, settings are stored under
`~/Library/Application Support/Lyrify`; lyrics are stored under
`~/.Lyrify/lyrics_cache`.

Third-party privacy information:

- MusicBrainz: https://metabrainz.org/privacy
- Apple: https://www.apple.com/legal/privacy/
- Spotify: https://www.spotify.com/legal/privacy-policy/
- GitHub: https://docs.github.com/en/site-policy/privacy-policies/github-privacy-statement
- Microsoft WebView2: https://privacy.microsoft.com/

This policy describes Lyrify's current behavior. It may change as the app
changes; the repository version is the authoritative current copy.
