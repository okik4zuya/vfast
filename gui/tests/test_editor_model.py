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

from core import editspec as es, overlay_assets as oa  # noqa: E402
from core.edit_render import Render, Result, Source  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from editor import geometry, model as em, recent  # noqa: E402
from editor.render_job import RenderJob  # noqa: E402
from editor.still import Still, grab  # noqa: E402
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
        m.open(Source(self.video, total, 640, 360, Fraction(30), "h264", True))
        return m

    def file(self):
        path = os.path.join(self.dir, "a.edit.json")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_add_change_delete_undo(self):
        m = self.m
        r = m.add("remove", 10)
        self.assertEqual((m.selected, m.span("remove", r)), (("remove", r), (10.0, 15.0)))
        self.assertAlmostEqual(m.tmap.output_length, 95)
        self.assertFalse(m.mark("remove", r, True, 20))
        self.assertTrue(m.mark("remove", r, False, 30))
        m.set_span("remove", r, 95, 200)
        self.assertEqual(m.span("remove", r), (95.0, 100.0))
        self.assertIsNone(m.add("fast", 100))
        m.delete("remove", r)
        self.assertIsNone(m.selected)
        m.undo()
        self.assertEqual(m.span("remove", r), (95.0, 100.0))
        while m.undo():
            pass
        self.assertEqual(m.spec["remove"], [])
        self.assertTrue(m.redo())
        self.assertEqual(m.span("remove", r), (10.0, 15.0))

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
        self.assertEqual({k: again.spec[k] for k in es.EDITABLE}, {k: m.spec[k] for k in es.EDITABLE})
        self.assertFalse(again.history.can_undo)

    def test_a_failed_save_is_shown_and_can_be_repeated(self):
        m = self.m
        m.add("remove", 5)
        with mock.patch("core.sidecar.os.replace", side_effect=PermissionError("no")):
            self.assertFalse(m.save_now())
            self.assertEqual(m.save_state, "error")
        self.assertTrue(m.save_now())
        self.assertEqual((m.save_state, len(self.file()["remove"])), ("saved", 1))

    def test_unreadable_edit_is_kept_and_told_in_english(self):
        path = os.path.join(self.dir, "a.edit.json")
        with open(path, "w") as f:
            f.write("{ half")
        m = self.new()
        self.assertTrue(os.path.exists(path + ".bak"))
        self.assertEqual(len(m.notices), 1)
        self.assertIn("a.edit.json.bak", m.notices[0])
        with open(path, "w") as f:
            json.dump({"version": 1, "overlay": [{"type": "nonsense"}]}, f)
        self.assertIn("1 part of the saved edit", self.new().notices[0])

    def test_read_only_folder(self):
        self.assertTrue(em.can_write(self.dir))
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.mp4"])
        with mock.patch("editor.model.os.open", side_effect=PermissionError):
            self.assertFalse(self.new().writable)

    def test_fixes(self):
        m = self.m
        r = m.add("remove", 10)
        m.set_span("remove", r, 10, 20)
        o, f = m.add("overlay", 12, "blur"), m.add("fast", 12)
        c = m.add("voice", 15)
        by = {w.kind: w for w in m.warnings}
        self.assertEqual({k: m.fix_label(w) for k, w in by.items()},
                         {"overlay_removed": "Move after it", "fast_removed": "Delete it", "cue_removed": "Move after it"})
        for w in by.values():
            m.fix(w)
        self.assertEqual((m.warnings, m.span("overlay", o), m.row("fast", f), m.row("voice", c)["start"]),
                         ([], (20.0, 25.0), None, "00:00:20.000"))
        m.set_span("remove", r, 10, 100)
        self.assertEqual(m.fix_label(next(w for w in m.warnings if w.kind == "overlay_removed")), "Delete it")

    def test_changed_source_can_be_accepted(self):
        self.m.add("remove", 5)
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
        at = {"start": "00:00:00.000", "end": "00:00:03.000"}
        fx = [dict(at, id="o1", type="blur", x=200, y=100, w=160, h=120, strength=20),
              dict(at, id="o2", type="image", path=logo, x=250, y=120, w=120),
              dict(at, id="o3", type="text", text="Halo\n100%", x=30, y=250, size=40, color="white", bg="black@0.6"),
              dict(at, id="o4", type="text", text="", x=0, y=0),
              {"id": "o5", "type": "blur", "x": 0, "y": 0, "w": 640, "h": 360, "start": "00:00:02.500", "end": "00:00:03.000"}]
        mine = Still(grab(self.video, 1.0), 1.0, 640, 3.0).compose((640, 360), fx)
        res = Render(self.video, dict(es.default_edit(), overlay=fx)).run()
        self.assertEqual(res.error, "")
        real = grab(res.output, 1.0)
        for box in ((0, 0, 640, 360), (200, 100, 360, 220), (250, 120, 370, 180), (30, 250, 230, 350)):
            a, b = (im.crop(box).resize((16, 16), Image.BOX).tobytes() for im in (mine, real))
            # ffmpeg mirrors the picture at the edge of the blur, Pillow repeats its last pixel: a little more there
            self.assertLess(sum(abs(p - q) for p, q in zip(a, b)) / len(a), 8 if box[0] == 200 else 5, box)
        self.assertIsNotNone(grab(self.video, 3.0))                       # past the last frame: the last one
        self.assertIsNone(grab(os.path.join(self.dir, "none.mp4"), 1.0))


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
