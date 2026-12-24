"""vfast Editor without a window: undo, recent videos, the model, where overlays may stand, the still picture, the render job."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PIL import Image  # noqa: E402

from core import clipedit as ce, clipspec as cs, overlay_assets as oa  # noqa: E402
from core.clip_render import ClipRender, probe_media  # noqa: E402
from core.edit_render import Result  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from core.sequence import Media, Sequence, edl, joined  # noqa: E402
from editor import geometry, model as em, preview, recent  # noqa: E402
from editor.render_job import RenderJob  # noqa: E402
from editor.still import Still, fitted, grab, grab_final  # noqa: E402
from editor.theme import clock  # noqa: E402
from editor.undo import LIMIT, History  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class Undo(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.h = History(lambda: self.now)
        self.h.reset({"a": 0})

    def test_steps_back_and_forth(self):
        self.assertIsNone(self.h.undo())
        for n in (1, 2):
            self.h.push({"a": n})
        self.assertEqual([self.h.undo(), self.h.undo(), self.h.undo()], [{"a": 1}, {"a": 0}, None])
        self.assertEqual([self.h.redo(), self.h.redo(), self.h.redo()], [{"a": 1}, {"a": 2}, None])

    def test_a_change_after_undo_ends_redo_and_nothing_changed_is_no_step(self):
        self.h.push({"a": 1})
        self.h.push({"a": 1})
        self.assertEqual(self.h.undo(), {"a": 0})
        self.h.push({"a": 5})
        self.assertFalse(self.h.can_redo)

    def test_typing_is_one_step_until_a_pause(self):
        for n in (1, 2, 3):
            self.now += 1.0
            self.h.push({"a": n}, "text")
        self.now += 5
        self.h.push({"a": 4}, "text")
        self.assertEqual([self.h.undo(), self.h.undo(), self.h.can_undo], [{"a": 3}, {"a": 0}, False])

    def test_snapshots_are_copies_and_limited(self):
        state = {"a": [1]}
        self.h.push(state)
        state["a"].append(2)
        self.h.push({"a": 9})
        self.assertEqual(self.h.undo(), {"a": [1]})
        for n in range(LIMIT + 20):
            self.h.push({"a": n + 100})
        self.assertEqual(len(self.h._past), LIMIT)


class InFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        env = mock.patch.dict(os.environ, {"VFAST_SETTINGS": os.path.join(self.dir, "settings.json")})
        env.start()
        self.addCleanup(env.stop)
        self.video = os.path.join(self.dir, "a.mp4")
        open(self.video, "w").close()


class Recent(InFolder):
    def test_newest_first_once_each_at_most_eight(self):
        for n in range(10):
            recent.opened(os.path.join(self.dir, f"{n}.mp4"))
        recent.opened(os.path.join(self.dir, "5.MP4"))
        names = [os.path.basename(p) for p in recent.videos()]
        self.assertEqual(names, ["5.MP4", "9.mp4", "8.mp4", "7.mp4", "6.mp4", "4.mp4", "3.mp4", "2.mp4"])
        recent.forget(os.path.join(self.dir, "9.mp4"))
        self.assertEqual(len(recent.videos()), 7)
        self.assertEqual(recent.folder(), self.dir)

    def test_position_and_other_settings_survive(self):
        from core import settings
        settings.set("cut_quality", "high")
        recent.remember(self.video, 12.345)
        self.assertEqual((recent.position(self.video), recent.position("x.mp4"), settings.get("cut_quality")), (12.35, 0.0, "high"))
        for key, junk in ((recent.RECENT, 5), (recent.POSITIONS, []), (recent.FOLDER, 3)):
            settings.set(key, junk)
        self.assertEqual((recent.videos(), recent.position(self.video)), ([], 0.0))
        self.assertTrue(recent.folder())


class Model(InFolder):
    def setUp(self):
        super().setUp()
        self.jobs = {}
        self.m = self.new()

    def new(self, total=100.0):
        def schedule(ms, fn):
            self.jobs[len(self.jobs) + 1] = fn
            return len(self.jobs)
        m = em.EditModel(schedule, lambda h: self.jobs.pop(h, None))
        m.open({"m1": Media(self.video, total, 640, 360, Fraction(30), "h264", True)})
        return m

    def clips(self, m=None):
        return [(r["id"], r["in"], r["out"], r["speed"]) for r in (m or self.m).rows("clips")]

    def file(self):
        path = os.path.join(self.dir, "a.edit.json")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_add_change_delete_undo(self):
        m = self.m
        r = m.add("overlay", 10)
        self.assertEqual((m.selected, m.span("overlay", r)), (("overlay", r), (10.0, 15.0)))
        self.assertFalse(m.mark("overlay", r, True, 20))
        self.assertTrue(m.mark("overlay", r, False, 30))
        m.set_span("overlay", r, 95, 200)
        self.assertEqual(m.span("overlay", r), (95.0, 100.0))
        self.assertIsNone(m.add("overlay", 100))
        self.assertEqual(m.delete("overlay", r), "")
        self.assertIsNone(m.selected)
        m.undo()
        self.assertEqual(m.span("overlay", r), (95.0, 100.0))
        while m.undo():
            pass
        self.assertEqual(m.spec["overlay"], [])
        self.assertTrue(m.redo())
        self.assertEqual(m.span("overlay", r), (10.0, 15.0))

    def test_clips(self):
        m = self.m
        self.assertEqual((self.clips(), m.name("clips", "v1")), ([("v1", 0, 100, 1)], "Clip 1"))
        self.assertTrue(m.split(40) and m.split(60))
        self.assertFalse(m.split(60))
        self.assertEqual(m.selected, ("clips", "v2"))
        o, c = m.add("overlay", 70), m.add("voice", 80)
        m.set_speed("v2", 4)
        self.assertEqual((m.total, m.span("overlay", o), m.span("voice", c)[0]), (85, (55, 60), 65))
        self.assertEqual(m.trimmed("v2", "in", 48), (48, 60))
        self.assertTrue(m.trim("v2", "in", 48))
        self.assertEqual((m.total, m.span("clips", "v2"), m.span("overlay", o)), (83, (40, 43), (53, 58)))
        self.assertFalse(m.mark("clips", "v2", True, 50))
        self.assertTrue(m.mark("clips", "v2", False, 42))
        self.assertEqual(self.clips()[1], ("v2", 48, 56, 4))
        self.assertIn("1 overlay went with the clip, 1 cue lost its place", m.delete("clips", "v3"))
        self.assertEqual((m.total, m.spec["overlay"], [w.kind for w in m.warnings]), (42, [], ["cue_lost"]))
        while m.undo():
            pass
        self.assertEqual((self.clips(), m.spec["voice"]["cues"], m.warnings), ([("v1", 0, 100, 1)], [], []))

    def test_typing_a_speed_is_one_step(self):
        for f in (2, 2.5):
            self.m.set_speed("v1", f)
        self.m.undo()
        self.assertEqual(self.m.total, 100)

    def test_what_the_player_gets(self):
        m = self.m
        text, aid = preview.row(m.seq, self.dir)
        m.split(40)
        m.set_speed("v2", 3)
        self.assertEqual(preview.row(m.seq, self.dir), (text, aid))          # the same pictures: nothing to load
        self.assertEqual(preview.speeds(m.spec, m.seq), {"segs": [[0, 40, 1, 0], [40, 100, 3, 40]], "length": 60, "audio": "mute"})
        m.trim("v2", "in", 41)
        self.assertNotEqual(preview.row(m.seq, self.dir)[0], text)
        self.assertEqual(preview.fit(m.seq), "")
        self.assertEqual(len(joined(m.seq).items), 2)
        self.assertEqual(preview.row(Sequence([], 30, m.media), self.dir), ("", 1))

    def test_another_file_of_another_size(self):
        m = self.m
        other = os.path.join(self.dir, "b.mp4")
        open(other, "w").close()
        media = Media(other, 10, 640, 480, Fraction(25), "h264", True)
        with mock.patch("editor.model.probe_media", return_value=media) as probed:
            m._take(ce.insert(m.spec, m.seq, [media], 50))
            m.undo()
            m.redo()
        self.assertEqual(probed.call_count, 1)
        self.assertEqual((m.total, len(m.seq.items)), (110, 3))
        self.assertIn("scale=640:360", preview.fit(m.seq))
        self.assertIn("b.mp4", edl(joined(m.seq), "")[0])

    def test_saved_by_itself_and_read_again(self):
        m = self.m
        self.assertEqual(m.save_state, "saved")
        m.add("overlay", 5, "text", text="Halo")
        m.add("overlay", 6, "blur")
        self.assertEqual((m.save_state, self.file()), ("saving", None))
        told = []
        m.on_saved = lambda: told.append(m.save_state)
        self.jobs.popitem()[1]()
        self.assertEqual((told, len(self.file()["overlay"])), (["saved"], 2))
        again = self.new()
        self.assertEqual({k: again.spec[k] for k in cs.EDITABLE}, {k: m.spec[k] for k in cs.EDITABLE})
        self.assertFalse(again.history.can_undo)

    def test_a_failed_save_is_shown_and_can_be_repeated(self):
        m = self.m
        m.add("overlay", 5)
        with mock.patch("core.sidecar.os.replace", side_effect=PermissionError("no")):
            self.assertFalse(m.save_now())
            self.assertEqual(m.save_state, "error")
        self.assertTrue(m.save_now())
        self.assertEqual((m.save_state, len(self.file()["overlay"])), ("saved", 1))

    def test_unreadable_edit_is_kept_and_told_in_english(self):
        path = os.path.join(self.dir, "a.edit.json")
        with open(path, "w") as f:
            f.write("{ half")
        m = self.new()
        self.assertTrue(os.path.exists(path + ".bak"))
        self.assertEqual(len(m.notices), 1)
        self.assertIn("a.edit.json.bak", m.notices[0])
        with open(path, "w") as f:
            json.dump({"version": 2, "overlay": [{"type": "nonsense"}]}, f)
        self.assertIn("1 part of the saved edit", self.new().notices[0])

    def test_read_only_folder(self):
        self.assertTrue(em.can_write(self.dir))
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.mp4"])
        with mock.patch("editor.model.os.open", side_effect=PermissionError):
            self.assertFalse(self.new().writable)

    def test_an_edit_of_version_1(self):
        old = {"version": 1, "remove": [{"id": "r1", "start": "00:00:10.000", "end": "00:00:14.000"}],
               "fast": [{"id": "f1", "start": "00:00:20.000", "end": "00:00:29.000"}], "fast_factor": "3",
               "overlay": [{"id": "o1", "type": "blur", "x": 0, "y": 0, "w": 50, "h": 50, "start": "00:00:12.000", "end": "00:00:18.000"}],
               "voice": {"engine": "recorded", "cues": [{"id": "c1", "start": "00:00:26.000", "text": "halo"}]}}
        with open(os.path.join(self.dir, "a.edit.json"), "w") as f:
            json.dump(old, f)
        m = self.new()
        self.assertEqual([c[1:] for c in self.clips(m)], [(0, 10, 1), (14, 20, 1), (20, 29, 3), (29, 100, 1)])
        self.assertAlmostEqual(m.total, 90)
        self.assertEqual((m.span("overlay", "o1"), round(m.span("voice", "c1")[0], 3)), ((10, 14), 18))
        m.split(5)
        m.save_now()
        self.assertEqual(self.file()["version"], 2)
        with open(os.path.join(self.dir, "a.edit.v1.json")) as f:
            self.assertEqual(json.load(f), old)
        self.assertEqual(len(self.new().seq.items), 5)

    def test_fixes(self):
        m = self.m
        m.split(50)
        o, c = m.add("overlay", 60), m.add("voice", 55)
        m.trim("v2", "in", 70)
        by = {w.kind: w for w in m.warnings}
        self.assertEqual({k: m.fix_label(w) for k, w in by.items()}, {"overlay_hidden": "Delete it", "cue_hidden": "Move to playhead"})
        for w in by.values():
            m.fix(w, 20)
        self.assertEqual((m.warnings, m.row("overlay", o), m.span("voice", c)[0]), ([], None, 20))

    def test_a_file_that_got_shorter(self):
        self.m.split(90)
        self.m.save_now()
        m = self.new(80.0)
        kinds = {w.kind: w for w in m.warnings}
        self.assertIn("past_end", kinds)
        while (w := next((w for w in m.warnings if w.kind == "past_end" and w.fix), None)):
            before = self.clips(m)
            m.fix(w)
            if self.clips(m) == before:
                break
        self.assertLessEqual(max(c[2] for c in self.clips(m)[:1]), 80)

    def test_changed_source_can_be_accepted(self):
        self.m.add("voice", 5)
        self.m.save_now()
        with open(self.video, "w") as f:
            f.write("longer")
        m = self.new()
        w = next(w for w in m.warnings if w.kind == "file_changed")
        m.fix(w)
        self.assertEqual(m.warnings, [])
        m.save_now()
        self.assertEqual(self.new().warnings, [])


class Places(InFolder):
    def test_blur_stays_inside_even_and_not_too_small(self):
        blur = {"type": "blur", "x": 0, "y": 0, "w": 100, "h": 100}
        self.assertEqual(geometry.keep_inside(blur, {"x": 631, "y": -9, "w": 3}, 640, 360), {"x": 624, "y": 0, "w": 16, "h": 100})
        self.assertEqual(geometry.keep_inside(blur, {"w": 9999, "h": 9999, "x": 50}, 641, 361), {"x": 0, "y": 0, "w": 640, "h": 360})

    def test_image_keeps_its_shape(self):
        p = os.path.join(self.dir, "i.png")
        Image.new("RGB", (200, 100)).save(p)
        fx = {"type": "image", "path": p, "x": 0, "y": 0}
        self.assertEqual(geometry.keep_inside(fx, {"w": 5000, "x": 90}, 640, 360), {"x": 0, "y": 0, "w": 640, "h": None})
        self.assertEqual(geometry.keep_inside(fx, {"w": 100, "x": 900, "y": 900}, 640, 360), {"x": 540, "y": 310, "w": 100, "h": None})
        self.assertEqual(geometry.first_place(fx, 640, 360), {"x": 220, "y": 130, "w": 200})
        self.assertEqual(geometry.keep_inside(dict(fx, path="Z:/no.png"), {"x": 9}, 640, 360), {"x": 9, "y": 0})

    def test_text_wider_than_the_video_leaves_no_gap(self):
        fx = {"type": "text", "text": "W" * 60, "size": 60, "x": 0, "y": 0}
        w, _ = oa.text_size(fx)
        self.assertGreater(w, 640)
        self.assertEqual(geometry.keep_inside(fx, {"x": 50}, 640, 360)["x"], 0)
        self.assertEqual(geometry.keep_inside(fx, {"x": -9999}, 640, 360)["x"], 640 - w)

    def test_dragging(self):
        from editor.stage import dragged
        room, box = (640, 360), (100, 100, 200, 100)
        self.assertEqual(dragged("body", box, 1000, -1000, room, False), (440, 0, 200, 100))
        self.assertEqual(dragged("se", box, 20, 30, room, False), (100, 100, 220, 130))
        self.assertEqual(dragged("nw", box, -500, 500, room, False), (0, 184, 300, 16))
        self.assertEqual(dragged("se", box, 50, 0, room, True), (100, 100, 250, 125))
        self.assertEqual(dragged("nw", box, -999, -999, room, True), (0, 50, 300, 150))

    def test_clock(self):
        self.assertEqual([clock(t) for t in (0, 5.04, 59.96, 185.3, 3750)], ["0:00.0", "0:05.0", "1:00.0", "3:05.3", "1:02:30.0"])


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class StillPicture(InFolder):
    def test_the_still_looks_like_the_render(self):
        """The dragged picture and the rendered video must agree on every overlay."""
        subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=3", "-crf", "8",
                        "-pix_fmt", "yuv420p", self.video], check=True, creationflags=NOWIN)
        logo = os.path.join(self.dir, "l.png")
        Image.new("RGBA", (80, 40), (255, 0, 0, 128)).save(logo)
        main = probe_media(self.video)
        spec = cs.default_edit()
        fx = [dict(type="blur", x=200, y=100, w=160, h=120, strength=20), dict(type="image", path=logo, x=250, y=120, w=120),
              dict(type="text", text="Halo\n100%", x=30, y=250, size=40, color="white", bg="black@0.6"),
              dict(type="text", text="", x=0, y=0), dict(type="blur", x=0, y=0, w=640, h=360)]
        for look in fx:
            change, _ = ce.add_overlay(spec, cs.sequence_of(spec, {"m1": main}), look, 2.5 if look is fx[-1] else 0, 3)
            spec = change.spec
        seq, fx = cs.sequence_of(spec, {"m1": main}), spec["overlay"]
        mine = Still(grab_final(seq, 1.0), 1.0, 640, seq).compose((640, 360), fx)
        res = ClipRender(self.video, spec).run()
        self.assertEqual(res.error, "")
        real = grab(res.output, 1.0)
        for box in ((0, 0, 640, 360), (200, 100, 360, 220), (250, 120, 370, 180), (30, 250, 230, 350)):
            a, b = (im.crop(box).resize((16, 16), Image.BOX).tobytes() for im in (mine, real))
            # ffmpeg mirrors the picture at the edge of the blur, Pillow repeats its last pixel: a little more there
            self.assertLess(sum(abs(p - q) for p, q in zip(a, b)) / len(a), 8 if box[0] == 200 else 5, box)
        self.assertIsNotNone(grab(self.video, 3.0))                       # past the last frame: the last one
        self.assertIsNone(grab(os.path.join(self.dir, "none.mp4"), 1.0))
        tall = Media("x.mp4", 5, 180, 360, Fraction(30))
        img = fitted(Image.new("RGB", (180, 360), "white"), tall, main)
        self.assertEqual((img.size, img.getpixel((100, 100)), img.getpixel((320, 100))), ((640, 360), (0, 0, 0), (255, 255, 255)))


class Job(unittest.TestCase):
    def job(self, run):
        class Fake:
            def __init__(self, video, spec, on_progress):
                self.spec, self.on_progress, self.halt = spec, on_progress, threading.Event()

            def run(self):
                return run(self)

            def stop(self):
                self.halt.set()
        calls = []
        self.states = []
        job = RenderJob(calls.append, lambda: self.states.append(job.state), Fake)

        def settle():
            job._thread.join(5)
            while calls:
                calls.pop(0)()
        return job, settle

    def test_works_on_a_copy_and_reports(self):
        def run(r):
            seen.append(r.spec)
            for k in range(1000):
                r.on_progress("picture", k / 1000)
            return Result(ok=True, output="x")
        seen, spec = [], {"remove": []}
        job, settle = self.job(run)
        self.assertTrue(job.start("v", spec))
        self.assertFalse(job.start("v", spec))
        settle()
        self.assertEqual((job.state, seen[0], seen[0] is spec), ("done", spec, False))
        self.assertLess(len(self.states), 110)

    def test_stop_and_crash(self):
        job, settle = self.job(lambda r: Result(stopped=r.halt.wait(5)))
        job.start("v", {})
        job.stop()
        settle()
        self.assertEqual(job.state, "stopped")

        def crash(r):
            raise ZeroDivisionError("boom")
        job, settle = self.job(crash)
        job.start("v", {})
        settle()
        self.assertEqual((job.state, "boom" in job.result.error), ("failed", True))


if __name__ == "__main__":
    unittest.main()
