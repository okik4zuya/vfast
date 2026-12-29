"""The Music track without ffmpeg: core/music.py, musicedit.py, and what clipspec.py, editmerge.py and the model make of it.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_music"""
import copy
import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clipedit as ce, clipspec as cs, cueplan as cp, cuetool as ct, editmerge as em, music as mu, musicedit as me  # noqa: E402
from core.sidecar import read_file, sidecar_path, write_sidecar  # noqa: E402
from editor import rendered  # noqa: E402
from tests import test_editor_model as tm  # noqa: E402
from tests.test_clipedit import cue, edit, seq, with_cues  # noqa: E402

R = mu.RATE


def song(k, seconds, **kw):
    return {"path": f"C:/v/musik/{k}.mp3", "source": None, "title": f"Lagu {k}", "seconds": float(seconds), "lufs": -14.0, "peak": -6.0, **kw}


def tracks(*seconds, spec=None, **values):
    """An edit with one song of each length."""
    spec = me.add(spec or cs.default_edit(), "C:/v/a.mp4", [song(k, s) for k, s in enumerate(seconds, 1)]).spec
    return me.settle(spec, **{"fade_out": 0.0, **values}).spec if values else spec


def place(spec, total=1000.0):
    return [(p.id, round(p.start / R, 3), round(p.end / R, 3)) for p in mu.Playlist(spec["music"], total).parts]


def names(spec, total=1000.0):
    return [p.name for p in mu.pieces(mu.Playlist(spec["music"], total))]


class BehindTheVideo(unittest.TestCase):
    def laid(self, spec, total):
        return [(p.id, round(p.start / R, 3), round(p.end / R, 3)) for p in mu.Playlist(spec["music"], total).laid]

    def test_what_is_shown_is_not_what_is_heard(self):
        spec = tracks(40, 40, 40, crossfade=2)
        self.assertEqual(place(spec, 50), [("a1", 0, 40), ("a2", 38, 78)])
        self.assertEqual(self.laid(spec, 50), [("a1", 0, 40), ("a2", 38, 78), ("a3", 76, 116)])
        self.assertEqual((mu.Playlist(spec["music"], 50).over, mu.Playlist(spec["music"], 200).over), (66, 0))
        again = me.settle(spec, repeat=True).spec
        self.assertEqual(self.laid(again, 50), self.laid(spec, 50))
        self.assertEqual(len(self.laid(again, 130)), 4)                          # the first one once more, up to the end
        self.assertEqual(mu.Playlist(again["music"], 130).over, 0)

    def test_trim_to_the_video(self):
        for total in (0.2, 1, 5, 37.9, 38, 38.3, 38.6, 39, 40, 41, 50, 76.4, 78, 79, 115.9):
            for cross in (0, 2, 20):
                for repeat in (False, True):
                    spec = me.settle(tracks(40, 40, 40, crossfade=cross), repeat=repeat).spec
                    if mu.Playlist(spec["music"], total).over < 0.001:
                        continue
                    kept = copy.deepcopy(spec)
                    res = me.trim_to_video(spec, total)
                    pl = mu.Playlist(res.spec["music"], total)
                    self.assertTrue(res.changed)
                    self.assertEqual(spec, kept)
                    self.assertLess(pl.over, 0.001)
                    if total >= mu.MIN_SONG:
                        self.assertLess(pl.short, 0.001, (total, cross))
                    self.assertFalse(res.spec["music"]["repeat"])
                    self.assertEqual({f["id"] for f in res.spec["music"]["files"]}, {r["file"] for r in res.spec["music"]["items"] if "file" in r})
                    self.assertFalse(me.trim_to_video(res.spec, total).changed)

    def test_trim_with_a_split_and_silence(self):
        spec = me.split(tracks(40, 40, crossfade=0), "a1", 10).spec               # a1 0-10, a3 10-40, a2 40-80
        spec = me.set_silence(spec, "a2", 5).spec
        self.assertEqual(place(me.trim_to_video(spec, 30).spec, 30), [("a1", 0, 10), ("a3", 10, 30)])
        res = me.trim_to_video(spec, 43).spec                                       # the video ends in the silence: only the song behind it goes
        self.assertEqual([r["id"] for r in res["music"]["items"]], ["a1", "a3"])
        self.assertFalse(me.trim_to_video(spec, 85).changed)


