"""Reading vfast Editor's edits of version 1 (core/editspec.py), and the overlay pictures (overlay_assets.py, live_overlay.py)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import editspec as es, overlay_assets as oa, vo_record as vr  # noqa: E402
from core.live_overlay import LiveOverlay  # noqa: E402
from core.mpv_ipc import query_property, send_command  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class Spec(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.video = os.path.join(self.dir, "a.mp4")

    def test_broken_input_never_raises(self):
        for raw in (None, [], {}, {"remove": 3, "overlay": "x", "voice": []}, {"remove": [1, {"start": 1}], "overlay": [{"type": "box"}],
                    "voice": {"cues": [5, {"id": "zz"}]}, "fast_factor": "abc"}):
            s, _ = es.sanitize_edit(raw)
            self.assertEqual(set(s), set(es.default_edit()))
        self.assertEqual(es.default_edit()["voice"]["engine"], "recorded")
        s, _ = es.sanitize_edit({"remove": [{"id": "r2", "start": "1", "end": "2"}, {"id": "r2", "start": "3", "end": "4"},
                                                {"id": "../x", "start": "5", "end": "6"}]})
        self.assertEqual([r["id"] for r in s["remove"]], ["r2", "r3", "r4"])

    def test_the_editor_has_its_own_voice_folder(self):
        home = es.voice_home(self.video)
        self.assertEqual(home, self.video)
        self.assertEqual(vr.take_path(home, "c1-t1.flac"), os.path.join(self.dir, "a.edit", "voice", "rec", "c1-t1.flac"))
        self.assertEqual(vr.take_path(self.video, "c1-t1.flac"), os.path.join(self.dir, "a.voiceover", "rec", "c1-t1.flac"))

    def test_names_follow_time(self):
        s = dict(es.default_edit(), remove=[{"id": "r1", "start": "00:00:50.000", "end": "00:01:00.000"},
                                            {"id": "r2", "start": "00:00:01.000", "end": "00:00:02.000"}])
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
