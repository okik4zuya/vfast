"""Status badge + Simulate result: the REAL bundled mpv running assets/mpv/vfast_ranges.lua (no window: --vo=null).
Needs bin/mpv.exe and bin/ffmpeg.exe. Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_mpv_ranges"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import cut  # noqa: E402
from core.mpv_ipc import query_property, send_command  # noqa: E402
from core.paths import ffmpeg_path, mpv_path, mpv_script_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
TOTAL = 12.0
REMOVE, FAST = [("3", "5")], [("6", "9")]          # source seconds; factor 3


def payload(rev, sim, remove=REMOVE, fast=FAST, factor=3, audio="mute", total=TOTAL):
    plan = cut.plan_segments(remove, fast, total)
    state = cut.ranges_payload(plan, total, factor, audio)
    state.update(rev=rev, sim=sim)
    return state


@unittest.skipUnless(os.path.exists(mpv_path()) and os.path.exists(ffmpeg_path()) and os.path.exists(mpv_script_path()),
                     "bundled mpv/ffmpeg/script missing")
class RealMpv(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.clip = os.path.join(cls.tmp.name, "clip.mp4")
        r = subprocess.run([ffmpeg_path(), "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=25",
                            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", str(TOTAL),
                            "-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-c:a", "aac", cls.clip],
                           capture_output=True, creationflags=NOWIN)
        assert r.returncode == 0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def start(self, mute=False, pause=True):
        self.pipe = rf"\\.\pipe\vfast-test-{os.getpid()}-{time.time_ns()}"
        self.proc = subprocess.Popen(
            [mpv_path(), self.clip, "--vo=null", "--ao=null", "--no-config", "--keep-open=yes", "--no-terminal",
             f"--pause={'yes' if pause else 'no'}", f"--mute={'yes' if mute else 'no'}",
             f"--input-ipc-server={self.pipe}", f"--script={mpv_script_path()}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
        self.addCleanup(self.stop)
        self.rev = 0
        self.wait(lambda: self.prop("duration") is not None, "mpv never opened the file")

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()

    def prop(self, name):
        return query_property(self.pipe, name, timeout=1.0)

    def wait(self, cond, msg, timeout=8.0):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return
            time.sleep(0.05)
        self.fail(msg)

    def push(self, **kw):
        """Send the state exactly as MpvEmbed does and wait for the script's acknowledgement."""
        self.rev += 1
        state = payload(self.rev, **kw)
        send_command(self.pipe, ["script-message", "vfast-state", json.dumps(state, separators=(",", ":"))])
        self.wait(lambda: self.prop("user-data/vfast/rev") == self.rev, "state not acknowledged")

    def seek_paused(self, t):
        send_command(self.pipe, ["seek", t, "absolute+exact"])
        self.wait(lambda: abs((self.prop("time-pos") or -9) - t) < 0.1, f"seek to {t} failed")

    def play_and_sample(self, until=11.5):
        """Play from 0, sample (pos, speed, mute, status) every ~40 ms."""
        send_command(self.pipe, ["set_property", "pause", False])
        samples, end = [], time.time() + 25
        while time.time() < end:
            pos = self.prop("time-pos")
            if pos is None:
                continue
            samples.append((pos, self.prop("speed"), self.prop("mute"), self.prop("user-data/vfast/status")))
            if pos >= until:
                break
            time.sleep(0.04)
        self.assertGreaterEqual(samples[-1][0], until, "playback never reached the end")
        return samples

    # ---- simulate ---------------------------------------------------------------------------------
    def test_simulate_skips_removed_and_speeds_up(self):
        self.start()
        self.push(sim=True)
        s = self.play_and_sample()
        self.assertEqual([x for x in s if 3.3 < x[0] < 4.9], [], "a removed frame was shown")
        fast = [x for x in s if 6.5 < x[0] < 8.6]
        self.assertTrue(fast)
        self.assertTrue(all(x[1] == 3 and x[2] is True and x[3] == "fast" for x in fast), fast[:3])
        normal = [x for x in s if x[0] < 2.9 or 5.2 < x[0] < 5.9 or x[0] > 9.4]
        self.assertTrue(normal)
        self.assertTrue(all(x[1] == 1 and x[2] is False and x[3] == "normal" for x in normal), normal[:3])
        self.assertTrue(any(x[0] >= 5.0 for x in s))     # it did continue after the removed stretch

    def test_audio_keep_does_not_mute(self):
        self.start()
        self.push(sim=True, audio="keep")
        fast = [x for x in self.play_and_sample() if 6.5 < x[0] < 8.6]
        self.assertTrue(fast and all(x[1] == 3 and x[2] is False for x in fast))

    def test_users_own_mute_is_left_alone(self):
        self.start(mute=True)
        self.push(sim=True)
        s = self.play_and_sample()
        self.assertTrue(all(x[2] is True for x in s))

    def test_paused_seek_into_removed_stays_until_resume(self):
        self.start()
        self.push(sim=True)
        self.seek_paused(4.0)
        time.sleep(0.6)
        self.assertLess(abs(self.prop("time-pos") - 4.0), 0.1)          # not thrown out while paused
        self.assertEqual(self.prop("user-data/vfast/status"), "removed")
        send_command(self.pipe, ["set_property", "pause", False])
        self.wait(lambda: (self.prop("time-pos") or 0) >= 5.0, "did not leave the removed range on resume")

    def test_sim_off_restores_speed_and_mute_but_keeps_badge(self):
        self.start()
        self.push(sim=True)
        self.seek_paused(7.0)
        self.wait(lambda: self.prop("speed") == 3 and self.prop("mute") is True, "fast range not applied")
        self.push(sim=False)
        self.wait(lambda: self.prop("speed") == 1 and self.prop("mute") is False, "speed/mute not restored")
        self.assertEqual(self.prop("user-data/vfast/status"), "fast")

    def test_factor_change_applies_to_the_current_range(self):
        self.start()
        self.push(sim=True)
        self.seek_paused(7.0)
        self.wait(lambda: self.prop("speed") == 3, "3x not applied")
        self.push(sim=True, factor=6)
        self.wait(lambda: self.prop("speed") == 6, "6x not applied")

    # ---- badge only -------------------------------------------------------------------------------
    def test_badge_status_without_simulation_changes_nothing_in_playback(self):
        self.start()
        self.push(sim=False)
        s = self.play_and_sample()
        self.assertTrue(all(x[1] == 1 and x[2] is False for x in s))                    # speed/mute untouched
        self.assertTrue(any(3.3 < x[0] < 4.9 for x in s))                               # removed part plays
        self.assertTrue(all(x[3] == "removed" for x in s if 3.2 < x[0] < 4.9))
        self.assertTrue(all(x[3] == "fast" for x in s if 6.2 < x[0] < 8.8))
        self.assertTrue(all(x[3] == "normal" for x in s if x[0] < 2.9 or 5.3 < x[0] < 5.9 or x[0] > 9.3))

    def test_no_ranges_means_nothing(self):
        self.start()
        self.push(sim=True, remove=[], fast=[])
        s = self.play_and_sample(until=4.0)
        self.assertTrue(all(x[3] in ("normal", None) and x[1] == 1 for x in s))
        self.seek_paused(1.0)
        self.assertEqual(self.prop("user-data/vfast/status"), "normal")

    def test_removed_tail_and_head(self):
        self.start()
        self.push(sim=False, remove=[("0", "1"), ("10", "12")], fast=[])
        self.seek_paused(0.5)
        self.wait(lambda: self.prop("user-data/vfast/status") == "removed", "head not flagged")
        self.seek_paused(11.0)
        self.wait(lambda: self.prop("user-data/vfast/status") == "removed", "tail not flagged")
        self.seek_paused(5.0)
        self.wait(lambda: self.prop("user-data/vfast/status") == "normal", "middle not normal")

    def test_big_state_is_accepted(self):
        self.start()
        remove = [(str(i * 0.02), str(i * 0.02 + 0.01)) for i in range(1, 500)]
        self.push(sim=False, remove=remove, fast=[])     # push() fails the test if it is never acknowledged

    def test_state_sent_before_the_script_is_ready_is_picked_up_by_retrying(self):
        """What MpvEmbed's worker does: re-send until the rev comes back."""
        self.start()
        self.rev += 1
        state = payload(self.rev, sim=False)
        msg = ["script-message", "vfast-state", json.dumps(state)]
        for _ in range(10):
            send_command(self.pipe, msg)
            if self.prop("user-data/vfast/rev") == self.rev:
                break
            time.sleep(0.2)
        self.assertEqual(self.prop("user-data/vfast/rev"), self.rev)


if __name__ == "__main__":
    unittest.main()