class Dragging(unittest.TestCase):
    """me.place: three songs of 40 s with 2 s of crossfade stand at 0-40, 38-78, 76-116."""

    def setUp(self):
        self.spec = tracks(40, 40, 40, crossfade=2)

    def put(self, spec, ids, index, start=None, pull=0.0):
        res = me.place(spec, 1000, ids, index, start, pull)
        songs = {r["id"] for r in me.songs(res.spec["music"])}
        self.assertEqual(res.spec, {**spec, "music": {**mu.sanitize(res.spec["music"])[0]}})
        return res, [p for p in place(res.spec) if p[0] in songs]

    def test_away_from_the_one_before(self):
        res, at = self.put(self.spec, ["a2"], 1, 45)
        self.assertEqual(at, [("a1", 0, 40), ("a2", 45, 85), ("a3", 83, 123)])       # what was joined to it goes along
        back, at = self.put(res.spec, ["a2"], 1, 41, pull=2)                           # near: joined again
        self.assertEqual((at, back.spec["music"]["items"]), ([("a1", 0, 40), ("a2", 38, 78), ("a3", 76, 116)], self.spec["music"]["items"]))
        self.assertEqual(self.put(self.spec, ["a1"], 0, 10)[1], [("a1", 10, 50), ("a2", 48, 88), ("a3", 86, 126)])       # the first one too
        self.assertFalse(me.place(self.spec, 1000, ["a2"], 1, 20).changed)             # not into the one before
        self.assertFalse(me.place(self.spec, 1000, ["a2"], 1).changed)

    def test_silence_behind_gives_way_first(self):
        spec = me.set_silence(self.spec, "a3", 10).spec                                # 0-40, 38-78, 88-128
        self.assertEqual(self.put(spec, ["a2"], 1, 43)[1], [("a1", 0, 40), ("a2", 43, 83), ("a3", 88, 128)])
        # at its end a crossfade begins: the song behind stays where it is all the same
        self.assertEqual(self.put(spec, ["a2"], 1, 47.95)[1], [("a1", 0, 40), ("a2", 50, 90), ("a3", 88, 128)])
        self.assertEqual(self.put(spec, ["a2"], 1, 49)[1], [("a1", 0, 40), ("a2", 50, 90), ("a3", 88, 128)])
        self.assertEqual(self.put(spec, ["a2"], 1, 60)[1], [("a1", 0, 40), ("a2", 60, 100), ("a3", 98, 138)])             # no room: pushed
        far = self.put(spec, ["a2"], 1, 43)[0].spec
        self.assertEqual(self.put(far, ["a2"], 1, 0)[1], [("a1", 0, 40), ("a2", 38, 78), ("a3", 88, 128)])               # and back again

    def test_another_order(self):
        self.assertEqual(self.put(self.spec, ["a1"], 3)[1], [("a2", 0, 40), ("a3", 38, 78), ("a1", 76, 116)])
        self.assertEqual(self.put(self.spec, ["a1"], 3, 130)[1], [("a2", 0, 40), ("a3", 38, 78), ("a1", 130, 170)])
        spec = me.set_silence(self.spec, "a2", 5).spec                                 # its silence stays behind: the mouse says where it goes
        self.assertEqual(self.put(spec, ["a2"], 0)[1], [("a2", 0, 40), ("a1", 38, 78), ("a3", 76, 116)])
        wide = me.set_silence(self.spec, "a3", 100).spec                               # a1 into the silence before a3, which stays
        self.assertEqual(self.put(wide, ["a1"], 2, 100)[1], [("a2", 0, 40), ("a1", 100, 140), ("a3", 178, 218)])
        self.assertEqual(self.put(self.spec, ["a1", "a3"], 3)[1], [("a2", 0, 40), ("a1", 38, 78), ("a3", 76, 116)])
        both = me.set_silence(self.spec, "a3", 4).spec                                  # the silence inside of what is moved stays
        self.assertEqual(self.put(both, ["a2", "a3"], 1, 50)[1], [("a1", 0, 40), ("a2", 50, 90), ("a3", 94, 134)])

    def test_nothing_gets_lost(self):
        rnd = random.Random(7)
        spec = tracks(*(rnd.uniform(1, 60) for _ in range(8)), crossfade=2)
        want = sorted(r["id"] for r in me.songs(spec["music"]))
        for _ in range(400):
            ids = rnd.sample(want, rnd.randint(1, 3))
            res = me.place(spec, 200, ids, rnd.randint(0, 8), rnd.choice([None, rnd.uniform(0, 400)]), rnd.uniform(0, 3))
            spec, items = res.spec, res.spec["music"]["items"]
            self.assertEqual(sorted(r["id"] for r in items if "file" in r), want)
            self.assertEqual(len({r["id"] for r in items}), len(items))
            self.assertFalse(any("gap" in a and "gap" in b for a, b in zip(items, items[1:])))
            self.assertEqual(mu.sanitize(spec["music"]), (spec["music"], []))


