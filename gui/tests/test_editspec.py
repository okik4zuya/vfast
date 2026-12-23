"""vfast Editor's spec, its warnings and the overlay pictures (core/editspec.py, overlay_assets.py, live_overlay.py)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import editspec as es, overlay_assets as oa, sidecar, voiceover as vo, vo_record as vr  # noqa: E402
from core.live_overlay import LiveOverlay  # noqa: E402
from core.media import format_duration as fd  # noqa: E402
from core.mpv_ipc import query_property, send_command  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def rows(track, *spans):
    return [{"id": f"{es.PREFIX[track]}{i + 1}", "start": fd(s) if s else "00:00:00.000", "end": fd(e)}
            for i, (s, e) in enumerate(spans)]


def edit(**kw):
    return dict(es.default_edit(), **kw)


def cue(cid, start, text="satu dua tiga", seconds=None):
    c = vo.new_cue(cid, fd(start), text)
    if seconds:
        c["takes"], c["take"] = [{"id": "t1", "file": f"{cid}-t1.flac", "duration": seconds, "onset": 0.0,
                                  "speech_end": seconds, "text_hash": "", "created": ""}], "t1"
    return c


class Spec(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.video = os.path.join(self.dir, "a.mp4")

    def full(self):
        s = edit(remove=rows("remove", (1, 2)), fast=rows("fast", (5, 9)), fast_factor="2.5", fast_audio="keep", original="keep",
                 overlay=[{"id": "o1", "type": "text", "text": "Halo\ndunia", "x": 5, "y": 6, "size": 40, "color": "white",
                           "bg": "black@0.6", "start": fd(1), "end": fd(3)}])
        s["voice"]["cues"] = [cue("c1", 3, seconds=2.0)]
        return s

    def test_round_trip_through_the_file(self):
        s = self.full()
        sidecar.write_sidecar(self.video, s, es.EDIT)
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "a.edit.json")))
        back, warns = sidecar.read_sidecar(self.video, es.EDIT)
        self.assertEqual((back, warns), (s, []))

    def test_default_edit_writes_no_file(self):
        self.assertTrue(es.is_default_edit(es.default_edit()))
        sidecar.write_sidecar(self.video, es.default_edit(), es.EDIT)
        self.assertEqual(os.listdir(self.dir), [])
        self.assertFalse(es.is_default_edit(self.full()))
        self.assertEqual(es.default_edit()["voice"]["engine"], "recorded")

    def test_broken_input_never_raises(self):
        for raw in (None, [], {}, {"remove": 3, "overlay": "x", "voice": []}, {"remove": [1, {"start": 1}], "overlay": [{"type": "box"}],
                    "voice": {"cues": [5, {"id": "zz"}]}, "fast_factor": "abc"}):
            s, _ = es.sanitize_edit(raw)
            self.assertEqual(set(s), set(es.default_edit()))
        s, warns = es.sanitize_edit({"remove": [{"id": "r2", "start": "1", "end": "2"}, {"id": "r2", "start": "3", "end": "4"},
                                                {"id": "../x", "start": "5", "end": "6"}]})
        self.assertEqual([r["id"] for r in s["remove"]], ["r2", "r3", "r4"])
        path = os.path.join(self.dir, "a.edit.json")
        with open(path, "w") as f:
            f.write("{ half")
        s, warns = sidecar.read_sidecar(self.video, es.EDIT)
        self.assertTrue(warns and es.is_default_edit(s) and os.path.exists(path + ".bak"))

    def test_the_editor_has_its_own_voice_folder(self):
        home = es.voice_home(self.video)
        self.assertEqual(home, self.video)
        self.assertEqual(vr.take_path(home, "c1-t1.flac"), os.path.join(self.dir, "a.edit", "voice", "rec", "c1-t1.flac"))
        self.assertEqual(vr.take_path(self.video, "c1-t1.flac"), os.path.join(self.dir, "a.voiceover", "rec", "c1-t1.flac"))

    def test_output_side(self):
        s = edit(remove=rows("remove", (10, 20)), fast=rows("fast", (30, 60)),
                 overlay=[{"id": "o1", "type": "blur", "x": 0, "y": 0, "w": 50, "h": 50, "start": fd(5), "end": fd(25)},
                          {"id": "o2", "type": "blur", "x": 0, "y": 0, "w": 50, "h": 50, "start": fd(12), "end": fd(18)},
                          {"id": "o3", "type": "text", "text": "", "x": 0, "y": 0, "start": fd(1), "end": fd(2)}])
        s["voice"]["cues"] = [cue("c1", 25), cue("c2", 45)]
        m = es.time_map(s, "30", 100.0)
        self.assertEqual([(round(f["start"], 3), round(f["end"], 3)) for f in es.overlay_out(s, m)], [(5, 15)])
        self.assertEqual([c["start"] for c in es.voice_out(s, m)["cues"]], [fd(15), fd(25)])
        self.assertEqual(s["voice"]["cues"][0]["start"], fd(25))               # the edit itself is untouched
        self.assertEqual(tuple(round(t, 2) for t in es.cue_block(s["voice"]["cues"][1], 4, m)), (45, 57))     # 4 s over 3x = 12 s
        self.assertEqual(tuple(round(t, 2) for t in es.cue_block(cue("c9", 15), 4, m)), (15, 24))              # from the cut on

    def kinds(self, s, total=100.0):
        return [(w.kind, w.id) for w in es.warnings_of(s, es.time_map(s, "30", total), es.voice_home(self.video))]

    def test_warnings(self):
        rec = vo.rec_dir(es.voice_home(self.video))
        os.makedirs(rec)
        for n in (1, 2, 4):
            open(os.path.join(rec, f"c{n}-t1.flac"), "w").close()
        blur = {"type": "blur", "x": 0, "y": 0, "w": 50, "h": 50}
        s = edit(remove=rows("remove", (10, 20)), fast=rows("fast", (12, 15)),
                 overlay=[dict(blur, id="o1", start=fd(12), end=fd(18)), dict(blur, id="o2", start=fd(5), end=fd(25)),
                          {"id": "o3", "type": "text", "text": " ", "x": 1, "y": 1, "start": fd(1), "end": fd(2)},
                          {"id": "o4", "type": "image", "path": "Z:/no.png", "x": 1, "y": 1, "start": fd(1), "end": fd(2)}])
        s["voice"]["cues"] = [cue("c1", 15, seconds=3), cue("c2", 22, seconds=4), cue("c3", 30, seconds=2), cue("c4", 98, seconds=5)]
        self.assertEqual(self.kinds(s), [("fast_removed", "f1"), ("overlay_removed", "o1"), ("incomplete", "o3"), ("incomplete", "o4"),
                                         ("cue_removed", "c1"), ("audio_missing", "c3"), ("cue_overlap", "c1"), ("cue_long", "c4")])
        w = next(w for w in es.warnings_of(s, es.time_map(s, "30", 100.0), es.voice_home(self.video)) if w.kind == "cue_removed")
        self.assertEqual((w.fix, w.value), ("Move after it", 20.0))
        self.assertEqual(self.kinds(edit(remove=rows("remove", (0, 100)))), [("all_removed", "")])
        self.assertEqual(self.kinds(edit()), [])

    def test_names_follow_time(self):
        s = edit(remove=rows("remove", (50, 60), (1, 2)))
        self.assertEqual([es.block_name(s, "remove", i) for i in ("r1", "r2")], ["Remove 2", "Remove 1"])


class Pictures(unittest.TestCase):
    def setUp(self):
        self.live = LiveOverlay()
        self.addCleanup(self.live.close)

    def test_text_picture(self):
        fx = {"type": "text", "text": "Baris 100% \\n\ndua", "x": 3, "y": 4, "size": 40, "color": "#ff0000", "bg": "black@0.5"}
        img = oa.draw_text(fx)
        self.assertEqual(img.size, oa.text_size(fx))
        self.assertEqual(img.getpixel((1, 1)), (0, 0, 0, 128))
        self.assertIn((255, 0, 0, 255), [c for _, c in img.getcolors(1 << 20)])
        plain = oa.draw_text(dict(fx, bg=None))
        self.assertEqual((plain.width, plain.height), (img.width - 20, img.height - 20))
        self.assertEqual(plain.getpixel((0, plain.height - 1))[3], 0)
        self.assertGreater(oa.text_size(dict(fx, size=80))[0], img.width)

    def test_same_text_same_file(self):
        fx = {"type": "text", "text": "a", "x": 3, "y": 4}
        a, b = (oa.picture_effect(dict(fx, x=x), self.live.folder) for x in (1, 2))
        self.assertEqual(a["path"], b["path"])
        self.assertNotEqual(a["path"], oa.picture_effect(dict(fx, text="b"), self.live.folder)["path"])
        self.assertIsNone(oa.picture_effect(dict(fx, text="  "), self.live.folder))
        self.assertIsNone(oa.picture_effect({"type": "image", "path": "Z:/x.png", "x": 1, "y": 1}, self.live.folder))

    @unittest.skipUnless(os.path.exists(mpv_path()), "bundled mpv missing")
    def test_real_mpv_accepts_the_graph(self):
        """Text + blur + image at once, swapped while it plays, also with a rotation in front."""
        clip, odd = os.path.join(self.live.folder, "clip.mp4"), os.path.join(self.live.folder, "it's, [x].png")
        subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=20", "-c:v", "libx264",
                        "-preset", "ultrafast", clip], check=True, creationflags=NOWIN)
        oa.draw_text({"text": "x", "size": 50}).save(odd)
        fx = [{"type": "text", "text": "a:b,c;[d]'", "x": 5, "y": 5, "start": 0, "end": 20},
              {"type": "blur", "x": 50, "y": 50, "w": 60, "h": 60, "start": 0, "end": 20},
              {"type": "image", "path": odd, "x": 100, "y": 9, "w": 30, "start": 0, "end": 20}]
        pipe = rf"\\.\pipe\vfast-live-{os.getpid()}-{time.time_ns()}"
        log = os.path.join(self.live.folder, "mpv.log")
        proc = subprocess.Popen([mpv_path(), clip, "--vo=null", "--ao=null", "--no-config", "--keep-open=yes", "--no-terminal",
                                 f"--input-ipc-server={pipe}", f"--log-file={log}"], creationflags=NOWIN)
        try:
            end = time.time() + 10
            while not query_property(pipe, "time-pos") and time.time() < end:
                time.sleep(0.05)
            for graph in (self.live.graph(fx, 20), self.live.graph(fx[:1], 20), self.live.graph(fx[2:], 20, "transpose=1"),
                          self.live.graph(fx, 20, "hflip,vflip")):
                send_command(pipe, ["set_property", "vf", [{"name": "lavfi", "params": {"graph": graph}}]])
                before = query_property(pipe, "time-pos")
                time.sleep(0.4)
                self.assertGreater(query_property(pipe, "time-pos"), before)
                self.assertTrue(query_property(pipe, "video-out-params"))
            self.assertEqual(self.live.graph([], 20), "")
        finally:
            proc.kill()
            proc.wait()
        with open(log, encoding="utf-8", errors="replace") as f:
            bad = [ln for ln in f if "[e]" in ln or "[f]" in ln]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
