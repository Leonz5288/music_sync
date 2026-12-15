"""Command line entry point."""

from __future__ import print_function

import argparse
import os
import sys

from .library import LibraryError, build_from_state, scan_to_state
from .inventory import inventory
from .catalogue import index
from .quality import QualityAnalysisError, analyse_to_report
from .spotify import DEFAULT_SCOPES, SpotifyError, login, sync_catalogue


def _client_id(value):
    return value or os.environ.get("SPOTIFY_CLIENT_ID")


def build_parser():
    parser = argparse.ArgumentParser(prog="music-sync")
    parser.add_argument("--state-dir", default="state", help="Local metadata/token directory (default: state)")
    subcommands = parser.add_subparsers(dest="command")
    subcommands.add_parser("verify-duplicates", help="Compare all FLAC duplicate candidates from audit.json")
    exported = subcommands.add_parser("import-playlists", help="Index Spotify Account Data playlist JSON")
    exported.add_argument("files", nargs="+")
    subcommands.add_parser("output-info", help="Inspect macOS default audio output")
    compare_cmd = subcommands.add_parser("compare", help="Compare aligned local PCM samples")
    compare_cmd.add_argument("files", nargs=2)
    catalogue = subcommands.add_parser("index", help="Deduplicate playlists and match the device inventory")
    catalogue.add_argument("--snapshot", help="Import an existing metadata snapshot")
    device = subcommands.add_parser("inventory", help="Read device tags without copying audio")
    device.add_argument("root", nargs="?", default="/Volumes/WALKMAN/MUSIC")
    audit_cmd = subcommands.add_parser("audit", help="Screen FLAC files in the current inventory")
    audit_cmd.add_argument("--folder", default="FLAC music/Spotify")
    audit_cmd.add_argument("--full", action="store_true", help="Also decode all frames and verify available MD5 values")

    sign_in = subcommands.add_parser("spotify-login", help="Authorize Spotify metadata access with OAuth PKCE")
    sign_in.add_argument("--client-id", help="Spotify application client ID; defaults to SPOTIFY_CLIENT_ID")
    sign_in.add_argument("--redirect-uri", default="http://127.0.0.1:8765/callback")

    sync = subcommands.add_parser("spotify-sync", help="Save selected Spotify playlist metadata locally")
    sync.add_argument("--client-id", help="Spotify application client ID; defaults to SPOTIFY_CLIENT_ID")
    sync.add_argument("--playlist", action="append", default=[], help="Playlist ID to include; repeat as needed. Defaults to owned playlists and Liked Songs. Only owned playlists are eligible.")
    sync.add_argument("--liked-songs", action="store_true", help="Include Liked Songs even with an explicit playlist selection.")
    sync.add_argument("--refresh", action="store_true", help="Ignore cached playlist versions")

    scan = subcommands.add_parser("library-scan", help="Index an owned offline library without changing it")
    scan.add_argument("--library-root", required=True, help="Existing offline audio-library directory")

    build = subcommands.add_parser("library-build", help="Build a new canonical library and Spotify playlist reference view")
    build.add_argument("--scan", default=None, help="Path to offline-library.json (default: STATE_DIR/offline-library.json)")
    build.add_argument("--spotify-snapshot", default=None, help="Path to spotify-library.json (default: STATE_DIR/spotify-library.json when present)")
    build.add_argument("--output-root", default="managed-library", help="A new output directory; it must not already exist")
    build.add_argument("--materialize", choices=("hardlink", "copy"), default="hardlink", help="How canonical files are materialized (default: hardlink)")
    build.add_argument("--quality-report", default=None, help="Optional quality-report.json; suspected files are separated into their own folders")

    analyse = subcommands.add_parser("quality-analyze", help="Analyze a scanned library for evidence of false lossless or upsampled Hi-Res")
    analyse.add_argument("--scan", default=None, help="Path to offline-library.json (default: STATE_DIR/offline-library.json)")
    analyse.add_argument("--report", default=None, help="Output path (default: STATE_DIR/quality-report.json)")
    analyse.add_argument("--max-seconds", type=int, default=90, help="Maximum decoded seconds per file (default: 90)")
    analyse.add_argument("--ffmpeg", default="ffmpeg", help="ffmpeg executable name or path (default: ffmpeg)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    client_id = _client_id(getattr(args, "client_id", None))
    if args.command in ("spotify-login", "spotify-sync") and not client_id:
        parser.error("--client-id or SPOTIFY_CLIENT_ID is required")
    try:
        if args.command == "verify-duplicates":
            from .audit import verify_duplicates
            return int(verify_duplicates(args.state_dir))
        if args.command == "import-playlists":
            from .export import import_playlists
            index(args.state_dir, import_playlists(args.files, args.state_dir))
            return 0
        if args.command in ("output-info", "compare"):
            import json
            from .output import output_info, compare
            result = output_info() if args.command == "output-info" else compare(*args.files)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("equal", True) else 1
        if args.command == "index":
            index(args.state_dir, args.snapshot)
            return 0
        if args.command == "inventory":
            return int(inventory(args.root, args.state_dir))
        if args.command == "audit":
            from .audit import audit
            return int(audit(args.state_dir, args.folder, args.full))
        if args.command == "spotify-login":
            login(client_id, args.redirect_uri, args.state_dir, DEFAULT_SCOPES)
            print("Spotify metadata access saved in {0}.".format(os.path.abspath(args.state_dir)))
            return 0
        if args.command == "spotify-sync":
            path, snapshot = sync_catalogue(client_id, args.state_dir, args.playlist, args.liked_songs, args.refresh)
            index(args.state_dir, path)
            print("Saved {0} playlists and {1} tracks to {2}.".format(
                len(snapshot["playlists"]),
                sum(len(item["tracks"]) for item in snapshot["playlists"]),
                os.path.abspath(path),
            ))
            if snapshot["unavailable_playlists"]:
                print("Warning: {0} playlist(s) could not be read; see unavailable_playlists in the snapshot.".format(len(snapshot["unavailable_playlists"])), file=sys.stderr)
                return 1
            return 0
        if args.command == "library-scan":
            path, scan = scan_to_state(args.library_root, args.state_dir)
            print("Indexed {0} audio files ({1} unreadable) at {2}.".format(len(scan["tracks"]), len(scan["errors"]), os.path.abspath(path)))
            return 0
        if args.command == "library-build":
            scan_path = args.scan or os.path.join(args.state_dir, "offline-library.json")
            spotify_snapshot = args.spotify_snapshot
            if spotify_snapshot is None:
                candidate = os.path.join(args.state_dir, "spotify-library.json")
                spotify_snapshot = candidate if os.path.exists(candidate) else None
            catalogue, matches = build_from_state(scan_path, args.output_root, spotify_snapshot, args.materialize, args.quality_report)
            print("Built {0} canonical tracks ({1} duplicate source files) in {2}.".format(len(catalogue["canonical_tracks"]), len(catalogue["duplicates"]), os.path.abspath(args.output_root)))
            print("Spotify references: {0} matched, {1} unmatched.".format(sum(1 for item in matches if item["matched"]), sum(1 for item in matches if not item["matched"])))
            return 0
        if args.command == "quality-analyze":
            from .storage import read_json
            scan_path = args.scan or os.path.join(args.state_dir, "offline-library.json")
            report_path = args.report or os.path.join(args.state_dir, "quality-report.json")
            scan = read_json(scan_path)
            if not scan:
                raise QualityAnalysisError("Offline library scan does not exist: {0}".format(scan_path))
            path, report = analyse_to_report(scan, report_path, args.max_seconds, args.ffmpeg)
            verdicts = {}
            for item in report["tracks"]:
                verdicts[item["verdict"]] = verdicts.get(item["verdict"], 0) + 1
            print("Analyzed {0} tracks ({1} errors) at {2}.".format(len(report["tracks"]), len(report["errors"]), os.path.abspath(path)))
            print("Verdicts: {0}".format(", ".join("{0}={1}".format(name, count) for name, count in sorted(verdicts.items())) or "none"))
            return 0
    except (SpotifyError, LibraryError, QualityAnalysisError, OSError, ValueError) as error:
        print("Error: {0}".format(error), file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
