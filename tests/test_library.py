import os
import tempfile
import unittest

from music_sync.library import build_managed_view, canonicalise, normalise_text, quality_class


class LibraryTests(unittest.TestCase):
    def record(self, path, **overrides):
        value = {
            "source_path": path,
            "sha256": "a" * 64,
            "artist": "Artist",
            "album_artist": "Artist",
            "title": "Song",
            "album": "Album",
            "isrc": "US-ABC-12-34567",
            "musicbrainz_recording_id": None,
            "duration_seconds": 180.1,
            "sample_rate": 44100,
            "bit_depth": 16,
            "bitrate": 900000,
            "codec": "flac",
            "extension": ".flac",
        }
        value.update(overrides)
        return value

    def test_normalisation_preserves_unicode_words(self):
        self.assertEqual(normalise_text("  Bjo\u0308rk — J\u00d3GA! "), "bj\u00f6rk j\u00f3ga")

    def test_highest_technical_quality_becomes_canonical(self):
        low = self.record("/tmp/low.flac", sha256="1" * 64)
        high = self.record("/tmp/high.flac", sha256="2" * 64, sample_rate=96000, bit_depth=24)
        canonical, duplicates, possible = canonicalise([low, high])
        self.assertEqual(canonical[0]["source_path"], "/tmp/high.flac")
        self.assertEqual(canonical[0]["quality_class"], "lossless-hires")
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(possible, [])

    def test_lossy_is_not_mistaken_for_lossless(self):
        self.assertEqual(quality_class(self.record("/tmp/song.mp3", extension=".mp3", codec="mp3")), "lossy")

    def test_playlist_view_links_to_one_canonical_file(self):
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "source.flac")
            with open(source, "wb") as handle:
                handle.write(b"not-real-audio-but-a-valid-link-target")
            output = os.path.join(directory, "view")
            scan = {"library_root": directory, "tracks": [self.record(source)], "errors": []}
            spotify = {"playlists": [{"spotify_id": "p123456789", "name": "Road Trip", "tracks": [{"spotify_id": "s1", "isrc": "US-ABC-12-34567", "title": "Song", "artists": ["Artist"], "duration_ms": 180100}]}]}
            catalogue, matches = build_managed_view(scan, spotify, output)
            link_root = os.path.join(output, "playlists", "Road Trip -- p1234567")
            links = os.listdir(link_root)
            self.assertEqual(len(catalogue["canonical_tracks"]), 1)
            self.assertEqual(matches[0]["method"], "isrc")
            self.assertTrue(os.path.islink(os.path.join(link_root, links[0])))
