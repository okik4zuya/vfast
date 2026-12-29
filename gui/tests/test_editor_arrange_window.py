"""Arranging clips in the window with real Tk widgets (no mpv, no ffmpeg): mouse, keys, messages, drawing."""
import os
import sys
import unittest
from dataclasses import replace
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.sequence import Media  # noqa: E402
from editor.inspector.script import ScriptPage  # noqa: E402
from tests import test_editor_window as base  # noqa: E402

SHIFT, BUTTON = 0x1, 0x100


class Arrange(base.WindowBase):
    def setUp(self):
        super().setUp()
        self.open()

    def sound(self, path):
        return bytes([0] * 5000 + [200] * 5000)                  # nothing, then loud from 0:50 on

    def three(self):
        """v1 0-20, v2 20-50, v3 50-100"""
        for t in (20, 50):
            self.m.split(t)
        self.m.select(None)
        self.pump()

    def order(self):
        return [r["id"] for r in self.m.rows("clips")]

    def shift(self, t):
        self.mouse("<ButtonPress-1>", t, self.y(0), state=SHIFT)
        self.mouse("<ButtonRelease-1>", t, self.y(0), state=SHIFT)
        self.pump()

    def tags(self, name):
        return self.ws.timeline.canvas.find_withtag(name)

    def carry(self, t0, *over):
        self.mouse("<ButtonPress-1>", t0, self.y(0))
        for t in over:
            self.mouse("<B1-Motion>", t, self.y(0), state=BUTTON)

    def test_drag_to_another_place(self):
        self.three()
        self.go(30)
        self.carry(35, 60, 90)
        self.assertEqual(self.order(), ["v1", "v2", "v3"])                 # only shown until it is let go
        self.assertTrue(self.tags("carry"))
        self.mouse("<ButtonRelease-1>", 90, self.y(0))
        self.pump()
        self.assertEqual((self.order(), self.m.selected), (["v1", "v3", "v2"], ("clips", "v2")))
        self.assertFalse(self.tags("carry"))
        self.assertAlmostEqual(self.ws.t, 80, delta=0.02)                   # the playhead stays on its picture
        self.assertEqual(self.shown[-1][0].count(self.video), 3)
        self.drag(90, 2, self.y(0))
        self.assertEqual(self.order(), ["v2", "v1", "v3"])
        steps = len(self.m.history._past)
        self.drag(15, 28, self.y(0))                                        # back to where it is
        self.assertEqual((self.order(), len(self.m.history._past)), (["v2", "v1", "v3"], steps))
        self.ws.undo()
        self.assertEqual(self.order(), ["v1", "v3", "v2"])

    def test_esc_ends_a_drag(self):
        self.three()
        self.carry(35, 60, 90)
        self.key("<KeyPress-Escape>")
        self.assertFalse(self.tags("carry"))
        self.mouse("<B1-Motion>", 95, self.y(0), state=BUTTON)
        self.mouse("<ButtonRelease-1>", 95, self.y(0))
        self.assertEqual((self.order(), self.m.selected), (["v1", "v2", "v3"], ("clips", "v2")))
        a, b = self.m.span("clips", "v2")
        self.mouse("<ButtonPress-1>", b - 0.1, self.y(0))                    # an edge as well
        self.mouse("<B1-Motion>", 40, self.y(0), state=BUTTON)
        self.key("<KeyPress-Escape>")
        self.mouse("<ButtonRelease-1>", 40, self.y(0))
        self.assertEqual((self.m.span("clips", "v2"), self.ws.timeline.items[1].end), ((a, b), b))

    def test_several(self):
        self.three()
        self.click(5, self.y(0))
        self.go(33)
        self.shift(70)
        self.assertEqual(self.m.selected_clips, ["v1", "v3"])
        self.assertIn("2 clips", self.text())
        self.assertIn("1:10.0", self.text())
        self.assertAlmostEqual(self.ws.t, 33, delta=0.02)                   # Shift+click leaves the playhead alone
        self.key("<KeyPress-i>")
        self.assertIn("only one clip", self.said())
        self.shift(70)
        self.assertIn("Clip 1", self.text())
        self.shift(70)
        self.drag(80, 34, self.y(0))                                        # onto the first half of v2: nothing between them moves
        self.assertEqual(self.order(), ["v1", "v3", "v2"])
        self.assertEqual(self.m.selected_clips, ["v1", "v3"])
        self.ws.undo()
        self.drag(80, 45, self.y(0))                                        # both, behind v2
        self.assertEqual((self.order(), self.m.selected_clips), (["v2", "v1", "v3"], ["v1", "v3"]))
        self.click(35, self.y(0))                                           # a click on one of them: only that one
        self.assertEqual(self.m.selected_clips, ["v1"])
        self.assertAlmostEqual(self.ws.t, 35, delta=0.2)
        self.shift(70)
        self.key("<KeyPress-Delete>")
        self.assertEqual(self.order(), ["v2"])
        self.ws.undo()
        self.assertEqual(self.order(), ["v2", "v1", "v3"])

    def test_dragging_an_edge_of_one_of_several(self):
        self.three()
        self.click(5, self.y(0))
        self.shift(70)
        self.drag(99.9, 90, self.y(0))
        self.assertEqual(self.m.selected_clips, ["v3"])
        self.assertAlmostEqual(self.m.rows("clips")[2]["out"], 90, delta=0.3)
        self.assertEqual(self.m.rows("clips")[0]["out"], 20)

    def test_keys(self):
        self.key("<Alt-Right>")
        self.assertIn("Select a clip", self.said())
        self.key("<Control-v>")
        self.assertIn("Nothing is copied", self.said())
        self.three()
        self.m.add("overlay", 30, "blur")
        self.m.add("voice", 40)
        self.m.select("clips", "v2")
        self.go(30)
        self.key("<Alt-Right>")
        self.assertEqual(self.order(), ["v1", "v3", "v2"])
        self.assertAlmostEqual(self.ws.t, 80, delta=0.02)                   # and it was no 5 s jump
        self.key("<Alt-Right>")
        self.assertIn("no clip after", self.said())
        self.key("<Alt-Left>")
        self.assertEqual(self.order(), ["v1", "v2", "v3"])
        self.key("<Control-c>")
        self.assertIn("Ctrl+V puts it", self.said())
        self.go(60)                                                        # inside v3: it is split
        self.key("<Control-V>")
        self.assertEqual([round(p.length) for p in self.m.seq.items], [20, 30, 10, 30, 40])
        self.assertEqual(self.m.selected_clips, [self.order()[3]])
        self.assertIn("1 overlay came along, 1 cue did not", self.said())
        self.assertAlmostEqual(self.ws.t, 90, delta=0.02)                   # behind it: pasting again goes on from there
        self.assertEqual([s for s in self.m.spans("overlay", self.m.spec["overlay"][1]["id"])], [(70, 75)])
        self.key("<Control-v>")
        self.assertAlmostEqual(self.ws.t, 120, delta=0.02)
        self.ws.go_end()
        self.key("<Control-v>")
        self.assertEqual((round(self.m.seq.items[-1].length), len(self.order())), (30, 7))
        self.m.select("overlay", "o1")
        self.pump()
        entry = self.ws.page.fields[0].entry._entry
        for seq in ("<Control-c>", "<Control-v>", "<Alt-Left>"):             # in a text field: the text
            self.key(seq, entry)
        self.assertEqual(len(self.order()), 7)

    def test_copy_to_start(self):
        self.three()
        self.m.add("overlay", 30, "blur")
        self.click(35, self.y(0))
        self.go(35)
        self.press("Copy to start")
        self.assertIn("Copied to the start. 1 overlay came along.", self.said())
        self.assertAlmostEqual(self.ws.t, 65, delta=0.02)                   # still on the same picture
        self.assertEqual(self.m.selected, ("clips", "v2"))
        self.click(60 + 30 + 20, self.y(0))
        self.press("Copy to start")
        self.assertEqual([round(p.clip.start) for p in self.m.seq.items], [20, 50, 0, 20, 50])
        self.click(5, self.y(0))
        self.shift(40)
        self.press("Copy to start")
        self.assertEqual([round(p.clip.start) for p in self.m.seq.items], [20, 50, 20, 50, 0, 20, 50])

    def test_copy_to_start_with_voice(self):
        self.three()
        cid = self.m.add("voice", 47)
        self.m.update_row("voice", cid, text="kata " * 40)                 # an estimate, longer than what is left of the clip
        self.click(35, self.y(0))
        self.go(35)
        self.press("Copy to start")
        self.assertIn("Copied to the start. 1 cue came along.", self.said())
        self.assertEqual((self.m.selected, len(self.m.rows("voice"))), (("clips", "v2"), 2))
        self.assertAlmostEqual(self.ws.t, 65, delta=0.02)
        self.ws.show_page(ScriptPage)                                      # the text stands there twice, each cue for itself
        self.pump(0.3)
        page = self.ws.page
        self.assertEqual(page.order, self.m.cue_order)
        self.assertEqual({page.rows[i].text.get("1.0", "end").strip() for i in page.order}, {("kata " * 40).strip()})
        self.key("<Control-z>")
        self.pump()
        self.assertEqual((len(self.order()), len(self.m.rows("voice"))), (3, 1))

    def add_video(self, m, t):
        self.go(t)
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=(m.path,)), \
                mock.patch("editor.workspace.probe_media", lambda path: m), \
                mock.patch("editor.preview.silence_file", lambda folder, s: "silence.flac"):
            self.press("Video…", self.win)
            self.pump(0.3)

    def test_add_a_video(self):
        intro = Media(self.other, 10.0, 480, 360, Fraction(25), "h264", True)
        self.add_video(intro, 0)
        self.assertEqual((self.m.total, self.m.selected, self.ws.t), (110, ("clips", "v2"), 0))
        self.assertIn("b.mp4  (other file)", self.text())
        self.assertTrue(self.ws.timeline.items[0].label.startswith("b · "))
        self.assertIn("scale=640:360", self.graphs[-1])
        quiet = replace(intro, path=os.path.join(self.dir, "q.mp4"), has_audio=False)
        open(quiet.path, "w").close()
        self.add_video(quiet, 50)
        self.assertIn("has no sound", self.said())
        self.assertAlmostEqual(self.ws.t, 50, delta=0.02)
        self.assertEqual([p.clip.file for p in self.m.seq.items], ["m2", "m1", "m3", "m1"])
        self.assertEqual(self.shown[-1][1], 2)                              # the second row of sound, with the silence
        self.assertIn("silence.flac", self.shown[-1][0])
        side = replace(intro, path=os.path.join(self.dir, "s.mp4"), rotation=90)
        open(side.path, "w").close()
        self.ws.go_end()
        with mock.patch("editor.preview.silence_file", lambda folder, s: "silence.flac"):
            self.add_video(side, self.ws.t)
        self.assertEqual(self.m.seq.items[-1].clip.file, "m4")              # behind the last frame, not before it
        self.assertIn("transpose=1", self.graphs[-1])
        self.assertIn("--video-rotate=no", self.loads[0][1]["options"])

    def test_a_video_that_cannot_be_read(self):
        bad = os.path.join(self.dir, "broken.mp4")
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=(bad,)), \
                mock.patch("editor.workspace.probe_media", self.probe):
            self.press("Video…", self.win)
            self.pump(0.2)
        self.assertIn("broken.mp4 cannot be used: no video", self.said())
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=""):
            self.press("Video…", self.win)
        self.assertEqual(self.m.total, 100)

    def scroll_until(self, what):
        for _ in range(200):
            if what():
                return
            self.pump(0.02)
        self.fail("the view did not move on")

    def test_the_view_moves_on_at_its_end(self):
        self.three()
        v = self.ws.timeline
        v.zoom(5, 10)                                                       # 20 s of 100 in view
        self.pump()
        c, y, w = v.canvas, self.y(0), v.vp.width
        t0 = v.vp.t0
        c.event_generate("<ButtonPress-1>", x=self.x(t0 + 5), y=y)
        self.pump(0.2)
        self.assertEqual(v.vp.t0, t0)
        c.event_generate("<B1-Motion>", x=w + 40, y=y, state=BUTTON)
        self.scroll_until(lambda: v.vp.t1 >= 99.99)
        self.assertTrue(self.tags("carry"))
        c.event_generate("<ButtonRelease-1>", x=w - 12, y=y)
        self.pump()
        self.assertEqual(self.order(), ["v2", "v3", "v1"])
        self.assertIsNone(v._scroll_job)
        at = v.vp.t0
        self.pump(0.15)
        self.assertEqual(v.vp.t0, at)
        self.m.add("overlay", 90, "blur")                                   # an overlay, to the left
        self.pump()
        c.event_generate("<ButtonPress-1>", x=self.x(92), y=self.y(1))
        c.event_generate("<B1-Motion>", x=self.x(91), y=self.y(1), state=BUTTON)
        c.event_generate("<B1-Motion>", x=-60, y=self.y(1), state=BUTTON)
        self.scroll_until(lambda: v.vp.t0 <= 0.01)
        self.pump(0.1)
        c.event_generate("<ButtonRelease-1>", x=-60, y=self.y(1))
        self.pump()
        self.assertEqual(self.m.span("overlay", "o1"), (0, 5))
        c.event_generate("<ButtonPress-1>", x=self.x(5), y=10)              # the playhead on the ruler
        c.event_generate("<B1-Motion>", x=w + 60, y=10, state=BUTTON)
        self.scroll_until(lambda: v.vp.t0 > 30)
        c.event_generate("<ButtonRelease-1>", x=w - 40, y=10)
        self.pump()
        self.assertGreater(self.ws.t, 45)

    def test_trim_with_the_view_moving_on(self):
        self.three()
        v = self.ws.timeline
        v.zoom(5, 50)
        self.m.select("clips", "v2")
        self.pump()
        c, x = v.canvas, self.x(50)
        c.event_generate("<ButtonPress-1>", x=x - 1, y=self.y(0))
        c.event_generate("<B1-Motion>", x=x + 20, y=self.y(0), state=BUTTON)
        c.event_generate("<B1-Motion>", x=v.vp.width - 1, y=self.y(0), state=BUTTON)
        self.scroll_until(lambda: v.vp.t0 > 55)
        end = v.items[1].end
        self.assertAlmostEqual(v.vp.x_of(end), v.vp.width - 1, delta=8)       # the edge stays under the mouse
        c.event_generate("<ButtonRelease-1>", x=v.vp.width - 1, y=self.y(0))
        self.pump()
        self.assertGreater(self.m.rows("clips")[1]["out"], 60)

    def test_sound_and_marks_are_drawn(self):
        self.three()
        self.pump(0.1)
        self.assertEqual(len(self.tags("wave")), 3)
        c, high = self.ws.timeline.canvas, []
        for i in self.tags("wave"):
            x1, y1, x2, y2 = c.bbox(i)
            high.append(y2 - y1)
        self.assertLess(max(high[:2]), 6)                                   # nothing to be heard before 0:50
        self.assertGreater(high[2], 12)
        self.assertFalse(self.tags("cut"))
        self.m.delete("clips", "v2")
        self.pump()
        self.assertEqual(len(self.tags("cut")), 1)
        self.assertAlmostEqual(c.coords(self.tags("cut")[0])[0], self.x(20), delta=1)
        self.m.set_speed("v3", 2)                                           # its sound is muted
        self.pump()
        self.assertEqual(len(self.tags("wave")), 1)
        self.m.change(fast_audio="keep")
        self.pump()
        self.assertEqual(len(self.tags("wave")), 2)

    def test_stacking(self):
        self.m.add("overlay", 10, "blur")
        self.pump()
        self.assertFalse(self.ws.page.stack.winfo_manager())                # alone: no buttons
        self.m.add("overlay", 12, "text")
        self.m.add("overlay", 40, "blur")
        self.m.select("overlay", "o1")
        self.pump()
        v = self.ws.timeline

        def rows():
            return {it.key[1]: v.lanes[i] for i, it in enumerate(v.items) if it.key[0] == "overlay"}
        self.assertEqual(rows(), {"o1": 2, "o2": 1, "o3": 1})
        self.assertEqual(self.ws.page.back_button.cget("state"), "disabled")
        self.press("Bring forward")
        self.assertEqual(rows(), {"o1": 1, "o2": 2, "o3": 1})
        self.assertEqual([fx["id"] for fx in self.m.spec["overlay"]], ["o2", "o1", "o3"])
        self.assertEqual(self.ws.page.front_button.cget("state"), "disabled")
        graph = self.graphs[-1] if "boxblur" in self.graphs[-1] else ""
        self.pump(0.2)
        graph = self.graphs[-1]
        self.assertLess(graph.index("movie="), graph.index("boxblur"))      # the blur is drawn over the text now
        self.press("Send backward")
        self.assertEqual(rows(), {"o1": 2, "o2": 1, "o3": 1})
        self.m.add("voice", 11)
        self.pump()
        self.assertEqual(v.lanes[-1], 3)                                    # the voice track moved down with them

    def test_500_clips_are_drawn_fast_enough(self):
        import time
        spec = self.m.spec
        rows = [{"id": f"v{k}", "file": "m1", "in": k * 0.2, "out": k * 0.2 + 0.19, "speed": 1.0} for k in range(500)]
        self.m.change(clips=rows)
        self.pump(0.1)
        v = self.ws.timeline
        t = time.perf_counter()
        for _ in range(5):
            v.redraw()
        per = (time.perf_counter() - t) / 5
        self.assertLess(per, 0.25, "s per redraw")
        if os.environ.get("VFAST_SHOTS"):
            print(f"500 clips: {per * 1000:.0f} ms per redraw")
        self.assertIsNotNone(spec)


if __name__ == "__main__":
    unittest.main()
