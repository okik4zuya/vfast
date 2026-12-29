"""Arranging clips without a window: copies that outlive their originals, stacking order, rows, marks, what the player gets for
files of mixed rotation, and the sound pictures (real ffmpeg)."""
import os
import subprocess
import sys
import threading
import time
import unittest
from dataclasses import replace
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clipedit as ce, clipspec as cs  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from core.sequence import Media  # noqa: E402
from editor import geometry, preview, waves  # noqa: E402
from tests.test_clipedit import A, B, BLUR, MEDIA, cue, edit, seq, shown, with_cues  # noqa: E402
from tests import test_editor_model as tem  # noqa: E402
from tests.test_edit_render import ff  # noqa: E402

SIDE = Media("C:/v/side.mp4", 10.0, 320, 180, Fraction(30), has_audio=True, rotation=90)


def ids(spec):
    return [c["id"] for c in spec["clips"]]


class CopyAndPaste(unittest.TestCase):
    def test_what_was_copied_survives_its_original(self):
        spec = edit(("m1", 0, 10), ("m2", 2, 6), ("m1", 20, 30))
        spec["overlay"] = [dict(BLUR, id="o1", parts=[{"clip": "v2", "from": 3.0, "to": 4.0}])]
        before = shown(spec)[300:420]
        what = ce.take(spec, seq(spec), ["v2"])
        gone = ce.delete(spec, seq(spec), ["v2"]).spec
        self.assertEqual([f["id"] for f in gone["files"]], ["m1"])
        other = ce.insert(gone, seq(gone), [MEDIA["m3"]], 0).spec                  # takes the id m2
        media = {"m1": A, "m2": MEDIA["m3"]}
        res = ce.paste(other, seq(other, media), what, 5.0)
        self.assertEqual((res.overlays, res.files), (1, {"m3": "m2"}))
        s = {**media, "m3": B}
        at = seq(res.spec, s)[res.ids[0]].out
        got = shown(res.spec, s)[at:at + 120]
        self.assertEqual([x[1:] for x in got], [x[1:] for x in before])
        self.assertEqual({x[0] for x in got}, {"m3"})

    def test_paste_twice_and_a_changed_original(self):
        spec = with_cues(edit(("m1", 0, 10), ("m1", 20, 30)), cue("c1", "v1", 2.0))
        what = ce.take(spec, seq(spec), ["v2", "v1"])
        self.assertEqual((what.cues, [c["id"] for c in what.clips]), (1, ["v1", "v2"]))
        spec = ce.trim(spec, seq(spec), "v1", "out", 5).spec
        for _ in range(2):
            spec = ce.paste(spec, seq(spec), what, seq(spec).length).spec
        self.assertEqual([(round(c["in"]), round(c["out"])) for c in spec["clips"]], [(0, 5), (20, 30)] + [(0, 10), (20, 30)] * 2)
        self.assertEqual(len(spec["voice"]["cues"]), 1)

    def test_on_the_last_frame_it_goes_behind_the_video(self):
        spec = edit(("m1", 0, 10))
        for t in (10, 10 - 1 / 30):
            self.assertEqual(ids(ce.insert(spec, seq(spec), [B], t).spec), ["v1", "v2"])
        self.assertEqual(len(ce.insert(spec, seq(spec), [B], 10 - 2 / 30).spec["clips"]), 3)
        self.assertEqual(ids(ce.insert(spec, seq(spec), [B], 0).spec), ["v2", "v1"])

    def test_too_many_overlays_are_counted(self):
        spec = edit(("m1", 0, 10))
        spec["overlay"] = [dict(BLUR, id=f"o{k}", parts=[{"clip": "v1", "from": 1.0, "to": 2.0}]) for k in range(1, 4)]
        with mock.patch.object(cs.v1, "MAX_OVERLAYS", 4):
            res = ce.copy(spec, seq(spec), ["v1"])
        self.assertEqual((res.overlays, res.left, len(res.spec["overlay"])), (1, 2, 4))


