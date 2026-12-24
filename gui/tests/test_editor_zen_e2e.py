"""Zen mode from the outside: the REAL window on the whole screen, the REAL embedded mpv, ffmpeg's lavfi instead of a microphone.
Only the place of the pointer is made up. VFAST_SHOTS=<folder> saves a picture of every state."""
import copy
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PIL import ImageChops, ImageGrab  # noqa: E402

from core.paths import ffmpeg_path, mpv_path  # noqa: E402
from editor.zen import GRACE, LEAVE  # noqa: E402
from tests import test_editor_e2e as e2e  # noqa: E402
from tests.test_editor_voice_e2e import MIC  # noqa: E402


@unittest.skipUnless(os.path.exists(ffmpeg_path()) and os.path.exists(mpv_path()), "bundled ffmpeg / mpv missing")
class ZenJob(e2e.WholeJob):
    test_edit_close_reopen_render = test_an_edit_of_version_1 = None          # those have their own file

    def setUp(self):
        super().setUp()
        for p in (mock.patch("editor.recording.list_microphones", lambda: ["USB Microphone (test)"]),
                  mock.patch("core.vo_record.dshow_input", lambda mic: ["-re", "-f", "lavfi", "-i", MIC])):
            p.start()
            self.addCleanup(p.stop)

    def opened(self):
        self.win.open_video(self.video)
        yield from self.until(lambda: self.win.ws is not None)
        ws = self.ws = self.win.ws
        yield from self.until(lambda: ws.embed.is_running() and self.ask("time-pos") is not None and not ws.embed.loading)
        self.win.attributes("-topmost", True)
        self.point = (600, 300)
        ws.winfo_pointerxy = lambda: self.point
        yield 0.4

    def seen(self):
        return bool(self.ws.foot.winfo_ismapped()), bool(self.ws.side.winfo_ismapped())

    def wait_seen(self, timeline, panel, seconds=4.0):
        """How long it took."""
        t = time.monotonic()
        yield from self.until(lambda: self.seen() == (timeline, panel), seconds)
        self.took = time.monotonic() - t

    def bar(self):
        return self.ask("user-data/osc/visibility")

    def state(self):
        ws, tl = self.ws, self.ws.timeline
        return (copy.deepcopy(ws.model.spec), ws.model.selected, ws.t, id(ws.page), ws.embed.proc.pid, ws.embed._rev, (tl.vp.t0, tl.vp.t1),
                self.win.geometry(), self.win.state(), ws.stage.winfo_width(), ws.stage.winfo_height(), round(self.ask("time-pos"), 3))

    # ---- in and out --------------------------------------------------------------------------------------------------------
    def ways(self):
        yield from self.opened()
        win, ws, m = self.win, self.ws, self.ws.model
        ws.seek(10)
        yield from self.player_at(10)
        ws.split()
        m.add("overlay", 12, "text")
        ws.seek(13)
        yield from self.player_at(13)
        yield 0.5
        self.shot("usual")
        usual = win.geometry()
        screen = (win.winfo_screenwidth(), win.winfo_screenheight())
        ways = {"key": lambda: self.key("<F11>"), "button": ws.zen_button.invoke,
                "menu": lambda: ws.menu.invoke("Exit zen mode" if ws.zen else "Zen mode")}
        for name, way in ways.items():
            if name == "menu":                                                # also from a maximised window
                win.state("zoomed")
                yield 0.5
            before = self.state()
            way()
            yield from self.until(lambda: self.bar() == "never")
            yield 0.4
            self.assertEqual((ws.winfo_width(), ws.winfo_height(), ws.stage.winfo_width(), ws.stage.winfo_height()), screen * 2, name)
            self.assertEqual((win.winfo_rootx(), win.winfo_rooty()), (0, 0))
            self.assertEqual(self.seen(), (True, True))
            yield from self.sees(390)
            if name == "key":
                self.shot("zen_paused_text")
            way()
            yield from self.until(lambda: self.bar() == "always")
            yield 0.5
            self.assertEqual(self.state(), before, name)
            yield from self.sees(390)
        self.assertEqual(win.state(), "zoomed")
        win.state("normal")
        yield 0.3
        self.assertEqual(win.geometry(), usual)
        win.geometry("760x520")
        yield 0.6
        self.shot("usual_760")
        ws.zen_tip.show()
        self.shot("usual_760_tip")
        ws.zen_tip.hide()

    def test_in_and_out(self):
        self.run_window(self.ways)

    # ---- what is seen when ----------------------------------------------------------------------------------------------------
    def states(self):
        yield from self.opened()
        ws, m = self.ws, self.ws.model
        self.key("<F11>")
        yield from self.until(lambda: self.bar() == "never")
        yield from self.wait_seen(True, False)
        self.shot("zen_nothing_selected")
        ws.seek(10)
        yield from self.player_at(10)
        ws.split()
        yield from self.wait_seen(True, True)
        yield 0.3
        self.shot("zen_clip")

        gone = []                                                              # Space twice quickly, five times: nothing goes, nothing moves
        for w in (ws.foot, ws.side):
            w.bind("<Unmap>", lambda e: gone.append(e.widget), add="+")
        rx, ry = ws.side.winfo_rootx(), ws.side.winfo_rooty()
        area = (rx + 3, ry + 3, rx + ws.side.winfo_width() - 3, ry + ws.side.winfo_height() - 3)
        first, other, grabs = ImageGrab.grab(area), 0, 0
        for _ in range(5):
            for playing in (True, False):
                self.key("<space>")
                yield from self.until(lambda: ws.playing == playing, 2)
                for _ in range(4):
                    grabs += 1
                    other += ImageChops.difference(first, ImageGrab.grab(area)).getbbox() is not None
                    yield 0.03
        self.assertEqual((gone, other), ([], 0), grabs)
        self.assertGreater(ws.t, 10)

        self.key("<space>")                                                    # playing: all goes after a moment, a pause brings it back
        yield from self.until(lambda: ws.playing)
        yield from self.wait_seen(False, False)
        self.assertAlmostEqual(self.took, GRACE, delta=0.4)
        self.shot("zen_playing")
        self.key("<space>")
        yield from self.wait_seen(True, True)
        self.assertLess(self.took, 0.4)

        self.key("<space>")                                                    # the pointer goes down while it plays
        yield from self.wait_seen(False, False)
        self.point = (600, ws.winfo_height() - 20)
        yield from self.wait_seen(True, False)
        self.assertLess(self.took, 0.4)
        self.assertFalse(self.ask("pause"))
        yield 1.2
        self.assertEqual(self.seen(), (True, False))
        self.shot("zen_playing_pointer")
        self.point = (600, 300)
        yield from self.wait_seen(False, False)
        self.assertAlmostEqual(self.took, LEAVE, delta=0.4)
        self.key("<space>")
        yield from self.wait_seen(True, True)

        self.key("<KeyPress-h>")                                               # H; a pause does not bring them back, the pointer does
        yield from self.wait_seen(False, False)
        yield 0.3
        self.shot("zen_h")
        self.key("<space>")
        yield from self.until(lambda: ws.playing)
        self.key("<space>")
        yield from self.until(lambda: not ws.playing)
        yield 0.4
        self.assertEqual(self.seen(), (False, False))
        self.key("<KeyPress-h>")
        yield from self.wait_seen(True, True)
        self.key("<KeyPress-h>")
        yield from self.wait_seen(False, False)
        self.point = (600, ws.winfo_height() - 20)
        yield from self.wait_seen(True, True)
        self.point = (600, 300)

        self.press("Render", ws.zen.tools)                                     # a page that was opened stays while it plays
        yield 0.3
        self.shot("zen_render")
        self.key("<space>")
        yield from self.wait_seen(False, True)
        self.key("<space>")
        yield from self.wait_seen(True, True)
        self.key("<Escape>")
        yield from self.wait_seen(True, False)

    def test_what_is_seen(self):
        self.run_window(self.states)

    # ---- recording and moving -------------------------------------------------------------------------------------------------------
    def work(self):
        yield from self.opened()
        ws, m = self.ws, self.ws.model
        self.key("<F11>")
        yield from self.until(lambda: self.bar() == "never")
        ws.seek(5)
        yield from self.player_at(5)
        self.press("Voice", ws.bar)
        yield from self.wait_seen(True, True)
        yield from self.until(lambda: ws.mics.names)
        yield 0.3
        self.shot("zen_cue")
        self.key("<KeyPress-r>")
        yield from self.until(lambda: ws.zen.rec.winfo_ismapped() and not ws.side.winfo_ismapped())
        yield 0.2
        self.shot("zen_count")
        yield from self.until(lambda: ws.rec.seconds > GRACE + 0.4)
        self.assertEqual(self.seen(), (False, False))
        self.assertTrue(ws.zen.rec.winfo_ismapped())
        self.assertIn("●", ws.zen.rec.clock.cget("text"))
        self.shot("zen_recording")
        ws.zen.rec.stop.invoke()
        yield from self.until(lambda: not ws.rec.busy)
        yield from self.wait_seen(True, True)
        self.assertFalse(ws.zen.rec.winfo_ismapped())
        self.assertEqual(len(m.current["takes"]), 1)
        yield from self.until(lambda: self.ask("volume") == 100)

        ws.seek(20)
        yield from self.player_at(20)
        ws._add_time = None
        ws.overlay_menu.invoke(1)                                              # Blur
        yield from self.wait_seen(True, True)
        self.press("Move on the video", ws.page)
        yield from self.until(lambda: ws.moving)
        yield from self.wait_seen(False, True)                                 # its pause does not bring the timeline
        yield 0.3
        self.shot("zen_move")
        self.point = (600, ws.winfo_height() - 20)                             # nor does the pointer: something may stand there
        yield 0.4
        self.assertEqual(self.seen(), (False, True))
        st, was = ws.stage, (m.current["x"], m.current["y"])
        x1, y1, x2, y2 = st._on_canvas(st._current_box())
        x, y = round((x1 + x2) / 2), round((y1 + y2) / 2)
        st.canvas.event_generate("<ButtonPress-1>", x=x, y=y)
        st.canvas.event_generate("<B1-Motion>", x=x + 80, y=y + 60, state=0x100)
        yield 0.1
        self.assertEqual(self.seen(), (False, False))
        self.shot("zen_dragging")
        st.canvas.event_generate("<ButtonRelease-1>", x=x + 80, y=y + 60)
        yield from self.wait_seen(False, True)
        moved = (m.current["x"] - was[0], m.current["y"] - was[1])
        for a, b in zip(moved, (80 / st._scale, 60 / st._scale)):
            self.assertAlmostEqual(a, b, delta=2)
        self.point = (600, 300)
        self.press("Done moving", ws.page)
        yield from self.wait_seen(True, True)
        self.assertTrue(ws.embed.winfo_ismapped())
        yield from self.player_at(20)
        self.key("<Escape>")                                                   # the selection, then zen mode
        yield from self.wait_seen(True, False)
        self.key("<Escape>")
        yield from self.until(lambda: self.bar() == "always")
        self.assertIsNone(ws.zen)
        yield from self.sees(600)

    def test_recording_and_moving(self):
        self.run_window(self.work)


if __name__ == "__main__":
    unittest.main()
