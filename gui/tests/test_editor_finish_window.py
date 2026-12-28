"""Finish (phase 8) in the real window, without mpv and without rendering: the Draft button and the marks for an old result, every key
in and out of a text box, a low window, and the messages for missing tools, a full disk, lost files and a second window.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_finish_window"""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.edit_render import Result, default_output, name_problem, named_output  # noqa: E402
from editor.claim import Claim  # noqa: E402
from editor.inspector.project import ProjectPage, ShortcutsPage  # noqa: E402
from editor.inspector.settings import SettingsPage  # noqa: E402
from tests import test_editor_window as tw  # noqa: E402

FULL = OSError(28, "No space left on device")


class Draft(tw.WindowBase):
    def setUp(self):
        super().setUp()
        self.open()
        self.asked = []
        test = self

        class Fake:
            def __init__(self, video, spec, on_progress, quality="full", output=""):
                test.asked.append(quality)
                self.out = output or default_output(video, quality)

            def run(self):
                if test.result is not None:
                    return test.result
                with open(self.out, "wb") as f:
                    f.write(b"0" * 1000 * len(test.asked))
                return Result(ok=True, output=self.out)
        self.result = None
        self.ws.job._render = Fake

    def make(self, button):
        self.press(button)
        self.pump(0.2)

    def typed(self, name):
        field = self.ws.page.fields[0]
        field.entry.delete(0, "end")
        field.entry.insert(0, name)
        field._live()
        self.pump()
        return field

    def test_the_name_of_the_file(self):
        self.m.split(20)
        self.press("Render", self.win)
        self.assertEqual(self.ws.page.fields[0].entry.get(), "a_edit")
        button = self.ws.page.body
        field = self.typed("Bab 1, final")
        self.assertIs(self.ws.page.body, button)                                # nothing is built anew while typing
        self.assertEqual(field.entry.get(), "Bab 1, final")
        self.make("Start")
        self.assertIn("Bab 1, final.mp4", self.text())
        self.assertEqual(sorted(n for n in os.listdir(self.dir) if n.endswith(".mp4") and n not in ("a.mp4", "b.mp4")), ["Bab 1, final.mp4"])
        self.press("Render again")
        self.assertEqual(self.ws.page.fields[0].entry.get(), "Bab 1, final")
        self.assertIn("shows this edit already", self.text())
        self.make("Draft 480p")
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "Bab 1, final_draft.mp4")))
        self.press("Render again")
        self.typed("").commit()                                                 # empty: the usual name
        self.assertEqual((self.ws.page.fields[0].entry.get(), self.ws.render_name), ("a_edit", ""))

    def test_names_that_cannot_be_used(self):
        self.press("Render", self.win)
        with open(os.path.join(self.dir, "other.mp4"), "wb") as f:
            f.write(b"mine")
        for name, said in (("a:b", "cannot have"), ("A.mp4", "used in the edit"), ("con", "Windows keeps")):
            self.typed(name)
            self.assertIn(said, self.text())
            self.make("Start")
            self.make("Draft 480p")
        self.assertEqual(self.asked, [])
        self.typed("other")
        self.assertIn("Another file has this name already", self.text())
        self.typed("new")
        self.assertNotIn("already", self.text())

    def test_names(self):
        self.assertEqual(named_output("x/a.mkv", " b.MP4 "), os.path.join("x", "b.mp4"))
        self.assertEqual(named_output("x/a.mkv", "", "draft"), default_output("x/a.mkv", "draft"))
        self.assertEqual([bool(name_problem(n)) for n in ("v1.2", "é & co", "a.", "a?", "LPT1", "x" * 201)], [False, False, True, True, True, True])

    def test_draft_then_full_then_an_edit(self):
        self.m.split(20)
        self.press("Render", self.win)
        self.assertNotIn("older", self.text())
        self.make("Draft 480p")
        self.assertIn("Draft done", self.text())
        self.assertIn("a_edit_draft.mp4", self.text())
        self.press("Render again")
        self.assertIn("The draft shows this edit", self.text())
        self.assertNotIn("will be replaced", self.text())                       # there is no full one yet
        self.make("Start")
        self.assertEqual(self.asked, ["draft", "full"])
        self.assertIn("a_edit.mp4", self.text())
        self.assertNotIn("older", self.text())
        self.m.split(40)                                                       # (selects a clip: another page)
        self.press("Render", self.win)
        self.assertIn("older than the last edit", self.text())
        self.m.undo()
        self.pump()
        self.assertNotIn("older", self.text())
        self.m.redo()
        self.press("Render again")
        self.assertIn("This file is older than the last edit", self.text())
        self.assertIn("The draft is older", self.text())

        self.win.on_close()                                                     # known after closing, too
        self.new_window()
        self.open()
        self.press("Render", self.win)
        self.assertIn("This file is older than the last edit", self.text())
        self.m.delete("clips", self.m.rows("clips")[-1]["id"])
        self.pump()
        self.assertIn("older", self.text())

    def test_a_draft_that_fails_is_tried_as_a_draft(self):
        self.result = Result(error="av_interleaved_write_frame(): No space left on device")
        self.press("Render", self.win)
        self.make("Draft 480p")
        self.assertIn("Draft failed", self.text())
        self.assertIn("the disk is full", self.text())
        self.result = None
        self.make("Try again")
        self.assertEqual(self.asked, ["draft", "draft"])
        self.assertIn("Draft done", self.text())


