"""Arranging from the outside: the REAL window, mpv and ffmpeg. Two highlights copied to the start, an intro of another size and
rate without sound, a clip that was filmed turned, moved and pasted clips; close, open again, render, and measure the file.
VFAST_SHOTS=<folder> also saves a picture of every screen, at the usual size, at 760x520 and at 1366x768."""
import array
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PIL import Image  # noqa: E402

from core import clipspec as cs, voiceover as vo  # noqa: E402
from core.clip_render import load_media  # noqa: E402
from core.mpv_ipc import send_command  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402
from tests import test_editor_e2e as base  # noqa: E402
from tests.test_clip_render import make  # noqa: E402

W, H, FPS = 640, 360, 30
WHOLE, INTRO = (0, 0, 640, 360), (80, 0, 480, 360)          # where the number bars of a file lie in the project's picture


def number(pixels):
    return sum((v > 125) << b for b, v in enumerate(pixels))


@unittest.skipUnless(os.path.exists(ffmpeg_path()) and os.path.exists(mpv_path()), "bundled ffmpeg / mpv missing")
class Arrange(base.WholeJob):
    test_edit_close_reopen_render = test_an_edit_of_version_1 = None          # run where they are written

    def setUp(self):
        with mock.patch.object(base, "make_source", lambda path: make(path, 40, W, H, FPS, audio=440)):
            super().setUp()
        self.intro, self.side = os.path.join(self.dir, "intro, é.mp4"), os.path.join(self.dir, "side.mp4")
        make(self.intro, 3, 480, 360, 25, audio=0)
        make(os.path.join(self.dir, "s.mp4"), 4, W, H, FPS, audio=880, turn=True)
        base.ff("-display_rotation", "90", "-i", os.path.join(self.dir, "s.mp4"), "-c", "copy", self.side)
        os.remove(os.path.join(self.dir, "s.mp4"))

    def shows(self, n, box=WHOLE):
        """The number in the player's picture, read where this kind of file has it."""
        x, y, w, h = box
        seen = []

        def look():
            im = self.frame().crop((x, y + h // 18, x + w, y + h // 18 + h // 9)).resize((16, 1), Image.BOX)
            seen.append(number([im.getpixel((b, 0)) for b in range(16)]))
            return seen[-1] == n
        try:
            yield from self.until(look, 4)
        except AssertionError:
            self.fail(f"the player shows {seen[-1]}, not {n}")

    def add_video(self, path):
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=(path,)):
            self.press("Video…", self.win)
        n = len(self.win.ws.model.seq.items)
        yield from self.until(lambda: len(self.win.ws.model.seq.items) > n)

    def at(self, t):
        """The playhead exactly there (a pixel of the timeline is more than a frame)."""
        self.win.ws.seek(t)
        yield from self.player_at(t)

    def edit(self):
        win = self.win
        win.open_video(self.video)
        yield from self.until(lambda: win.ws is not None)
        ws, m = win.ws, win.ws.model
        yield from self.until(lambda: ws.embed.is_running() and self.ask("time-pos") is not None and not ws.embed.loading)
        yield from self.until(lambda: ws.waves.get(m.source))
        self.shot("7_opened")

        yield from self.at(25)                                                  # a blur and a cue in the first highlight
        ws._add_time = None
        ws.overlay_menu.invoke(1)
        blur = m.selected[1]
        m.set_span("overlay", blur, 25, 27)
        m.place(blur, x=200, y=240, w=120, h=80)
        m.add("voice", 26)
        for a, b in ((24, 28), (10, 12)):                                       # S, S, Copy to start
            shift = m.total - 40
            for t in (a, b):
                yield from self.at(t + shift)
                self.key("<KeyPress-s>")
                yield 0.1
            self.press("Copy to start", ws.page)
            self.assertIn("Copied to the start", ws.said.cget("text"))
            if a == 24:
                self.assertIn("1 overlay and 1 cue came along.", ws.said.cget("text"))      # the cue too (since 2026-12-29)
                self.shot("7_highlight")
        self.assertEqual([(p.clip.start, p.clip.end) for p in m.seq.items[:2]], [(24, 28), (10, 12)])
        yield from self.at(1.5)
        yield from self.shows(25 * FPS + 15)
        self.assertLess(self.spread(), 40)                                      # the copy is blurred in the player too

        yield from self.at(6)                                                   # the intro goes behind the highlights
        yield from self.add_video(self.intro)
        self.assertEqual((m.seq.items[2].clip.file, m.total, round(ws.t, 3)), ("m2", 49, 6))
        yield from self.player_at(6)
        yield from self.shows(0, INTRO)
        yield from self.at(8)
        yield from self.shows(50, INTRO)
        self.shot("7_intro")
        yield from self.at(9)                                                   # the turned one right behind it
        yield from self.add_video(self.side)
        yield from self.player_at(9)
        yield from self.shows(0)
        yield from self.at(11)
        yield from self.shows(60)
        self.shot("7_turned")
        yield from self.at(5.9)
        yield from self.shows(12 * FPS - 3)
        yield from self.at(8.8)                                                 # between two frames of 25 fps mpv takes the later one
        yield from self.shows(70, INTRO)

        k = len(m.seq.items)                                                     # with the mouse to the very end
        self.click(11, self.track_y(0))
        yield from self.player_at(ws.t)
        c, y = ws.timeline.canvas, self.track_y(0)
        c.event_generate("<ButtonPress-1>", x=self.x(11), y=y)
        for t in (15, 30, 52.8):
            c.event_generate("<B1-Motion>", x=self.x(t), y=y, state=0x100)
            win.update()
        self.shot("7_dragging")
        c.event_generate("<ButtonRelease-1>", x=self.x(52.8), y=y)
        yield 0.1
        self.assertEqual((m.seq.items[-1].clip.file, len(m.seq.items), m.total), ("m3", k, 53))
        yield from self.at(51)
        yield from self.shows(60)

        self.key("<Alt-Left>")                                                  # and back past one neighbour, and again to the end
        yield 0.1
        self.assertEqual(m.seq.items[-2].clip.file, "m3")
        self.key("<Alt-Right>")
        yield 0.1
        self.assertEqual(m.seq.items[-1].clip.file, "m3")
        yield from self.player_at(ws.t)

        self.key("<Control-c>")                                                 # pasted into the recording: 0-10 of it is at 9-19
        yield from self.at(14)
        self.key("<Control-v>")
        yield from self.player_at(18)
        self.assertEqual(m.total, 57)
        yield from self.shows(5 * FPS)
        yield from self.at(17)
        yield from self.shows(3 * FPS)
        self.shot("7_pasted")

        c.event_generate("<ButtonPress-1>", x=self.x(7), y=y, state=1)          # two clips: Shift+click
        c.event_generate("<ButtonRelease-1>", x=self.x(7), y=y, state=1)
        yield 0.1
        self.assertEqual(len(m.selected_clips), 2)
        self.shot("7_several")

        ws._add_time = None                                                     # a text over the blur of the copy, sent behind it
        yield from self.at(1.5)
        ws.overlay_menu.invoke(0)
        text = m.selected[1]
        m.set_span("overlay", text, 1, 3)
        m.update_row("overlay", text, text="behind")
        m.place(text, x=190, y=250)
        yield 0.2
        self.press("Send backward", ws.page)
        yield 0.3
        self.shot("7_stacking")
        m.delete("overlay", text)

        ws.seek(5)                                                              # playing over three kinds of files
        yield from self.player_at(5)
        yield 0.3
        self.key("<space>")
        yield 5.0
        self.assertGreater(ws.t, 9.2)
        self.assertLess(ws.t, 10.6)
        dropped = (self.ask("frame-drop-count") or 0) + (self.ask("decoder-frame-drop-count") or 0)
        self.key("<space>")
        yield 0.3
        print(f"played 5 s over intro and recording: at {ws.t:.2f} s, {dropped} frames dropped")

        if os.environ.get("VFAST_SHOTS"):
            for w, h in ((760, 520), (1366, 768 - 40)):
                win.geometry(f"{w}x{h}+0+0")
                yield 0.4
                ws.show_block("clips", m.seq.items[4].clip.id)
                yield 0.2
                self.shot(f"7_{w}_clip")
                m.select_clips([p.clip.id for p in m.seq.items[:3]])
                yield 0.2
                self.shot(f"7_{w}_several")
                ws.show_block("overlay", blur)
                m.add("overlay", m.span("overlay", blur)[0], "text")
                yield 0.4
                self.shot(f"7_{w}_text")
                m.undo()
                ws.show_block()
                yield 0.2
                self.shot(f"7_{w}_project")
                self.key("<F1>")
                yield 0.2
                self.shot(f"7_{w}_keys")
        ws.escape()
        yield from self.until(lambda: m.save_state == "saved")
        self.kept, self.stopped_at = __import__("copy").deepcopy(m.spec), ws.t

    def spread(self):
        im = self.frame().crop((210, 260, 310, 300))
        lo, hi = im.getextrema()
        return hi - lo

    def test_highlights_intro_recording(self):
        self.run_window(self.edit)
        folder = os.path.join(cs.work_dir(self.video), "waves")
        self.assertEqual(len(os.listdir(folder)), 2)                             # the recording and the turned one; the intro is silent
        with mock.patch("editor.waves.peaks", side_effect=AssertionError("worked out again")):
            self.run_window(self.again)

        media = load_media(self.video, self.kept)
        seq = cs.sequence_of(self.kept, media)
        self.assertEqual([p.clip.file for p in seq.items], ["m1", "m1", "m2", "m1", "m3", "m1", "m1", "m1", "m1", "m1", "m3"])
        self.assertAlmostEqual(seq.length, 57, delta=0.001)

        def read(box):
            x, y, w, h = box
            raw = base.gray(self.out, f"crop={w}:{h // 9}:{x}:{y + h // 18},scale=16:1:flags=area", 16)
            return [number(f) for f in raw]
        main, intro = read(WHOLE), read(INTRO)
        got = main[:180] + intro[180:270] + main[270:]
        side = list(range(4 * FPS))
        want = [*range(720, 840), *range(300, 360), *[int((j / 30 + 0.2033 / 30) * 25) for j in range(90)],
                *range(0, 150), *side, *range(150, 1200), *side]
        self.assertEqual(len(got), 57 * FPS)
        wrong = [(k, a, b) for k, (a, b) in enumerate(zip(got, want)) if a != b]
        self.assertEqual(wrong, [])
        self.assertAlmostEqual(vo.audio_duration(self.out), 57, delta=0.06)

        # the blur: on the copy at 1-3 s and on the original, nowhere else
        flat = [max(f) - min(f) < 40 for f in base.gray(self.out, "crop=100:2:210:270", 200)]
        spans = [cs.visible(fx, seq)[0] for fx in self.kept["overlay"]]
        on = [any(a <= k < b for a, b in spans) for k in range(len(flat))]
        self.assertEqual(sorted(spans), [(30, 90), (38 * FPS, 40 * FPS)])
        bars = [k for k in range(len(flat)) if flat[k] != on[k]]
        self.assertEqual(bars, [])

        rate = 8000
        raw = array.array("h", base.ff("-i", self.out, "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"))

        def tone(t):
            """(loud enough, Hz by zero crossings) in the half second after t."""
            a = raw[int(t * rate):int((t + 0.5) * rate)]
            return max(a) > 1000, sum((p < 0) != (q < 0) for p, q in zip(a, a[1:]))
        for t, hz in ((0.5, 440), (4.5, 440), (10, 440), (14.5, 880), (17.2, 880), (18.5, 440), (45, 440), (54, 880)):
            loud, crossings = tone(t)
            self.assertTrue(loud, t)
            self.assertAlmostEqual(crossings, hz, delta=12, msg=t)
        self.assertLess(max(raw[int(6.1 * rate):int(8.9 * rate)]), 30)            # the intro has none
        first = next(k for k in range(int(8.5 * rate), len(raw)) if abs(raw[k]) > 1000) / rate
        self.assertAlmostEqual(first, 9, delta=0.03)                             # and what follows starts where it should
        print(f"render: {len(got)} frames right, sound after the intro at {first:.3f} s (computed 9.000)")


if __name__ == "__main__":
    unittest.main()
