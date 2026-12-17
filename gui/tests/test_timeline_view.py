"""TimelineView + CueTimeline driven by generated Tk events (a real Tk window, no mpv, no ffmpeg).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_timeline_view"""
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import timeline_geom as tg  # noqa: E402
from core import voiceover as vo  # noqa: E402
from widgets.cue_timeline import CueTimeline, cue_items, fmt  # noqa: E402
from widgets.timeline_view import TimelineView, style_of  # noqa: E402

WIDTH = 1020          # canvas width -> usable 1000 px; with duration 100 s that is 10 px/s


class Base(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        self.root.geometry(f"{WIDTH}x200+30+30")
        self.events = []
        self.make()
        self.root.update()
        self.addCleanup(self._close)

    def _close(self):
        for job in self.root.tk.call("after", "info"):    # customtkinter's pending timers (dpi check...)
            self.root.after_cancel(job)
        self.root.destroy()

    def make(self):
        self.view = TimelineView(self.root, 100.0,
                                 on_select=lambda i: self.events.append(("select", i)),
                                 on_seek=lambda t, f: self.events.append(("seek", round(t, 3), f)),
                                 on_edit=lambda i, s, e, f: self.events.append(
                                     ("edit", i, round(s, 3), None if e is None else round(e, 3), f)),
                                 on_add_at=lambda t: self.events.append(("add", round(t, 3))))
        self.view.pack(fill="x")

    @property
    def c(self):
        return self.view.canvas

    def x(self, t):
        return int(round(self.view.vp.x_of(t)))

    def lane_y(self, lane=0):
        return self.view._lane_y0() + lane * self.view.LANE_H + self.view.LANE_H // 2

    def press(self, x, y):
        self.c.event_generate("<ButtonPress-1>", x=x, y=y)

    def move(self, x, y):
        self.c.event_generate("<B1-Motion>", x=x, y=y, state=0x100)

    def release(self, x, y):
        self.c.event_generate("<ButtonRelease-1>", x=x, y=y)

    def drag(self, x0, x1, y):
        self.press(x0, y)
        for x in range(x0, x1 + (1 if x1 >= x0 else -1), 10 if x1 >= x0 else -10):
            self.move(x, y)
        self.move(x1, y)
        self.release(x1, y)


class View(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.view.vp.width, WIDTH)
        self.view.set_items([tg.Item(10, 20, "1"), tg.Item(40, 45, "2 · over", "over", resizable=True),
                             tg.Item(70, None, "3")], open_end=100)
        self.root.update()

    def test_draws_items_ruler_minimap(self):
        self.assertEqual(len(self.c.find_withtag("item")), 3)
        texts = [self.c.itemcget(i, "text") for i in self.c.find_all() if self.c.type(i) == "text"]
        self.assertIn("2", texts)                          # 50 px block: "2 · over" does not fit -> number only
        self.assertNotIn("2 · over", texts)
        self.assertIn("0:50", texts)                      # ruler label
        over = self.c.find_withtag("item1")[0]
        self.assertEqual(float(self.c.itemcget(over, "width")), 3.0)

    def test_click_empty_seeks(self):
        self.press(self.x(30), self.lane_y())
        self.release(self.x(30), self.lane_y())
        self.assertEqual(self.events, [("seek", 30.0, False), ("seek", 30.0, True)])
        self.assertAlmostEqual(self.view.playhead, 30.0)

    def test_scrub_on_empty_track(self):
        self.drag(self.x(25), self.x(35), self.lane_y())
        seeks = [e for e in self.events if e[0] == "seek"]
        self.assertEqual(seeks[-1], ("seek", 35.0, True))
        self.assertTrue(all(not e[2] for e in seeks[:-1]))
        self.assertGreater(len(seeks), 3)

    def test_click_block_selects_then_seeks_to_its_start(self):
        self.press(self.x(15), self.lane_y())
        self.release(self.x(15), self.lane_y())
        self.assertEqual(self.events, [("select", 0), ("seek", 10.0, True)])
        self.assertEqual(self.view.selected, 0)

    def test_drag_body_moves_block_and_writes_once(self):
        self.drag(self.x(15), self.x(15) + 100, self.lane_y())     # +10 s
        edits = [e for e in self.events if e[0] == "edit"]
        self.assertEqual(edits[-1], ("edit", 0, 20.0, 30.0, True))
        self.assertEqual(sum(1 for e in edits if e[4]), 1)          # final only once
        self.assertTrue(len(edits) > 3)
        self.assertEqual((self.view.items[0].start, self.view.items[0].end), (20.0, 30.0))

    def test_drag_right_edge_resizes(self):
        self.drag(self.x(45), self.x(45) + 50, self.lane_y())
        self.assertEqual([e for e in self.events if e[0] == "edit"][-1], ("edit", 1, 40.0, 50.0, True))

    def test_drag_left_edge_of_open_block_moves_start(self):
        self.drag(self.x(70), self.x(70) - 50, self.lane_y())
        self.assertEqual([e for e in self.events if e[0] == "edit"][-1], ("edit", 2, 65.0, None, True))

    def test_snap_to_other_block_edge(self):
        # block 1 starts at 40; drag block 0 (10-20) so its START lands 3 px (0.3 s) past 45 -> snaps to 45
        self.drag(self.x(15), self.x(15) + 353, self.lane_y())
        self.assertEqual([e for e in self.events if e[0] == "edit"][-1][2], 45.0)

    def click(self, x, y):
        self.press(x, y)
        self.release(x, y)

    def test_double_click_empty_adds(self):
        self.click(self.x(55), self.lane_y())
        self.click(self.x(55), self.lane_y())                  # fast second click -> <Double-Button-1>
        self.assertIn(("add", 55.0), self.events)
        self.events.clear()
        self.click(self.x(15), self.lane_y())
        self.click(self.x(15), self.lane_y())
        self.assertNotIn("add", [e[0] for e in self.events])

    def test_fast_second_click_on_block_still_drags(self):
        self.click(self.x(15), self.lane_y())
        self.events.clear()
        self.drag(self.x(15), self.x(15) + 100, self.lane_y())   # its press arrives as a double click
        self.assertEqual([e for e in self.events if e[0] == "edit"][-1], ("edit", 0, 20.0, 30.0, True))

    def test_wheel_zooms_at_cursor_and_shift_wheel_pans(self):
        x = self.x(40)
        self.c.event_generate("<MouseWheel>", delta=120, x=x, y=self.lane_y())
        vp = self.view.vp
        self.assertAlmostEqual(vp.span, 80.0)
        self.assertAlmostEqual(vp.x_of(40), x, delta=1)
        self.c.event_generate("<Shift-MouseWheel>", delta=-120, x=x, y=self.lane_y())
        self.assertAlmostEqual(self.view.vp.t0, vp.t0 + 80 * 0.15)
        for _ in range(20):
            self.c.event_generate("<MouseWheel>", delta=120, x=x, y=self.lane_y())
        self.assertLess(len(self.c.find_withtag("item")), 3)       # off-screen blocks are not drawn

    def test_minimap_moves_window(self):
        self.view.zoom(10, 5.0)
        y = self.view._minimap_y0() + 5
        self.press(int(tg.minimap_x(80, 100, WIDTH)), y)
        self.release(int(tg.minimap_x(80, 100, WIDTH)), y)
        self.assertAlmostEqual((self.view.vp.t0 + self.view.vp.t1) / 2, 80, delta=0.2)
        self.assertEqual([e for e in self.events if e[0] == "seek"], [])

    def test_playhead_follow_but_not_right_after_manual_zoom(self):
        self.view.vp = tg.Viewport(100.0, WIDTH, 0.0, 10.0)
        self.view._manual_view_at = time.monotonic()                # as if the user just zoomed
        self.view.set_playhead(9.9)
        self.assertAlmostEqual(self.view.vp.t0, 0.0)                # just after a manual zoom: stays
        self.view._manual_view_at = time.monotonic() - 10
        self.view.set_playhead(9.9)
        self.assertAlmostEqual(self.view.vp.t0, 9.9 - 0.5)          # pages
        self.assertEqual(len(self.c.find_withtag("playhead")), 3)   # line + head + minimap mark
        self.view.set_playhead(None)
        self.assertEqual(self.c.find_withtag("playhead"), ())

    def test_overlaps_add_lanes_and_height(self):
        h1 = int(self.c.cget("height"))
        self.view.set_items([tg.Item(10, 30), tg.Item(20, 40), tg.Item(25, 35)])
        self.assertEqual(self.view.lanes, [0, 1, 2])
        self.assertEqual(int(self.c.cget("height")), h1 + 2 * self.view.LANE_H)
        self.press(self.x(27), self.lane_y(2))
        self.assertEqual(self.events[0], ("select", 2))

    def test_select_reveals_and_fit(self):
        self.view.zoom(10, 5.0)
        self.view.select(1)
        self.assertTrue(self.view.vp.visible(40, 45))
        self.view.fit_item(1)
        self.assertAlmostEqual((self.view.vp.t0, self.view.vp.t1), (39.5, 45.5))

    def test_style_combination(self):
        st = style_of("suggested+over")
        self.assertEqual((st["fill"], st["width"], st["dash"]), ("", 3, (4, 3)))
        self.assertEqual(style_of("over", selected=True)["outline"], "#ffd43b")


# ---- CueTimeline -----------------------------------------------------------------------------------------
def spec_with(*cues):
    s = vo.default_spec()
    s["voice_id"] = "v1"
    s["cues"] = list(cues)
    return s


def cue(cid, start, text="", end="", **kw):
    c = vo.new_cue(cid, start, text)
    c["end"] = end
    c.update(kw)
    return c


class CueItems(unittest.TestCase):
    def test_estimate_suggested_over_and_span(self):
        ten = " ".join(["kata"] * 10)                              # 4 s at 2.5 w/s
        s = spec_with(cue("c1", "00:00:02", ten), cue("c2", "00:00:05", ten),
                      cue("c3", "bad", "x"), cue("c4", "00:00:20", "", origin="suggested", edited=False),
                      cue("c5", "00:00:30", "a b c", end="00:00:40", anchor="span"))
        items, index = cue_items(s, None, 60.0, 2.5)
        self.assertEqual(index, [0, 1, 3, 4])                     # the bad start is left off
        a, b, sug, span = items
        self.assertEqual((a.start, a.end, a.style, a.label, a.resizable), (2.0, 6.0, "estimate+over", "1 · over", False))
        self.assertEqual(b.style, "estimate")
        self.assertEqual((sug.style, sug.label, sug.end), ("suggested", "4 · suggested", 20.5))
        self.assertEqual((span.end, span.resizable), (40.0, True))

    def test_generated_and_stale_use_clip(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            s = spec_with()
            h = vo.cue_hash("Halo semua.", s)
            os.makedirs(vo.cache_dir(video))
            open(os.path.join(vo.cache_dir(video), h + ".mp3"), "wb").close()
            clip = {"hash": h, "file": h + ".mp3", "duration": 1.6, "speech_end": 1.4}
            s["cues"] = [cue("c1", "00:00:01", "Halo semua.", clip=clip),
                         cue("c2", "00:00:05", "Teks baru.", clip=clip)]
            items, _ = cue_items(s, video, 60.0, 2.5)
            self.assertEqual((items[0].end, items[0].style, items[0].label), (2.4, "generated", "1"))
            self.assertEqual((items[1].style, items[1].label), ("stale", "2 · stale"))

    def test_fmt(self):
        self.assertEqual(fmt(0), "00:00:00.000")
        self.assertEqual(fmt(62.5), "00:01:02.500")


class CueTimelineEvents(Base):
    def make(self):
        self.view = CueTimeline(self.root, 100.0,
                                on_select=lambda i: self.events.append(("select", i)),
                                on_seek=lambda t, f: self.events.append(("seek", round(t, 3), f)),
                                on_cue_change=lambda i, s, e, f: self.events.append(("cue", i, s, e, f)),
                                on_add_at=lambda t: self.events.append(("add", round(t, 3))))
        self.view.pack(fill="x")

    def test_callbacks_use_cue_indices_and_strings(self):
        s = spec_with(cue("c1", "bad", "x"), cue("c2", "00:00:10", "satu dua tiga"),
                      cue("c3", "00:00:40", "a", end="00:00:50", anchor="span"))
        self.view.set_cues(s, None, 100.0, selected_cue=2)
        self.root.update()
        self.assertEqual(self.view.selected, 1)
        self.press(self.x(10.5), self.lane_y())
        self.release(self.x(10.5), self.lane_y())
        self.assertEqual(self.events[0], ("select", 1))
        self.events.clear()
        self.drag(self.x(10.5), self.x(10.5) + 50, self.lane_y())          # +5 s, start-anchored: no end
        self.assertEqual([e for e in self.events if e[0] == "cue"][-1], ("cue", 1, "00:00:15.000", "", True))
        self.events.clear()
        self.drag(self.x(50), self.x(50) + 30, self.lane_y())               # resize the span cue
        self.assertEqual([e for e in self.events if e[0] == "cue"][-1], ("cue", 2, "00:00:40.000", "00:00:53.000", True))

    def test_select_and_fit_by_cue(self):
        s = spec_with(cue("c1", "bad", "x"), cue("c2", "00:00:80", "satu dua tiga"))
        self.view.set_cues(s, None, 100.0)
        self.view.zoom(10, 5.0)
        self.view.select_cue(1)
        self.assertEqual(self.view.selected, 0)
        self.assertTrue(self.view.vp.visible(80, 81))
        self.view.select_cue(0)                                             # not on the timeline
        self.assertIsNone(self.view.selected)


if __name__ == "__main__":
    unittest.main()
