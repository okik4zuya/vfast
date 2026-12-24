"""The edit's file is changed by another program (Claude) while the video is open: merging, the model, the claim, core/cuetool.py.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_outside"""
import copy
import json
import os
import subprocess
import sys
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render, clipspec as cs, cueplan as cp, cuetool as ct, editmerge as mg  # noqa: E402
from core.clip_render import load_media  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from core.sequence import Media  # noqa: E402
from core.sidecar import write_sidecar  # noqa: E402
from editor.claim import Claim, follows  # noqa: E402
from tests import test_editor_model as tm  # noqa: E402

TAKE = {"id": "t1", "file": "c1-t1.flac", "duration": 1.5, "onset": 0.0, "speech_end": 1.4, "text_hash": "", "created": ""}


def cue(i, text="", at=1.0, on="v1", **kw):
    return {"id": i, "text": text, "origin": "manual", "edited": True, "clip": None, "takes": [], "take": "", "on": on, "at": at, **kw}


def edit(*cues, **kw):
    spec = cs.default_edit()
    spec["clips"] = [{"id": "v1", "file": "m1", "in": 0.0, "out": 40.0, "speed": 1.0}, {"id": "v2", "file": "m1", "in": 50.0, "out": 90.0, "speed": 2.0}]
    spec["voice"]["cues"] = list(cues)
    spec.update(kw)
    clean, warns = cs.sanitize_edit(spec)
    assert not warns, warns
    return clean


class Merge(unittest.TestCase):
    def merge(self, base, mine, theirs):
        self.res = mg.merge(base, mine, theirs)
        return {c["id"]: c for c in self.res.spec["voice"]["cues"]}

    def test_each_side_keeps_what_only_it_changed(self):
        base = edit(cue("c1", "a"), cue("c2", "b"), cue("c3", "c"))
        mine = edit(cue("c1", "mine"), cue("c2", "b", takes=[TAKE], take="t1"), cue("c3", "c", at=7.0))
        theirs = edit(cue("c1", "a"), cue("c2", "theirs"), cue("c3", "theirs"))
        out = self.merge(base, mine, theirs)
        self.assertEqual([out[i]["text"] for i in ("c1", "c2", "c3")], ["mine", "theirs", "theirs"])
        self.assertEqual((out["c2"]["take"], out["c3"]["at"]), ("t1", 7.0))
        self.assertEqual((self.res.cues, self.res.kept, self.res.other), (["c2", "c3"], [], False))

    def test_both_changed_the_editor_wins(self):
        out = self.merge(edit(cue("c1", "a")), edit(cue("c1", "mine")), edit(cue("c1", "theirs")))
        self.assertEqual((out["c1"]["text"], self.res.kept, self.res.cues), ("mine", ["c1"], []))
        out = self.merge(edit(cue("c1", "a")), edit(cue("c1", "same")), edit(cue("c1", "same")))
        self.assertEqual((out["c1"]["text"], self.res.kept), ("same", []))

    def test_new_and_deleted(self):
        base = edit(cue("c1"), cue("c2"), cue("c3"))
        mine = edit(cue("c1"), cue("c2", "written"), cue("c4", "mine"))            # c3 deleted
        theirs = edit(cue("c3"), cue("c4", "theirs"))                              # c1, c2 deleted
        out = self.merge(base, mine, theirs)
        self.assertEqual({i: c["text"] for i, c in out.items()}, {"c2": "written", "c4": "mine", "c5": "theirs"})
        self.assertEqual(self.res.kept, ["c2"])

    def test_clips_from_one_side_and_a_cue_on_a_clip_that_is_gone(self):
        base, mine = edit(cue("c1", "a", at=60.0, on="v2")), edit(cue("c1", "mine", at=60.0, on="v2"), original="keep")
        theirs = copy.deepcopy(base)
        theirs["clips"].pop()
        theirs["voice"]["cues"][0].update(on=None, file="m1", lost=45.0)
        out = self.merge(base, mine, theirs)
        self.assertEqual((len(self.res.spec["clips"]), out["c1"]["on"], out["c1"]["text"], self.res.spec["original"]), (1, None, "mine", "keep"))
        self.assertTrue(self.res.other)
        self.assertEqual(cs.sanitize_edit(self.res.spec)[1], [])
        moved = copy.deepcopy(base)
        moved["voice"]["cues"][0]["at"] = 61.0                                     # here: moved on the clip that they deleted
        out = self.merge(base, moved, theirs)
        self.assertEqual((out["c1"]["on"], cs.sanitize_edit(self.res.spec)[1]), (None, []))

    def test_nothing_outside_changes_nothing(self):
        base, mine = edit(cue("c1", "a")), edit(cue("c1", "mine"), fast_audio="keep")
        self.merge(base, mine, base)
        self.assertEqual({k: mine[k] for k in cs.EDITABLE}, self.res.spec)