class Stacking(unittest.TestCase):
    def spec(self):
        spec = edit(("m1", 0, 30))
        spec["overlay"] = [dict(BLUR, id=f"o{k}", parts=[{"clip": "v1", "from": a, "to": b}])
                           for k, (a, b) in enumerate(((0.0, 10.0), (20.0, 25.0), (5.0, 12.0), (8.0, 22.0)), 1)]
        return spec

    def order(self, spec):
        return [fx["id"] for fx in spec["overlay"]]

    def test_only_what_is_on_at_the_same_time_counts(self):
        spec = self.spec()
        one = ce.restack(spec, seq(spec), "o1", 1)                                # o2 is elsewhere: past o3
        self.assertEqual(self.order(one.spec), ["o2", "o3", "o1", "o4"])
        two = ce.restack(one.spec, seq(spec), "o1", 1).spec
        self.assertEqual(self.order(two), ["o2", "o3", "o4", "o1"])
        self.assertFalse(ce.restack(two, seq(spec), "o1", 1).changed)
        self.assertEqual(self.order(ce.restack(two, seq(spec), "o1", -1).spec), ["o2", "o3", "o1", "o4"])
        self.assertFalse(ce.restack(spec, seq(spec), "o2", -1).changed)
        self.assertEqual(self.order(spec), ["o1", "o2", "o3", "o4"])

    def test_rows(self):
        spans = [[(0, 10)], [(20, 25)], [(5, 12)], [(8, 22)]]
        self.assertEqual(geometry.stack_rows(spans, 3), [2, 1, 1, 0])
        self.assertEqual(geometry.stack_rows(spans, 2), [1, 1, 1, 0])
        self.assertEqual(geometry.stack_rows([[(0, 5)], [(5, 9)]], 3), [0, 0])         # one after the other
        self.assertEqual(geometry.stack_rows([[(0, 2), (8, 9)], [(3, 5)]], 3), [0, 0])  # in the gap
        self.assertEqual(geometry.stack_rows([], 3), [])

    def test_marks_where_something_was_cut_out(self):
        spec = edit(("m1", 0, 5), ("m1", 5, 8), ("m1", 12, 14), ("m2", 0, 3), ("m1", 20, 22), ("m1", 1, 2))
        self.assertEqual(geometry.cuts(seq(spec)), [8.0])


class MixedRotation(tem.InFolder):
    MEDIA = {"m1": A, "m2": SIDE, "m3": replace(B, rotation=180)}

    def test_graph_turns_only_the_right_clips(self):
        spec = edit(("m1", 0, 5), ("m2", 0, 4))
        self.assertEqual(preview.fit(seq(edit(("m1", 0, 5)), self.MEDIA)), "")
        self.assertEqual(preview.fit(seq(edit(("m2", 0, 5)), self.MEDIA)), "transpose=1")
        text = preview.fit(seq(spec, self.MEDIA))
        self.assertIn("gte(t,5.000000)*lt(t,9.000000)", text)
        self.assertIn("transpose=1", text)

    @unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
    def test_graph_with_three_rotations_runs(self):
        text = preview.fit(seq(edit(("m1", 0, 1), ("m2", 0, 1), ("m3", 0, 1), ("m1", 3, 4)), self.MEDIA))
        # left half white, right half black: turned clockwise = top white, by 180 = left black
        raw = ff("-f", "lavfi", "-i", "color=white:s=320x180:r=10:d=4,drawbox=x=160:w=160:h=180:color=black:t=fill", "-vf",
                 text + ",format=gray", "-f", "rawvideo", "-")
        size = 320 * 180
        self.assertEqual(len(raw), 40 * size)

        def at(n, x, y):
            return raw[n * size + y * 320 + x] > 125
        look = [(at(n, 100, 90), at(n, 220, 90), at(n, 160, 40), at(n, 160, 140)) for n in range(40)]
        self.assertEqual([v[:2] for v in look[:10] + look[30:]], [(True, False)] * 20)
        self.assertEqual([v[2:] for v in look[10:20]], [(True, False)] * 10)
        self.assertEqual([v[:2] for v in look[20:30]], [(False, True)] * 10)


