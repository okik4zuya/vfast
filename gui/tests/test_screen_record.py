"""core/screen_record.py: a recording that loses the screen goes on in a new part, and the parts become one MP4.

Real ffmpeg with made-up picture and sound; no screen or microphone is read. The loss is what happened for real: the
picture ends, ffmpeg writes gdigrab's message and keeps recording sound."""
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import screen_record as sr  # noqa: E402
from core.paths import ffmpeg_path, ffprobe_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
LOST = b"[gdigrab @ 0000029065187ec0] Failed to capture image (error 5)\r\n"


def command(raw, picture=60.0, sound=60.0, size="320x180", live=True):
    pace = ["-re"] if live else []
    return [ffmpeg_path(), "-y", *pace, "-f", "lavfi", "-t", str(picture), "-i", f"testsrc=size={size}:rate=30",
            *pace, "-f", "lavfi", "-t", str(sound), "-i", "sine=frequency=440:sample_rate=44100",
            "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-fps_mode", "cfr", "-r", "30", "-c:a", "aac", "-pix_fmt", "yuv420p", raw]


def make(path, seconds, size="320x180"):
    subprocess.run(command(path, seconds, seconds, size, live=False), check=True, capture_output=True, creationflags=NOWIN)
    return path


def lengths(path):
    out = subprocess.run([ffprobe_path(), "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, creationflags=NOWIN).stdout
    return {k: float(v) for k, v in re.findall(r"(video|audio),([\d.]+)", out)}


def decode_errors(path):
    return subprocess.run([ffmpeg_path(), "-v", "error", "-i", path, "-f", "null", "-"],
                          capture_output=True, text=True, creationflags=NOWIN).stderr.strip()


def until(test, what, seconds=15):
    end = time.monotonic() + seconds
    while not what():
        if time.monotonic() > end:
            test.fail("timed out")
        time.sleep(0.05)


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="vfast it's ")   # a quote in the path: the concat list must escape it
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.logs = []

    def path(self, name):
        return os.path.join(self.dir, name)


class Finalize(Folder):
    def test_joins_parts(self):
        parts = [make(self.path("a.rec.mkv"), 2), make(self.path("a.part2.rec.mkv"), 3)]
        self.assertEqual(sr.finalize_parts(parts, self.path("a.mp4"), self.logs.append), [self.path("a.mp4")])
        got = lengths(self.path("a.mp4"))
        self.assertAlmostEqual(got["video"], 5, delta=0.2)
        self.assertAlmostEqual(got["audio"], 5, delta=0.2)
        self.assertEqual(decode_errors(self.path("a.mp4")), "")
        self.assertEqual(os.listdir(self.dir), ["a.mp4"])

    def test_sound_stays_with_the_picture_behind_the_join(self):
        """Part 2 flashes and beeps at 1 s. Whichever stream of part 1 is shorter, both must come at the same time."""
        for picture, sound in ((2, 3), (3, 2)):
            with self.subTest(picture=picture, sound=sound):
                one, two, out = self.path("s.rec.mkv"), self.path("s.part2.rec.mkv"), self.path("s.mp4")
                for path, v, a in ((one, f"color=black:s=320x180:r=30:d={picture}", f"anullsrc=r=44100:cl=mono,atrim=0:{sound}"),
                                   (two, "color=black:s=320x180:r=30:d=2,drawbox=c=white:t=fill:enable='gte(t,1)'",
                                    "sine=f=440:r=44100:d=2,volume=0:enable='lt(t,1)'")):
                    subprocess.run([ffmpeg_path(), "-y", "-f", "lavfi", "-i", v, "-f", "lavfi", "-i", a, "-c:v", "libx264",
                                    "-preset", "veryfast", "-c:a", "aac", "-pix_fmt", "yuv420p", path],
                                   check=True, capture_output=True, creationflags=NOWIN)
                self.assertEqual(sr.finalize_parts([one, two], out, self.logs.append), [out])
                err = subprocess.run([ffmpeg_path(), "-i", out, "-vf", "blackdetect=d=0.5", "-af", "silencedetect=n=-40dB:d=0.5",
                                      "-f", "null", "-"], capture_output=True, text=True, creationflags=NOWIN).stderr
                flash = float(re.findall(r"black_end:([\d.]+)", err)[-1])
                beep = float(re.findall(r"silence_end: ([\d.]+)", err)[-1])
                self.assertAlmostEqual(flash, 4, delta=0.1)
                self.assertAlmostEqual(beep, flash, delta=0.1)

    def test_other_screen_size_makes_two_files(self):
        parts = [make(self.path("a.rec.mkv"), 1), make(self.path("a.part2.rec.mkv"), 1, "640x360")]
        made = sr.finalize_parts(parts, self.path("a.mp4"), self.logs.append)
        self.assertEqual(made, [self.path("a.mp4"), self.path("a_part2.mp4")])

    def test_parts_stay_when_joining_fails(self):
        parts = [make(self.path("a.rec.mkv"), 1), make(self.path("a.part2.rec.mkv"), 1)]
        os.mkdir(self.path("a.mp4"))    # cannot be written to
        self.assertEqual(sr.finalize_parts(parts, self.path("a.mp4"), self.logs.append), [])
        self.assertTrue(all(os.path.exists(p) for p in parts))

    def test_unreadable_part_is_left(self):
        with open(self.path("a.part2.rec.mkv"), "wb") as f:
            f.write(b"nothing")
        parts = [make(self.path("a.rec.mkv"), 1), self.path("a.part2.rec.mkv")]
        self.assertEqual(sr.finalize_parts(parts, self.path("a.mp4"), self.logs.append), [self.path("a.mp4")])
        self.assertTrue(os.path.exists(parts[1]))

    def test_recover_joins_and_leaves_the_running_one(self):
        make(self.path("old.rec.mkv"), 1), make(self.path("old.part2.rec.mkv"), 1)
        make(self.path("now.rec.mkv"), 1), make(self.path("now.part2.rec.mkv"), 1)
        made = sr.recover_unfinished(self.dir, self.logs.append, exclude=self.path("now.rec.mkv"))
        self.assertEqual(made, [self.path("old.mp4")])
        self.assertAlmostEqual(lengths(made[0])["video"], 2, delta=0.2)
        self.assertEqual(sorted(os.listdir(self.dir)), ["now.part2.rec.mkv", "now.rec.mkv", "old.mp4"])


class Recorder(Folder):
    def log_bytes(self):
        with open(self.path("r.ffmpeg.log"), "rb") as f:
            return f.read()

    def recorder(self, *plans):
        """Part n is made with plans[n] (the last one for all after it)."""
        rec, made = sr.ScreenRecorder(), []
        rec.beep = False

        def build(raw):
            made.append(raw)
            return command(raw, **plans[min(len(made), len(plans)) - 1])
        rec._command = build
        self.addCleanup(lambda: rec.stop(self.logs.append))
        return rec, made

    def test_goes_on_after_the_screen_was_lost(self):
        rec, made = self.recorder({"picture": 2.0}, {})
        may = mock.patch.object(sr, "can_capture_screen", return_value=False)
        may.start()
        self.addCleanup(mock.patch.stopall)
        rec.start("mic", self.path("r.mp4"), self.logs.append)
        until(self, lambda: re.search(rb"time=00:00:0[3-9]", self.log_bytes()))
        self.assertEqual(rec.state, sr.RECORDING)
        rec._log_file.write(LOST)
        rec._log_file.flush()
        until(self, lambda: rec.state == sr.INTERRUPTED)
        until(self, lambda: rec._proc is None)
        time.sleep(1.5)
        self.assertEqual(len(made), 1)              # not before the screen is back
        self.assertTrue(rec.running)
        may.stop()
        with mock.patch.object(sr, "can_capture_screen", return_value=True):
            until(self, lambda: rec.state == sr.RECORDING)
            time.sleep(2)
            self.assertEqual(rec.stop(self.logs.append), [self.path("r.mp4")])
        self.assertEqual(rec.interruptions, 1)
        self.assertFalse(rec.running)
        got = lengths(self.path("r.mp4"))
        self.assertGreater(got["video"], 4)          # the second part has a picture
        self.assertGreater(got["audio"], 4)          # 'q' may end the two up to ~1 s apart; for sync see Finalize
        self.assertEqual(decode_errors(self.path("r.mp4")), "")
        self.assertEqual(sorted(os.listdir(self.dir)), ["r.ffmpeg.log", "r.mp4"])

    def test_stop_while_waiting_for_the_screen(self):
        rec, _ = self.recorder({})
        with mock.patch.object(sr, "can_capture_screen", return_value=False):
            rec.start("mic", self.path("r.mp4"), self.logs.append)
            until(self, lambda: b"frame=" in self.log_bytes())
            rec._log_file.write(LOST)
            rec._log_file.flush()
            until(self, lambda: rec.state == sr.INTERRUPTED and rec._proc is None)
            self.assertEqual(rec.stop(self.logs.append), [self.path("r.mp4")])

    def test_gives_up_when_ffmpeg_never_runs(self):
        rec, made = self.recorder({"size": "0x0"})
        with mock.patch.object(sr, "can_capture_screen", return_value=True):
            rec.start("mic", self.path("r.mp4"), self.logs.append)
            until(self, lambda: rec.state == sr.FAILED, 25)
        self.assertEqual(len(made), 5)
        self.assertEqual(rec.stop(self.logs.append), [])

    def test_plain_recording(self):
        rec, made = self.recorder({})
        rec.start("mic", self.path("r.mp4"), self.logs.append)
        time.sleep(3)
        self.assertEqual(rec.stop(self.logs.append), [self.path("r.mp4")])
        self.assertEqual((len(made), rec.interruptions, rec.state), (1, 0, sr.RECORDING))


class RealMessage(unittest.TestCase):
    def test_lines_of_ffmpeg(self):
        for line in (LOST, b"[in#0/gdigrab @ 0000029065187c80] Error during demuxing: I/O error"):
            self.assertTrue(sr._CAPTURE_LOST.search(line))
        self.assertFalse(sr._CAPTURE_LOST.search(b"[in#1/dshow @ 00] Error during demuxing: I/O error"))


if __name__ == "__main__":
    unittest.main()
