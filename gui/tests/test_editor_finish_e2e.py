"""Finish (phase 8) from the outside: the REAL window, the REAL embedded mpv and REAL ffmpeg. One edit rendered as a draft and in full,
measured frame by frame; closed and opened again; an inserted file that goes away while mpv has it open. VFAST_SHOTS=<folder> as in
test_editor_e2e. Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_finish_e2e"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, voiceover as vo  # noqa: E402
from core.edit_render import default_output  # noqa: E402
from editor.claim import Claim  # noqa: E402
from tests import test_editor_e2e as e2e  # noqa: E402


class Finish(e2e.WholeJob):
    test_edit_close_reopen_render = test_an_edit_of_version_1 = None       # those of the base class run in their own file

    def opened(self):
        win = self.win
        win.open_video(self.video)
        yield from self.until(lambda: win.ws is not None)
        ws = win.ws
        yield from self.until(lambda: ws.embed.is_running() and self.ask("time-pos") is not None and not ws.embed.loading)

    def text(self):
        import customtkinter as ctk

        def all_of(w):
            return [w] + [x for c in w.winfo_children() for x in all_of(c)]
        return "\n".join(str(w.cget("text")) for w in all_of(self.win.ws.page) if isinstance(w, ctk.CTkLabel))

    def render(self, button):
        ws = self.win.ws
        self.press("Render", ws)
        if ws.job.state != "idle":
            ws.page.again()
        yield 0.1
        self.press(button, ws.page)
        yield from self.until(lambda: not ws.job.running, 120)
        self.assertEqual(ws.job.state, "done", ws.job.result)
        yield 0.2

    def files(self):
        folder = cr.clips_dir(self.video)
        out = {n: os.stat(os.path.join(folder, n)).st_mtime_ns for n in os.listdir(folder) if n.startswith("full-")}
        out["result"] = os.stat(default_output(self.video)).st_mtime_ns
        return out

    def first(self):
        yield from self.opened()
        ws, m = self.win.ws, self.win.ws.model
        for t in (10, 14):
            m.split(t)
        m.delete("clips", "v2")
        m.set_speed("v3", 2)
        o = m.add("overlay", 3, "blur")
        m.set_span("overlay", m.selected[1], 3, 6)
        m.place(m.selected[1], x=430, y=220, w=140, h=80)
        self.assertTrue(o is None or o)
        yield 0.3
        self.win.geometry("760x520")
        yield 0.4
        yield from self.render("Draft 480p")
        self.assertEqual(ws.job.result.encoded, 2)
        self.assertIn("Draft done", self.text())
        self.shot("760_draft_done")
        self.assertFalse(os.path.exists(default_output(self.video)))
        yield from self.render("Start")
        self.assertEqual(ws.job.result.encoded, 2)
        self.full = self.files()
        self.shot("760_done")
        yield from self.render("Draft 480p")                              # again: from its cache, and nothing of the full one moves
        self.assertEqual((ws.job.result.encoded, self.files()), (0, self.full))
        ws.page.again()
        self.shot("760_render_current")
        self.assertNotIn("older", self.text())
        yield from self.until(lambda: m.save_state == "saved")

    def second(self):
        yield from self.opened()
        ws, m = self.win.ws, self.win.ws.model
        self.press("Render", ws)
        self.assertIn("shows this edit already", self.text())             # known after closing
        self.assertIn("The draft shows this edit", self.text())
        m.split(5)                                                        # selects a clip: another page
        self.press("Render", ws)
        yield 0.1
        self.assertIn("This file is older than the last edit", self.text())
        self.shot("render_older")
        m.undo()
        self.press("Render", ws)
        self.assertIn("shows this edit already", self.text())
        self.assertEqual(self.files(), self.full)

        extra = os.path.join(self.dir, "extra.mp4")                       # ---- an inserted file goes while mpv plays it
        e2e.ff("-i", self.video, "-t", "5", "-c", "copy", extra)
        ws.seek(10)
        yield from self.player_at(10)
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=(extra,)):
            ws.add_video()
        yield from self.until(lambda: len(m.media) == 2)
        total = m.total
        yield from self.until(lambda: not ws.embed.loading)
        ws.seek(12)
        yield from self.player_at(12)
        ws.watch.look()
        yield from self.until(lambda: ws.watch._there.get(m.media["m2"].path))
        try:
            os.rename(extra, extra + ".away")
            self.locked = False
        except PermissionError:                                           # mpv holds it: Windows does not let it go
            self.locked = True
        if not self.locked:
            yield from self.until(lambda: m.media["m2"].missing, 8)
            self.assertIn("extra.mp4 is gone", ws.said.cget("text"))
            ws.show_block()
            yield 0.3
            self.assertIn("extra.mp4 is gone", self.text())
            self.shot("file_gone")
            self.assertAlmostEqual(m.total, total, delta=0.01)            # its place is kept
            yield from self.until(lambda: not ws.embed.loading)
            self.press("Render", ws)
            self.assertIn("extra.mp4 is gone", self.text())
            os.rename(extra + ".away", extra)
            yield from self.until(lambda: not m.media["m2"].missing, 8)
            self.assertNotIn("extra.mp4 is gone", self.text())
        yield from self.until(lambda: not ws.embed.loading)
        ws.seek(12)
        yield from self.player_at(12)
        yield from self.sees(60)                                          # 2 s into the inserted file
        yield from self.render("Start")
        self.assertEqual(ws.job.result.encoded, 1)                        # only the new clip

    def two_windows(self):
        other = Claim(self.video)
        try:
            with mock.patch("editor.window.messagebox.askyesno", return_value=True) as ask:
                yield from self.opened()
            self.assertEqual(ask.call_count, 1)
            yield 0.3
            self.assertIn("open in another window too", self.text())
            self.shot("two_windows")
        finally:
            other.release()

    def test_draft_full_close_reopen(self):
        self.run_window(self.first)
        want = [*range(0, 300), *range(420, 1200, 2)]
        full, draft = default_output(self.video), default_output(self.video, "draft")
        for path, scale in ((full, "crop=640:20:0:10,"), (draft, "crop=in_w:in_h/18:0:in_h/36,")):
            got = [sum((f[b] > 125) << b for b in range(16)) for f in e2e.gray(path, scale + "scale=16:1:flags=area", 16)]
            self.assertEqual(got, want, path)
            self.assertAlmostEqual(vo.audio_duration(path), len(want) / 30, delta=0.06)
            flat = [max(f) - min(f) < 60 for f in e2e.gray(path, "crop=in_w/8:in_h/9:in_w*0.72:in_h*0.67", 80 * 40)]
            self.assertEqual((flat.index(True), sum(flat)), (90, 90), path)
        self.run_window(self.second)
        print("an open file can be moved:", not self.locked)
        self.run_window(self.two_windows)


if __name__ == "__main__":
    unittest.main()
