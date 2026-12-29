"""Style in vfast Editor from the outside: the REAL window, the REAL embedded mpv and REAL ffmpeg. Choose a Style, one clip in black and white, one at
0.5x; close, open again, render, and compare the file with what the player showed."""
import array
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PIL import Image, ImageStat  # noqa: E402

from core.clip_render import probe_media  # noqa: E402
from core.mpv_ipc import send_command  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402
from tests import test_editor_e2e as e2e  # noqa: E402

AREA = (40, 100, 340, 320)                 # plain colour in the source
SPOTS = (4.0, 13.0, 30.0)                  # final seconds: Cinematic; black and white; 0.5x with Cinematic


def tone(im):
    return [round(x, 1) for x in ImageStat.Stat(im.convert("RGB").crop(AREA)).mean]


@unittest.skipUnless(os.path.exists(ffmpeg_path()) and os.path.exists(mpv_path()), "bundled ffmpeg / mpv missing")
class StyleJob(e2e.WholeJob):
    test_edit_close_reopen_render = test_an_edit_of_version_1 = None          # those have their own file

    def setUp(self):
        super().setUp()
        e2e.ff("-f", "lavfi", "-i", f"color=0x705040:s={e2e.W}x{e2e.H}:r={e2e.FPS}:d=30", "-f", "lavfi", "-i", "sine=frequency=440:duration=30",
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
               "-color_trc", "bt709", "-c:a", "aac", self.video)

    def shown(self):
        path = os.path.join(self.dir, "shown.png")
        send_command(self.win.ws.embed.pipe_name, ["screenshot-to-file", path, "video"], timeout=5)
        with Image.open(path) as im:
            return im.convert("RGB")

    def opened(self):
        yield from self.until(lambda: self.win.ws is not None, 40)
        yield from self.until(lambda: self.win.ws.embed.is_running() and self.ask("time-pos") is not None and not self.win.ws.embed.loading)
        yield 0.3

    def edit(self):
        self.win.open_video(self.video)
        yield from self.opened()
        ws, m = self.win.ws, self.win.ws.model
        plain = tone(self.shown())
        m.split(10)
        m.split(20)
        m.select(None)
        ws.style_button.invoke()
        yield 0.2
        ws.page.looks.tiles["cinematic"].invoke()                                 # at 0 s: black there, so the playhead leaves the fade
        yield from self.until(lambda: ws.t > 0.4 and tone(self.shown()) != plain and sum(tone(self.shown())) > 60)
        m.set_clip_style(["v2"], "bw")
        m.set_speed(["v3"], 0.5)
        yield from self.until(lambda: not ws.embed.loading)
        self.assertAlmostEqual(m.total, 40, delta=0.05)

    def again(self):
        self.win.open_video(self.video)
        yield from self.opened()
        ws, m = self.win.ws, self.win.ws.model
        self.assertEqual((m.spec["style"]["name"], m.seq["v2"].clip.style, m.seq["v3"].clip.speed), ("cinematic", "bw", 0.5))
        self.assertEqual(ws.style_button.cget("text"), "Style: Cinematic")
        self.seen = []
        for t in SPOTS:
            ws.seek(t)
            yield from self.player_at(t)
            yield 0.3
            self.seen.append(tone(self.shown()))
        ws.seek(0)
        yield from self.until(lambda: not ws.embed.loading and self.ask("time-pos") == 0)
        yield 0.3
        self.first = tone(self.shown())
        ws.start_render("full")
        yield from self.until(lambda: not ws.job.running, 90)
        self.assertEqual(ws.job.state, "done", ws.job.result)
        self.output = ws.render_output()

    def of_file(self, t):
        path = os.path.join(self.dir, "file.png")
        e2e.ff("-ss", str(t), "-i", self.output, "-frames:v", "1", path)
        with Image.open(path) as im:
            return tone(im)

    def test_choose_close_reopen_render(self):
        self.run_window(self.edit)
        with open(os.path.splitext(self.video)[0] + ".edit.json", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual((saved["version"], saved["style"]["name"]), (2, "cinematic"))
        self.run_window(self.again)
        self.assertAlmostEqual(probe_media(self.output).duration, 40, delta=0.1)
        for t, seen in zip(SPOTS, self.seen):
            with self.subTest(t=t):
                for a, b in zip(seen, self.of_file(t)):
                    self.assertAlmostEqual(a, b, delta=2)
        r, g, b = self.seen[1]
        self.assertLess(max(r, g, b) - min(r, g, b), 2)                            # black and white
        self.assertGreater(self.seen[0][0] - self.seen[0][2], 5)                   # and the others are not
        self.assertLess(max(self.first), 3)                                        # the fade starts in black, in both
        self.assertLess(max(self.of_file(0)), 3)
        sound = e2e.ff("-ss", "25", "-t", "5", "-i", self.output, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-")
        a = array.array("h")
        a.frombytes(sound)
        self.assertGreater(max(a), 1000)                                           # the slow clip is heard


if __name__ == "__main__":
    unittest.main()
