"""Copy to start takes the voice along (memory `vfast-editor-clips.md`): pure, in the model, with a REAL recording (lavfi
"microphone"), for the cue tool, and in a REAL render in which the narration is heard at both places.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_copy_voice"""
import copy
import os
import sys
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipedit as ce, clipspec as cs, cueplan as cp, cuetool as ct, vo_record as vr, voiceover as vo  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from core.sequence import Media  # noqa: E402
from editor import model as em, recording as rc  # noqa: E402
from editor.workspace import went_to_start  # noqa: E402
from tests import test_clip_render as tcr, test_editor_voice as tev  # noqa: E402
from tests.test_clipedit import cue, edit, seq, with_cues  # noqa: E402
from tests.test_edit_render import RATE, ff, loud, onset, samples  # noqa: E402


def starts(spec):
    s = seq(spec)
    return {c["id"]: None if (t := cs.cue_start(c, s)) is None else round(t, 3) for c in spec["voice"]["cues"]}


class Pure(unittest.TestCase):
    def spec(self):
        """v1 0-10, v2 = 20-50 of the file at 3x (10 s), v3 0-10 of another file"""
        return with_cues(edit(("m1", 0, 10), ("m1", 20, 50, 3.0), ("m2", 0, 10)),
                         cue("c1", "v1", 4.0), cue("c2", "v2", 26.0), cue("c3", "v2", 44.0), cue("c4", "v3", 1.0))

    def test_one_sped_up_clip(self):
        spec = self.spec()
        before = copy.deepcopy(spec)
        res = ce.copy(spec, seq(spec), ["v2"])
        self.assertEqual((res.ids, res.voice, res.cues), (["v4"], ["c5", "c6"], 0))
        # the copy at 0, everything else 10 s later
        self.assertEqual(starts(res.spec), {"c1": 14.0, "c2": 22.0, "c3": 28.0, "c4": 31.0, "c5": 2.0, "c6": 8.0})
        self.assertEqual(spec, before)
        for new, old in (("c5", "c2"), ("c6", "c3")):
            a, b = (next(c for c in res.spec["voice"]["cues"] if c["id"] == i) for i in (new, old))
            self.assertEqual({k: v for k, v in a.items() if k not in ("id", "on")}, {k: v for k, v in b.items() if k not in ("id", "on")})
        self.assertEqual(cs.sanitize_edit(res.spec), (res.spec, []))

    def test_several_clips_and_a_second_time(self):
        spec = self.spec()
        one = ce.copy(spec, seq(spec), ["v3", "v1"])                       # in the order of the track
        self.assertEqual({k: v for k, v in starts(one.spec).items() if k in one.voice}, {"c5": 4.0, "c6": 11.0})
        two = ce.copy(one.spec, seq(one.spec), ["v2"])                     # goes behind the first ones
        self.assertEqual({k: v for k, v in starts(two.spec).items() if k in [*one.voice, *two.voice]}, {"c5": 4.0, "c6": 11.0, "c7": 22.0, "c8": 28.0})
        again = ce.copy(two.spec, seq(two.spec), [two.ids[0]])             # a copy of a copy
        self.assertEqual(len(again.voice), 2)
        self.assertEqual(len({c["id"] for c in again.spec["voice"]["cues"]}), 10)

    def test_only_what_is_heard_and_never_when_pasted(self):
        spec = with_cues(edit(("m1", 0, 10), ("m1", 20, 30)), cue("c1", "v1", 4.0), cue("c2", "v1", 12.0))     # c2: trimmed away
        self.assertEqual(ce.copy(spec, seq(spec), ["v1"]).voice, ["c3"])
        for t in (0.0, 5.0, 20.0):
            res = ce.copy(spec, seq(spec), ["v1"], t)
            self.assertEqual((res.voice, res.cues, len(res.spec["voice"]["cues"])), ([], 1, 2))

    def test_too_many_cues(self):
        spec = self.spec()
        with mock.patch.object(vo, "MAX_CUES", 5):
            res = ce.copy(spec, seq(spec), ["v2"])
        self.assertEqual((res.voice, res.cues, len(res.spec["voice"]["cues"])), (["c5"], 1, 5))
        self.assertEqual(went_to_start(res), "1 cue came along, 1 cue left out: there are too many.")

    def test_where_a_highlight_ends(self):
        spec = edit(("m1", 0, 10), ("m1", 12, 20), ("m1", 30, 40), ("m1", 50, 60))
        for ids in (["v1", "v2"], ["v4"]):                                 # the first two follow one another in the video too
            spec = ce.copy(spec, seq(spec), ids).spec
        s, row = seq(spec), spec["clips"]
        self.assertEqual([cs.highlight_end(spec, s, c["id"]) for c in row[:4]], [18.0, 18.0, 28.0, None])
        split = ce.split(spec, s, 5.0).spec                                # a split alone is not an end
        self.assertEqual(cs.highlight_end(split, seq(split), split["clips"][0]["id"]), 18.0)

    def test_words(self):
        def said(begun=0, **kw):
            return went_to_start(ce.Change({}, **kw), begun)
        self.assertEqual(said(), "")
        self.assertEqual(said(overlays=1), "1 overlay came along.")
        self.assertEqual(said(overlays=2, voice=["c1"]), "2 overlays and 1 cue came along.")
        self.assertEqual(said(1), "1 cue did not: it starts in an earlier clip.")
        self.assertEqual(said(2, voice=["c1"]), "1 cue came along, 2 cues did not: they start in an earlier clip.")


