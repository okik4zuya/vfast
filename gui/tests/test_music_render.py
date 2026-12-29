"""The Music track with REAL ffmpeg (core/music_render.py, clip_render.py): every sample of the pieces against the same sum worked
out in Python, loudness, ducking, no clipping, what is made again, and what the finished file sounds like.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_music_render"""
import array
import hashlib
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipedit as ce, clipspec as cs, edit_render as er, music as mu, music_render as mr, musicedit as me  # noqa: E402
from core.edit_render import RenderError  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from tests import test_clip_render as tcr  # noqa: E402
from tests.test_edit_render import NOWIN, ff  # noqa: E402

R = mu.RATE


def left(*args) -> array.array:
    """Left channel, 44100 Hz, 16 bit."""
    a = array.array("h")
    a.frombytes(ff(*args, "-ar", str(R), "-ac", "2", "-f", "s16le", "-"))
    return a[::2]


def onset(a, t0, t1, limit=1500):
    return next((k / R for k in range(int(t0 * R), int(t1 * R)) if abs(a[k]) > limit), None)


def rms(a, t0, t1) -> float:
    """dB"""
    x = a[round(t0 * R):round(t1 * R)]
    return 10 * math.log10(max(sum(v * v for v in x) / max(len(x), 1), 1e-9) / 32768 ** 2)


def lufs(path, *before) -> float:
    err = subprocess.run([ffmpeg_path(), "-hide_banner", "-nostats", *before, "-i", path, "-af", "ebur128=framelog=quiet", "-vn", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1])


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.video = os.path.join(self.dir, "it's a [test]; 100%, é.mp4")

    def song(self, name, source, *extra, **kw):
        path = os.path.join(self.dir, name)
        ff("-f", "lavfi", "-i", source, *extra, path)
        return {**mr.probe_song(path), **kw}

    def bed(self, spec, total):
        """The pieces, made and joined the way the render does it."""
        row = mu.pieces(mu.Playlist(spec["music"], total))
        made = mr.make(row, self.video)
        listing = mr.Bed(row, mr.folder_of(self.video), 0, round(total * R), [(0.0, 0.0)]).input(self.dir)
        a = array.array("h")
        a.frombytes(subprocess.run([ffmpeg_path(), "-v", "error", *listing, "-f", "s16le", "-"], cwd=self.dir, capture_output=True, creationflags=NOWIN,
                                   check=True).stdout)
        return a[::2], row, made


