"""Prepare a new generation of the library and recording plans, without playback."""
import argparse
from collections import Counter
from pathlib import Path

from chunks import schedule
from fingerprint import inspect
from identity import alternate_ids
from layout import layout, build
from merge_preview import table
from music_sync.storage import read_json, write_json
from reconcile import reconcile
from preference import prefer


def prepare(root, output, batches, hours, spotify_snapshot=None):
    if output.exists():
        raise FileExistsError("Use a new output folder to preserve active plans")
    state = reconcile(root, batches, spotify_snapshot)
    groups = state["groups"]
    links = [g["candidates"]+g["captures"] for g in groups]
    scores = inspect(state["media"], links, [], root/"fingerprints.json")
    output.mkdir(parents=True)
    table(output/"fingerprints.csv", ["A","B","相关度","相似","错误"], (
        [*r["paths"], str(r.get("scores", [])), r.get("similar"), r.get("error")] for r in scores))
    prefer(state, root, scores, output)
    summary = schedule(state, output/"chunks", hours)
    historical = {t["spotify_id"]: t for batch in batches
                  for t in read_json(batch/"plan.json", {}).get("entries", [])}

    def describe(tid):
        t = state["tracks"].get(tid, historical.get(tid, {}))
        return [tid, ", ".join(t.get("artists", [])), t.get("title"), t.get("isrc"), t.get("duration_ms")]

    columns = ["Spotify ID", "歌手", "曲名", "ISRC", "毫秒"]
    table(output/"alternate-ids.csv", ["处理", "依据"] + [c+n for n in "AB" for c in columns],
          ([status, reason, *describe(a), *describe(b)]
           for status, a, b, reason in alternate_ids(state)))
    paths, genres = layout(state, output)
    ready = build(state, output, paths)
    table(output/"review.csv", ["原因","ID","歌手","曲名","候选路径"], (
        [g["status"], " / ".join(g["ids"]), ", ".join(t["artists"]), t["title"],
         "\n".join(g["candidates"])] for g in groups
        if g["status"] in ("review","local","invalid","path_inferred")
        for t in [state["tracks"][g["ids"][0]]]))
    table(output/"recordings.csv", ["代表 ID","合并 ID","歌手","曲名","状态","选定文件","录制批次"], (
        [g["ids"][0], " / ".join(g["ids"][1:]), ", ".join(t["artists"]), t["title"],
         g["status"], g["source"], g.get("chunk")] for g in groups
        for t in [state["tracks"][g["ids"][0]]]))
    summary.update(files=len(paths), genres=genres, references=ready,
                   playlist_positions=sum(len(p["ids"]) for p in state["playlists"]),
                   bytes=sum(state["media"][p]["stamp"][0] for p in paths),
                   recordings=len(groups), grouped_ids=len(state["tracks"])-len(groups),
                   groups=Counter(g["status"] for g in groups),
                   fingerprint_pairs=len(scores), similar=sum(bool(r.get("similar")) for r in scores),
                   fingerprint_errors=sum("error" in r for r in scores))
    write_json(output/"manifest.json", dict(state, paths=paths, summary=summary))
    write_json(output/"summary.json", summary)
    print(summary)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("batches", nargs="*", type=Path)
    cli.add_argument("--hours", type=float, default=8)
    cli.add_argument("--spotify-snapshot", type=Path,
                     help="Use a fresh owned snapshot with an existing device inventory")
    args = cli.parse_args()
    prepare(args.root, args.output, args.batches, args.hours, args.spotify_snapshot)
