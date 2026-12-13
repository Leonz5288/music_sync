"""Run or resume a local recording batch without model calls."""
import argparse
import fcntl
from pathlib import Path
import shutil
import time

from music_sync.storage import read_json, write_json
from session import capture, InterruptedPlayback
from render import digest, render


def batch(folder):
    entries = read_json(folder/"plan.json")["entries"]
    index = {}
    for t in entries:
        index.setdefault(t["spotify_uri"], t)
    results = {}
    playlist = folder/"review.m3u8"

    def save():
        write_json(folder/"progress.json", results)
        lines = ["#EXTM3U"]
        for t in entries:
            item = results.get(t["spotify_uri"], {})
            if "file" in item:
                lines.append(item["file"])
        playlist.write_text("\n".join(lines)+"\n")

    for i, (uri, t) in enumerate(index.items(), 1):
        if (folder/"STOP").exists():
            return 2
        key = uri.split(":")[-1]
        if not key.isascii() or not key.isalnum() or len(key) != 22:
            raise ValueError("Invalid track ID")
        root = folder/key
        root.mkdir(exist_ok=True)
        print(time.strftime("%T"), i, t["title"], flush=True)
        for prev in sorted(root.glob("*/record.json")):
            info = read_json(prev)
            audio = prev.parent/"review.flac"
            if info["uri"] == uri and audio.exists() and digest(audio) == info["sha256"]:
                results[uri] = dict(info, file=str(audio.relative_to(folder)))
                break
        if uri in results:
            save()
            continue
        for attempt in range(2):
            if shutil.disk_usage(folder).free < t["duration_ms"]*800+500_000_000:
                raise OSError("Insufficient free space")
            dest = root/str(time.time_ns())
            dest.mkdir()
            results[uri] = dict(status="running", attempt=attempt+1)
            save()
            try:
                capture(t, dest)
                info = render(t, dest)
                results[uri] = dict(info, file=str((dest/"review.flac").relative_to(folder)))
                save()
                print("saved", info["flags"], flush=True)
                break
            except Exception as exc:
                print(type(exc).__name__, str(exc), flush=True)
                results[uri] = dict(status="failed", error=str(exc))
                write_json(dest/"error.json", results[uri])
                save()
                if isinstance(exc, InterruptedPlayback) or i == 1 and attempt:
                    return 2
                time.sleep(2)
    return int(any("file" not in item for item in results.values()))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    args = cli.parse_args()
    with open("state/record.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raise SystemExit(batch(args.folder))