class Placing(unittest.TestCase):
    def test_crossfade_and_gap(self):
        spec = tracks(100, 60, 80)
        self.assertEqual(place(spec), [("a1", 0, 100), ("a2", 98, 158), ("a3", 156, 236)])
        gap = me.set_silence(spec, "a2", 3).spec
        self.assertEqual(place(gap), [("a1", 0, 100), ("a4", 100, 103), ("a2", 103, 163), ("a3", 161, 241)])
        self.assertEqual(me.silence_before(gap["music"], "a2"), 3)
        self.assertEqual(place(me.settle(spec, crossfade=0).spec), [("a1", 0, 100), ("a2", 100, 160), ("a3", 160, 240)])

    def test_a_crossfade_is_at_most_half_of_the_shorter_one(self):
        self.assertEqual(place(tracks(100, 3, 100, crossfade=5.0)), [("a1", 0, 100), ("a2", 98.5, 101.5), ("a3", 100, 200)])

    def test_a_split_alone_is_not_heard(self):
        spec = tracks(100, 60)
        rnd, now = random.Random(3), spec
        for _ in range(25):
            now = me.split_at(now, 1000, rnd.uniform(0, 158)).spec
        self.assertGreater(len(now["music"]["items"]), 20)
        self.assertEqual(names(now), names(spec))
        self.assertEqual(max(e for _, _, e in place(now)), 158)
        one = me.split(spec, "a1", 99.0).spec                              # a second before the end: the crossfade stays 2 s
        self.assertEqual(place(one), [("a1", 0, 99), ("a3", 99, 100), ("a2", 98, 158)])

    def test_repeat_gap_and_a_song_longer_than_the_video(self):
        spec = tracks(10, 20, repeat=True)
        self.assertEqual(place(spec, 60), [("a1", 0, 10), ("a2", 8, 28), ("a1", 26, 36), ("a2", 34, 54), ("a1", 52, 62)])
        row = mu.pieces(mu.Playlist(spec["music"], 60))
        self.assertLess(len({p.name for p in row}), len(row))              # the second round uses the pieces of the first
        long = tracks(500)
        pl = mu.Playlist(long["music"], 60)
        self.assertEqual((pl.end, pl.short, len(pl.parts)), (60 * R, 0, 1))
        self.assertEqual(mu.Playlist(tracks(20)["music"], 60).short, 40)
        tiny = me.settle(tracks(1), repeat=True, crossfade=20).spec
        self.assertEqual(mu.Playlist(tiny["music"], 600).end, 600 * R)
        self.assertEqual(mu.Playlist(tiny["music"], 0).parts, [])

    def test_pieces_cover_the_video_without_holes(self):
        rnd = random.Random(11)
        for _ in range(60):
            spec = tracks(*[rnd.uniform(0.6, 40) for _ in range(rnd.randint(1, 8))], crossfade=rnd.choice((0, 0.01, 2, 9)), repeat=rnd.random() < 0.4,
                          fade_in=rnd.choice((0, 3)), fade_out=rnd.choice((0, 4, 60)))
            total = rnd.uniform(0.05, 150)
            for _ in range(rnd.randint(0, 8)):
                ids = [r["id"] for r in spec["music"]["items"]]
                i = rnd.choice(ids)
                spec = rnd.choice((lambda: me.split_at(spec, total, rnd.uniform(0, total)), lambda: me.set_gain(spec, i, rnd.uniform(-20, 12)),
                                   lambda: me.set_silence(spec, i, rnd.uniform(0, 9)), lambda: me.move(spec, [i], rnd.randint(0, len(ids))),
                                   lambda: me.trim(spec, i, rnd.choice(("in", "out")), rnd.uniform(0, 40))))().spec
            row = mu.pieces(mu.Playlist(spec["music"], total))
            at = 0
            for p in row:
                self.assertEqual(p.start, at)
                self.assertGreater(p.n, 0)
                self.assertTrue(all(x.first >= 0 and x.end > x.first and x.at >= 0 for x in p.layers))
                self.assertTrue(all(t >= 0 for _, t, _ in p.fades))
                at += p.n
            self.assertEqual(at, round(total * R))
            self.assertTrue(all(p.n >= mu.LEAST for p in row if len(row) > 1))

    def test_a_change_makes_only_the_pieces_it_is_heard_in(self):
        spec = tracks(*[60] * 10)
        old = set(names(spec, 500))
        self.assertEqual(len(old), 17)                                     # 9 songs are heard, with 8 crossfades
        self.assertEqual(len(set(names(me.set_gain(spec, "a5", -3).spec, 500)) - old), 3)              # the song and its two crossfades
        self.assertEqual(len(set(names(me.settle(spec, level=-9, duck=False).spec, 500)) - old), 0)    # volume of the whole: none
        self.assertEqual(len(set(names(spec, 499)) - old), 1)              # a shorter video: only its end
        self.assertEqual(len(set(names(me.set_silence(spec, "a5", 4).spec, 500)) - old), 4)              # both neighbours, the silence, the end


