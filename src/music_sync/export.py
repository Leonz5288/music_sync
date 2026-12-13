"""Convert Spotify Account Data Playlist*.json into the shared local schema."""
import hashlib
import re
from pathlib import Path

from .storage import read_json, write_json


def import_playlists(files, state):
    playlists = []
    skipped = 0
    names = {}
    for path in files:
        data = read_json(path)
        if not isinstance(data, dict) or not isinstance(data.get("playlists"), list):
            raise ValueError(f"Expected Spotify Playlist JSON in {path}")
        for source in data["playlists"]:
            if "name" not in source or not isinstance(source.get("items"), list):
                raise ValueError(f"Invalid playlist in {path}")
            name = source["name"]
            names[name] = names.get(name, 0) + 1
            uid = hashlib.sha256(name.encode()).hexdigest()[:16]
            tracks = []
            for item in source["items"]:
                song = item.get("track")
                if not song:
                    skipped += 1
                    continue
                uri = song.get("trackUri") or song.get("trackUrl") or ""
                match = re.search(r"track[:/]([a-zA-Z0-9]{22})(?:[?#]|$)", uri)
                tracks.append(dict(spotify_id=match[1] if match else None,
                                   title=song.get("trackName"), album=song.get("albumName"),
                                   artists=[song.get("artistName") or ""], added_at=item.get("addedDate")))
            playlists.append(dict(spotify_id=f"export-{uid}-{names[name]}", name=name, tracks=tracks))
    if not playlists:
        raise ValueError("No exported playlists")
    path = Path(state) / "export.json"
    write_json(path, dict(playlists=playlists, skipped=skipped))
    print(f"Imported {len(playlists)} playlists, skipped {skipped} non-track entries")
    return path
