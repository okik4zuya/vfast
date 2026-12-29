"""Zen mode in the real window, without mpv (its play / pause is faked).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_zen_window"""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import customtkinter as ctk  # noqa: E402

from editor.inspector.clip import ClipPage  # noqa: E402
from editor.inspector.project import ProjectPage, ShortcutsPage  # noqa: E402
from editor.inspector.render import RenderPage  # noqa: E402
from tests.test_editor_window import WindowBase  # noqa: E402


class ZenWindow(WindowBase):
    def setUp(self):
        super().setUp()
        self.low = False
        for p in (mock.patch("editor.zen.Zen.pointer_low", lambda z: self.low), mock.patch("editor.zen.GRACE", 0.3),
                  mock.patch("editor.zen.LEAVE", 0.2)):
            p.start()
            self.addCleanup(p.stop)
        self.open()

    def enter(self):
        self.key("<F11>")
        self.pump(0.3)
        self.assertIsNotNone(self.ws.zen)

    def seen(self):
        self.pump(0.15)
        return bool(self.ws.foot.winfo_ismapped()), bool(self.ws.side.winfo_ismapped())

    def plays(self, on):
        self.ws.embed.on_playing(on)
        self.pump(0.05)

    def labels(self):
        return [self.ws.menu.entrycget(i, "label") for i in range(self.ws.menu.index("end") + 1)]

    def test_in_and_out_changes_nothing(self):
        self.go(20)
        self.ws.split()
        self.go(30)
        ws, tl = self.ws, self.ws.timeline
        tl.zoom(3.0)
        self.pump()

        def state():
            return (copy.deepcopy(self.m.spec), self.m.selected, ws.t, ws.page, self.m.history.can_redo, len(self.shown), len(self.seeks), len(self.loads),
                    (tl.vp.t0, tl.vp.t1), self.win.geometry(), ws.header.winfo_ismapped(), ws.side.grid_info()["column"], ws.foot.grid_info()["row"],
                    ws.stage.grid_info()["rowspan"], self.labels())
        before, size = state(), (ws.stage.winfo_width(), ws.stage.winfo_height())
        for way in (lambda: self.key("<F11>"), ws.zen_button.invoke, lambda: ws.menu.invoke("*zen mode") if ws.zen else ws.menu.invoke("Zen mode")):
            way()
            self.pump(0.4)
            self.assertIsNotNone(ws.zen)
            self.assertFalse(ws.header.winfo_ismapped())
            self.assertEqual((ws.stage.winfo_width(), ws.stage.winfo_height()), (self.win.winfo_screenwidth(), self.win.winfo_screenheight()))
            self.assertEqual(ws.zen_tip.text(), "Exit zen mode (F11)")
            self.assertIn("Exit zen mode", self.labels())
            self.assertIn("Project", self.labels())
            way()
            self.pump(0.4)
            self.assertIsNone(ws.zen)
            self.assertEqual(state(), before)
            self.assertEqual((ws.stage.winfo_width(), ws.stage.winfo_height()), size)
            self.assertEqual(ws.zen_tip.text(), "Zen mode (F11)")

    def test_everything_can_be_reached(self):
        usual = {t for t in self.buttons(self.win) if t}
        self.enter()
        now = {b.cget("text"): b for b in self.widgets(self.ws.bar, ctk.CTkButton)}
        self.assertLessEqual({"Split", "Delete", "Video…", "Overlay ▾", "Voice", "Fit", "↶", "↷", "•••", "Render", "Hide (H)"}, set(now))
        self.assertLessEqual(usual, set(self.buttons(self.win)))
        self.go(20)
        now["Split"].invoke()
        self.pump()
        self.assertEqual(self.seen(), (True, True))
        self.assertIsInstance(self.ws.page, ClipPage)
        now["↶"].invoke()
        self.pump()
        self.assertEqual(len(self.m.rows("clips")), 1)
        self.assertEqual(now["↷"].cget("state"), "normal")
        now["Render"].invoke()
        self.assertEqual(self.seen(), (True, True))
        self.assertIsInstance(self.ws.page, RenderPage)
        self.press("✕")
        self.assertEqual(self.seen(), (True, False))                           # nothing selected: Project does not come up by itself
        self.ws.menu.invoke("Project")
        self.assertEqual(self.seen(), (True, True))
        self.assertIsInstance(self.ws.page, ProjectPage)
        self.press("✕")
        self.assertEqual(self.seen(), (True, False))

    def test_playing_and_h(self):
        self.enter()
        self.assertEqual(self.seen(), (True, False))
        self.go(20)
        self.ws.split()
        self.assertEqual(self.seen(), (True, True))
        self.plays(True)
        self.pump(0.4)
        self.assertEqual(self.seen(), (False, False))
        self.low = True
        self.assertEqual(self.seen(), (True, False))
        self.low = False
        self.plays(False)
        self.assertEqual(self.seen(), (True, True))
        self.key("<KeyPress-h>")
        self.assertEqual(self.seen(), (False, False))
        self.key("<F1>")
        self.assertEqual(self.seen(), (True, True))
        self.assertIsInstance(self.ws.page, ShortcutsPage)
        self.assertIn("F11", self.text())
        self.plays(True)
        self.pump(0.4)
        self.assertEqual(self.seen(), (False, True))                           # it stays until it is closed

    def test_h_is_a_letter_while_typing_and_nothing_in_the_usual_mode(self):
        self.key("<KeyPress-h>")
        self.assertTrue(self.ws.foot.winfo_ismapped() and self.ws.side.winfo_ismapped())
        self.enter()
        self.m.add("overlay", 5, "text")
        self.pump(0.2)
        box = self.ws.page.box
        self.key("<KeyPress-h>", box._textbox)
        self.assertIn("h", box.get("1.0", "end-1c"))
        self.assertEqual(self.seen(), (True, True))
        self.plays(True)
        self.pump(0.5)
        self.assertEqual(self.seen(), (False, True))                           # typing: the panel stays

    def test_pin(self):
        self.enter()
        self.go(20)
        self.ws.split()
        self.pump()
        self.press("Pin")
        self.plays(True)
        self.pump(0.5)
        self.assertEqual(self.seen(), (False, True))
        self.press("Pinned")
        self.assertEqual(self.seen(), (False, False))

    def test_esc_in_steps(self):
        self.enter()
        self.m.add("overlay", 5, "text")
        self.pump(0.1)
        self.key("<Escape>", self.ws.page.box._textbox)
        self.assertIsNotNone(self.m.selected)
        self.key("<Escape>")
        self.assertIsNone(self.m.selected)
        self.assertEqual(self.seen(), (True, False))
        self.key("<Escape>")
        self.pump(0.2)
        self.assertIsNone(self.ws.zen)

    def test_messages_and_problems_are_seen(self):
        self.enter()
        self.assertNotIn("! 1", self.buttons(self.ws.bar))
        self.m.notices.append("Something is wrong.")
        self.pump(0.2)
        self.press("! 1", self.ws.bar)
        self.assertIn("Something is wrong.", self.text())
        self.press("✕")
        self.key("<KeyPress-h>")
        self.key("<KeyPress-s>")                                               # at 0: no clip to split there
        self.assertIn("inside a clip", self.ws.zen.said.cget("text"))
        self.assertTrue(self.ws.zen.said.winfo_ismapped())
        self.m.session.save_error = "no"
        self.ws.refresh_header()
        self.pump(0.2)
        self.assertIn("Not saved", self.ws.zen.note.cget("text"))
        self.m.session.save_error = ""

    def test_another_video_goes_on_in_zen_mode(self):
        self.enter()
        self.open(self.other)
        self.assertIsNotNone(self.ws.zen)
        self.assertEqual(self.ws.winfo_height(), self.win.winfo_screenheight())
        self.key("<F11>")
        self.pump(0.3)
        self.assertLess(self.ws.winfo_height(), self.win.winfo_screenheight())

    def test_the_row_of_buttons_fits_at_760(self):
        self.win.geometry("760x520")
        bar = self.ws.bar
        for longer in (False, True):                                            # music behind the video brings one more button
            self.ws.timeline.on_tail(longer)
            self.pump(0.3)
            self.assertEqual(bool(self.ws.fit_video.winfo_ismapped()), longer)
            for w in bar.winfo_children():
                if w is not self.ws.said and (longer or w is not self.ws.fit_video):
                    self.assertTrue(w.winfo_ismapped())
                    self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth() - 1)
                    self.assertLessEqual(w.winfo_x() + w.winfo_width(), bar.winfo_width())
            self.assertGreater(self.ws.said.winfo_width(), 150)                # room for a message
        button = self.ws.zen_button
        self.assertEqual(button.winfo_x() + button.winfo_width(), bar.winfo_width())

    def test_the_word_about_the_button(self):
        tip = self.ws.zen_tip
        tip.show()
        self.pump()
        x = tip.window.winfo_rootx() + tip.window.winfo_width()
        self.assertLessEqual(x, self.win.winfo_rootx() + self.win.winfo_width())
        self.key("<F11>")
        self.assertIsNone(tip.window)


if __name__ == "__main__":
    unittest.main()