class Ducking(unittest.TestCase):
    def test_envelope(self):
        music = tracks(100)["music"]
        points = mu.envelope(music, [(10, 12), (13, 20), (30, 31)])       # 1 s between the first two: stays low
        self.assertEqual([(round(t, 3), g) for t, g in points],
                         [(0, 0), (9.7, 0), (10, -12), (20, -12), (20.8, 0), (29.7, 0), (30, -12), (31, -12), (31.8, 0)])
        self.assertEqual([round(mu.level_at(points, t), 3) for t in (0, 9.85, 10, 12.5, 20.4, 25, 99)], [0, -6, -12, -12, -6, 0, 0])
        back = dict(music, mode="back", level=-20.0)
        self.assertEqual(mu.level_at(mu.envelope(back, [(10, 12)]), 11), -26)
        self.assertEqual(mu.envelope(dict(back, duck=False), [(10, 12)]), [(0.0, -20.0)])
        self.assertEqual(mu.envelope(music, [(0, 5)])[0], (0.0, -12.0))    # a cue at the very start
        self.assertEqual(mu.envelope(music, [(0.1, 5)])[:2], [(0.0, 0.0), (0.1, -12.0)])


class Editing(unittest.TestCase):
    def test_add_uses_a_file_once(self):
        spec = tracks(100, 60)
        res = me.add(spec, "C:/v/a.mp4", [song(1, 100), song(3, 50)], 1)
        self.assertEqual((res.ids, res.files), (["a3", "a4"], {"s3": 1}))
        self.assertEqual([r["file"] for r in res.spec["music"]["items"]], ["s1", "s1", "s3", "s2"])
        self.assertEqual(res.spec["music"]["files"][0]["path"], "musik/1.mp3")           # relative, below the video's folder
        self.assertFalse(me.add(spec, "C:/v/a.mp4", []).changed)

    def test_trim_delete_move_gain(self):
        spec = tracks(100, 60, 80)
        before = json.dumps(spec)
        row = lambda s: [(r["id"], r.get("in"), r.get("out"), r.get("gain")) for r in s["music"]["items"]]       # noqa: E731
        self.assertEqual(row(me.trim(spec, "a2", "in", 5).spec)[1], ("a2", 5, 60, 0))
        self.assertEqual(row(me.trim(spec, "a2", "out", 500).spec)[1], ("a2", 0, 60, 0))
        self.assertEqual(row(me.trim(spec, "a2", "in", 500).spec)[1], ("a2", 59.5, 60, 0))
        self.assertFalse(me.trim(spec, "a2", "in", -3).changed)
        gone = me.delete(spec, ["a1", "a3"]).spec["music"]
        self.assertEqual(([r["id"] for r in gone["items"]], [f["id"] for f in gone["files"]]), (["a2"], ["s2"]))
        self.assertEqual([r[0] for r in row(me.move(spec, ["a3"], 0).spec)], ["a3", "a1", "a2"])
        self.assertFalse(me.move(spec, ["a2"], 2).changed)
        res = me.set_gain(spec, ["a1", "a3"], 99)
        self.assertEqual((res.ids, [r[3] for r in row(res.spec)]), (["a1", "a3"], [12, 0, 12]))
        gap = me.set_silence(spec, "a1", 2).spec
        self.assertEqual(row(me.set_silence(gap, "a1", 0).spec), row(spec))
        self.assertEqual(me.trim(gap, "a4", "out", 7).spec["music"]["items"][0], {"id": "a4", "gap": 7})
        self.assertEqual(json.dumps(spec), before)

    def test_modes_mute_the_clips_and_give_back_only_those(self):
        spec = tracks(100, spec=edit(("m1", 0, 10), ("m1", 10, 20), ("m1", 20, 30)))
        spec = ce.set_mute(spec, seq(spec), ["v2"], True).spec                            # the user's own
        main = me.set_mode(spec, seq(spec), "main")
        self.assertEqual((main.ids, [c.get("mute") for c in main.spec["clips"]], main.spec["music"]["level"]), (["v1", "v3"], [True] * 3, 0))
        half = ce.split(main.spec, seq(main.spec), 5).spec                                 # both halves are given back
        back = me.set_mode(half, seq(half), "back")
        self.assertEqual([c.get("mute") for c in back.spec["clips"]], [None, None, True, None])
        self.assertEqual((back.spec["music"]["mode"], back.spec["music"]["level"]), ("back", -20))
        self.assertNotIn("hush", json.dumps(back.spec))
        own = ce.set_mute(ce.set_mute(main.spec, seq(main.spec), ["v1"], False).spec, seq(main.spec), ["v3"], False).spec
        self.assertEqual([("hush" in c) for c in own["clips"]], [False] * 3)
        whole = tracks(100)                                                                # an untouched video
        self.assertEqual(me.set_mode(whole, seq(whole), "main").ids, ["v1"])
        self.assertIsNone(me.set_mode(whole, seq(whole), "back").spec["clips"])

    def test_measured_later_and_chosen_again(self):
        spec = tracks(100)
        res = me.measured(spec, "s1", -8.0, 0.5, 90.0)                                    # shorter than its header said
        self.assertEqual(place(res.spec), [("a1", 0, 90)])
        self.assertEqual(mu.loudness_gain(res.spec["music"]["files"][0]), -6)
        self.assertFalse(me.measured(spec, "s9", -8.0, 0.5, 90.0).changed)
        again = me.relink(spec, "C:/v/a.mp4", "s1", song(9, 40, title="Lain", lufs=None)).spec["music"]
        self.assertEqual((again["files"][0]["path"], again["files"][0]["title"], again["items"][0]["out"]), ("musik/9.mp3", "Lagu 1", 100))
        self.assertEqual([mu.loudness_gain({"lufs": x}) for x in (None, -70.0, -40.0)], [0, 0, 12])

    def test_volume_of_clips(self):
        spec = edit(("m1", 0, 10), ("m1", 10, 20))
        res = ce.set_gain(spec, seq(spec), ["v1", "v2"], -6)
        self.assertEqual([c["gain"] for c in res.spec["clips"]], [-6, -6])
        self.assertEqual(cs.sanitize_edit(res.spec), (res.spec, []))
        self.assertEqual([c.get("gain") for c in ce.split(res.spec, seq(res.spec), 5).spec["clips"]], [-6] * 3)
        self.assertNotIn("gain", ce.set_gain(res.spec, seq(res.spec), "v1", 0).spec["clips"][0])
        self.assertFalse(ce.set_gain(res.spec, seq(res.spec), "v1", -6).changed)


