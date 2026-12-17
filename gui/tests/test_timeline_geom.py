"""Timeline geometry (core/timeline_geom.py) and the playhead poller (core/playhead.py), with fakes only.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest discover -s tests -t ."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import timeline_geom as tg  # noqa: E402
from core.playhead import PlayheadPoller  # noqa: E402

LONG = 54 * 60 + 57.0          # the real lesson recording: 54:57


class Viewport(unittest.TestCase):
    def setUp(self):
        self.vp = tg.Viewport.full(100.0, 1020)       # usable 1000 px -> 10 px/s

    def test_mapping_round_trip(self):
        self.assertEqual(self.vp.x_of(0), tg.PAD)
        self.assertEqual(self.vp.x_of(100), 1010)
        self.assertAlmostEqual(self.vp.t_of(self.vp.x_of(37.3)), 37.3)
        self.assertEqual(self.vp.t_of(-50), 0.0)
        self.assertEqual(self.vp.t_of(5000), 100.0)

    def test_zoom_keeps_time_under_cursor(self):
        z = self.vp.zoom_at(30.0, 4)
        self.assertAlmostEqual(z.span, 25.0)
        self.assertAlmostEqual(z.x_of(30.0), self.vp.x_of(30.0))
        back = z.zoom_at(30.0, 0.25)
        self.assertAlmostEqual((back.t0, back.t1), (0.0, 100.0))

    def test_zoom_limits(self):
        z = self.vp.zoom_at(50, 1e6)
        self.assertAlmostEqual(z.span, tg.MIN_SPAN)
        out = self.vp.zoom_at(50, 1e-6)
        self.assertEqual((out.t0, out.t1), (0.0, 100.0))
        near_end = self.vp.zoom_at(99.0, 10)                   # window may not run past the video end
        self.assertLessEqual(near_end.t1, 100.0 + 1e-9)
        tiny = tg.Viewport.full(0.2, 500)                      # clip shorter than MIN_SPAN
        self.assertAlmostEqual(tiny.zoom_at(0.1, 10).span, 0.2)

    def test_pan_clamped(self):
        z = self.vp.zoom_at(50, 4)
        self.assertAlmostEqual(z.pan(1000).t1, 100.0)
        self.assertAlmostEqual(z.pan(-1000).t0, 0.0)
        moved = z.pan_px(40)                                   # content follows the mouse to the right
        self.assertAlmostEqual(moved.t0, z.t0 - 40 / z.px_per_s)

    def test_fit_and_center(self):
        f = self.vp.fit(40, 50)
        self.assertAlmostEqual((f.t0, f.t1), (39.0, 51.0))
        self.assertAlmostEqual(self.vp.fit(40, 40.1).span, 1.1)     # margin at least 0.5 s
        c = self.vp.zoom_at(50, 10).center_on(95)
        self.assertAlmostEqual(c.t1, 100.0)

    def test_follow_pages_only_when_leaving(self):
        z = tg.Viewport(100.0, 1020, 10.0, 20.0)
        self.assertIs(z.follow(15.0), z)
        paged = z.follow(19.8)
        self.assertAlmostEqual(paged.t0, 19.8 - 0.5)
        self.assertAlmostEqual(z.follow(3.0).t0, 2.5)          # sought backwards: shown again

    def test_resize_and_duration(self):
        r = self.vp.resized(520)
        self.assertEqual(r.usable, 500)
        self.assertEqual(self.vp.with_duration(50).t1, 50)    # full view stays full
        z = self.vp.zoom_at(80, 4).with_duration(60)
        self.assertLessEqual(z.t1, 60 + 1e-9)

    def test_long_video_needs_zoom(self):
        """D13: on 54:57 at ~760 px a 12 s cue is ~3 px; zoomed to fit it is most of the width."""
        vp = tg.Viewport.full(LONG, 760)
        self.assertLess(vp.x_of(612) - vp.x_of(600), 4)
        f = vp.fit(600, 612)
        self.assertGreater(f.x_of(612) - f.x_of(600), 500)


class Ruler(unittest.TestCase):
    def test_step_by_zoom(self):
        self.assertEqual(tg.tick_step(tg.Viewport.full(LONG, 1000)), 300.0)
        self.assertEqual(tg.tick_step(tg.Viewport.full(100, 1020)), 10.0)
        self.assertEqual(tg.tick_step(tg.Viewport(100, 1020, 0, 2)), 0.2)

    def test_labels(self):
        self.assertEqual(tg.fmt_tick(65, 5), "1:05")
        self.assertEqual(tg.fmt_tick(3725, 60), "1:02:05")
        self.assertEqual(tg.fmt_tick(5.2, 0.2), "0:05.2")
        self.assertEqual(tg.fmt_tick(5.04, 0.04), "0:05.04")
        self.assertEqual(tg.fmt_tick(59.96, 0.2), "1:00.0")

    def test_ticks_inside_window(self):
        vp = tg.Viewport(100, 1020, 12.3, 47.9)
        ticks = tg.ruler_ticks(vp)
        self.assertTrue(all(vp.t0 - 1e-6 <= t.t <= vp.t1 + 1e-6 for t in ticks))
        majors = [t for t in ticks if t.label]
        self.assertEqual([t.label for t in majors], ["0:15", "0:20", "0:25", "0:30", "0:35", "0:40", "0:45"])
        xs = [t.x for t in majors]
        self.assertTrue(all(b - a >= 70 for a, b in zip(xs, xs[1:])))
        self.assertEqual(len(ticks), 35)                          # one per second, 13 .. 47

    def test_full_long_video_is_cheap(self):
        self.assertLess(len(tg.ruler_ticks(tg.Viewport.full(LONG, 1920))), 100)


class Lanes(unittest.TestCase):
    def test_overlaps_stack(self):
        items = [tg.Item(0, 5), tg.Item(3, 8), tg.Item(5, 6), tg.Item(7, 9), tg.Item(4, 4.5)]
        self.assertEqual(tg.assign_lanes(items), [0, 1, 0, 0, 2])

    def test_open_ended_items_use_open_end(self):
        items = [tg.Item(0, None), tg.Item(5, 6)]
        self.assertEqual(tg.assign_lanes(items, open_end=10), [0, 1])
        self.assertEqual(tg.assign_lanes(items, open_end=0), [0, 0])     # point item takes no room
        self.assertEqual(tg.item_end(tg.Item(7, None), 3), 7)


class HitTest(unittest.TestCase):
    def setUp(self):
        self.vp = tg.Viewport.full(100.0, 1020)               # 10 px/s
        self.items = [tg.Item(10, 20), tg.Item(30, None), tg.Item(50, 50.1), tg.Item(60, 70, editable=False)]
        self.lanes = [0, 0, 0, 0]

    def hit(self, t, y=30, open_end=40, **kw):
        return tg.hit_test(self.vp, self.vp.x_of(t), y, self.items, self.lanes, 20, 36, open_end, **kw)

    def test_body_edges_empty(self):
        self.assertEqual(self.hit(15), tg.Hit("body", 0))
        self.assertEqual(self.hit(10.2), tg.Hit("left", 0))
        self.assertEqual(self.hit(19.8), tg.Hit("right", 0))
        self.assertEqual(self.hit(25), tg.Hit("empty"))
        self.assertEqual(self.hit(15, y=5), tg.Hit("empty"))         # above the lane

    def test_open_ended_has_no_right_edge(self):
        self.assertEqual(self.hit(39.9), tg.Hit("body", 1))
        self.assertEqual(self.hit(30.1), tg.Hit("left", 1))

    def test_tiny_item_still_grabbable_as_body(self):
        self.assertEqual(self.hit(50.05), tg.Hit("body", 2))

    def test_not_editable_only_body(self):
        self.assertEqual(self.hit(60.1), tg.Hit("body", 3))

    def test_topmost_wins_and_lanes(self):
        items = [tg.Item(10, 30), tg.Item(15, 25)]
        lanes = tg.assign_lanes(items)
        y_lane1 = 20 + 36 + 10
        self.assertEqual(tg.hit_test(self.vp, self.vp.x_of(20), y_lane1, items, lanes, 20, 36), tg.Hit("body", 1))
        self.assertEqual(tg.hit_test(self.vp, self.vp.x_of(20), 30, items, lanes, 20, 36), tg.Hit("body", 0))


class SnapDrag(unittest.TestCase):
    def test_fps(self):
        self.assertAlmostEqual(tg.parse_fps("30000/1001"), 29.97, places=2)
        self.assertEqual(tg.parse_fps("30"), 30.0)
        self.assertEqual(tg.parse_fps("0/0"), 30.0)
        self.assertEqual(tg.parse_fps(None), 30.0)

    def test_snap(self):
        self.assertAlmostEqual(tg.snap(1.02, 30), 1.0333, places=3)
        self.assertEqual(tg.snap(9.93, 30, targets=[10.0, 12.0], tol=0.1), 10.0)
        self.assertAlmostEqual(tg.snap(9.5, 30, targets=[10.0], tol=0.1), 9.5)
        self.assertEqual(tg.snap(4.2), 4.2)

    def test_drag(self):
        self.assertEqual(tg.drag("body", 10, 20, 5, 100), (15, 25))
        self.assertEqual(tg.drag("body", 10, 20, 500, 100), (90, 100))
        self.assertEqual(tg.drag("body", 10, None, -50, 100), (0.0, None))
        self.assertEqual(tg.drag("left", 10, 20, 15, 100), (19.9, 20))
        self.assertEqual(tg.drag("left", 10, None, 200, 100), (100, None))
        self.assertEqual(tg.drag("right", 10, 20, -50, 100), (10, 10.1))
        self.assertEqual(tg.drag("right", 10, 20, 500, 100), (10, 100))
        self.assertEqual(tg.drag("right", 10, None, 5, 100), (10, None))


class Minimap(unittest.TestCase):
    def test_box_and_jump(self):
        vp = tg.Viewport(100.0, 1020, 40.0, 60.0)
        self.assertEqual(tg.minimap_box(vp), (410.0, 610.0))
        z = tg.Viewport(LONG, 1020, 600, 601)
        x1, x2 = tg.minimap_box(z)
        self.assertAlmostEqual(x2 - x1, 4)
        j = tg.minimap_jump(vp, tg.minimap_x(80, 100, 1020))
        self.assertAlmostEqual((j.t0, j.t1), (70.0, 90.0))


# ---- playhead poller ---------------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.now, self.jobs, self.seq = 0, [], 0

    def schedule(self, ms, fn):
        self.seq += 1
        self.jobs.append([self.now + ms, self.seq, fn, False])
        return self.seq

    def cancel(self, handle):
        for j in self.jobs:
            if j[1] == handle:
                j[3] = True

    def advance(self, ms):
        end = self.now + ms
        while True:
            due = [j for j in self.jobs if not j[3] and j[0] <= end]
            if not due:
                break
            j = min(due, key=lambda j: (j[0], j[1]))
            j[3] = True
            self.now = j[0]
            j[2]()
        self.now = end

    def pending(self):
        return sorted(j[0] - self.now for j in self.jobs if not j[3])


class Player:
    """Answers are held until `answer()` (like a real off-thread IPC query)."""

    def __init__(self):
        self.running, self.waiting, self.pos = True, [], 0.0

    def is_running(self):
        return self.running

    def get_time_pos_async(self, cb):
        self.waiting.append(cb)

    def answer(self, pos="cur"):
        cbs, self.waiting = self.waiting, []
        for cb in cbs:
            cb(self.pos if pos == "cur" else pos)


class Poller(unittest.TestCase):
    def setUp(self):
        self.clock, self.player, self.seen = Clock(), Player(), []
        self.p = PlayheadPoller(self.player, self.clock.schedule, self.clock.cancel, self.seen.append)

    def tick(self, pos=None, ms=150):
        """Let the next question go out, then answer it with `pos`."""
        self.clock.advance(ms)
        if pos is not None:
            self.player.pos = pos
        self.player.answer()

    def test_reports_changes_only(self):
        self.p.start()
        self.tick(1.0, 0)
        self.tick(1.15)
        self.tick(1.15)
        self.assertEqual(self.seen, [1.0, 1.15])

    def test_one_question_at_a_time(self):
        self.p.start()
        self.clock.advance(0)
        self.clock.advance(5000)                     # mpv busy: no answer for 5 s
        self.assertEqual(len(self.player.waiting), 1)
        self.assertEqual(self.p.queries, 1)
        self.player.answer()
        self.assertEqual(self.clock.pending(), [150])

    def test_slows_down_when_still_and_speeds_up_on_move(self):
        self.p.start()
        self.tick(5.0, 0)
        for _ in range(4):
            self.tick(5.0)
        self.assertEqual(self.clock.pending(), [500])
        self.tick(5.5, 500)
        self.assertEqual(self.clock.pending(), [150])

    def test_jump_shows_at_once_and_drops_stale_answer(self):
        self.p.start()
        self.clock.advance(0)                        # question out, mpv still at 1.0
        self.player.pos = 1.0
        self.p.jumped(42.0)
        self.assertEqual(self.seen, [42.0])
        self.player.answer()                         # the old answer (1.0) must not move the line back
        self.assertEqual(self.seen, [42.0])
        self.assertEqual(self.clock.pending(), [150])
        self.tick(42.1)
        self.assertEqual(self.seen, [42.0, 42.1])

    def test_suspend_and_resume(self):
        self.p.start()
        self.tick(1.0, 0)
        self.clock.advance(150)                      # question out
        self.p.suspend()
        self.player.answer(9.0)                      # answer after suspend: ignored
        self.clock.advance(3000)
        self.assertEqual((self.seen, self.player.waiting, self.clock.pending()), ([1.0], [], []))
        self.p.jumped(20.0)                          # positions fed in while suspended still show
        self.assertEqual(self.clock.pending(), [])
        self.p.resume()
        self.tick(20.3, 0)
        self.assertEqual(self.seen, [1.0, 20.0, 20.3])

    def test_player_gone_reports_none_once_and_retries_slowly(self):
        self.p.start()
        self.tick(3.0, 0)
        self.clock.advance(150)
        self.player.answer(None)
        self.assertEqual(self.seen, [3.0, None])
        self.player.running = False
        self.clock.advance(500)
        self.assertEqual(self.seen, [3.0, None])
        self.assertEqual(self.clock.pending(), [500])
        self.player.running = True
        self.tick(0.0, 500)
        self.assertEqual(self.seen, [3.0, None, 0.0])

    def test_stop_is_final(self):
        self.p.start()
        self.clock.advance(0)
        self.p.stop()
        self.player.answer(5.0)
        self.clock.advance(5000)
        self.assertEqual((self.seen, self.clock.pending()), ([], []))

    def test_load_while_playing(self):
        """Playing for 10 s: about one question per 150 ms + answer time, never more."""
        self.p.start()
        for i in range(60):
            self.tick(i * 0.17, 0 if i == 0 else 150)
        self.assertEqual(self.p.queries, 60)
        self.assertEqual(self.clock.now, 59 * 150)


if __name__ == "__main__":
    unittest.main()
