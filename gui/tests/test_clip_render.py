"""The render of an edit made of clips with REAL ffmpeg (core/clip_render.py), and its clip list in the real mpv. Every source
frame carries its number (16 bars), so the finished file tells which frame of which file stands where."""
import array
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipedit as ce, clipspec as cs, edit_render as er, editspec as v1  # noqa: E402
from core import sequence as sq, vo_record as vr, voiceover as vo  # noqa: E402
from core.media import format_duration as fd  # noqa: E402
from core.paths import ffmpeg_path, ffprobe_path, mpv_path  # noqa: E402
from tests.test_edit_render import NOWIN, RATE, ff, loud, onset, samples  # noqa: E402

W, H = 320, 180
STRIPES = (100, 120, 60, 40)            # x, y, w, h: a place with contrast (4 px stripes), to see a blur on


def make(path, seconds, w=W, h=H, fps=30, audio=440, rate=RATE, late=0.0, video=("-c:v", "libx264", "-preset", "ultrafast", "-crf", "12"),
         turn=False, extra=()):
    """Top 2/9 of the picture: the frame number. Below 1/2: stripes. late: the first frame comes that much after the sound."""
    k = w / W
    picture = (f"color=gray:s={w}x{h}:r={fps}:d={seconds},format=gray,geq=lum='if(lt(Y,{h * 2 // 9}),if(mod(floor(N/pow(2,floor(X/{w / 16}))),2),"
               f"235,16),if(gt(Y,{h // 2}),if(mod(floor(X/{4 * k}),2),200,60),128))'" + (",transpose=clock" if turn else ""))
    ff(*(["-itsoffset", str(late)] if late else []), "-f", "lavfi", "-i", picture,
       *(["-f", "lavfi", "-i", f"sine=frequency={audio}:sample_rate={rate}:duration={seconds}"] if audio else []),
       *video, *(() if "-pix_fmt" in video else ("-pix_fmt", "yuv420p")), "-c:a", "aac", *extra, path)


def numbers(path, box=(W, H, 0, 0)):
    w, h, x, y = box
    raw = ff("-i", path, "-an", "-vf", f"crop={w}:{h // 9}:{x}:{y + h // 18},scale=16:1:flags=area,format=gray", "-fps_mode", "passthrough",
             "-f", "rawvideo", "-")
    return [sum((raw[i + b] > 125) << b for b in range(16)) for i in range(0, len(raw), 16)]


def contrast(path):
    """Per frame: how much the stripes stand out (sharp: 100 and more, blurred: hardly anything)."""
    x, y, w, h = STRIPES
    raw = ff("-i", path, "-an", "-vf", f"crop={w - 20}:2:{x + 10}:{y + h // 2},format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-")
    return [max(raw[i:i + w - 20]) - min(raw[i:i + w - 20]) for i in range(0, len(raw), 2 * (w - 20))]


def stamps(path):
    """Time stamps of a file's frames, from the container's start."""
    out = subprocess.run([ffprobe_path(), "-v", "error", "-select_streams", "v:0", "-show_entries", "format=start_time:frame=pts_time", "-of", "json",
                          path], capture_output=True, creationflags=NOWIN)
    data = json.loads(out.stdout)
    return [float(f["pts_time"]) - float(data["format"]["start_time"]) for f in data["frames"]]


