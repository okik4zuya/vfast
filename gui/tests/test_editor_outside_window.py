"""The edit's file is changed by another program while the real window is open. No mpv, no microphone.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_outside_window"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clipspec as cs  # noqa: E402
from core.sidecar import write_sidecar  # noqa: E402
from editor.claim import follows  # noqa: E402
from tests import test_editor_script_window as sw  # noqa: E402


class Outside(sw.Cues):
    def setUp(self):
        super().setUp()
        self.ids = self.add(*((5 + 8 * n, f"cue {n}") for n in range(11)))
        self.m.save_now()

    def write(self, **texts):
        with open(os.path.join(self.dir, "a.edit.json"), encoding="utf-8") as f:
            spec = json.load(f)
        for c in spec["voice"]["cues"]:
            c["text"] = texts.get(c["id"], c["text"])
        write_sidecar(self.video, spec, cs.EDIT)

    def look(self):
        self.ws.watch.look()
        self.pump(0.3)

    def text(self, i):
        return self.m.row("voice", i)["text"]

    def test_the_cue_page_shows_it_by_itself(self):
        a = self.ids[0]
        self.m.select("voice", a)
        self.write(**{a: "dari Claude"})
        self.pump(3.0)                                            # no help: the editor looks every 2 s
        self.assertEqual(self.ws.page.box.get("1.0", "end-1c"), "dari Claude")
        self.assertIn("1 cue updated from the file. Ctrl+Z", self.said())
        self.key("<Control-z>")
        self.assertEqual(self.ws.page.box.get("1.0", "end-1c"), "cue 0")
        if sys.platform == "win32":
            self.assertIs(follows(self.video), True)

    def test_it_waits_while_typing_dragging_and_recording(self):
        a, b = self.ids[:2]
        self.ws.show_block("voice", a)
        self.pump()
        self.ws.page.edit(a)
        self.win.focus_force()
        self.ws.page.box._textbox.focus_force()
        self.ws.page.box.insert("end", " x")
        self.ws.page._typed()
        self.m.save_now()
        self.write(**{b: "luar"})
        self.look()
        self.assertEqual(self.text(b), "cue 1")
        self.m.changed_at -= 10                                   # a pause
        self.recording(a)
        self.look()
        self.assertEqual(self.text(b), "cue 1")
        self.idle()
        self.look()
        self.assertEqual((self.text(b), self.text(a)), ("luar", "cue 0 x"))

    def test_the_script_page_stays_where_it_is(self):
        self.size(1000, 560)
        self.ws.show_script()
        self.pump(0.4)
        page = self.ws.page
        page._to(page._tops[3] + 5)
        self.pump(0.2)
        self.assertAlmostEqual(page.canvas.canvasy(0), page._tops[3] + 5, delta=2)
        before = page._tops[3]
        self.write(**{self.ids[1]: "kata " * 80, self.ids[4]: "terlihat"})
        self.look()
        self.assertIs(self.ws.page, page)
        self.assertAlmostEqual(page.canvas.canvasy(0), page._tops[3] + 5, delta=2)
        self.assertGreater(page._tops[3], before + 50)
        self.assertEqual(page.rows[self.ids[4]].text.get("1.0", "end-1c"), "terlihat")
        self.assertEqual(self.text(self.ids[1]), "kata " * 80)

    def test_an_unreadable_file_is_said(self):
        with open(os.path.join(self.dir, "a.edit.json"), "w") as f:
            f.write("{")
        self.look()
        self.look()
        self.assertIn("unusable", self.said())
        self.assertEqual(self.text(self.ids[0]), "cue 0")


if __name__ == "__main__":
    unittest.main()
