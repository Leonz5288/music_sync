# Changelog

- Added an experimental on-demand macOS Spotify output recorder with separate per-track review folders.

- Added local reference comparison for DSD and PCM files with per-window timing, polarity, gain and residual measurements.

- Added batch comparison of FLAC duplicate candidates.

- Added account export import for users without an OAuth app. Tracks lacking durations require manual review.

## P0 — Output inspection

- Added macOS default output rate inspection and sample comparison for aligned local files. Neither command captures playback or changes system audio.

## P0 — Local catalogue

- Added SQLite tracks, ordered playlist entries, sync changes and read-only device matching. Normalize ISRC and report conflicting versions. Spotify sync indexes automatically.

## P0 — Spotify

- Start the loopback listener before opening the browser. Validate callback state before accepting responses.
- Reuse matching snapshot IDs within one login. Use `spotify-sync --refresh` for a complete refresh. Retry transient HTTP errors. Preserve failed playlist reads from the same session as stale and signal partial results with exit 1.

## P0 — FLAC audit

- Added `music-sync audit` for FLAC music/Spotify. Three 16,384-frame windows preserve channels and sample rate. Flag a drop over 35 dB around selected edges, 24-bit samples aligned to 16-bit precision, or weak ultrasonic energy. Silence and short files need review. These heuristics cannot authenticate a master.
- `--full` also checks decoded sample counts and available FLAC MD5s. Separate local reports checkpoint every 50 files.

## P0 — Device inventory

- Use a Python 3.14 environment. Run `music-sync inventory [MUSIC-directory]` to index readable tags and file sizes in state/device.json. Unreadable files appear in errors. Exit 1 signals a partial inventory.
- Device headers are cached by path, size and modification time. A FLAC STREAMINFO MD5 is a duplicate hint until verified by decoding.

## Unreleased — quality provenance-risk analysis

- Added FFT-based high-frequency and effective-bit-depth inspection.
- Added cautious fake-lossless and upsampled-Hi-Res verdicts with per-file evidence.
- Added optional quality-report integration to separate contradicted sources from technical Hi-Res folders.
- Never labels a source “native master” solely from signal analysis.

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

## Unattended recording

- Freeze a playlist slice and capture unique Spotify IDs with local playback supervision, retries and hash-based resume.
- Preserve raw attempts, FLAC tags, timelines and review flags. Rebuild a relative M3U8 from completed items.

## Playback boundaries

- Estimate restarts from the capture timeline, silent gaps and repeated audio. Check post-roll and retain short tails before silence. Rebuild existing jobs offline into separate review folders.

## Batch recovery

- Detect mid-track progress discontinuities, internal silence and possible repeated audio. Retry whole tracks with backoff, compare suspect takes locally and omit unconfirmed candidates from the review playlist.

## Playback quality and batch reports

- Added local Spotify window recognition and three playback checks per recording attempt. Carry the actual attempt evidence through offline recuts.
- Generate HTML and JSON quality summaries with links, flags, metadata, hashes and playlist verification. Historical exports without evidence stay unverified.

## Single-take acceptance

- Removed Strict mode and the second full playback requirement. Keep interruption retries and report-only audio warnings. Recover old pending recordings offline with --recover-only.
- Ignore zero-energy correlation candidates and use the end of the buffering gap when the playback clock restarts inside silence.

## Retry budget and playback labels

- Default to five retries after the initial attempt. Allow an explicit --retries value.
- Read the playback bar in separate Chinese and English passes. Add a read-only diagnostic and distinguish missing titles, artists and clocks.

## Playback evidence fallback

- Check URI, exact artist, both clocks and badge when a title cannot be matched. Retain playback-bar OCR for diagnosis and distinguish fallback observations in local reports.

## Playback grades and library preview

- Recompute five playback grades from recorded evidence, keeping stale clocks separate from verified Lossless.
- Compare full-device FLAC candidates and list playlist references, local exports, conflicts and unmatched IDs in a read-only preview.

## P2.1 and P2.2

- Reconcile multilingual names, inferred tags, PCM duplicates, shared ISRC and previous recordings. Add local acoustic fingerprint evidence.
- Build a linked genre / album artist / album view with portable relative playlists and an explicit verified copy command.
- Freeze separate eight-hour recording plans and select one unfinished job at a time.

## Workday recording recovery

- Allow startup duration metadata to settle and save per-observation readings.
- Confirm Spotify pauses and stop on unexpected playback changes.
- Preserve unfinished progress across resumes, queue untouched tracks first and isolate exhausted tracks. Workday selection skips review jobs unless --retry-failed is supplied.

## Personal Spotify library

- Include playlists owned by the authenticated account plus Liked Songs by default. Exclude other owners before cache reuse.
- Validate playlist ownership when planning and allow a fresh Spotify snapshot alongside a previous device inventory.

## Cross-ID recording reuse

- Match verified historical exports against current playlist tracks across ID changes and report alternate IDs and unresolved pairs.

## Walkman source selection

- Reconcile localized credits, duets and alternate edits.
- Screen candidate FLAC files and use fingerprint evidence for quality selection. Export playlist overlap and file decisions without deleting originals.

## Playback onset

- Preserve up to 100 ms of captured quiet at clean delayed starts without moving the end or changing restart detection.
