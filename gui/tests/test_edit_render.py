"""Edits of version 1 through the render of today, with REAL ffmpeg: converted (core/clipspec.py), rendered (core/clip_render.py)
and compared with what version 1 meant (core/timemap.py). Every source frame carries its own number (16 black / white bars),
so a rendered file tells which source frame stands at which output frame. No tkinter."""
import array
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipspec as cs, edit_render as er, editspec as es, vo_record as vr, voiceover as vo  # noqa: E402
from core.media import format_duration as fd  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
W, H, FPS, RATE = 320, 180, 30, 44100


def ff(*args, cwd=None):
    r = subprocess.run([ffmpeg_path(), "-v", "error", "-y", *args], capture_output=True, creationflags=NOWIN, cwd=cwd)
    if r.returncode:
        raise AssertionError(r.stderr.decode("utf-8", "replace")[-800:])
    return r.stdout


def make_source(path, seconds, audio=True, extra=()):
    """Bars in the top 40 rows = the frame number; grey below. Sound: 440 Hz."""
    ff("-f", "lavfi", "-i", f"color=gray:s={W}x{H}:r={FPS}:d={seconds},format=gray,"
       f"geq=lum='if(lt(Y,40),if(mod(floor(N/pow(2,floor(X/20))),2),235,16),128)'",
       *(["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={RATE}:duration={seconds}"] if audio else []),
       "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", *extra, path)


def frame_numbers(path):
    raw = ff("-i", path, "-an", "-vf", "crop=320:20:0:10,scale=16:1:flags=area,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-")
    return [sum((raw[i + b] > 125) << b for b in range(16)) for i in range(0, len(raw), 16)]


def levels(path, x, y, w=8, h=8):
    """Mean brightness of a small area, one value per frame."""
    return list(ff("-i", path, "-an", "-vf", f"crop={w}:{h}:{x}:{y},scale=1:1:flags=area,format=gray", "-fps_mode", "passthrough", "-f",
                   "rawvideo", "-"))


