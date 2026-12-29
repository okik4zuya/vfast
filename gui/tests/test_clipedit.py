"""The edit made of clips without ffmpeg: core/sequence.py, clipspec.py, clipedit.py. The check behind most tests is `shown`:
which frame of which file, under which overlays, stands at every frame of the finished video."""
import json
import os
import random
import sys
import tempfile
import unittest
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clipedit as ce, clipspec as cs, editspec as v1, sidecar, voiceover as vo  # noqa: E402
from core.media import format_duration as fd  # noqa: E402
from core.sequence import SLACK, Clip, Media, Sequence, edl, silence_needed  # noqa: E402

A = Media("C:/v/a.mp4", 60.0, 320, 180, Fraction(30), has_audio=True, first=0.023)
B = Media("C:/v/b.mp4", 20.0, 640, 480, Fraction(25), has_audio=True)
Q = Media("C:/v/q.mp4", 20.0, 320, 180, Fraction(60), has_audio=False)
MEDIA = {"m1": A, "m2": B, "m3": Q}
BLUR = {"type": "blur", "x": 1, "y": 1, "w": 50, "h": 50}


def edit(*clips, **kw):
    """clips: (file, in, out[, speed])"""
    rows = [{"id": f"v{k}", "file": c[0], "in": c[1], "out": c[2], "speed": c[3] if len(c) > 3 else 1.0} for k, c in enumerate(clips, 1)]
    files = [cs.main_file()] + [{"id": f, "path": os.path.basename(MEDIA[f].path), "source": None}
                                for f in sorted({c[0] for c in clips} - {"m1"})]
    return dict(cs.default_edit(), clips=rows or None, files=files, **kw)


def seq(spec, media=None):
    return cs.sequence_of(spec, media or MEDIA)


def frame(m, t):
    return int((t - m.first) * float(m.fps) + SLACK + 1000) - 1000


def shown(spec, media=None):
    media = media or MEDIA
    s = seq(spec, media)
    out = []
    for p in s.items:
        m = media[p.clip.file]
        marks = cs.clip_overlays(spec, s, p.clip.id)
        for j in range(p.n):
            on = tuple(sorted(json.dumps(look, sort_keys=True) for look, a, b in marks if a <= j < b))
            out.append((p.clip.file, frame(m, p.clip.start + j * p.clip.speed / 30), on))
    return out


def cue(cid, on, at, seconds=None):
    c = {k: v for k, v in vo.new_cue(cid, "", "satu dua tiga").items() if k not in ("start", "end", "anchor")}
    if seconds:
        c["takes"], c["take"] = [{"id": "t1", "file": f"{cid}-t1.flac", "duration": seconds, "onset": 0.0, "speech_end": seconds,
                                  "text_hash": "", "created": ""}], "t1"
    return {**c, "on": on, "at": at}


def with_cues(spec, *cues):
    spec["voice"] = dict(v1.default_voice(), cues=list(cues))
    return spec