class Exact(Folder):
    def expected(self, spec, total, sound):
        """The same music worked out here, from what core/music.py promises and not from its pieces."""
        music = mu.Playlist(spec["music"], total)
        out = [0.0] * music.total
        for r in music.runs:
            x = sound[r.file]
            for i in range(r.start, min(r.end, music.total)):
                k = i - r.start
                step = max(j for j, (t, _) in enumerate(r.gains) if t <= i)
                g = 10 ** (r.gains[step][1] / 20)
                if step and i - r.gains[step][0] < mu.STEP:
                    old = 10 ** (r.gains[step - 1][1] / 20)
                    g = old + (g - old) * (i - r.gains[step][0]) / mu.STEP
                for edge, n in ((k, r.fade_in), (r.end - i, r.fade_out)):
                    if n and edge < n:
                        g *= math.sin(math.pi / 2 * edge / n) if n > mu.SOFT else edge / n
                out[i] += x[r.at + k] * g if r.at + k < len(x) else 0
        a, b, end = music.begin, spec["music"], music.end
        fin, fout = round(b["fade_in"] * R), min(round(b["fade_out"] * R), end - a)
        for i in range(a, end):
            if i - a < fin:
                out[i] *= (i - a) / fin
            if end - i < fout:
                out[i] *= (end - i) / fout
        return out

    def test_every_sample(self):
        """Songs in mp3, m4a, ogg, wav and flac, 22 to 96 kHz, mono and stereo; cut, split, louder and quieter, with a gap, repeated."""
        kinds = (("a.mp3", 44100, 2, ("-b:a", "192k")), ("b.m4a", 48000, 2, ("-b:a", "160k")), ("c.ogg", 44100, 2, ("-c:a", "libvorbis")),
                 ("d.wav", 22050, 1, ()), ("e.flac", 96000, 2, ()), ("f.opus", 48000, 2, ("-c:a", "libopus")))
        songs, sound = [], {}
        for k, (name, rate, ch, extra) in enumerate(kinds, 1):
            songs.append(self.song(name, f"anoisesrc=c=pink:a=0.25:d={3 + k / 3}:r={rate}:seed={k}", "-ac", str(ch), *extra, lufs=mu.TARGET, peak=-12.0))
            sound[f"s{k}"] = left("-i", songs[-1]["path"], "-af", f"{mr.FORMAT},aformat=sample_fmts=s16")
        spec = me.add(cs.default_edit(), self.video, songs).spec
        spec = me.settle(spec, crossfade=0.8, fade_in=1.5, fade_out=2.0).spec
        spec = me.trim(spec, "a2", "in", 0.7).spec
        spec = me.trim(spec, "a3", "out", 3.1).spec
        spec = me.split(spec, "a4", 2.0).spec
        spec = me.set_gain(spec, "a7", -7.0).spec                        # the second half of a4: quieter from there on
        spec = me.split(spec, "a5", 1.5).spec
        spec = me.set_gain(spec, "a5", -9.0).spec                        # the first half of a5: louder afterwards
        spec = me.set_silence(spec, "a3", 0.65).spec
        for repeat, total in ((False, 25.0), (True, 41.3), (False, 11.7)):
            spec = me.settle(spec, repeat=repeat).spec
            got, row, _ = self.bed(spec, total)
            want = self.expected(spec, total, sound)
            self.assertEqual(len(got), round(total * R))
            worst = max(abs(a - b) for a, b in zip(got, want))
            self.assertLess(worst, 2.0, (repeat, total))                 # of 32768: rounding only
            print(f"\nrepeat {repeat}, {total} s: {len(row)} pieces, worst sample {worst:.2f} of 32768 off", end="")
        print()

    def test_starts_and_crossfade_by_ear(self):
        """Without trusting the arithmetic above: clicks at known places of the songs."""
        def clicks(name, every, n):
            return self.song(name, f"aevalsrc='0.5*eq(mod(n,{round(every * R)}),0)':s={R}:d={n}", lufs=mu.TARGET, peak=-6.0)
        spec = me.add(cs.default_edit(), self.video, [clicks("a.wav", 1.0, 20), clicks("b.wav", 0.7, 14), clicks("c.wav", 0.9, 18)]).spec
        spec = me.settle(spec, fade_out=0.0).spec
        got, _, _ = self.bed(spec, 45)
        there = [i / R for i, v in enumerate(got) if abs(v) > 900]
        want = [float(k) for k in range(20)] + [18 + 0.7 * k for k in range(20)] + [30 + 0.9 * k for k in range(20)]
        off = [min(abs(t - w) for w in want) for t in there]
        self.assertGreater(len(there), 45)
        self.assertLess(max(off), 0.0001)

    def test_limited_pieces_fit_together(self):
        """Louder than full scale: the limiter must not show where one piece ends."""
        songs = [self.song(f"{k}.wav", f"anoisesrc=c=pink:a=0.5:d=6:r=44100:seed={k}") for k in (1, 2, 3)]
        spec = me.add(cs.default_edit(), self.video, songs).spec
        for s, f in zip(songs, ("s1", "s2", "s3")):
            level, peak, _ = mr.measure(s["path"])
            spec = me.measured(spec, f, level - 6, peak, s["seconds"]).spec                 # as if it were 6 dB quieter
        spec = me.settle(spec, fade_out=0.0).spec
        got, row, _ = self.bed(spec, 14)
        self.assertTrue(all(p.limited for p in row))
        self.assertLessEqual(max(map(abs, got)), round(mu.LIMIT * 32768) + 2)
        # all of it as one piece, that is what it should be
        pl = mu.Playlist(spec["music"], 14)
        layers = tuple(mu.Layer(r.file, r.at, r.start, r.end, mu.loudness_gain(pl.files[r.file]), (), r.fade_in, r.fade_out, (True, True)) for r in pl.runs)
        one = os.path.join(self.dir, "one.flac")
        mr._run(mr.piece_command(mu.Piece(0, pl.total, layers, 0, pl.total, (), True, pl.files), self.video, one))
        whole = left("-i", one)
        off = [abs(a - b) for a, b in zip(got, whole)]
        joins = [p.start for p in row[1:]]
        print(f"\nlimited: {len(row)} pieces, worst sample {max(off)} of 32768 off, within 10 ms of a join {max(max(off[j - 441:j + 441]) for j in joins)}")
        self.assertLess(max(off), 330)                                     # 1 %


