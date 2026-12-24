"""Finish (phase 8) without a window: draft and full results, which edit a file shows, pieces of long clips, a full disk,
missing tools, a silent microphone, files that go away, two windows.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_finish"""
import json
import os
import sys
import tempfile
import time
import unittest
from collections import namedtuple
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipedit as ce, clipspec as cs, settings, vo_record as vr  # noqa: E402
from core.edit_render import default_output  # noqa: E402
from core.sequence import Clip, Media, Sequence  # noqa: E402
from editor import recording as rc, rendered, trouble  # noqa: E402
from editor.claim import Claim  # noqa: E402
from editor.watch import Watch  # noqa: E402
from tests.test_clip_render import Base, numbers  # noqa: E402

FULL = OSError(28, "No space left on device")
Usage = namedtuple("Usage", "total used free")


class Results(Base):
    SECONDS = 12

    def state(self, spec):
        return tuple(rendered.state(self.src, spec, q) for q in ("full", "draft"))

    def tearDown(self):
        for q in ("full", "draft"):
            if os.path.exists(default_output(self.src, q)):
                os.remove(default_output(self.src, q))

    def test_a_draft_touches_nothing_of_the_full_render(self):
        spec = self.add_cue(ce.split(cs.default_edit(), self.seq(cs.default_edit()), 5).spec, 3, 1)
        home = cs.work_dir(self.src)

        def mine():
            paths = [default_output(self.src), *(os.path.join(cr.clips_dir(self.src), n) for n in self.clip_files() if n.startswith("full-")),
                     *(os.path.join(home, n) for n in os.listdir(home) if n.startswith("voice-"))]
            return {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in paths}
        self.render(spec)
        before = mine()
        self.assertEqual(len(before), 4)
        self.assertEqual(self.render(spec, quality="draft").encoded, 2)
        self.assertFalse([n for n in os.listdir(home) if n.startswith("draft-voice")])       # the voice of the full one serves
        shorter = ce.trim(spec, self.seq(spec), "v1", "out", 4).spec                         # another voice track, another clip
        self.assertEqual(self.render(shorter, quality="draft").encoded, 1)
        self.assertEqual(len([n for n in os.listdir(home) if n.startswith("draft-voice")]), 1)
        self.assertEqual(mine(), before)
        self.assertEqual(self.render(spec).encoded, 0)

    def test_which_edit_the_files_show(self):
        spec = ce.split(cs.default_edit(), self.seq(cs.default_edit()), 5).spec
        self.assertEqual(self.state(spec), ("none", "none"))
        for q in ("full", "draft"):
            with open(default_output(self.src, q), "wb") as f:
                f.write(b"x" * 10)
        self.assertEqual(self.state(spec), ("unknown", "unknown"))                           # no note: made by something else
        rendered.note(self.src, spec, default_output(self.src))
        other = ce.set_speed(spec, self.seq(spec), "v1", 2).spec
        self.assertEqual((self.state(spec), self.state(other)), (("current", "unknown"), ("older", "unknown")))
        rendered.note(self.src, other, default_output(self.src, "draft"))
        self.assertEqual(self.state(other), ("older", "current"))
        again = cs.sanitize_edit(json.loads(json.dumps(spec)))[0]                             # saved and read again
        self.assertEqual(self.state(again), ("current", "older"))
        with open(default_output(self.src), "ab") as f:                                       # replaced by another program
            f.write(b"more")
        self.assertEqual(self.state(spec)[0], "unknown")
        with mock.patch("editor.rendered.open", side_effect=FULL, create=True):               # never an error
            rendered.note(self.src, spec, default_output(self.src))


