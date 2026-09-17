# Record 0001: Spotify is metadata authority, not audio source

## Decision

Use OAuth Authorization Code with PKCE to read user-owned/collaborative Spotify playlists and optional Liked Songs. Persist a small JSON snapshot locally.

## Why

Spotify is the user's maintained listening catalogue. Spotify IDs, ISRC when present, title, artists, duration, and playlist position are enough to match an owned local file later without treating Spotify as an audio source.

## Boundaries

- The program requests read-only scopes.
- Tokens are not committed and are saved with owner-only permissions.
- The sync stores no Spotify audio, artwork, or cached media.
- Playlist contents that Spotify refuses to expose are recorded as unavailable instead of silently omitted.
