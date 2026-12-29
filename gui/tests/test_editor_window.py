"""vfast Editor's window with real Tk widgets; mpv is NOT started (its position is faked) and ffmpeg does not render.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_window"""
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import customtkinter as ctk  # noqa: E402
from PIL import Image  # noqa: E402

from core.edit_render import RenderError, Result  # noqa: E402
from core.sequence import Media  # noqa: E402
from editor import recent  # noqa: E402


class FakeRegistry:
    """Instead of HKEY_CURRENT_USER: the real key is neither read nor changed."""

    def __init__(self, key=None):
        self.key, self.told = key, 0

    def read(self):
        return self.key

    def write(self, value):
        self.key = value

    def delete(self):
        self.key = None

    def announce(self):
        self.told += 1


def no_network(*args):
    raise AssertionError("a test reached for the network")


class WindowBase(unittest.TestCase):
    TOTAL = 100.0
    MICS = ["USB Mic", "Webcam"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.video, self.other = (os.path.join(self.dir, n) for n in ("a.mp4", "b.mp4"))
        for p in (self.video, self.other):
            open(p, "w").close()
        self.pos, self.seeks, self.graphs, self.speeds, self.shown, self.toggles, self.loads = 0.0, [], [], [], [], [], []

        def went(t):
            self.pos = t
            self.seeks.append(round(t, 2))
        def shown(s, edl, aid, graph, start, state):
            self.shown.append((edl, aid, graph, start, state))
            self.graphs.append(graph)
            self.speeds.append(state)
            self.pos = start
        embed, clips = "widgets.mpv_embed.MpvEmbed.", "editor.clip_embed.ClipEmbed."
        env = mock.patch.dict(os.environ, {"VFAST_SETTINGS": os.path.join(self.dir, "settings.json")})
        self.registry = FakeRegistry()
        for p in (env, mock.patch("editor.key_store.registry", self.registry),
                  mock.patch("core.voiceover.urllib_transport", no_network),
                  mock.patch("editor.recording.list_microphones", lambda: list(self.MICS)),
                  mock.patch("editor.cue_player._popen", side_effect=OSError("not in this test")),
                  mock.patch("editor.waves.peaks", lambda path, running=None, tell=None: self.sound(path)),
                  mock.patch("editor.window.open_media", lambda path: {"m1": self.probe(path)}),
                  mock.patch("editor.workspace.grab_final", lambda seq, t: Image.new("RGB", (640, 360), "gray")),
                  mock.patch(embed + "load", lambda s, path, **kw: self.loads.append((path, kw))),
                  mock.patch(clips + "show_clips", shown),
                  mock.patch(clips + "seek_on", lambda s, t: went(t)),
                  mock.patch(embed + "is_running", lambda s: True),
                  mock.patch(embed + "get_time_pos_async", lambda s, cb: cb(self.pos)),
                  mock.patch(embed + "seek_to", lambda s, t, pause=True: went(t)),
                  mock.patch(embed + "seek_to_throttled", lambda s, t: went(t)),
                  mock.patch(embed + "toggle_pause", lambda s: self.toggles.append(1)),
                  mock.patch(embed + "set_video_filter", lambda s, g: self.graphs.append(g)),
                  mock.patch(embed + "set_ranges", lambda s, payload, sim=None: self.speeds.append(payload))):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("ELEVENLABS_API_KEY", None)                         # patch.dict brings it back
        self.addCleanup(setattr, tk, "_default_root", tk._default_root)
        self.new_window()
        self.addCleanup(self.close)

    def sound(self, path):
        return b""

    def probe(self, path):
        if "broken" in path:
            raise RenderError("no video in this file")
        return Media(path, self.TOTAL, 640, 360, Fraction(30), "h264", True)

    def new_window(self):
        from editor.window import EditorWindow
        # a window that other tests left open (test_cut_panel) would get the pictures of this one
        tk._default_root = None
        try:
            self.win = EditorWindow()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        self.errors = []
        self.win.report_callback_exception = lambda kind, exc, tb: self.errors.append(exc)
        self.pump()

    def close(self):
        try:
            with mock.patch("editor.workspace.messagebox.askyesno", return_value=True):
                self.win.on_close()
        except tk.TclError:
            pass
        self.assertEqual(self.errors, [])

    def pump(self, sec=0.05):
        end = time.time() + sec
        while time.time() < end:
            self.win.update()
            time.sleep(0.005)

    def open(self, path=None):
        path = path or self.video
        self.win.open_video(path)
        for _ in range(400):
            self.pump(0.02)
            if self.win.ws is not None and self.win.ws.model.video == path:
                break
        else:
            self.fail("did not open")
        self.pump(0.15)
        self.ws, self.m = self.win.ws, self.win.ws.model

    def widgets(self, root, cls):
        out = [root] if isinstance(root, cls) else []
        for c in root.winfo_children():
            out += self.widgets(c, cls)
        return out

    def buttons(self, root=None):
        return {b.cget("text"): b for b in self.widgets(root or self.ws.page, ctk.CTkButton)}

    def press(self, text, root=None):
        self.buttons(root)[text].invoke()
        self.pump()

    def text(self, root=None):
        return "\n".join(str(w.cget("text")) for w in self.widgets(root or self.ws.page, ctk.CTkLabel))

    def said(self):
        return self.ws.said.cget("text")

    def x(self, t):
        return round(self.ws.timeline.vp.x_of(t))

    def y(self, track):
        v = self.ws.timeline
        return v._lane_y0() + v._first_row[track] * v.LANE_H + v.LANE_H // 2

    def mouse(self, seq, t, y, **kw):
        self.ws.timeline.canvas.event_generate(seq, x=self.x(t), y=y, **kw)

    def click(self, t, y):
        self.mouse("<ButtonPress-1>", t, y)
        self.mouse("<ButtonRelease-1>", t, y)
        self.pump()

    def drag(self, t0, t1, y):
        self.mouse("<ButtonPress-1>", t0, y)
        self.mouse("<B1-Motion>", (t0 + t1) / 2, y, state=0x100)
        self.mouse("<B1-Motion>", t1, y, state=0x100)
        self.mouse("<ButtonRelease-1>", t1, y)
        self.pump()

    def go(self, t):
        self.ws.seek(t)
        self.pump(0.02)

    def key(self, seq, widget=None):
        self.win.focus_force()
        (widget or self.win).focus_force()
        self.win.update()
        (widget or self.win).event_generate(seq)
        self.pump()

    def type(self, field, text):
        field.entry.delete(0, "end")
        field.entry.insert(0, text)
        field.entry._entry.event_generate("<Return>")
        field.commit()
        self.pump()


class Start(WindowBase):
    def test_recent_opens_and_a_missing_one_can_be_removed(self):
        self.win.start.destroy()
        gone = os.path.join(self.dir, "gone.mp4")
        recent.opened(gone)
        recent.opened(self.video)
        self.win.show_start()
        start = self.win.start
        self.assertIn("File not found", self.text(start))
        start._choose(gone)
        self.assertIn("not there any more", self.text(start))
        self.assertIsNone(self.win.ws)
        [b for b in self.widgets(start.list, ctk.CTkButton)][1].invoke()
        self.pump()
        self.assertEqual(recent.videos(), [self.video])
        self.assertNotIn("gone.mp4", self.text(start.list))
        start._choose(self.video)
        self.pump(0.4)
        self.assertEqual(self.win.ws.model.video, self.video)

    def test_a_file_that_is_no_video(self):
        bad = os.path.join(self.dir, "broken.mp4")
        open(bad, "w").close()
        self.win.open_video(bad)
        self.pump(0.3)
        self.assertIn("broken.mp4 cannot be opened: no video", self.text(self.win.start))
        self.open()
        self.win.open_video(bad)
        self.pump(0.3)
        self.assertIn("cannot be opened", self.said())
        self.assertEqual(self.win.ws.model.video, self.video)
        self.assertEqual(recent.videos(), [self.video])

    def test_missing_tools(self):
        self.win.start.destroy()
        with mock.patch("editor.window.mpv_path", return_value="Z:/mpv.exe"):
            self.win.show_start()
        self.assertIn("mpv.exe", self.text(self.win.start))
        self.assertEqual(self.win.start.open_button.cget("state"), "disabled")


class Editing(WindowBase):
    def setUp(self):
        super().setUp()
        self.open()

    def clips(self):
        return [(r["id"], r["in"], r["out"], r["speed"]) for r in self.m.rows("clips")]

    def cut_out(self, a, b):
        """As a user does it: Split at both ends, Delete."""
        for t in (a, b):
            self.go(t)
            self.key("<KeyPress-s>")
        self.key("<KeyPress-Delete>")

    def test_opens_paused_on_project(self):
        path, kw = self.loads[0]
        self.assertEqual(path, "--idle=yes")
        self.assertIn("--pause", kw["options"])
        edl, aid, graph, start, state = self.shown[0]
        self.assertTrue(edl.startswith("edl://") and self.video in edl)
        self.assertEqual((aid, graph, start, state["segs"], state["length"]), (1, "", 0.0, [[0, 100, 1.0, 0]], 100.0))
        self.assertIn("Project", self.text())
        names = self.buttons(self.win)
        self.assertTrue({"Split", "Delete", "Overlay ▾", "Voice", "Fit"} <= set(names))
        self.assertFalse({"Remove", "Speed-up", "Result view", "Draft 480p"} & set(names))

    def test_split_and_delete(self):
        loaded = len(self.shown)
        self.go(10)
        self.press("Split", self.win)
        self.assertEqual((self.clips(), self.m.selected), ([("v1", 0, 10, 1), ("v2", 10, 100, 1)], ("clips", "v1")))
        self.go(20)
        self.key("<KeyPress-S>")
        self.assertEqual(self.m.selected, ("clips", "v2"))                  # what lies between the two splits
        self.assertEqual(len(self.shown), loaded)                           # the picture is the same: nothing is loaded
        self.press("Split", self.win)
        self.assertIn("inside a clip", self.said())
        self.go(15)
        self.key("<KeyPress-d>")
        self.assertEqual(self.clips(), [("v1", 0, 10, 1), ("v3", 20, 100, 1)])
        self.m.undo()
        self.m.select("clips", "v2")
        self.pump()
        self.press("Delete", self.win)
        self.assertEqual(self.clips(), [("v1", 0, 10, 1), ("v3", 20, 100, 1)])
        self.assertEqual((self.m.selected, self.m.total, self.ws.timeline.vp.duration), (None, 90, 90))
        self.assertAlmostEqual(self.ws.t, 10, delta=0.02)                   # where it was cut out
        self.assertEqual(self.shown[-1][0].count(self.video), 2)
        self.assertAlmostEqual(self.shown[-1][3], 10, delta=0.02)
        self.go(50)
        self.ws.undo()
        self.assertAlmostEqual(self.ws.t, 60, delta=0.02)                   # the playhead stays on its picture
        self.assertEqual(self.m.total, 100)

    def test_trim_with_the_mouse(self):
        self.cut_out(40, 60)
        self.click(20, self.y(0))
        self.assertIn("Clip 1", self.text())
        self.drag(39.9, 30, self.y(0))                                      # the selected clip's edge
        self.assertAlmostEqual(self.clips()[0][2], 30, delta=0.2)
        self.assertAlmostEqual(self.m.total, 70, delta=0.2)
        self.assertAlmostEqual(self.ws.t, self.clips()[0][2] - 1 / 30, delta=0.02)      # its last picture
        a = self.m.seq.seconds(self.m.seq.items[1])[0]
        self.click(50, self.y(0))
        self.assertIn("Clip 2", self.text())
        self.drag(a + 0.1, a - 15, self.y(0))                               # brings material back
        self.assertAlmostEqual(self.clips()[1][1], 45, delta=0.3)
        self.drag(a + 0.1, a - 14.8, self.y(0))                             # snaps to where clip 1 ends in the file
        self.assertEqual(self.clips()[1][1], self.clips()[0][2])
        end = self.m.total
        self.drag(end - 0.1, end + 30, self.y(0))                           # there is no more
        self.assertEqual(self.clips()[1][2], 100)
        before = self.clips()
        self.drag(50, 20, self.y(0))                                        # the body does not move
        self.assertEqual(self.clips(), before)

    def test_edges_of_neighbours_can_both_be_grabbed(self):
        self.go(50)
        self.ws.split()
        self.m.select(None)
        self.pump()
        v, x = self.ws.timeline, self.x(50)
        self.assertEqual([(v._hit(x + d, self.y(0)).kind, v._hit(x + d, self.y(0)).index) for d in (-3, 2)], [("right", 0), ("left", 1)])
        self.m.select("clips", "v2")
        self.assertEqual(v._hit(x - 3, self.y(0)).index, 1)
        self.m.select("clips", "v1")
        self.assertEqual((v._hit(x + 3, self.y(0)).kind, v._hit(x + 3, self.y(0)).index), ("right", 0))

    def test_mouse_on_the_timeline(self):
        self.m.add("overlay", 10, "blur")
        self.drag(15, 25, self.y(1))                                      # the right edge
        self.assertAlmostEqual(self.m.span("overlay", "o1")[1], 25, delta=0.15)
        self.drag(18, 40, self.y(1))                                      # the body
        s, e = self.m.span("overlay", "o1")
        self.assertAlmostEqual(s, 32, delta=0.3)
        self.assertAlmostEqual(e - s, 15, delta=0.15)
        self.click(70, 10)                                                # ruler: the selection stays
        self.assertEqual(self.m.selected, ("overlay", "o1"))
        self.assertAlmostEqual(self.ws.t, 70, delta=0.2)
        self.assertAlmostEqual(self.seeks[-1], self.ws.t, delta=0.02)
        self.click(60, self.y(2))                                         # an empty track: nothing selected
        self.assertIsNone(self.m.selected)
        self.assertIn("Project", self.text())
        self.click(36, self.y(1))
        self.assertIn("Blur 1", self.text())
        self.ws.undo()
        self.assertAlmostEqual(self.m.span("overlay", "o1")[0], 10, delta=0.1)

    def test_an_overlay_with_a_gap(self):
        self.go(50)
        self.ws.split()
        self.m.trim("v1", "out", 40)
        self.m.add("overlay", 37, "blur")                                  # over the border at 40
        self.assertEqual(self.m.spans("overlay", "o1"), [(37, 42)])
        self.m.trim("v1", "out", 45)
        self.pump()
        self.assertEqual([(round(a, 3), round(b, 3)) for a, b in self.m.spans("overlay", "o1")], [(37, 40), (45, 47)])
        self.assertEqual(sum(it.key[0] == "overlay" for it in self.ws.timeline.items), 2)
        self.ws.timeline.zoom(8, 42)
        self.drag(38.5, 37.5, self.y(1))                                   # the body of one half: all of it moves
        (a, b), = self.m.spans("overlay", "o1")
        self.assertAlmostEqual(a, 36, delta=0.1)
        self.assertAlmostEqual(b, 46, delta=0.1)
        self.ws.undo()
        self.pump()
        self.drag(47, 48, self.y(1))                                       # its end: the gap is filled
        (a, b), = self.m.spans("overlay", "o1")
        self.assertAlmostEqual(a, 37, delta=0.01)
        self.assertAlmostEqual(b, 48, delta=0.1)

    def test_double_click_adds(self):
        for _ in range(2):
            self.mouse("<ButtonPress-1>", 50, self.y(2))
            self.mouse("<ButtonRelease-1>", 50, self.y(2))
        self.pump(0.7)
        self.assertEqual(self.m.selected, ("voice", "c1"))
        with mock.patch.object(self.ws, "popup_overlay") as ask:
            for _ in range(2):
                self.mouse("<ButtonPress-1>", 33, self.y(1))
                self.mouse("<ButtonRelease-1>", 33, self.y(1))
            self.pump(0.7)
        self.assertAlmostEqual(ask.call_args[0][0], 33, delta=0.2)
        self.assertEqual(len(self.clips()), 1)

    def test_wheel_shift_wheel_and_fit(self):
        v = self.ws.timeline
        v.canvas.event_generate("<MouseWheel>", x=300, y=50, delta=120)
        v.canvas.event_generate("<MouseWheel>", x=300, y=50, delta=120)
        self.assertLess(v.vp.span, 70)
        t0 = v.vp.t0
        v.canvas.event_generate("<Shift-MouseWheel>", x=300, y=50, delta=-120)
        self.assertGreater(v.vp.t0, t0)
        self.press("Fit", self.win)
        self.assertAlmostEqual(v.vp.span, 100)

    def test_start_and_end_take_the_playhead(self):
        self.m.add("overlay", 10, "blur")
        self.pump()
        self.go(30)
        self.press("End")
        self.assertEqual(self.m.span("overlay", "o1"), (10.0, 30.0))
        self.go(50)
        self.press("Start")
        self.assertEqual(self.m.span("overlay", "o1"), (10.0, 30.0))
        self.assertIn("Start must be before End", self.said())
        self.ws.timeline._moves, self.pos = 5, 22.0                        # playing: the player is asked, not the drawn line
        self.press("Start")
        self.assertEqual(self.m.span("overlay", "o1"), (22.0, 30.0))

    def test_in_and_out_of_a_clip_take_the_playhead(self):
        self.click(5, self.y(0))
        self.go(10)
        self.press("In")
        self.assertEqual((self.clips()[0][1:3], self.m.total), ((10, 100), 90))
        self.go(20)
        self.key("<KeyPress-o>")
        self.assertEqual(self.clips()[0][1:3], (10, 30))
        self.ws.go_end()
        self.assertAlmostEqual(self.ws.t, 20 - 1 / 30, delta=0.001)
        self.ws.go_start()
        self.press("In")
        self.assertIn("inside this clip", self.said())
        self.type(self.ws.page.fields[1], "0:42.5")
        self.type(self.ws.page.fields[0], "7")
        self.assertEqual(self.clips()[0][1:3], (7, 42.5))
        self.type(self.ws.page.fields[1], "9:00")                          # as far as the file goes
        self.assertEqual(self.clips()[0][2], 100)
        self.type(self.ws.page.fields[0], "abc")
        self.assertIn("Not a time", self.said())
        self.assertEqual(self.ws.page.fields[0].entry.get(), "00:00:07.000")

    def test_typed_times(self):
        self.m.add("overlay", 10, "blur")
        self.pump()
        start, end = self.ws.page.fields[:2]
        self.type(end, "0:42.5")
        self.type(start, "7")
        self.assertEqual(self.m.span("overlay", "o1"), (7.0, 42.5))
        self.type(start, "abc")
        self.assertEqual((start.entry.get(), self.m.span("overlay", "o1")[0]), ("00:00:07.000", 7.0))
        self.assertIn("Not a time", self.said())
        start.entry.delete(0, "end")                                       # typed, not confirmed, then another block is chosen
        start.entry.insert(0, "9")
        self.m.select(None)
        self.assertEqual(self.m.span("overlay", "o1")[0], 9.0)

    def test_keys(self):
        self.m.add("overlay", 10, "blur")
        self.go(12)
        self.key("<KeyPress-i>")
        self.go(14)
        self.key("<KeyPress-O>")
        self.assertEqual(self.m.span("overlay", "o1"), (12.0, 14.0))
        entry = self.ws.page.fields[0].entry._entry
        for seq in ("<KeyPress-Delete>", "<KeyPress-i>", "<KeyPress-s>"):   # while typing: the text, not the block
            self.key(seq, entry)
        self.assertEqual((len(self.m.spec["overlay"]), len(self.clips())), (1, 1))
        self.ws.page.sync()
        self.key("<KeyPress-Escape>", entry)
        self.key("<space>")
        self.assertEqual(len(self.toggles), 1)
        self.key("<KeyPress-Delete>")
        self.assertEqual(self.m.spec["overlay"], [])
        self.key("<Control-z>")
        self.assertEqual(len(self.m.spec["overlay"]), 1)
        self.key("<Control-y>")
        self.assertEqual(self.m.spec["overlay"], [])
        self.win.event_generate("<Control-Z>", state=0x6)                  # Caps Lock: still undo
        self.pump()
        self.assertEqual(len(self.m.spec["overlay"]), 1)
        self.win.event_generate("<Control-Z>", state=0x5)                  # Ctrl+Shift+Z
        self.pump()
        self.assertEqual(self.m.spec["overlay"], [])
        self.key("<Right>")
        self.assertAlmostEqual(self.ws.t, 19, delta=0.01)
        self.key("<Shift-Left>", self.ws.embed.surface)                     # also after a click on the picture
        self.assertAlmostEqual(self.ws.t, 18, delta=0.01)
        self.key("<F1>")
        self.assertIn("Keyboard shortcuts", self.text())
        self.key("<KeyPress-Escape>")
        self.assertIn("Project", self.text())

    def test_speed_of_one_clip(self):
        self.go(10)
        self.ws.split()
        self.go(40)
        self.ws.split()                                                    # the middle one is selected
        loaded = len(self.shown)
        self.assertNotIn("sped-up", "" if not self.ws.page.quiet.winfo_manager() else "sped-up")
        self.assertEqual(self.ws.page.speed.cget("values"), ["0.5x", "2x", "3x", "4x", "6x", "8x"])
        self.ws.page.speed._command("8x")
        self.assertEqual([c[3] for c in self.clips()], [1, 8, 1])
        self.ws.page.speed._command("3x")
        self.pump(0.2)
        self.assertEqual((self.m.total, [c[3] for c in self.clips()]), (80, [1, 3, 1]))
        self.assertEqual([it.label.split(" · ")[0] for it in self.ws.timeline.items], ["Clip 1", "Clip 2  3x", "Clip 3"])
        self.assertEqual(self.speeds[-1]["segs"], [[0, 10, 1, 0], [10, 40, 3, 10], [40, 100, 1, 20]])
        self.assertEqual(len(self.shown), loaded)                          # the same pictures, only faster
        self.assertTrue(self.ws.page.quiet.winfo_manager())
        self.go(15)
        self.assertAlmostEqual(self.pos, 25, delta=0.02)
        self.pos = 34.0                                                    # the player went on
        self.pump(0.7)
        self.assertAlmostEqual(self.ws.t, 18, delta=0.02)
        self.type(self.ws.page.fields[2], "2,5")
        self.assertEqual((self.clips()[1][3], self.m.total), (2.5, 82))
        self.assertAlmostEqual(self.ws.t, 10 + 24 / 2.5, delta=0.05)       # still the same picture
        self.type(self.ws.page.fields[2], "50")
        self.assertEqual(self.clips()[1][3], 2.5)
        self.assertIn("0.5 to 8", self.said())
        self.ws.page.sound._command("Keep")
        self.pump(0.2)
        self.assertEqual(self.speeds[-1]["audio"], "keep")

    def test_deleting_everything(self):
        self.click(5, self.y(0))
        self.press("Delete", self.win)
        self.pump(0.2)
        self.assertEqual((self.m.total, self.ws.t, self.shown[-1][0]), (0, 0, ""))
        self.assertIn("nothing to render", self.text())
        self.press("Split", self.win)
        self.assertIn("no clip", self.said())
        self.ws.add_here("voice")
        self.assertIn("no room", self.said())
        self.click(5, self.y(0))
        self.ws.undo()
        self.assertEqual(self.m.total, 100)

    def test_other_clips_stop_the_cue_that_plays(self):
        self.m.split(50)
        self.pump()
        self.ws.cue_player.cue = "c1"
        with mock.patch.object(self.ws.cue_player, "stop", side_effect=lambda **kw: setattr(self.ws.cue_player, "cue", None)) as stop:
            self.m.set_speed("v2", 2)
            self.pump(0.2)
            self.assertFalse(stop.called)
            self.m.trim("v2", "in", 60)
            self.assertEqual(stop.call_count, 1)

    def test_what_goes_with_a_clip_is_told(self):
        self.go(10)
        self.ws.split()
        self.m.add("overlay", 20, "blur")
        self.m.add("voice", 30)
        self.m.select("clips", "v2")
        self.key("<KeyPress-Delete>")
        self.assertIn("1 overlay went with the clip, 1 cue lost its place", self.said())
        self.assertEqual(self.m.spec["overlay"], [])
        self.go(4)
        self.press("Move to playhead")
        self.assertEqual((self.m.span("voice", "c1")[0], self.m.warnings), (4, []))

    def test_a_file_that_is_gone_can_be_chosen_again(self):
        from core import clipedit as ce
        intro = os.path.join(self.dir, "intro.mp4")
        with mock.patch("editor.model.probe_media", self.probe):
            self.m._take(ce.insert(self.m.spec, self.m.seq, [self.probe(intro)], 0))
        self.assertEqual(self.m.total, 200)
        self.m.media["m2"] = __import__("dataclasses").replace(self.m.media["m2"], missing=True)
        with mock.patch("editor.preview.black_file", lambda folder, t: "black.mp4"), \
                mock.patch("editor.preview.silence_file", lambda folder, t: "silence.flac"):
            self.m.refresh()
            self.pump(0.2)
            self.assertIn("black.mp4", self.shown[-1][0])
            self.assertIn("intro.mp4 is gone", self.text())
            self.ws.show_render()
            self.assertIn("intro.mp4 is gone", self.text())
            self.assertNotIn("Start", self.buttons())
            self.ws.show_block()
            with mock.patch("editor.workspace.filedialog.askopenfilename", return_value=self.other), \
                    mock.patch("editor.workspace.probe_media", self.probe):
                self.press("Choose the file again")
                self.pump(0.3)
        self.assertEqual((self.m.spec["files"][1]["path"], self.m.warnings), ("b.mp4", []))
        self.assertIn(self.other, self.shown[-1][0])

    def add_overlay(self, n, path=None):
        self.ws._add_time = None
        with mock.patch("editor.workspace.filedialog.askopenfilename", return_value=path):
            self.ws.overlay_menu.invoke(n)
        self.pump()

    def test_text_page(self):
        self.go(20)
        self.add_overlay(0)
        page = self.ws.page
        for text in ("H", "Ha", "Hal", "Halo"):
            page.box.delete("1.0", "end")
            page.box.insert("1.0", text)
            page._typed()
        self.pump(0.2)
        self.assertEqual(self.m.current["text"], "Halo")
        self.assertIn("text-", self.graphs[-1])
        self.ws.undo()                                                     # the typing was one step
        self.assertEqual((self.m.current["text"], page.box.get("1.0", "end-1c")), ("Text", "Text"))
        page.dots["#ffd43b"].invoke()
        size = page.fields[2].entry
        size.delete(0, "end")
        size.insert(0, "90")
        size._entry.event_generate("<KeyRelease>")
        page.fields[2]._live()
        self.assertEqual((self.m.current["color"], self.m.current["size"]), ("#ffd43b", 90))
        self.type(page.fields[2], "9999")
        self.assertEqual((self.m.current["size"], size.get()), (90, "90"))
        self.type(page.fields[3], "-500")
        self.assertEqual(self.m.current["x"], 0)

    def test_blur_and_image_pages(self):
        self.add_overlay(1)
        self.ws.page.strength._command(33.2)
        self.type(self.ws.page.fields[4], "101")
        self.assertEqual((self.m.current["strength"], self.m.current["w"]), (33, 100))
        n = len(self.m.spec["overlay"])
        self.add_overlay(2, "")                                            # cancelled
        self.add_overlay(2, self.video)                                    # no picture
        self.assertEqual(len(self.m.spec["overlay"]), n)
        self.assertIn("not a picture", self.said())
        logo = os.path.join(self.dir, "logo.png")
        Image.new("RGB", (100, 50)).save(logo)
        self.add_overlay(2, logo)
        self.assertEqual((self.m.current["type"], self.m.current["w"]), ("image", 100))
        os.remove(logo)
        self.m.refresh()
        self.pump()
        self.assertIn("the image is gone", self.text())

    def start_moving(self):
        self.press("Move on the video")
        for _ in range(100):
            if self.ws.moving:
                break
            self.pump(0.02)
        self.assertTrue(self.ws.moving)
        self.pump()

    def on_stage(self, points):
        """Press at the first (video pixels), move over the rest, release."""
        st = self.ws.stage
        at = [tuple(round(v) for v in st._on_canvas((x, y, 0, 0))[:2]) for x, y in points]
        st.canvas.event_generate("<ButtonPress-1>", x=at[0][0], y=at[0][1])
        for x, y in at[1:]:
            st.canvas.event_generate("<B1-Motion>", x=x, y=y, state=0x100)
        st.canvas.event_generate("<ButtonRelease-1>", x=at[-1][0], y=at[-1][1])
        self.pump()

    def test_moving_an_overlay(self):
        self.go(20)
        self.add_overlay(1)
        self.m.place("o1", x=100, y=100, w=200, h=100)
        self.go(50)                                                        # not on it: the still shows its start
        self.start_moving()
        self.assertEqual(self.ws.t, 20.0)
        self.assertAlmostEqual(self.seeks[-1], 20.0, delta=0.02)
        self.assertTrue(self.ws.stage.canvas.winfo_ismapped() and not self.ws.embed.winfo_ismapped())
        steps = len(self.m.history._past)
        self.on_stage([(200, 150), (230, 160), (250, 190)])
        fx = self.m.current
        self.assertLessEqual(max(abs(fx["x"] - 150), abs(fx["y"] - 140)), 2)
        self.assertEqual(len(self.m.history._past), steps + 1)             # one drag = one undo step
        x, y = fx["x"], fx["y"]
        self.on_stage([(x + 200, y + 100), (x + 220, y + 120), (x + 260, y + 140)])      # a corner: larger
        fx = self.m.current
        self.assertLessEqual(max(abs(fx["w"] - 260), abs(fx["h"] - 140), abs(fx["x"] - x)), 3)
        self.ws.undo()
        self.assertTrue(self.ws.moving)
        self.assertEqual(self.m.current["w"], 200)
        self.assertEqual(self.ws.stage._current_box()[2], 200)
        self.m.add("overlay", 20, "text")                                  # another one at this moment: goes on with it
        self.pump()
        self.assertTrue(self.ws.moving)
        self.on_stage([(x + 20, y + 20)])                                  # a click on the first one picks it
        self.assertEqual(self.m.selected, ("overlay", "o1"))
        self.press("Done moving")
        self.assertFalse(self.ws.moving)
        self.assertTrue(self.ws.embed.winfo_ismapped())
        self.start_moving()
        self.click(70, 10)                                                 # going elsewhere ends it
        self.assertFalse(self.ws.moving)

    def test_splitting_under_a_still_picture(self):
        self.go(20)
        self.add_overlay(1)
        self.start_moving()
        self.m.trim("v1", "in", 5)                                         # another picture belongs there now
        self.pump()
        self.assertFalse(self.ws.moving)

    def test_problem_blocks_and_their_buttons(self):
        self.m.add("voice", 15)
        self.go(10)
        self.ws.split()
        self.m.trim("v2", "in", 20)
        self.pump()
        self.m.select("voice", "c1")
        self.pump()
        self.assertIn("Cue 1", self.text())
        labels = [it.label for it in self.ws.timeline.items]
        self.assertTrue(labels[-1].startswith("! Cue 1"))
        self.assertTrue(self.ws.timeline.canvas.find_withtag("warn"))
        self.ws.escape()
        self.press("Show")
        self.assertEqual(self.m.selected, ("voice", "c1"))
        self.go(30)
        self.press("Move to playhead")
        self.assertEqual((self.m.span("voice", "c1")[0], self.m.warnings), (30, []))
        self.assertFalse(self.ws.timeline.canvas.find_withtag("warn"))
        self.drag(30.3, 50.3, self.y(2))                                   # a cue can be moved, its End is no edge
        self.assertAlmostEqual(self.m.span("voice", "c1")[0], 50, delta=0.4)

    def test_field_left_by_a_press_on_the_timeline(self):
        """The value typed before the press is kept, and the drag that starts with that press goes on."""
        self.m.add("overlay", 10, "blur")
        self.pump()
        end = self.ws.page.fields[1].entry
        end._entry.focus_force()
        self.win.update()
        end.delete(0, "end")
        end.insert(0, "20")
        self.mouse("<ButtonPress-1>", 12, self.y(1))
        self.pump()
        self.mouse("<B1-Motion>", 22, self.y(1), state=0x100)
        self.mouse("<B1-Motion>", 32, self.y(1), state=0x100)
        self.mouse("<ButtonRelease-1>", 32, self.y(1))
        self.pump()
        self.assertAlmostEqual(self.m.span("overlay", "o1")[0], 30, delta=0.3)


class SavingAndRendering(WindowBase):
    def setUp(self):
        super().setUp()
        self.open()

    def test_saved_reopened_and_position(self):
        self.go(33)
        self.m.split(10)
        self.assertEqual(self.ws.saved.cget("text"), "Saving…")
        self.pump(0.7)
        self.assertEqual(self.ws.saved.cget("text"), "Saved")
        self.m.split(40)
        kept = {k: v for k, v in self.m.spec.items() if k != "source"}
        self.win.on_close()                                                # at once: the last change is not lost
        self.new_window()
        self.open()
        self.assertEqual({k: v for k, v in self.m.spec.items() if k != "source"}, kept)
        self.assertAlmostEqual(self.shown[-1][3], 33, delta=0.02)
        self.assertEqual(self.ws.t, 33)

    def test_switching_videos(self):
        self.m.add("overlay", 10)
        self.open(self.other)
        self.assertEqual(self.m.spec["overlay"], [])
        self.open(self.video)
        self.assertEqual(len(self.m.spec["overlay"]), 1)

    def test_failed_save(self):
        with mock.patch("core.sidecar.os.replace", side_effect=PermissionError("no")):
            self.m.add("overlay", 10)
            self.pump(0.7)
            self.assertIn("Not saved", self.ws.saved.cget("text"))
            self.assertTrue(self.ws.retry.winfo_ismapped())
            with mock.patch("editor.workspace.messagebox.askyesno", return_value=False) as ask:
                self.win.on_close()
            self.assertEqual(ask.call_count, 1)
            self.assertTrue(self.win.winfo_exists())
        self.ws.retry.invoke()
        self.pump()
        self.assertEqual(self.ws.saved.cget("text"), "Saved")
        self.assertFalse(self.ws.retry.winfo_ismapped())

    def test_read_only_folder_is_told_on_opening(self):
        with mock.patch("editor.model.can_write", return_value=False):
            self.open(self.other)
        self.assertIn("Read-only", self.ws.saved.cget("text"))
        self.ws.show_render()
        self.assertIn("read-only", self.text())
        self.assertNotIn("Start", self.buttons())

    def fake_render(self, result, wait=None):
        class Fake:
            def __init__(s, video, spec, on_progress):
                s.on_progress, s.halted = on_progress, False
                self.rendered = spec

            def run(s):
                s.on_progress("picture", 0.5)
                while wait and not wait() and not s.halted:
                    time.sleep(0.01)
                return Result(stopped=True) if s.halted else result

            def stop(s):
                s.halted = True
        self.ws.job._render = Fake

    def test_render_pages(self):
        go = []
        out = os.path.join(self.dir, "a_edit.mp4")
        with open(out, "wb") as f:
            f.write(b"0" * 1500000)
        self.fake_render(Result(ok=True, output=out), lambda: go)
        self.m.add("overlay", 5, "text", text=" ")
        self.press("Render", self.win)
        self.assertIn("it has no text yet", self.text())
        self.assertIn("will be replaced", self.text())
        self.press("Start")
        self.assertIn("Rendering", self.text())
        self.pump(0.1)
        self.assertIn("50%", self.text())
        self.m.split(10)                                                   # go on editing meanwhile
        self.pump()
        self.assertIn("Rendering 40%", self.buttons(self.win))
        self.assertEqual(len(self.rendered["clips"]), 1)
        go.append(1)
        self.pump(0.2)
        self.assertIn("finished", self.said())
        self.press("Render", self.win)
        self.assertIn("1.5 MB", self.text())
        with mock.patch("editor.workspace.play") as play, mock.patch("editor.workspace.subprocess.Popen") as explorer:
            self.press("Play")
            self.press("Open folder")
        play.assert_called_once_with(out)
        self.assertIn("a_edit.mp4", explorer.call_args[0][0])
        self.press("Render again")
        self.assertIn("Start", self.buttons())

    def test_stop(self):
        self.fake_render(None, lambda: False)
        self.press("Render", self.win)
        self.press("Start")
        with mock.patch("editor.workspace.messagebox.askyesno", return_value=False):
            self.win.on_close()                                            # no: stay
        self.assertTrue(self.ws.job.running)
        self.press("Stop")
        self.pump(0.2)
        self.assertIn("Stopped", self.text())
        self.assertIn("Start", self.buttons())

    def test_failure_shows_the_log(self):
        self.fake_render(Result(error="the disk is full"))
        self.press("Render", self.win)
        self.press("Start")
        self.pump(0.2)
        self.assertIn("the disk is full", self.text())
        os.makedirs(os.path.join(self.dir, "a.edit"))
        with open(os.path.join(self.dir, "a.edit", "render.log"), "w") as f:
            f.write("ffmpeg said this")
        self.press("Details")
        self.assertIn("ffmpeg said this", self.widgets(self.ws.page, ctk.CTkTextbox)[0].get("1.0", "end"))

    def test_menu(self):
        labels = [self.ws.menu.entrycget(i, "label") for i in range(self.ws.menu.index("end") + 1)]
        self.assertEqual(labels, ["Open…", "Open file location", "Script", "Settings", "Zen mode", "Keyboard shortcuts", "About"])
        self.ws.menu.invoke(6)
        self.pump()
        self.assertIn("vfast Editor 0.1.0", self.text())
        self.ws.menu.invoke(5)
        self.pump()
        self.assertIn("Ctrl + Z", self.text())
        with mock.patch("editor.window.filedialog.askopenfilenames", return_value=(self.other,)):
            self.ws.menu.invoke(0)
        self.pump(0.4)
        self.assertEqual(self.win.ws.model.video, self.other)
        with mock.patch("editor.workspace.subprocess.Popen") as explorer:
            self.win.ws.menu.invoke(1)
        self.assertIn("b.mp4", explorer.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
