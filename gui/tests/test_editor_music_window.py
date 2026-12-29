"""The Music track in the window: import, blocks, gestures, keys, pages, warnings and their buttons. mpv is not started, ffmpeg and ffprobe
are replaced. Run like test_editor_window."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import customtkinter as ctk  # noqa: E402

from core import clipspec as cs, music as mu, musicedit as me  # noqa: E402
from core.clip_render import each_outputs  # noqa: E402
from core.edit_render import RenderError, Result  # noqa: E402
from core.sidecar import fingerprint  # noqa: E402
from editor.inspector.clip import ClipPage, ClipsPage  # noqa: E402
from editor.inspector.music import MusicPage, SongPage, SongsPage  # noqa: E402
from editor.inspector.project import ProjectPage  # noqa: E402
from tests import test_editor_window as base  # noqa: E402

MUSIC = 3                    # its place among the tracks


class MusicBase(base.WindowBase):
    """The video is 100 s; every song file is as long as its name says: "a 40.mp3"."""

    def setUp(self):
        super().setUp()
        self.measured = []
        for p in (mock.patch("editor.songs.mr.probe_song", self.song), mock.patch("editor.songs.mr.measure", self.measure),
                  mock.patch("editor.music_player.MusicPlayer._make", lambda s: None), mock.patch("editor.music_player.MusicPlayer._follow", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def sound(self, path):
        return bytes([200]) * 20000

    def song(self, path):
        if "bad" in path:
            raise RenderError("there is no sound in this file")
        seconds = float(os.path.splitext(path)[0].split()[-1])
        return {"path": path, "source": fingerprint(path, seconds, 0, 0), "title": os.path.basename(path)[:-4].title(), "seconds": seconds,
                "lufs": None, "peak": None}

    def measure(self, path, running=None):
        self.measured.append(os.path.basename(path))
        return -9.0, -1.0, float(os.path.splitext(path)[0].split()[-1])

    def files(self, *names):
        out = [os.path.join(self.dir, n) for n in names]
        for p in out:
            with open(p, "wb") as f:
                f.write(b"x")
        return out

    def add(self, *names):
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=self.files(*names)):
            self.press("Audio…", self.ws)
        for _ in range(100):
            self.pump(0.02)
            if self.m.rows("music") and not self.m.unmeasured:
                break
        self.pump(0.1)

    def songs(self):
        return [(r["id"], r["in"], r["out"]) for r in self.m.rows("music")]

    def spans(self):
        return [(s.id, round(s.a, 2), round(s.b, 2)) for s in self.m.strips("music")]

    @property
    def my(self):
        return self.y(MUSIC)


class Track(MusicBase):
    def setUp(self):
        super().setUp()
        self.open()

    def test_import(self):
        v = self.ws.timeline
        self.assertEqual((v.tracks, len(v._first_row)), (["Video", "Overlay", "Voice"], 4))
        tall = int(v.canvas.cget("height"))
        self.add("lagu 10.mp3", "lagu 9.mp3", "bad.mp3")
        self.assertEqual([self.m.name("music", i) for i in self.m.ids("music")], ["Lagu 9", "Lagu 10"])       # numbers as numbers
        self.assertEqual(self.spans(), [("a1", 0, 7), ("a2", 7, 17)])                                            # 2 s of crossfade
        self.assertEqual(v.tracks, ["Video", "Overlay", "Voice", "Music"])
        self.assertEqual(int(v.canvas.cget("height")), tall + v.LANE_H)
        self.assertIn("bad.mp3 cannot be used", self.said())
        self.assertIsInstance(self.ws.page, MusicPage)                       # there the first choice is made
        self.assertEqual((self.m.spec["music"]["mode"], self.m.spec["clips"]), ("back", None))
        # measured in the background: no step of its own, and undo does not lose it
        self.assertEqual(sorted(self.measured), ["lagu 10.mp3", "lagu 9.mp3"])
        self.assertEqual({f["lufs"] for f in self.m.spec["music"]["files"]}, {-9.0})
        self.assertEqual(len(self.m.history._past), 1)
        self.add("c 30.mp3")
        self.assertEqual(self.m.selected, ("music", "a3"))
        self.assertIsInstance(self.ws.page, SongPage)
        self.ws.undo()
        self.assertEqual({f["lufs"] for f in self.m.spec["music"]["files"]}, {-9.0})
        self.ws.redo()
        self.assertEqual([f["lufs"] for f in self.m.spec["music"]["files"]], [-9.0] * 3)
        self.assertEqual(len(self.measured), 3)
        for _ in range(2):
            self.ws.undo()
        self.assertEqual((v.tracks, int(v.canvas.cget("height"))), (["Video", "Overlay", "Voice"], tall))
        self.assertEqual(self.loads and len(self.shown), 1)                  # the picture was never loaded again
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=""):
            self.press("Audio…", self.ws)
        self.assertEqual(self.m.rows("music"), [])

    def test_first_songs_of_a_muted_video(self):
        self.m.set_mute(self.m.all_clips, True)
        self.add("a 40.mp3")
        self.assertEqual((self.m.spec["music"]["mode"], self.m.spec["music"]["level"]), ("main", 0))

    def test_click_shift_click_and_drag(self):
        self.add("a 40.mp3", "b 30.mp3", "c 20.mp3")
        self.assertEqual(self.spans(), [("a1", 0, 38), ("a2", 38, 66), ("a3", 66, 86)])
        self.click(50, self.my)
        self.assertEqual(self.m.selected, ("music", "a2"))
        self.assertAlmostEqual(self.ws.t, 50, delta=0.3)
        self.mouse("<ButtonPress-1>", 70, self.my, state=1)
        self.pump()
        self.assertEqual(self.m.selected_songs, ["a2", "a3"])
        self.assertIsInstance(self.ws.page, SongsPage)
        self.drag(70, 3, self.my)                                             # both go before the first
        self.assertEqual(self.m.ids("music"), ["a2", "a3", "a1"])
        self.assertEqual(self.spans(), [("a2", 0, 28), ("a3", 28, 46), ("a1", 46, 86)])
        self.click(10, self.y(0))
        self.assertEqual((self.m.selected, self.m.selected_songs), (("clips", "v1"), []))
        self.drag(10, 80, self.my)
        self.assertEqual(self.m.ids("music"), ["a3", "a1", "a2"])
        before = self.songs()
        self.mouse("<ButtonPress-1>", 60, self.my)                             # Esc: not
        self.mouse("<B1-Motion>", 3, self.my, state=0x100)
        self.assertTrue(self.ws.timeline.dragging)
        self.key("<Escape>")
        self.mouse("<ButtonRelease-1>", 3, self.my)
        self.assertEqual(self.songs(), before)

    def test_trim_with_the_mouse(self):
        self.add("a 40.mp3", "b 30.mp3")
        self.m.set_music(crossfade=0)
        self.pump()
        self.click(20, self.my)
        seeks = len(self.seeks)
        self.drag(39.9, 30, self.my)
        self.assertAlmostEqual(self.songs()[0][2], 30, delta=0.3)
        self.assertAlmostEqual(self.spans()[1][1], self.songs()[0][2], delta=0.01)     # what comes after closes up
        self.assertEqual(len(self.seeks), seeks)                               # the picture stays where it is
        a = self.spans()[1][1]
        self.click(a + 10, self.my)
        self.drag(a + 0.1, a + 5, self.my)
        self.assertAlmostEqual(self.songs()[1][1], 5, delta=0.3)
        self.drag(a + 0.1, a - 40, self.my)
        self.assertEqual(self.songs()[1][1], 0)                                # there is no more
        self.assertEqual(self.m.total, 100)

    def test_trim_under_a_crossfade_and_at_the_end_of_the_video(self):
        self.add("a 40.mp3", "b 90.mp3")
        self.assertEqual(self.spans(), [("a1", 0, 38), ("a2", 38, 128)])        # b goes on for 28 s
        self.click(20, self.my)
        self.drag(37.9, 33, self.my)                                            # five seconds less, though its end lies under b
        self.assertAlmostEqual(self.songs()[0][2], 35, delta=0.4)
        self.m.undo()
        self.click(60, self.my)
        self.drag(127.9, 110, self.my)                                          # its end is there to be grabbed, behind the video
        self.assertAlmostEqual(self.songs()[1][2], 72, delta=0.4)
        self.assertAlmostEqual(self.m.reach, 110, delta=0.4)
        self.drag(109.9, 90, self.my)
        self.assertAlmostEqual(self.songs()[1][2], 52, delta=0.4)
        self.assertEqual(self.m.reach, 100)

    def test_keys(self):
        self.add("a 40.mp3", "b 30.mp3")
        self.click(20, self.my)
        for t in (10, 30):
            self.go(t)
            self.key("<KeyPress-s>")
        self.assertEqual((self.songs()[:3], self.m.selected), ([("a1", 0, 10), ("a3", 10, 30), ("a4", 30, 40)], ("music", "a3")))
        self.assertEqual(len(self.m.rows("clips")), 1)
        self.key("<KeyPress-3>")
        self.assertIn("always play at 1x", self.said())
        self.assertEqual(self.m.rows("clips")[0]["speed"], 1)
        self.key("<KeyPress-Delete>")
        self.assertEqual(self.m.ids("music"), ["a1", "a4", "a2"])
        self.m.select("music", "a2")
        self.key("<Alt-Left>")
        self.assertEqual(self.m.ids("music"), ["a1", "a2", "a4"])
        self.key("<Alt-Right>")
        self.key("<Alt-Right>")
        self.assertEqual(self.m.ids("music"), ["a1", "a4", "a2"])
        self.assertIn("no song after it", self.said())
        self.go(5)
        self.key("<KeyPress-i>")
        self.assertIn("inside this song", self.said())
        self.go(5)
        self.m.select("music", "a1")
        self.key("<KeyPress-o>")
        self.assertEqual(self.songs()[0], ("a1", 0, 5))
        self.go(97)
        self.key("<KeyPress-s>")
        self.assertIn("inside a song", self.said())
        for _ in range(3):
            self.key("<Control-z>")
        self.assertEqual(self.m.ids("music"), ["a1", "a4", "a2"])

    def test_copy_and_paste(self):
        self.add("a 40.mp3", "b 30.mp3")
        self.m.set_music(crossfade=0)
        self.m.set_song("a2", silence=2)
        self.m.set_song("a2", gain=-3)
        self.m.select("music", "a2")
        self.key("<Control-c>")
        self.key("<KeyPress-d>")
        self.assertEqual((self.m.ids("music"), len(self.m.spec["music"]["items"])), (["a1"], 1))                 # the silence went too
        self.go(10)
        self.key("<Control-v>")                                                  # in the first half of a: before it
        self.assertEqual([(r.get("file"), r.get("gap"), r.get("gain")) for r in self.m.spec["music"]["items"]],
                         [(None, 2, None), ("s2", None, -3), ("s1", None, 0)])
        self.assertAlmostEqual(self.ws.t, 32, delta=0.1)
        self.key("<Control-v>")                                                  # and again: from there on
        self.assertEqual([r["file"] for r in self.m.rows("music")], ["s2", "s2", "s1"])
        self.click(10, self.y(0))
        self.key("<Control-c>")                                                  # clips as before
        self.key("<Control-v>")
        self.assertGreater(len(self.m.rows("clips")), 1)

    def test_drawing(self):
        self.add("a 40.mp3", "b 30.mp3")
        self.ws.timeline.refresh()
        c, v = self.ws.timeline.canvas, self.ws.timeline
        self.assertEqual(len(c.find_withtag("cross")), 1)
        waves = [w for w in c.find_withtag("wave") if c.itemcget(w, "fill") == v.SONG_WAVE]
        self.assertEqual(len(waves), 2)

        def height(w):
            x1, y1, x2, y2 = c.bbox(w)
            return y2 - y1
        low = height(waves[0])
        self.ws.page.mode._command("Music first")
        self.pump()
        waves = [w for w in c.find_withtag("wave") if c.itemcget(w, "fill") == v.SONG_WAVE]
        self.assertGreater(height(waves[0]), 2 * low)
        # under a cue it is drawn lower
        self.m.envelope = mu.envelope(self.m.spec["music"], [(10, 20)])
        v.redraw()
        wave = [w for w in c.find_withtag("wave") if c.itemcget(w, "fill") == v.SONG_WAVE][0]
        pts = c.coords(wave)
        top = {round(x): y for x, y in zip(pts[::2], pts[1::2]) if y < self.my}
        near = lambda t: top[min(top, key=lambda x: abs(x - self.x(t)))]           # noqa: E731
        self.assertGreater(near(15), near(5) + 3)
        self.assertAlmostEqual(near(25), near(5), delta=0.5)

    def test_repeated_songs_are_only_shown(self):
        self.add("a 30.mp3")
        self.assertIn("The music ends 70 s before the video.", self.text())
        self.press("Repeat it")
        self.assertEqual(len(self.spans()), 4)
        self.assertNotIn("before the video", self.text())
        self.click(50, self.my)
        self.assertEqual(self.m.selected, ("music", "a1"))
        self.drag(50, 10, self.my)
        self.assertEqual((self.m.ids("music"), self.songs()), (["a1"], [("a1", 0, 30)]))


class Pages(MusicBase):
    def setUp(self):
        super().setUp()
        self.open()

    def test_music_page(self):
        self.go(50)
        self.ws.split()
        self.m.set_mute(["v1"], True)
        self.add("a 40.mp3", "b 30.mp3")
        self.ws.show_project()
        self.press("Music: level, crossfade, tracklist")
        page = self.ws.page
        self.assertIsInstance(page, MusicPage)
        page.mode._command("Music first")
        self.pump()
        self.assertEqual([r.get("mute") for r in self.m.rows("clips")], [True, True])
        self.assertIn("sound of 1 clip is off", self.said())
        page.mode._command("Background")
        self.pump()
        self.assertEqual([r.get("mute") for r in self.m.rows("clips")], [True, None])       # what the user muted stays
        for row, text, key, value in ((page.level, "-15,5 dB", "level", -15.5), (page.crossfade, "3", "crossfade", 3), (page.fade_in, "1.5", "fade_in", 1.5),
                                      (page.fade_out, "0", "fade_out", 0)):
            self.type(row.field, text)
            self.assertEqual(self.m.spec["music"][key], value)
        self.type(page.crossfade.field, "99")
        self.assertIn("from 0 to 20", self.said())
        self.assertEqual((self.m.spec["music"]["crossfade"], page.crossfade.field.entry.get()), (3, "3"))
        page.duck._command("Off")
        page.repeat._command("On")
        self.assertEqual((self.m.spec["music"]["duck"], self.m.spec["music"]["repeat"]), (False, True))
        self.pump()
        self.assertIn("00:00 A 40\n00:37 B 30", self.text())
        self.assertIn("fewer than 3 songs", self.text())
        self.press("Copy")
        self.assertEqual(self.win.clipboard_get(), "00:00 A 40\n00:37 B 30")
        self.press("✕")
        self.assertIsInstance(self.ws.page, ProjectPage)

    def test_the_name_of_the_track_is_a_button(self):
        self.add("a 40.mp3")
        self.click(10, self.y(0))
        self.assertIsInstance(self.ws.page, ClipPage)
        g = self.ws.timeline._gutter
        g.event_generate("<Button-1>", x=20, y=self.y(1))
        self.pump()
        self.assertIsInstance(self.ws.page, ClipPage)
        g.event_generate("<Button-1>", x=20, y=self.my)
        self.pump()
        self.assertIsInstance(self.ws.page, MusicPage)
        self.assertIsNone(self.m.selected)

    def test_songs_behind_the_end(self):
        self.add("a 90.mp3", "b 30.mp3", "c 30.mp3")
        self.assertIn("1 behind the end", self.said())
        self.assertIn("not heard: C 30.", self.text())
        before = self.songs()
        self.press("Trim music to the video")
        self.assertEqual(self.songs(), [("a1", 0, 90), ("a2", 0, 12)])
        self.assertNotIn("not heard", self.text())
        self.assertIn("0:46.0 of music", self.said())
        self.assertFalse(self.ws.page.cut.winfo_manager())
        self.assertEqual((self.m.reach, self.ws.timeline.vp.duration), (100, 100))
        self.ws.undo()
        self.assertEqual(self.songs(), before)

    def test_the_timeline_goes_on_to_the_end_of_the_music(self):
        v, c = self.ws.timeline, self.ws.timeline.canvas
        self.assertFalse(self.ws.fit_video.winfo_manager())
        self.add("a 90.mp3", "b 30.mp3", "c 30.mp3")
        self.assertEqual(self.spans(), [("a1", 0, 88), ("a2", 88, 116), ("a3", 116, 146)] if self.m.spec["music"]["crossfade"] else None)
        self.assertEqual((v.vp.duration, v.vp.t1, self.m.total), (self.m.reach, self.m.reach, 100))         # both ends are seen
        words = [c.itemcget(i, "text") for i in c.find_withtag("end") if c.type(i) == "text"]
        self.assertEqual([w.split()[-1] for w in words], ["+0:46.0"])
        self.assertEqual(len(c.find_withtag("unheard")), 2)                      # a part of b, all of c
        self.click(130, self.my)                                                 # selected; the playhead stays in the video
        self.assertEqual(self.m.selected, ("music", "a3"))
        self.assertIn("1:56.0, after the video", self.text())
        self.assertEqual((v.playhead <= 100, self.ws.t <= 100), (True, True))
        self.drag(130, 3, self.my)                                               # and into the video
        self.assertEqual(self.m.ids("music"), ["a3", "a1", "a2"])
        self.ws.undo()
        self.click(130, self.my)
        self.key("<KeyPress-Delete>")
        self.assertEqual(self.m.ids("music"), ["a1", "a2"])
        cues = len(self.m.rows("voice"))
        v._on_double(mock.Mock(x=self.x(110), y=self.y(2), state=0))
        self.mouse("<ButtonRelease-1>", 110, self.y(2))
        self.pump()
        self.assertEqual(len(self.m.rows("voice")), cues)                        # nothing can be added there
        self.press("Fit video", self.ws)
        self.assertAlmostEqual(v.vp.t1, 103, delta=0.01)
        self.press("Fit", self.ws)
        self.assertEqual(v.vp.t1, self.m.reach)
        self.m.set_music(repeat=True)                                            # nothing to repeat
        self.assertEqual(len(self.spans()), 2)

    def test_a_song_goes_where_it_is_dragged(self):
        v, c = self.ws.timeline, self.ws.timeline.canvas
        self.add("a 20.mp3", "b 20.mp3", "c 20.mp3")
        self.m.set_music(crossfade=0)
        self.pump()
        self.go(5)
        steps = len(self.m.history._past)
        self.mouse("<ButtonPress-1>", 30, self.my)                               # b, 7 s later
        self.mouse("<B1-Motion>", 35, self.my, state=0x100)
        self.mouse("<B1-Motion>", 37, self.my, state=0x100)
        self.assertEqual(len(c.find_withtag("landing")), 1)
        self.assertAlmostEqual(c.coords("landing")[0], self.x(27), delta=2)
        self.mouse("<ButtonRelease-1>", 37, self.my)
        self.pump()
        self.assertEqual(len(self.m.history._past), steps + 1)
        (_, _, _), (_, a, b), (_, a3, _) = self.spans()
        self.assertAlmostEqual(a, 27, delta=0.3)
        self.assertAlmostEqual(a3, b, delta=0.01)                                # c was joined to it
        self.assertEqual([c.itemcget(i, "text") for i in c.find_withtag("silence") if c.type(i) == "text"], [f"{a - 20:.1f} s"])
        self.assertAlmostEqual(self.ws.page.silence.read(), a - 20, delta=0.01) if hasattr(self.ws.page.silence, "read") else None
        self.drag(60, 66, self.my)                                               # c away from b, then b towards it: c stays
        c0 = self.spans()[2][1]
        self.assertGreater(c0, 50)
        self.drag(37, 39, self.my)
        self.assertEqual(self.spans()[2][1], c0)
        self.assertGreater(self.spans()[1][1], a + 1)
        self.drag(39, 39 - (self.spans()[1][1] - 20) + 0.4, self.my)              # near a: joined
        self.assertEqual(self.spans()[1][1], 20)
        self.assertEqual(self.spans()[2][1], c0)
        v._on_double(mock.Mock(x=self.x(45), y=self.my, state=0))                  # the silence before c is closed
        self.mouse("<ButtonRelease-1>", 45, self.my)
        self.pump()
        self.assertEqual(self.spans(), [("a1", 0, 20), ("a2", 20, 40), ("a3", 40, 60)])
        self.assertFalse(c.find_withtag("silence"))

    def test_a_dragged_song_is_drawn_to_the_border_of_a_clip(self):
        self.go(50)
        self.ws.split()
        self.add("a 20.mp3")
        self.drag(10, 60.4, self.my)
        self.assertEqual(self.spans(), [("a1", 50, 70)])
        self.drag(60, 90.3, self.my)                                             # its end to the end of the video
        self.assertEqual(self.spans(), [("a1", 80, 100)])
        self.drag(90, 100, self.my)                                              # and out of it
        self.assertGreater(self.m.reach, 105)
        self.mouse("<ButtonPress-1>", 95, self.my)
        self.mouse("<B1-Motion>", 30, self.my, state=0x100)
        self.key("<Escape>")
        self.mouse("<ButtonRelease-1>", 30, self.my)
        self.assertGreater(self.spans()[0][1], 85)

    def test_an_overlay_cannot_be_dragged_out_of_the_video(self):
        self.add("a 150.mp3")
        one = self.m.add("overlay", 60)
        a, b = self.m.span("overlay", one)
        self.drag((a + b) / 2, 140, self.y(1))
        self.assertAlmostEqual(self.m.span("overlay", one)[1], 100, delta=0.05)
        self.assertAlmostEqual(self.m.span("overlay", one)[0], 100 - (b - a), delta=0.05)

    def test_song_page(self):
        self.add("a 40.mp3", "b 30.mp3")
        self.click(50, self.my)
        page = self.ws.page
        self.assertIn("b 30.mp3", self.text())
        self.assertIn("0:38.0", self.text())
        title, start, end = page.fields[:3]
        self.type(title, "Pagi yang cerah")
        self.assertEqual(self.m.spec["music"]["files"][1]["title"], "Pagi yang cerah")
        self.assertEqual(self.m.name("music", "a2"), "Pagi yang cerah")
        self.type(start, "2")
        self.type(end, "0:25")
        self.assertEqual(self.songs()[1], ("a2", 2, 25))
        self.type(page.gain.field, "-4")
        self.type(page.silence.field, "3")
        self.assertEqual((self.m.row("music", "a2")["gain"], self.spans()[1]), (-4, ("a2", 43, 66)))
        self.assertIn("0:43.0", self.text())
        self.type(page.silence.field, "0")
        self.assertEqual(self.spans()[1], ("a2", 38, 61))
        self.click(10, self.my)
        self.assertIs(self.ws.page, page)
        self.assertEqual(page.fields[0].entry.get(), "A 40")
        self.go(20)
        self.press("Split here")
        self.assertEqual([r[0] for r in self.songs()], ["a1", "a3", "a2"])
        self.mouse("<ButtonPress-1>", 30, self.my, state=1)
        self.pump()
        page = self.ws.page
        self.assertIn("2 songs", self.text())
        self.type(page.gain.field, "2")
        self.assertEqual([r["gain"] for r in self.m.rows("music")], [2, 2, -4])
        self.press("Delete songs")
        self.assertEqual(self.m.ids("music"), ["a2"])

    def test_volume_of_clips(self):
        self.go(50)
        self.ws.split()
        page = self.ws.page
        self.assertIsInstance(page, ClipPage)
        self.type(page.gain.field, "-6")
        self.assertEqual([r.get("gain") for r in self.m.rows("clips")], [-6, None])
        page.mute._command("Mute")
        self.pump()
        self.assertFalse(page.gain.winfo_manager())
        page.mute._command("On")
        self.pump()
        self.assertTrue(page.gain.winfo_manager())
        self.m.select_clips(["v1", "v2"])
        self.pump()
        page = self.ws.page
        self.assertIsInstance(page, ClipsPage)
        self.assertEqual(page.gain.field.entry.get(), "")                     # some this way, some that
        page.commit()
        self.assertEqual([r.get("gain") for r in self.m.rows("clips")], [-6, None])
        self.type(page.gain.field, "3")
        self.assertEqual([r.get("gain") for r in self.m.rows("clips")], [3, 3])
        page.mute._command("Mute")
        self.pump()
        self.assertFalse(page.gain.winfo_manager())


class Files(MusicBase):
    def test_gone_and_changed(self):
        self.open()
        self.add("a 40.mp3", "b 30.mp3")
        path, other = self.files("a 40.mp3", "x 50.mp3")
        os.remove(path)
        self.m.refresh()
        self.pump()
        self.assertIn("The song a 40.mp3 is gone.", self.text())
        self.assertIn("music+warn", {it.style for it in self.ws.timeline.items})
        with mock.patch("editor.workspace.filedialog.askopenfilename", return_value=other):
            self.press("Choose the file again")
            self.pump(0.4)
        f = self.m.spec["music"]["files"][0]
        self.assertEqual((f["path"], f["seconds"], f["title"], f["lufs"]), ("x 50.mp3", 50, "A 40", -9))
        self.assertEqual(self.songs()[0], ("a1", 0, 40))
        os.utime(other, (1, 1))
        self.m.refresh()
        self.pump()
        self.assertIn("x 50.mp3 changed", self.text())
        self.press("Keep the edit")
        self.pump(0.4)
        self.assertNotIn("changed", self.text())
        self.assertEqual({w.kind for w in self.m.warnings}, {"music_short"})

    def test_watched_while_open(self):
        self.open()
        self.add("a 90.mp3")
        self.assertIn(os.path.join(self.dir, "a 90.mp3"), self.ws._files()[1])
        os.remove(os.path.join(self.dir, "a 90.mp3"))
        self.ws._files_changed({os.path.join(self.dir, "a 90.mp3")}, {})
        self.assertIn("a 90.mp3 is gone", self.said())
        self.assertEqual({w.kind for w in self.m.warnings}, {"song_missing", "music_short"})

    def test_an_edit_with_music(self):
        """Opened, edited, saved, undone; its music stays as it is."""
        self.open()
        song = {"path": os.path.join(self.dir, "gone.mp3"), "source": None, "title": "Gone", "seconds": 40.0, "lufs": -14.0, "peak": -3.0}
        self.m.change(music=me.set_mode(me.add(self.m.spec, self.video, [song]).spec, self.m.seq, "back").spec["music"])
        music = self.m.spec["music"]
        self.assertEqual((len(music["items"]), music["mode"]), (1, "back"))
        self.pump()
        self.assertEqual({w.kind for w in self.m.warnings}, {"song_missing", "music_short"})
        self.assertIn("The song gone.mp3 is gone.", self.text())
        gone = next(w for w in self.m.warnings if w.kind == "song_missing")
        self.ws.show_block(gone.track, gone.id)
        self.assertIsInstance(self.ws.page, SongPage)
        self.assertIn("The song gone.mp3 is gone.", self.text())
        with mock.patch("editor.workspace.filedialog.askopenfilename", return_value=""):       # the dialog was left again
            self.ws.fix(gone)
        self.pump()
        self.ws.show_block()
        self.m.split(20)
        self.go(30)
        self.pump()
        self.assertEqual((len(self.m.rows("clips")), self.m.spec["music"]), (2, music))
        self.ws.undo()
        self.assertEqual((len(self.m.rows("clips")), self.m.spec["music"]), (1, music))
        self.assertTrue(self.m.save_now())
        with open(os.path.splitext(self.video)[0] + ".edit.json", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["music"], music)
        self.open(self.other)
        self.assertEqual(self.m.spec["music"]["items"], [])
        self.open()
        self.assertEqual(self.m.spec["music"], music)

    def test_a_gone_song_on_the_render_page(self):
        self.open()
        self.m.split(50)
        self.add("a 40.mp3", "b 30.mp3", "c 90.mp3", "d 20.mp3")                # d lies behind the end of the video
        os.remove(os.path.join(self.dir, "d 20.mp3"))
        self.m.refresh()
        self.ws.show_render()
        self.pump()
        self.assertIn("Start", self.buttons(self.ws.page))                       # nobody would hear it
        os.remove(os.path.join(self.dir, "b 30.mp3"))
        self.m.refresh()
        self.pump()
        self.assertIn("The song b 30.mp3 is gone. Click it on the Music track", self.text())
        self.assertNotIn("Start", self.buttons(self.ws.page))
        self.ws.page._pick(each=True)
        self.assertIn("or render without the music", self.text())
        self.tick("With the music under each clip")
        self.assertNotIn("is gone", self.text())
        self.assertIn("Start", self.buttons(self.ws.page))
        asked = []

        class Fake:
            def __init__(self, video, spec, on_progress, clips=(), quality="full", **more):
                asked.append((list(clips), more))
                self.files = list(each_outputs(video, test.m.seq, quality).values())

            def run(self):
                os.makedirs(os.path.dirname(self.files[0]), exist_ok=True)
                for p in self.files:
                    open(p, "wb").close()
                return Result(ok=True, output=os.path.dirname(self.files[0]), outputs=self.files)
        test, self.ws.job._each = self, Fake
        self.press("Start")
        self.pump(0.3)
        self.assertEqual(asked, [(["v1", "v2"], {"music": False})])
        self.assertIn("Done", self.text())
        self.press("Render again")
        self.assertIn("All of these files exist already and will be replaced", self.text())
        self.m.set_music(level=-3)                                               # files without music do not get old by that
        self.pump()
        self.assertIn("All of these files exist already and will be replaced", self.text())
        self.files("b 30.mp3")
        self.m.refresh()
        self.pump()
        self.tick("With the music under each clip")
        self.assertIn("older than the last edit", self.text())
        self.press("Start")
        self.pump(0.3)
        self.assertEqual(asked[-1], (["v1", "v2"], {}))

    def tick(self, text):
        box = next(b for b in self.widgets(self.ws.page, ctk.CTkCheckBox) if b.cget("text") == text)
        box.toggle()
        self.pump()

    def test_without_music_nothing_is_different(self):
        self.open()
        self.go(20)
        self.ws.split()
        self.assertEqual((self.m.tracks, self.m.envelope, self.m.song_files, self.m.unmeasured), (("clips", "overlay", "voice"), [(0.0, 0.0)], [], []))
        self.assertNotIn("Music: level, crossfade, tracklist", self.buttons(self.ws))
        self.assertEqual(cs.default_edit()["music"], self.m.spec["music"])
        self.assertEqual((self.ws.music.track, self.ws.music._threads), (None, []))
        self.assertTrue(all(len(s) == 4 for s in self.speeds[-1]["segs"]))
        self.ws.show_render()
        self.ws.page._pick(each=True)
        self.assertEqual(self.widgets(self.ws.page, ctk.CTkCheckBox), [])
        self.assertIn("Audio…", {b.cget("text") for b in self.widgets(self.ws.bar, ctk.CTkButton)})


if __name__ == "__main__":
    unittest.main()
