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

from core.edit_render import RenderError, Result, Source  # noqa: E402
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
        self.pos, self.seeks, self.graphs, self.ranges, self.sims, self.toggles, self.loads = 0.0, [], [], [], [], [], []

        def went(t):
            self.pos = t
            self.seeks.append(round(t, 2))
        embed = "widgets.mpv_embed.MpvEmbed."
        env = mock.patch.dict(os.environ, {"VFAST_SETTINGS": os.path.join(self.dir, "settings.json")})
        self.registry = FakeRegistry()
        for p in (env, mock.patch("editor.key_store.registry", self.registry),
                  mock.patch("core.voiceover.urllib_transport", no_network),
                  mock.patch("editor.recording.list_microphones", lambda: list(self.MICS)),
                  mock.patch("editor.cue_player._popen", side_effect=OSError("not in this test")),
                  mock.patch("editor.window.probe", self.probe),
                  mock.patch("editor.workspace.grab", lambda path, t, frame=0: Image.new("RGB", (640, 360), "gray")),
                  mock.patch(embed + "load", lambda s, path, **kw: self.loads.append((path, kw))),
                  mock.patch(embed + "is_running", lambda s: True),
                  mock.patch(embed + "get_time_pos_async", lambda s, cb: cb(self.pos)),
                  mock.patch(embed + "seek_to", lambda s, t, pause=True: went(t)),
                  mock.patch(embed + "seek_to_throttled", lambda s, t: went(t)),
                  mock.patch(embed + "toggle_pause", lambda s: self.toggles.append(1)),
                  mock.patch(embed + "set_video_filter", lambda s, g: self.graphs.append(g)),
                  mock.patch(embed + "set_ranges", lambda s, payload, sim=None: self.ranges.append(payload)),
                  mock.patch(embed + "set_simulate", lambda s, on: self.sims.append(on))):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("ELEVENLABS_API_KEY", None)                         # patch.dict brings it back
        self.new_window()
        self.addCleanup(self.close)

    def probe(self, path):
        if "broken" in path:
            raise RenderError("no video in this file")
        return Source(path, self.TOTAL, 640, 360, Fraction(30), "h264", True)

    def new_window(self):
        from editor.window import EditorWindow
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

    def test_opens_paused_on_project(self):
        path, kw = self.loads[0]
        self.assertEqual((path, kw["options"]), (self.video, ("--pause",)))
        self.assertIn("Project", self.text())
        self.assertIn("Voice", self.buttons(self.win))
        self.assertNotIn("Draft 480p", self.buttons(self.win))

    def test_mouse_on_the_timeline(self):
        self.go(10)
        self.press("Remove", self.win)
        self.assertEqual(self.m.selected, ("remove", "r1"))
        self.drag(15, 25, self.y(0))                                      # the right edge
        self.assertAlmostEqual(self.m.span("remove", "r1")[1], 25, delta=0.15)
        self.drag(18, 40, self.y(0))                                      # the body
        s, e = self.m.span("remove", "r1")
        self.assertAlmostEqual(s, 32, delta=0.3)
        self.assertAlmostEqual(e - s, 15, delta=0.15)
        self.click(70, 10)                                                # ruler: the selection stays
        self.assertEqual((self.m.selected, self.seeks[-1]), (("remove", "r1"), round(self.ws.t, 2)))
        self.assertAlmostEqual(self.ws.t, 70, delta=0.2)
        self.click(60, self.y(1))                                         # an empty track: nothing selected
        self.assertIsNone(self.m.selected)
        self.assertIn("Project", self.text())
        self.click(36, self.y(0))
        self.assertIn("Remove 1", self.text())
        self.ws.undo()
        self.assertAlmostEqual(self.m.span("remove", "r1")[0], 10, delta=0.1)

    def test_double_click_adds(self):
        for track, kind in ((1, "fast"), (0, "remove")):
            for _ in range(2):
                self.mouse("<ButtonPress-1>", 50, self.y(track))
                self.mouse("<ButtonRelease-1>", 50, self.y(track))
            self.pump(0.7)
            self.assertEqual(len(self.m.rows(kind)), 1, kind)
        with mock.patch.object(self.ws, "popup_overlay") as ask:
            self.ws.add_at("overlay", 33.0)
        ask.assert_called_once_with(33.0)
        self.ws.add_at("voice", 5.0)
        self.assertEqual(self.m.selected, ("voice", "c1"))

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
        self.go(10)
        self.press("Speed-up", self.win)
        self.go(30)
        self.press("End")
        self.assertEqual(self.m.span("fast", "f1"), (10.0, 30.0))
        self.go(50)
        self.press("Start")
        self.assertEqual(self.m.span("fast", "f1"), (10.0, 30.0))
        self.assertIn("Start must be before End", self.said())
        self.ws.timeline._moves, self.pos = 5, 22.0                        # playing: the player is asked, not the drawn line
        self.press("Start")
        self.assertEqual(self.m.span("fast", "f1"), (22.0, 30.0))

    def test_typed_times(self):
        self.press("Remove", self.win)
        start, end = self.ws.page.fields
        self.type(end, "0:42.5")
        self.type(start, "7")
        self.assertEqual(self.m.span("remove", "r1"), (7.0, 42.5))
        self.type(start, "abc")
        self.assertEqual((start.entry.get(), self.m.span("remove", "r1")[0]), ("00:00:07.000", 7.0))
        self.assertIn("Not a time", self.said())
        start.entry.delete(0, "end")                                       # typed, not confirmed, then another block is chosen
        start.entry.insert(0, "9")
        self.m.select(None)
        self.assertEqual(self.m.span("remove", "r1")[0], 9.0)

    def test_keys(self):
        self.go(10)
        self.press("Remove", self.win)
        self.go(12)
        self.key("<KeyPress-i>")
        self.go(14)
        self.key("<KeyPress-O>")
        self.assertEqual(self.m.span("remove", "r1"), (12.0, 14.0))
        entry = self.ws.page.fields[0].entry._entry
        self.key("<KeyPress-Delete>", entry)                               # while typing: the text, not the block
        self.key("<KeyPress-i>", entry)
        self.assertEqual(len(self.m.spec["remove"]), 1)
        self.ws.page.sync()
        self.key("<KeyPress-Escape>", entry)
        self.key("<space>")
        self.assertEqual(len(self.toggles), 1)
        self.key("<KeyPress-Delete>")
        self.assertEqual(self.m.spec["remove"], [])
        self.key("<Control-z>")
        self.assertEqual(len(self.m.spec["remove"]), 1)
        self.key("<Control-y>")
        self.assertEqual(self.m.spec["remove"], [])
        self.win.event_generate("<Control-Z>", state=0x6)                  # Caps Lock: still undo
        self.pump()
        self.assertEqual(len(self.m.spec["remove"]), 1)
        self.win.event_generate("<Control-Z>", state=0x5)                  # Ctrl+Shift+Z
        self.pump()
        self.assertEqual(self.m.spec["remove"], [])
        self.key("<F1>")
        self.assertIn("Keyboard shortcuts", self.text())
        self.key("<KeyPress-Escape>")
        self.assertIn("Project", self.text())

    def test_speed_is_for_all_blocks(self):
        for t in (10, 40):
            self.go(t)
            self.press("Speed-up", self.win)
        self.ws.page.speed._command("4x") if hasattr(self.ws.page.speed, "_command") else self.m.change(fast_factor="4")
        self.assertAlmostEqual(self.m.tmap.output_length, 100 - 10 + 2.5, delta=0.1)
        self.type(self.ws.page.fields[-1], "2,5")
        self.assertEqual(self.m.spec["fast_factor"], "2.5")
        self.type(self.ws.page.fields[-1], "50")
        self.assertEqual(self.m.spec["fast_factor"], "2.5")
        self.assertIn("1.25 to 8", self.said())
        self.assertEqual([it.label.split(" · ")[0] for it in self.ws.timeline.items], ["2.5x", "2.5x"])
        self.pump(0.2)
        self.assertEqual(self.ranges[-1]["factor"], 2.5)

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
        self.assertEqual(self.seeks[-1], 20.0)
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

    def test_result_view(self):
        self.press("Result view", self.win)
        self.press("Result view", self.win)
        self.assertEqual(self.sims, [True, False])

    def test_problem_blocks_and_their_buttons(self):
        r = self.m.add("remove", 10)
        self.m.set_span("remove", r, 10, 20)
        self.m.add("voice", 15)
        self.pump()
        self.assertIn("Cue 1", self.text())
        labels = [it.label for it in self.ws.timeline.items]
        self.assertTrue(labels[-1].startswith("! Cue 1"))
        self.assertTrue(self.ws.timeline.canvas.find_withtag("warn"))
        self.ws.escape()
        self.press("Show")
        self.assertEqual(self.m.selected, ("voice", "c1"))
        self.press("Move after it")
        self.assertEqual((self.m.row("voice", "c1")["start"], self.m.warnings), ("00:00:20.000", []))
        self.assertFalse(self.ws.timeline.canvas.find_withtag("warn"))
        self.drag(20.3, 50.3, self.y(3))                                   # a cue can be moved, its End is no edge
        self.assertAlmostEqual(self.m.span("voice", "c1")[0], 50, delta=0.4)

    def test_field_left_by_a_press_on_the_timeline(self):
        """The value typed before the press is kept, and the drag that starts with that press goes on."""
        self.go(10)
        self.press("Remove", self.win)
        end = self.ws.page.fields[1].entry
        end._entry.focus_force()
        self.win.update()
        end.delete(0, "end")
        end.insert(0, "20")
        self.mouse("<ButtonPress-1>", 12, self.y(0))
        self.pump()
        self.mouse("<B1-Motion>", 22, self.y(0), state=0x100)
        self.mouse("<B1-Motion>", 32, self.y(0), state=0x100)
        self.mouse("<ButtonRelease-1>", 32, self.y(0))
        self.pump()
        self.assertAlmostEqual(self.m.span("remove", "r1")[0], 30, delta=0.3)


