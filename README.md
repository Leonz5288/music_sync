# music-sync

Read-only music inventory, FLAC screening and Spotify playlist reconciliation for a Mac and a first-generation Sony Walkman. The catalogue CLI writes reports on the Mac. A separate experimental recorder controls Spotify desktop playback only when explicitly invoked.

## Environment

Run from the repository root. Python 3.14 and libsndfile via the SoundFile wheel handle the main workflow.

```sh
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m pip check
```

Use a separate local state directory for each device, account and playlist selection. Place global options before the command, e.g. `music-sync --state-dir state/player inventory`. Keep state on the Mac. All examples default to the Git-ignored state/ directory. Do not commit account data or token files.

## Inspect a connected Walkman

```sh
music-sync inventory /Volumes/WALKMAN/MUSIC
music-sync audit --folder 'FLAC music/Spotify'
music-sync verify-duplicates
music-sync output-info
```

- Inventory reads supported headers into `device.json`. Inspect errors even when most tracks succeed. A partial scan exits 1. To force a fresh scan use a new state directory. The cache relies on path, size and modification time.
- Audit screens the specified FLAC subtree at 15%, 50% and 85%. Use `--folder .` for the entire index. Review frequency edges, weak ultrasonic energy and 16-bit padding in `audit.json`. Music production choices can also cause these flags. No flag proves nothing about original encoding. Re-run interrupted work with the same arguments to reuse completed checkpoints.
- `music-sync audit --full` decodes all selected FLAC frames and checks available STREAMINFO MD5 values in `audit-full.json`. This can take a long time over USB. Keep the player connected until finished.
- Duplicate verification reads candidates from the last completed quick audit and writes `duplicates-verified.json`. Equal samples may still have different artwork or tags. No automatic deletion.
- `music-sync compare first.flac second.wav` compares integer PCM sample by sample with no alignment, gain adjustment or resampling. Unequal lengths alone do not establish different masters. Exit 1 indicates differences or an error.
- Output inspection reports the macOS default device and rate. It cannot establish the Spotify stream format, actual routing or bit-perfect playback.

## Choose one Spotify input

### Spotify account export