class Open(tm.Model):
    """Only what is below runs, not the tests of Model (load_tests)."""

    def setUp(self):
        super().setUp()
        self.path, self.told = os.path.join(self.dir, "a.edit.json"), []
        self.m.on_outside = self.told.append
        self.a, self.b = self.m.add("voice", 10), self.m.add("voice", 30)
        self.m.update_row("voice", self.a, text="satu")
        self.m.save_now()

    def write(self, change, spec=None):
        spec = spec or self.file()
        change({c["id"]: c for c in spec["voice"]["cues"]}, spec)
        write_sidecar(self.video, spec, cs.EDIT)

    def text(self, i):
        return self.m.row("voice", i)["text"]

    def saved(self, i):
        return next(c["text"] for c in self.file()["voice"]["cues"] if c["id"] == i)

    def test_own_saving_is_not_from_outside(self):
        self.assertFalse(self.m.outside)
        self.assertFalse(self.m.take_outside())
        self.assertEqual(self.told, [])

    def test_a_new_text_comes_in_as_one_step_of_undo(self):
        self.write(lambda c, s: c[self.b].update(text="dari Claude"))
        self.assertTrue(self.m.outside)
        self.assertTrue(self.m.take_outside())
        self.assertEqual((self.text(self.b), self.text(self.a), self.told[0].cues), ("dari Claude", "satu", [self.b]))
        self.m.undo()
        self.assertEqual(self.text(self.b), "")
        self.m.redo()
        self.m.save_now()
        self.assertEqual((self.saved(self.b), self.m.outside), ("dari Claude", False))

    def test_saving_does_not_write_over_it(self):
        for save in (self.m.save_now, self.m.close, lambda: self.jobs[max(self.jobs)]()):
            with self.subTest(save=save):
                self.m = self.new()
                self.jobs.clear()
                self.write(lambda c, s: (c[self.b].update(text="luar"), c[self.a].update(text="satu")))
                self.m = self.new()
                self.write(lambda c, s: c[self.b].update(text="lebih baru"))
                self.m.update_row("voice", self.a, text="saya")
                save = save if save.__name__ == "<lambda>" else getattr(self.m, save.__name__)
                save()
                for _ in range(2):                               # what came of it is saved half a second later
                    if self.jobs:
                        self.jobs.pop(max(self.jobs))()
                self.assertEqual((self.saved(self.a), self.saved(self.b)), ("saya", "lebih baru"))

    def test_both_changed_the_same_cue(self):
        self.write(lambda c, s: c[self.a].update(text="Claude"))
        self.m.update_row("voice", self.a, text="saya")
        self.m.save_now()
        self.assertEqual((self.text(self.a), self.saved(self.a), self.told[0].kept), ("saya", "saya", [self.a]))

    def test_a_file_that_cannot_be_read(self):
        with open(self.path, "w") as f:
            f.write('{"version": 2, "voi')
        self.assertFalse(self.m.take_outside())
        self.assertEqual(self.told, [])                          # perhaps it is still being written
        self.assertFalse(self.m.take_outside())
        self.assertEqual((self.told, self.m.outside, self.text(self.a)), ([None], False, "satu"))
        self.assertTrue(os.path.exists(self.path + ".bak"))
        self.m.update_row("voice", self.a, text="dua")
        self.m.save_now()
        self.assertEqual(self.saved(self.a), "dua")

    def test_a_file_with_an_unusable_part_is_not_half_taken(self):
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        raw["voice"]["cues"] = [raw["voice"]["cues"][0], 5]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.m.take_outside(now=True)
        self.assertEqual((self.told, len(self.m.rows("voice"))), ([None], 2))

    def test_a_deleted_file_changes_nothing(self):
        os.remove(self.path)
        self.assertEqual((self.m.outside, self.m.take_outside(), self.text(self.a)), (False, False, "satu"))

    def test_two_windows_come_to_rest(self):
        other = self.new()
        self.m.update_row("voice", self.a, text="jendela satu")
        self.m.save_now()
        other.update_row("voice", self.b, text="jendela dua")
        other.save_now()
        for _ in range(3):
            for m in (self.m, other):
                m.take_outside()
                m.save_now()
        self.assertEqual([(m.row("voice", self.a)["text"], m.row("voice", self.b)["text"], m.outside) for m in (self.m, other)],
                         [("jendela satu", "jendela dua", False)] * 2)


