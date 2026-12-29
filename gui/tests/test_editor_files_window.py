"""The window for: several files at once, sound off, one frame back / on, a file per clip. mpv is not started, ffmpeg does not run.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_files_window"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import customtkinter as ctk  # noqa: E402

from core.clip_render import each_outputs  # noqa: E402
from core.edit_render import Result  # noqa: E402
from editor import theme  # noqa: E402
from tests import test_editor_window as tw  # noqa: E402


class Files(tw.WindowBase):
    def paths(self, *names):
        out = [os.path.join(self.dir, n) for n in names]
        for p in out:
            open(p, "w").close()
        return tuple(out)

    def choose(self, where, paths, press):
        with mock.patch(f"editor.{where}.filedialog.askopenfilenames", return_value=paths), \
                mock.patch("editor.workspace.probe_media", self.probe):
            press()
            self.pump(0.6)

    def test_open_several(self):
        paths = self.paths("part 10.mp4", "part 2.mp4", "broken.mp4", "part 1.mp4")
        self.choose("window", paths[:2] + paths[3:], self.win.browse)
        ws, m = self.win.ws, self.win.ws.model
        self.assertEqual([os.path.basename(m.media[p.clip.file].path) for p in m.seq.items], ["part 1.mp4", "part 2.mp4", "part 10.mp4"])
        self.assertEqual((m.total, m.selected, ws.t), (300, None, 0))
        self.assertIn("3 videos", ws.said.cget("text"))
        m.undo()
        self.assertEqual(len(m.seq.items), 1)                                  # one step
        m.redo()
        self.choose("window", paths[:2] + paths[3:], self.win.browse)              # again: nothing is added twice
        m = self.win.ws.model
        self.assertEqual(len(m.seq.items), 3)
        self.assertIn("2 files were not added", self.text(self.win.ws.page))

    def test_one_of_them_cannot_be_read(self):
        a, bad, c = self.paths("1.mp4", "2 broken.mp4", "3.mp4")
        self.choose("window", (a, bad, c), self.win.browse)
        self.assertEqual(len(self.win.ws.model.seq.items), 2)
        self.assertIn("2 broken.mp4 cannot be used", self.text(self.win.ws.page))

    def test_add_several_here_and_at_the_end(self):
        self.open()
        two = self.paths("y.mp4", "x.mp4")
        self.go(40)
        self.choose("workspace", two, lambda: self.press("Video…", self.win))
        self.assertEqual([p.clip.file for p in self.m.seq.items], ["m1", "m2", "m3", "m1"])
        self.assertEqual((os.path.basename(self.m.media["m2"].path), len(self.m.selected_clips)), ("x.mp4", 2))
        self.assertAlmostEqual(self.ws.t, 40, delta=0.02)
        self.ws.escape()
        self.go(10)
        self.choose("workspace", self.paths("z.mp4"), lambda: self.press("Add videos at the end…"))
        self.assertEqual(self.m.seq.items[-1].clip.file, "m4")
        self.assertAlmostEqual(self.ws.t, 300, delta=0.02)
        self.m.undo()
        self.m.undo()
        self.assertEqual(self.m.total, 100)


class Sound(tw.WindowBase):
    def sound(self, path):
        return b"\x80" * 10000

    def setUp(self):
        super().setUp()
        self.open()
        for t in (30, 60):
            self.m.split(t)

    def test_one_clip_several_and_all(self):
        self.m.select("clips", "v2")
        self.pump()
        self.assertEqual(self.ws.page.mute.get(), "On")
        self.ws.page.mute._command("Mute")
        self.pump(0.2)
        self.assertEqual([len(s) for s in self.speeds[-1]["segs"]], [4, 5, 4])
        self.assertIn("muted", self.ws.timeline.items[1].label)
        self.assertEqual(len(self.ws.timeline.canvas.find_withtag("wave")), 2)
        shown = len(self.shown)
        self.m.set_speed("v2", 3)
        self.pump()
        self.assertFalse(self.ws.page.sound.winfo_manager())                  # muted: the switch for fast clips means nothing here
        self.m.toggle_clip("v3")
        self.pump()
        self.assertEqual(self.ws.page.mute.get(), "")                         # some this way, some that
        self.ws.page.mute._command("Mute")
        self.assertEqual([p.clip.mute for p in self.m.seq.items], [False, True, True])
        self.ws.escape()
        self.pump()
        self.assertEqual(self.ws.page.all_sound.get(), "")
        self.ws.page.all_sound._command("Mute")
        self.pump()
        self.assertEqual(self.ws.page.all_sound.get(), "Mute")
        self.ws.page.all_sound._command("On")
        self.assertEqual([p.clip.mute for p in self.m.seq.items], [False] * 3)
        self.m.undo()
        self.assertEqual([p.clip.mute for p in self.m.seq.items], [True] * 3)
        self.assertEqual(len(self.shown), shown)                              # the clips are not loaded again for that


class Frames(tw.WindowBase):
    def setUp(self):
        super().setUp()
        self.open()

    def test_comma_and_period(self):
        self.go(10)
        n = len(self.seeks)
        for _ in range(5):
            self.win.event_generate("<KeyPress-period>")
        self.pump()
        self.assertAlmostEqual(self.ws.t, 10 + 5 / 30, places=3)
        self.assertGreaterEqual(len(self.seeks), n + 5)
        self.key("<KeyPress-comma>")
        self.assertAlmostEqual(self.ws.t, 10 + 4 / 30, places=3)
        self.ws.split()
        self.assertEqual(self.m.seq.items[0].n, 304)                          # split exactly there
        self.go(0)
        self.key("<KeyPress-comma>")
        self.assertEqual(self.ws.t, 0)
        self.ws.go_end()
        self.key("<KeyPress-period>")
        self.assertAlmostEqual(self.ws.t, 100 - 1 / 30, places=3)

    def test_the_player_that_lags_behind_loses_no_step(self):
        self.go(10)
        with mock.patch.object(self.ws.timeline, "_moves", 5):                 # looks as if it plays, and the player is still at 10
            with mock.patch("widgets.mpv_embed.MpvEmbed.seek_to_throttled", lambda s, t: None):
                for _ in range(6):
                    self.ws.step_frame(1)
                    self.ws.timeline._moves = 5
        self.assertAlmostEqual(self.ws.t, 10 + 6 / 30, places=3)

    def test_not_while_typing_and_not_with_ctrl(self):
        self.go(10)
        self.m.add("overlay", 10, "text")
        self.pump()
        t = self.ws.t
        self.key("<KeyPress-period>", self.ws.page.box._textbox)
        self.assertEqual(self.ws.t, t)
        self.key("<Control-comma>")
        self.assertIn("ElevenLabs", self.text())
        self.assertEqual(self.ws.t, t)


class EachClip(tw.WindowBase):
    def setUp(self):
        super().setUp()
        self.open()
        for t in (30, 60):
            self.m.split(t)
        self.asked, test = [], self

        class Fake:
            def __init__(self, video, spec, on_progress, clips=(), quality="full"):
                test.asked.append((quality, list(clips)))
                self.files = [each_outputs(video, test.m.seq, quality)[i] for i in clips]

            def run(self):
                if test.result is not None:
                    return test.result
                os.makedirs(os.path.dirname(self.files[0]), exist_ok=True)
                for p in self.files:
                    with open(p, "wb") as f:
                        f.write(b"0" * 1000000)
                return Result(ok=True, output=os.path.dirname(self.files[0]), outputs=self.files)
        self.result = None
        self.ws.job._each = Fake

    def pick(self, text):
        for c in self.widgets(self.ws.page, ctk.CTkSegmentedButton):
            if text in c.cget("values"):
                c._command(text)
                self.pump()
                return
        self.fail(f"no choice {text}")

    def test_all_then_selected_then_an_edit(self):
        self.ws.escape()
        self.press("Render", self.win)
        self.pick("Each clip as a file")
        self.assertIn("a_01.mp4\n… a_03.mp4", self.text())
        self.assertIn("a_clips", self.text())
        self.press("Start")
        self.pump(0.3)
        self.assertEqual(self.asked, [("full", ["v1", "v2", "v3"])])
        self.assertIn("Done", self.text())
        self.assertIn("3.0 MB", self.text())
        with mock.patch("editor.workspace.subprocess.Popen") as explorer:
            self.press("Open folder")
        self.assertIn("a_01.mp4", explorer.call_args[0][0])
        self.press("Render again")
        self.assertIn("All of these files exist already and will be replaced", self.text())
        self.m.split(80)                                                      # selects v3: its page
        self.press("Render", self.win)
        self.assertIn("3 of these files exist already, older than the last edit", self.text())
        self.assertNotIn("belong", self.text())
        for _ in range(2):
            self.m.undo()
        self.pump()
        self.press("Render", self.win)
        self.assertIn("1 file of an earlier render belongs to no clip now", self.text())
        for _ in range(2):
            self.m.redo()
        self.pump()
        self.m.select("clips", "v3")
        self.press("Render", self.win)
        self.pick("Selected: 1")
        self.assertIn("a_03.mp4", self.text())
        self.assertNotIn("a_01.mp4", self.text())
        self.press("Draft 480p")
        self.pump(0.3)
        self.assertEqual(self.asked[-1], ("draft", ["v3"]))
        self.assertIn("Drafts done", self.text())
        self.press("Render again")
        self.pick("One video")
        self.assertEqual(self.ws.page.fields[0].entry.get(), "a_edit")

    def test_stopped_and_failed_say_what_is_there(self):
        files = list(each_outputs(self.video, self.m.seq).values())
        self.ws.escape()
        self.press("Render", self.win)
        self.pick("Each clip as a file")
        self.result = Result(stopped=True, output="x", outputs=files[:2])
        self.press("Start")
        self.pump(0.3)
        self.assertIn("Stopped. 2 of 3 files were finished", self.text())
        self.result = Result(error="something", output="x", outputs=files[:1])
        self.press("Start")
        self.pump(0.3)
        self.assertIn("1 of 3 files were finished", self.text())
        self.result = None
        self.press("Try again")
        self.pump(0.3)
        self.assertEqual(self.asked[-1], ("full", ["v1", "v2", "v3"]))
        self.assertIn("Done", self.text())

    def test_one_clip_has_no_choice(self):
        self.m.undo()
        self.m.undo()
        self.press("Render", self.win)
        self.assertEqual([w.cget("values") for w in self.widgets(self.ws.page, ctk.CTkSegmentedButton)], [["MP4", "MP3", "M4A", "WAV", "FLAC"]])
        self.assertNotIn(theme.WARN_BG, [w.cget("fg_color") for w in self.widgets(self.ws.page, ctk.CTkFrame)])


if __name__ == "__main__":
    unittest.main()