class Loudness(Folder):
    def test_songs_of_any_loudness_come_out_the_same(self):
        """Hot and quiet, dense and with peaks; mono too."""
        sources = {"hot.mp3": ("anoisesrc=c=pink:a=1:d=20:r=44100:seed=1,volume=9dB", ()), "soft.flac": ("anoisesrc=c=pink:a=0.4:d=20:r=44100:seed=2", ()),
                   "faint.wav": ("anoisesrc=c=pink:a=0.08:d=20:r=44100:seed=4", ()),
                   "mono.m4a": ("anoisesrc=c=brown:a=0.4:d=20:r=48000:seed=3", ("-ac", "1")),
                   "beat.wav": ("aevalsrc='0.8*sin(2*PI*180*t)*exp(-6*mod(t,0.5))':s=44100:d=20", ())}
        spec, songs = cs.default_edit(), [self.song(n, src, *x) for n, (src, x) in sources.items()]
        spec = me.settle(me.add(spec, self.video, songs).spec, fade_out=0.0).spec
        spec = dict(spec, music=mr.complete(spec["music"], self.video))
        self.assertTrue(all(f["lufs"] is not None for f in spec["music"]["files"]))
        _, row, _ = self.bed(spec, 92)
        found = [lufs(f["path"]) for f in songs]
        body = [p for p in row if p.n > 10 * R]
        out = [lufs(os.path.join(mr.folder_of(self.video), p.name)) for p in body]
        print("\nloudness of the songs", found, "-> in the bed", out)
        self.assertEqual(len(out), 5)
        for name, before, x in zip(sources, found, out):                    # a very faint file is raised by MAX_BOOST and no further
            self.assertAlmostEqual(x, before + mu.MAX_BOOST if name == "faint.wav" else mu.TARGET, delta=1.0, msg=name)

    def test_probe(self):
        cover = os.path.join(self.dir, "cover.png")
        ff("-f", "lavfi", "-i", "color=red:s=64x64", "-frames:v", "1", cover)
        path = os.path.join(self.dir, "x.mp3")
        ff("-f", "lavfi", "-i", "sine=d=3", "-i", cover, "-map", "0", "-map", "1", "-c:v", "copy", "-disposition:v", "attached_pic", "-metadata", "title=Lagu Satu", path)
        s = mr.probe_song(path)
        self.assertEqual((s["title"], round(s["seconds"], 1), s["lufs"]), ("Lagu Satu", 3.0, None))
        for name, source in (("silent.mp4", "color=red:s=64x64:d=1"), ):
            ff("-f", "lavfi", "-i", source, os.path.join(self.dir, name))
            with self.assertRaisesRegex(RenderError, "no sound"):
                mr.probe_song(os.path.join(self.dir, name))
        with open(os.path.join(self.dir, "text.mp3"), "w") as f:
            f.write("hello")
        with self.assertRaises(RenderError):
            mr.probe_song(os.path.join(self.dir, "text.mp3"))
        quiet = self.song("quiet.wav", "anullsrc=r=44100:cl=stereo,atrim=end=2")
        self.assertEqual(mr.measure(quiet["path"]), (None, None, 2.0))