class InTheModel(tev.VoiceBase):
    def setUp(self):
        super().setUp()
        self.a = self.cue(22, "satu dua tiga")
        self.take(self.a, 4.0)
        self.b = self.cue(27, "belum direkam")                             # no take
        for t in (20, 30):
            self.m.split(t)
        self.m.select("clips", "v2")                                       # 20-30

    def kinds(self, cid):
        return [w.kind for w in self.m.warnings if w.id == cid]

    def test_with_and_without_a_take_undo_redo_reopen(self):
        m, before = self.m, copy.deepcopy(self.m.spec)
        res = m.copy_to_start()
        self.assertEqual((res.voice, m.selected_clips), (["c3", "c4"], ["v2"]))
        self.assertEqual([m.cue_state(i) for i in ("c1", "c2", "c3", "c4")], ["ok", "none", "ok", "none"])
        self.assertEqual([round(m.span("voice", i)[0], 2) for i in ("c3", "c4", "c1", "c2")], [2, 7, 32, 37])
        self.assertEqual(m.row("voice", "c3")["takes"][0]["file"], "c1-t1.flac")         # the same sound file
        after = copy.deepcopy(m.spec)
        m.undo()                                                            # clip and cues in one step
        self.assertEqual({k: m.spec[k] for k in cs.EDITABLE if k != "clips"}, {k: before[k] for k in cs.EDITABLE if k != "clips"})
        self.assertEqual([c["id"] for c in m.spec["clips"]], [c["id"] for c in before["clips"]])
        m.redo()
        self.assertEqual(m.spec["voice"], after["voice"])
        m.save_now()
        new = em.EditModel(lambda ms, fn: None, lambda job: None)
        new.open({"m1": Media(self.video, self.TOTAL, 640, 360, Fraction(30), "h264", True)})
        self.assertEqual((new.spec["voice"], new.spec["clips"], new.notices), (after["voice"], after["clips"], []))

    def test_the_two_are_independent_and_no_file_goes(self):
        m, folder = self.m, vo.rec_dir(self.m.home)
        m.copy_to_start()
        m.update_row("voice", "c3", text="lain")
        self.assertEqual(m.row("voice", "c1")["text"], "satu dua tiga")
        m.drop_take("c3", "t1")
        self.assertEqual((m.cue_state("c3"), m.cue_state("c1"), os.listdir(folder)), ("none", "ok", ["c1-t1.flac"]))
        m.undo()
        m.delete("voice", "c1")
        self.assertEqual((m.cue_state("c3"), os.listdir(folder)), ("ok", ["c1-t1.flac"]))
        m.undo()
        m.set_span("voice", "c3", 4.0)
        self.assertAlmostEqual(m.span("voice", "c1")[0], 32, places=2)

    def test_longer_than_the_highlight(self):
        m = self.m
        m.delete("voice", self.b)
        m.trim("v2", "out", 24.0)                                           # 4 s, the voice needs 6
        self.assertEqual(self.kinds("c1"), [])                             # in the video itself that is nothing special
        res = m.copy_to_start()
        w, = [w for w in m.warnings if w.id == res.voice[0]]
        self.assertEqual((w.kind, w.message), ("cue_over", "Cue 1 goes on for 2.0 s after its highlight, over the next clip."))
        self.assertEqual(self.kinds("c1"), [])
        m.select("clips", "v1")
        m.copy_to_start()                                                   # another highlight behind it: over that one
        self.assertEqual(self.kinds(res.voice[0]), ["cue_over"])
        m.trim(res.ids[0], "out", 30.0)
        self.assertEqual(self.kinds(res.voice[0]), [])

    def test_a_highlight_out_of_the_middle_of_a_sentence(self):
        m = self.m
        self.assertEqual(m.speech_into(["v2"]), 0)
        m.split(24)                                                         # c1 speaks from 22 to 26
        later = m.seq.at(24.5)[0].id
        self.assertEqual((m.speech_into([later]), m.speech_into(["v2", later])), (1, 0))
        m.select("clips", later)
        res = m.copy_to_start()
        self.assertEqual([m.row("voice", i)["text"] for i in res.voice], ["belum direkam"])

    def test_what_claude_gets(self):
        """core/cuetool.py and core/cueplan.py: both cues are there, each by its own id; a plan stays where it was."""
        m = self.m
        m.copy_to_start()
        rows = ct.facts(self.video, m.spec, m.seq)
        self.assertEqual([(f["id"], f["start"] and round(f["start"], 1), f["recorded"]) for f in rows],
                         [("c3", 2.0, True), ("c4", 7.0, False), ("c1", 32.0, True), ("c2", 37.0, False)])
        self.assertEqual([f["n"] for f in rows], [1, 2, 3, 4])
        self.assertEqual({i: w["text"] for i, w in ct.texts(rows).items()},
                         {"c3": "satu dua tiga", "c4": "belum direkam", "c1": "satu dua tiga", "c2": "belum direkam"})
        plan = [cp.PlanCue("C01", "v2", 22.0, "satu dua tiga"), cp.PlanCue("C02", "v2", 29.0, "baru")]
        res = cp.add_cues(m.spec, m.seq, plan)
        self.assertEqual((res.there, res.added, res.left_out), (["C01"], ["C02"], []))
        self.assertEqual(res.spec["voice"]["cues"][-1]["on"], "v2")         # on the original, not on the copy


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class NewTake(tev.Recording):
    """Records for real (only what is below runs, see load_tests)."""

    def test_a_new_take_in_one_leaves_the_other(self):
        def record(cid):
            self.assertEqual(self.rec.start(cid, "USB", 0.0), "")
            self.until(lambda: self.rec.state == "rec" and self.rec.seconds > 1.0)
            self.rec.stop()
            self.until(lambda: not self.rec.busy)
        m = self.m
        record(self.a)
        m.select("clips", "v1")
        copied, = m.copy_to_start().voice
        with open(vr.take_path(m.home, "c1-t1.flac"), "rb") as f:
            first = f.read()
        record(copied)
        self.assertEqual(self.files(), ["c1-t1.flac", f"{copied}-t2.flac"])
        self.assertEqual(([t["file"] for t in m.row("voice", copied)["takes"]], m.row("voice", copied)["take"]),
                         (["c1-t1.flac", f"{copied}-t2.flac"], "t2"))
        self.assertEqual([t["file"] for t in m.row("voice", self.a)["takes"]], ["c1-t1.flac"])
        record(self.a)
        self.assertEqual(self.files(), ["c1-t1.flac", "c1-t2.flac", f"{copied}-t2.flac"])
        with open(vr.take_path(m.home, "c1-t1.flac"), "rb") as f:
            self.assertEqual(f.read(), first)