def packets(path):
    out = subprocess.run([ffprobe_path(), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts,dts", "-of", "csv=p=0", path],
                         capture_output=True, text=True, creationflags=NOWIN).stdout
    return [tuple(int(x) for x in ln.split(",")[:2]) for ln in out.split()]


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Base(unittest.TestCase):
    SECONDS = 30

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = os.path.join(cls.tmp.name, "it's a [test]; 100%, é.mp4")
        make(cls.src, cls.SECONDS, late=0.023)          # like the real recordings
        cls.main = cr.probe_media(cls.src)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        shutil.rmtree(cs.work_dir(self.src), ignore_errors=True)
        self.media = {"m1": self.main}

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def seq(self, spec):
        return cs.sequence_of(spec, self.media)

    def edit(self, *clips):
        spec = cs.default_edit()
        spec["clips"] = [{"id": f"v{k}", "file": c[0], "in": c[1], "out": c[2], "speed": float(c[3]) if len(c) > 3 else 1.0}
                         for k, c in enumerate(clips, 1)]
        spec["files"] += [{"id": k, "path": cs.store_path(self.src, m.path), "source": None} for k, m in self.media.items() if k != "m1"]
        return spec

    def render(self, spec, **kw):
        res = cr.ClipRender(self.src, spec, **kw).run()
        self.assertEqual(res.error, "")
        self.assertTrue(res.ok)
        return res

    def clip_files(self):
        return sorted(os.listdir(cr.clips_dir(self.src)))

    def add_cue(self, spec, t, seconds, freq=1500):
        res, cid = ce.add_cue(spec, self.seq(spec), t, "teks")
        home, name = cs.voice_home(self.src), vo.take_file_name(cid, "t1")
        os.makedirs(vo.rec_dir(home), exist_ok=True)
        ff("-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={seconds}", "-af", "volume=4", "-c:a", "flac", vr.take_path(home, name))
        take = {"id": "t1", "file": name, "duration": float(seconds), "onset": 0.0, "speech_end": float(seconds), "text_hash": "", "created": ""}
        res.spec["voice"]["cues"] = vo.with_take(res.spec["voice"]["cues"], cid, take)
        return res.spec


class ManyClips(Base):
    SECONDS = 60

    def test_130_clips_of_seven_kinds_of_files(self):
        make(self.path("b.mp4"), 20, 640, 480, 25, rate=48000)
        make(self.path("quiet.mp4"), 12, 640, 360, 60, audio=0)
        make(self.path("side.mp4"), 12, turn=True)
        ff("-display_rotation", "90", "-i", self.path("side.mp4"), "-c", "copy", self.path("turned.mp4"))
        # drops 2 of 3 frames for 3 s, all of them for 3 s; time stamps of 1 ms
        ff("-i", self.src, "-t", "18", "-vf", "select='if(between(n,60,149),not(mod(n,3)),not(between(n,240,329)))'", "-fps_mode", "vfr", "-c:v",
           "libx264", "-preset", "ultrafast", "-crf", "12", "-c:a", "copy", self.path("vfr.mkv"))
        make(self.path("hevc.mp4"), 20, video=("-c:v", "libx265", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p10le", "-x265-params",
                                               "log-level=error:keyint=90:min-keyint=90:bframes=4:open-gop=1", "-tag:v", "hvc1"))
        make(self.path("ntsc.mp4"), 12, fps="30000/1001")
        for k, name in enumerate(("b.mp4", "quiet.mp4", "turned.mp4", "vfr.mkv", "hevc.mp4", "ntsc.mp4"), 2):
            self.media[f"m{k}"] = cr.probe_media(self.path(name))
        self.assertEqual((self.media["m4"].rotation, self.media["m4"].width, self.media["m3"].has_audio, self.media["m6"].codec), (270, 320, False, "hevc"))
        self.assertEqual(cr.fit_box(self.media["m2"], self.main), (240, 180, 40, 0))

        rnd, clips = random.Random(7), []
        for k in range(120):
            f = rnd.choice(["m1"] * 3 + list(self.media))
            m, speed = self.media[f], rnd.choice((1, 1, 1, 3, 2, 1.25))
            a = m.snap(rnd.uniform(0, m.end - 3))
            clips.append((f, a, m.snap(a + rnd.uniform(0.1, 0.9) * speed), speed))
        clips += clips[:10]                                                    # used twice
        clips += [("m1", self.main.snap(9), self.main.snap(9) + 1 / 30), ("m5", 7.0, 12.0), ("m1", self.main.end - 0.5, self.main.end)]
        spec = self.edit(*clips)
        seq = self.seq(spec)
        res = self.render(spec)
        self.assertEqual((res.reused, res.encoded), (10, 123))

        real = {f: (stamps(m.path), numbers(m.path) if f != "m2" else numbers(m.path, (640, 480, 0, 0))) if f not in ("m3",)
                else (stamps(m.path), numbers(m.path, (640, 360, 0, 0))) for f, m in self.media.items()}
        got = {box: numbers(res.output, box) for box in {cr.fit_box(m, self.main) for m in self.media.values()}}
        want, have = [], []
        for p in seq.items:
            m, (times, nums) = self.media[p.clip.file], real[p.clip.file]
            for j in range(p.n):
                t = p.clip.start + j * p.clip.speed / 30 + seq.slack(p.clip.file)
                want.append((p.clip.id, p.clip.file, j, nums[max(sum(x <= t for x in times) - 1, 0)]))
                have.append((p.clip.id, p.clip.file, j, got[cr.fit_box(m, self.main)][p.out + j]))
        self.assertEqual(len(got[W, H, 0, 0]), seq.frames)
        self.assertEqual([(w, h) for w, h in zip(want, have) if w != h], [])          # every single frame, to the very end
        ticks = packets(res.output)
        pts = sorted(p for p, _ in ticks)
        self.assertEqual({b - a for a, b in zip(pts, pts[1:])}, {512})
        self.assertTrue(all(b[1] > a[1] for a, b in zip(ticks, ticks[1:])))
        self.assertAlmostEqual(vo.audio_duration(res.output), seq.length, delta=0.03)
        self.assertAlmostEqual(len(samples(res.output)) / RATE, seq.length, delta=0.03)
        out = er.probe(res.output)
        self.assertEqual((out.width, out.height, out.fps), (W, H, 30))


class Cache(Base):
    SECONDS = 12

    def test_order_copy_and_narration_encode_nothing_one_changed_clip_one(self):
        spec = cs.default_edit()
        for t in (2, 4, 6, 8, 10):
            spec = ce.split(spec, self.seq(spec), t).spec
        spec = ce.add_overlay(spec, self.seq(spec), dict(zip("xywh", STRIPES), type="blur"), 3, 5)[0].spec
        first = self.render(spec)
        self.assertEqual((first.picture, first.encoded, first.reused), ("made", 6, 0))
        kept = {n: os.stat(os.path.join(cr.clips_dir(self.src), n)).st_mtime_ns for n in self.clip_files()}

        spec = ce.move(spec, self.seq(spec), ["v5", "v2"], 0).spec                     # another order
        res = self.render(spec)
        self.assertEqual((res.picture, res.encoded, res.reused), ("reused", 0, 6))
        spec = ce.copy(spec, self.seq(spec), ["v2", "v3"]).spec                        # copies, with their blur
        self.assertEqual((self.render(spec).encoded, len(self.clip_files())), (0, 6))
        spec = self.add_cue(spec, 3, 1)                                                # narration
        self.assertEqual(self.render(spec).encoded, 0)
        self.assertEqual({n: os.stat(os.path.join(cr.clips_dir(self.src), n)).st_mtime_ns for n in self.clip_files()}, kept)

        spec = ce.trim(spec, self.seq(spec), "v6", "out", 11).spec                     # one clip
        self.assertEqual(self.render(spec).encoded, 1)
        self.assertEqual(len(self.clip_files()), 6)                                    # the old one is gone
        spec = ce.set_speed(spec, self.seq(spec), "v1", 2).spec
        self.assertEqual(self.render(spec).encoded, 1)
        gone = os.path.join(cr.clips_dir(self.src), self.clip_files()[0])
        with open(gone, "r+b") as f:                                                   # a damaged file is made again
            f.truncate(os.path.getsize(gone) // 2)
        self.assertEqual(self.render(spec).encoded, 1)
        self.assertTrue(self.render(spec, quality="draft").output.endswith("_edit_draft.mp4"))
        self.assertEqual(self.render(spec).encoded, 0)                                 # a draft leaves the full clips alone

class Copied(Base):
    SECONDS = 8

    def test_untouched_video_is_copied(self):
        for spec in (cs.default_edit(), self.edit(("m1", 0.0, self.main.end))):
            res = self.render(self.add_cue(spec, 3, 1))
            self.assertEqual((res.picture, res.encoded), ("copied", 0))
            same = [ff("-i", p, "-map", "0:v", "-c", "copy", "-bsf:v", "h264_mp4toannexb", "-f", "md5", "-") for p in (self.src, res.output)]
            self.assertEqual(same[0], same[1])

class Stopping(Base):
    def test_stop_keeps_the_finished_clips(self):
        spec = cs.default_edit()
        for t in range(2, 30, 2):
            spec = ce.split(spec, self.seq(spec), t).spec
        half, box = threading.Event(), []
        r = cr.ClipRender(self.src, spec, output=self.path("stopped.mp4"), on_progress=lambda s, f: f > 0.4 and half.set())
        t = threading.Thread(target=lambda: box.append(r.run()))
        t.start()
        self.assertTrue(half.wait(60))
        r.stop()
        t.join(10)
        self.assertTrue(box and box[0].stopped and not box[0].ok and not box[0].error)
        self.assertFalse(os.path.exists(r.output) or os.path.exists(r.output + ".part"))
        done = self.clip_files()
        self.assertTrue(4 <= len(done) < 15 and all(n.endswith(".mp4") for n in done), done)
        res = self.render(spec)
        self.assertEqual((res.reused, res.encoded), (len(done), 15 - len(done)))

    def test_stop_during_the_sound(self):
        spec, seen, box = self.edit(("m1", 0.0, 10)), threading.Event(), []
        self.render(spec)
        r = cr.ClipRender(self.src, spec, output=self.path("s.mp4"), on_progress=lambda s, f: (s, f > 0.1) == ("voice", True) and (seen.set(), r.stop()))
        res = r.run()
        self.assertTrue(seen.is_set() and res.stopped, res)
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.startswith("s.mp4")], [])


