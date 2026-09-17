"""Command line entry point."""

from __future__ import print_function

import argparse
import os
import sys

from .library import LibraryError, build_from_state, scan_to_state
from .spotify import DEFAULT_SCOPES, SpotifyError, login, sync_catalogue


def _client_id(value):
    return value or os.environ.get("SPOTIFY_CLIENT_ID")


def build_parser():
    parser = argparse.ArgumentParser(prog="music-sync")
    parser.add_argument("--state-dir", default="state", help="Local metadata/token directory (default: state)")
    subcommands = parser.add_subparsers(dest="command")

    sign_in = subcommands.add_parser("spotify-login", help="Authorize Spotify metadata access with OAuth PKCE")
    sign_in.add_argument("--client-id", help="Spotify application client ID; defaults to SPOTIFY_CLIENT_ID")
    sign_in.add_argument("--redirect-uri", default="http://127.0.0.1:8765/callback")

    sync = subcommands.add_parser("spotify-sync", help="Save selected Spotify playlist metadata locally")
    sync.add_argument("--client-id", help="Spotify application client ID; defaults to SPOTIFY_CLIENT_ID")
    sync.add_argument("--playlist", action="append", default=[], help="Playlist ID to include; repeat as needed. Defaults to all readable playlists.")
    sync.add_argument("--liked-songs", action="store_true", help="Also snapshot Spotify Liked Songs.")

    scan = subcommands.add_parser("library-scan", help="Index an owned offline library without changing it")
    scan.add_argument("--library-root", required=True, help="Existing offline audio-library directory")

    build = subcommands.add_parser("library-build", help="Build a new canonical library and Spotify playlist reference view")
    build.add_argument("--scan", default=None, help="Path to offline-library.json (default: STATE_DIR/offline-library.json)")
    build.add_argument("--spotify-snapshot", default=None, help="Path to spotify-library.json (default: STATE_DIR/spotify-library.json when present)")
    build.add_argument("--output-root", default="managed-library", help="A new output directory; it must not already exist")
    build.add_argument("--materialize", choices=("hardlink", "copy"), default="hardlink", help="How canonical files are materialized (default: hardlink)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    client_id = _client_id(getattr(args, "client_id", None))
    if not client_id:
        parser.error("--client-id or SPOTIFY_CLIENT_ID is required")
    try:
        if args.command == "spotify-login":
            login(client_id, args.redirect_uri, args.state_dir, DEFAULT_SCOPES)
            print("Spotify metadata access saved in {0}.".format(os.path.abspath(args.state_dir)))
            return 0
        if args.command == "spotify-sync":
            path, snapshot = sync_catalogue(client_id, args.state_dir, args.playlist, args.liked_songs)
            print("Saved {0} playlists and {1} tracks to {2}.".format(
                len(snapshot["playlists"]),
                sum(len(item["tracks"]) for item in snapshot["playlists"]),
                os.path.abspath(path),
            ))
            if snapshot["unavailable_playlists"]:
                print("Warning: {0} playlist(s) could not be read; see unavailable_playlists in the snapshot.".format(len(snapshot["unavailable_playlists"])), file=sys.stderr)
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
            catalogue, matches = build_from_state(scan_path, args.output_root, spotify_snapshot, args.materialize)
            print("Built {0} canonical tracks ({1} duplicate source files) in {2}.".format(len(catalogue["canonical_tracks"]), len(catalogue["duplicates"]), os.path.abspath(args.output_root)))
            print("Spotify references: {0} matched, {1} unmatched.".format(sum(1 for item in matches if item["matched"]), sum(1 for item in matches if not item["matched"])))
            return 0
    except (SpotifyError, LibraryError) as error:
        print("Error: {0}".format(error), file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
