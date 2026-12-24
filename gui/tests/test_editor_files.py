"""A file per clip, clips without their own sound, several files at once: the engine with REAL ffmpeg, and the pure parts.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_files"""
import os
import sys
import unittest
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipedit as ce, clipspec as cs, voiceover as vo  # noqa: E402
from core.edit_render import probe  # noqa: E402
from core.sequence import Media, edl  # noqa: E402
from editor import preview, rendered  # noqa: E402
from editor.render_job import RenderJob  # noqa: E402
from editor.workspace import by_name  # noqa: E402
from tests.test_clip_render import Base, contrast, make, numbers  # noqa: E402
from tests.test_edit_render import loud, samples  # noqa: E402


class Muted(Base):
    SECONDS = 12

    def test_only_the_muted_clip_is_silent_and_only_sound_is_made_anew(self):
        spec = self.edit(("m1", 0, 4), ("m1", 4, 8), ("m1", 8, 12))
        full = self.render(spec)
        self.assertGreater(min(loud(samples(full.output), a, b) for a, b in ((1, 3), (5, 7), (9, 11))), 0.95)
        quiet = ce.set_mute(spec, self.seq(spec), ["v2"], True).spec
        res = self.render(quiet)
        self.assertEqual((res.encoded, res.reused), (0, 3))
        s = samples(res.output)
        self.assertGreater(min(loud(s, 0.1, 3.95), loud(s, 8.05, 11.8)), 0.95)
        self.assertEqual(loud(s, 4.03, 7.97, 30), 0)
        self.assertEqual(numbers(res.output), numbers(full.output))

    def test_all_muted_is_a_video_without_sound(self):
        spec = cs.default_edit()
        new = ce.set_mute(spec, self.seq(spec), ["v1"], True).spec
        res = self.render(new)
        self.assertEqual(res.picture, "copied")                       # nothing is encoded for it
        self.assertFalse(probe(res.output).has_audio)
        self.assertEqual(len(numbers(res.output)), 360)
        res = self.render(self.add_cue(new, 5, 2))                    # but a voice is heard
        s = samples(res.output)
        self.assertGreater(loud(s, 5.1, 6.9), 0.95)
        self.assertEqual(max(loud(s, 0.5, 4.9), loud(s, 7.1, 11)), 0)

    def test_kept_through_split_copy_and_saving(self):
        spec = self.edit(("m1", 0, 4), ("m1", 4, 12))
        spec = ce.set_mute(spec, self.seq(spec), ["v2"], True).spec
        self.assertFalse(ce.set_mute(spec, self.seq(spec), ["v2"], True).changed)
        spec = ce.split(spec, self.seq(spec), 6).spec
        spec = ce.copy(spec, self.seq(spec), ["v3"], 0).spec
        clean, warnings = cs.sanitize_edit(spec)
        self.assertEqual(([c.get("mute", False) for c in clean["clips"]], warnings), ([True, False, True, True], []))
        seq = self.seq(clean)
        self.assertEqual([len(s) for s in preview.speeds(clean, seq)["segs"]], [5, 4, 5, 5])
        plain = ce.set_mute(clean, seq, [c["id"] for c in clean["clips"]], False).spec
        self.assertEqual(edl(seq), edl(self.seq(plain)))               # the player need not load anything
        self.assertNotIn("mute", str(plain["clips"]))