class Pieces(unittest.TestCase):
    def setUp(self):
        self.m = Media("long.mp4", 3117.023, 1366, 768, Fraction(30), "h264", True, first=0.023)

    def cut(self, spec):
        seq = cs.sequence_of(spec, {"m1": self.m})
        return (seq, *cr.pieces(spec, seq))

    def spec(self, *clips):
        spec = cs.default_edit()
        spec["clips"] = [{"id": f"v{k}", "file": "m1", "in": a, "out": b, "speed": float(s)} for k, (a, b, s) in enumerate(clips, 1)]
        return spec

    def test_the_same_frames(self):
        spec = self.spec((0, 3117.023, 1), (self.m.snap(100), self.m.snap(1000), 3), (self.m.snap(7.7), self.m.snap(400), 1.3), (10.023, 70.023, 1))
        seq, _, cut = self.cut(spec)
        self.assertEqual(cut.frames, seq.frames)
        self.assertGreater(len(cut.items), 60)
        by = {}
        for p in cut.items:
            by.setdefault(p.clip.id.split("/")[0], []).append(p)
        self.assertEqual(len(by["v4"]), 1)                                    # a minute stays whole
        for p in seq.items:
            for q in by[p.clip.id]:                                          # the first frame of a piece is that of the clip
                self.assertAlmostEqual(q.clip.start, p.clip.start + (q.out - p.out) * p.clip.speed / 30, delta=1 / 30 + 2e-5)

    def test_a_change_leaves_the_other_pieces(self):
        def keys(spec):
            _, _, cut = self.cut(spec)
            return {(p.clip.start, p.n, p.clip.speed) for p in cut.items}
        whole = keys(self.spec((0, 3117.023, 1)))
        self.assertEqual(len(whole), 52)
        for other in (self.spec((self.m.snap(12.4), 3117.023, 1)), self.spec((0, self.m.snap(1500.5), 1), (self.m.snap(1500.5), 3117.023, 1)),
                      self.spec((0, self.m.snap(615), 1), (self.m.snap(640), 3117.023, 1))):
            self.assertLessEqual(len(keys(other) - whole), 2)

    def test_overlays_go_to_their_pieces(self):
        spec = self.spec((0, 3117.023, 1))
        seq = cs.sequence_of(spec, {"m1": self.m})
        spec = ce.add_overlay(spec, seq, {"type": "blur", "x": 0, "y": 0, "w": 50, "h": 50}, 590, 730)[0].spec
        seq, new, cut = self.cut(spec)
        seen = [(cut[p.clip.id].out + a, cut[p.clip.id].out + b) for p in cut.items for _, a, b in cs.clip_overlays(new, cut, p.clip.id)]
        self.assertEqual(len(seen), 4)
        self.assertEqual((seen[0][0], seen[-1][1]), (590 * 30, 730 * 30))
        self.assertEqual([a for a, _ in seen[1:]], [b for _, b in seen[:-1]])
        self.assertEqual(len(spec["overlay"][0]["parts"]), 1)                                 # the edit itself is untouched


class PiecesRendered(Base):
    SECONDS = 30

    def test_every_frame_and_what_is_made_again(self):
        with mock.patch.object(cr, "PIECE", 6.0):
            spec = self.edit(("m1", 0.0, self.main.end), ("m1", self.main.snap(3), self.main.snap(27), 2))
            seq = self.seq(spec)
            with mock.patch.object(cr, "PIECE", 1000.0):
                whole = self.render(spec)
                self.assertEqual(whole.encoded, 2)
                want = numbers(whole.output)
            res = self.render(spec)
            got = numbers(res.output)
            self.assertEqual(got, want)
            self.assertGreater(res.encoded, 5)
            spec = ce.add_overlay(spec, seq, {"type": "blur", "x": 40, "y": 100, "w": 60, "h": 40}, 14, 15)[0].spec
            res = self.render(spec)
            self.assertEqual(res.encoded, 1)
            self.assertEqual(numbers(res.output), got)
            spec = ce.trim(spec, self.seq(spec), "v1", "in", 2).spec                      # its first piece, and no other
            self.assertEqual(self.render(spec).encoded, 1)


