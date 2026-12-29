"""Audio files as the result (core/clip_render.py, core/formats.py) with REAL ffmpeg: an audio file cut into pieces, and the sound of a video
alone. Cuts are checked against a full decode of the source, sample for sample where the format allows it.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_audio_render"""
import array
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipedit as ce, clipspec as cs, music_render as mr, musicedit as me  # noqa: E402
from core.paths import ffmpeg_path, ffprobe_path  # noqa: E402
from tests import test_clip_render as tcr  # noqa: E402
from tests.test_audio_project import HALF  # noqa: E402
from tests.test_edit_render import NOWIN, ff  # noqa: E402


def info(path) -> dict:
    out = subprocess.run([ffprobe_path(), "-v", "error", "-show_entries", "format=format_name,duration:format_tags:stream=codec_type,codec_name,sample_rate,"
                          "channels,bits_per_raw_sample", "-of", "json", path], capture_output=True, creationflags=NOWIN)
    data = json.loads(out.stdout)
    return {**data["streams"][0], "streams": len(data["streams"]), "tags": data["format"].get("tags", {}), "duration": float(data["format"]["duration"])}


def pcm(path, *extra) -> array.array:
    """All samples as they are, channels side by side."""
    a = array.array("h")
    a.frombytes(ff("-i", path, "-map", "0:a:0", *extra, "-f", "s16le", "-"))
    return a


def rms(a) -> float:
    return 10 * math.log10(max(sum(v * v for v in a) / max(len(a), 1), 1e-9) / 32768 ** 2)