class Each(Base):
    SECONDS = 12

    def each(self, spec, **kw):
        res = cr.EachRender(self.src, spec, **kw).run()
        self.assertEqual(res.error, "")
        return res

    def test_every_clip_is_its_own_file(self):
        make(self.path("b.mp4"), 5, 640, 480, 25)
        self.media["m2"] = cr.probe_media(self.path("b.mp4"))
        spec = self.edit(("m1", 0, 4), ("m2", 1, 3), ("m1", 6, 12, 2), ("m1", 8, 10))
        spec["overlay"] = [{"id": "o1", "type": "blur", "x": 100, "y": 120, "w": 60, "h": 40, "strength": 20,
                            "parts": [{"clip": "v1", "from": 1.0, "to": 2.0}, {"clip": "v4", "from": 8.0, "to": 9.0}]}]
        spec = ce.set_mute(spec, self.seq(spec), ["v4"], True).spec
        spec = self.add_cue(spec, 3, 2)                               # goes on for 1 s after the first clip
        seq = self.seq(spec)
        self.assertEqual(cs.cues_cut(spec, seq, cs.voice_home(self.src), ["v1"]), ["Cue 1 goes on for 1.0 s after Clip 1: that part is cut off."])
        self.assertEqual(cs.cues_cut(spec, seq, cs.voice_home(self.src), ["v2"]), [])
        told = []
        res = self.each(spec, on_progress=lambda step, f: told.append((step, f)))
        base = os.path.splitext(self.src)[0]
        name = os.path.basename(base)
        self.assertEqual(res.outputs, [os.path.join(base + "_clips", f"{name}_0{k}.mp4") for k in (1, 2, 3, 4)])
        self.assertEqual(sorted(os.listdir(base + "_clips")), [os.path.basename(p) for p in res.outputs])
        one, two, three, four = res.outputs
        whole = numbers(self.render(spec).output)
        self.assertEqual([len(numbers(p)) for p in res.outputs], [120, 60, 90, 60])
        self.assertEqual([n for p in res.outputs for n in numbers(p)], whole)
        self.assertEqual(numbers(four), list(range(239, 299)))        # 8.0 s: the recording begins 0.023 s late
        self.assertEqual((probe(two).width, probe(two).height), (320, 180))
        blurred = [n for n, c in enumerate(contrast(one)) if c < 60]
        self.assertEqual((blurred[0], len(blurred)), (30, 30))
        self.assertEqual([n for n, c in enumerate(contrast(four)) if c < 60], list(range(30)))
        s = samples(one)
        self.assertGreater(min(loud(s, 0.2, 2.9), loud(s, 3.1, 3.9)), 0.95)
        self.assertEqual([probe(p).has_audio for p in res.outputs], [True, True, True, False])
        for p, want in zip(res.outputs, (4, 2, 3, 2)):
            self.assertAlmostEqual(vo.audio_duration(p), want, delta=0.06)
        for step in ("picture", "voice"):
            f = [x for s, x in told if s == step]
            self.assertEqual((f, round(f[-1], 6)), (sorted(f), 1.0))
        # the whole video afterwards needs no encoding, and the other way round
        self.assertEqual((self.render(spec).encoded, self.each(spec).encoded), (0, 0))

    def test_selected_ones_leave_everything_else(self):
        spec = self.edit(("m1", 0, 3), ("m1", 3, 6), ("m1", 6, 9))
        whole = numbers(self.render(self.add_cue(spec, 1, 1)).output)
        before = (self.clip_files(), sorted(os.listdir(cs.work_dir(self.src))))
        res = self.each(spec, clips=["v3"], quality="full")
        self.assertEqual([os.path.basename(p)[-7:] for p in res.outputs], ["_03.mp4"])
        self.assertEqual(numbers(res.outputs[0]), whole[180:])
        self.assertEqual((self.clip_files(), sorted(os.listdir(cs.work_dir(self.src)))), before)
        draft = self.each(spec, clips=["v1"], quality="draft")
        self.assertIn("_clips_draft", draft.output)
        self.assertIn("no clip", cr.EachRender(self.src, spec, clips=["v9"]).run().error)

    def test_stop_keeps_the_finished_files(self):
        spec = self.edit(("m1", 0, 3), ("m1", 3, 6), ("m1", 6, 9))
        whole = numbers(self.render(spec).output)
        run = cr.EachRender(self.src, spec, on_progress=lambda step, f: run.stop() if f > 0.4 else None)
        res = run.run()
        self.assertTrue(res.stopped)
        self.assertEqual(len(res.outputs), 1)
        self.assertEqual(os.listdir(res.output), [os.path.basename(res.outputs[0])])
        self.assertEqual(numbers(res.outputs[0]), whole[:90])

    def tearDown(self):
        base = os.path.splitext(self.src)[0]
        for folder in (base + "_clips", base + "_clips_draft"):
            if os.path.isdir(folder):
                for n in os.listdir(folder):
                    os.remove(os.path.join(folder, n))
                os.rmdir(folder)

    def test_the_job_notes_every_file(self):
        spec, calls = self.edit(("m1", 0, 3), ("m1", 3, 6)), []
        job = RenderJob(calls.append)
        self.assertTrue(job.start(self.src, spec, clips=["v1", "v2"]))
        job._thread.join(60)
        while calls:
            calls.pop(0)()
        self.assertEqual((job.state, len(job.result.outputs)), ("done", 2))
        files = list(cr.each_outputs(self.src, self.seq(spec)).values())
        self.assertEqual(rendered.states(self.src, spec, files), ["current"] * 2)
        self.assertEqual(rendered.states(self.src, ce.split(spec, self.seq(spec), 1).spec, files), ["older"] * 2)
        self.assertNotEqual(rendered.state(self.src, spec), "current")               # the whole video is another file


class SeveralFiles(unittest.TestCase):
    A = Media("C:/v/a.mp4", 30.0, 640, 360, Fraction(30), "h264", True)

    def test_in_a_row_and_each_listed_once(self):
        spec, media = cs.default_edit(), {"m1": self.A}
        b, c = (Media(f"C:/v/{n}.mp4", s, 640, 360, Fraction(30), "h264", True) for n, s in (("b", 5.0), ("c", 7.0)))
        res = ce.insert(spec, cs.sequence_of(spec, media), [b, c, self.A, b], 30.0)
        self.assertEqual([r["file"] for r in res.spec["clips"]], ["m1", "m2", "m3", "m1", "m2"])
        self.assertEqual((res.files, len(res.spec["files"]), len(res.ids)), ({"m2": 0, "m3": 1}, 3, 4))
        res = ce.insert(spec, cs.sequence_of(spec, media), [b, c], 10.0)
        self.assertEqual([(r["file"], round(r["in"])) for r in res.spec["clips"]], [("m1", 0), ("m2", 0), ("m3", 0), ("m1", 10)])
        self.assertFalse(ce.insert(spec, cs.sequence_of(spec, media), [], 10.0).changed)

    def test_order_of_the_names(self):
        got = by_name(("C:/v/part 10.mp4", "C:/v/Part 2.mp4", "C:/v/part 1.mp4", "C:/v/3.mp4", "C:/v/intro.mp4"))
        self.assertEqual([os.path.basename(p) for p in got], ["3.mp4", "intro.mp4", "part 1.mp4", "Part 2.mp4", "part 10.mp4"])
        self.assertEqual(by_name(""), [])


if __name__ == "__main__":
    unittest.main()
