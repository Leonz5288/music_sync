"""Re-export an existing batch without playback or changing earlier files."""
import argparse
from pathlib import Path

from music_sync.storage import read_json, write_json
from render import render
from report import generate


def recut(source, output):
    plan = read_json(source/"plan.json")
    entries = plan["entries"]
    previous = read_json(source/"progress.json")
    output.mkdir(parents=True, exist_ok=False)
    write_json(output/"plan.json", plan)
    results = {}
    lines = ["#EXTM3U"]
    for i, track in enumerate(entries, 1):
        uri = track["spotify_uri"]
        if uri not in results:
            old = previous[uri]
            folder = (source/old["file"]).parent.resolve()
            if not folder.is_relative_to(source.resolve()) or old["uri"] != uri:
                raise ValueError("Invalid source reference")
            dest = output/f"{i:02}"
            dest.mkdir()
            info = render(track, folder, dest)
            shift = (info["offset"]-old["offset"])/48000
            results[uri] = dict(info, file=f"{i:02}/review.flac", title=track["title"],
                                original=old["file"], shift_seconds=shift)
            print(i, track["title"], round(shift, 5), info["flags"], flush=True)
            write_json(output/"progress.json", results)
        lines.append(results[uri]["file"])
    (output/"review.m3u8").write_text("\n".join(lines)+"\n", encoding="utf-8")
    generate(output, plan, results)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    recut(args.source, args.output)
