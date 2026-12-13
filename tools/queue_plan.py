"""Freeze an ordered snapshot slice before modifying playback."""
import argparse
from pathlib import Path
import re

from music_sync.storage import read_json, write_json


def plan(snapshot, playlist, limit):
    matches = [p for p in read_json(snapshot)["playlists"]
               if playlist in (p.get("spotify_id"), p.get("name"))]
    if len(matches) != 1 or matches[0].get("stale"):
        raise ValueError("Expected exactly one non-stale playlist")
    p = matches[0]
    if not 1 <= limit <= len(p["tracks"]):
        raise ValueError("Requested range outside playlist")
    entries = p["tracks"][:limit]
    for t in entries:
        key = t.get("spotify_id") or ""
        if not re.fullmatch("[a-zA-Z0-9]{22}", key) or t.get("spotify_uri") != "spotify:track:" + key:
            raise ValueError("Missing or inconsistent track identity")
        if not 1000 < int(t["duration_ms"]) < 86_300_000:
            raise ValueError("Missing or invalid track duration")
    return dict(playlist=p["name"], playlist_id=p["spotify_id"],
                snapshot_id=p.get("snapshot_id"), entries=entries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("playlist")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    job = plan(args.snapshot, args.playlist, args.limit)
    args.folder.mkdir(parents=True, exist_ok=False)
    write_json(args.folder / "plan.json", job)
    unique = {t["spotify_id"]: t["duration_ms"] for t in job["entries"]}
    print(len(unique), "unique tracks,", round(sum(unique.values()) / 60000, 2), "minutes")
