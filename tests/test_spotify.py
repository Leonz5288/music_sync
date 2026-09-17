import unittest

from music_sync.spotify import make_pkce_challenge, normalise_track


class SpotifyMetadataTests(unittest.TestCase):
    def test_pkce_challenge_uses_url_safe_base64_without_padding(self):
        self.assertEqual(
            make_pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
            "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
        )

    def test_normalise_track_keeps_matching_metadata(self):
        track = {
            "id": "track-id",
            "uri": "spotify:track:track-id",
            "name": "Song",
            "artists": [{"name": "Artist"}],
            "external_ids": {"isrc": "USXXX0000001"},
            "disc_number": 1,
            "track_number": 2,
            "duration_ms": 123000,
            "explicit": False,
            "album": {"name": "Album", "artists": [{"name": "Album Artist"}], "release_date": "2024-01-01"},
        }
        result = normalise_track(track, "2026-09-17T00:00:00Z")
        self.assertEqual(result["isrc"], "USXXX0000001")
        self.assertEqual(result["artists"], ["Artist"])
        self.assertEqual(result["album_artists"], ["Album Artist"])
        self.assertEqual(result["added_at"], "2026-09-17T00:00:00Z")