def tone(a, rate) -> float:
    """Hz of a mono sine, from the middle half."""
    x = a[len(a) // 4:len(a) * 3 // 4]
    return sum(p < 0 <= q for p, q in zip(x, x[1:])) * rate / len(x)


def shift(piece, full, at, rate) -> tuple[int, float]:
    """(samples by which `piece` stands beside its place `at`, how far it differs there: 0 = not at all), up to 1.5 ms."""
    n, far = min(800, len(piece) // 2), round(rate * 0.0015)
    start = max(range(len(piece) // 10, len(piece) - n - len(piece) // 10, n), key=lambda i: sum(v * v for v in piece[i:i + n:5]))   # where it is loud
    x, power = piece[start:start + n], sum(v * v for v in piece[start:start + n])
    found = {}
    for d in range(-far, far + 1):
        y = full[at + start + d:at + start + d + n]
        if len(y) == n:
            found[d] = sum((p - q) ** 2 for p, q in zip(x, y)) / max(power, 1)
    best = min(found, key=found.get)
    return best, found[best]


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def path(self, name):
        return os.path.join(self.dir, name)

    def make(self, name, source, *extra):
        ff("-f", "lavfi", "-i", source, *extra, self.path(name))
        return self.path(name)

    def edit(self, *clips, files=()):
        spec = cs.default_edit()
        spec["files"] += [{"id": f"m{k}", "path": name, "source": None} for k, name in enumerate(files, 2)]
        spec["clips"] = [{"id": f"v{k}", "file": c[0], "in": c[1], "out": c[2], "speed": 1.0, **(c[3] if len(c) > 3 else {})} for k, c in enumerate(clips, 1)]
        return spec

    def one(self, path, spec, fmt="wav", **kw):
        res = cr.ClipRender(path, spec, fmt=fmt, **kw).run()
        self.assertEqual((res.error, res.ok), ("", True))
        return res.output

    def each(self, path, spec, fmt="wav", **kw):
        res = cr.EachRender(path, spec, fmt=fmt, **kw).run()
        self.assertEqual((res.error, res.ok), ("", True))
        return res.outputs


class Cuts(Base):
    def test_every_kind_of_file_is_cut_where_it_should_be(self):
        pink = "anoisesrc=c=pink:a=0.4:d=12:r=48000:seed=4"
        plain = ("-aac_pns", "0")            # else the decoder fills some bands with noise of its own, other noise each time
        self.make("cover.png", "color=red:s=64x64:d=0.1", "-frames:v", "1")
        self.make("vbr.mp3", pink, "-ar", "44100", "-ac", "2", "-q:a", "4")
        ff("-i", self.path("vbr.mp3"), "-i", self.path("cover.png"), "-map", "0", "-map", "1", "-c", "copy", "-disposition:v", "attached_pic",
           "-metadata", "title=The whole", self.path("cover.mp3"))
        for name, rate, ch, extra in (("low.mp3", 22050, 1, ()), ("b.m4a", 48000, 2, plain), ("c.aac", 44100, 2, plain), ("d.wav", 96000, 2, ()), ("mono.wav", 22050, 1, ()),
                                      ("e.flac", 96000, 2, ()), ("f.ogg", 44100, 2, ("-c:a", "libvorbis")), ("g.opus", 48000, 2, ("-c:a", "libopus"))):
            self.make(name, pink, "-ar", str(rate), "-ac", str(ch), *extra)
        self.make("half.mp3", HALF, "-ac", "1", "-c:a", "libmp3lame", "-q:a", "4", "-write_xing", "0", "-id3v2_version", "0")
        self.make("half.aac", HALF, "-ac", "1", *plain)
        told = []
        for name in sorted(os.listdir(self.dir)):
            if name.endswith(".png"):
                continue
            path = self.path(name)
            m = cr.probe_media(path)
            places = ((1.23, 2.5), (45.3, 46.4), (m.end - 5, m.end)) if name.startswith("half") else ((1.23, 2.5), (7.77, 9.01), (m.end - 1.5, m.end))
            for out, (a, b) in zip(self.each(path, self.edit(*(("m1", *p) for p in places))), places):
                got = info(out)
                self.assertEqual((got["streams"], got["codec_name"], int(got["sample_rate"]), got["channels"]),
                                 (1, "pcm_s16le", m.rate, 1 if m.layout == "mono" else 2), name)
                self.assertNotIn("title", got["tags"])
                self.assertAlmostEqual(got["duration"], b - a, delta=0.0005, msg=name)
                left = pcm(out)[::got["channels"]]
                d, off = shift(left, pcm(path)[::got["channels"]], round(a * m.rate), m.rate)
                told.append((name, a, d, round(off, 4)))
                self.assertLessEqual(abs(d) / m.rate, 0.001, name)
                self.assertLess(off, 0.02, name)
        print("\nplaces checked:", len(told), " most samples off:", max(abs(t[2]) for t in told), " most different:", max(t[3] for t in told))

    def test_ten_clips_are_the_source(self):
        """One after another, sample for sample, but for the 5 ms fades."""
        for name, ch, rate in (("s.wav", 2, 44100), ("m.wav", 1, 48000)):
            path = self.make(name, f"anoisesrc=c=pink:a=0.5:d=20:r={rate}", "-ac", str(ch))
            spec, media = cs.default_edit(), {"m1": cr.probe_media(path)}
            for t in (1.11, 2.5, 5.07, 7.77, 9.99, 12.0, 14.38, 17.2, 19.9):
                spec = ce.split(spec, cs.sequence_of(spec, media), t).spec
            files, source = self.each(path, spec), pcm(path)
            self.assertEqual(len(files), 10)
            fade, at = round(cr.FADE * rate) * ch, 0
            for f in files:
                x = pcm(f)
                self.assertEqual(x[fade:-fade], source[at + fade:at + len(x) - fade], f)
                at += len(x)
            self.assertEqual(at, len(source))
            whole = pcm(self.one(path, spec))                                          # a split alone is not heard
            self.assertEqual(len(whole), len(source))
            self.assertEqual(whole[fade:-fade], source[fade:-fade])


class Formats(Base):
    def test_encoded_files(self):
        path = self.make("tones.wav", "aevalsrc='0.3*sin(2*PI*t*if(lt(t,3),440,if(lt(t,6),880,1320)))':s=44100:d=9")
        spec = self.edit(("m1", 0, 3), ("m1", 3, 6), ("m1", 6, 9))
        ff("-i", path, "-b:a", "192k", self.path("lame.mp3"))                          # LAME itself turns everything down by 0.26 dB
        level = {"mp3": rms(pcm(self.path("lame.mp3"))[22050:110250])}
        for fmt, codec in (("mp3", "mp3"), ("m4a", "aac"), ("flac", "flac"), ("wav", "pcm_s16le")):
            files = self.each(path, spec, fmt)
            self.assertEqual([os.path.basename(f) for f in files], [f"tones_0{k}.{fmt}" for k in (1, 2, 3)])
            for f, freq in zip(files, (440, 880, 1320)):
                got, sound = info(f), pcm(f)
                self.assertEqual((got["codec_name"], got["channels"], got["streams"]), (codec, 1, 1))
                self.assertAlmostEqual(cr.probe_media(f).duration, 3, delta=0.05)
                self.assertAlmostEqual(tone(sound, 44100), freq, delta=3)
                self.assertAlmostEqual(rms(sound[22050:110250]), level.get(fmt, rms(pcm(path)[22050:110250])), delta=0.1)      # mono is not made quieter
        self.assertEqual(len(os.listdir(cr.each_folder(path))), 12)                    # side by side, nothing left over
        self.assertEqual(info(self.path("tones_clips/tones_01.flac"))["bits_per_raw_sample"], "16")

    def test_rates_an_encoder_cannot_do(self):
        for rate, want in ((96000, 48000), (37800, None), (24000, 24000), (8000, 8000)):
            path = self.make(f"r{rate}.wav", f"sine=f=440:r={rate}:d=3", "-ac", "2")
            got = info(self.one(path, self.edit(("m1", 0.5, 2.5)), "mp3"))
            self.assertAlmostEqual(got["duration"], 2, delta=0.08)
            if want:
                self.assertEqual(int(got["sample_rate"]), want)
        path = self.make("r192000.flac", "sine=f=440:r=192000:d=3")
        self.assertEqual(int(info(self.one(path, self.edit(("m1", 0.5, 2.5)), "m4a"))["sample_rate"]), 96000)
        self.assertEqual(int(info(self.one(path, self.edit(("m1", 0.5, 2.5)), "flac"))["sample_rate"]), 192000)

    def test_an_untouched_file_in_another_format(self):
        path = self.make("t.mp3", "sine=f=440:r=44100:d=4", "-metadata", "title=T")
        out = self.one(path, cs.default_edit(), "m4a")
        self.assertEqual((os.path.basename(out), "title" in info(out)["tags"]), ("t_edit.m4a", False))
        self.assertAlmostEqual(info(out)["duration"], 4, delta=0.05)


class Edits(Base):
    def test_speed_mute_gain_order(self):
        path = self.make("a.wav", "sine=f=440:r=44100:d=20", "-af", "volume=6dB", "-ac", "2")
        level = rms(pcm(path))
        for speed in (2.0, 0.5):
            x = pcm(self.one(path, self.edit(("m1", 2, 8, {"speed": speed}))), "-ac", "1")          # fast_audio is "mute" here
            self.assertEqual(len(x), round(6 / speed * 44100))
            self.assertAlmostEqual(tone(x, 44100), 440, delta=3)
            self.assertAlmostEqual(rms(x[4410:-4410]), level, delta=0.5)
        x = pcm(self.one(path, self.edit(("m1", 0, 2), ("m1", 5, 7, {"mute": True}), ("m1", 9, 11, {"gain": -10.0}))))
        parts = [rms(x[int((k + 0.1) * 88200) * 2:int((k + 0.9) * 88200) * 2]) for k in (0, 1, 2)]
        self.assertAlmostEqual(parts[0], level, delta=0.1)
        self.assertLess(parts[1], -80)
        self.assertAlmostEqual(parts[2], level - 10, delta=0.1)

    def test_only_the_chosen_ones_with_their_numbers(self):
        path = self.make("a.wav", "aevalsrc='0.3*sin(2*PI*t*(440+440*floor(t/2)))':s=44100:d=8")
        spec = self.edit(("m1", 6, 8), ("m1", 0, 2), ("m1", 4, 6), ("m1", 2, 4))                    # not in the order of the file
        files = self.each(path, spec, clips=["v2", "v4"])
        self.assertEqual([os.path.basename(f) for f in files], ["a_02.wav", "a_04.wav"])
        self.assertEqual(sorted(os.listdir(cr.each_folder(path))), ["a_02.wav", "a_04.wav"])
        for f, freq in zip(files, (440, 880)):
            self.assertAlmostEqual(tone(pcm(f), 44100), freq, delta=3)

    def test_files_of_other_kinds_in_one_project(self):
        path = self.make("a.mp3", "sine=f=440:r=44100:d=5", "-ac", "2")
        self.make("b.wav", "sine=f=880:r=22050:d=5")
        self.make("c.opus", "sine=f=1320:r=48000:d=5", "-c:a", "libopus")
        spec = self.edit(("m1", 1, 3), ("m2", 1, 3), ("m3", 1, 3), files=("b.wav", "c.opus"))
        x = pcm(self.one(path, spec), "-ac", "1")
        self.assertEqual(len(x), 6 * 44100)
        for k, freq in enumerate((440, 880, 1320)):
            self.assertAlmostEqual(tone(x[k * 88200:(k + 1) * 88200], 44100), freq, delta=3)

    def test_what_is_refused(self):
        path = self.make("a.wav", "sine=f=440:r=44100:d=5")
        shutil.copy(path, self.path("b.wav"))
        two = self.edit(("m1", 0, 2), ("m2", 1, 3), files=("b.wav",))

        def error(cls, spec, **kw):
            res = cls(path, spec, **kw).run()
            self.assertEqual((res.ok, res.outputs), (False, []))
            return res.error
        self.assertIn("no picture", error(cr.ClipRender, two))
        self.assertIn("no picture", error(cr.EachRender, two))
        self.assertIn("used in the edit", error(cr.ClipRender, two, fmt="wav", output=self.path("b.wav")))
        self.assertIn("source", error(cr.ClipRender, two, fmt="wav", output=path))
        self.assertIn("no sound in this edit", error(cr.ClipRender, self.edit(("m1", 0, 2, {"mute": True})), fmt="mp3"))
        self.assertIn("no sound in Clip 2", error(cr.EachRender, self.edit(("m1", 0, 2), ("m1", 2, 4, {"mute": True})), fmt="mp3"))
        os.remove(self.path("b.wav"))
        for cls in (cr.ClipRender, cr.EachRender):
            self.assertIn("b.wav", error(cls, two, fmt="mp3"))
        self.assertFalse(os.path.exists(cr.each_folder(path)))                       # all of it said before anything was written
        self.assertEqual(sorted(n for n in os.listdir(self.dir)), ["a.wav", "a.wav.edit"])

    def test_stop_leaves_only_whole_files(self):
        path = self.make("long.wav", "sine=f=440:r=44100:d=400", "-ac", "2")
        spec = self.edit(*(("m1", 40 * k, 40 * k + 40) for k in range(10)))
        r = cr.EachRender(path, spec, fmt="mp3", on_progress=lambda step, x: step == "voice" and x > 0.35 and r.stop())
        res = r.run()
        self.assertEqual((res.stopped, res.error), (True, ""))
        self.assertEqual([os.path.basename(f) for f in res.outputs], sorted(os.listdir(cr.each_folder(path))))
        self.assertEqual(len(res.outputs), 3)
        for f in res.outputs:
            self.assertAlmostEqual(cr.probe_media(f).duration, 40, delta=0.05)


class OfAVideo(tcr.Base):
    SECONDS = 20

    def full(self):
        """Voice, music and ducking on three clips."""
        song = self.path("song.flac")
        if not os.path.exists(song):
            ff("-f", "lavfi", "-i", "sine=frequency=3000:sample_rate=44100:duration=25", "-af", "volume=6dB", "-ac", "2", song)
        spec = self.edit(("m1", 0, 6), ("m1", 8, 12, 2), ("m1", 12, 18))
        return self.add_cue(me.add(spec, self.src, [mr.probe_song(song)]).spec, 2.0, 1.5)

    def mixed(self, spec, fmt):
        """The samples as the encoder gets them."""
        kept, r = self.path(f"mix-{fmt}.wav"), cr.ClipRender(self.src, spec, fmt=fmt)
        feed = r._feed

        def listen(cmd, seq, rate, part, tmp):
            graph = os.path.join(tmp, "graph.txt")
            with open(graph, encoding="utf-8") as f:
                text = f.read()
            with open(graph, "w", encoding="utf-8") as f:
                f.write(text.replace("[out]", ",asplit[out][mix]"))
            feed([*cmd, "-map", "[mix]", "-c:a", "pcm_f32le", "-f", "wav", kept], seq, rate, part, tmp)
        r._feed = listen
        res = r.run()
        self.assertEqual(res.error, "")
        return ff("-i", kept, "-f", "f32le", "-"), res

    def test_the_sound_is_that_of_the_mp4(self):
        spec = self.full()
        video, res = self.mixed(spec, "mp4")
        clips = self.clip_files()
        self.assertEqual(res.encoded, 3)
        sound, res = self.mixed(spec, "mp3")
        self.assertEqual(sound, video)
        self.assertGreater(len(sound), 14 * 44100 * 8 - 8)
        self.assertEqual((os.path.splitext(res.output)[1], info(res.output)["codec_name"], info(res.output)["channels"], res.encoded), (".mp3", "mp3", 2, 0))
        self.assertEqual(self.clip_files(), clips)                                    # the pictures wait for the next MP4
        self.assertEqual(self.render(spec).encoded, 0)

    def test_a_file_per_clip(self):
        spec = self.full()
        res = cr.EachRender(self.src, spec, fmt="wav").run()
        self.assertEqual((res.error, [round(info(f)["duration"], 2) for f in res.outputs]), ("", [6, 2, 6]))          # the fast clip has the music
        res = cr.EachRender(self.src, spec, fmt="wav", music=False).run()
        self.assertIn("no sound in Clip 2", res.error)
        res = cr.EachRender(self.src, spec, fmt="wav", music=False, clips=["v1", "v3"]).run()
        self.assertEqual((res.error, len(res.outputs)), ("", 2))

    def test_voice_or_music_alone(self):
        """Without an original the inputs of the graph have other numbers."""
        muted = self.full()
        for c in muted["clips"]:
            c["mute"] = True
        voice = dict(muted, music=cs.default_edit()["music"])
        music = dict(muted, voice=dict(muted["voice"], cues=[]))
        for spec, freq, at in ((voice, 1500, 2.5), (music, 3000, 7.0)):
            res = self.render(spec, fmt="wav")
            x = pcm(res.output, "-ac", "1")
            self.assertEqual(len(x), 14 * 44100)
            self.assertAlmostEqual(tone(x[int((at - .4) * 44100):int((at + .4) * 44100)], 44100), freq, delta=8)

    def test_no_sound_and_a_song_is_not_overwritten(self):
        quiet = self.path("quiet.mp4")
        tcr.make(quiet, 2, audio=0)
        res = cr.ClipRender(quiet, cs.default_edit(), fmt="mp3").run()
        self.assertIn("no sound in this edit", res.error)
        self.assertFalse(os.path.exists(res.output))
        res = cr.ClipRender(self.src, self.full(), output=self.path("song.flac"), fmt="flac").run()
        self.assertIn("a song that is used", res.error)


if __name__ == "__main__":
    unittest.main()
