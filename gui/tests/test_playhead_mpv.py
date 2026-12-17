"""PlayheadPoller against the REAL bundled mpv (--vo=null): does it follow playback, how long does one
IPC question take, and does it slow down when paused? Prints the measured latencies.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_playhead_mpv"""
import heapq
import os
import queue
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.mpv_ipc import query_property, send_command  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402
from core.playhead import PlayheadPoller  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class Loop:
    """A single-threaded stand-in for Tk's mainloop: after() timers + callbacks posted from worker threads."""

    def __init__(self):
        self.timers, self.seq, self.inbox = [], 0, queue.Queue()

    def schedule(self, ms, fn):
        self.seq += 1
        heapq.heappush(self.timers, [time.monotonic() + ms / 1000, self.seq, fn, False])
        return self.seq

    def cancel(self, handle):
        for t in self.timers:
            if t[1] == handle:
                t[3] = True

    def post(self, fn):
        self.inbox.put(fn)

    def run(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                while True:
                    self.inbox.get_nowait()()
            except queue.Empty:
                pass
            while self.timers and self.timers[0][3]:
                heapq.heappop(self.timers)
            if self.timers and self.timers[0][0] <= time.monotonic():
                fn = heapq.heappop(self.timers)[2]
                fn()
                continue
            time.sleep(0.002)


class MpvPlayer:
    """What MpvEmbed.get_time_pos_async does (worker thread, answer marshalled to the loop), plus timing."""

    def __init__(self, proc, pipe, loop):
        self.proc, self.pipe, self.loop, self.latencies = proc, pipe, loop, []

    def is_running(self):
        return self.proc.poll() is None

    def get_time_pos_async(self, cb):
        def worker():
            t = time.perf_counter()
            value = query_property(self.pipe, "time-pos", timeout=1.5)
            self.latencies.append(time.perf_counter() - t)
            self.loop.post(lambda: cb(value))
        threading.Thread(target=worker, daemon=True).start()


@unittest.skipUnless(os.path.exists(mpv_path()) and os.path.exists(ffmpeg_path()), "bundled mpv/ffmpeg missing")
class RealPlayhead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.clip = os.path.join(cls.tmp.name, "clip.mp4")
        r = subprocess.run([ffmpeg_path(), "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30", "-f", "lavfi",
                            "-i", "sine=frequency=440:sample_rate=44100", "-t", "30", "-c:v", "libx264", "-preset",
                            "ultrafast", "-c:a", "aac", cls.clip], capture_output=True, creationflags=NOWIN)
        assert r.returncode == 0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.pipe = rf"\\.\pipe\vfast-playhead-{os.getpid()}-{time.time_ns()}"
        self.proc = subprocess.Popen(
            [mpv_path(), self.clip, "--vo=null", "--ao=null", "--no-config", "--keep-open=yes", "--no-terminal",
             "--pause=yes", f"--input-ipc-server={self.pipe}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
        self.addCleanup(self._kill)
        end = time.time() + 8
        while query_property(self.pipe, "duration", timeout=1.0) is None:
            self.assertLess(time.time(), end, "mpv never opened the file")
            time.sleep(0.05)
        self.loop = Loop()
        self.player = MpvPlayer(self.proc, self.pipe, self.loop)
        self.seen = []
        self.poller = PlayheadPoller(self.player, self.loop.schedule, self.loop.cancel,
                                     lambda t: self.seen.append((time.monotonic(), t)))

    def _kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()

    def test_follows_playback_then_slows_when_paused(self):
        self.poller.start()
        send_command(self.pipe, ["set_property", "pause", False])
        self.loop.run(4.0)
        playing = [(w, t) for w, t in self.seen if t is not None]
        q_play = self.poller.queries
        self.assertGreaterEqual(len(playing), 15, playing)          # ~4 s / (150 ms + answer)
        positions = [t for _, t in playing]
        self.assertEqual(positions, sorted(positions))
        (w0, p0), (w1, p1) = playing[1], playing[-1]
        self.assertAlmostEqual((p1 - p0) / (w1 - w0), 1.0, delta=0.15)    # line moves at playback speed

        send_command(self.pipe, ["set_property", "pause", True])
        self.loop.run(1.5)                                            # notices standing still
        before = self.poller.queries
        self.loop.run(3.0)
        q_paused = self.poller.queries - before
        self.assertLessEqual(q_paused, 8)                             # 500 ms interval, not 150

        lat = sorted(self.player.latencies)
        p95 = lat[int(0.95 * (len(lat) - 1))]
        print(f"\n[playhead] {q_play} queries in 4 s playing, {q_paused} in 3 s paused; IPC time-pos latency "
              f"median {statistics.median(lat) * 1000:.1f} ms, p95 {p95 * 1000:.1f} ms, max {lat[-1] * 1000:.1f} ms")
        self.assertLess(p95, 0.5)

    def test_jump_then_track(self):
        self.poller.start()
        self.loop.run(0.5)
        send_command(self.pipe, ["seek", 20, "absolute+exact"])
        self.poller.jumped(20.0)
        send_command(self.pipe, ["set_property", "pause", False])
        self.loop.run(1.5)
        after = [t for w, t in self.seen if t is not None][-1]
        self.assertTrue(20.5 < after < 22.5, self.seen[-5:])
        times = [t for _, t in self.seen]
        since_jump = times[times.index(20.0):]
        self.assertTrue(all(t is not None and t >= 19.9 for t in since_jump), "a stale answer moved the line back")


if __name__ == "__main__":
    unittest.main()