class Content(Base):
    def test_blur_stays_on_its_content(self):
        """Blur on 8-14 s, then split inside it, moved, copied, trimmed, sped up: blurred is exactly what shows 8-14 s."""
        spec = ce.add_overlay(cs.default_edit(), self.seq(cs.default_edit()), dict(zip("xywh", STRIPES), type="blur", strength=20), 8, 14)[0].spec
        for t in (6, 10.5, 13, 20):
            spec = ce.split(spec, self.seq(spec), t).spec
        spec = ce.move(spec, self.seq(spec), ["v3"], 0).spec
        spec = ce.copy(spec, self.seq(spec), ["v2", "v4"]).spec
        spec = ce.copy(spec, self.seq(spec), ["v3"], 9.3).spec
        spec = ce.set_speed(spec, self.seq(spec), "v2", 3).spec
        spec = ce.trim(spec, self.seq(spec), "v4", "in", 11.2).spec            # pulled out over blurred material
        out = self.render(spec).output
        nums, seen = numbers(out), contrast(out)
        self.assertEqual(len(nums), self.seq(spec).frames)
        self.assertGreater(len(nums), 1000)
        first, last = 8 * 30 - 1, 14 * 30 - 1                                  # frame n is stamped n / 30 + 0.023
        wrong = [(k, n, c) for k, (n, c) in enumerate(zip(nums, seen)) if (c < 60) != (first <= n < last)]
        self.assertEqual(wrong, [])
        self.assertGreater(sum(first <= n < last for n in nums), 300)

    def test_text_and_image_on_exact_frames(self):
        png = self.path("a, b'c.png")
        ff("-f", "lavfi", "-i", "color=white:s=40x20", "-frames:v", "1", "-update", "1", png)
        spec = self.edit(("m1", self.main.snap(20), self.main.snap(23)), ("m1", self.main.snap(3), self.main.snap(12), 3), ("m1", 1, 4))
        s = self.seq(spec)
        spec = ce.add_overlay(spec, s, {"type": "image", "path": png, "x": 200, "y": 50, "w": 60}, 2.5, 7.1)[0].spec
        spec = ce.add_overlay(spec, s, {"type": "text", "text": "100%\\ 'x'\ndua", "x": 10, "y": 45, "size": 16, "color": "white", "bg": "white"}, 4, 5)[0].spec
        out = self.render(spec).output
        for x, y, a, b in ((210, 60, 75, 213), (14, 50, 120, 150)):
            level = list(ff("-i", out, "-an", "-vf", f"crop=8:8:{x}:{y},scale=1:1:flags=area,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"))
            self.assertEqual([k for k, v in enumerate(level) if v > 200], list(range(a, b)))

    def test_same_as_version_1(self):
        """A converted edit gives the frames and the length version 1 meant, and its sound everywhere."""
        rows = lambda p, *t: [{"id": f"{p}{k}", "start": fd(a), "end": fd(b)} for k, (a, b) in enumerate(t, 1)]       # noqa: E731
        old = dict(v1.default_edit(), remove=rows("r", (2.02, 4.51), (11, 12.3)), fast=rows("f", (6, 9.01), (20, 28)), fast_audio="keep")
        spec, _ = cs.convert(old, self.main)
        out = self.render(spec).output
        tmap = v1.time_map(old, self.main.fps, self.main.duration)
        self.assertGreater(len(tmap.pieces), 5)
        want = [p.a + (int(j * tmap.factor + 1e-9) if p.fast else j) for p in tmap.pieces for j in range(p.n)]
        self.assertEqual(numbers(out), [max(n - 1, 0) for n in want])                      # the picture of this file starts a frame late
        self.assertAlmostEqual(len(samples(out)) / RATE, tmap.output_length, delta=0.03)
        self.assertGreater(min(max(map(abs, samples(out)[t * RATE:t * RATE + 2000])) for t in range(1, int(tmap.output_length))), 1000)


