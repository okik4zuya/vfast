"""core/timeline_player.py: one owner of the position at a time (fakes only, no Tk, no mpv).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_timeline_player"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.timeline_player import TimelinePlayer  # noqa: E402
from tests.test_timeline_geom import Clock  # noqa: E402


class FakePlayer:
    def __init__(self, clock):
        self.clock, self.up, self.playing, self.base, self.t0 = clock, True, False, 0.0, 0
        self.calls, self.asked = [], 0

    def pos(self):
        return self.base + ((self.clock.now - self.t0) / 1000 if self.playing else 0.0)

    def is_running(self):
        return self.up

    def seek_to(self, seconds, pause=True):
        self.calls.append(("seek", seconds, pause))
        self.base, self.t0, self.playing = seconds, self.clock.now, not pause

    def seek_to_throttled(self, seconds):
        self.calls.append(("scrub", seconds))
        self.base, self.t0 = seconds, self.clock.now

    def pause(self):
        self.base, self.playing = self.pos(), False

    def get_time_pos_async(self, callback):
        self.asked += 1
        callback(self.pos())


class Player(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.mpv = FakePlayer(self.clock)
        self.shown, self.ends = [], []
        self.tp = TimelinePlayer(self.mpv, self.clock.schedule, self.clock.cancel, self.shown.append,
                                 log=lambda *_: None, on_preview_end=lambda: self.ends.append(1))
        self.tp.start()
        self.clock.advance(10)

    def test_seek_scrubs_then_jumps_and_shows_at_once(self):
        self.tp.seek(5.0, False)
        self.tp.seek(6.0, True)
        self.assertEqual(self.mpv.calls, [("scrub", 5.0), ("seek", 6.0, True)])
        self.assertEqual(self.shown[-2:], [5.0, 6.0])

    def test_preview_suspends_poller_draws_playhead_and_resumes(self):
        self.tp.preview("00:00:10", "00:00:12")
        self.assertTrue(self.tp.poller.suspended)
        asked = self.tp.poller.queries
        self.clock.advance(1000)
        self.assertEqual(self.tp.poller.queries, asked)
        self.assertAlmostEqual(self.shown[-1], 11.0, delta=0.15)
        self.clock.advance(1500)
        self.assertFalse(self.tp.nav.previewing)
        self.assertFalse(self.tp.poller.suspended)
        self.assertEqual(self.ends, [1])
        self.assertAlmostEqual(self.shown[-1], 12.0, delta=0.01)

    def test_refused_preview_leaves_poller_running(self):
        self.tp.preview("00:00:12", "00:00:10")
        self.assertFalse(self.tp.poller.suspended)
        self.mpv.up = False
        self.tp.preview("00:00:10", "00:00:12")
        self.assertFalse(self.tp.poller.suspended)
        self.assertEqual(self.ends, [])

    def test_seek_or_stop_during_preview_resumes(self):
        for act in (lambda: self.tp.seek(3.0), self.tp.stop_preview):
            self.tp.preview("00:00:10", "00:00:50")
            self.clock.advance(300)
            act()
            self.assertFalse(self.tp.nav.previewing)
            self.assertFalse(self.tp.poller.suspended)
        self.assertEqual(self.ends, [1, 1])

    def test_replaced_preview_keeps_poller_suspended(self):
        self.tp.preview("00:00:10", "00:00:50")
        self.tp.preview("00:00:20", "00:00:50")
        self.assertTrue(self.tp.poller.suspended)
        self.assertEqual(self.ends, [])

    def test_stop_leaves_no_timers(self):
        self.tp.preview("00:00:10", "00:00:50")
        self.tp.stop()
        self.assertEqual(self.clock.pending(), [])


if __name__ == "__main__":
    unittest.main()
