"""Spotify OAuth (PKCE) and catalogue snapshot support.

This module intentionally handles metadata only.  It never requests, stores, or
attempts to export Spotify audio.
"""

from __future__ import print_function

import base64
import hashlib
import json
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

from .storage import read_json, write_json


AUTHORIZATION_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API_ROOT = "https://api.spotify.com/v1"
DEFAULT_SCOPES = (
    "playlist-read-private",
    "playlist-read-collaborative",
    "user-library-read",
)


class SpotifyError(RuntimeError):
    """An API, OAuth, or token-store failure with a useful human message."""


def _urlopen(request, timeout=30, retries=3):
    try:
        return urlopen(request, timeout=timeout)
    except HTTPError as error:
        error.close()
        if request.get_method() == "GET" and retries and error.code in (429, 500, 502, 503, 504):
            delay = error.headers.get("Retry-After", "")
            seconds = int(delay) if delay.isdigit() else 2 ** (3 - retries)
            if seconds <= 60:
                time.sleep(seconds)
                return _urlopen(request, timeout, retries - 1)
        raise SpotifyError(f"Spotify HTTP {error.code} ({error.reason})") from error
    except (URLError, TimeoutError) as error:
        raise SpotifyError(f"Spotify connection failed: {error}") from error


def _json_request(url, method="GET", headers=None, body=None):
    request = Request(url, data=body, headers=headers or {}, method=method)
    with _urlopen(request) as response:
        return json.loads(response.read().decode("utf-8"))


def make_pkce_verifier():
    return secrets.token_urlsafe(64)


def make_pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class _CallbackHandler(BaseHTTPRequestHandler):
    server_version = "music-sync/0.1"

    def do_GET(self):  # noqa: N802 - stdlib handler naming
        parsed = urlparse(self.path)
        values = parse_qs(parsed.query)
        if parsed.path != self.server.callback_path:
            self.send_response(404)
            self.end_headers()
            return
        if values.get("state") != [self.server.expected_state]:
            self.send_error(400)
            return
        self.server.callback_values = values
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(
            b"Return to the terminal for sign-in status."
        )
        self.server.callback_event.set()

    def log_message(self, _format, *_args):
        return


def receive_authorization_code(redirect_uri, expected_state, authorization_url, timeout_seconds=180):
    """Serve one loopback callback and return Spotify's temporary authorization code."""
    parsed = urlparse(redirect_uri)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
        raise SpotifyError("The PKCE redirect URI must be an http loopback URI.")
    if not parsed.port:
        raise SpotifyError("The PKCE redirect URI must include an explicit port.")

    server = ThreadingHTTPServer(("127.0.0.1", parsed.port), _CallbackHandler)
    server.callback_event = threading.Event()
    server.expected_state = expected_state
    server.callback_values = {}
    server.callback_path = parsed.path or "/"
    thread = threading.Thread(target=server.serve_forever)
    thread.daemon = True
    thread.start()
    try:
        print(f"Sign in to Spotify in your browser: {authorization_url}")
        webbrowser.open(authorization_url)
        if not server.callback_event.wait(timeout_seconds):
            raise SpotifyError("Timed out waiting for the Spotify browser sign-in callback.")
        values = server.callback_values
        if values.get("state", [None])[0] != expected_state:
            raise SpotifyError("Spotify callback state did not match; refusing the response.")
        if "error" in values:
            raise SpotifyError("Spotify authorization failed: {0}".format(values["error"][0]))
        code = values.get("code", [None])[0]
        if not code:
            raise SpotifyError("Spotify callback did not contain an authorization code.")
        return code
    finally:
        server.shutdown()
        server.server_close()


class TokenStore(object):
    def __init__(self, state_dir):
        self.path = os.path.join(state_dir, "spotify-token.json")

    def load(self):
        return read_json(self.path)

    def save(self, token):
        write_json(self.path, token, private=True)


def _form_post(url, fields):
    body = urlencode(fields).encode("utf-8")
    return _json_request(
        url,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body=body,
    )


