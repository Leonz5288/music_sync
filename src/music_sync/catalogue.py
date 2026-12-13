"""Index ordered playlist membership separately from track identities."""
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from .library import normalise_text, isrc_key
from .storage import read_json, write_json


def artist_key(value):
    return normalise_text(value).replace("樂團", "乐团")


def candidates(tracks, device):
    by_code, by_title = defaultdict(list), defaultdict(list)
    for row in device:
        if code := isrc_key(row.get("isrc")):
            by_code[code].append(row)
        if row.get("title"):
            by_title[normalise_text(row["title"])].append(row)
    for key, song in tracks.items():
        code = isrc_key(song.get("isrc"))
        title = normalise_text(song.get("title"))
        artist = artist_key((song.get("artists") or [""])[0])
        duration = song.get("duration_ms")
        exact = by_code.get(code, [])
        paths, conflicts = [], []
        for row in exact or by_title.get(title, []):
            local = isrc_key(row.get("isrc"))
            performers = (row.get("artist") or "").split(", ")
            close = duration and abs(1000 * row["duration_seconds"] - duration) <= 2000
            same_artist = artist and artist == artist_key(performers[0])
            if not exact and not same_artist:
                continue
            if (code and local and local != code) or not close or not same_artist or (
                    title != normalise_text(row["title"])):
                conflicts.append(row["source_path"])
            else:
                paths.append(row["source_path"])
        status = "missing"
        if len(paths) == 1:
            status = "isrc" if exact else "metadata"
        elif paths or conflicts:
            status = "review"
        yield dict(id=key, status=status, title=song.get("title"), artists=song.get("artists"),
                   candidates=paths, conflicts=conflicts)


def index(state, snapshot_path=None):
    state = Path(state)
    snapshot = read_json(snapshot_path or state / "spotify-library.json")
    if not snapshot or not snapshot.get("playlists"):
        raise ValueError("Supply a nonempty playlist snapshot or run spotify-sync")
    state.mkdir(parents=True, exist_ok=True)
    tracks, entries, playlists = {}, [], []
    for playlist in snapshot["playlists"]:
        pid = playlist["spotify_id"]
        playlists.append((pid, playlist["name"], bool(playlist.get("stale"))))
        for pos, t in enumerate(playlist["tracks"], 1):
            key = t.get("spotify_id") or f"unresolved:{pid}:{pos}"
            tracks.setdefault(key, t)
            entries.append((pid, pos, key, t.get("added_at")))
    codes = defaultdict(list)
    for key, t in tracks.items():
        if code := isrc_key(t.get("isrc")):
            codes[code].append(key)
    device = read_json(state / "device.json")
    matches = list(candidates(tracks, device["tracks"])) if device else []
    counts = Counter(r["status"] for r in matches)
    summary = dict(playlists=len(playlists), entries=len(entries), unique=len(tracks),
                   repeated=len(entries)-len(tracks), matches=dict(counts),
                   stale=sum(p[2] for p in playlists),
                   unavailable=len(snapshot.get("unavailable_playlists", [])))
    with closing(sqlite3.connect(state / "catalogue.db")) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS playlists(id TEXT PRIMARY KEY, name TEXT, stale INTEGER);
            CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY, metadata TEXT);
            CREATE TABLE IF NOT EXISTS entries(playlist TEXT, position INTEGER, track TEXT,
                added_at TEXT, PRIMARY KEY(playlist, position));
            CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, generated INTEGER, changes TEXT);
        """)
        old = {r[0] for r in db.execute("SELECT id FROM tracks")}
        before = defaultdict(list)
        for pid, key in db.execute("SELECT playlist, track FROM entries ORDER BY position"):
            before[pid].append(key)
        after = defaultdict(list)
        for pid, _, key, _ in entries:
            after[pid].append(key)
        changes = dict(added=sorted(tracks.keys() - old), removed=sorted(old - tracks.keys()),
                       changed_order_or_contents=sorted(p for p in before.keys() | after.keys()
                                                        if before.get(p) != after.get(p)))
        db.execute("DELETE FROM entries")
        db.execute("DELETE FROM playlists")
        db.execute("DELETE FROM tracks")
        db.executemany("INSERT INTO playlists VALUES(?,?,?)", playlists)
        db.executemany("INSERT INTO entries VALUES(?,?,?,?)", entries)
        db.executemany("INSERT INTO tracks VALUES(?,?)",
                       ((k, json.dumps(v, ensure_ascii=False)) for k, v in tracks.items()))
        db.execute("INSERT INTO history(generated,changes) VALUES(?,?)",
                   (int(time.time()), json.dumps(changes)))
    report = dict(summary=summary, changes=changes, matches=matches,
                  shared_isrc={c: ids for c, ids in codes.items() if len(ids) > 1})
    write_json(state / "matching.json", report)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(state / "matching.json")
