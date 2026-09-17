# Record 0002: Canonical files are separate from playlist membership

## Decision

Generate a new managed library with one canonical file per conservatively identified recording. Generate Spotify playlist folders separately, using relative symbolic links to canonical files.

## Why

One track can be present in many Spotify playlists. Filesystem membership must not cause a second audio copy. A canonical store also gives later Walkman deployment one predictable source tree.

## Duplicate policy

The identity priority is exact file hash, MusicBrainz Recording ID, then ISRC. Normalized artist/title/duration produces a possible-duplicate report but is never auto-merged. The selected canonical file is the highest technical quality: lossless status, sample rate, bit depth, then bitrate. This is an automated default, not a statement that a 24-bit reissue is always a better master.

Files that lose canonical selection are reported only. They are never moved or deleted.

## Materialization

Hardlinks are the default because they avoid duplicate data blocks and retain a self-contained canonical file. They need source and output on the same filesystem. Explicit copy mode exists for external volumes. Playlist views always use relative symbolic links.
