"""An audio project from the outside: the REAL window, mpv without a picture, and ffmpeg. Open an MP3 with a cover, play, three splits, delete one,
close, open again, render all and the selected ones: the right tones in the right files. And the sound of a video.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_audio_e2e"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.mpv_ipc import send_command  # noqa: E402
from tests import test_editor_e2e as e2e  # noqa: E402
from tests.test_audio_render import info, pcm, tone  # noqa: E402

TONES = (300, 440, 600, 800)          # Hz, 5 s each


class Audio(e2e.WholeJob):
    test_edit_close_reopen_render = test_an_edit_of_version_1 = None          # run where they are written

    def setUp(self):
        super().setUp()
        self.song = os.path.join(self.dir, "it's a [test], 100%.mp3")
        cover = [a for f in TONES for a in ("-f", "lavfi", "-i", f"sine=frequency={f}:duration=5:sample_rate=44100")]
        joined = "".join(f"[{k}:a]" for k in range(4)) + "concat=n=4:v=0:a=1[a]"
        e2e.ff(*cover, "-i", self.logo, "-filter_complex", joined, "-map", "[a]", "-map", "4:v", "-c:v", "png", "-disposition:v", "attached_pic",
               "-c:a", "libmp3lame", "-b:a", "128k", self.song)

    def ready(self, path):
        self.win.open_video(path)
        yield from self.until(lambda: self.win.ws is not None and self.win.ws.model.video == path)
        ws = self.win.ws
        yield from self.until(lambda: ws._row is not None and not ws.embed.loading)
        send_command(ws.embed.pipe_name, ["set_property", "volume", 0])

    def tones(self, paths):
        out = []
        for p in paths:
            i = info(p)
            self.assertEqual(i["streams"], 1)
            out.append((round(tone(pcm(p, "-ac", "1"), int(i["sample_rate"])) / 10) * 10, round(i["duration"], 1)))
        return out

    def render(self):
        ws = self.win.ws
        ws.show_render()
        ws.start_render("full", ws.page.clips)
        yield from self.until(lambda: not ws.job.running, 40)
        self.assertEqual((ws.job.state, ws.job.result.error), ("done", ""))

    def cut(self):
        began = time.time()
        yield from self.ready(self.song)
        ws, m = self.win.ws, self.win.ws.model
        self.assertLess(time.time() - began, 6)                            # it does not wait for a picture
        self.assertAlmostEqual(m.total, 20, delta=0.05)
        self.assertFalse(self.ask("current-tracks/video"))
        self.key("<space>")
        yield from self.until(lambda: ws.playing and ws.t > 0.6, 6)
        self.assertEqual(ws.sound.play.cget("text"), "❚❚  Pause")
        self.key("<space>")
        yield from self.until(lambda: not ws.playing, 4)
        for t in (5, 10, 15):
            ws.seek(t)
            yield from self.player_at(t)
            self.key("<KeyPress-s>")
        self.assertEqual([p.clip.start for p in m.seq.items], [0, 5, 10, 15])
        m.select("clips", m.all_clips[1])
        self.key("<Delete>")
        yield from self.until(lambda: not ws.embed.loading)
        ws.seek(7.5)                                                       # in the 600 Hz clip, 12.5 s of the file
        yield from self.player_at(7.5)
        ws.go_end()
        yield from self.player_at(m.total - m.frame)
        ws.seek(1)
        yield from self.player_at(1)

    def again(self):
        yield from self.ready(self.song)
        ws, m = self.win.ws, self.win.ws.model
        self.assertEqual(len(m.all_clips), 3)
        yield from self.render()
        files = ws.job.result.outputs
        self.assertEqual([os.path.basename(p) for p in files], [f"it's a [test], 100%_{k:02d}.mp3" for k in (1, 2, 3)])
        self.assertEqual(self.tones(files), [(300, 5.0), (600, 5.0), (800, 5.0)])
        m.select_clips([m.all_clips[2]])
        ws.only, ws.fmt = True, "wav"
        ws.job.reset()
        yield from self.render()
        self.assertEqual([os.path.basename(p) for p in ws.job.result.outputs], ["it's a [test], 100%_03.wav"])
        self.assertEqual(self.tones(ws.job.result.outputs), [(800, 5.0)])
        ws.each = False
        ws.job.reset()
        yield from self.render()
        self.assertAlmostEqual(info(ws.job.result.output)["duration"], 15, delta=0.05)
        yield from self.ready(self.video)                                  # and the sound of a video, in the same window
        ws = self.win.ws
        self.assertTrue(self.ask("video-out-params"))
        ws.fmt = "mp3"
        yield from self.render()
        self.assertEqual(self.tones([ws.job.result.output]), [(440, 40.0)])

    def test_the_whole_job_with_sound(self):
        self.run_window(self.cut)
        self.run_window(self.again)


if __name__ == "__main__":
    unittest.main()