class Arranging(tem.Model):
    # the tests of the class it is built on have run already
    for _name in [n for n in dir(tem.Model) if n.startswith("test_")]:
        locals()[_name] = None

    def three(self):
        for t in (20, 50):
            self.m.split(t)
        return self.m

    def order(self):
        return [r["id"] for r in self.m.rows("clips")]

    def test_selecting_several(self):
        m, told = self.three(), []
        m.on_select = lambda: told.append(m.selected_clips)
        m.select("clips", "v3")
        m.toggle_clip("v1")
        self.assertEqual((m.selected_clips, m.selected), (["v1", "v3"], ("clips", "v3")))
        m.toggle_clip("v3")
        self.assertEqual((m.selected_clips, m.selected), (["v1"], ("clips", "v1")))
        m.toggle_clip("v1")
        self.assertEqual((m.selected_clips, m.selected), ([], None))
        m.select_clips(["v1", "v2"])
        m.select("clips", "v1")                                                 # the same one alone
        self.assertEqual(m.selected_clips, ["v1"])
        self.assertEqual(len(told), 6)
        m.select_clips(["v1", "v2", "v3"])
        m.delete("clips", "v1")
        self.assertEqual((m.selected_clips, m.selected[1] in ("v2", "v3")), (["v2", "v3"], True))
        m.select("voice", "none")
        self.assertEqual(m.selected_clips, [])

    def test_moving(self):
        m = self.three()
        m.select("clips", "v1")
        self.assertFalse(m.nudge(-1))
        self.assertTrue(m.nudge(1) and m.nudge(1))
        self.assertFalse(m.nudge(1))
        self.assertEqual((self.order(), m.selected_clips), (["v2", "v3", "v1"], ["v1"]))
        m.select_clips(["v3", "v1"])
        self.assertTrue(m.nudge(-1))
        self.assertEqual(self.order(), ["v3", "v1", "v2"])
        self.assertFalse(m.move_clips(["v3"], 1))
        m.undo()
        self.assertEqual(self.order(), ["v2", "v3", "v1"])

    def test_highlights(self):
        m = self.three()
        m.add("overlay", 30, "blur")
        m.add("voice", 40)
        m.select("clips", "v2")
        res = m.copy_to_start()
        self.assertEqual((res.overlays, res.cues, res.voice, m.selected_clips), (1, 0, ["c2"], ["v2"]))
        m.select("clips", "v3")
        m.copy_to_start()
        self.assertEqual([(c[1], c[2]) for c in self.clips()], [(20, 50), (50, 100), (0, 20), (20, 50), (50, 100)])
        self.assertEqual([round(m.span("overlay", fx["id"])[0], 3) for fx in m.spec["overlay"]], [110, 10])
        self.assertEqual([round(m.span("voice", c["id"])[0], 3) for c in m.spec["voice"]["cues"]], [120, 20])
        m.save_now()
        self.assertEqual(self.clips(self.new()), self.clips())

    def test_paste_after_its_file_left_the_edit(self):
        m, other = self.m, os.path.join(self.dir, "b.mp4")
        open(other, "w").close()
        media = Media(other, 10, 640, 480, Fraction(25), "h264", True)
        with mock.patch("editor.model.probe_media", side_effect=AssertionError("probed in the window's thread")):
            self.assertFalse(m.can_paste)
            m.insert([media], 100)
            self.assertEqual((m.total, m.selected_clips), (110, ["v2"]))
            self.assertEqual(m.copy_clips(), 1)
            m.delete_clips(["v2"])
            self.assertEqual(len(m.spec["files"]), 1)
            m.insert([replace(media, path=self.video.replace("a.mp4", "c.mp4"), duration=5.0)], 0)
            res = m.paste(5)
            self.assertEqual([(c[1], c[2]) for c in self.clips()], [(0, 5), (0, 10), (0, 100)])
            self.assertEqual(m.media[m.row("clips", res.ids[0])["file"]].path, other)
            m.undo()
            m.redo()
        self.assertEqual(m.total, 115)


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class SoundPicture(tem.InFolder):
    def setUp(self):
        super().setUp()
        # quiet 0-1 s, loud 1-2 s, nothing 2-3 s; the sound comes 0.5 s after the file's start
        ff("-f", "lavfi", "-i", "color=gray:s=64x36:r=10:d=3.5", "-itsoffset", "0.5", "-f", "lavfi", "-i",
           "sine=frequency=440:duration=3,volume='if(lt(t,1),0.05,if(lt(t,2),4,0))':eval=frame", "-c:v", "libx264", "-c:a", "aac", self.video)
        self.calls, self.m = [], Media(self.video, 3.5, 64, 36, has_audio=True)

    def until(self, what):
        end = time.time() + 10
        while not what():
            self.assertLess(time.time(), end)
            while self.calls:
                self.calls.pop(0)()
            time.sleep(0.01)

    def test_values_stand_at_their_time(self):
        data = waves.peaks(self.video)
        self.assertAlmostEqual(len(data) / waves.RATE, 3.5, delta=0.1)
        self.assertLess(max(data[:45]), 5)
        quiet, loud = data[60:140], data[160:240]
        self.assertGreater(min(quiet), 5)
        self.assertGreater(min(loud), 3 * max(quiet))
        self.assertLess(max(data[260:340]), 5)
        shown = waves.stretched(bytes([4] * 900 + [100] * 90 + [250]))            # a quiet voice and one click
        self.assertEqual((shown[0], shown[950], shown[-1]), (10, 255, 255))
        self.assertEqual((waves.stretched(b""), max(waves.stretched(bytes([2] * 50)))), (b"", 6))
        self.assertEqual(waves.peaks(os.path.join(self.dir, "none.mp4")), b"")

    def test_worked_out_once_and_kept_with_the_edit(self):
        ready = []
        w = waves.Waves(self.calls.append, lambda: ready.append(1))
        w.follow(self.video, [self.m, self.m, replace(self.m, path="x", has_audio=False)], False)
        self.until(lambda: ready)
        data = w.get(self.m)
        self.assertGreater(len(data), 300)
        self.assertFalse(os.path.exists(cs.work_dir(self.video)))                # only looked at: nothing is written
        w.follow(self.video, [self.m], True)
        folder = os.path.join(cs.work_dir(self.video), "waves")
        self.assertEqual(os.listdir(folder), [waves.file_name(self.video)])
        w.close()
        with mock.patch("editor.waves.peaks", side_effect=AssertionError("again")):
            again = waves.Waves(self.calls.append, lambda: ready.append(1))
            again.follow(self.video, [self.m], True)
            self.until(lambda: len(ready) == 2)
            self.assertEqual(again.get(self.m), data)
            again.close()

    def test_how_far_it_is(self):
        go, signs, other = threading.Event(), [], replace(self.m, path="other")
        w = waves.Waves(self.calls.append, lambda: signs.append("ready"), lambda: signs.append((w.making(self.m), w.making(other))))

        def slow(path, running, tell):
            if path == self.video:
                tell(self.m.duration / 4)                                        # at once: nothing to say yet
                time.sleep(0.4)
                tell(self.m.duration / 2)
                go.wait(5)
            return b"abc"
        with mock.patch("editor.waves.peaks", slow):
            w.follow(self.video, [self.m, other], False)
            self.assertIsNone(w.making(self.m))
            self.until(lambda: signs)
            self.assertEqual(signs, [(50, 0)])                                   # the other one waits
            go.set()
            self.until(lambda: signs.count("ready") == 2)
        self.assertEqual((w.making(self.m), w.making(other), w.making(None)), (None, None, None))
        w.close()

    def test_closing_stops_it(self):
        go, stopped = threading.Event(), []

        class Proc:
            def poll(self):
                return None

            def terminate(self):
                stopped.append(1)
                go.set()

        def slow(path, running, tell):
            running(Proc())
            go.wait(5)
            return b""
        with mock.patch("editor.waves.peaks", slow):
            w = waves.Waves(self.calls.append, lambda: self.fail("closed"))
            w.follow(self.video, [self.m], True)
            time.sleep(0.05)
            w.close()
            time.sleep(0.05)
        for fn in self.calls:
            fn()
        self.assertTrue(stopped)
        self.assertFalse(w._busy)


if __name__ == "__main__":
    unittest.main()