class Tracklist(unittest.TestCase):
    def test_once_rounded_down_and_notes(self):
        spec = tracks(61.7, 60, 80)
        spec = me.split(spec, "a1", 30).spec
        text, notes = mu.tracklist(mu.Playlist(spec["music"], 1000))
        self.assertEqual((text, notes), ("00:00 Lagu 1\n00:59 Lagu 2\n01:57 Lagu 3", []))
        self.assertEqual(mu.tracklist(mu.Playlist(spec["music"], 100))[1], ["There are fewer than 3 songs."])
        first = me.set_silence(tracks(5, 60, 80, crossfade=0.0), "a1", 2).spec
        self.assertEqual(mu.tracklist(mu.Playlist(first["music"], 1000))[1], ["The first song does not start at 00:00.", "Shorter than 10 seconds: Lagu 1."])
        self.assertEqual([mu.clock(t) for t in (59.999, 3599, 3600, 36061)], ["00:59", "59:59", "1:00:00", "10:01:01"])
        self.assertEqual(mu.clean_title("  a\n b ", "x"), "a b")
        self.assertEqual(mu.clean_title(None, "C:\\m\\01 - Pagi.mp3"), "01 - Pagi")


class Spec(unittest.TestCase):
    def test_what_is_saved_is_read_again(self):
        spec = me.set_silence(tracks(100, 60, level=-3.0, repeat=True), "a2", 4).spec
        self.assertEqual(cs.sanitize_edit(json.loads(json.dumps(spec))), (spec, []))
        old = cs.default_edit()
        del old["music"]
        self.assertEqual(cs.sanitize_edit(old), (cs.default_edit(), []))
        self.assertFalse(cs.is_default_edit(spec))

    def test_rubbish(self):
        good = {"id": "s1", "path": "a.mp3", "seconds": 10}
        raw = {"files": [good, {"id": "s1", "path": "b.mp3", "seconds": 5}, {"id": "s2", "path": "", "seconds": 5}, 7],
               "items": [{"id": "a1", "file": "s1", "in": 0, "out": 10, "gain": 99}, {"id": "a1", "file": "s1", "in": 3, "out": 4}, {"file": "s9", "in": 0, "out": 1},
                         {"file": "s1", "in": 5, "out": 5}, {"gap": -1}, {"gap": 2}, None],
               "mode": "x", "level": "loud", "crossfade": 99, "repeat": 1}
        music, warns = mu.sanitize(raw)
        self.assertEqual([(r["id"], r.get("gain"), r.get("gap")) for r in music["items"]], [("a1", 12, None), ("a2", 0, None), ("a3", None, 2)])
        self.assertEqual((len(warns), music["mode"], music["level"], music["crossfade"], music["repeat"]), (7, "main", 0, 20, False))
        self.assertEqual(mu.sanitize(music), (music, []))
        for bad in (None, [], "x"):
            self.assertEqual(mu.sanitize(bad)[0], mu.default_music())

    def test_changed_in_two_places(self):
        base = tracks(100, spec=with_cues(edit(("m1", 0, 20)), cue("c1", "v1", 4.0)))
        mine, theirs = me.set_gain(base, "a1", -4).spec, copy.deepcopy(base)
        theirs["voice"]["cues"][0]["text"] = "dari Claude"
        res = em.merge(base, mine, theirs)
        self.assertEqual((res.spec["music"], res.spec["voice"]["cues"][0]["text"]), (mine["music"], "dari Claude"))
        self.assertEqual(em.merge(base, base, mine).spec["music"], mine["music"])

    def test_notes_of_older_renders_stay_good(self):
        """rendered.json knows an edit by its hash: the new key alone must not make every finished file "older"."""
        import hashlib
        spec = edit(("m1", 0, 20))
        plain = {k: cs.sanitize_edit(spec)[0][k] for k in ("files", "clips", "overlay", "voice", "fast_audio", "original")}
        was = hashlib.sha256(json.dumps(rendered._plain(plain), sort_keys=True).encode("utf-8")).hexdigest()[:20]
        self.assertEqual(rendered.signature(spec), was)
        self.assertNotEqual(rendered.signature(tracks(100, spec=spec)), was)