def login(client_id, redirect_uri, state_dir, scopes=DEFAULT_SCOPES):
    """Run a browser PKCE login and store the refresh token locally."""
    verifier = make_pkce_verifier()
    state = secrets.token_urlsafe(24)
    query = urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes),
            "state": state,
            "code_challenge_method": "S256",
            "code_challenge": make_pkce_challenge(verifier),
        }
    )
    authorization_url = AUTHORIZATION_URL + "?" + query
    code = receive_authorization_code(redirect_uri, state, authorization_url)
    token = _form_post(
        TOKEN_URL,
        {
            "client_id": client_id,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    token["obtained_at"] = int(time.time())
    token["session"] = secrets.token_hex(16)
    TokenStore(state_dir).save(token)
    return token


class SpotifyClient(object):
    def __init__(self, client_id, token_store):
        self.client_id = client_id
        self.token_store = token_store
        self.token = token_store.load()
        if not self.token:
            raise SpotifyError("No Spotify token found. Run 'music-sync spotify-login' first.")

    def _refresh_if_needed(self):
        obtained_at = int(self.token.get("obtained_at", 0))
        expires_in = int(self.token.get("expires_in", 3600))
        if time.time() < obtained_at + expires_in - 60:
            return
        refresh_token = self.token.get("refresh_token")
        if not refresh_token:
            raise SpotifyError("The stored Spotify token has no refresh token; sign in again.")
        refreshed = _form_post(
            TOKEN_URL,
            {
                "client_id": self.client_id,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )
        refreshed["refresh_token"] = refreshed.get("refresh_token", refresh_token)
        refreshed["obtained_at"] = int(time.time())
        refreshed["session"] = self.token.get("session")
        self.token = refreshed
        self.token_store.save(refreshed)

    def get(self, path, query=None):
        self._refresh_if_needed()
        url = API_ROOT + path
        if query:
            url += "?" + urlencode(query)
        return _json_request(url, headers={"Authorization": "Bearer " + self.token["access_token"]})

    def pages(self, path, query=None):
        query = dict(query or {})
        query.setdefault("limit", 50)
        query.setdefault("offset", 0)
        while True:
            response = self.get(path, query)
            entries = response["items"]
            for item in entries:
                yield item
            if not response.get("next"):
                break
            if not entries:
                raise SpotifyError("Empty page with next cursor")
            query["offset"] += len(entries)


def _artist_names(track):
    return [artist.get("name", "") for artist in track.get("artists", [])]


def normalise_track(track, added_at=None):
    """Keep only stable, local-useful metadata from an API track object."""
    album = track.get("album") or {}
    external_ids = track.get("external_ids") or {}
    return {
        "spotify_id": track.get("id"),
        "spotify_uri": track.get("uri"),
        "isrc": external_ids.get("isrc"),
        "title": track.get("name"),
        "artists": _artist_names(track),
        "album": album.get("name"),
        "album_artists": _artist_names(album),
        "disc_number": track.get("disc_number"),
        "track_number": track.get("track_number"),
        "duration_ms": track.get("duration_ms"),
        "explicit": track.get("explicit"),
        "release_date": album.get("release_date"),
        "added_at": added_at,
    }


def collect_catalogue(client, selected_playlist_ids=None, include_liked_songs=False, previous=None):
    """Read configured playlists into a portable metadata-only snapshot."""
    selected_playlist_ids = set(selected_playlist_ids or [])
    owner = client.get("/me").get("id")
    if not owner:
        raise SpotifyError("Cannot verify Spotify playlist ownership.")
    include_liked_songs = include_liked_songs or not selected_playlist_ids
    playlists = []
    unavailable = []
    prior = {p["spotify_id"]: p for p in (previous or {}).get("playlists", [])}
    reused = 0
    seen = set()
    for playlist in client.pages("/me/playlists"):
        if not playlist or not playlist.get("id"):
            continue
        if selected_playlist_ids and playlist.get("id") not in selected_playlist_ids:
            continue
        if (playlist.get("owner") or {}).get("id") != owner:
            continue
        pid = playlist["id"]
        seen.add(pid)
        cached = prior.get(pid)
        if cached and cached.get("owner_id") != owner:
            cached = None
        playlist_record = {
            "spotify_id": playlist.get("id"),
            "name": playlist.get("name"),
            "snapshot_id": playlist.get("snapshot_id"),
            "owner_id": (playlist.get("owner") or {}).get("id"),
            "tracks": [],
        }
        if cached and playlist.get("snapshot_id") and cached["snapshot_id"] == playlist["snapshot_id"]:
            playlists.append(dict(cached, name=playlist["name"], stale=False))
            reused += 1
            continue
        try:
            for entry in client.pages("/playlists/{0}/items".format(playlist["id"])):
                if not entry:
                    continue
                track = entry.get("item") or entry.get("track")
                if track and track.get("type") == "track":
                    playlist_record["tracks"].append(normalise_track(track, entry.get("added_at")))
        except SpotifyError as error:
            unavailable.append({"spotify_id": playlist.get("id"), "name": playlist.get("name"), "error": str(error)})
            if cached:
                playlists.append(dict(cached, stale=True))
            continue
        playlists.append(playlist_record)

    for pid in sorted(selected_playlist_ids - seen):
        unavailable.append({"spotify_id": pid, "error": "Not listed or not owned"})

    if include_liked_songs:
        liked = {"spotify_id": "liked-songs", "name": "Liked Songs", "snapshot_id": None, "owner_id": None, "tracks": []}
        for entry in client.pages("/me/tracks"):
            track = entry.get("track")
            if track:
                liked["tracks"].append(normalise_track(track, entry.get("added_at")))
        playlists.append(liked)

    return {
        "schema_version": 1,
        "account_id": owner,
        "generated_at": int(time.time()),
        "playlists": playlists,
        "unavailable_playlists": unavailable,
        "reused": reused,
    }


def sync_catalogue(client_id, state_dir, selected_playlist_ids=None, include_liked_songs=False, refresh=False):
    client = SpotifyClient(client_id, TokenStore(state_dir))
    path = os.path.join(state_dir, "spotify-library.json")
    previous = read_json(path, {})
    session = client.token.get("session")
    if not session or previous.get("session") != session:
        previous = {}
    if refresh:
        previous = dict(previous, playlists=[dict(p, snapshot_id=None) for p in previous.get("playlists", [])])
    snapshot = collect_catalogue(client, selected_playlist_ids, include_liked_songs, previous)
    snapshot["session"] = session
    if not snapshot["playlists"]:
        raise SpotifyError("No readable playlists. Preserved the existing snapshot.")
    write_json(path, snapshot)
    return path, snapshot