class Keys(tw.WindowBase):
    PLAIN = ("<KeyPress-s>", "<KeyPress-S>", "<Delete>", "<KeyPress-d>", "<KeyPress-D>", "<KeyPress-r>", "<KeyPress-R>", "<KeyPress-i>", "<KeyPress-I>", "<KeyPress-o>",
             "<KeyPress-O>", "<space>", "<Left>", "<Right>", "<Shift-Left>", "<Shift-Right>", "<Home>", "<End>", "<Alt-Left>", "<Alt-Right>",
             "<Control-c>", "<Control-v>", "<KeyPress-1>", "<KeyPress-8>")

    def setUp(self):
        super().setUp()
        self.open()
        self.m.split(20)
        self.m.split(60)
        self.go(30)

    def now(self):
        return copy.deepcopy(self.m.spec["clips"]), copy.deepcopy(self.m.spec["overlay"]), self.ws.t, len(self.toggles)

    def test_typing_never_edits(self):
        for kind, find in (("text", lambda: self.ws.page.box._textbox), ("blur", lambda: self.ws.page.fields[0].entry._entry)):
            self.m.add("overlay", 30, kind)
            self.pump()
            with mock.patch.object(self.ws, "record_key") as rec, mock.patch.object(self.ws, "split") as split, \
                    mock.patch.object(self.ws, "delete_selected") as delete, mock.patch.object(self.ws, "mark") as mark, \
                    mock.patch.object(self.ws, "nudge") as nudge, mock.patch.object(self.ws, "copy_clips") as take, \
                    mock.patch.object(self.ws, "paste_clips") as put, mock.patch.object(self.ws, "speed_clips") as speed:
                before = self.now()[2:]
                for seq in self.PLAIN:
                    self.key(seq, find())
                self.assertEqual([m.call_count for m in (rec, split, delete, mark, nudge, take, put, speed)], [0] * 8, kind)
                self.assertEqual(self.now()[2:], before)

    def test_enter_and_escape_end_typing(self):
        self.m.add("overlay", 30, "blur")
        self.pump()
        entry = self.ws.page.fields[0].entry._entry
        self.key("<Escape>", entry)                                            # leaves the box, the block stays selected
        self.assertIsNotNone(self.m.selected)
        self.assertEqual(self.win.focus_get(), self.win)
        entry = self.ws.page.fields[0].entry
        self.key("<FocusIn>", entry._entry)
        entry.delete(0, "end")
        entry.insert(0, "0:31")
        self.key("<Return>", entry._entry)
        self.assertEqual(self.m.span("overlay", self.m.selected[1])[0], 31)
        self.key("<KeyPress-s>")                                               # S means the video again
        self.assertEqual(len(self.m.rows("clips")), 4)

    def test_a_refused_value_can_be_typed_again(self):
        self.m.add("overlay", 30, "blur")
        self.pump()
        entry = self.ws.page.fields[0].entry
        entry._entry.focus_force()
        entry.delete(0, "end")
        entry.insert(0, "abc")
        self.win.update()
        entry._entry.event_generate("<Return>")
        self.assertEqual(self.win.focus_get(), entry._entry)
        self.assertIn("Not a time", self.said())

    def test_ctrl_o_makes_no_new_line(self):
        self.m.add("overlay", 30, "text")
        self.pump()
        with mock.patch("editor.window.filedialog.askopenfilenames", return_value="") as ask:
            for seq in ("<Control-o>", "<Control-O>"):
                self.key(seq, self.ws.page.box._textbox)
        self.assertEqual(ask.call_count, 2)
        self.assertNotIn("\n", self.ws.page.box.get("1.0", "end-1c"))

    def test_undo_settings_and_help_also_while_typing(self):
        self.m.add("overlay", 30, "text")
        self.pump()
        self.key("<Control-z>", self.ws.page.box._textbox)
        self.assertEqual(self.m.rows("overlay"), [])
        self.key("<Control-z>")
        self.assertEqual(len(self.m.rows("clips")), 2)
        self.key("<Control-y>")
        self.assertEqual(len(self.m.rows("clips")), 3)
        self.key("<Control-comma>")
        self.assertIsInstance(self.ws.page, SettingsPage)
        self.key("<F1>", self.widgets(self.ws.page, __import__("customtkinter").CTkEntry)[0]._entry)
        self.assertIsInstance(self.ws.page, ShortcutsPage)

    def test_nothing_happens_under_the_mouse(self):
        spec, y = copy.deepcopy(self.m.spec["clips"]), self.y(0)
        self.mouse("<ButtonPress-1>", 40, y)
        self.mouse("<B1-Motion>", 50, y, state=0x100)
        self.mouse("<B1-Motion>", 80, y, state=0x100)
        self.assertTrue(self.ws.timeline.dragging)
        for seq in ("<Delete>", "<KeyPress-s>", "<Control-z>", "<Control-v>", "<Alt-Left>", "<Home>", "<F1>", "<KeyPress-8>"):
            self.key(seq)
        self.assertEqual(self.m.spec["clips"], spec)
        self.key("<Escape>")
        self.assertFalse(self.ws.timeline.dragging)
        self.mouse("<ButtonRelease-1>", 80, y)
        self.pump()
        self.assertEqual(self.m.spec["clips"], spec)
        self.key("<Delete>")                                                   # and afterwards they work
        self.assertEqual(len(self.m.rows("clips")), 2)

    def test_every_key_of_the_list(self):
        with mock.patch.object(self.ws, "record_key") as rec:
            self.key("<KeyPress-r>")
            self.key("<KeyPress-R>")
        self.assertEqual(rec.call_count, 2)
        for seq, t in (("<Home>", 0), ("<Right>", 5), ("<Shift-Right>", 6), ("<Left>", 1), ("<Shift-Left>", 0)):
            self.key(seq)
            self.assertAlmostEqual(self.ws.t, t, delta=0.04)
        self.key("<End>")
        self.assertGreater(self.ws.t, 99.9)
        n = len(self.toggles)
        self.key("<space>")
        self.assertEqual(len(self.toggles), n + 1)
        self.m.select("clips", "v2")
        self.key("<Alt-Right>")
        self.assertEqual([c["id"] for c in self.m.rows("clips")], ["v1", "v3", "v2"])
        self.key("<Control-c>")
        self.go(0)
        self.key("<Control-v>")
        self.assertEqual(len(self.m.rows("clips")), 4)
        o = self.m.add("overlay", 30, "blur")
        self.go(28)
        self.key("<KeyPress-i>")
        self.go(33)
        self.key("<KeyPress-O>")
        self.assertEqual([round(x) for x in self.m.span("overlay", self.m.selected[1])], [28, 33], o)

    def test_digits_set_the_speed(self):
        def speeds():
            return [c["speed"] for c in self.m.rows("clips")]
        self.m.select("clips", "v2")
        for n in range(1, 9):
            self.key(f"<KeyPress-{n}>")
            self.assertEqual(speeds(), [1, n, 1])
        self.key("<KeyPress-9>")                                               # there is no 9x
        self.assertEqual(speeds(), [1, 8, 1])
        self.assertEqual(self.ws.page.speed.get(), "8x")
        self.key("<KeyPress-1>")
        self.assertEqual(speeds(), [1, 1, 1])
        self.m.select("clips", "v1")
        self.m.toggle_clip("v3")
        self.key("<KeyPress-4>")
        self.assertEqual(speeds(), [4, 1, 4])
        self.key("<Control-z>")                                                # both clips are one step
        self.assertEqual(speeds(), [1, 1, 1])
        self.m.select(None)
        self.key("<KeyPress-8>")
        self.assertEqual(speeds(), [1, 1, 1])
        self.assertIn("Select a clip", self.said())


