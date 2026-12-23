"""vfast Editor from the outside: the REAL window, the REAL embedded mpv and REAL ffmpeg. Open a video, add Remove, Speed-up,
Text, Blur and Image, close, open again, render, and measure the file. VFAST_SHOTS=<folder> also saves a picture of every screen."""
import json
import os
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PIL import Image, ImageGrab, ImageStat  # noqa: E402

from core import editspec as es, voiceover as vo  # noqa: E402
from core.edit_render import probe  # noqa: E402
from core.mpv_ipc import query_property, send_command  # noqa: E402
from core.overlay_assets import effect_size  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402
from tests.test_editor_voice import FakeEleven  # noqa: E402
from tests.test_editor_window import FakeRegistry  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
W, H, FPS, SECONDS = 640, 360, 30, 40
STRIPES = (400, 200, 200, 120)            # an area with fine stripes: blurred = flat


def ff(*args):
    r = subprocess.run([ffmpeg_path(), "-v", "error", "-y", *args], capture_output=True, creationflags=NOWIN)
    if r.returncode:
        raise AssertionError(r.stderr.decode("utf-8", "replace")[-800:])
    return r.stdout


def make_source(path):
    """Every frame carries its number (16 bars, top 40 rows); grey; stripes; 440 Hz."""
    x, y, w, h = STRIPES
    ff("-f", "lavfi", "-i", f"color=gray:s=160x90:r={FPS}:d={SECONDS},format=gray,geq=lum='if(mod(floor(N/pow(2,floor(X/10))),2),235,16)',"
       f"scale={W}:40:flags=neighbor,pad={W}:{H}:0:0:0x808080", "-f", "lavfi", "-i",
       f"color=gray:s={w}x{h}:r=1:d=1,format=gray,geq=lum='if(lt(mod(X,8),4),20,235)',loop=-1:1:0,fps={FPS}", "-f", "lavfi", "-i",
       f"sine=frequency=440:duration={SECONDS}", "-filter_complex", f"[0:v][1:v]overlay={x}:{y}:shortest=0,trim=duration={SECONDS},setsar=1[v]",
       "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac",
       "-t", str(SECONDS), path)


def gray(path, vf, size):
    raw = ff("-i", path, "-an", "-vf", vf + ",format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-")
    return [raw[i:i + size] for i in range(0, len(raw), size)]


