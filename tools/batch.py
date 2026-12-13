"""Run or resume a local recording batch without model calls."""
import argparse
import fcntl
from pathlib import Path
import shutil
import subprocess
import time

from music_sync.storage import read_json, write_json
from session import capture, InterruptedPlayback
from render import digest, render
from confirm import compare_takes
from report import generate


def confirmed(root, uri):
    for prev in sorted(root.glob("*/record.json"), reverse=True):
        info = read_json(prev)
        audio = prev.parent/"review.flac"
        # Legacy exports lack a decision marker. Keep completed jobs resumable.
        if info.get("decision", "legacy") not in ("accepted", "legacy"):
            continue
        if info["uri"] == uri and audio.exists() and digest(audio) == info["sha256"]:
            return info, audio
    return None


def take(track, dest, strict, candidates):
    capture(track, dest)
    info = render(track, dest, pending=True)
    path = dest/"review.flac"
    comparisons = []
    if strict or info["flags"]:
        for previous in reversed(candidates):
            check = compare_takes(previous, path)
            comparisons.append(dict(check, attempt=previous.parent.name))
            if check["match"]:
                break
        info["comparisons"] = comparisons
        if not comparisons or not comparisons[-1]["match"]:
            candidates.append(path)
            write_json(dest/"record.json", info)
            return None
    info["decision"] = "accepted"
    info["mode"] = "strict" if comparisons else "standard"
    write_json(dest/"record.json", info)
    return info


def batch(folder):
    plan = read_json(folder/"plan.json")
    entries = plan["entries"]
    index = {}
    for t in entries:
        index.setdefault(t["spotify_uri"], t)
    results = {}
    for uri in index:
        key = uri.split(":")[-1]
        if not key.isascii() or not key.isalnum() or len(key) != 22:
            raise ValueError("Invalid track ID")
        existing = confirmed(folder/key, uri)
        if existing:
            info, audio = existing
            results[uri] = dict(info, file=str(audio.relative_to(folder)))
    playlist = folder/"review.m3u8"

    def save():
        write_json(folder/"progress.json", results)
        lines = ["#EXTM3U"]
        for t in entries:
            item = results.get(t["spotify_uri"], {})
            if "file" in item:
                lines.append(item["file"])
        playlist.write_text("\n".join(lines)+"\n")

        generate(folder, plan, results, verify=False)

    save()
    for i, (uri, t) in enumerate(index.items(), 1):
        if (folder/"STOP").exists():
            return 2
        key = uri.split(":")[-1]
        if uri in results:
            continue
        root = folder/key
        root.mkdir(exist_ok=True)
        candidates = []
        marker = root/"strict.json"
        strict = marker.exists()
        for attempt in range(1, 4):
            if (folder/"STOP").exists():
                return 2
            print(time.strftime("%T"), i, t["title"], "attempt", attempt, flush=True)
            if shutil.disk_usage(folder).free < t["duration_ms"]*800+500_000_000:
                raise OSError("Insufficient free space")
            dest = root/str(time.time_ns())
            dest.mkdir()
            results[uri] = dict(status="running", attempt=attempt, strict=strict)
            save()
            try:
                info = take(t, dest, strict, candidates)
            except InterruptedPlayback as exc:
                results[uri] = dict(status="interrupted", error=str(exc), attempt=attempt)
                write_json(dest/"error.json", results[uri])
                print("stopped", exc, flush=True)
                save()
                return 2
            except (RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                reason = str(exc)
                write_json(dest/"error.json", dict(error=reason))
            else:
                if info is not None:
                    results[uri] = dict(info, attempt=attempt,
                                        file=str((dest/"review.flac").relative_to(folder)))
                    print("saved", info["mode"], info["flags"], flush=True)
                    save()
                    break
                reason = "Waiting for a matching full take"
            strict = True
            write_json(marker, dict(reason=reason))
            results[uri] = dict(status="failed" if attempt == 3 else "retrying",
                                error=reason, attempt=attempt)
            print(results[uri]["status"], reason, flush=True)
            save()
            if attempt < 3:
                time.sleep(5*attempt)
    summary = generate(folder, plan, results)
    print("Quality report", folder/"quality-report.html", summary, flush=True)
    return int(summary["integrity"].get("ok", 0) != len(index)
               or summary["playlist_order"] != "ok")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    args = cli.parse_args()
    with open("state/record.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raise SystemExit(batch(args.folder))
