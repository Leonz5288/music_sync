"""Index an owned audio library and build non-destructive canonical views."""

from __future__ import print_function

import hashlib
import os
import re
import shutil
import time
import unicodedata

from .storage import read_json, write_json


SUPPORTED_EXTENSIONS = frozenset((
    ".aac", ".aif", ".aiff", ".alac", ".ape", ".dff", ".dsf", ".flac",
    ".m4a", ".m4b", ".mp3", ".mp4", ".ogg", ".opus", ".wav", ".wma",
))
LOSSLESS_EXTENSIONS = frozenset((".aif", ".aiff", ".alac", ".ape", ".dff", ".dsf", ".flac", ".wav"))
GENERATED_MARKER = ".music-sync-generated"


class LibraryError(RuntimeError):
    pass


def normalise_text(value):
    value = unicodedata.normalize("NFKC", value or "").casefold()
    value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def safe_component(value, fallback="Unknown"):
    value = unicodedata.normalize("NFKC", value or "").strip()
    value = value.replace("/", "_").replace("\\", "_").replace(":", "_")
    value = re.sub(r"[\x00-\x1f]", "", value)
    value = re.sub(r"\s+", " ", value).strip(" .")
    return (value or fallback)[:120]


def sha256_file(path, block_size=1024 * 1024):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(block_size), b""):
            digest.update(block)
    return digest.hexdigest()


def _first_tag(tags, names):
    for name in names:
        value = tags.get(name)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else None
        if value:
            return str(value)
    return None


def _read_audio_metadata(path):
    """Read common tags through mutagen, with a clear install error when absent."""
    try:
        import mutagen
    except ImportError:
        raise LibraryError("Audio indexing needs mutagen. Install the project dependencies with 'python3 -m pip install -e .'.")

    detailed = mutagen.File(path, easy=False)
    easy = mutagen.File(path, easy=True)
    if detailed is None or getattr(detailed, "info", None) is None:
        raise LibraryError("Mutagen could not read this audio file")
    info = detailed.info
    tags = easy or {}
    extension = os.path.splitext(path)[1].lower()
    codec = str(getattr(info, "codec", "") or extension.lstrip("."))
    bits_per_sample = getattr(info, "bits_per_sample", None) or getattr(info, "bits_per_raw_sample", None)
    return {
        "title": _first_tag(tags, ("title",)),
        "artist": _first_tag(tags, ("artist", "albumartist")),
        "album_artist": _first_tag(tags, ("albumartist", "artist")),
        "album": _first_tag(tags, ("album",)),
        "isrc": _first_tag(tags, ("isrc",)),
        "musicbrainz_recording_id": _first_tag(tags, ("musicbrainz_recordingid",)),
        "duration_seconds": round(float(getattr(info, "length", 0) or 0), 3),
        "sample_rate": getattr(info, "sample_rate", None),
        "bit_depth": bits_per_sample,
        "bitrate": getattr(info, "bitrate", None),
        "codec": codec,
        "extension": extension,
    }


def quality_class(record):
    """Classify technical format only; provenance analysis is deliberately separate."""
    verdict = (record.get("quality_assessment") or {}).get("verdict")
    if verdict == "likely-upsampled-from-16bit":
        return "suspect-upsampled"
    if verdict == "possible-lossy-source":
        return "suspect-lossy-source"
    extension = (record.get("extension") or "").lower()
    codec = (record.get("codec") or "").casefold()
    lossless = extension in LOSSLESS_EXTENSIONS or codec in ("flac", "alac", "wav", "aiff", "ape", "dsd")
    if not lossless:
        return "lossy"
    sample_rate = record.get("sample_rate") or 0
    bit_depth = record.get("bit_depth") or 0
    if sample_rate > 44100 or bit_depth > 16:
        return "lossless-hires"
    if sample_rate or bit_depth:
        return "lossless-cd"
    return "lossless-unknown"


def isrc_key(value):
    code = re.sub(r"[\s-]", "", value or "").upper()
    return code if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", code) else ""


def recording_key(record):
    """Conservative identity order; weak title matches are never used when tags are absent."""
    mbid = normalise_text(record.get("musicbrainz_recording_id"))
    if mbid:
        return "mb-recording:" + mbid
    isrc = isrc_key(record.get("isrc"))
    if isrc:
        return "isrc:" + isrc
    artist = normalise_text(record.get("artist"))
    title = normalise_text(record.get("title"))
    duration = record.get("duration_seconds")
    if artist and title and duration:
        return "metadata:{0}|{1}|{2}".format(artist, title, int(round(float(duration))))
    return "file:" + record["sha256"]


