"""Reconcile a snapshot against read-only inventory and verified batch exports."""
from collections import defaultdict
import re
from pathlib import Path

from mutagen.flac import FLAC
from music_sync.storage import read_json
from identity import local, online_groups, identity, isrc_key, artist
from render import digest


def capture_key(t):
    code = isrc_key(t.get("isrc"))
    artists = tuple(artist(a) for a in t.get("artists", []))
    title = identity(t.get("title", ""), "")[1]
    if code and artists and all(artists) and title and t.get("duration_ms"):
        return code, artists, title, t.get("explicit")


def reconcile(root, batches, spotify_snapshot=None):
    inventory = read_json(root/"device.json")
    snapshot = read_json(spotify_snapshot or root/"spotify-library.json")
    account = snapshot.get("account_id")
    if not account or any(p["spotify_id"] != "liked-songs" and p.get("owner_id") != account
                          for p in snapshot["playlists"]):
        raise ValueError("Refresh spotify-sync and pass its owned snapshot with --spotify-snapshot")
    if snapshot.get("unavailable_playlists") or any(p.get("stale") for p in snapshot["playlists"]):
        raise ValueError("Use a complete playlist snapshot")
    copies = {r["paths"][1]:r["paths"][0] for r in read_json(root/"pcm.json") if r["equal"]}
    media, names, codes = {}, defaultdict(set), defaultdict(set)
    duets = defaultdict(set)
    for row in inventory["tracks"]:
        m = local(row)
        path = copies.get(m["path"], m["path"])
        if path == m["path"]:
            media[path] = m
        if m["isrc"]:
            codes[m["isrc"]].add(path)
        name = identity(m["title"], m["artist"].split(", ")[0])
        singers = re.split(r"\s*[&;]\s*", m["artist"])
        if len(singers) == 2 and all(singers):
            duets[name[1], tuple(sorted(map(artist, singers)))].add(path)
        if all(name):
            names[name].add(path)
    tracks, playlists = {}, []
    for p in snapshot["playlists"]:
        ids = []
        for i,t in enumerate(p["tracks"], 1):
            tid = t["spotify_id"] or f'unresolved:{p["spotify_id"]}:{i}'
            tracks.setdefault(tid, t)
            ids.append(tid)
        playlists.append(dict(name=p["name"], id=p["spotify_id"], ids=ids))
    exports = defaultdict(list)
    alternate = defaultdict(list)
    for batch in batches:
        planned = {t["spotify_uri"]: t for t in read_json(batch/"plan.json", {}).get("entries", [])}

        for item in read_json(batch/"quality-report.json")["tracks"]:
            if item["status"] != "exported" or item.get("integrity") != "ok":
                continue
            path = (batch/item["file"]).resolve()
            if not path.is_relative_to(batch.resolve()) or digest(path) != item["sha256"]:
                raise ValueError(f"Changed export {path}")
            if FLAC(path).get("spotify_uri") != [item["uri"]]:
                raise ValueError(f"Wrong export {path}")
            exports[item["uri"]].append((item, path))
            old = planned.get(item["uri"])
            if old and old["duration_ms"] == item["duration_ms"] and capture_key(old):
                alternate[capture_key(old)].append((item, path))
    groups = []
    for ids in online_groups(tracks):
        t = tracks[ids[0]]
        code = isrc_key(t.get("isrc"))
        name = identity(t["title"], (t["artists"] or [""])[0])
        duet = duets[name[1], tuple(sorted(map(artist, t["artists"])))]
        possible = names[name] | codes[code] | duet
        valid = []
        for path in sorted(possible):
            m = media[path]
            # Same release code and near-identical runtime can survive localized tags.
            same_code = bool(code and m["isrc"] == code)
            localized = (same_code and all(tracks[k].get("duration_ms") and
                         abs(m["ms"]-tracks[k]["duration_ms"]) <= 50 for k in ids)
                         and (identity(m["title"], m["artist"].split(", ")[0])[0] == name[0]
                              or identity(m["title"], "")[1] == name[1]))
            if (path not in names[name] and path not in duet and not localized) or (code and m["isrc"] and not same_code):
                continue
            if all(tracks[k].get("duration_ms") and abs(m["ms"]-tracks[k]["duration_ms"]) <= 2000
                   for k in ids):
                valid.append(path)
        exact = [path for path in valid if path in codes[code]]
        best = exact or valid
        chosen = best[0] if len(best) == 1 else None
        status = "isrc" if exact else "metadata"
        if chosen and media[chosen]["inferred"]:
            status = "path_inferred"
        if not chosen:
            # A different-length edit does not supply the requested recording.
            if possible and all(abs(media[p]["ms"]-(t.get("duration_ms") or 0)) > 30000 for p in possible):
                status = "missing"
            else:
                status = "review" if possible else "missing"
        recordings = []
        matches = [pair for k in ids for pair in exports.get(tracks[k].get("spotify_uri"), [])]
        if not matches:
            for item, path in alternate.get(capture_key(t), []):
                if all(capture_key(tracks[k]) == capture_key(t) and
                       abs(tracks[k]["duration_ms"] - item["duration_ms"]) <= 2000 for k in ids):
                    matches.append((item, path))
        for item, path in matches:
            st = path.stat()
            media[str(path)] = dict(path=str(path), title=t["title"], artist=t["artists"][0],
                album_artist=(t.get("album_artists") or t["artists"])[0], album=t["album"],
                genre=None, ms=t["duration_ms"], isrc=code, stamp=[st.st_size, st.st_mtime_ns],
                capture_uri=item["uri"], quality=item["quality"], flags=item["flags"], sha256=item["sha256"])
            recordings.append(str(path))
        if not chosen and recordings:
            chosen = recordings[0]
            status = "capture"
        if not t.get("spotify_id"):
            status = "local"
        groups.append(dict(ids=ids, source=chosen, status=status, candidates=sorted(possible), valid=valid,
                           captures=recordings))
    return dict(tracks=tracks, playlists=playlists, groups=groups, media=media,
                copies=copies, errors=inventory["errors"])
