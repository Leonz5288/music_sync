"""Read-only device inventory. Never pass header identities off as file hashes."""
from collections import Counter
from pathlib import Path
import time

import mutagen
from mutagen.flac import FLAC

from .library import SUPPORTED_EXTENSIONS, LibraryError, _read_audio_metadata
from .storage import read_json, write_json


def inventory(root, state):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise LibraryError("Expected a MUSIC folder")
    path = Path(state) / "device.json"
    old = read_json(path, {})
    cache = {r["source_path"]: r for r in old.get("tracks", [])}
    tracks, errors = [], []
    for base, dirs, names in root.walk(on_error=raise_io):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(names):
            p = base / name
            if name.startswith(".") or p.suffix.lower() not in SUPPORTED_EXTENSIONS or p.is_symlink():
                continue
            try:
                stat = p.stat()
                stamp = [stat.st_size, stat.st_mtime_ns]
                row = cache.get(str(p))
                if not row or row["stamp"] != stamp:
                    if p.suffix.lower() == ".flac":
                        audio = FLAC(p)
                        info = audio.info
                        row = {k: audio.get(k, [None])[0] for k in ("title", "artist", "album", "isrc", "genre")}
                        row.update(duration_seconds=info.length, sample_rate=info.sample_rate,
                                   bit_depth=info.bits_per_sample, channels=info.channels,
                                   stream_md5=f"{info.md5_signature:032x}" if info.md5_signature else None,
                                   codec="flac", extension=".flac")
                    else:
                        row = _read_audio_metadata(str(p))
                    row.update(source_path=str(p), stamp=stamp)
                tracks.append(row)
            except (mutagen.MutagenError, OSError, ValueError, LibraryError) as exc:
                errors.append(dict(source_path=str(p), error=str(exc)))
    if not tracks or not root.is_dir():
        raise LibraryError(f"No readable audio in {root} ({len(errors)} errors), preserving inventory")
    result = dict(root=str(root), generated_at=int(time.time()), tracks=tracks, errors=errors)
    write_json(path, result)
    print(path, len(tracks), "tracks,", len(errors), "errors", Counter(r["extension"] for r in tracks))
    return bool(errors)


def raise_io(exc):
    raise exc