class Rendered(tcr.Base):
    SECONDS = 30

    def test_heard_at_both_places(self):
        """A highlight at 1x with 2 s of narration and one at 3x with 1.5 s, copied one after the other."""
        spec = self.edit(("m1", 0, 8), ("m1", 10, 16), ("m1", 16, 28, 3))
        spec = self.add_cue(spec, 9.5, 2)                                   # in v2, 1.5 s after its start
        spec = self.add_cue(spec, 15.0, 1.5, 2500)                          # in v3, 1 s after its start
        plain = self.render(spec)
        self.assertEqual(plain.encoded, 3)
        for i in ("v2", "v3"):
            res = ce.copy(spec, self.seq(spec), [i])
            spec = res.spec
        s = self.seq(spec)
        self.assertEqual([p.n for p in s.items], [180, 120, 240, 180, 120])
        want = {1500: (1.5, 19.5, 2), 2500: (7.0, 25.0, 1.5)}               # both places, seconds
        got = sorted(round(cs.cue_start(c, s), 2) for c in spec["voice"]["cues"])
        self.assertEqual(got, [1.5, 7.0, 19.5, 25.0])
        res = self.render(spec)
        self.assertEqual((res.encoded, res.reused, res.skipped), (0, 5, ()))              # nothing is encoded for it
        for freq, (a, b, sec) in want.items():
            band = self.path(f"{freq}.wav")
            ff("-i", res.output, "-vn", "-af", ",".join([f"bandpass=f={freq}:width_type=q:w=6"] * 3), "-ar", str(RATE), "-ac", "1", band)
            x = samples(band)
            for t in (a, b):
                self.assertAlmostEqual(onset(x, t - 0.8, t + 0.8), t, delta=0.03)
                self.assertGreater(loud(x, t + 0.1, t + sec - 0.1, 1500), 0.95)
                self.assertLess(loud(x, t + sec + 0.1, t + sec + 0.6, 1500), 0.05)
        low = self.path("low.wav")
        ff("-i", res.output, "-vn", "-af", ",".join(["lowpass=f=700"] * 3), "-ar", str(RATE), "-ac", "1", low)
        x = samples(low)
        for t in (1.5, 19.5):                                               # the original is silent under both
            self.assertLess(loud(x, t + 0.05, t + 1.95), 0.02)
            self.assertGreater(loud(x, t - 0.5, t - 0.05), 0.95)


def load_tests(loader, tests, pattern):
    out = unittest.TestSuite(loader.loadTestsFromTestCase(c) for c in (Pure, InTheModel, Rendered))
    out.addTest(NewTake("test_a_new_take_in_one_leaves_the_other"))
    return out


if __name__ == "__main__":
    unittest.main()