class Clocks(unittest.TestCase):
    def test_lengths_are_whole_frames(self):
        s = seq(edit(("m1", 0.0, A.end), ("m2", 4, 6), ("m1", A.snap(10), A.snap(19), 3.0), ("m2", 4, 4.04)))
        self.assertEqual([p.n for p in s.items], [1800, 60, 90, 1])          # 0.04 s at 25 fps: one frame of the file
        self.assertEqual(s.borders, [0, 1800, 1860, 1950, 1951])
        self.assertAlmostEqual(s.length, 1951 / 30)

    def test_there_and_back(self):
        rnd = random.Random(1)
        spec = edit(*[("m1", A.snap(t := rnd.uniform(0, 50)), A.snap(t + rnd.uniform(0.2, 8)), rnd.choice((1.0, 1.0, 3.0, 1.25))) for _ in range(150)])
        s = seq(spec)
        for _ in range(2000):
            t = rnd.uniform(0, s.length - 0.001)
            clip, at = s.at(t)
            self.assertAlmostEqual(s.final(clip.id, at), t, delta=1 / 30 + 1e-6)
            self.assertAlmostEqual(s.from_player(s.to_player(t)), t, delta=1 / 30 + 1e-6)
        for p in s.items:                                   # a border belongs to the clip that starts there
            self.assertEqual(s.at(s.seconds(p)[0])[0].id, p.clip.id)
            self.assertAlmostEqual(s.to_player(s.seconds(p)[0]), p.player, places=6)

    def test_a_moment_twice_and_trimmed_away(self):
        s = seq(edit(("m1", 10, 20), ("m1", 10, 20)))
        self.assertAlmostEqual(s.final("v1", 12), 2)
        self.assertAlmostEqual(s.final("v2", 12), 12)
        self.assertEqual((s.final("v1", 9), s.final("v1", 20), s.final("v9", 12)), (None, None, None))
        self.assertIsNone(Sequence([], 30).at(0))

    def test_a_player_starts_a_quarter_frame_early(self):
        s = seq(edit(("m1", 0.0, 5), ("m1", A.snap(10), 20), ("m2", 4.01, 6)))
        self.assertEqual(s.start_of(s["v1"]), 0.0)
        self.assertAlmostEqual(s.start_of(s["v2"]), A.snap(10) - 0.25 / 30, places=5)
        self.assertAlmostEqual(s.start_of(s["v3"]), 4 - 0.25 / 25, places=5)           # 4.01 shows the frame of 4.00
        self.assertAlmostEqual(s.player_seek(2.0), 2.0 - 0.25 / 30)
        self.assertEqual(s.player_seek(s.seconds(s["v2"])[0]), s["v2"].player)          # never into the clip before

    def test_edl(self):
        media = {"m1": Media("C:/v/a, b;c'é.mp4", 60, has_audio=True, begin=1.5), "m3": Q}
        s = Sequence([Clip("v1", "m1", 2, 4), Clip("v2", "m3", 0, 1)], 30, media)
        self.assertEqual(silence_needed(s), 2.0)
        with self.assertRaises(ValueError):
            edl(s)
        text, track = edl(s, "C:/s.flac")
        self.assertEqual(track, 2)
        a, b = "%18%C:/v/a, b;c'é.mp4,3.491667,2.000000", "0.000000,1.000000"        # é is two bytes
        self.assertEqual(text, f"edl://{a};%10%C:/v/q.mp4,{b};!new_stream;{a};%9%C:/s.flac,{b}")
        self.assertEqual(edl(Sequence([Clip("v2", "m3", 0, 1)], 30, media))[1], 1)    # all silent: no list of silence


