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


def take(track, dest):
    capture(track, dest)
    info = render(track, dest, pending=True)
    info.update(decision="accepted", mode="standard")
    write_json(dest/"record.json", info)
    return info


def recover_pending(track, root):
    # Re-render old complete takes from RAW, keeping the old exports untouched.
    for prev in sorted(root.glob("*/record.json"), reverse=True):
        info = read_json(prev)
        source = prev.parent
        if info.get("decision") != "pending" or info.get("uri") != track["spotify_uri"]:
            continue
        if not all((source/name).is_file() for name in ("audio.raw", "timeline.json")):
            continue
        dest = root/str(time.time_ns())
        dest.mkdir()
        for name in ("audio.raw", "timeline.json", "playing-quality.json"):
            if (source/name).is_file():
                (dest/name).hardlink_to(source/name)
        try:
            result = render(track, dest, pending=True)
        except (RuntimeError, ValueError) as exc:
            write_json(dest/"error.json", dict(error=str(exc)))
            continue
        result.update(decision="accepted", mode="standard", recovered_from=source.name)
        write_json(dest/"record.json", result)
        print("Recovered", track["title"], result["flags"], flush=True)
        return result, dest/"review.flac"
    return None


def queue(index, results, retry_failed=False):
    fresh, unfinished, failed = [], [], []
    for i, (uri, track) in enumerate(index.items(), 1):
        item = results.get(uri, {})
        if "file" in item:
            continue
        row = (i, uri, track)
        if item.get("status") == "quarantined":
            if retry_failed:
                failed.append(row)
        elif item:
            unfinished.append(row)
        else:
            fresh.append(row)
    return fresh + unfinished + failed


def batch(folder, recover_only=False, retries=5, retry_failed=False):
    max_attempts = retries+1
    plan = read_json(folder/"plan.json")
    entries = plan["entries"]
    index = {}
    for t in entries:
        index.setdefault(t["spotify_uri"], t)
    previous = read_json(folder/"progress.json", {})
    results = {}
    for uri in index:
        key = uri.split(":")[-1]
        if not key.isascii() or not key.isalnum() or len(key) != 22:
            raise ValueError("Invalid track ID")
        existing = confirmed(folder/key, uri) or recover_pending(index[uri], folder/key)
        if existing:
            info, audio = existing
            results[uri] = dict(info, file=str(audio.relative_to(folder)))
            if previous.get(uri, {}).get("file") == results[uri]["file"]:
                results[uri]["attempt"] = previous[uri].get("attempt")
        elif uri in previous and "file" not in previous[uri]:
            results[uri] = previous[uri]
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
    if recover_only:
        print(generate(folder, plan, results))
        return 0
    for i, uri, t in queue(index, results, retry_failed):
        if (folder/"STOP").exists():
            return 2
        key = uri.split(":")[-1]
        root = folder/key
        root.mkdir(exist_ok=True)
        for attempt in range(1, max_attempts+1):
            if (folder/"STOP").exists():
                return 2
            print(time.strftime("%T"), i, t["title"], "attempt", attempt, flush=True)
            if shutil.disk_usage(folder).free < t["duration_ms"]*800+500_000_000:
                raise OSError("Insufficient free space")
            dest = root/str(time.time_ns())
            dest.mkdir()
            results[uri] = dict(status="running", attempt=attempt)
            save()
            try:
                info = take(t, dest)
            except (InterruptedPlayback, KeyboardInterrupt) as exc:
                results[uri] = dict(status="interrupted", error=str(exc), attempt=attempt)
                write_json(dest/"error.json", results[uri])
                print("stopped", exc, flush=True)
                save()
                return 2
            except (RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                reason = str(exc)
                write_json(dest/"error.json", dict(error=reason))
            else:
                results[uri] = dict(info, attempt=attempt,
                                    file=str((dest/"review.flac").relative_to(folder)))
                print("saved", info["mode"], info["flags"], flush=True)
                save()
                break
            results[uri] = dict(status="quarantined" if attempt == max_attempts else "retrying",
                                error=reason, attempt=attempt)
            print(results[uri]["status"], reason, flush=True)
            save()
            if attempt < max_attempts:
                time.sleep(5*attempt)
    summary = generate(folder, plan, results)
    print("Quality report", folder/"quality-report.html", summary, flush=True)
    return int(summary["integrity"].get("ok", 0) != len(index)
               or summary["playlist_order"] != "ok")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--recover-only", action="store_true",
                     help="Restore completed takes and reports without starting Spotify")
    cli.add_argument("--retry-failed", action="store_true",
                     help="Include quarantined tracks at the end of this run")
    cli.add_argument("--retries", type=int, default=5,
                     help="Additional attempts per failed track (default 5)")
    args = cli.parse_args()
    if args.retries < 0:
        cli.error("--retries must be nonnegative")
    with open("state/record.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raise SystemExit(batch(args.folder, args.recover_only, args.retries, args.retry_failed))