class SavingAndRendering(WindowBase):
    def setUp(self):
        super().setUp()
        self.open()

    def test_saved_reopened_and_position(self):
        self.go(33)
        self.m.add("remove", 10)
        self.pump()
        self.assertEqual(self.ws.saved.cget("text"), "Saving…")
        self.pump(0.7)
        self.assertEqual(self.ws.saved.cget("text"), "Saved")
        self.m.add("fast", 40)
        kept = {k: v for k, v in self.m.spec.items() if k != "source"}
        self.win.on_close()                                                # at once: the last change is not lost
        self.new_window()
        self.open()
        self.assertEqual({k: v for k, v in self.m.spec.items() if k != "source"}, kept)
        self.assertEqual(self.loads[-1][1]["start"], "33.000")

    def test_switching_videos(self):
        self.m.add("remove", 10)
        self.open(self.other)
        self.assertEqual(self.m.spec["remove"], [])
        self.open(self.video)
        self.assertEqual(len(self.m.spec["remove"]), 1)

    def test_failed_save(self):
        with mock.patch("core.sidecar.os.replace", side_effect=PermissionError("no")):
            self.m.add("remove", 10)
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
        self.m.add("remove", 10)                                           # go on editing meanwhile
        self.pump()
        self.assertIn("Rendering 40%", self.buttons(self.win))
        self.assertEqual(self.rendered["remove"], [])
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
        self.assertEqual(labels, ["Open video…", "Open file location", "Settings", "Keyboard shortcuts", "About"])
        self.ws.menu.invoke(4)
        self.pump()
        self.assertIn("vfast Editor 0.1.0", self.text())
        self.ws.menu.invoke(3)
        self.pump()
        self.assertIn("Ctrl + Z", self.text())
        with mock.patch("editor.window.filedialog.askopenfilename", return_value=self.other):
            self.ws.menu.invoke(0)
        self.pump(0.4)
        self.assertEqual(self.win.ws.model.video, self.other)
        with mock.patch("editor.workspace.subprocess.Popen") as explorer:
            self.win.ws.menu.invoke(1)
        self.assertIn("b.mp4", explorer.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
