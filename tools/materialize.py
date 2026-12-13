"""Copy one canonical file per manifest path to a fresh portable library."""
import argparse
from pathlib import Path
import shutil

from music_sync.storage import read_json
from render import digest


def materialize(plan, destination):
    manifest = read_json(plan/"manifest.json")
    destination.mkdir(parents=True, exist_ok=False)
    if shutil.disk_usage(destination).free < manifest["summary"]["bytes"]:
        raise OSError("Not enough space for this library")
    for path, rel in manifest["paths"].items():
        source = Path(path)
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise ValueError(rel)
        meta = manifest["media"][path]
        st = source.stat()
        if [st.st_size, st.st_mtime_ns] != meta["stamp"]:
            raise ValueError(f"Source changed: {source}")
        out = destination/rel
        out.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as a, out.open("xb") as b:
            shutil.copyfileobj(a, b, 1024*1024)
        if digest(out) != (meta.get("sha256") or digest(source)):
            raise IOError(f"Copy verification failed: {out}")
    for playlist in (plan/"Library"/"Playlists").glob("*.m3u8"):
        for line in playlist.read_text().splitlines()[1:]:
            if not (destination/"Playlists"/line).resolve().is_file():
                raise IOError(f"Unresolved reference {line}")
    shutil.copytree(plan/"Library"/"Playlists", destination/"Playlists")
    print("Verified", len(manifest["paths"]), "files in", destination)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    materialize(args.plan, args.destination)
