"""Speed-up ranges in Cut: plan, filter graph, golden regression, real ffmpeg render.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest discover -s tests -t ."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import cut  # noqa: E402
from core.cut import Seg, atempo_chain, build_filter, plan_segments  # noqa: E402
from core.paths import ffmpeg_path, ffprobe_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def R(*pairs):
    return [(str(a), str(b)) for a, b in pairs]


class Plan(unittest.TestCase):
    def kinds(self, plan):
        return [(round(g.start, 3), round(g.end, 3), g.kind) for g in plan]

    def test_no_ranges_is_one_keep(self):
        self.assertEqual(self.kinds(plan_segments([], [], 60)), [(0, 60, "keep")])

    def test_remove_and_fast_split_the_timeline(self):
        plan = plan_segments(R((10, 20)), R((30, 50)), 60)
        self.assertEqual(self.kinds(plan), [(0, 10, "keep"), (20, 30, "keep"), (30, 50, "fast"),
                                            (50, 60, "keep")])

    def test_no_overlap_and_sorted(self):
        plan = plan_segments(R((5, 15), (40, 41)), R((10, 30), (28, 45), (50, 52)), 60)
        for a, b in zip(plan, plan[1:]):
            self.assertLessEqual(a.end, b.start + 1e-9)
        self.assertEqual([g.start for g in plan], sorted(g.start for g in plan))

    def test_remove_wins_over_fast(self):
        plan = plan_segments(R((10, 20)), R((5, 25)), 40)
        self.assertEqual(self.kinds(plan), [(0, 5, "keep"), (5, 10, "fast"), (20, 25, "fast"), (25, 40, "keep")])

    def test_fast_fully_inside_remove_disappears(self):
        plan = plan_segments(R((10, 30)), R((12, 20)), 40)
        self.assertNotIn("fast", [g.kind for g in plan])

    def test_overlapping_fast_rows_are_merged(self):
        plan = plan_segments([], R((10, 20), (15, 30), (30, 35)), 60)
        self.assertEqual([g for g in self.kinds(plan) if g[2] == "fast"], [(10, 35, "fast")])

    def test_clipped_to_duration(self):
        plan = plan_segments([], R((50, 90)), 60)
        self.assertEqual(self.kinds(plan), [(0, 50, "keep"), (50, 60, "fast")])
        self.assertEqual(plan_segments([], R((70, 80)), 60), [Seg(0, 60, "keep")])

    def test_tiny_segments_dropped(self):
        plan = plan_segments(R((10, 20)), R((20.01, 30)), 40)
        self.assertEqual(self.kinds(plan), [(0, 10, "keep"), (20.01, 30, "fast"), (30, 40, "keep")])
        plan = plan_segments(R((10, 20)), R((20.02, 30)), 40)   # 20.00-20.02 is < 1 frame: gone
        self.assertEqual(self.kinds(plan)[1:2], [(20.02, 30, "fast")])

    def test_empty_and_bad_rows_ignored(self):
        plan = plan_segments([("", ""), ("abc", "5"), ("0:0:9", "0:0:3")], [("", "10")], 20)
        self.assertEqual(self.kinds(plan), [(0, 20, "keep")])

    def test_matches_cut_media_keep_spans_when_no_fast(self):
        plan = plan_segments(R((10, 20), (30, 35)), [], 60)
        self.assertEqual(self.kinds(plan), [(0, 10, "keep"), (20, 30, "keep"), (35, 60, "keep")])


class Filter(unittest.TestCase):
    PLAN = [Seg(0, 10, "keep"), Seg(10, 40, "fast"), Seg(40, 60, "keep")]

    def test_atempo_chain(self):
        self.assertEqual(atempo_chain(1.5), "atempo=1.5")
        self.assertEqual(atempo_chain(2), "atempo=2")
        self.assertEqual(atempo_chain(3), "atempo=2,atempo=1.5")
        self.assertEqual(atempo_chain(4), "atempo=2,atempo=2")
        self.assertEqual(atempo_chain(8), "atempo=2,atempo=2,atempo=2")
        for f in (1.25, 1.5, 2, 3, 4, 6, 8):
            prod = 1.0
            for x in re.findall(r"atempo=([\d.]+)", atempo_chain(f)):
                self.assertLessEqual(float(x), 2.0)
                prod *= float(x)
            self.assertAlmostEqual(prod, f, places=5)

    def test_fast_branch_and_fps_everywhere(self):
        g = build_filter(self.PLAN, True, 3, "mute", "30000/1001")
        self.assertIn("[0:v]trim=start=10:end=40,setpts=(PTS-STARTPTS)/3,fps=30000/1001[v2]", g)
        self.assertIn("[0:v]trim=start=0:end=10,setpts=PTS-STARTPTS,fps=30000/1001[v1]", g)
        self.assertEqual(g.count("fps=30000/1001"), 3)
        self.assertTrue(g.endswith("[v1][a1][v2][a2][v3][a3]concat=n=3:v=1:a=1[outv][outa]"))

    def test_mute_vs_keep(self):
        mute = build_filter(self.PLAN, True, 3, "mute", "30")
        keep = build_filter(self.PLAN, True, 3, "keep", "30")
        self.assertEqual(mute.count("volume=0"), 1)
        self.assertNotIn("volume=0", keep)
        self.assertEqual(keep.count("atempo=2,atempo=1.5"), 1)

    def test_every_audio_branch_has_uniform_format(self):
        g = build_filter(self.PLAN, True, 3, "mute", "30", 48000, "mono")
        self.assertEqual(g.count("aresample=48000,aformat=sample_fmts=fltp:channel_layouts=mono"), 3)

    def test_no_audio(self):
        g = build_filter(self.PLAN, False, 3, "mute", "30")
        self.assertNotIn("[0:a]", g)
        self.assertTrue(g.endswith("concat=n=3:v=1:a=0[outv]"))


class Payload(unittest.TestCase):
    """What the mpv badge/simulation gets must be the render's plan, not a second computation."""

    def test_segments_equal_plan_segments(self):
        for remove, fast in ((R((10, 20)), R((30, 50))), (R((5, 15), (40, 41)), R((10, 30), (28, 45))),
                             ([], R((1, 2))), (R((0, 3)), []), (R((10, 70)), R((20, 30)))):
            plan = plan_segments(remove, fast, 60)
            p = cut.ranges_payload(plan, 60, 3, "mute")
            self.assertEqual([(s, e, k) for s, e, k in p["segs"]],
                             [(round(g.start, 4), round(g.end, 4), g.kind) for g in plan])

    def test_nothing_to_show_is_empty(self):
        p = cut.ranges_payload(plan_segments([], [], 60), 60, 3, "mute")
        self.assertEqual(p["segs"], [])
        p = cut.ranges_payload(plan_segments(R((100, 200)), R((300, 400)), 60), 60, 3, "mute")
        self.assertEqual(p["segs"], [])

    def test_fields(self):
        p = cut.ranges_payload(plan_segments([], R((10, 20)), 60), 60, 4, "keep")
        self.assertEqual((p["total"], p["factor"], p["audio"]), (60.0, 4.0, "keep"))
        self.assertEqual(cut.ranges_payload([], 60, 3, "whatever")["audio"], "mute")

    def test_a_removed_tail_is_visible_as_a_gap(self):
        p = cut.ranges_payload(plan_segments(R((50, 60)), [], 60), 60, 3, "mute")
        self.assertEqual(p["segs"], [[0.0, 50.0, "keep"]])   # < total: the script treats 50-60 as removed


