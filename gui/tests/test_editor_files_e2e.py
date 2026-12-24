"""Several files, sound off, frame steps and a file per clip from the outside: the REAL window, the REAL embedded mpv and REAL
ffmpeg. VFAST_SHOTS=<folder> as in test_editor_e2e. Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_files_e2e"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.edit_render import probe  # noqa: E402
from tests import test_editor_finish_e2e as fin  # noqa: E402

e2e = fin.e2e


class Files(fin.Finish):
    test_draft_full_close_reopen = None                                    # runs in its own file

    def script(self):
        win = self.win
        extra = os.path.join(self.dir, "z extra.mp4")
        e2e.ff("-i", self.video, "-t", "5", "-c", "copy", extra)
        with mock.patch("editor.window.filedialog.askopenfilenames", return_value=(extra, self.video)):
            win.browse()
        yield from self.until(lambda: win.ws is not None and len(win.ws.model.seq.items) == 2)
        ws, m = win.ws, win.ws.model
        self.assertAlmostEqual(m.total, 45, delta=0.02)
        yield from self.until(lambda: ws.embed.is_running() and self.ask("time-pos") is not None and not ws.embed.loading)
        yield 0.3
        self.shot("files_joined")

        ws.seek(10)                                                        # ---- one frame at a time
        yield from self.player_at(10)
        for _ in range(7):
            self.key("<KeyPress-period>")
        yield from self.sees(307)
        self.key("<KeyPress-comma>")
        yield from self.sees(306)
        self.assertAlmostEqual(ws.t, 10.2, places=3)
        self.assertTrue(self.ask("pause"))
        yield 0.8
        self.assertAlmostEqual(ws.t, 10.2, places=3)                       # the player agrees
        self.key("<KeyPress-s>")
        yield 0.2
        self.assertEqual(m.seq.items[0].n, 306)

        m.select("clips", "v3")                                            # ---- 10.2 .. 40 without sound
        yield 0.2
        ws.page.mute._command("Mute")
        yield 0.4
        self.shot("files_muted")
        for t, silent in ((3, False), (20, True), (42, False), (12, True)):
            ws.seek(t)
            yield from self.player_at(t)
            yield from self.until(lambda: self.ask("mute") is silent, 3)
        ws.seek(9.6)
        yield from self.player_at(9.6)
        ws.play_pause()
        yield from self.until(lambda: self.ask("mute") is True, 5)         # over the border while it plays
        ws.play_pause()

        ws.escape()                                                        # ---- a file per clip
        self.press("Render", ws)
        ws.page._pick(each=True)
        yield 0.2
        self.shot("files_each")
        win.geometry("760x520")
        yield 0.4
        self.shot("files_each_760")
        self.press("Start", ws.page)
        yield from self.until(lambda: not ws.job.running, 120)
        self.assertEqual(ws.job.state, "done", ws.job.result)
        yield 0.2
        self.shot("files_each_done_760")
        self.outputs = ws.job.result.outputs
        ws.escape()
        ws.show_block()
        yield 0.2
        self.shot("files_project_760")

    def test_join_step_mute_each(self):
        self.run_window(self.script)
        self.assertEqual([p[-7:] for p in self.outputs], ["_01.mp4", "_02.mp4", "_03.mp4"])
        for path, want, sound in zip(self.outputs, (range(306), range(306, 1200), range(150)), (True, False, True)):
            got = [sum((f[b] > 125) << b for b in range(16)) for f in e2e.gray(path, "crop=640:20:0:10,scale=16:1:flags=area", 16)]
            self.assertEqual(got, list(want), path)
            self.assertEqual(probe(path).has_audio, sound)


if __name__ == "__main__":
    unittest.main()