class Trouble(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def test_missing_tools(self):
        there = os.path.join(self.dir, "ffmpeg.exe")
        open(there, "w").close()
        self.assertEqual(trouble.missing_tools((there, os.path.join(self.dir, "mpv.exe"))), ["mpv.exe"])
        self.assertIn("Missing in the bin folder: mpv.exe", trouble.tools_text(["mpv.exe"]))
        with mock.patch("editor.trouble.missing_tools", return_value=["ffmpeg.exe"]):
            self.assertIn("ffmpeg.exe", trouble.explain(FileNotFoundError(2, "x"), self.dir))

    def test_a_full_disk_in_every_form(self):
        win = OSError(22, "x")
        win.winerror = 112
        for e in (FULL, win, "av_interleaved_write_frame(): No space left on device", "There is not enough space on the disk"):
            self.assertIn("the disk is full", trouble.explain(e, self.dir))
        self.assertEqual(trouble.explain(ValueError("odd"), self.dir), "odd")
        with mock.patch("editor.trouble.shutil.disk_usage", return_value=Usage(10**9, 10**9, 1000)):      # it did not say why
            self.assertIn(f"the disk is full ({os.path.splitdrive(self.dir)[0]})", trouble.explain("Conversion failed!", self.dir))

    def test_settings_survive_a_full_disk(self):
        with mock.patch.dict(os.environ, {"VFAST_SETTINGS": os.path.join(self.dir, "s.json")}):
            settings.set("a", 1)
            with mock.patch("core.settings.json.dump", side_effect=FULL):
                settings.set("b", 2)
            self.assertEqual((settings.get("a"), settings.get("b")), (1, None))

    def test_two_windows(self):
        path = os.path.join(self.dir, "A.mp4")
        one = Claim(path)
        two = Claim(path.upper())
        self.assertEqual((one.shared, two.shared, one.of(path.lower())), (False, True, True))
        one.release()
        two.release()
        three = Claim(path)
        self.assertFalse(three.shared)
        three.release()


class Files(unittest.TestCase):
    def test_gone_and_back(self):
        told, calls = [], []
        with tempfile.TemporaryDirectory() as d:
            v, i, never = (os.path.join(d, n) for n in ("v.mp4", "i.png", "never.mp4"))
            for p in (v, i):
                open(p, "w").close()
            w = Watch(calls.append, lambda ms, fn: 1, lambda job: None, lambda: ({v, never}, {i}), lambda gone, back: told.append((gone, back)))

            def look():
                w.look()
                end = time.time() + 5
                while not calls and time.time() < end:
                    time.sleep(0.01)
                calls.pop()()
            look()
            os.remove(v)
            os.remove(i)
            look()
            look()
            self.assertEqual(told, [({v, i}, {})])                              # told once; "never" was not there at all
            for p in (v, i):
                open(p, "w").close()
            media = Media(v, 5.0)
            with mock.patch("editor.watch.probe_media", side_effect=[cr.RenderError("half"), media]):
                look()
                self.assertEqual(told[1:], [(set(), {i: None})])                # still being copied: looked at again
                look()
            self.assertEqual(told[2:], [(set(), {v: media})])
            w.close()


class FakeRecorder:
    def __init__(self):
        self.t, self.why, self.raw = 0.0, None, ""

    def start(self, source, raw, log):
        self.raw = raw
        with open(raw, "wb") as f:
            f.write(b"0" * 100)

    def elapsed(self):
        return self.t

    def failure(self):
        return self.why

    def stop(self, *a):
        pass


class Microphone(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lost, self.jobs, self.recorder = [], [], FakeRecorder()
        home = os.path.join(tmp.name, "v")
        model = mock.Mock(home=home, writable=True, leftovers=[])
        model.row.return_value = {"id": "c1", "text": "", "takes": [], "take": ""}
        os.makedirs(os.path.dirname(vr.raw_path(home, "c1", "t1")), exist_ok=True)
        self.rec = rc.Recording(model, lambda fn: None, lambda ms, fn: self.jobs.append(fn) or 1, lambda job: None, mock.Mock(), lambda: None,
                                self.recorder)
        self.rec.on_lost = lambda: self.lost.append(1)
        self.assertEqual(self.rec.start("c1", "USB", 0.0), "")

    def tick(self, t):
        self.recorder.t = t
        self.jobs.pop()()

    def test_cannot_be_used(self):
        self.recorder.why = "Error opening input files: I/O error"
        self.tick(0.6)
        self.assertEqual((self.rec.state, self.lost), ("idle", [1]))
        self.assertIn("Is it plugged in", self.rec.notes["c1"])
        self.assertFalse(os.path.exists(self.recorder.raw))

    def test_full_disk(self):
        self.recorder.why = "av_write: No space left on device"
        self.tick(0.6)
        self.assertIn("the disk is full", self.rec.notes["c1"])
        self.assertEqual(self.lost, [])

    def test_the_file_stops_growing(self):
        with mock.patch.object(self.rec, "_finish") as finish:
            for t in (0.6, 1.2, 1.8, 3.0, 5.0):                             # nothing new since 0.6
                self.tick(t)
                if finish.called:
                    break
            self.assertEqual((self.rec.state, t), ("rec", 5.0))
            self.assertIn("Is it still plugged in?", finish.call_args[0][0])
            self.assertEqual(self.lost, [1])

    def test_it_grows(self):
        with mock.patch.object(self.rec, "_finish") as finish:
            for t in range(1, 20):
                with open(self.recorder.raw, "ab") as f:
                    f.write(b"0")
                self.tick(float(t))
            self.assertFalse(finish.called)


if __name__ == "__main__":
    unittest.main()