class Golden(unittest.TestCase):
    """Without usable speed-up rows cut_speed_media runs exactly the command cut_media always ran."""

    def capture(self, fn):
        cmds = []

        class P:
            stdout = iter(())
            returncode = 0

            def __init__(self, cmd, **kw):
                cmds.append(cmd)

            def wait(self):
                pass

        with mock.patch.object(cut.subprocess, "Popen", P), \
                mock.patch.object(cut, "has_audio_stream", return_value=True):
            fn()
        return cmds

    def test_same_command(self):
        rem = R((10, 20), (30, 35))
        a = self.capture(lambda: cut.cut_media("in.mp4", rem, 60.0, "out.mp4", True, log=lambda *_: None))
        for fast in ([], [("", "")], R((100, 110))):   # none / empty row / beyond the end
            b = self.capture(lambda: cut.cut_speed_media("in.mp4", rem, fast, 3, "mute", 60.0, "out.mp4",
                                                         log=lambda *_: None))
            self.assertEqual(a, b)
        self.assertEqual(len(a), 1)

    def test_bad_factor_is_refused_before_running(self):
        logs = []
        cmds = self.capture(lambda: self.assertFalse(cut.cut_speed_media(
            "in.mp4", [], R((1, 5)), 20, "mute", 60.0, "out.mp4", log=logs.append)))
        self.assertEqual(cmds, [])
        self.assertTrue(any("between" in m for m in logs))


