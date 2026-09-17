# Changelog

## Unreleased — canonical offline-library view

- Added non-destructive scanning of the existing local audio library.
- Added conservative duplicate groups and a deterministic highest-technical-quality canonical selection.
- Added generated quality-class folders plus per-Spotify-playlist symbolic-link views.
- Added match and duplicate reports; no source audio is deleted or moved.

## 0.1.0 — Spotify catalogue snapshot

- Added OAuth PKCE login with owner-only token storage.
- Added playlist and Liked Songs metadata snapshots.
- Stored matching fields including Spotify IDs, ISRC when available, duration, and playlist ordering.
- Explicitly excluded Spotify audio acquisition from the tool.
