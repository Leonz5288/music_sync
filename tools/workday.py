"""Run one numbered recording plan, resuming only that job."""
import argparse
import os
from pathlib import Path
import re
import sys

from music_sync.storage import read_json


def job_status(folder, job):
    report = read_json(folder/"quality-report.json", {})
    stats = report.get("summary", {})
    total = len({t["spotify_uri"] for t in job["entries"]})
    if not total or stats.get("unique") != total or stats.get("playlist_order") != "ok":
        return "pending"
    verified = stats.get("integrity", {}).get("ok", 0)
    if verified == total:
        return "complete"
    held = stats.get("statuses", {}).get("quarantined", 0)
    if held and verified + held == total:
        return "review"
    return "pending"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("number", nargs="?", type=int, help="Defaults to the first unfinished chunk")
    cli.add_argument("--status", action="store_true", help="Print the schedule without playing")
    cli.add_argument("--retry-failed", action="store_true",
                     help="Include jobs and tracks held for review")
    args = cli.parse_args()
    folders = sorted((d.parent for d in (args.plan/"chunks").glob("*/plan.json")
                      if re.fullmatch("[0-9]+", d.parent.name)), key=lambda p:int(p.name))
    if not folders:
        cli.error("No recording plans found")
    selected = None
    for folder in folders:
        job = read_json(folder/"plan.json")
        status = job_status(folder, job)
        if args.status:
            print(folder.name, len(job["entries"]), round(job["duration_ms"]/3600000, 2),
                  "hours", status)
        eligible = status == "pending" or (args.retry_failed and status == "review")
        if selected is None and eligible and args.number in (None, int(folder.name)):
            selected = folder
    if args.status:
        return
    if selected is None:
        print("No eligible job. See --status and use --retry-failed for review jobs.")
        return
    print("Running one chunk:", selected, flush=True)
    os.execvp("caffeinate", ["caffeinate", "-i", sys.executable, "-u",
                             str(Path(__file__).with_name("batch.py")), str(selected)]
              + (["--retry-failed"] if args.retry_failed else []))


if __name__ == "__main__":
    main()