class Editing(unittest.TestCase):
    def full(self):
        spec = edit(("m1", A.snap(5), A.snap(15)), ("m2", 4, 9), ("m1", A.snap(30), A.snap(42), 3.0))
        spec["overlay"] = [{"id": "o1", **BLUR, "parts": [{"clip": "v1", "from": 8.0, "to": 40.0}, {"clip": "v2", "from": 0.0, "to": 5.0}]},
                           {"id": "o2", "type": "text", "text": "x", "x": 1, "y": 1, "parts": [{"clip": "v3", "from": 33.0, "to": 36.0}]}]
        return with_cues(spec, cue("c1", "v1", 9.0), cue("c2", "v3", 36.0))

    def test_split_changes_nothing_that_is_seen_or_heard(self):
        spec, rnd = self.full(), random.Random(5)
        want, starts = shown(spec), [cs.cue_start(c, seq(spec)) for c in spec["voice"]["cues"]]
        for _ in range(120):
            spec = ce.split(spec, seq(spec), rnd.uniform(0, seq(spec).length)).spec
        self.assertGreater(len(spec["clips"]), 90)
        self.assertEqual(shown(spec), want)
        for c, t in zip(spec["voice"]["cues"], starts):
            self.assertAlmostEqual(cs.cue_start(c, seq(spec)), t, places=4)

    def test_split_at_a_border_does_nothing(self):
        spec = self.full()
        for t in (0.0, 10.0, seq(spec).length, 99.0):
            self.assertFalse(ce.split(spec, seq(spec), t).changed)

    def test_the_old_spec_is_untouched(self):
        spec = self.full()
        before = json.dumps(spec)
        s = seq(spec)
        ce.split(spec, s, 5), ce.delete(spec, s, ["v1"]), ce.copy(spec, s, ["v1"]), ce.move(spec, s, ["v1"], 3)
        ce.trim(spec, s, "v1", "in", 7), ce.set_overlay_span(spec, s, "o1", 1, 2), ce.place_cue(spec, s, "c1", 1)
        self.assertEqual(json.dumps(spec), before)

    def test_blur_follows_split_move_copy(self):
        spec = self.full()
        blurred = {x[:2] for x in shown(spec) if any("blur" in m for m in x[2])}
        spec = ce.split(spec, seq(spec), 6.0).spec                     # inside the blur
        spec = ce.move(spec, seq(spec), ["v4"], 0).spec
        spec = ce.copy(spec, seq(spec), ["v4", "v2"], 7.5).spec
        frames = shown(spec)
        self.assertEqual(len(frames), 840)
        for f, n, marks in frames:
            self.assertEqual((f, n) in blurred, any("blur" in m for m in marks), (f, n))

    def test_pulling_an_edge_out_never_uncovers(self):
        spec = self.full()
        spec = ce.split(spec, seq(spec), 6.0).spec
        spec = ce.delete(spec, seq(spec), ["v4"]).spec
        spec = ce.trim(spec, seq(spec), "v1", "out", 14.0).spec
        self.assertTrue(all(marks for f, n, marks in shown(spec) if f == "m1" and 8.1 < n / 30 < 14))

    def test_delete(self):
        spec = self.full()
        res = ce.delete(spec, seq(spec), ["v3"])
        self.assertEqual((res.cues, res.overlays), (1, 1))
        lost = res.spec["voice"]["cues"][1]
        self.assertEqual((lost["on"], lost["file"], lost["at"]), (None, "m1", 36.0))
        self.assertAlmostEqual(lost["lost"], 15 + 6 / 3, delta=0.02)
        s = seq(res.spec)
        self.assertEqual([w.kind for w in cs.warnings_of(res.spec, s, "x")], ["cue_lost"])
        self.assertEqual(vo.mix_plan(cs.voice_out(res.spec, s), "x", s.length).placements, [])
        back = ce.place_cue(res.spec, s, "c2", 3.0).spec
        self.assertAlmostEqual(cs.cue_start(back["voice"]["cues"][1], s), 3.0, places=4)
        self.assertNotIn("lost", back["voice"]["cues"][1])
        self.assertEqual([f["id"] for f in ce.delete(spec, seq(spec), ["v2"]).spec["files"]], ["m1"])
        empty = ce.delete(spec, seq(spec), ["v1", "v2", "v3"]).spec
        self.assertEqual((empty["clips"], empty["overlay"], shown(empty)), ([], [], []))
        self.assertIn("all_removed", [w.kind for w in cs.warnings_of(empty, seq(empty), "x")])

    def test_trim_hides_and_brings_back(self):
        spec = self.full()
        want = shown(spec)
        short = ce.trim(spec, seq(spec), "v1", "in", 12.3).spec
        s = seq(short)
        self.assertEqual(cs.cue_problem(short["voice"]["cues"][0], s), "its place is trimmed away")
        self.assertIn("cue_hidden", [w.kind for w in cs.warnings_of(short, s, "x")])
        self.assertEqual(shown(short)[0][:2], ("m1", 368))                     # 12.3 s: the frame stamped 12.2897
        self.assertEqual(shown(ce.trim(short, s, "v1", "in", 5.0).spec), want)
        self.assertEqual(ce.trim(spec, seq(spec), "v2", "out", 500).spec["clips"][1]["out"], 20.0)
        self.assertEqual(ce.trim(spec, seq(spec), "v1", "in", -3).spec["clips"][0]["in"], 0.0)
        least = ce.trim(spec, seq(spec), "v2", "in", 500).spec
        self.assertGreaterEqual(seq(least)["v2"].n, 2)

    def test_move(self):
        spec = edit(*[("m1", k, k + 1) for k in range(5)])
        order = lambda ids, k: [c["id"] for c in ce.move(spec, seq(spec), ids, k).spec["clips"]]     # noqa: E731
        self.assertEqual(order(["v4", "v2"], 0), ["v2", "v4", "v1", "v3", "v5"])
        self.assertEqual(order(["v1"], 5), ["v2", "v3", "v4", "v5", "v1"])
        self.assertEqual(order(["v2", "v4"], 3), ["v1", "v3", "v2", "v4", "v5"])
        self.assertFalse(ce.move(spec, seq(spec), ["v2"], 2).changed)

    def test_copy_to_start_goes_after_earlier_ones(self):
        spec = self.full()
        one = ce.copy(spec, seq(spec), ["v3"])
        self.assertEqual((one.cues, one.overlays, one.voice), (0, 1, ["c3"]))           # cues come along (since 2026-12-29)
        two = ce.copy(one.spec, seq(one.spec), ["v1"]).spec
        self.assertEqual([(c["file"], c["in"]) for c in two["clips"]],
                         [(c["file"], c["in"]) for c in (spec["clips"][2], spec["clips"][0], *spec["clips"])])
        # independent: the copy's blur is another overlay
        copied = next(fx for fx in two["overlay"] if fx["type"] == "blur" and fx["parts"][0]["clip"] == two["clips"][1]["id"])
        self.assertNotIn(copied["id"], ("o1", "o2"))
        self.assertEqual([(c["id"], c["on"]) for c in two["voice"]["cues"]], [("c1", "v1"), ("c2", "v3"), ("c3", "v4"), ("c4", "v5")])

    def test_copy_into_the_middle_of_itself(self):
        spec = self.full()
        res = ce.copy(spec, seq(spec), ["v1"], 4.0)
        want, part = shown(spec), shown(spec)[:300]
        self.assertEqual(shown(res.spec), want[:120] + part + want[120:])

    def test_insert_and_relink(self):
        spec = cs.default_edit()
        res = ce.insert(spec, seq(spec), [B], 30.0)
        media = {**MEDIA, **{k: B for k in res.files}}
        self.assertEqual([(c["file"], c["in"], c["out"]) for c in res.spec["clips"]], [("m1", 0.0, 30.0), ("m2", 0.0, 20.0), ("m1", 30.0, A.end)])
        self.assertEqual(res.spec["files"][1]["path"], "b.mp4")
        again = ce.insert(res.spec, cs.sequence_of(res.spec, media), [B], 0.0)
        self.assertEqual((again.files, len(again.spec["files"]), again.spec["clips"][0]["file"]), ({}, 2, "m2"))
        far = ce.relink(res.spec, seq(res.spec), "m2", Media("D:/x/b.mp4", 20))
        self.assertEqual(far.spec["files"][1]["path"].replace("\\", "/"), "D:/x/b.mp4")

    def test_overlay_span_over_borders(self):
        spec = self.full()
        s = seq(spec)
        res, fid = ce.add_overlay(spec, s, {"type": "blur", "x": 0, "y": 0, "w": 9, "h": 9}, 8.0, 16.0)
        fx = next(f for f in res.spec["overlay"] if f["id"] == fid)
        self.assertEqual([p["clip"] for p in fx["parts"]], ["v1", "v2", "v3"])
        self.assertEqual(cs.visible(fx, s), [(240, 480)])
        less = ce.set_overlay_span(res.spec, s, fid, 2.0, 9.0).spec["overlay"][-1]
        self.assertEqual(cs.visible(less, s), [(60, 270)])
        live = cs.player_overlays(res.spec, s)
        self.assertEqual((live[-1]["start"], live[-1]["end"]), (8.0, 18.0))            # 1 s at 3x is 3 s for the player
        cues, cid = ce.add_cue(spec, s, 16.0)
        self.assertAlmostEqual(cs.cue_start(cues.spec["voice"]["cues"][-1], s), 16.0, places=4)
        self.assertEqual(ce.add_cue(spec, s, s.length)[1], "")

    def test_many_random_changes_keep_the_edit_whole(self):
        rnd = random.Random(11)
        spec, media = self.full(), dict(MEDIA)
        for step in range(300):
            s = seq(spec, media)
            ids = [p.clip.id for p in s.items]
            pick = lambda: rnd.sample(ids, min(len(ids), rnd.randint(1, 3)))                       # noqa: E731
            t = rnd.uniform(0, s.length)
            op = rnd.randrange(7)
            if op == 0 or not ids:
                other = rnd.choice((B, Q))
                res = ce.insert(spec, s, [other], t)
                spec = res.spec
                media.update({k: other for k in res.files})
            elif op == 1 and len(ids) > 4:
                spec = ce.delete(spec, s, pick()).spec
            elif op == 2:
                spec = ce.move(spec, s, pick(), rnd.randint(0, len(ids))).spec
            elif op == 3 and len(ids) < 60:
                spec = ce.copy(spec, s, pick(), rnd.choice((None, t))).spec
            elif op == 4:
                c = s[rnd.choice(ids)].clip
                spec = ce.trim(spec, s, c.id, rnd.choice(("in", "out")), rnd.uniform(0, 60)).spec
            elif op == 5:
                spec = ce.set_speed(spec, s, rnd.choice(ids), rnd.choice((1, 1, 2, 3.7, 8))).spec
            else:
                spec = ce.split(spec, s, t).spec
            clean, warns = cs.sanitize_edit(json.loads(json.dumps(spec)))
            self.assertEqual((clean, warns), (spec, []))                  # always a valid file, nothing lost in it
            s = seq(spec, media)
            if step % 15 == 0:
                self.assertEqual(len(shown(spec, media)), s.frames)
            self.assertTrue(all(p.n >= 1 and p.clip.end > p.clip.start for p in s.items))


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.video = os.path.join(self.dir, "a.mp4")
        self.path = os.path.join(self.dir, "a.edit.json")
        self.media = Media(self.video, 60.0, 320, 180, Fraction(30), has_audio=True, first=0.023)

    def old(self):
        spec = dict(v1.default_edit(), remove=[{"id": "r1", "start": fd(10), "end": fd(14)}, {"id": "r2", "start": fd(50), "end": fd(60)}],
                    fast=[{"id": "f1", "start": fd(20), "end": fd(29)}], fast_factor="3", fast_audio="keep")
        spec["overlay"] = [{"id": "o1", **BLUR, "start": fd(8), "end": fd(23)}, {"id": "o2", **BLUR, "start": fd(11), "end": fd(12)}]
        cues = [vo.new_cue(f"c{k}", fd(t), "teks") for k, t in enumerate((5, 12, 24.5, 55), 1)]
        spec["voice"] = dict(spec["voice"], cues=cues)
        return spec

    def test_convert_keeps_every_frame_and_cue(self):
        old = self.old()
        spec, notes = cs.convert(old, self.media)
        tmap = v1.time_map(old, Fraction(30), 60.0)
        s = cs.sequence_of(spec, {"m1": self.media})
        self.assertEqual([(p.out, p.n) for p in s.items], [(p.out, p.n) for p in tmap.pieces])
        want = [max(p.a + (3 * j if p.fast else j) - 1, 0) for p in tmap.pieces for j in range(p.n)]     # the file starts at 0.023
        self.assertEqual([max(f[1], 0) for f in shown(spec)], want)
        (a, b), = cs.visible(spec["overlay"][0], s)
        self.assertEqual(a, round(tmap.to_output(8) * 30))
        self.assertAlmostEqual(b, tmap.to_output(23) * 30, delta=1)          # ends in the 3x part
        starts = [cs.cue_start(c, s) for c in spec["voice"]["cues"]]
        for t, got in zip((5, 12, 24.5), starts):
            self.assertAlmostEqual(got, tmap.to_output(t), delta=0.012)
        self.assertIsNone(starts[3])
        self.assertEqual(len(notes), 3)
        self.assertEqual((len(spec["overlay"]), spec["fast_audio"]), (1, "keep"))

    def write(self, spec):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(spec, f)

    def test_an_old_file_is_converted_once_and_kept(self):
        self.write(self.old())
        with open(self.path, "rb") as f:
            before = f.read()
        spec, _ = cs.read_edit(self.video, self.media)
        with open(os.path.join(self.dir, "a.edit.v1.json"), "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(cs.read_edit(self.video, self.media), (spec, []))
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.edit.json", "a.edit.v1.json"])
        self.write(dict(self.old(), fast_factor="2"))          # another old one: both are kept
        cs.read_edit(self.video, self.media)
        self.assertIn("a.edit.v1-2.json", os.listdir(self.dir))

    def test_session(self):
        self.write(self.old())
        s = cs.EditSession(lambda ms, fn: fn, lambda h: None, lambda: self.media)
        s.switch_video(self.video)
        self.assertEqual(len(s.spec["clips"]), 4)
        s.update(**{k: ce.delete(s.spec, cs.sequence_of(s.spec, {"m1": self.media}), ["v1"]).spec[k] for k in cs.EDITABLE})
        s.flush()
        self.assertEqual(len(cs.read_edit(self.video, self.media)[0]["clips"]), 3)
        s.update(**{k: cs.default_edit()[k] for k in cs.EDITABLE})
        s.flush()
        self.assertFalse(os.path.exists(self.path))                 # an untouched edit has no file

    def test_broken_input_never_raises(self):
        for raw in (None, [], {}, {"clips": 3, "files": "x", "overlay": 1, "voice": []},
                    {"files": [1, {"id": "m1"}, {"id": "m2", "path": 5}], "clips": [1, {"file": "m7", "in": 0, "out": 1}, {"file": "m1", "in": "a", "out": 2},
                     {"file": "m1", "in": 3, "out": 2}, {"file": "m1", "in": float("nan"), "out": 2}], "overlay": [5, {"type": "blur", "parts": [7]}],
                     "voice": {"cues": [5, {"id": "zz", "on": []}, {"on": "v1", "at": None}]}}):
            spec, _ = cs.sanitize_edit(raw)
            self.assertEqual(set(spec), set(cs.default_edit()))
            self.assertEqual(cs.sanitize_edit(json.loads(json.dumps(spec)))[0], spec)
            cs.warnings_of(spec, cs.sequence_of(spec, {"m1": self.media}), "x")
        spec, _ = cs.sanitize_edit({"clips": [{"id": "v1", "file": "m1", "in": 0, "out": 1}, {"id": "v1", "file": "m1", "in": 1, "out": 2, "speed": 99}]})
        self.assertEqual([(c["id"], c["speed"]) for c in spec["clips"]], [("v1", 1.0), ("v2", 8.0)])
        with open(self.path, "w") as f:
            f.write("{ half")
        spec, warns = cs.read_edit(self.video, self.media)
        self.assertTrue(warns and cs.is_default_edit(spec) and os.path.exists(self.path + ".bak"))

    def test_paths(self):
        self.assertEqual(cs.store_path(self.video, os.path.join(self.dir, "in", "x.mp4")), "in/x.mp4")
        self.assertEqual(cs.store_path(self.video, "Z:/x.mp4").replace("\\", "/"), "Z:/x.mp4")
        up = os.path.join(os.path.dirname(self.dir), "x.mp4")
        self.assertEqual(cs.store_path(self.video, up), up)
        for path in (os.path.join(self.dir, "in", "x.mp4"), up):
            self.assertEqual(cs.real_path(self.video, {"id": "m2", "path": cs.store_path(self.video, path)}), path)


class Warnings(unittest.TestCase):
    def test_files_and_overlays(self):
        spec = edit(("m1", 5, 10), ("m2", 1, 5), ("m1", 50, 70))
        stamp = {"size": 1, "mtime": 5.0, "duration": 20.0, "width": 640, "height": 480}
        spec["files"][1]["source"] = stamp
        spec["overlay"] = [{"id": "o1", **BLUR, "parts": [{"clip": "v1", "from": 1.0, "to": 4.0}]},
                           {"id": "o2", "type": "text", "text": " ", "x": 1, "y": 1, "parts": [{"clip": "v1", "from": 6.0, "to": 7.0}]}]
        now = {"m2": dict(stamp, size=2)}
        kinds = [w.kind for w in cs.warnings_of(spec, seq(spec), "x", now)]
        self.assertEqual(kinds, ["file_changed", "past_end", "overlay_hidden", "incomplete"])
        gone = {**MEDIA, "m2": cs.missing_media("C:/v/b.mp4", stamp, Fraction(30))}
        w = cs.warnings_of(spec, seq(spec, gone), "x")[0]
        self.assertEqual((w.kind, w.id, w.value), ("file_missing", "v2", "m2"))
        self.assertEqual(seq(spec, gone)["v2"].n, 120)                       # its place and length stay

    def test_cues(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = vo.VoiceHome(os.path.join(tmp, "a.mp4"), os.path.join(tmp, "voice"))
            os.makedirs(vo.rec_dir(home))
            for n in ("c1", "c2", "c3"):
                open(os.path.join(vo.rec_dir(home), f"{n}-t1.flac"), "wb").close()
            spec = with_cues(edit(("m1", 20, 30), ("m1", 5, 10)), cue("c1", "v2", 6.0, 3.0), cue("c2", "v2", 8.0, 9.0), cue("c3", "v1", 21.0, 1.0),
                             cue("c4", "v1", 25.0, 1.0))
            s = seq(spec)
            called = cs.names(spec, s)
            self.assertEqual([called["voice", f"c{k}"] for k in (3, 4, 1, 2)], ["Cue 1", "Cue 2", "Cue 3", "Cue 4"])
            warns = {w.kind: w for w in cs.warnings_of(spec, s, home)}
            self.assertEqual(set(warns), {"audio_missing", "cue_overlap", "cue_long"})
            who, to = warns["cue_overlap"].value
            self.assertEqual(who, "c2")
            self.assertAlmostEqual(to, 14.3)
            moved = ce.place_cue(spec, s, who, to).spec
            self.assertNotIn("cue_overlap", [w.kind for w in cs.warnings_of(moved, seq(moved), home)])


if __name__ == "__main__":
    unittest.main()