Request Account Data from [Spotify privacy settings](https://www.spotify.com/account/privacy/). Unzip locally under state/export/ and supply the playlist JSON files together.

```sh
music-sync import-playlists state/export/Playlist*.json
```

The importer expects playlists containing name and items, with trackName, artistName, albumName and trackUri or trackUrl under track. Non-track entries are counted and skipped. Exported playlist identity uses name and occurrence, so renaming can change it. Missing durations put title/artist candidates into review. Re-export for updates.

### Live read-only OAuth

Register a Web API app in the [Spotify dashboard](https://developer.spotify.com/dashboard) with redirect URI `http://127.0.0.1:8765/callback`. Use the public Client ID. PKCE requires no client secret. The ChatGPT connection does not supply this local app's tokens.

```sh
export SPOTIFY_CLIENT_ID='your-client-id'
music-sync spotify-login
music-sync spotify-sync --liked-songs
```

By default, spotify-sync verifies the signed-in account via /me and includes its owned playlists plus Liked Songs. Followed playlists owned by other accounts are excluded before fetching tracks or reusing cached data. When selecting individual owned playlists, add `--liked-songs` to keep saved tracks. Repeat `--playlist ID` to limit selection. Each run represents only that selection. Unchanged playlist versions are reused within a login. Liked Songs are fetched anew when requested. Use `--refresh` for a fresh read. Failed playlist requests are recorded under unavailable_playlists in spotify-library.json and exit 1. Cached entries from this session can be marked stale. A missing playlist can also indicate lost access. Never infer audio deletion from a snapshot difference.

### Existing local snapshot

```sh
music-sync index --snapshot state/connector.json
```

This example requires an existing snapshot. Supply JSON with a playlists array. Each playlist has spotify_id, name and ordered tracks. Each track has spotify_id, title, artists (array), album, duration_ms and optional isrc. After refreshing the inventory, repeat index with the corresponding snapshot. The default is spotify-library.json.

## Read results

Import, index and live sync replace the current view in catalogue.db, retaining membership change history. The database preserves ordered and repeated occurrences, grouping by Spotify ID. Unidentified entries stay separate. Shared ISRC values across different IDs are review candidates. See matching.json for changes, matches, conflicts and shared_isrc. Without device.json the matches array is empty.

A unique candidate requires matching normalized title, lead artist and duration within two seconds. Conflicting valid ISRC values block automatic matches. Multiple candidates and timing conflicts need review. Missing means no candidate among readable tags. A filename-only match is insufficient.

## Compare two local recordings

```sh
python -m pip install -e '.[reference]'
python -m music_sync.reference 'path/to/reference.dff' 'path/to/render.flac' state/comparison.json
```

Use a new report name each time. The command runs locally with bundled FFmpeg and NumPy, without an AI service or account. Allow space beside the report for two temporary 48 kHz stereo float decodes (about 46 MB per minute of paired audio). Only the first audio stream is used.

The report samples one second every two seconds, skipping quiet reference windows. Each search allows ±0.5 s of offset and fits a fractional delay and a shared stereo gain. Metrics cover frequencies below 20 kHz. Negative correlation indicates opposite polarity. More negative residual dB means less unmatched energy relative to the render. Weak windows include silent output or absolute correlation below 0.95. Inspect both lengths too, since the shorter file limits coverage.

These measurements help identify different edits, timing drift and level changes. They cannot verify a streaming codec, original bit depth, DSD ultrasonic content or bit identity.

## Experimental single-track macOS recording

Start Spotify on this Mac with playback paused, the local output selected, Lossless selected, and normalization, crossfade, EQ and repeat off. Use a dedicated playback session. The command replaces the current playback selection, plays audibly in real time and pauses at the end. It requires macOS Screen & System Audio Recording and Automation permission for the host terminal. Grant these locally on first use.

```sh
mkdir -p state
swiftc -parse-as-library tools/Capture.swift -o state/capture
python tools/record.py spotify:track:YOUR_22_CHARACTER_ID
```

The local AppleScript controller and ScreenCaptureKit helper use no AI or model tokens. The helper selects Spotify audio only and writes no video. Keep the app and display available. The controller is experimental and has yet to be validated end to end. It does not check the quality badge or clear caches.

Review state/recordings/<id>/ before importing. Raw stereo float audio is retained alongside a 24-bit 48 kHz FLAC and gain metadata. The first nonzero frame and catalogue duration are approximate boundaries. Check for leading silence, gaps and adjacent tracks. A pre-existing ID directory prevents overwrites, including after failed attempts. Move it aside before retrying. No automatic deployment or scheduled playback is enabled.

## Scope

The original library-scan, library-build and quality-analyze commands remain experimental. They use separate schemas and technical quality folders. The older analyzer requires an external FFmpeg. Avoid running legacy builds on a player. Future deployment will use genre / album artist / album and relative playlist references. See [P0 decisions](docs/records/0004-p0.md).

## Unattended playback batch on macOS

Use a recent local playlist snapshot. Start the Spotify desktop client on this Mac, choose local playback and pause it. Use a dedicated listening session. Select Lossless and disable automatic fallback, normalization, EQ, crossfade, repeat and Automix for controlled comparisons. Playback is audible. First use may prompt for macOS Automation and Screen & System Audio Recording permissions. Run from the repository root with the virtual environment active.

```sh
mkdir -p state
swiftc -parse-as-library tools/Capture.swift -o state/capture
swiftc -parse-as-library tools/PlayingQuality.swift -o state/playing-quality
python tools/queue_plan.py state/live/spotify-library.json 'Sultry Haze' state/haze20 --limit 20
caffeinate -i python -u tools/batch.py state/haze20 >>state/haze20/run.log 2>&1
```

The plan freezes the first N positions in snapshot order. The recording process uses local Apple Events, ScreenCaptureKit and Python. It needs the logged-in Spotify app, no model, API key or chat session. The batch takes over playback and leaves it paused on normal completion. Keep the lid open. Allow roughly 2 GB per hour plus retry space. The raw audio remains beside each FLAC for inspection.

- Read run.log and progress.json for status. Create state/haze20/STOP to stop between tracks. Remove the marker and rerun only the last command to resume.
- One lock protects local batch playback. A retry uses a new attempt directory. On restart each successful file is checked against its recorded SHA-256. The local review.m3u8 preserves order and repeats with relative references to a single export per Spotify ID. Failed items are omitted.
- The worker checks the desktop track ID, timing and duration, pauses at the transition, and checks decoded FLAC samples against the gain-adjusted capture. Severe silence or short files fail. Unexpected playback changes during a track stop the batch. Inspect flags for internal silence and active tails.
- Batch exports use the playback clock, gaps and prefix correlation to identify restarts. The older single-track command still uses the first signal above a small threshold. Intentional leading silence, automatic transitions and playback glitches can shift boundaries. Catalogue length and a matching hash alone cannot prove musical completeness. Playback badges are sampled separately. Source codec and cache state remain unverified. This review folder is local and is never automatically copied to the Walkman.

### Recut a completed job offline

```sh
python tools/recut.py state/haze20 state/haze20-recut
```

Use the original job with plan.json, progress.json, audio.raw and timeline.json for every selected recording. Choose a fresh output directory. This command runs without Spotify, network access, AI or playback. It preserves the original attempts. The new review.m3u8 references numbered folders, and progress.json reports the time shift, original path and SHA-256 for each export. Re-running batch.py resumes existing files without recutting them.

On a clean first onset, the exporter can retain up to 100 ms of captured quiet before the first signal, bounded by the estimated playback origin plus clock spread. This gives playback devices time to start. It can slightly lengthen gaps between tracks. Resumed, replayed and uncertain starts are unchanged. The original onset still anchors the ending and quality checks. In record.json, boundary.onset_frame is the detection point, boundary.lead_frames is the retained prefix and offset is the first exported frame. This cannot recover audio missing from the capture.

The median of captured frame count minus player position estimates the start. The worker ignores startup and transition observations. Very short tracks and unstable clocks can fail for lack of timing evidence. A delayed start needs a nearby gap or matching prefix to avoid an uncertain_start flag. A repeated beat alone cannot trigger trimming. The renderer inspects 200 ms beyond the predicted end and keeps up to 20 ms of extra audio before digital silence. Check active_tail and audio_after_cut by listening. A clean report cannot rule out dropouts or a different master.

### Automatic recovery during batch recording

The normal batch command runs locally in Standard mode. No model or external comparison service is used. After startup, neighboring observations check player progress against both captured frames and elapsed time. A stall, a capture mismatch over 250 ms or a wall-clock mismatch over 400 ms can abort the take early. The recorder starts the track again from the beginning. It never splices the gap.

- Audio screening flags quiet gaps of at least ten consecutive 10 ms blocks inside active audio, near-identical repeated PCM blocks at 10 ms intervals up to two seconds apart, and boundary warnings. Musical repetition can trigger a check.
- The first complete export that passes the recording and file checks is accepted. Quality flags remain visible for review and never force a second playback. Buffering detected as a clock discontinuity or a failed capture still triggers a full retry. Each track gets one initial attempt plus up to five retries per invocation, waiting 5, 10, 15, 20 and 25 seconds. Set `--retries N` to change the number of additional attempts.
- Previously accepted files resume by hash. Old confirmation markers are ignored. For incomplete jobs, the worker can rebuild pending full takes from the original RAW and timeline before playing anything. It creates a new attempt with hard links to the source material and keeps previous exports intact. Use `python tools/batch.py state/dt10 --recover-only` to refresh the playlist and report without initiating playback. Failed items are skipped after the retry budget is exhausted.
- During the first 12 seconds, Spotify can report a stale duration. Later deviations over one second trigger a retry. A take needs two consecutive in-range readings before the transition. Each attempt with playback observations stores expected and observed milliseconds in duration.json, aligned by index with timeline.json.
- The worker checks for idle playback again after capture initialization. Cleanup targets the recorded URI or an apparent automatic transition (last second into the first two seconds of another track). It checks for a full second of idle playback and stops if it cannot confirm the pause. Manual switches exactly at the boundary can resemble autoplay.
- A pause or unexpected track change during normal playback stops the queue with exit 2. Spotify may report buffering as a pause. In that case the worker cannot tell it apart from user intervention and leaves playback alone. A same-track seek can trigger a retry. The STOP marker is checked between attempts.

### Per-track Spotify playback quality and batch reports

On macOS 14 or later, compile the PlayingQuality helper in the batch instructions. Keep a normal, unminimized Spotify window with the English playback bar visible. The optional Playing quality side panel can also show bit depth. The helper uses existing screen recording permission and runs Apple Vision OCR locally on the Spotify window. No screenshot is saved. No chat session or model API is needed.

The batch samples near 12%, 50% and 85% of playback, checking the current URI, track label, artist and elapsed time. Each attempt stores playing-quality.json. Three matching readings yield the displayed tier. Different observed tiers yield mixed. Missing samples, unreadable badges, unsupported layouts and helper failures yield unverified. The monitor cannot rule out a fallback between samples or verify cached bytes. It does not infer source quality from the export format, settings or highest available quality. Quality observations do not block exports or force retries.

Open quality-report.html in the job folder for the local track links, observations, warnings and verification results. The machine-readable companion is quality-report.json. Live checkpoints show unchecked until final verification. Completed batches and offline recuts verify the file hash, frame count, FLAC format, Spotify ID and relative playlist order. Repeated playlist entries count once in the quality table.

Regenerate reports without playing anything using the following commands. Older recuts may need the original plan. Past jobs without observations remain unverified.

```sh
python tools/report.py state/haze20
python tools/report.py state/haze20-recut --plan state/haze20/plan.json
```

### Inspect the current playback label

With Spotify open on a track from the batch, run `python tools/play_quality.py state/dt10/plan.json`. This read-only diagnostic prints expected and recognized labels, clocks, and badge for the current window. It does not play audio or update recording evidence. Rebuild state/playing-quality after updating the Swift reader. The reader uses separate Traditional Chinese, Simplified Chinese and English passes over the controls. Missing labels, unreadable clocks and stale positions are reported separately.

### Playback evidence when OCR misses the title

A reading normally uses the title, artist, current time and playback badge. If the title is missing or misread, the fallback requires the expected Spotify URI before and after the reading, an exact normalized artist label, one unambiguous elapsed time within 3 seconds, one total duration within 1 second and a unique badge beside the playback clock. Playback must advance. All three observations must still agree for a Lossless result. A title mismatch alone never initiates another recording.

Each new attempt retains playback-bar OCR strings, language pass, bounding-box coordinates and confidence in playing-quality.json, including unsuccessful readings where text was available. Low-confidence text is retained only for diagnosis. No images are written. The local HTML report exposes these details under each observation and counts tracks that used fallback verification separately. The JSON report includes the same evidence. Keep these local reports private. Older measurements without the readings cannot be upgraded retroactively.

### Five playback grades

- `lossless_verified` requires three accepted Lossless observations.
- `lossless_observed` requires three Lossless badges with at least one stale progress reading. A stale observation needs the same URI, title, artist, duration and a unique high-confidence badge at the clock baseline.
- `mixed` indicates different detected playback tiers. `lossy` indicates an accepted lossy tier without a conflicting tier. `unverified` covers insufficient evidence.

Use summary.qualities for all five counts. The legacy summary.lossless field counts verified tracks only. Reports recompute grades without changing the original observations. None of these labels authenticate the recording master.

### Read-only merge preview

Keep the current Spotify snapshot and device inventory together under a local state directory. Include Liked Songs when refreshing Spotify. Run the following from the project root after placing spotify-library.json in state/merge.

```sh
python -m music_sync --state-dir state/merge inventory /Volumes/WALKMAN/MUSIC
python -m music_sync --state-dir state/merge index
python tools/pcm_duplicates.py state/merge/device.json state/merge/pcm.json
python tools/merge_preview.py state/merge state/dt10 state/dt11-20 state/haze20-recut
```

Review device.json errors and Spotify snapshot availability before interpreting the results. The preview retains every ordered entry, counts repeated IDs, and leaves unresolved items separate. tracks.csv lists candidate paths, conflicts, shared recording codes and verified local export paths. playlists.csv counts membership. duplicates.csv compares decoded PCM for FLAC pairs with matching header digests. Equal PCM can have different tags or artwork. Rebuild all inputs together after changing the library.

The preview is an inventory, with no copying or deletion. An unmatched ID might still be on the device under different metadata. Ambiguous paths require review. An export match only establishes that a capture exists, regardless of its playback grade. Local reports and account metadata stay under ignored state/.

The preview also lists multiple Spotify IDs pointing to one device file in shared-files.csv. filename-review.csv contains title-suffix and duration hints for files with incomplete tags. These hints remain unmatched until reviewed.

## P2 · One library and workday recording plans

Install the local planning dependencies with `python -m pip install -e '.[planning]'`. Complete the merge preview inventory and PCM steps first. Use a fresh output name so an active queue stays immutable. Use an account-verified snapshot from spotify-sync. Older snapshots without account_id need refreshing. Choose only the final review exports of each earlier batch. Run `python tools/report.py state/library-v1/chunks/01` for a paused chunk before reuse so its completed exports have verified integrity.

```sh
python tools/prepare.py state/merge state/library-v2 state/dt10 state/dt11-20 state/haze20-recut state/library-v1/chunks/01 --spotify-snapshot state/live/spotify-library.json
python tools/workday.py state/library-v2 --status
```

The plan uses OpenCC, curated artist aliases, conservative title and duration checks, ISRC and filename hints. Featured credits may be removed for comparison. Version text stays in the key. Matched device files are preferred and earlier checked captures fill gaps. Different IDs combine only with matching normalized artist, title, ISRC and durations within two seconds. Ambiguous matches, unreadable files and local-only Spotify entries need separate review. Three short acoustic fingerprint comparisons provide review evidence for locally available candidates only. Only PCM-equal copies from the inventory are collapsed on disk in the proposed layout. Preserve backups of alternate tags and artwork.

- Library/Music links to existing files under genre, album artist and album. It depends on the mounted originals. Do not edit linked files. Rules in tools/layout.py use existing folder hints, genre tags, playlist membership and artist defaults. Unclassified marks uncertain genres.
- Library/Playlists contains relative UTF-8 M3U8 references in original order for available tracks. Empty playlists and unavailable slots remain documented in entries.csv. Review recordings.csv for merged IDs, review.csv for exceptions, library.csv for physical paths and fingerprints.csv for candidate similarities.
- alternate-ids.csv lists merged Spotify IDs, reused historical recordings and unresolved pairs sharing a recording code or normalized artist and title. A verified historical export can fill a different Spotify ID when the source plan agrees on valid ISRC, normalized credits and title, explicit flag and duration within two seconds. The original FLAC tag stays unchanged. Keep the source batch in place.
- chunks/schedule.csv lists jobs in first-occurrence order. The default budget is eight hours of source audio per job. Tracks stay whole. Retries and transitions add wall time without a fixed deadline. The final job can be shorter.

### Start only one workday

```sh
python tools/workday.py state/library-v2
```

The command runs the first unfinished job under caffeinate. Append a number to select a particular job, for example `python tools/workday.py state/library-v2 2`. Re-running resumes by hash. New tracks run first, then interrupted and legacy failed tracks. Exhausted tracks are marked `quarantined` and excluded from normal resumes. When all other files verify and playlist order passes, `--status` shows `review`. The batch still exits 1 for an incomplete export. The next invocation skips review jobs. Run `python tools/workday.py state/library-v2 1 --retry-failed` to include quarantined tracks at the end of job 1. Direct batch runs accept the same flag. Each job has its own STOP marker, progress.json, HTML and JSON reports. No recurring task is installed.

After recording, regenerate a separate library with the original batch arguments plus completed chunk directories (for example state/library-v1/chunks/01). Only verified file exports from completed reports are imported. Do not run overlapping generations. Keep all original paths accessible. For portable copies, use a new empty destination name on the mounted card with adequate space.

```sh
python tools/materialize.py state/library-v1 /Volumes/CARD/MUSIC
```

Replace the example destination with the actual new folder. This explicit command copies audio, verifies SHA-256 and writes playlists last. It rejects an existing destination and never formats media. The linked Mac view itself cannot be copied as-is to a Walkman. Check the first-generation player's playlist compatibility before full deployment. Each eight-hour job retains about 11 GB of raw audio plus FLAC and retries on the volume containing chunks. A card used only for final deployment does not expand Mac working space.

### Walkman overlap and source selection

Use a current inventory and matching PCM cache. The planner stores FLAC screening evidence in screen.json beside the inventory, keyed by path, size and timestamp. It checks three short windows and fully decodes competing FLAC files when evidence is missing. The file `overlap.csv` counts playlist positions, including repeats. The file `source-selection.csv` records choices and evidence for each candidate.

For plausible device matches, three fingerprint windows must each score at least 0.88 before automatic quality comparison. Prefer a clean decoded FLAC over AAC, then rank FLAC options by bit depth, matching ISRC and duration proximity. Keep native lossless sources over desktop captures. Neither screening nor resolution establishes original mastering quality. APE references require compatible playback or lossless conversion before copying. The selection changes playlist references only. Original files and other device editions remain available.
