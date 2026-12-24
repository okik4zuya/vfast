"""A voiceover plan into the edit. Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_cueplan"""
import json
import os
import sys
import tempfile
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render, clipspec as cs, cueplan as cp  # noqa: E402
from core.sequence import Media  # noqa: E402
from editor.claim import Claim  # noqa: E402

PLAN = """# Plan
> not a cue

## A
### C01 · 0:01-0:03
**Waktu:** 2 dtk · jangkar `v1` @ 11.0 dtk

> Halo "semua",
> ini é baris dua.

*Catatan: x*

## B
> not a cue either

### C02 · 0:06-0:08
jangkar `v2` @ 46.0 dtk

> Dipercepat.
"""


def raw(path):
    with open(path, "rb") as f:
        return f.read()


class CuePlan(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.video, self.plan = os.path.join(d.name, "a.mp4"), os.path.join(d.name, "p.md")
        self.path = os.path.join(d.name, "a.edit.json")
        self.media = {"m1": Media(self.video, 100.0, 1366, 768, Fraction(30))}
        spec = cs.default_edit()
        spec["clips"] = [{"id": "v1", "file": "m1", "in": 10.0, "out": 15.0, "speed": 1.0},
                         {"id": "v2", "file": "m1", "in": 30.0, "out": 70.0, "speed": 8.0}]
        self.write(spec)
        self.write_plan(PLAN)
        p = mock.patch.object(clip_render, "load_media", lambda *a: self.media)
        p.start()
        self.addCleanup(p.stop)

    def write(self, spec):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(spec, f)

    def write_plan(self, text):
        with open(self.plan, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self):
        spec, warns = cs.sanitize_edit(json.loads(raw(self.path)))
        self.assertEqual(warns, [])
        return spec

    def test_cues_land_on_their_final_time_with_their_text(self):
        before = raw(self.path)
        res, seq, kept = cp.import_plan(self.video, self.plan)
        self.assertEqual((res.added, res.there, res.left_out), (["C01", "C02"], [], []))
        cues = self.read()["voice"]["cues"]
        self.assertEqual([c["text"] for c in cues], ['Halo "semua", ini é baris dua.', "Dipercepat."])
        self.assertEqual([c["id"] for c in cues], ["c1", "c2"])
        self.assertAlmostEqual(cs.cue_start(cues[0], seq), 1.0, delta=0.05)
        self.assertAlmostEqual(cs.cue_start(cues[1], seq), 7.0, delta=0.05)
        self.assertEqual(raw(kept), before)

    def test_again_keeps_edited_text_and_takes(self):
        cp.import_plan(self.video, self.plan)
        spec = self.read()
        take = {"id": "t1", "file": "c1-t1.flac", "duration": 1.5, "onset": 0.0, "speech_end": 1.4, "text_hash": "", "created": ""}
        spec["voice"]["cues"][0].update(text="Kata saya", takes=[take], take="t1")
        spec["voice"]["cues"].pop(1)
        self.write(spec)
        res, _, _ = cp.import_plan(self.video, self.plan)
        self.assertEqual((res.added, res.there), (["C02"], ["C01"]))
        first = self.read()["voice"]["cues"][0]
        self.assertEqual((first["text"], first["take"], len(first["takes"])), ("Kata saya", "t1", 1))
        self.assertEqual(sum("before-cues" in n for n in os.listdir(os.path.dirname(self.path))), 2)

    def test_a_place_that_is_gone_is_left_out(self):
        self.write_plan(PLAN.replace("`v2` @ 46.0", "`v9` @ 46.0").replace("`v1` @ 11.0", "`v1` @ 20.0"))
        before = raw(self.path)
        res, _, kept = cp.import_plan(self.video, self.plan)
        self.assertEqual((res.added, len(res.left_out), kept), ([], 2, ""))
        self.assertEqual(raw(self.path), before)

    def test_nothing_is_written_when_it_should_not_be(self):
        before = raw(self.path)
        cp.import_plan(self.video, self.plan, dry_run=True)
        self.assertEqual(raw(self.path), before)
        if sys.platform == "win32":
            window = Claim(self.video)
            with self.assertRaisesRegex(cp.PlanError, "Close it"):
                cp.import_plan(self.video, self.plan)
            window.release()
        spec = json.loads(before)
        spec["clips"].append({"id": "v3", "file": "nope", "in": 0, "out": 1})
        self.write(spec)
        with self.assertRaisesRegex(cp.PlanError, "cannot be used"):
            cp.import_plan(self.video, self.plan)
        self.write({"version": 1})
        with self.assertRaisesRegex(cp.PlanError, "another version"):
            cp.import_plan(self.video, self.plan)

    def test_a_cue_without_an_anchor_stops_it(self):
        with self.assertRaisesRegex(cp.PlanError, "C02"):
            cp.parse(PLAN.replace("jangkar `v2` @ 46.0 dtk", ""))


if __name__ == "__main__":
    unittest.main()