class Sound(Base):
    def test_cues_start_where_computed_and_mute_only_under_them(self):
        spec = self.edit(("m1", 20, 26), ("m1", 3, 12, 3), ("m1", 5, 15))
        spec["fast_audio"] = "keep"
        for t, sec in ((2.017, 2), (7.533, 3), (14.001, 1.2)):
            spec = self.add_cue(spec, t, sec)
        spec = ce.move(ce.split(spec, self.seq(spec), 5).spec, self.seq(ce.split(spec, self.seq(spec), 5).spec), ["v1"], 4).spec       # cue 1 goes along
        s = self.seq(spec)
        starts = sorted(cs.cue_start(c, s) for c in spec["voice"]["cues"])
        self.assertAlmostEqual(starts[2], 14 + 2.017, delta=0.001)
        res = self.render(spec)
        voice = samples(os.path.join(cs.work_dir(self.src), next(n for n in os.listdir(cs.work_dir(self.src)) if n.startswith("voice-"))))
        final, orig = self.path("v.wav"), self.path("o.wav")
        ff("-i", res.output, "-vn", "-af", ",".join(["highpass=f=1200"] * 3), "-ar", str(RATE), "-ac", "1", final)
        ff("-i", res.output, "-vn", "-af", ",".join(["lowpass=f=700"] * 3), "-ar", str(RATE), "-ac", "1", orig)
        final, orig = samples(final), samples(orig)
        for c in spec["voice"]["cues"]:
            at, sec = cs.cue_start(c, s), c["takes"][0]["duration"]
            self.assertAlmostEqual(onset(voice, max(at - 0.5, 0), at + 1), at, delta=0.005)
            self.assertAlmostEqual(onset(final, max(at - 0.4, 0), at + 1), at, delta=0.03)
            self.assertLess(loud(orig, at + 0.05, at + sec - 0.05), 0.02)
            self.assertGreater(loud(orig, at - 0.3, at - 0.03), 0.95)
            self.assertGreater(loud(orig, at + sec + 0.03, at + sec + 0.3), 0.95)

    def raw(self, spec):
        r = cr.ClipRender(self.src, spec)
        r._log = subprocess.DEVNULL
        a = array.array("h")
        a.frombytes(b"".join(r._original(self.seq(spec), RATE)))
        return a[::2]

    def test_exact_to_the_sample(self):
        """A file whose samples count up: 120 clips, every one right, no drift; a split alone changes nothing."""
        mov = self.path("count.mov")
        ff("-f", "lavfi", "-i", "color=gray:s=64x36:r=30:d=40", "-f", "lavfi", "-i",
           f"aevalsrc='(mod(n,60000)-30000)/32768|(mod(n,60000)-30000)/32768':s={RATE}:d=40", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "pcm_s16le", mov)
        self.media["m2"] = m = cr.probe_media(mov)
        rnd = random.Random(2)
        clips = [("m2", a := m.snap(rnd.uniform(0, 38)), m.snap(a + rnd.uniform(0.1, 1.2))) for _ in range(120)]
        spec = self.edit(*clips)
        s, got = self.seq(spec), self.raw(spec)
        self.assertEqual(len(got), round(s.frames * RATE / 30))
        off = []
        for p in s.items:
            a, b = round(p.out * RATE / 30), round((p.out + p.n) * RATE / 30)
            for i in (a + 300, (a + b) // 2, b - 300):
                want = (round(p.clip.start * RATE) + i - a) % 60000 - 30000
                off.append(min(abs(got[i] - want), 60000 - abs(got[i] - want)))
        self.assertLessEqual(max(off), 3)
        for run in cr.sound_runs(s, RATE):                                        # faded at both ends
            self.assertLess(max(abs(got[run.first]), abs(got[run.last - 1])), 200)
        one = self.edit(("m2", 0.0, 30.0))
        whole = self.raw(one)
        for t in (3, 7.7, 21):
            one = ce.split(one, self.seq(one), t).spec
        self.assertEqual(self.raw(one), whole)

    def test_fast_sound_and_files_without_sound(self):
        make(self.path("q.mp4"), 5, audio=0)
        self.media["m2"] = cr.probe_media(self.path("q.mp4"))
        spec = self.edit(("m1", 0, 2), ("m1", 2, 18, 8), ("m2", 0, 2), ("m1", 4, 8, 2), ("m1", 10, 12))
        n = round(self.seq(spec).frames * RATE / 30)
        a = self.raw(spec)
        self.assertEqual(len(a), n)
        self.assertEqual([round(loud(a, t, t + 1.8)) for t in (0.1, 2.1, 4.1, 6.1, 8.1)], [1, 0, 0, 0, 1])
        spec["fast_audio"] = "keep"
        a = self.raw(spec)
        self.assertEqual(len(a), n)
        self.assertEqual([round(loud(a, t, t + 1.8)) for t in (0.1, 2.1, 4.1, 6.1, 8.1)], [1, 1, 0, 1, 1])
        for t in (2.5, 6.5):                                                    # still 440 Hz: faster, not higher
            part = a[int(t * RATE):int(t * RATE) + RATE]
            self.assertAlmostEqual(sum(x < 0 <= y for x, y in zip(part, part[1:])), 440, delta=6)
        silent = self.edit(("m2", 0, 2), ("m2", 1, 2))
        self.assertFalse(er.probe(self.render(silent).output).has_audio)


class Projects(Base):
    def test_other_rates_and_odd_sizes(self):
        """40 clips at 29.97 and at 60 fps, a frame size x264 cannot have: exact time stamps, every frame."""
        for fps, w, h in (("30000/1001", 321, 181), ("60", 320, 180)):
            with self.subTest(fps=fps):
                src = self.path(f"p{w}.mkv" if w == 321 else "p.mp4")
                make(src, 12, w, h, fps, video=("-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", *(("-pix_fmt", "yuv444p") if w == 321 else ())))
                m = cr.probe_media(src)
                rnd, spec = random.Random(4), cs.default_edit()
                spec["clips"] = [{"id": f"v{k}", "file": "m1", "in": (a := m.snap(rnd.uniform(0, 11))), "out": m.snap(a + rnd.uniform(0.05, 0.4)),
                                  "speed": 1.0} for k in range(1, 41)]
                res = cr.ClipRender(src, spec).run()
                self.assertEqual(res.error, "")
                seq = cs.sequence_of(spec, {"m1": m})
                got = numbers(res.output)
                self.assertEqual(got, [max(round((p.clip.start - m.first) * m.fps), 0) + j for p in seq.items for j in range(p.n)])
                pts = sorted(p for p, _ in packets(res.output))
                self.assertEqual({b - a for a, b in zip(pts, pts[1:])}, {cr.timescale(m.fps) * m.fps.denominator // m.fps.numerator})
                out = er.probe(res.output)
                self.assertEqual((out.width, out.height, out.fps), (320, 180, Fraction(fps)))

    def test_errors_are_said(self):
        gone = self.edit(("m1", 0, 1))
        gone["files"].append({"id": "m2", "path": "nope.mp4", "source": None})
        gone["clips"].append({"id": "v2", "file": "m2", "in": 0.0, "out": 1.0, "speed": 1.0})
        self.assertIn("nope.mp4", cr.ClipRender(self.src, gone).run().error)
        self.assertIn("everything is removed", cr.ClipRender(self.src, dict(cs.default_edit(), clips=[])).run().error)
        self.assertIn("source video", cr.ClipRender(self.src, self.edit(("m1", 0, 1)), output=self.src).run().error)
        shutil.copy(self.src, self.path("two.mp4"))
        self.media["m2"] = cr.probe_media(self.path("two.mp4"))
        self.assertIn("used in the edit", cr.ClipRender(self.src, self.edit(("m2", 0, 1)), output=self.path("two.mp4")).run().error)


@unittest.skipUnless(os.path.exists(mpv_path()), "bundled mpv missing")
class Player(Base):
    def test_the_clip_list_in_mpv(self):
        """mpv plays the list into a file: the first and the last frame of every clip, a file without sound among them."""
        make(self.path("q, 1;é.mp4"), 12, audio=0)
        make(self.path("late.mkv"), 12, extra=("-output_ts_offset", "5"))
        self.media["m2"], self.media["m3"] = (cr.probe_media(self.path(n)) for n in ("q, 1;é.mp4", "late.mkv"))
        self.assertGreater(self.media["m3"].begin, 4)
        rnd, clips = random.Random(9), []
        for k in range(24):
            m = self.media[f := ("m1", "m1", "m2", "m3")[k % 4]]
            a = m.snap(rnd.uniform(0, 10))
            clips.append((f, a, m.snap(a + rnd.uniform(0.3, 0.8))))
        s = self.seq(self.edit(*clips))
        text, track = sq.edl(s, cr.silence_file(self.path("work"), sq.silence_needed(s)))
        out = self.path("played.mkv")
        subprocess.run([mpv_path(), text, "--no-config", f"--aid={track}", f"--o={out}", "--ovc=libx264", "--ovcopts=preset=ultrafast,crf=10", "--oac=aac"],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=60, creationflags=NOWIN)
        got = numbers(out)
        first = [round((p.clip.start - self.media[p.clip.file].first) * 30) for p in s.items]
        want = [max(n, 0) + j for n, p in zip(first, s.items) for j in range(p.n)]
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
