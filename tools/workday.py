"""Run one numbered recording plan, resuming only that job."""
import argparse
import os
from pathlib import Path
import re
import sys

from music_sync.storage import read_json


def complete(folder):
    report = read_json(folder/"quality-report.json", {})
    stats = report.get("summary", {})
    return (stats.get("unique", 0) > 0 and stats.get("integrity", {}).get("ok") == stats["unique"]
            and stats.get("playlist_order") == "ok")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("number", nargs="?", type=int, help="Defaults to the first unfinished chunk")
    cli.add_argument("--status", action="store_true", help="Print the schedule without playing")
    args = cli.parse_args()
    folders = sorted((d.parent for d in (args.plan/"chunks").glob("*/plan.json")
                      if re.fullmatch("[0-9]+", d.parent.name)), key=lambda p:int(p.name))
    if not folders:
        cli.error("No recording plans found")
    selected = None
    for folder in folders:
        job = read_json(folder/"plan.json")
        done = complete(folder)
        if args.status:
            print(folder.name, len(job["entries"]), round(job["duration_ms"]/3600000, 2),
                  "hours", "complete" if done else "pending")
        if selected is None and not done and args.number in (None, int(folder.name)):
            selected = folder
    if args.status:
        return
    if selected is None:
        print("No unfinished job in selection")
        return
    print("Running one chunk:", selected, flush=True)
    os.execvp("caffeinate", ["caffeinate", "-i", sys.executable, "-u",
                             str(Path(__file__).with_name("batch.py")), str(selected)])


if __name__ == "__main__":
    main()
