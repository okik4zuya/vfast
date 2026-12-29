"""Styles, Brighter, the fade of the whole video and 0.5x: the filter texts, and real ffmpeg and mpv (core/style.py).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_style"""
import cmath
import os
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clip_render as cr, clipedit as ce, clipspec as cs, edit_render as er, editmerge, style as st  # noqa: E402
from core.live_overlay import LiveOverlay  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402
from core.sequence import Media, Sequence  # noqa: E402
from editor import preview, rendered  # noqa: E402
from tests.test_clip_render import Base, make, numbers  # noqa: E402
from tests.test_edit_render import NOWIN, RATE, ff, samples  # noqa: E402

W, H = 320, 180


def tone(a, t0, t1, freq):
    """How strong this frequency is between t0 and t1."""
    part = a[int(t0 * RATE):int(t1 * RATE)]
    return 2 * abs(sum(x * cmath.exp(-2j * cmath.pi * freq * k / RATE) for k, x in enumerate(part))) / len(part)


def styled(spec, name="none", strength="normal", brighter=0):
    return dict(spec, style={"name": name, "strength": strength, "brighter": brighter})


class Data(unittest.TestCase):
    M = {"m1": Media("a.mp4", 100.0, W, H, Fraction(30), "h264", True)}

    def edit(self, *clips):
        return dict(cs.default_edit(), clips=[{"id": f"v{k}", "file": "m1", "in": float(a), "out": float(b), "speed": float(s), **more}
                                              for k, (a, b, s, more) in enumerate(clips, 1)])

    def test_what_is_read_from_a_file(self):
        good = {"name": "vlog", "strength": "strong", "brighter": 2}
        self.assertEqual(st.sanitize(good), good)
        for bad in (None, 3, [], {"name": "x"}, {"name": ["vlog"], "strength": {}, "brighter": True}, {"brighter": 4}, {"brighter": "1"}):
            self.assertEqual(st.sanitize(bad), st.default_style())
        spec, warns = cs.sanitize_edit(dict(self.edit((0, 5, 0.5, {"style": "warm"}), (5, 9, 0.1, {"style": "pink"}), (9, 12, 1, {"style": "none"})), style=good))
        self.assertEqual(([c.get("style") for c in spec["clips"]], [c["speed"] for c in spec["clips"]], spec["style"], warns),
                         (["warm", None, "none"], [0.5, 0.5, 1.0], good, []))

    def test_an_edit_without_a_style_is_what_it_was(self):
        spec = self.edit((0, 5, 1, {}), (5, 9, 3, {}))
        seq = cs.sequence_of(spec, self.M)
        self.assertEqual((preview.under(spec, seq), st.player_fade(spec["style"], seq)), ("", ""))
        self.assertNotIn("fade", preview.speeds(spec, seq))
        self.assertEqual(rendered.signature(spec), rendered.signature({k: v for k, v in spec.items() if k != "style"}))
        self.assertNotEqual(rendered.signature(spec), rendered.signature(styled(spec, brighter=1)))
        self.assertTrue(cs.is_default_edit(cs.default_edit()))
        self.assertFalse(cs.is_default_edit(styled(cs.default_edit(), "vlog")))

    def test_own_style_of_clips(self):
        spec = styled(self.edit((0, 5, 1, {}), (5, 9, 1, {}), (9, 12, 1, {})), "vlog", brighter=1)
        seq = cs.sequence_of(spec, self.M)
        res = ce.set_style(spec, seq, ["v1", "v3"], "warm")
        self.assertEqual([c.get("style") for c in res.spec["clips"]], ["warm", None, "warm"])
        self.assertEqual(spec["clips"][0].get("style"), None)
        self.assertFalse(ce.set_style(res.spec, cs.sequence_of(res.spec, self.M), ["v1"], "warm").changed)
        text = preview.under(res.spec, cs.sequence_of(res.spec, self.M))
        self.assertIn("gte(t,0.000000)*lt(t,5.000000)+gte(t,9.000000)*lt(t,12.000000)", text)
        self.assertIn("gte(t,5.000000)*lt(t,9.000000)", text)
        back = ce.set_style(res.spec, cs.sequence_of(res.spec, self.M), ["v1", "v2", "v3"], "")
        self.assertEqual(back.spec["clips"], spec["clips"])
        half = ce.split(res.spec, cs.sequence_of(res.spec, self.M), 2.0).spec["clips"]
        self.assertEqual([c.get("style") for c in half], ["warm", "warm", None, "warm"])

    def test_noise_is_left_alone_where_the_player_is_fast(self):
        spec = styled(self.edit((0, 4, 1, {}), (4, 8, 4, {})), "fix_dark")
        self.assertIn(st.DENOISE + ":enable='gte(t,0.000000)*lt(t,4.000000)'", preview.under(spec, cs.sequence_of(spec, self.M)))
        spec["clips"][0]["speed"] = 2.0
        self.assertNotIn("hqdn3d", preview.under(spec, cs.sequence_of(spec, self.M)))

    def test_fade_only_of_some_styles_and_never_longer_than_the_video(self):
        for name, there in (("vlog", 15), ("none", 0), ("fix_dark", 0), ("tutorial", 0)):
            self.assertEqual(st.fade_frames(styled({}, name)["style"], 300, 30), there)
        self.assertEqual(st.fade_frames(styled({}, "bw")["style"], 9, 30), 3)
        self.assertEqual(st.fade_filters(15, 100, 100, 300, 30), "")               # a clip in the middle
        self.assertIn("setpts", st.fade_filters(15, 5, 20, 300, 30))               # one that begins inside the fade

    def test_a_change_from_outside_and_one_here_both_stay(self):
        base = cs.sanitize_edit(self.edit((0, 5, 1, {})))[0]
        got = editmerge.merge(base, dict(base, original="keep"), styled(base, "warm"))
        self.assertEqual((got.spec["style"]["name"], got.spec["original"], got.other), ("warm", "keep", True))

    def test_title(self):
        self.assertEqual([st.title(styled({}, n, brighter=b)["style"]) for n, b in (("none", 0), ("bw", 0), ("none", 2), ("vlog", 1))],
                         ["", "B&W", "Brighter 2", "Vlog, Brighter 1"])

    def test_brighter_keeps_black_and_white_and_goes_up(self):
        """A grey ramp through the real filter."""
        def ramp(look, full=False):
            raw = bytes(range(256)) * 2 + bytes([128]) * 256
            r = subprocess.run([ffmpeg_path(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "256x2", "-i", "-", "-vf", ",".join(look), "-f",
                                "rawvideo", "-pix_fmt", "yuv420p", "-"], input=raw, capture_output=True, creationflags=NOWIN)
            self.assertEqual(r.stderr, b"")
            return r.stdout[:256]
        levels = [ramp(st.colors("none", brighter=b)) for b in (1, 2, 3)]
        for lum in levels:
            self.assertEqual((lum[16], lum[235]), (16, 235))
            self.assertEqual(list(lum), sorted(lum))
        for v in (40, 60, 100, 160):
            self.assertLess(v, levels[0][v])
            self.assertLess(levels[0][v], levels[1][v])
            self.assertLess(levels[1][v], levels[2][v])
        full = ramp(st.colors("none", brighter=3, full=True))
        self.assertEqual((full[0], full[255]), (0, 255))
        for name in st.STYLES:
            for strength in st.STRENGTH:
                look = st.colors(name, strength, 3)
                lum = ramp(look)
                self.assertEqual((lum[16], lum[235]), (16, 235), name)
                self.assertEqual(list(lum), sorted(lum), name)


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Rendered(Base):
    SECONDS = 12

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        make(cls.src, cls.SECONDS)                     # frame k at k / 30, so the numbers are easy to say
        cls.main = cr.probe_media(cls.src)

    def lum(self, path, vf="", pix="gray"):
        """Mean of every frame."""
        raw = ff("-i", path, "-an", "-vf", f"{vf}scale=1:1:flags=area,format={pix}", "-fps_mode", "passthrough", "-f", "rawvideo", "-")
        return list(raw)

    def test_only_what_changes_is_encoded(self):
        spec = self.edit(("m1", 0, 3), ("m1", 4, 7), ("m1", 8, 11))
        self.assertEqual(self.render(spec).encoded, 3)
        own = ce.set_style(spec, self.seq(spec), ["v2"], "bw").spec
        res = self.render(own)
        self.assertEqual((res.encoded, res.reused), (1, 2))
        everywhere = styled(own, "cinematic")
        self.assertEqual(self.render(everywhere).encoded, 2)                        # clip 2 has its own; the fade is on the others
        self.assertEqual(self.render(styled(own, "cinematic", "strong", 2)).encoded, 3)
        self.assertEqual(numbers(self.render(styled(own, brighter=1)).output), [*range(0, 90), *range(120, 210), *range(240, 330)])

    def test_the_untouched_video_is_copied_only_without_a_style(self):
        self.assertEqual(self.render(cs.default_edit()).picture, "copied")
        for look in (styled(cs.default_edit(), "vlog"), styled(cs.default_edit(), brighter=1), styled(cs.default_edit(), "fix_dark")):
            self.assertEqual(self.render(look).picture, "made")
        self.assertEqual(self.render(styled(cs.default_edit(), "tutorial")).picture, "copied")

    def test_fade_of_picture_and_original_sound(self):
        spec = dict(styled(self.edit(("m1", 0, 0.2), ("m1", 2, 5), ("m1", 6, 6.3)), "vlog"), original="keep")
        spec = self.add_cue(spec, 0.0, 1.0)                                          # a cue at the very start: it does not fade
        out = self.render(spec).output
        light = self.lum(out, "crop=iw:20:0:45,")                                    # plain grey there
        self.assertEqual((light[0], light[-1], len(light)), (0, 0, 105))
        self.assertEqual(light[:16], sorted(light[:16]))
        self.assertEqual(light[-16:], sorted(light[-16:], reverse=True))
        self.assertLess(light[14], light[15])
        self.assertLessEqual(max(light[15:89]) - min(light[15:89]), 1)
        a = samples(out)
        middle = tone(a, 1.5, 2.5, 440)
        self.assertLess(tone(a, 0.0, 0.06, 440), middle * 0.2)
        self.assertLess(tone(a, 3.44, 3.5, 440), middle * 0.2)
        self.assertAlmostEqual(tone(a, 3.2, 3.3, 440) / middle, 0.5, delta=0.1)
        self.assertGreater(tone(a, 0.05, 0.15, 1500), 0.8 * tone(a, 0.5, 0.9, 1500))

    def test_every_clip_as_a_file_fades_by_itself(self):
        spec = styled(self.edit(("m1", 0, 2), ("m1", 4, 6), ("m1", 8, 10)), "warm")
        res = cr.EachRender(self.src, spec).run()
        self.assertEqual(res.error, "")
        for path in res.outputs:
            light = self.lum(path, "crop=iw:20:0:45,")
            self.assertEqual((light[0], light[-1], len(light)), (0, 0, 60))
            self.assertGreater(light[30], 60)

    def test_half_speed_with_its_sound(self):
        spec = self.edit(("m1", 1, 2), ("m1", 3, 5, 0.5), ("m1", 6, 7))
        out = self.render(spec).output                                                # "fast_audio" is "mute": it means the fast ones
        got = numbers(out)
        self.assertEqual(len(got), 30 + 120 + 30)
        self.assertEqual(got[:30] + got[150:], [*range(30, 60), *range(180, 210)])
        self.assertEqual(sorted(set(got[30:150])), list(range(90, 150)))
        self.assertTrue(all(b - a in (0, 1) for a, b in zip(got[30:150], got[31:150])))
        a = samples(out)
        self.assertEqual(len(a) // RATE, 6)
        self.assertAlmostEqual(tone(a, 1.5, 4.5, 440) / tone(a, 0.2, 0.8, 440), 1.0, delta=0.15)      # as loud, and not an octave lower
        spec["clips"][1]["speed"] = 2.0
        a = samples(self.render(spec).output)
        self.assertLess(tone(a, 1.2, 1.8, 440), 0.02 * tone(a, 0.2, 0.8, 440))


@unittest.skipUnless(os.path.exists(mpv_path()), "bundled mpv missing")
class SamePicture(Base):
    """What mpv draws for an edit, frame by frame, against the finished file (made without loss for this)."""
    SECONDS = 12

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.src = os.path.join(cls.tmp.name, "color.mp4")
        ff("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=30,noise=alls=10:allf=t", "-t", "12", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10", "-pix_fmt",
           "yuv420p", cls.src)
        cls.main = cr.probe_media(cls.src)

    def both(self, spec):
        seq, live, out = self.seq(spec), LiveOverlay(self.path("live")), self.path("mpv.yuv")
        os.makedirs(live.folder, exist_ok=True)
        graph = ",".join(x for x in (live.graph(cs.player_overlays(spec, seq), seq.player_length, preview.under(spec, seq)),
                                     st.player_fade(spec["style"], seq)) if x)
        subprocess.run([mpv_path(), "--no-config", "--really-quiet", preview.row(seq, live.folder)[0], "--no-audio",
                        *([f"--vf=lavfi=graph=%{len(graph.encode())}%{graph}"] if graph else []), f"--o={out}", "--of=rawvideo", "--ovc=rawvideo"], check=True, stdin=subprocess.DEVNULL, creationflags=NOWIN)
        with open(out, "rb") as f:
            seen = f.read()
        with mock.patch.dict(er.QUALITY, full=("ultrafast", 0)):
            return seen, ff("-i", self.render(spec).output, "-an", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", "-f", "rawvideo", "-")

    def compare(self, spec, most=0):
        seen, made = self.both(spec)
        size = W * H * 3 // 2
        self.assertEqual(len(seen) // size, len(made) // size)
        worst = [max(abs(a - b) for a, b in zip(seen[i:i + size:7], made[i:i + size:7])) for i in range(0, len(made), size)]
        self.assertLessEqual(max(worst), most, [(k, w) for k, w in enumerate(worst) if w > most][:20])

    def test_every_style(self):
        base = self.edit(("m1", 0, 1.5))
        self.assertNotEqual(*(self.both(s)[0] for s in (base, styled(base, "bw"))))       # so the comparison means something
        for name in st.STYLES:
            with self.subTest(name):
                self.compare(styled(base, name, "strong", 2))

    def test_clips_with_their_own_overlays_and_fade(self):
        spec = styled(self.edit(("m1", 5, 7), ("m1", 1, 2), ("m1", 9, 11)), "cinematic", "normal", 1)
        spec["clips"][1]["style"] = "bw"
        spec["clips"][2]["style"] = "none"
        for look in ({"type": "blur", "x": 40, "y": 40, "w": 100, "h": 60, "strength": 8}, {"type": "text", "text": "Judul", "x": 10, "y": 120, "size": 30, "color": "white"}):
            spec = ce.add_overlay(spec, self.seq(spec), look, 1.0, 4.0)[0].spec
        self.compare(spec, most=2)                                                         # the edge of the text is blended by two programs


if __name__ == "__main__":
    unittest.main()
