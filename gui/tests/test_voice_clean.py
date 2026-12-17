import unittest

from core import voice_clean as vc


def _levels(spec):
    """spec: list of (count, orig_db, rnn_db) runs -> two per-window level lists."""
    orig, rnn = [], []
    for count, o, r in spec:
        orig += [o] * count
        rnn += [r] * count
    return orig, rnn


class ParseLevels(unittest.TestCase):
    def test_parses_values_and_inf(self):
        text = ("frame:0 pts:0 pts_time:0\nlavfi.astats.Overall.RMS_level=-46.5\n"
                "frame:1 pts:4800 pts_time:0.1\nlavfi.astats.Overall.RMS_level=-inf\n")
        self.assertEqual(vc.parse_levels(text), [-46.5, -120.0])


class Summarise(unittest.TestCase):
    def test_speech_noise_quiet_and_gain(self):
        # 0.1 s digital silence, 1 s noise, 2 s speech, 1 s noise
        orig, rnn = _levels([(1, -120, -120), (10, -47, -80), (20, -26, -27), (10, -47, -80)])
        a = vc.summarise(orig, rnn)
        self.assertAlmostEqual(a.speech_db, -26, places=1)
        self.assertEqual(a.noise_db, -47)
        self.assertTrue(a.speech_recognised)
        self.assertEqual(a.auto_gain_db, 10.0)          # -16 - (-26)
        self.assertIsNotNone(a.quiet)
        start, end = a.quiet
        self.assertGreaterEqual(start, 0.1)             # skips the leading digital silence
        self.assertLessEqual(end, 1.1)                  # stays inside the first noise stretch
        self.assertGreaterEqual(end - start, vc.MIN_QUIET - vc.WIN)

    def test_gain_is_clamped(self):
        orig, rnn = _levels([(10, -47, -80), (20, -60, -44)])   # very quiet speech
        self.assertEqual(vc.summarise(orig, rnn).auto_gain_db, vc.MAX_AUTO_GAIN)
        orig, rnn = _levels([(10, -47, -80), (20, -10, -11)])   # already loud
        self.assertEqual(vc.summarise(orig, rnn).auto_gain_db, 0.0)

    def test_music_is_rejected(self):
        # loud content that RNNoise wipes out -> not speech (the 2026-11-25 file)
        orig, rnn = _levels([(10, -47, -80), (40, -33, -78)])
        a = vc.summarise(orig, rnn)
        self.assertFalse(a.speech_recognised)
        self.assertGreater(a.rnn_drop_db, vc.RNN_REJECT_DB)

    def test_no_quiet_stretch(self):
        orig, rnn = _levels([(30, -26, -27)])
        self.assertIsNone(vc.summarise(orig, rnn).quiet)


class ConsonantGapAndAssess(unittest.TestCase):
    def _a(self, gap, hf, recognised=True):
        return vc.VoiceAnalysis(duration=10, speech_db=-20, noise_db=-20 - gap, quiet=None,
                                rnn_drop_db=1 if recognised else 40, auto_gain_db=4, hf_gap_db=hf)

    def test_hf_gap_from_levels(self):
        orig, rnn = _levels([(10, -47, -80), (20, -26, -27)])
        hf = [-60] * 10 + [-48] * 20
        self.assertAlmostEqual(vc.summarise(orig, rnn, hf).hf_gap_db, 12, places=1)

    def test_statuses_match_the_real_recordings(self):
        # numbers measured on 2026-12-03: 101137 sounded fine, 093011 had buried consonants
        self.assertEqual(vc.assess(self._a(21.8, 12.2))[0], "good")
        self.assertEqual(vc.assess(self._a(19.6, 7.7))[0], "low")
        self.assertEqual(vc.assess(self._a(20, 10))[0], "fair")
        self.assertEqual(vc.assess(self._a(10, 15))[0], "low")       # overall gap too small
        self.assertEqual(vc.assess(self._a(25, 15, recognised=False))[0], "none")


class BuildGraph(unittest.TestCase):
    def setUp(self):
        self.a = vc.VoiceAnalysis(duration=10, speech_db=-26, noise_db=-47, quiet=(0.2, 1.0),
                                  rnn_drop_db=1, auto_gain_db=10)

    def test_natural_keeps_voice_untouched(self):
        g = vc.build_graph("natural", 6, self.a)
        main = g.split("[sc];", 1)[1]
        self.assertNotIn("arnndn", main)                # RNNoise only feeds the sidechain
        self.assertNotIn("afftdn", g)
        self.assertIn("[md][sc]sidechaingate", g)
        self.assertIn("atrim=start=0.04", g)            # look-ahead delay removed again
        self.assertIn("volume=6dB,alimiter", g)

    def test_clean_learns_profile_from_prepended_quiet(self):
        g = vc.build_graph("clean", 0, self.a)
        self.assertIn("[1:a]aresample=48000[q];[q][x]concat", g)
        self.assertIn("sn start; 0.80 afftdn@d sn stop", g)
        self.assertIn("atrim=start=0.80", g)            # prepended stretch cut off again
        self.assertIn("nf=-47", g)
        self.assertNotIn("volume=", g)                  # gain 0 -> no volume/limiter

    def test_clean_without_quiet_uses_noise_floor_only(self):
        self.a.quiet = None
        g = vc.build_graph("clean", 3, self.a)
        self.assertNotIn("[1:a]", g)
        self.assertIn("[x]afftdn@d=nr=12:nf=-47", g)

    def test_gate_depth(self):
        self.assertIn("range=0.15", vc.build_graph("natural", 0, self.a))            # default medium
        self.assertIn("range=0.3:", vc.build_graph("natural", 0, self.a, "light"))
        self.assertIn("range=0.03:", vc.build_graph("natural", 0, self.a, "deep"))

    def test_unknown_preset(self):
        with self.assertRaises(ValueError):
            vc.build_graph("loud", 0, self.a)


if __name__ == "__main__":
    unittest.main()
