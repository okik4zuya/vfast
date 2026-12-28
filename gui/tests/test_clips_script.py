"""assets/mpv/vfast_clips.lua in a real mpv without a window: where picture and sound are when a sped-up clip ends."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.mpv_ipc import query_property, send_command  # noqa: E402
from core.paths import ffmpeg_path, mpv_clips_script_path, mpv_path  # noqa: E402
from editor.clip_embed import OPTIONS  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
SCRIPT = os.environ.get("VFAST_CLIPS_LUA") or mpv_clips_script_path()
LOG = """
local f = io.open(mp.get_opt("log"), "w")
local function note(kind)
  f:write(string.format("%s %.3f %.3f %.3f %g\\n", kind, mp.get_time(), mp.get_property_number("time-pos", -1),
                        mp.get_property_number("audio-pts", -1), mp.get_property_number("speed")))
  f:flush()
end
mp.add_periodic_timer(0.02, function() note("tick") end)
mp.register_event("seek", function() note("seek") end)
"""
SLOW = "scale=960:540,boxblur=10:2"     # too much work for 8x: the picture falls behind the sound


class ClipsScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.video = os.path.join(cls.tmp.name, "v.mp4")
        subprocess.run([ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=60", "-f", "lavfi", "-i",
                        "sine=d=60", "-c:v", "libx264", "-preset", "ultrafast", "-g", "15", "-c:a", "aac", cls.video],
                       check=True, creationflags=NOWIN)
        with open(os.path.join(cls.tmp.name, "log.lua"), "w") as f:
            f.write(LOG)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def play(self, border: float, start: float, seconds: float, vf="", audio="mute", do=None):
        """Plays from `start` over the end of an 8x clip; [(kind, clock, picture, sound, speed)]."""
        pipe = rf"\\.\pipe\vfast-test-clips-{os.getpid()}-{time.monotonic_ns()}"
        log = os.path.join(self.tmp.name, "log.txt")
        proc = subprocess.Popen(
            [mpv_path(), f"edl://{self.video},0,60", "--no-config", f"--input-ipc-server={pipe}", f"--script={SCRIPT}",
             f"--script={os.path.join(self.tmp.name, 'log.lua')}", f"--script-opts=log={log}", "--vo=null", "--ao=null",
             "--osc=no", "--keep-open=yes", f"--start={start}", *OPTIONS, *([f"--vf=lavfi=[{vf}]"] if vf else [])],
            creationflags=NOWIN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.state = lambda speed, rev: send_command(pipe, ["script-message", "vfast-state", json.dumps(
            {"rev": rev, "segs": [[0, border, speed, 0], [border, 60, 1, border / speed]], "length": 60, "audio": audio})])
        try:
            end = time.monotonic() + 10
            while time.monotonic() < end and (query_property(pipe, "user-data/vfast/rev") != 1
                                              or query_property(pipe, "seeking") is not False):
                self.state(8, 1)
                time.sleep(0.1)
            began = query_property(pipe, "time-pos")
            self.assertAlmostEqual(began, start, delta=0.05)
            send_command(pipe, ["set_property", "pause", False])
            if do:
                do(pipe)
            time.sleep(seconds)
        finally:
            proc.kill()
            proc.wait()
        with open(log) as f:
            rows = [(a, *map(float, b)) for a, *b in (line.split() for line in f) if len(b) == 4]
        return rows

    def check_border(self, rows, border):
        at = next(i for i, r in enumerate(rows) if r[2] >= border - 0.01)
        after = rows[at:]
        for a, b in zip(after, after[1:]):                     # nothing is rushed through or skipped
            self.assertLess(b[2] - a[2] - (b[1] - a[1]), 0.25, (a, b))
        ahead = max(r[2] - border - (r[1] - after[0][1]) for r in after)
        self.assertLess(ahead, 0.25)
        self.assertGreater(after[-1][2], border + 0.8)         # it goes on
        self.assertLess(abs(after[-1][2] - after[-1][3]), 0.15)
        self.assertEqual(after[-1][4], 1)
        self.assertEqual(sum(r[0] == "seek" for r in after), 1)

    def test_next_clip_starts_at_its_start(self):
        self.check_border(self.play(30, 14, 5), 30)

    def test_with_the_sound_kept(self):
        self.check_border(self.play(30, 14, 5, audio="keep"), 30)

    def test_picture_slower_than_the_speed(self):
        self.check_border(self.play(30, 25, 7, vf=SLOW), 30)

    def test_border_just_behind_a_frame(self):
        """The seek may land on the frame 3 ms before the border: not back into the fast clip, no endless seeking."""
        self.check_border(self.play(30.003, 14, 5), 30.003)

    def test_a_seek_of_the_user_stays(self):
        def jump(pipe):
            time.sleep(0.5)
            send_command(pipe, ["seek", 45, "absolute+exact"])
        rows = self.play(30, 14, 2, do=jump)
        self.assertGreater(rows[-1][2], 45.5)
        self.assertEqual(rows[-1][4], 1)

    def test_speed_changed_while_playing(self):
        """It goes on from the picture that is shown."""
        def slower(pipe):
            time.sleep(1)
            self.state(1, 2)
        rows = self.play(50, 5, 2, vf=SLOW, do=slower)
        at = next(i for i in range(1, len(rows)) if rows[i - 1][4] == 8 and rows[i][4] == 1)
        for r in rows[at:]:                                    # a short halt is allowed, a jump ahead is not
            self.assertLess(r[2] - rows[at - 1][2] - (r[1] - rows[at - 1][1]), 0.4)
        self.assertGreater(rows[-1][2], rows[at - 1][2])


if __name__ == "__main__":
    unittest.main()
