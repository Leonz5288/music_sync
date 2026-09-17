# music-sync

`music-sync` is a local-first bridge between a Spotify **metadata catalogue** and an owned offline music library. It does not download, decrypt, or export Spotify audio.

The first feature is a Spotify OAuth PKCE sync that saves a reproducible local snapshot of the playlists and tracks you maintain in Spotify. Later commits add a canonical local library, duplicate handling, quality classification, and playlist reference views.

## Install for development

This project currently has no required third-party Python packages.

```sh
cd ~/code/music_sync
python3 -m pip install -e .
python3 -m unittest discover -s tests
```

Python 3.7 or newer is supported for the command-line core.

## Spotify setup and sync

1. Create a personal app in the Spotify Developer Dashboard.
2. Register `http://127.0.0.1:8765/callback` as its Redirect URI.
3. Export only the app's **Client ID**; do not put secrets or tokens in Git.

```sh
export SPOTIFY_CLIENT_ID='your-client-id'
music-sync --state-dir state spotify-login
music-sync --state-dir state spotify-sync --liked-songs
```

To sync only specific playlists, repeat `--playlist` with each Spotify playlist ID:

```sh
music-sync --state-dir state spotify-sync \
  --playlist 37i9dQZF1DXcBWIGoYBM5M \
  --playlist 37i9dQZF1DWXRqgorJj26U
```

The resulting `state/spotify-library.json` contains the Spotify ID, ISRC when Spotify supplies it, artist/title/album, duration, ordering, and playlist snapshot version. `state/spotify-token.json` is written with mode `0600`; keep the whole `state/` directory untracked.

Spotify currently permits playlist-item reads only for playlists that you own or collaborate on. A followed playlist may appear in the listing but be reported under `unavailable_playlists`; make a personal copy if you want it in the offline workflow.

## Planned commands

- `library-scan`: index the existing offline library without modifying it.
- `library-build`: select canonical files, classify their quality, and make playlist reference views.
- `quality-analyze`: flag likely fake lossless and upsampled Hi-Res files without claiming to prove provenance.

## Safety model

The original offline library remains untouched. The managed canonical library and playlist views are generated separately. Any future removal action will require an explicit command and a dry-run report.