class Rendered(tcr.Base):
    """The whole render. The original is a 440 Hz tone, the songs 3000 and 5000 Hz, the narration 1500 Hz."""
    SECONDS = 40

    def music(self, spec, *freqs, seconds=25, **values):
        songs = []
        for f in freqs:
            path = self.path(f"song{f}-{seconds}.flac")
            if not os.path.exists(path):
                ff("-f", "lavfi", "-i", f"sine=frequency={f}:sample_rate=44100:duration={seconds}", "-af", "volume=6dB", "-ac", "2", path)
            songs.append(mr.probe_song(path))
        spec = me.add(spec, self.src, songs).spec
        return me.settle(spec, **values).spec if values else spec

    def band(self, path, freq):
        return left("-i", path, "-vn", "-af", ",".join([f"bandpass=f={freq}:width_type=q:w=5"] * 3))

    def pieces(self):
        folder = mr.folder_of(self.src)
        return {n: os.stat(os.path.join(folder, n)).st_mtime_ns for n in os.listdir(folder)} if os.path.isdir(folder) else {}

    def test_only_music_then_with_voice_ducked(self):
        spec = self.edit(("m1", 0, 15), ("m1", 20, 35, 3))
        s = self.seq(spec)
        spec = me.set_mode(self.music(spec, 3000), s, "main").spec          # everything muted
        res = self.render(spec)
        self.assertEqual(er.probe(res.output).rate, R)
        song = self.band(res.output, 3000)
        self.assertAlmostEqual(len(song) / R, 20, delta=0.03)
        self.assertLess(onset(song, 0, 1, 1000), 0.03)
        self.assertLess(rms(self.band(res.output, 440), 1, 19), -60)
        full = rms(song, 5, 10)
        self.assertGreater(full, rms(song, 18.5, 19.8) + 6)                 # the fade out at the end of the video

        spec = self.add_cue(spec, 6.0, 2.0)
        spec = self.add_cue(spec, 9.0, 1.5)                                 # 1 s after the first: the music stays low
        res = self.render(spec)
        self.assertEqual((res.encoded, res.reused), (0, 2))
        song, voice = self.band(res.output, 3000), self.band(res.output, 1500)
        self.assertAlmostEqual(onset(voice, 5.5, 7), 6.0, delta=0.03)
        level = {t: rms(song, t - 0.05, t + 0.05) - full for t in (5.6, 5.85, 6.1, 7.9, 8.5, 9.1, 10.4, 10.9, 11.4, 13)}
        print("\nducking, dB:", {t: round(x, 1) for t, x in level.items()})
        for t, want in ((5.6, 0), (5.85, -6), (6.1, -12), (7.9, -12), (8.5, -12), (9.1, -12), (10.4, -12), (10.9, -6), (11.4, 0), (13, 0)):
            self.assertAlmostEqual(level[t], want, delta=0.5)

    def test_background_and_the_volume_of_a_clip(self):
        spec = self.edit(("m1", 0, 10), ("m1", 10, 20))
        plain = self.render(spec)
        low = self.band(plain.output, 440)
        spec = ce.set_gain(spec, self.seq(spec), "v2", -10).spec
        spec = me.set_mode(self.music(spec, 3000), self.seq(spec), "back").spec
        res = self.render(spec)
        self.assertEqual((res.encoded, res.reused), (0, 2))                  # no picture for volume and music
        got, song = self.band(res.output, 440), self.band(res.output, 3000)
        self.assertAlmostEqual(rms(got, 1, 9) - rms(low, 1, 9), 0, delta=0.2)
        self.assertAlmostEqual(rms(got, 11, 19) - rms(low, 11, 19), -10, delta=0.2)
        alone = me.set_mode(spec, self.seq(spec), "main").spec
        first = rms(self.band(self.render(alone).output, 3000), 3, 12)
        self.assertAlmostEqual(rms(song, 3, 12) - first, -20, delta=0.3)

    def test_cuts_and_speed_do_not_touch_the_music(self):
        spec = me.set_mode(self.music(self.edit(("m1", 0, 20), ("m1", 20, 38, 1)), 3000, 5000, seconds=25), self.seq(self.edit(("m1", 0, 38))), "main").spec
        sound = lambda: hashlib.sha256(ff("-i", self.src[:-4] + "_edit.mp4", "-vn", "-f", "s16le", "-")).hexdigest()       # noqa: E731
        self.render(spec)
        one, had = sound(), self.pieces()
        other = ce.split(spec, self.seq(spec), 7.3).spec
        other = ce.move(other, self.seq(other), ["v3"], 0).spec
        other = ce.trim(other, self.seq(other), "v2", "in", 26.0).spec                    # 6 s shorter,
        other = ce.insert(other, self.seq(other), [self.main], 0).spec                    # and 40 s of film before it at 8x
        first = other["clips"][0]
        first.update(speed=8.0, mute=True)
        first["out"] = 40.0
        s = self.seq(other)
        other["clips"][0]["out"] = self.main.snap(self.main.end)
        gone = s.length - 38
        other = ce.trim(other, self.seq(other), other["clips"][-1]["id"], "out", other["clips"][-1]["out"] - (self.seq(other).length - 38)).spec
        self.assertAlmostEqual(self.seq(other).length, 38, delta=0.001, msg=str(gone))
        res = self.render(other)
        self.assertGreater(res.encoded, 0)
        self.assertEqual((sound(), self.pieces()), (one, had))                            # the same samples out of the same files

    def test_a_song_a_gain_and_a_cue_encode_no_picture(self):
        spec = self.music(self.edit(("m1", 0, 30), ("m1", 31, 39, 2)), 3000, 5000, seconds=25)
        self.assertEqual(self.render(spec).encoded, 2)
        had = self.pieces()
        for change in (lambda s: me.set_gain(s, "a2", -5).spec, lambda s: me.settle(s, level=-6).spec, lambda s: self.add_cue(s, 3, 2),
                       lambda s: me.trim(s, "a1", "out", 20).spec, lambda s: ce.set_gain(s, self.seq(s), ["v1"], 4).spec):
            spec = change(spec)
            res = self.render(spec)
            self.assertEqual((res.encoded, res.reused), (0, 2))
        self.assertEqual(set(self.pieces()), {p.name for p in mu.pieces(mu.Playlist(mr.complete(spec["music"], self.src), self.seq(spec).length))})
        self.assertFalse(set(had) & set(self.pieces()))
        spec = me.delete(spec, ["a1", "a2"]).spec
        self.assertEqual(self.render(spec).encoded, 0)
        self.assertEqual(self.pieces(), {})

    def test_nothing_clips(self):
        """Hot songs, a loud original, loud narration, everything turned up."""
        loud = self.path("loud.wav")
        ff("-f", "lavfi", "-i", "anoisesrc=c=pink:a=1:d=20:r=44100:seed=5", "-af", "volume=12dB", loud)
        spec = me.add(self.edit(("m1", 0, 18)), self.src, [mr.probe_song(loud)]).spec
        spec = me.settle(me.set_gain(spec, "a1", 12).spec, level=12, duck=False).spec
        spec = ce.set_gain(spec, self.seq(spec), ["v1"], 12).spec
        spec = dict(self.add_cue(spec, 5, 4), original="keep")
        r = cr.ClipRender(self.src, spec)
        kept = {}
        old = r._feed
        def feed(cmd, seq, rate, part, tmp):                                              # the mix before AAC, too
            k = cmd.index("-c:a")
            wav = self.path("mix.wav")
            graph = os.path.join(tmp, "graph.txt")
            with open(graph, encoding="utf-8") as f:
                text = f.read()
            with open(graph, "w", encoding="utf-8") as f:
                f.write(text.replace("[out]", ",asplit[out][mix]"))
            old([*cmd[:k], *cmd[k:], "-map", "[mix]", "-c:a", "pcm_f32le", "-f", "wav", wav], seq, rate, part, tmp)
            kept["wav"] = wav
        r._feed = feed
        res = r.run()
        self.assertEqual(res.error, "")
        raw = array.array("f")
        raw.frombytes(ff("-i", kept["wav"], "-f", "f32le", "-"))
        top = max(map(abs, raw))
        print(f"\nloudest sample of the mix {top:.4f}, length {len(raw) / 2 / R:.4f} s")
        self.assertLessEqual(top, 0.9705)
        self.assertGreater(top, 0.9)
        self.assertEqual(len(raw) // 2, 18 * R)

    def test_every_clip_as_a_file(self):
        spec = self.edit(("m1", 0, 10), ("m1", 10, 20), ("m1", 20, 30))
        spec = me.set_mode(self.music(spec, 3000, 5000, seconds=12, crossfade=0.0, fade_out=0.0), self.seq(spec), "main").spec        # 0-12 and 12-24
        spec = self.add_cue(spec, 14, 2)
        res = cr.EachRender(self.src, spec).run()
        self.assertEqual((res.error, len(res.outputs)), ("", 3))
        a, b = (self.band(res.outputs[1], f) for f in (3000, 5000))
        full = rms(b, 7, 9)
        self.assertGreater(rms(a, 0.6, 1.9), full - 1)                                    # the end of the first song,
        self.assertAlmostEqual(onset(b, 1, 3, 1000), 2.0, delta=0.03)                    # the second from 12 s = 2 s of this file
        self.assertAlmostEqual(rms(b, 4.5, 5.5) - full, -12, delta=0.5)                   # ducked under the cue at 14 s
        self.assertLess(rms(b, 9.9, 9.99), full - 12)                                     # faded at both ends
        self.assertLess(rms(a, 0, 0.1), full - 12)
        third = self.band(res.outputs[2], 5000)
        self.assertGreater(rms(third, 1, 3.8), full - 1)
        self.assertLess(rms(third, 4.2, 9.5), -60)
        res = cr.EachRender(self.src, spec, music=False).run()
        self.assertEqual(res.error, "")
        self.assertLess(rms(self.band(res.outputs[1], 5000), 3, 9), -55)
        self.assertTrue(self.pieces())

    def test_a_song_that_is_gone_and_stop(self):
        spec = self.music(self.edit(("m1", 0, 10)), 3000)
        gone = dict(spec, music=dict(spec["music"], files=[dict(spec["music"]["files"][0], path="weg.mp3")]))
        res = cr.ClipRender(self.src, gone).run()
        self.assertIn("weg.mp3", res.error)
        self.assertFalse(os.path.exists(cr.clips_dir(self.src)))                          # said before anything was encoded
        long = self.path("long.flac")
        ff("-f", "lavfi", "-i", "anoisesrc=c=pink:a=0.2:d=1500:r=44100", "-c:a", "flac", "-compression_level", "0", long)
        spec = me.add(self.edit(("m1", 0, 10)), self.src, [mr.probe_song(long)]).spec
        r = cr.ClipRender(self.src, spec)
        threading.Timer(0.7, r.stop).start()
        began = time.monotonic()
        res = r.run()
        self.assertTrue(res.stopped, res.error)
        self.assertLess(time.monotonic() - began, 3)
        os.remove(long)

    def test_draft_uses_the_same_pieces(self):
        spec = self.music(self.edit(("m1", 0, 10)), 3000)
        self.render(spec)
        had = self.pieces()
        self.render(spec, quality="draft")
        self.assertEqual(self.pieces(), had)


class Many(Folder):
    def test_60_songs(self):
        kinds = [self.song(f"k{k}.mp3", f"anoisesrc=c=pink:a=0.{2 + k % 5}:d={60 + k}:r=44100:seed={k}", "-b:a", "128k")["path"] for k in range(7)]
        songs = [mr.probe_song(shutil.copy(kinds[k % 7], os.path.join(self.dir, f"{k:02d}.mp3"))) for k in range(60)]
        spec = me.settle(me.add(cs.default_edit(), self.video, songs).spec, crossfade=2.0).spec
        began = time.monotonic()
        spec = dict(spec, music=mr.complete(spec["music"], self.video))
        measured = time.monotonic()
        total = 3600.0
        row = mu.pieces(mu.Playlist(spec["music"], total))
        made = mr.make(row, self.video)
        done = time.monotonic()
        size = sum(os.path.getsize(os.path.join(mr.folder_of(self.video), p.name)) for p in row) / 1e6
        got = subprocess.run([ffmpeg_path(), "-v", "error", *mr.Bed(row, mr.folder_of(self.video), 0, round(total * R), [(0.0, 0.0)]).input(self.dir),
                              "-f", "s16le", "-ac", "1", "-ar", "8000", "-"], cwd=self.dir, capture_output=True, creationflags=NOWIN)
        self.assertEqual((got.returncode, got.stderr), (0, b""))
        self.assertAlmostEqual(len(got.stdout) / 2 / 8000, total, delta=0.01)
        spec = me.set_gain(spec, "a30", -3).spec
        again = mr.make(mu.pieces(mu.Playlist(spec["music"], total)), self.video)
        last = time.monotonic()
        self.assertEqual(again, 3)
        print(f"\n60 songs, 1 h: measured in {measured - began:.1f} s, {made} pieces in {done - measured:.1f} s, {size:.0f} MB; one other gain {last - done:.1f} s with the joining")


if __name__ == "__main__":
    unittest.main()