class Sizes(tw.WindowBase):
    def test_a_low_window_and_back(self):
        self.open()
        self.win.geometry("760x520")
        self.pump(0.4)
        self.m.add("voice", 30)
        self.pump(0.3)
        panel = self.ws.panel._parent_canvas
        for name in ("● Record", "Delete cue"):                                # in reach without scrolling
            b = self.buttons()[name]
            self.assertLessEqual(b.winfo_rooty() + b.winfo_height(), panel.winfo_rooty() + panel.winfo_height(), name)
        self.assertGreater(self.ws.page.winfo_width(), panel.winfo_width() * 0.9)
        low = self.ws.page.box.winfo_height()
        self.win.geometry("1100x760")
        self.pump(0.4)
        self.assertGreater(self.ws.page.box.winfo_height(), low * 1.5)
        self.assertGreater(self.ws.page.winfo_width(), panel.winfo_width() * 0.9)

    def test_no_time_is_cut_in_half(self):
        self.open()
        for w in range(760, 1000, 37):
            self.win.geometry(f"{w}x600")
            self.pump(0.15)
            c = self.ws.timeline.canvas
            for i in c.find_all():
                if c.type(i) == "text":
                    self.assertLessEqual(c.bbox(i)[2], c.winfo_width() + 1)


class WhenThingsGoWrong(tw.WindowBase):
    def tools(self, *names):
        return mock.patch("editor.window.trouble.missing_tools", return_value=list(names))

    def test_tools_are_missing(self):
        with self.tools("mpv.exe"):
            self.win._look_again()
            self.pump()
            self.assertIn("Missing in the bin folder: mpv.exe", self.text(self.win.start))
            self.assertEqual(self.win.start.open_button.cget("state"), "disabled")
            self.win.open_video(self.video)                                    # as from the command line
            self.pump(0.3)
            self.assertIsNone(self.win.ws)
            with mock.patch("editor.window.filedialog.askopenfilenames") as ask:
                self.key("<Control-o>")
            ask.assert_not_called()
        self.press("Look again", self.win.start)
        self.assertEqual(self.win.start.open_button.cget("state"), "normal")
        self.open()

    def test_tools_go_while_a_video_is_open(self):
        self.open()
        with mock.patch("editor.trouble.missing_tools", return_value=["ffmpeg.exe"]):
            tw.SavingAndRendering.fake_render(self, Result(error="[WinError 2] The system cannot find the file specified"))
            self.press("Render", self.win)
            self.press("Start")
            self.pump(0.2)
            self.assertIn("Missing in the bin folder: ffmpeg.exe", self.text())

    def test_the_disk_is_full(self):
        self.open()
        with mock.patch("core.sidecar.os.replace", side_effect=FULL):
            self.m.add("overlay", 10)
            self.pump(0.8)
            self.assertEqual(self.ws.saved.cget("text"), "Not saved: the disk is full")
        self.ws.retry.invoke()
        self.pump()
        self.assertEqual(self.ws.saved.cget("text"), "Saved")
        with mock.patch.object(self.ws.live, "graph", side_effect=FULL):       # the pictures of the texts
            self.m.add("overlay", 20, "text")
            self.pump(0.4)
        self.assertIn("the disk is full", self.said())

    def test_a_file_goes_and_comes_back(self):
        extra = os.path.join(self.dir, "more.mp4")
        open(extra, "w").close()
        self.open()
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=(extra,)), \
                mock.patch("editor.workspace.probe_media", self.probe):
            self.go(20)
            self.press("Video…", self.win)
            self.pump(0.4)
        self.assertEqual(len(self.m.media), 2)

        def look():
            for start in (lambda: None, self.ws.watch.look):                   # its own look may be under way: that one first
                start()
                for _ in range(500):
                    if not self.ws.watch._busy:
                        break
                    self.pump(0.02)
                self.assertFalse(self.ws.watch._busy)
            self.pump()
        look()
        os.rename(extra, extra + ".away")
        look()
        self.assertIn("more.mp4 is gone", self.said())
        self.assertTrue(self.m.media["m2"].missing)
        self.ws.show_block()
        self.assertIsInstance(self.ws.page, ProjectPage)
        self.assertIn("more.mp4 is gone", self.text())
        self.assertIn("Choose the file again", self.buttons())
        self.press("Render", self.win)
        self.assertNotIn("Start", self.buttons())
        os.rename(extra + ".away", extra)
        with mock.patch("editor.watch.probe_media", self.probe):
            look()
        self.assertFalse(self.m.media["m2"].missing)
        self.assertIn("Start", self.buttons())

        os.rename(self.video, self.video + ".away")                            # the video itself
        look()
        self.assertIn("The video itself is gone", self.text())
        os.rename(self.video + ".away", self.video)
        with mock.patch("editor.watch.probe_media", self.probe):
            look()
        self.assertIn("Start", self.buttons())
        self.assertEqual(self.m.spec["files"][0]["id"], "m1")

    def test_the_microphone_is_not_there(self):
        self.open()
        self.m.add("voice", 10)
        self.pump(0.3)
        self.MICS = ["Webcam"]
        self.ws.rec.on_lost()                                                  # it gave up: what is there now?
        self.pump(0.3)
        self.ws.mics.choose("USB Mic")
        self.pump()
        with mock.patch.object(self.ws.rec, "start") as start:
            self.press("● Record")
            self.pump(0.2)
            self.assertIn("“USB Mic” was not found. Plug it in", self.said())
            start.assert_not_called()
            self.MICS = ["Webcam", "USB Mic"]                                  # plugged in: found by the second press at the latest
            start.return_value = ""
            self.press("● Record")
            self.pump(0.3)
            self.press("● Record")
        self.assertEqual(start.call_args[0][1], "USB Mic")

    def test_the_same_video_in_two_windows(self):
        other = Claim(self.video)
        self.addCleanup(other.release)
        with mock.patch("editor.window.messagebox.askyesno", return_value=False) as ask:
            self.win.open_video(self.video)
            self.pump(0.5)
        self.assertEqual(ask.call_count, 1)
        self.assertIn("already open in another vfast Editor window", ask.call_args[0][1])
        self.assertIsNone(self.win.ws)
        with mock.patch("editor.window.messagebox.askyesno", return_value=True):
            self.open()
        self.assertIn("open in another window too", self.text())
        self.press("OK")
        self.assertNotIn("another window", self.text())

    def test_its_own_video_again_and_free_after_closing(self):
        with mock.patch("editor.window.messagebox.askyesno", side_effect=AssertionError("no question here")):
            self.open()
            self.win.open_video(self.video)
            self.pump(0.5)
            self.open(self.other)
            free = Claim(self.video)
            self.assertFalse(free.shared)
            free.release()
        self.win.on_close()
        free = Claim(self.other)
        self.assertFalse(free.shared)
        free.release()
        self.new_window()


if __name__ == "__main__":
    unittest.main()