@unittest.skipUnless(sys.platform == "win32", "named objects of Windows")
class Claims(tm.InFolder):
    def test_who_follows(self):
        self.assertIsNone(follows(self.video))
        old = Claim(self.video)
        self.assertIs(follows(self.video), False)
        old.release()
        new = Claim(self.video.upper(), following=True)
        self.assertIs(follows(self.video), True)
        new.release()
        self.assertIsNone(follows(self.video))


class Tool(tm.InFolder):
    def setUp(self):
        super().setUp()
        self.media = {"m1": Media(self.video, 100.0, 640, 360, Fraction(30))}
        p = mock.patch.object(clip_render, "load_media", lambda *a: self.media)
        p.start()
        self.addCleanup(p.stop)
        write_sidecar(self.video, edit(cue("c2", "kedua " * 40, 60.0, "v2"), cue("c1", "pertama", 5.0, takes=[TAKE], take="t1"), cue("c3", "", 80.0, "v2")), cs.EDIT)

    def now(self):
        with open(os.path.join(self.dir, "a.edit.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_cues_in_the_order_of_the_video(self):
        rows = ct.facts(self.video, *ct.read(self.video))
        self.assertEqual([(r["id"], r["n"], r["start"], r["over"], r["recorded"]) for r in rows],
                         [("c1", 1, 5.0, False, True), ("c2", 2, 45.0, True, False), ("c3", 3, 55.0, False, False)])

    def test_set_changes_only_texts_and_keeps_the_old_edit(self):
        was = self.now()
        work = ct.texts(ct.facts(self.video, *ct.read(self.video)))
        work["c1"]["text"], work["c3"]["was"], work["c3"]["text"] = "baru é", "diketik orang", "x"
        work["c9"] = {"was": "", "text": "y"}
        done, left, _ = ct.set_texts(self.video, work, dry_run=True)
        self.assertEqual((done, len(left), self.now()), (["c1"], 2, was))
        done, left, kept = ct.set_texts(self.video, work)
        now = self.now()
        with open(kept, encoding="utf-8") as f:
            self.assertEqual(json.load(f), was)
        next(c for c in was["voice"]["cues"] if c["id"] == "c1")["text"] = "baru é"
        self.assertEqual(now, was)

    def test_an_open_editor(self):
        work = {"c1": {"was": "pertama", "text": "baru"}}
        if sys.platform == "win32":
            old = Claim(self.video)
            with self.assertRaisesRegex(cp.PlanError, "older vfast Editor"):
                ct.set_texts(self.video, work)
            old.release()
            new = Claim(self.video, following=True)
            self.addCleanup(new.release)
        self.assertEqual(ct.set_texts(self.video, work)[0], ["c1"])

    def test_the_editor_saved_between_reading_and_writing(self):
        with self.assertRaisesRegex(cp.PlanError, "just now"):
            with cp.edit_of(self.video) as (spec, _, save):
                write_sidecar(self.video, edit(cue("c1", "diketik")), cs.EDIT)
                save(spec)
        self.assertEqual([c["text"] for c in self.now()["voice"]["cues"]], ["diketik"])
        self.assertFalse(any("before-cues" in n for n in os.listdir(self.dir)))

    def test_anchor_and_check(self):
        spec, seq = ct.read(self.video)
        self.assertEqual([ct.anchor(seq, t) for t in (5, 45)], ["`v1` @ 5.0", "`v2` @ 60.0"])
        with self.assertRaises(cp.PlanError):
            ct.anchor(seq, 61)
        plan = [cp.PlanCue("C07", "v1", 20.0, "Pas."), cp.PlanCue("C08", "v1", 24.0, "panjang " * 90), cp.PlanCue("C08", "v9", 1.0, "x")]
        problems, lines = ct.check(self.video, spec, seq, plan)
        text = "\n".join(problems)
        for part in ("C08 is there twice", "C08: clip v9", "C08 is too long", "Cue 5 has no text"):
            self.assertIn(part, text)
        self.assertNotIn("C07", text)
        self.assertEqual(len(lines), 5)
        self.assertEqual(ct.seconds("1:02.5"), 62.5)


class Look(tm.InFolder):
    def test_pictures_of_the_finished_video_only_where_it_changes(self):
        """Red until 4 s, green until 8, blue: v1 = 1..5 s, v2 = 6..12 at 2x."""
        src = ";".join(f"color={c}:s=320x180:r=10:d=4[{c}]" for c in ("red", "green", "blue")) + ";[red][green][blue]concat=n=3"
        subprocess.run([ffmpeg_path(), "-y", "-v", "error", "-f", "lavfi", "-i", src, "-pix_fmt", "yuv420p", self.video], check=True,
                       creationflags=tm.NOWIN)
        spec = cs.default_edit()
        spec["clips"] = [{"id": "v1", "file": "m1", "in": 1.0, "out": 5.0, "speed": 1.0}, {"id": "v2", "file": "m1", "in": 6.0, "out": 12.0, "speed": 2.0}]
        seq = cs.sequence_of(spec, load_media(self.video, spec))
        got = [(round(t, 2), max(range(3), key=pic.getpixel((50, 50)).__getitem__)) for t, pic in ct.pictures(seq, 0, seq.length, 0.5, 320)]
        want = [(k * 0.5, 0 if k < 6 else 1 if k < 10 else 2) for k in range(14)]            # green at 3 s; blue at 4 + (8 - 6) / 2 = 5 s
        self.assertEqual(got, want)
        out = os.path.join(self.dir, "p")
        self.assertEqual([os.path.basename(p) for p in ct.look(seq, out, 0.5)], ["001_00m00s.png"])
        self.assertEqual([os.path.basename(p) for p in ct.look(seq, out, 0.5, cols=1)], ["001_00m00s.png", "002_00m03s.png", "003_00m05s.png"])


def load_tests(loader, tests, pattern):
    """`Open` borrows the set-up of Model, not its tests."""
    suite = unittest.TestSuite()
    for cls in (Merge, Claims, Tool, Look):
        suite.addTests(loader.loadTestsFromTestCase(cls))
    suite.addTests(Open(n) for n in vars(Open) if n.startswith("test_"))
    return suite


if __name__ == "__main__":
    unittest.main()
