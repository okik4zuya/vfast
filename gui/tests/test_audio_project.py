"""An audio file as the project of vfast Editor: names of its files, what is read from it, sped-up clips. With REAL ffmpeg for the reading.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_audio_project"""
import os
import sys
import tempfile
import unittest
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipedit as ce, clipspec as cs, edit_render as er, editspec as v1, formats, sidecar  # noqa: E402
from core.media import SOUND_EXTS, is_audio  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from core.segspec import CUT  # noqa: E402
from editor import preview  # noqa: E402
from editor.model import open_media  # noqa: E402
from editor.workspace import read_files  # noqa: E402
from tests.test_edit_render import ff  # noqa: E402

HALF = "aevalsrc='if(lt(t,30),1,lt(mod(t,5),1))*0.5*(random(0)-0.5)':s=44100:d=60"       # noise, then mostly silence


class Names(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.video, self.audio = (os.path.join(tmp.name, f"talk.{x}") for x in ("mp4", "mp3"))

    def test_a_video_keeps_its_names_an_audio_file_has_its_own(self):
        base = self.video[:-4]
        self.assertEqual((sidecar.sidecar_path(self.video, cs.EDIT), v1.work_dir(self.video)), (base + ".edit.json", base + ".edit"))
        self.assertEqual((sidecar.sidecar_path(self.audio, cs.EDIT), cs.work_dir(self.audio)), (base + ".mp3.edit.json", base + ".mp3.edit"))
        self.assertEqual(sidecar.sidecar_path(self.video, CUT), base + ".cut.json")
        self.assertEqual(cs.voice_home(self.audio).folder, os.path.join(base + ".mp3.edit", "voice"))
        self.assertTrue(all(is_audio("x" + e) and is_audio("X" + e.upper()) for e in SOUND_EXTS))
        self.assertFalse(any(map(is_audio, ("a.mp4", "a.mkv", "mp3", "a.mp3.mp4"))))

    def test_two_edits_side_by_side(self):
        for path, end in ((self.video, 3.0), (self.audio, 7.0)):
            spec = cs.default_edit()
            spec["clips"] = [{"id": "v1", "file": "m1", "in": 0.0, "out": end, "speed": 1.0}]
            sidecar.write_sidecar(path, spec, cs.EDIT)
        for path, end in ((self.video, 3.0), (self.audio, 7.0)):
            spec, warns = sidecar.read_sidecar(path, cs.EDIT)
            self.assertEqual((spec["version"], spec["clips"][0]["out"], warns), (2, end, []))

    def test_names_of_the_results(self):
        base = self.video[:-4]
        self.assertEqual([er.default_output(self.video), er.default_output(self.video, "draft")], [base + "_edit.mp4", base + "_edit_draft.mp4"])
        self.assertEqual(er.default_output(self.audio, fmt="mp3"), base + "_edit.mp3")
        for name in ("mine", "mine.mp3", "mine.FLAC", " mine.wav "):
            self.assertEqual(er.named_output(self.audio, name, fmt="flac"), os.path.join(os.path.dirname(self.audio), "mine.flac"))
        self.assertEqual(er.named_output(self.video, "mine.mp4"), os.path.join(os.path.dirname(self.video), "mine.mp4"))
        self.assertEqual(er.named_output(self.audio, "", fmt="m4a"), base + "_edit.m4a")
        self.assertTrue(er.name_problem("con.mp3"))
        self.assertEqual(er.name_problem("v1.2.wav"), "")
        media = {"m1": cr.Media(self.audio, 30.0, fps=Fraction(100), has_audio=True, has_video=False)}
        spec = ce.split(cs.default_edit(), cs.sequence_of(cs.default_edit(), media), 10).spec
        files = cr.each_outputs(self.audio, cs.sequence_of(spec, media), fmt="mp3")
        self.assertEqual(list(files.values()), [os.path.join(base + "_clips", f"talk_0{k}.mp3") for k in (1, 2)])

    def test_rates(self):
        self.assertEqual([formats.rate_for(f, 96000) for f in ("mp4", "mp3", "m4a", "wav", "flac")], [96000, 48000, 96000, 96000, 96000])
        self.assertEqual(formats.rate_for("mp3", 22050), 22050)

    def test_missing_and_fast(self):
        gone = cs.missing_media(self.audio, {"duration": 5.0, "width": 0, "height": 0}, Fraction(100))
        self.assertEqual((gone.has_video, gone.missing, gone.duration), (False, True, 5.0))
        self.assertTrue(cs.missing_media(self.video, None, Fraction(30)).has_video)
        video, audio = (cr.Media(p, 10.0, 320 * v, 180 * v, fps=Fraction(30 if v else 100), has_audio=True, has_video=bool(v))
                        for p, v in ((self.video, 1), (self.audio, 0)))
        spec = cs.default_edit()
        self.assertEqual((cs.fast_sound(spec, video), cs.fast_sound(spec, audio)), ("mute", "keep"))
        self.assertEqual(cs.fast_sound(dict(spec, fast_audio="keep"), video), "keep")
        self.assertEqual([preview.speeds(spec, cs.sequence_of(spec, {"m1": m}))["audio"] for m in (video, audio)], ["mute", "keep"])


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Reading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = tmp.name

    def path(self, name):
        return os.path.join(self.dir, name)

    def seconds(self, path):
        """Really decoded."""
        return len(ff("-i", path, "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-f", "s16le", "-")) / 2 / 48000

    def test_what_is_read(self):
        ff("-f", "lavfi", "-i", "color=red:s=64x64:d=0.1", "-frames:v", "1", self.path("cover.png"))
        kinds = (("a.mp3", 44100, 2, ("-q:a", "4")), ("b.m4a", 48000, 2, ()), ("c.aac", 44100, 2, ()), ("d.wav", 22050, 1, ()), ("e.flac", 96000, 2, ()),
                 ("f.ogg", 44100, 2, ("-c:a", "libvorbis")), ("g.opus", 48000, 1, ("-c:a", "libopus")), ("h.mp3", 24000, 1, ("-b:a", "64k")))
        for name, rate, ch, extra in kinds:
            ff("-f", "lavfi", "-i", "anoisesrc=c=pink:a=0.3:d=7.31:r=48000", "-ar", str(rate), "-ac", str(ch), *extra, self.path(name))
        ff("-i", self.path("a.mp3"), "-i", self.path("cover.png"), "-map", "0", "-map", "1", "-c", "copy", "-disposition:v", "attached_pic", self.path("i.mp3"))
        for name, rate, ch, _ in (*kinds, ("i.mp3", 44100, 2, ())):
            m = cr.probe_media(self.path(name))
            self.assertEqual((m.has_video, m.has_audio, m.width, m.height, m.fps, m.rate, m.layout), (False, True, 0, 0, 100, rate, "mono" if ch == 1 else "stereo"), name)
            self.assertAlmostEqual(m.duration, self.seconds(m.path), delta=0.03, msg=name)
            self.assertAlmostEqual(m.duration, 7.31, delta=0.06, msg=name)

    def test_a_length_the_header_does_not_know(self):
        """ffprobe guesses the first two from the bit rate and is far off; the third says nothing."""
        ff("-f", "lavfi", "-i", HALF, "-c:a", "libmp3lame", "-q:a", "4", "-write_xing", "0", "-id3v2_version", "0", self.path("half.mp3"))
        ff("-f", "lavfi", "-i", HALF, "-ac", "1", self.path("half.aac"))
        with open(self.path("pipe.flac"), "wb") as f:
            f.write(ff("-f", "lavfi", "-i", "sine=d=5", "-c:a", "flac", "-f", "flac", "-"))
        for name, want in (("half.mp3", 60), ("half.aac", 60), ("pipe.flac", 5)):
            m = cr.probe_media(self.path(name))
            self.assertAlmostEqual(m.duration, want, delta=0.06, msg=name)
            self.assertAlmostEqual(m.duration, self.seconds(m.path), delta=0.03, msg=name)

    def test_what_cannot_be_read(self):
        ff("-f", "lavfi", "-i", "color=red:s=64x64:d=1", "-c:v", "libx264", "-f", "mp4", self.path("picture.m4a"))
        with open(self.path("text.mp3"), "w") as f:
            f.write("no sound " * 100)
        for name in ("picture.m4a", "text.mp3", "not there.wav"):
            with self.assertRaises(er.RenderError, msg=name):
                cr.probe_media(self.path(name))

    def test_the_fingerprint_has_no_size(self):
        path = self.path("s.wav")
        ff("-f", "lavfi", "-i", "sine=d=2", path)
        m = cr.probe_media(path)
        spec = dict(cs.default_edit(), source=sidecar.fingerprint(path, m.duration, m.width, m.height))
        clean, warns = cs.sanitize_edit(spec)
        self.assertEqual((warns, clean["source"], clean["version"]), ([], spec["source"], 2))

    def test_a_video_refuses_audio_and_audio_a_video(self):
        """As clips. Both can be opened."""
        audio, video = self.path("t.mp3"), self.path("t.mp4")
        ff("-f", "lavfi", "-i", "sine=d=2", audio)
        ff("-f", "lavfi", "-i", "color=red:s=64x64:r=30:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", video)
        self.assertEqual([open_media(p)["m1"].has_video for p in (audio, video)], [False, True])
        for audio_project, mine, other in ((False, video, "t.mp3"), (True, audio, "t.mp4")):
            good, bad = read_files([audio, video], audio_project)
            self.assertEqual([m.path for m in good], [mine])
            self.assertEqual([other in b for b in bad], [True])
        spec = cs.default_edit()
        spec["files"].append({"id": "m2", "path": "t.mp3", "source": None})
        self.assertTrue(cr.load_media(video, spec)["m2"].missing)
        spec["files"][1]["path"] = "t.mp3"
        self.assertFalse(cr.load_media(audio, spec)["m2"].missing)


if __name__ == "__main__":
    unittest.main()
