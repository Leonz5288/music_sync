"""Join ordered playlist entries, local review exports and player metadata read-only."""
import argparse
from collections import Counter, defaultdict
import csv
import re
from pathlib import Path

from music_sync.library import isrc_key, normalise_text
from music_sync.storage import read_json, write_json
from render import digest


def table(path, columns, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["'"+v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                             for v in row])


def preview(root, batches):
    inventory = read_json(root/"device.json")
    snapshot = read_json(root/"spotify-library.json")
    matches = read_json(root/"matching.json")
    media = {t["source_path"]: t for t in inventory["tracks"]}
    pairs = read_json(root/"pcm.json")
    copies = {r["paths"][1]: r["paths"][0] for r in pairs if r["equal"] is True}
    exports = defaultdict(list)
    for batch in batches:
        for item in read_json(batch/"quality-report.json")["tracks"]:
            if item["status"] != "exported" or item.get("integrity") != "ok":
                continue
            path = batch/item["file"]
            if path.is_file() and digest(path) == item["sha256"]:
                exports[item["uri"]].append(dict(path=str(path.resolve()), quality=item["quality"],
                                                  flags=item["flags"]))
    tracks, refs, lists = {}, [], []
    for playlist in snapshot["playlists"]:
        pid = playlist["spotify_id"]
        keys = []
        for pos, t in enumerate(playlist["tracks"], 1):
            key = t.get("spotify_id") or f"unresolved:{pid}:{pos}"
            tracks.setdefault(key, t)
            refs.append((pid, playlist["name"], pos, key))
            keys.append(key)
        lists.append((pid, playlist["name"], len(keys), len(set(keys))))
    if set(tracks) != {m["id"] for m in matches["matches"]}:
        raise ValueError("Re-index the current snapshot before previewing")
    freq = Counter(r[3] for r in refs)
    out = {}
    for m in matches["matches"]:
        key = m["id"]
        t = tracks[key]
        targets = sorted({copies.get(p, p) for p in m["candidates"]})
        if not t.get("spotify_id"):
            status = "local_or_unresolved"
        elif m["conflicts"] or len(targets) > 1:
            status = "review"
        elif len(targets) == 1:
            status = "pcm_group" if len(m["candidates"]) > 1 else m["status"]
        else:
            status = "unmatched"
        code = isrc_key(t.get("isrc"))
        out[key] = dict(m, status=status, references=freq[key], isrc=code,
                        same_isrc=matches["shared_isrc"].get(code, []),
                        playback_seconds=(t.get("duration_ms") or 0)/1000,
                        exports=exports.get(t.get("spotify_uri"), []))
    # Filename-only evidence can suggest review, never a merge.
    untagged = [t for t in media.values() if not (t.get("title") and t.get("artist"))]
    filenames = [(t, normalise_text(re.sub(r"-----.*$", "", Path(t["source_path"]).stem)))
                 for t in untagged]
    links = defaultdict(list)
    for key, r in out.items():
        if r["status"] in ("isrc", "metadata", "pcm_group"):
            path = r["candidates"][0]
            links[copies.get(path, path)].append(key)
        if r["status"] != "unmatched":
            continue
        title = normalise_text(r["title"])
        hints = [t["source_path"] for t, stem in filenames if len(title) >= 2
                 and (" "+stem).endswith(" "+title)
                 and abs(t["duration_seconds"]-r["playback_seconds"]) <= 2]
        if hints:
            r["filename_hints"] = hints
    table(root/"filename-review.csv", ["ID","曲名","歌手","仅文件名和时长相符"], (
        [key, r["title"], ", ".join(r["artists"]), path] for key, r in out.items()
        for path in r.get("filename_hints", [])))
    table(root/"shared-files.csv", ["设备路径","Spotify IDs","曲名","ISRC"], (
        [path, " / ".join(ids), " / ".join(out[k]["title"] for k in ids),
         " / ".join(out[k]["isrc"] or "—" for k in ids)] for path, ids in links.items() if len(ids)>1))
    counts = Counter(r["status"] for r in out.values())
    pending = [r for r in out.values() if r["status"] == "unmatched" and not r["exports"]]
    summary = dict(playlists=len(lists), entries=len(refs), keys=len(out),
                   spotify_ids=len(out)-counts["local_or_unresolved"], repeated=len(refs)-len(out),
                   cross_playlist_ids=sum(v > 1 for v in Counter(
                       key for pid, key in {(r[0], r[3]) for r in refs}).values()),
                   within_playlist_repeats=sum(n-u for _, _, n, u in lists),
                   statuses=dict(counts), shared_isrc_groups=len(matches["shared_isrc"]),
                   export_overlap=dict(Counter(r["status"] for r in out.values() if r["exports"])),
                   unmatched_without_export=len(pending),
                   unmatched_hours=round(sum(r["playback_seconds"] for r in pending)/3600, 2),
                   unique_candidate_files=len(links), shared_files=sum(len(v)>1 for v in links.values()),
                   filename_hints=sum(bool(r.get("filename_hints")) for r in out.values()),
                   player_files=len(media), player_bytes=sum(t["stamp"][0] for t in media.values()),
                   insufficient_tags=sum(not (t.get("title") and t.get("artist")) for t in media.values()),
                   identical_pcm_pairs=len(copies), duplicate_bytes=sum(media[p]["stamp"][0] for p in copies),
                   errors=inventory["errors"], unavailable=snapshot["unavailable_playlists"])
    write_json(root/"preview.json", dict(summary=summary, tracks=out, entries=refs))
    table(root/"playlists.csv", ["ID","歌单","条目","唯一键"], lists)
    table(root/"tracks.csv", ["Spotify ID","曲名","歌手","引用数","匹配","ISRC","同码ID数","设备候选","冲突","本地录音"], (
        [k, r["title"], ", ".join(r["artists"]), r["references"], r["status"], r["isrc"],
         len(r["same_isrc"]), "\n".join(r["candidates"]), "\n".join(r["conflicts"]),
         "\n".join(e["path"] for e in r["exports"])] for k,r in out.items()))
    table(root/"duplicates.csv", ["文件 A","文件 B","PCM 相同","B 字节数"], (
        [*r["paths"], r["equal"], media[r["paths"][1]]["stamp"][0]] for r in pairs))
    print(summary)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("batches", type=Path, nargs="*")
    args = cli.parse_args()
    preview(args.root, args.batches)