def quality_score(record):
    classes = {"lossy": 0, "suspect-lossy-source": 0, "suspect-upsampled": 1, "lossless-unknown": 1, "lossless-cd": 2, "lossless-hires": 3}
    return (
        classes[quality_class(record)],
        int(record.get("sample_rate") or 0),
        int(record.get("bit_depth") or 0),
        int(record.get("bitrate") or 0),
        record.get("sha256", ""),
    )


def scan_library(library_root):
    """Return a JSON-serialisable scan. The source tree is read-only."""
    root = os.path.abspath(os.path.expanduser(library_root))
    if not os.path.isdir(root):
        raise LibraryError("Offline library directory does not exist: {0}".format(root))
    records = []
    errors = []
    for directory, _subdirectories, names in os.walk(root):
        for name in sorted(names):
            path = os.path.join(directory, name)
            if os.path.splitext(name)[1].lower() not in SUPPORTED_EXTENSIONS:
                continue
            try:
                record = _read_audio_metadata(path)
                record["source_path"] = path
                record["sha256"] = sha256_file(path)
                record["quality_class"] = quality_class(record)
                records.append(record)
            except (LibraryError, OSError) as error:
                errors.append({"source_path": path, "error": str(error)})
    return {"schema_version": 1, "generated_at": int(time.time()), "library_root": root, "tracks": records, "errors": errors}


def canonicalise(records):
    """Choose one highest-quality canonical file for each conservative recording key."""
    groups = {}
    possible_metadata_duplicates = {}
    for record in records:
        key = recording_key(record)
        # Artist/title/duration is a useful *matching candidate*, but not strong
        # enough to merge automatically: radio edits and alternate masters can
        # share all three fields. Only IDs or an exact byte hash auto-collapse.
        if key.startswith("metadata:"):
            possible_metadata_duplicates.setdefault(key, []).append(record)
            key = "file:" + record["sha256"]
        groups.setdefault(key, []).append(record)
    canonical = []
    duplicates = []
    for key in sorted(groups):
        group = sorted(groups[key], key=quality_score, reverse=True)
        chosen = dict(group[0])
        chosen["canonical_id"] = chosen["sha256"][:16]
        chosen["recording_key"] = key
        chosen["quality_class"] = quality_class(chosen)
        canonical.append(chosen)
        for duplicate in group[1:]:
            duplicates.append({
                "recording_key": key,
                "canonical_id": chosen["canonical_id"],
                "canonical_source_path": chosen["source_path"],
                "duplicate_source_path": duplicate["source_path"],
                "reason": "same recording key; canonical selected by technical quality",
            })
    candidates = []
    for key, group in sorted(possible_metadata_duplicates.items()):
        if len(group) > 1:
            candidates.append({
                "recording_key": key,
                "source_paths": [item["source_path"] for item in group],
                "reason": "same normalized artist/title/duration; not auto-merged without a strong ID",
            })
    return canonical, duplicates, candidates


def _canonical_relative_path(record):
    artist = safe_component(record.get("album_artist") or record.get("artist"), "Unknown Artist")
    album = safe_component(record.get("album"), "Unknown Album")
    title = safe_component(record.get("title"), os.path.basename(record["source_path"]))
    extension = record.get("extension") or os.path.splitext(record["source_path"])[1]
    filename = "{0} -- {1}{2}".format(title, record["canonical_id"], extension)
    return os.path.join("library", record["quality_class"], artist, album, filename)


def _materialize(source, destination, mode):
    parent = os.path.dirname(destination)
    if not os.path.isdir(parent):
        os.makedirs(parent)
    if mode == "hardlink":
        try:
            os.link(source, destination)
        except OSError as error:
            raise LibraryError(
                "Could not hardlink '{0}'. Choose --materialize copy for a different volume, "
                "or place the output on the same volume. Original error: {1}".format(source, error)
            )
    elif mode == "copy":
        shutil.copy2(source, destination)
    else:
        raise LibraryError("Unknown materialization mode: {0}".format(mode))


