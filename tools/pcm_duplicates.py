"""Verify FLAC header matches by decoding the complete PCM streams."""
import argparse
from collections import defaultdict
from pathlib import Path

from music_sync.output import compare
from music_sync.storage import read_json, write_json


def verify(inventory, output):
    groups = defaultdict(list)
    for t in inventory["tracks"]:
        if t.get("stream_md5"):
            groups[tuple(t[k] for k in ("stream_md5", "bit_depth", "sample_rate", "channels"))].append(t)
    rows = []
    for group in groups.values():
        if len(group) < 2:
            continue
        first, *copies = sorted(group, key=lambda t: t["source_path"])
        for copy in copies:
            paths = [first["source_path"], copy["source_path"]]
            try:
                for record in (first, copy):
                    stat = Path(record["source_path"]).stat()
                    if [stat.st_size, stat.st_mtime_ns] != record["stamp"]:
                        raise ValueError("File changed after inventory")
                result = compare(*paths)
            except (OSError, ValueError) as error:
                result = dict(equal=None, error=str(error))
            rows.append(dict(paths=paths, **result))
    write_json(output, rows)
    print(len(rows), "pairs,", sum(r["equal"] is True for r in rows), "identical")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inventory", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    verify(read_json(args.inventory), args.output)