def samples(path):
    a = array.array("h")
    a.frombytes(ff("-i", path, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"))
    return a


def loud(a, t0, t1, limit=300):
    """Share of 5 ms windows in [t0, t1) whose peak is above `limit`."""
    win = RATE // 200
    ks = range(int(t0 * RATE), int(t1 * RATE) - win, win)
    return sum(max(map(abs, a[k:k + win])) > limit for k in ks) / max(len(ks), 1)


def onset(a, t0, t1, limit=1500):
    return next((k / RATE for k in range(int(t0 * RATE), int(t1 * RATE)) if abs(a[k]) > limit), None)


def rng(track, *spans):
    return [{"id": f"{es.PREFIX[track]}{i + 1}", "start": fd(s), "end": fd(e)} for i, (s, e) in enumerate(spans)]


def edit(**kw):
    return dict(es.default_edit(), **kw)


def renderer(path, spec, **kw):
    return cr.ClipRender(path, cs.convert(spec, cr.probe_media(path))[0], **kw)


def clips(path, quality="full"):
    return sorted(n for n in os.listdir(cr.clips_dir(path)) if n.startswith(quality + "-"))


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Base(unittest.TestCase):
    SECONDS = 40

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "it's a [test], 100%.mp4")     # a name every escape rule must survive
        make_source(cls.src, cls.SECONDS)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        import shutil
        shutil.rmtree(es.work_dir(self.src), ignore_errors=True)

    def render(self, spec, quality="full", **kw):
        r = renderer(self.src, spec, quality=quality, **kw)
        res = r.run()
        self.assertEqual(res.error, "")
        return res

    def tmap(self, spec):
        s = er.probe(self.src)
        return es.time_map(spec, s.fps, s.duration)

    def add_cue(self, spec, cid, start, seconds, freq=1500):
        """A cue with a finished take: a tone that starts at once."""
        home = es.voice_home(self.src)
        name = vo.take_file_name(cid, "t1")
        os.makedirs(vo.rec_dir(home), exist_ok=True)
        ff("-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={seconds}", "-af", "volume=4", "-c:a", "flac",
           vr.take_path(home, name))
        cue = vo.new_cue(cid, fd(start), "teks")
        cue["takes"], cue["take"] = [{"id": "t1", "file": name, "duration": float(seconds), "onset": 0.0,
                                      "speech_end": float(seconds), "text_hash": "", "created": ""}], "t1"
        spec["voice"]["cues"].append(cue)


class Drift(Base):
    SECONDS = 120

    def many_cuts(self):
        """60 parts: a cut or a 3x part about every 2 s, borders anywhere (not on frames)."""
        rnd, rem, fast, t = random.Random(3), [], [], 0.7
        while t < self.SECONDS - 3:
            length = rnd.uniform(0.21, 1.1)
            (rem if rnd.random() < 0.6 else fast).append((round(t, 3), round(t + length, 3)))
            t += length + rnd.uniform(0.3, 1.2)
        return edit(remove=rng("remove", *rem), fast=rng("fast", *fast))

    def test_no_drift_with_many_cuts(self):
        spec = self.many_cuts()
        m = self.tmap(spec)
        self.assertGreater(len(m.pieces), 100)
        res = self.render(spec)
        got = frame_numbers(res.output)
        want = [p.a + (int(j * m.factor + 1e-9) if p.fast else j) for p in m.pieces for j in range(p.n)]
        self.assertEqual(len(got), m.output_frames)
        self.assertEqual(got, want)                          # every single frame, to the very end
        for t in (10.0, 60.0, 110.0):                        # what the timeline says = what the file shows
            if not m.is_removed(t):
                self.assertLessEqual(abs(got[int(m.to_output(t) * FPS + 1e-6)] - t * FPS), m.factor)
        self.assertAlmostEqual(vo.audio_duration(res.output), m.output_length, delta=0.05)
        self.assertAlmostEqual(len(samples(res.output)) / RATE, m.output_length, delta=0.05)


class Picture(Base):
    def test_overlay_time_and_place_after_a_cut_and_speed(self):
        blur = {"id": "o1", "type": "blur", "x": 100, "y": 100, "w": 60, "h": 40, "start": fd(16), "end": fd(17)}
        png = os.path.join(self.tmp.name, "a, b'c.png")
        ff("-f", "lavfi", "-i", "color=white:s=40x20", "-frames:v", "1", "-update", "1", png)
        img = {"id": "o2", "type": "image", "path": png, "x": 200, "y": 60, "w": 80, "start": fd(21), "end": fd(27)}
        text = {"id": "o3", "type": "text", "text": "100%\\ 'x'\ndua", "x": 10, "y": 60, "size": 20, "color": "black",
                "bg": "white", "start": fd(30), "end": fd(32)}
        gone = {"id": "o4", "type": "image", "path": png, "x": 0, "y": 100, "start": fd(11), "end": fd(14)}
        spec = edit(remove=rng("remove", (10, 15)), fast=rng("fast", (20, 29)), overlay=[blur, img, text, gone])
        m = self.tmap(spec)
        out = self.render(spec).output
        shown = [k for k, v in enumerate(levels(out, 204, 64)) if v > 200]
        self.assertEqual((shown[0], shown[-1] + 1), (round(m.to_output(21) * FPS), round(m.to_output(27) * FPS)))
        self.assertEqual(len(shown), shown[-1] + 1 - shown[0])
        self.assertEqual(shown[0], round((15 + 1 / 3) * FPS))        # 21 s - 5 removed - 2/3 saved in the 3x part
        self.assertLess(max(levels(out, 190, 64)[k] for k in shown), 160)          # not left of x = 200 ...
        self.assertLess(max(levels(out, 284, 64)[k] for k in shown), 160)          # ... nor right of 280
        self.assertLess(max(levels(out, 204, 104)[k] for k in shown), 160)         # 80 wide -> 40 high
        shown = [k for k, v in enumerate(levels(out, 12, 62, 4, 4)) if v > 200]
        self.assertEqual((shown[0], shown[-1] + 1), (round(m.to_output(30) * FPS), round(m.to_output(32) * FPS)))
        self.assertLess(max(levels(out, 4, 110)), 160)                              # the removed one never shows

    def test_blur_hides_what_is_under_it(self):
        """Blur over the bars: they lose their contrast only while it is on."""
        blur = {"id": "o1", "type": "blur", "x": 0, "y": 0, "w": 320, "h": 40, "strength": 20, "start": fd(8), "end": fd(9)}
        spec = edit(remove=rng("remove", (2, 4), (12, 40)), overlay=[blur])
        out = self.render(spec).output
        bars = [ff("-i", out, "-ss", str(t), "-frames:v", "1", "-vf", "crop=320:4:0:18,scale=320:1,format=gray", "-f", "rawvideo", "-")
                for t in (5.9, 6.1, 6.9, 7.1)]
        spread = [max(abs(b[i + 4] - b[i]) for i in range(0, 316)) for b in bars]
        self.assertTrue(spread[0] > 180 and spread[3] > 180 and spread[1] < 60 and spread[2] < 60, spread)

    def test_draft_is_480p_and_keeps_the_full_picture(self):
        spec = edit(remove=rng("remove", (5, 39)))
        self.render(spec)
        res = self.render(spec, "draft")
        self.assertTrue(res.output.endswith("_edit_draft.mp4"))
        self.assertEqual((er.probe(res.output).width, er.probe(res.output).height), (320, 180))     # never scaled up
        self.assertEqual((len(clips(self.src)), len(clips(self.src, "draft"))), (2, 2))
        self.assertEqual(self.render(spec).picture, "reused")

    def test_only_what_the_edit_uses_is_kept(self):
        self.render(edit(remove=rng("remove", (5, 39))))
        first = clips(self.src)
        old = os.path.join(es.work_dir(self.src), "picture-0123456789abcdef.mp4")          # left by version 1
        open(old, "w").close()
        self.render(edit(remove=rng("remove", (6, 39))))
        self.assertEqual((len(clips(self.src)), len(set(first) & set(clips(self.src)))), (2, 1))       # the last second is the same
        self.assertFalse(os.path.exists(old))


class Sound(Base):
    def test_voice_starts_where_the_timeline_says_and_mutes_only_under_it(self):
        spec = edit(remove=rng("remove", (10, 14), (33, 38)), fast=rng("fast", (18, 27)), fast_audio="keep")
        for cid, start, sec in (("c1", 5, 2), ("c2", 15, 1.5), ("c3", 21, 3), ("c4", 30, 1.2)):
            self.add_cue(spec, cid, start, sec)
        m = self.tmap(spec)
        res = self.render(spec)
        voice = os.path.join(es.work_dir(self.src), next(n for n in os.listdir(es.work_dir(self.src)) if n.startswith("voice-") and n.endswith(".flac")))
        v = samples(voice)
        for c, sec in zip(spec["voice"]["cues"], (2, 1.5, 3, 1.2)):
            at = m.to_output(vo.time_or_none(c["start"]))
            self.assertAlmostEqual(onset(v, at - 1, at + 1), at, delta=0.005)
        tone = os.path.join(self.tmp.name, "orig.wav")       # what is left of the original (440 Hz) under / around the cues
        ff("-i", res.output, "-vn", "-af", "lowpass=f=700,lowpass=f=700,lowpass=f=700", "-ar", str(RATE), "-ac", "1", tone)
        a = samples(tone)
        for c, sec in zip(spec["voice"]["cues"], (2, 1.5, 3, 1.2)):
            at = m.to_output(vo.time_or_none(c["start"]))
            self.assertLess(loud(a, at + 0.05, at + sec - 0.05), 0.02)
            self.assertGreater(loud(a, at - 0.6, at - 0.03), 0.98)
            self.assertGreater(loud(a, at + sec + 0.03, at + sec + 0.6), 0.98)
        f = os.path.join(self.tmp.name, "voice.wav")         # the voice (1500 Hz) in the file itself, AAC included
        ff("-i", res.output, "-vn", "-af", "highpass=f=1200,highpass=f=1200,highpass=f=1200", "-ar", str(RATE), "-ac", "1", f)
        for c in spec["voice"]["cues"]:
            at = m.to_output(vo.time_or_none(c["start"]))
            self.assertAlmostEqual(onset(samples(f), at - 0.5, at + 1), at, delta=0.03)

    def test_keep_plays_both(self):
        spec = edit(remove=rng("remove", (10, 39)), original="keep")
        self.add_cue(spec, "c1", 2, 3)
        out = self.render(spec).output
        tone = os.path.join(self.tmp.name, "k.wav")
        ff("-i", out, "-vn", "-af", "lowpass=f=700,lowpass=f=700,lowpass=f=700", "-ar", str(RATE), "-ac", "1", tone)
        self.assertGreater(loud(samples(tone), 0.2, 10.5), 0.98)

    def test_changed_narration_does_not_encode_the_picture_again(self):
        spec = edit(remove=rng("remove", (5, 30)), overlay=[{"id": "o1", "type": "text", "text": "a", "x": 5, "y": 60,
                                                             "start": fd(1), "end": fd(3)}])
        self.add_cue(spec, "c1", 2, 1)
        first = self.render(spec)
        made = {n: os.stat(os.path.join(cr.clips_dir(self.src), n)).st_mtime_ns for n in clips(self.src)}
        hashed = ff("-i", first.output, "-map", "0:v", "-c", "copy", "-f", "md5", "-")
        self.add_cue(spec, "c2", 32, 1)
        spec["original"] = "keep"
        second = self.render(spec)
        self.assertEqual((first.picture, second.picture), ("made", "reused"))
        self.assertEqual({n: os.stat(os.path.join(cr.clips_dir(self.src), n)).st_mtime_ns for n in clips(self.src)}, made)
        self.assertEqual(ff("-i", second.output, "-map", "0:v", "-c", "copy", "-f", "md5", "-"), hashed)
        spec["overlay"][0]["text"] = "b"
        self.assertEqual(self.render(spec).picture, "made")

    def test_voice_only_copies_the_source_video(self):
        spec = edit()
        self.add_cue(spec, "c1", 3, 1)
        res = self.render(spec)
        self.assertEqual(res.picture, "copied")
        same = [ff("-i", p, "-map", "0:v", "-c", "copy", "-bsf:v", "h264_mp4toannexb", "-f", "md5", "-") for p in (self.src, res.output)]
        self.assertEqual(same[0], same[1])
        self.assertAlmostEqual(vo.audio_duration(res.output), self.SECONDS, delta=0.05)

    def test_cue_without_audio_is_reported(self):
        spec = edit(remove=rng("remove", (5, 39)))
        spec["voice"]["cues"].append(vo.new_cue("c1", fd(2), "belum direkam"))
        self.assertEqual(self.render(spec).skipped, ("Cue 1: not recorded",))


class Trouble(Base):
    def test_stop_leaves_nothing_half_done(self):
        spec = edit(fast=rng("fast", (1, 2)))
        seen = threading.Event()
        r = renderer(self.src, spec, on_progress=lambda s, f: f > 0 and seen.set())
        if os.path.exists(r.output):
            os.remove(r.output)
        box = []
        t = threading.Thread(target=lambda: box.append(r.run()))
        t.start()
        self.assertTrue(seen.wait(20))
        r.stop()
        t.join(10)
        self.assertTrue(box and box[0].stopped and not box[0].ok)
        self.assertFalse(os.path.exists(r.output))
        self.assertEqual([n for _, _, names in os.walk(es.work_dir(self.src)) for n in names if n.endswith(".part") or n.startswith("voice-")], [])

    def test_errors_are_said(self):
        res = renderer(self.src, edit(remove=rng("remove", (0, 200)))).run()
        self.assertIn("everything is removed", res.error)
        res = renderer(self.src, edit(), output=self.src).run()
        self.assertIn("must not be", res.error)
        with open(er.default_output(self.src), "wb") as f:         # open in a player that locks it
            import msvcrt
            f.write(b"x")
            f.flush()
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            res = renderer(self.src, edit(remove=rng("remove", (3, 39)))).run()
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        self.assertIn("open in a player", res.error)

    def test_silent_vfr_and_rotated_sources(self):
        quiet = os.path.join(self.tmp.name, "quiet.mp4")
        make_source(quiet, 6, audio=False)
        vfr = os.path.join(self.tmp.name, "vfr.mkv")           # drops 2 of 3 frames in the middle, 1 ms time stamps
        ff("-i", quiet, "-vf", "select='if(between(n,60,120),not(mod(n,3)),1)'", "-fps_mode", "vfr", "-c:v", "libx264", "-preset", "ultrafast", vfr)
        for path in (quiet, vfr):
            res = renderer(path, edit(remove=rng("remove", (1, 2)), fast=rng("fast", (3, 4)))).run()
            self.assertEqual(res.error, "")
            nums = frame_numbers(res.output)
            self.assertEqual(len(nums), 30 + 30 + 10 + 60)
            self.assertEqual((nums[29], nums[-1]), (29, 179))
            self.assertFalse(er.probe(res.output).has_audio)
        turned = os.path.join(self.tmp.name, "turned.mp4")
        ff("-display_rotation", "90", "-i", quiet, "-c", "copy", turned)
        s = er.probe(turned)
        self.assertEqual((s.width, s.height, s.rotation), (180, 320, 270))
        res = renderer(turned, edit(remove=rng("remove", (1, 5)))).run()
        self.assertEqual((res.error, er.probe(res.output).width, er.probe(res.output).height), ("", 180, 320))


class Pure(unittest.TestCase):
    def test_pick_fps(self):
        self.assertEqual(er.pick_fps("30/1", "2650/100"), 30)
        self.assertEqual(er.pick_fps("1000/1", "2650/100"), 26)
        self.assertEqual(er.pick_fps("90000/1", "30000/1001"), 30)
        self.assertEqual(er.pick_fps("60/1", "60/1"), 60)
        self.assertEqual(er.pick_fps("0/0", "0/0"), 30)

    def test_spans_join(self):
        p = [vo.Placement("a", 1, 2), vo.Placement("b", 2.5, 1), vo.Placement("c", 9, 5)]
        self.assertEqual(er.cue_spans(p, 10), [(1, 3.5), (9, 10)])

    def test_not_a_video(self):
        with self.assertRaises(er.RenderError):
            er.probe(__file__)


if __name__ == "__main__":
    unittest.main()