def _run(*args):
    return subprocess.run([ffmpeg_path(), "-hide_banner", *args], capture_output=True, text=True,
                          creationflags=NOWIN)


def _probe(path, entries, stream):
    out = subprocess.run([ffprobe_path(), "-v", "error", "-select_streams", stream, "-show_entries",
                          entries, "-of", "csv=p=0", path], capture_output=True, text=True,
                         creationflags=NOWIN).stdout.strip()
    return out


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class RealRender(unittest.TestCase):
    """60 s testsrc2 + 440 Hz sine; remove [10,20], speed up [30,50] 3x."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "src.mp4")
        r = _run("-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25", "-f", "lavfi",
                 "-i", "sine=frequency=440:sample_rate=44100", "-t", "60", "-c:v", "libx264",
                 "-preset", "ultrafast", "-c:a", "aac", "-ac", "2", cls.src)
        assert r.returncode == 0, r.stderr

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def render(self, audio):
        out = os.path.join(self.tmp.name, f"out_{audio}.mp4")
        ok = cut.cut_speed_media(self.src, R((10, 20)), R((30, 50)), 3, audio, 60.0, out,
                                 log=lambda *_: None, preset="ultrafast", crf=28)
        self.assertTrue(ok)
        return out

    def dur(self, path, stream):
        return float(_probe(path, "stream=duration", stream).splitlines()[0])

    def test_duration_sync_fps(self):
        out = self.render("mute")
        expected = 60 - 10 - 20 + 20 / 3
        v, a = self.dur(out, "v:0"), self.dur(out, "a:0")
        self.assertAlmostEqual(v, expected, delta=0.2)
        self.assertLess(abs(v - a), 0.1)
        self.assertEqual(_probe(out, "stream=r_frame_rate", "v:0"), "25/1")
        self.assertEqual(_probe(out, "stream=sample_rate", "a:0"), "44100")

    def test_mute_part_is_silent_keep_part_is_not(self):
        # output timeline: keep 0-10 | keep 10-20 (src 20-30) | fast 20-26.667 | keep 26.667-
        def mean_db(path, ss, t):
            r = _run("-ss", str(ss), "-t", str(t), "-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-")
            m = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", r.stderr)
            return -200.0 if m is None or m.group(1) == "-inf" else float(m.group(1))

        muted, kept = self.render("mute"), self.render("keep")
        self.assertGreater(mean_db(muted, 2, 5), -30)            # normal part is audible
        self.assertLess(mean_db(muted, 21, 4), -60)              # sped-up part is silent
        self.assertGreater(mean_db(kept, 21, 4), -30)            # kept (sped-up) audio is audible


if __name__ == "__main__":
    unittest.main()