class InTheModel(tm.Model):
    """Only what is below runs (load_tests)."""

    def test_saved_undone_warned(self):
        m = self.m
        path = os.path.join(self.dir, "lagu.mp3")
        with open(path, "wb") as f:
            f.write(b"x")
        st = os.stat(path)
        s = song(1, 30, path=path, source={"size": st.st_size, "mtime": st.st_mtime, "duration": 30.0, "width": 0, "height": 0})
        self.assertTrue(m._take(me.add(m.spec, m.video, [s])))
        self.assertEqual([(w.kind, w.message) for w in m.warnings], [("music_short", f"The music ends {m.total - 30:.0f} s before the video.")])
        m.save_now()
        self.assertEqual(self.new().spec["music"], m.spec["music"])
        # the tools for Claude: they write the whole edit back
        write_sidecar(m.video, read_file(sidecar_path(m.video, cs.EDIT), cs.EDIT)[0], cs.EDIT)
        self.assertEqual(self.new().spec["music"], m.spec["music"])
        self.assertEqual(ct.facts(m.video, m.spec, m.seq), [])
        self.assertEqual(cp.add_cues(m.spec, m.seq, [cp.PlanCue("C01", "v1", 3.0, "teks")]).spec["music"], m.spec["music"])
        os.utime(path, (1, 1))
        m.refresh()
        self.assertEqual([w.kind for w in m.warnings], ["song_changed", "music_short"])
        os.remove(path)
        m.refresh()
        self.assertEqual([(w.kind, w.value) for w in m.warnings][:1], [("song_missing", "s1")])
        m.undo()
        self.assertEqual((m.spec["music"], m.warnings), (mu.default_music(), []))


def load_tests(loader, tests, pattern):
    out = unittest.TestSuite(loader.loadTestsFromTestCase(c) for c in (BehindTheVideo, Dragging, Placing, Ducking, Editing, Tracklist, Spec))
    out.addTest(InTheModel("test_saved_undone_warned"))
    return out


if __name__ == "__main__":
    unittest.main()
