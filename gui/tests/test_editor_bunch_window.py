"""Several blocks of different tracks: the box, Shift+click, Delete. mpv is not started, ffmpeg is replaced. Run like test_editor_window."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from editor.inspector.bunch import BunchPage  # noqa: E402
from editor.inspector.clip import ClipPage, ClipsPage  # noqa: E402
from editor.inspector.project import ProjectPage  # noqa: E402
from tests.test_editor_music_window import MusicBase  # noqa: E402


class Bunch(MusicBase):
    """Clips 0-50-100; o1 at 20, o2 at 70; cues at 25 and 75; songs 0-30-60-90."""

    def setUp(self):
        super().setUp()
        self.open()
        self.go(50)
        self.ws.split()
        for track, t in (("overlay", 20), ("overlay", 70), ("voice", 25), ("voice", 75)):
            self.m.add(track, t)
        self.add("a 30.mp3", "b 30.mp3", "c 30.mp3")
        self.m.set_music(crossfade=0)
        self.m.select(None)
        self.pump()
        self.v, self.c = self.ws.timeline, self.ws.timeline.canvas

    def box(self, t0, row0, t1, row1, state=0, release=True, dy=0):
        """From (second, track) to (second, track)."""
        ev = self.c.event_generate
        ev("<ButtonPress-1>", x=self.x(t0), y=self.y(row0) + dy, state=state)
        ev("<B1-Motion>", x=self.x((t0 + t1) / 2), y=self.y(row1), state=0x100 | state)
        ev("<B1-Motion>", x=self.x(t1), y=self.y(row1), state=0x100 | state)
        if release:
            ev("<ButtonRelease-1>", x=self.x(t1), y=self.y(row1), state=0x100 | state)
        self.pump()

    def left(self):
        return tuple(self.m.ids(t) for t in ("clips", "overlay", "voice", "music"))

    def test_box_and_delete(self):
        everything, spec, at = self.left(), copy.deepcopy(self.m.spec), self.ws.t
        self.box(10, 1, 40, 3, release=False)
        self.assertEqual(len(self.c.find_withtag("boxed")), 4)
        self.assertTrue(self.v.dragging)
        self.c.event_generate("<ButtonRelease-1>", x=self.x(40), y=self.y(3))
        self.pump()
        self.assertEqual(self.m.bunch, (("overlay", "o1"), ("voice", "c1"), ("music", "a1"), ("music", "a2")))
        self.assertEqual((self.m.selected, self.m.selected_songs, self.ws.t), (None, [], at))      # the playhead stays
        self.assertFalse(self.c.find_withtag("box"))
        self.assertIsInstance(self.ws.page, BunchPage)
        self.assertIn("4 blocks", self.text())
        self.assertIn("1 overlay, 1 cue, 2 songs", self.text())
        white = [i for i in self.c.find_withtag("item") if self.c.itemcget(i, "outline") == "#ffffff"]
        self.assertEqual(len(white), 4)
        steps = len(self.m.history._past)
        self.key("<KeyPress-Delete>")
        self.assertEqual(self.left(), (["v1", "v2"], ["o2"], ["c2"], ["a3"]))
        self.assertEqual((self.m.bunch, len(self.m.history._past)), ((), steps + 1))
        self.assertIn("4 blocks deleted", self.said())
        self.assertIsInstance(self.ws.page, ProjectPage)
        self.assertEqual(self.m.span("overlay", "o2")[0], 70)                    # what is left on these tracks does not move
        self.ws.undo()
        self.assertEqual((self.left(), self.m.spec), (everything, spec))

    def test_with_a_clip(self):
        self.box(10, 2, 24, 0)                                                   # up from an empty place: cue 1 begins at 25, not touched
        self.assertEqual(self.m.bunch, (("clips", "v1"), ("overlay", "o1")))
        self.press("Delete blocks")
        self.assertEqual(self.left()[0:2], (["v2"], ["o2"]))
        self.assertIn("1 cue lost its place", self.said())                       # it was not selected, its clip is gone
        self.assertNotIn("overlay", self.said())                                 # this one was
        self.assertAlmostEqual(self.m.span("overlay", "o2")[0], 20, delta=0.01)
        self.ws.undo()
        self.box(10, 2, 24, 0)
        self.m.pick([*self.m.bunch, ("voice", "c1")])
        self.key("<KeyPress-d>")
        self.assertEqual(self.left()[2], ["c2"])
        self.assertEqual(self.m.spec["voice"]["cues"][0]["on"], "v2")

    def test_one_kind_is_as_before(self):
        self.box(5, 0, 80, 0, state=1, dy=-9)                                    # Shift: from a block
        self.assertEqual((self.m.selected_clips, self.m.bunch), (["v1", "v2"], ()))
        self.assertIsInstance(self.ws.page, ClipsPage)
        self.box(95, 3, 50, 3)                                                   # songs, from the empty end of the track
        self.assertEqual((self.m.selected_songs, self.m.bunch), (["a2", "a3"], ()))
        self.box(60, 1, 72, 1)
        self.assertEqual((self.m.selected, self.m.bunch), (("overlay", "o2"), ()))
        self.box(40, 1, 60, 2)                                                   # nothing there
        self.assertEqual((self.m.selected, self.m.bunch), (None, ()))
        self.box(10, 1, 90, 1)                                                   # two overlays are a bunch: they have no page of their own
        self.assertEqual(len(self.m.bunch), 2)

    def test_shift(self):
        self.click(21, self.y(1))
        for t, row in ((26, 2), (10, 0)):
            self.mouse("<ButtonPress-1>", t, self.y(row), state=1)
            self.mouse("<ButtonRelease-1>", t, self.y(row), state=1)
        self.pump()
        self.assertEqual(self.m.bunch, (("clips", "v1"), ("overlay", "o1"), ("voice", "c1")))
        self.box(65, 1, 80, 2, state=1)                                          # besides these
        self.assertEqual(len(self.m.bunch), 5)
        for t, row in ((26, 2), (71, 1), (76, 2), (21, 1)):
            self.mouse("<ButtonPress-1>", t, self.y(row), state=1)
            self.mouse("<ButtonRelease-1>", t, self.y(row), state=1)
        self.pump()
        self.assertEqual((self.m.selected, self.m.bunch), (("clips", "v1"), ()))
        self.assertIsInstance(self.ws.page, ClipPage)
        self.box(30, 0, 60, 3, state=1)                                          # from the selected clip: it stays in
        self.assertIn(("clips", "v1"), self.m.bunch)

    def test_clicks_and_escape(self):
        self.click(60, self.y(2))
        self.assertAlmostEqual(self.ws.t, 60, delta=0.3)                         # an empty place: the playhead goes there
        self.box(10, 1, 40, 3)
        self.box(60, 1, 90, 2, release=False)
        self.key("<Escape>")                                                     # not this box; what was selected went with the press
        self.assertFalse(self.c.find_withtag("box"))
        self.c.event_generate("<ButtonRelease-1>", x=self.x(90), y=self.y(2))
        self.pump()
        self.assertEqual((self.m.bunch, self.m.selected), ((), None))
        self.box(10, 1, 40, 3)
        spec = copy.deepcopy(self.m.spec)
        for key in ("<KeyPress-i>", "<KeyPress-3>", "<Alt-Left>", "<Control-c>"):
            self.key(key)
            self.assertIn("several kinds", self.said())
            self.ws.toast("")
        self.assertEqual(self.m.spec, spec)
        self.key("<Escape>")
        self.assertEqual(self.m.bunch, ())
        self.assertIsInstance(self.ws.page, ProjectPage)
        self.box(10, 1, 40, 3)
        self.click(75, self.y(3))                                                # a block: only that one
        self.assertEqual((self.m.selected, self.m.bunch), (("music", "a3"), ()))
        self.box(10, 1, 40, 3)
        self.m.delete("overlay", "o1")                                           # gone by another way
        self.assertEqual(len(self.m.bunch), 3)
        self.go(5)
        self.mouse("<ButtonPress-1>", 10, 10)                                    # the ruler moves the playhead, the selection stays
        self.mouse("<B1-Motion>", 30, 10, state=0x100)
        self.mouse("<ButtonRelease-1>", 30, 10)
        self.pump()
        self.assertAlmostEqual(self.ws.t, 30, delta=0.3)
        self.assertEqual(len(self.m.bunch), 3)

    def test_a_repeated_song_is_not_touched(self):
        self.m.set_music(repeat=True)
        self.pump()
        self.box(85, 2, 97, 3)
        self.assertEqual(self.m.selected, ("music", "a3"))

    def test_a_cue_being_recorded_stays(self):
        self.box(10, 1, 40, 3)
        self.ws.rec.cue, busy = "c1", type(self.ws.rec).busy
        type(self.ws.rec).busy = property(lambda s: True)
        try:
            self.ws.delete_selected()
        finally:
            type(self.ws.rec).busy = busy
        self.assertIn("Stop the recording", self.said())
        self.assertEqual(self.m.ids("voice"), ["c1", "c2"])


del MusicBase


if __name__ == "__main__":
    unittest.main()
