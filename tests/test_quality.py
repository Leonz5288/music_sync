import unittest

from music_sync.quality import classify_signals


class QualityTests(unittest.TestCase):
    def test_strong_cd_upsampling_evidence_is_flagged(self):
        verdict, evidence = classify_signals(96000, 24, -75.0, 0.0)
        self.assertEqual(verdict, "likely-upsampled-from-16bit")
        self.assertTrue(evidence)

    def test_high_res_without_evidence_remains_inconclusive(self):
        verdict, evidence = classify_signals(96000, 24, -25.0, 0.42)
        self.assertEqual(verdict, "no-obvious-upscale")
        self.assertEqual(evidence, [])

    def test_low_upper_band_is_only_a_warning_for_cd_rate_lossless(self):
        verdict, evidence = classify_signals(44100, 16, -80.0, None)
        self.assertEqual(verdict, "possible-lossy-source")
        self.assertTrue(evidence)
