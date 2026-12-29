"""Style in the real window, without mpv: the page, the clips, 0.5x, the header, zen mode and the page Render.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_style_window"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import style as st  # noqa: E402
from editor.inspector.clip import ClipPage, ClipsPage  # noqa: E402
from editor.inspector.project import ProjectPage  # noqa: E402
from editor.inspector.render import RenderPage  # noqa: E402
from editor.inspector.style import OWN, VIDEO, StylePage  # noqa: E402
from tests.test_editor_window import WindowBase  # noqa: E402


class StyleWindow(WindowBase):
    def setUp(self):
        super().setUp()
        self.open()
        for t in (26, 60):
            self.go(t)
            self.ws.split()
        self.m.select(None)
        self.go(40)

    def size(self, text):
        self.win.geometry(text)
        self.pump(0.3)

    def page(self):
        self.ws.style_button.invoke()
        self.pump()
        self.assertIsInstance(self.ws.page, StylePage)
        return self.ws.page

    def inside(self, w):
        """Not cut off at the right of the panel."""
        area = self.ws.panel._parent_canvas
        self.assertTrue(w.winfo_ismapped(), w)
        self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), area.winfo_rootx() + area.winfo_width())

    # ---- the whole video ------------------------------------------------------------------------------------------
    def test_two_clicks(self):
        self.assertEqual(self.ws.style_button.cget("text"), "Style")
        page, before = self.page(), len(self.graphs)
        page.looks.tiles["vlog"].invoke()
        self.pump()
        self.assertEqual(self.m.spec["style"], {"name": "vlog", "strength": "normal", "brighter": 0})
        self.assertEqual(self.ws.style_button.cget("text"), "Style: Vlog")
        self.assertGreater(len(self.graphs), before)                              # the player got it
        self.assertIn("lutyuv", self.graphs[-1])
        self.assertIn(st.STYLES["vlog"].says, self.text())
        self.assertEqual(self.ws.t, 40)                                           # no fade here: the playhead stays
        self.ws.style_button.invoke()                                             # the same button closes it
        self.pump()
        self.assertNotIsInstance(self.ws.page, StylePage)

    def test_brighter_and_strength(self):
        page = self.page()
        self.assertEqual({b.cget("state") for b in page.strength._buttons_dict.values()}, {"disabled"})                # nothing to make stronger
        page.bright._command("2")
        self.pump()
        self.assertEqual(self.m.spec["style"]["brighter"], 2)
        self.assertEqual(self.ws.style_button.cget("text"), "Style: Brighter 2")
        page.looks.tiles["warm"].invoke()
        page.strength._command("Strong")
        self.pump()
        self.assertEqual(self.m.spec["style"], {"name": "warm", "strength": "strong", "brighter": 2})
        self.assertEqual((page.bright.get(), page.strength.get()), ("2", "Strong"))
        for _ in range(3):
            self.ws.undo()
        self.pump()
        self.assertEqual(self.m.spec["style"], st.default_style())
        self.assertEqual((page.bright.get(), page.strength.get()), ("Off", "Normal"))
        self.assertEqual(self.ws.style_button.cget("text"), "Style")

    def test_tutorial_cannot_be_chosen_yet(self):
        page, past = self.page(), len(self.m.history._past)
        page.looks.tiles["tutorial"].invoke()
        self.pump()
        self.assertEqual(self.m.spec["style"]["name"], st.NONE)
        self.assertEqual(len(self.m.history._past), past)
        self.assertIn(st.STYLES["tutorial"].says, self.text())

    def test_the_playhead_leaves_a_new_fade(self):
        self.go(0)
        page = self.page()
        page.looks.tiles["cinematic"].invoke()
        self.pump()
        n = st.fade_frames(self.m.spec["style"], self.m.seq.frames, self.m.seq.fps)
        self.assertGreater(n, 0)
        self.assertAlmostEqual(self.ws.t, n * self.m.frame, delta=0.001)
        self.assertIn("fades", self.said())
        self.go(0)
        page.looks.tiles["warm"].invoke()                                         # it faded already: the user went there on purpose
        self.pump()
        self.assertEqual(self.ws.t, 0)

    def test_the_pictures_come(self):
        page = self.page()
        for _ in range(100):
            self.pump(0.05)
            if len(page.looks._pics) == len(st.STYLES):
                break
        self.assertEqual(set(page.looks._pics), set(st.STYLES))

    def test_nothing_is_cut_off(self):
        for size in ("1240x700", "760x520"):
            self.size(size)
            page = self.ws.page if isinstance(self.ws.page, StylePage) else self.page()
            self.pump(0.2)
            with self.subTest(size=size):
                for w in (*page.looks.tiles.values(), page.bright, page.strength):
                    self.inside(w)
        area = self.ws.panel._parent_canvas                                       # low: the whole page without scrolling
        self.assertLessEqual(page.strength.winfo_rooty() + page.strength.winfo_height(), area.winfo_rooty() + area.winfo_height())

    def test_the_header_has_room(self):
        self.ws.pick_style(name="cinematic")
        self.size("760x520")
        for text in ("Saved", "Not saved: the disk is full"):
            self.ws.saved.configure(text=text)
            self.ws._fit_header()
            self.pump()
            with self.subTest(text=text):
                b, r = self.ws.style_button, self.ws.render_button
                self.assertLessEqual(self.ws.saved.winfo_rootx() + self.ws.saved.winfo_reqwidth(), self.ws.undo_button.winfo_rootx())
                self.assertLessEqual(b.winfo_rootx() + b.winfo_width(), r.winfo_rootx())
                self.assertLessEqual(r.winfo_rootx() + r.winfo_width(), self.win.winfo_rootx() + self.win.winfo_width())

    # ---- clips ----------------------------------------------------------------------------------------------------
    def test_a_clip_of_its_own(self):
        self.ws.pick_style(name="vlog")
        self.m.select("clips", "v2")
        self.pump()
        page = self.ws.page
        self.assertIsInstance(page, ClipPage)
        self.assertEqual(page.own.which.get(), VIDEO)
        self.assertIsNone(page.own.looks)
        page.own.which._command(OWN)
        self.pump()
        self.assertEqual(self.m.seq["v2"].clip.style, "vlog")                      # starts as that of the video
        page.own.looks.tiles["bw"].invoke()
        self.pump()
        self.assertEqual([self.m.seq[i].clip.style for i in ("v1", "v2", "v3")], ["", "bw", ""])
        for b in page.own.looks.tiles.values():
            self.assertLessEqual(b.winfo_rootx() + b.winfo_width(), self.ws.panel._parent_canvas.winfo_rootx() + self.ws.panel._parent_canvas.winfo_width())
        page.own.looks.tiles["tutorial"].invoke()
        self.assertEqual(self.m.seq["v2"].clip.style, "bw")
        self.m.select(None)
        self.assertIn("1 clip has its own", self.text(self.page().title.master))
        self.m.select("clips", "v2")
        self.pump()
        self.ws.page.own.which._command(VIDEO)
        self.pump()
        self.assertEqual(self.m.own_styles, 0)

    def test_several_clips(self):
        self.m.select_clips(["v1", "v3"])
        self.pump()
        page = self.ws.page
        self.assertIsInstance(page, ClipsPage)
        past = len(self.m.history._past)
        page.own.which._command(OWN)
        self.pump()
        page.own.looks.tiles["warm"].invoke()
        self.pump()
        self.assertEqual([self.m.seq[i].clip.style for i in ("v1", "v2", "v3")], ["warm", "", "warm"])
        self.assertEqual(len(self.m.history._past), past + 2)
        self.m.select_clips(["v1", "v2"])
        self.pump()
        self.assertEqual(self.ws.page.own.which.get(), "")                         # different ones: none is shown as chosen

    def test_the_still_picture_has_it_too(self):
        """An overlay is moved on a still frame: it looks as the player did."""
        self.ws.pick_style(name="warm", brighter=2)
        self.m.add("overlay", 40, "text")
        self.pump()
        self.ws.toggle_move()
        for _ in range(100):
            self.pump(0.05)
            if self.ws.moving:
                break
        self.assertTrue(self.ws.moving)
        r, g, b = self.ws.stage.still.frame.convert("RGB").getpixel((320, 180))    # the source is plain gray (128)
        self.assertGreater(r, 140)
        self.assertGreater(r - b, 4)

    # ---- speed ----------------------------------------------------------------------------------------------------
    def test_half_speed_and_back(self):
        self.m.select("clips", "v2")
        self.pump()
        page = self.ws.page
        half = page.speed._buttons_dict["0.5x"]
        half.invoke()
        self.pump()
        self.assertEqual(self.m.seq["v2"].clip.speed, 0.5)
        self.assertAlmostEqual(self.m.total, 134, delta=0.01)
        self.assertIn("Slow, with its sound", self.text())
        half.invoke()                                                              # once more: normal again
        self.pump()
        self.assertEqual(self.m.seq["v2"].clip.speed, 1)
        self.assertFalse(page.slow.winfo_ismapped())
        self.m.select_clips(["v1", "v2"])
        self.pump()
        half = self.ws.page.speed._buttons_dict["0.5x"]
        half.invoke()
        self.pump()
        self.assertEqual([self.m.seq[i].clip.speed for i in ("v1", "v2", "v3")], [0.5, 0.5, 1])
        half.invoke()
        self.pump()
        self.assertEqual({p.clip.speed for p in self.m.seq.items}, {1})

    # ---- zen, Render ------------------------------------------------------------------------------------------------
    def test_zen(self):
        self.ws.pick_style(name="vlog")
        self.key("<F11>")
        self.pump(0.3)
        zen = self.ws.zen
        self.assertIn(zen.style.cget("text"), ("Style: Vlog", "Style"))            # by the width of the screen
        zen.style.invoke()
        self.pump(0.3)
        self.assertIsInstance(self.ws.page, StylePage)
        self.assertTrue(self.ws.side.winfo_ismapped())
        for w in self.ws.page.looks.tiles.values():
            self.inside(w)
        self.ws.page.looks.tiles["warm"].invoke()
        self.pump()
        self.assertEqual(self.m.spec["style"]["name"], "warm")
        zen.style.invoke()
        self.pump()
        self.assertNotIsInstance(self.ws.page, StylePage)

    def test_render_page_tells_it(self):
        self.ws.show_render()
        self.pump()
        self.assertIsInstance(self.ws.page, RenderPage)
        self.assertNotIn("Style", self.text())
        self.ws.pick_style(name="warm", brighter=1)
        self.pump()
        self.assertIn("Warm, Brighter 1", self.text())
        self.assertNotIn("The Style is new", self.text())                          # there is no file yet
        with mock.patch("editor.inspector.render.rendered.last_style", return_value=st.default_style()):
            self.ws.page.close()
            self.pump()
            self.assertIsInstance(self.ws.page, ProjectPage)
            self.ws.show_render()
            self.pump()
            self.assertIn("The Style is new: all 3 clips are rendered again", self.text())


if __name__ == "__main__":
    unittest.main()