def _spotify_match(track, canonical):
    isrc = isrc_key(track.get("isrc"))
    if isrc:
        matched = [item for item in canonical if isrc_key(item.get("isrc")) == isrc]
        if len(matched) == 1:
            return matched[0], "isrc"
    artist = normalise_text((track.get("artists") or [""])[0])
    title = normalise_text(track.get("title"))
    duration = track.get("duration_ms")
    if artist and title and duration:
        matched = []
        for item in canonical:
            if isrc and isrc_key(item.get("isrc")) not in ("", isrc):
                continue
            if normalise_text(item.get("artist")) != artist or normalise_text(item.get("title")) != title:
                continue
            if abs(float(item.get("duration_seconds") or 0) * 1000 - float(duration)) <= 2000:
                matched.append(item)
        if len(matched) == 1:
            return matched[0], "artist-title-duration"
    return None, None


def _relative_symlink(target, link_path):
    relative_target = os.path.relpath(target, os.path.dirname(link_path))
    os.symlink(relative_target, link_path)


def _playlist_directory_name(playlist):
    return "{0} -- {1}".format(safe_component(playlist.get("name"), "Unnamed Playlist"), (playlist.get("spotify_id") or "unknown")[:8])


def build_managed_view(scan, spotify_snapshot, output_root, materialize="hardlink", quality_report=None):
    """Create canonical files plus playlist symlink views in a new output directory."""
    output_root = os.path.abspath(os.path.expanduser(output_root))
    if os.path.exists(output_root):
        raise LibraryError("Output already exists: {0}. Choose a new directory; generated views are never overwritten.".format(output_root))
    reports = {item.get("sha256"): item for item in (quality_report or {}).get("tracks", []) if item.get("sha256")}
    tracks = []
    for track in scan.get("tracks", []):
        track = dict(track)
        if track.get("sha256") in reports:
            track["quality_assessment"] = reports[track["sha256"]]
        tracks.append(track)
    canonical, duplicates, possible_duplicates = canonicalise(tracks)
    os.makedirs(output_root)
    with open(os.path.join(output_root, GENERATED_MARKER), "w", encoding="utf-8") as handle:
        handle.write("Generated by music-sync. It is safe to replace only with an explicit future command.\n")

    for record in canonical:
        relative_path = _canonical_relative_path(record)
        record["managed_relative_path"] = relative_path
        _materialize(record["source_path"], os.path.join(output_root, relative_path), materialize)

    matches = []
    canonical_by_id = {item["canonical_id"]: item for item in canonical}
    for playlist in (spotify_snapshot or {}).get("playlists", []):
        playlist_directory = os.path.join(output_root, "playlists", _playlist_directory_name(playlist))
        os.makedirs(playlist_directory)
        for position, track in enumerate(playlist.get("tracks", []), 1):
            record, method = _spotify_match(track, canonical)
            result = {"playlist_id": playlist.get("spotify_id"), "playlist_name": playlist.get("name"), "position": position, "spotify_id": track.get("spotify_id"), "title": track.get("title"), "artists": track.get("artists"), "matched": bool(record), "method": method}
            if record:
                result["canonical_id"] = record["canonical_id"]
                link_name = "{0:04d} - {1}".format(position, os.path.basename(record["managed_relative_path"]))
                _relative_symlink(os.path.join(output_root, record["managed_relative_path"]), os.path.join(playlist_directory, link_name))
            matches.append(result)

    catalogue = {
        "schema_version": 1,
        "generated_at": int(time.time()),
        "source_library": scan.get("library_root"),
        "canonical_tracks": canonical,
        "duplicates": duplicates,
        "possible_duplicates": possible_duplicates,
        "scan_errors": scan.get("errors", []),
        "quality_analysis_errors": (quality_report or {}).get("errors", []),
    }
    write_json(os.path.join(output_root, "catalogue.json"), catalogue)
    write_json(os.path.join(output_root, "spotify-match-report.json"), {"matches": matches})
    return catalogue, matches


def scan_to_state(library_root, state_dir):
    scan = scan_library(library_root)
    path = os.path.join(state_dir, "offline-library.json")
    write_json(path, scan)
    return path, scan


def build_from_state(scan_path, output_root, spotify_snapshot_path=None, materialize="hardlink", quality_report_path=None):
    scan = read_json(scan_path)
    if not scan:
        raise LibraryError("Offline library scan does not exist: {0}".format(scan_path))
    snapshot = read_json(spotify_snapshot_path) if spotify_snapshot_path else None
    quality_report = read_json(quality_report_path) if quality_report_path else None
    return build_managed_view(scan, snapshot, output_root, materialize, quality_report)