@unittest.skipUnless(os.path.exists(ffmpeg_path()) and os.path.exists(mpv_path()), "bundled ffmpeg / mpv missing")
class WholeJob(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.video = os.path.join(self.dir, "it's a [test], 100%.mp4")
        make_source(self.video)
        self.logo = os.path.join(self.dir, "logo.png")
        Image.new("RGB", (100, 50), "#ffffff").save(self.logo)
        env = mock.patch.dict(os.environ, {"VFAST_SETTINGS": os.path.join(self.dir, "settings.json")})
        # nothing of this computer: no key, no network, no microphone
        for p in (env, mock.patch("editor.key_store.registry", FakeRegistry()),
                  mock.patch("core.voiceover.urllib_transport", FakeEleven()), mock.patch("editor.recording.list_microphones", list)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop(vo.ENV_KEY, None)

    # ---- driving a window under its own mainloop ---------------------------------------------------------------
    def run_window(self, script):
        from editor.window import EditorWindow
        try:
            self.win = EditorWindow()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        failed = []

        def step(gen):
            try:
                wait = next(gen)
            except StopIteration:
                self.win.on_close()
                return
            except BaseException as exc:
                failed.append(exc)
                self.win.on_close()
                return
            self.win.after(int(wait * 1000), step, gen)

        def bad(kind, exc, tb):
            failed.append(exc)
        self.win.report_callback_exception = bad
        self.win.after(200, step, script())
        self.win.mainloop()
        if failed:
            raise failed[0]

    def until(self, what, seconds=15.0):
        end = time.time() + seconds
        while not what():
            if time.time() > end:
                self.fail(f"waited {seconds} s in vain")
            yield 0.05

    def ask(self, prop):
        return query_property(self.win.ws.embed.pipe_name, prop, timeout=1.5)

    def player_at(self, t):
        yield from self.until(lambda: abs((self.ask("time-pos") or -9) - t) < 0.06)

    def x(self, t):
        return round(self.win.ws.timeline.vp.x_of(t))

    def track_y(self, k):
        v = self.win.ws.timeline
        return v._lane_y0() + v._first_row[k] * v.LANE_H + v.LANE_H // 2

    def click(self, t, y=10):
        c = self.win.ws.timeline.canvas
        c.event_generate("<ButtonPress-1>", x=self.x(t), y=y)
        c.event_generate("<ButtonRelease-1>", x=self.x(t), y=y)

    def key(self, seq):
        self.win.focus_force()
        self.win.update()
        self.win.event_generate(seq)

    def frame(self):
        """What mpv shows now, overlays included, without its bar."""
        path = os.path.join(self.dir, "shown.png")
        send_command(self.win.ws.embed.pipe_name, ["screenshot-to-file", path, "video"], timeout=5)
        with Image.open(path) as im:
            return im.convert("L")

    def shot(self, name):
        folder = os.environ.get("VFAST_SHOTS")
        if folder:
            self.win.attributes("-topmost", True)
            self.win.update()
            time.sleep(0.25)
            self.win.update()
            x, y = self.win.winfo_rootx(), self.win.winfo_rooty()
            ImageGrab.grab((x, y, x + self.win.winfo_width(), y + self.win.winfo_height())).save(os.path.join(folder, name + ".png"))

    # ---- the job ---------------------------------------------------------------------------------------------------
    def edit(self):
        win = self.win
        self.shot("start_empty")
        win.open_video(self.video)
        yield from self.until(lambda: win.ws is not None)
        ws, m = win.ws, win.ws.model
        yield from self.until(lambda: ws.embed.is_running() and self.ask("time-pos") is not None)
        self.assertTrue(self.ask("pause"))
        yield 0.5
        self.shot("project_empty")

        self.click(10)                                                    # the ruler
        yield from self.player_at(10)
        ws.add_here("remove")
        self.click(14)
        yield from self.player_at(14)
        self.key("<KeyPress-o>")
        yield 0.1
        self.assertEqual([(r["start"], r["end"]) for r in m.spec["remove"]], [("00:00:10.000", "00:00:14.000")])
        self.shot("remove")

        c = ws.timeline.canvas                                            # double-click on the Speed-up track
        for _ in range(2):
            c.event_generate("<ButtonPress-1>", x=self.x(20), y=self.track_y(1))
            c.event_generate("<ButtonRelease-1>", x=self.x(20), y=self.track_y(1))
        yield 0.7
        self.assertEqual(len(m.spec["fast"]), 1)
        fast = m.selected
        m.set_span(*fast, 20, 25)
        yield 0.1
        y, x1, x2 = self.track_y(1), self.x(25), self.x(29)               # drag its right edge
        c.event_generate("<ButtonPress-1>", x=x1, y=y)
        for x in ((x1 + x2) // 2, x2):
            c.event_generate("<B1-Motion>", x=x, y=y, state=0x100)
        c.event_generate("<ButtonRelease-1>", x=x2, y=y)
        yield 0.1
        self.assertAlmostEqual(m.span(*fast)[1], 29, delta=0.1)
        m.set_span(*fast, 20, 29)
        self.shot("speedup")

        self.click(16)
        yield from self.player_at(16)
        ws._add_time = None
        ws.overlay_menu.invoke(0)                                         # Text
        ws.page.box.delete("1.0", "end")
        ws.page.box.insert("1.0", "Langkah 1:\n100% siap")
        ws.page.box.event_generate("<KeyRelease>")
        ws.page._typed()
        text = m.selected[1]
        m.set_span("overlay", text, 16, 19)
        m.place(text, x=40, y=250)
        yield 0.6
        fx = m.current
        w, h = effect_size(fx)
        self.assertLess(self.frame().getpixel((fx["x"] + 3, fx["y"] + h // 2)), 90)          # its dark ground is live in mpv
        self.shot("text")

        self.click(24)
        yield from self.player_at(24)
        ws._add_time = None
        ws.overlay_menu.invoke(1)                                         # Blur
        blur = m.selected[1]
        m.set_span("overlay", blur, 24, 33)
        m.place(blur, w=140, h=80)
        ws.toggle_move()
        yield from self.until(lambda: ws.moving)
        yield 0.2
        self.assertTrue(ws.stage.canvas.winfo_ismapped() and not ws.embed.winfo_ismapped())
        st = ws.stage                                                     # drag its body to the stripes
        x1, y1, x2, y2 = st._on_canvas(st._current_box())
        gx, gy = round((x1 + x2) / 2), round((y1 + y2) / 2)
        k, box = st._scale, st._current_box()
        tx, ty = gx + round((430 - box[0]) * k), gy + round((220 - box[1]) * k)
        st.canvas.event_generate("<ButtonPress-1>", x=gx, y=gy)
        st.canvas.event_generate("<B1-Motion>", x=(gx + tx) // 2, y=(gy + ty) // 2, state=0x100)
        st.canvas.event_generate("<B1-Motion>", x=tx, y=ty, state=0x100)
        self.shot("blur_moving")
        st.canvas.event_generate("<ButtonRelease-1>", x=tx, y=ty)
        yield 0.1
        self.assertLessEqual(max(abs(m.current["x"] - 430), abs(m.current["y"] - 220)), 3)
        m.place(blur, x=430, y=220)
        ws.toggle_move()
        yield 0.6
        self.assertTrue(ws.embed.winfo_ismapped() and not ws.stage.canvas.winfo_ismapped())
        self.assertLess(ImageStat.Stat(self.frame().crop((460, 240, 540, 280))).stddev[0], 12)        # flat = blurred, live
        self.shot("blur")

        self.click(5)
        yield from self.player_at(5)
        ws._add_time = None
        with mock.patch("editor.workspace.filedialog.askopenfilename", return_value=self.logo):
            ws.overlay_menu.invoke(2)                                     # Image
        image = m.selected[1]
        m.set_span("overlay", image, 5, 8)
        m.place(image, x=300, y=100, w=100)
        yield 0.6
        self.assertGreater(self.frame().getpixel((350, 125)), 230)
        self.shot("image")

        self.key("<Control-z>")                                          # undo and redo with the keys
        yield 0.1
        self.assertNotEqual((m.row("overlay", image)["x"], m.row("overlay", image)["y"]), (300, 100))
        self.key("<Control-y>")
        yield 0.1
        self.assertEqual((m.row("overlay", image)["x"], m.row("overlay", image)["y"]), (300, 100))

        ws.toggle_result()                                                # playing skips the removed part
        self.click(9)
        yield from self.player_at(9)
        yield 0.3                                                         # a jump is "seek", then "pause": let both arrive
        self.key("<space>")
        yield 0.4
        self.shot("result_view")
        seen = []
        end = time.time() + 5
        while time.time() < end and (not seen or seen[-1] < 14.6):
            seen.append(self.ask("time-pos") or 0)
            yield 0.03
        self.assertGreater(seen[-1], 14.5)
        self.assertLessEqual(sum(10.15 < t < 13.9 for t in seen), 1, seen)
        self.assertTrue(ws.timeline.playing)
        self.key("<space>")
        ws.toggle_result()
        yield 0.3
        self.assertTrue(self.ask("pause"))
        ws.escape()
        yield 0.2
        self.shot("project")
        yield from self.until(lambda: m.save_state == "saved")
        self.kept = json.loads(json.dumps(m.spec))
        self.stopped_at = ws.t

    def again(self):
        win = self.win
        self.shot("start_recent")
        row = win.start.list.winfo_children()[1]                          # the first Recent entry
        row._canvas.event_generate("<Button-1>")
        yield from self.until(lambda: win.ws is not None)
        ws = win.ws
        self.assertEqual(ws.model.spec, self.kept)
        yield from self.until(lambda: ws.embed.is_running() and self.ask("time-pos") is not None)
        self.assertAlmostEqual(self.ask("time-pos"), self.stopped_at, delta=0.1)
        yield 0.5
        self.assertTrue(self.ask("pause"))
        self.press("Render", ws)
        self.shot("render")
        self.press("Start", ws.page)
        yield from self.until(lambda: ws.job.fractions["picture"] > 0.05 or not ws.job.running, 60)
        self.shot("rendering")
        yield from self.until(lambda: not ws.job.running, 120)
        self.assertEqual(ws.job.state, "done", ws.job.result)
        yield 0.2
        self.shot("done")
        self.out = ws.job.result.output

    def press(self, text, where):
        import customtkinter as ctk

        def find(w):
            if isinstance(w, ctk.CTkButton) and w.cget("text") == text:
                return w
            return next((b for c in w.winfo_children() if (b := find(c))), None)
        b = find(where)
        self.assertIsNotNone(b, f"no button {text!r}")
        b.invoke()

    def test_edit_close_reopen_render(self):
        self.run_window(self.edit)
        saved = os.path.splitext(self.video)[0] + ".edit.json"
        self.assertTrue(os.path.isfile(saved))
        self.run_window(self.again)

        spec, src = self.kept, probe(self.video)
        tmap = es.time_map(spec, src.fps, src.duration)
        self.assertAlmostEqual(tmap.output_length, 40 - 4 - 9 + 3, delta=0.05)
        numbers = [sum((f[b] > 125) << b for b in range(16)) for f in gray(self.out, "crop=640:20:0:10,scale=16:1:flags=area", 16)]
        self.assertEqual(numbers, [p.a + (int(j * 3 + 1e-9) if p.fast else j) for p in tmap.pieces for j in range(p.n)])
        self.assertAlmostEqual(vo.audio_duration(self.out), tmap.output_length, delta=0.06)

        kinds = {fx["type"]: fx for fx in spec["overlay"]}
        spans = {fx["type"]: (round(fx["start"] * FPS), round(fx["end"] * FPS)) for fx in es.overlay_out(spec, tmap)}
        self.assertEqual(spans, {"text": (12 * FPS, 15 * FPS), "blur": (520, 23 * FPS), "image": (5 * FPS, 8 * FPS)})
        tw, th = effect_size(kinds["text"])

        def on(x, y, w, h, test):
            hit = [test(f) for f in gray(self.out, f"crop={w}:{h}:{x}:{y}", w * h)]
            return (hit.index(True), len(hit) - hit[::-1].index(True), sum(hit))
        a, b = spans["image"]
        self.assertEqual(on(302, 102, 96, 46, lambda f: min(f) > 225), (a, b, b - a))                       # inside: white
        self.assertEqual(on(290, 90, 8, 8, lambda f: min(f) > 225 or True)[2], len(numbers))
        outside = gray(self.out, "crop=120:8:290:90", 960)
        self.assertLess(max(max(f) for f in outside), 150)                                                   # above it: untouched
        a, b = spans["text"]
        self.assertEqual(on(42, 252, 6, th - 4, lambda f: max(f) < 100), (a, b, b - a))
        self.assertGreater(min(min(f) for f in gray(self.out, f"crop=8:{th // 2 * 2}:{40 + tw + 4}:250", 8 * (th // 2 * 2))), 105)
        a, b = spans["blur"]
        self.assertEqual(on(460, 240, 80, 40, lambda f: max(f) - min(f) < 60), (a, b, b - a))
        self.assertGreater(min(max(f) - min(f) for f in gray(self.out, "crop=40:8:440:302", 320)), 150)      # below it: stripes


if __name__ == "__main__":
    unittest.main()
