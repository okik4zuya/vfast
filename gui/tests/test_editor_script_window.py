"""Writing the text of the cues in the real window: the box that grows, cue after cue, and the Script page. No mpv, no microphone.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_script_window"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import voiceover as vo  # noqa: E402
from editor.inspector.clip import ClipPage  # noqa: E402
from editor.inspector.project import ProjectPage  # noqa: E402
from editor.inspector.script import ScriptPage  # noqa: E402
from editor.inspector.voice import CuePage  # noqa: E402
from tests import test_editor_window as tw  # noqa: E402

WORDS = "Dalam delapan belas menit ke depan ide review paper saya berubah arah "


class Cues(tw.WindowBase):
    def setUp(self):
        super().setUp()
        self.open()

    def add(self, *cues):
        """(seconds, text) .. -> ids; nothing selected"""
        ids = []
        for t, text in cues:
            ids.append(self.m.add("voice", t))
            self.m.update_row("voice", ids[-1], text=text)
        self.m.select(None)
        self.pump()
        return ids

    def size(self, w, h):
        self.win.geometry(f"{w}x{h}")
        self.pump(0.5)

    def focused(self):
        return self.win.focus_get()

    def recording(self, cid):
        """As if this cue were being recorded."""
        self.ws.rec.state, self.ws.rec.cue = "rec", cid
        self.ws.rec._recorder = mock.Mock(elapsed=lambda: 1.0)
        self.addCleanup(self.idle)
        self.ws._show_voice()
        self.pump()

    def idle(self):
        self.ws.rec.state, self.ws.rec.cue = "idle", ""


class Box(Cues):
    def height(self):
        self.pump(0.5)
        return self.ws.page.box.winfo_height()

    def write(self, text):
        self.ws.page.box.delete("1.0", "end")
        self.ws.page.box.insert("1.0", text)
        self.key("<KeyRelease>", self.ws.page.box._textbox)
        return self.height()

    def in_reach(self):
        panel = self.ws.panel._parent_canvas
        for name in ("● Record", "Delete cue"):
            b = self.buttons()[name]
            self.assertLessEqual(b.winfo_rooty() + b.winfo_height(), panel.winfo_rooty() + panel.winfo_height(), name)

    def test_grows_with_the_text_up_to_the_room(self):
        a, b = self.add((10, ""), (50, WORDS * 4))
        self.size(1200, 800)
        self.m.select("voice", a)
        least = self.height()
        self.assertEqual(least, 96)
        some = self.write(WORDS * 3)
        self.assertGreater(some, least)
        self.assertEqual(self.ws.page.box.yview(), (0.0, 1.0))                # all of it is seen
        self.assertFalse(self.ws.page.box._y_scrollbar.winfo_ismapped())
        most = self.write(WORDS * 60)
        self.assertGreater(most, some)
        self.pump(0.3)
        self.assertTrue(self.ws.page.box._y_scrollbar.winfo_ismapped())
        self.in_reach()
        self.assertEqual(self.write(""), least)
        self.m.select("voice", b)                                              # another cue
        self.assertGreater(self.height(), least)
        self.write(WORDS * 60)
        self.size(1200, 690)                                                   # another window
        self.assertLess(self.height(), most)
        self.in_reach()

    def test_gives_way_to_what_comes_below(self):
        a, = self.add((10, WORDS * 60))
        self.size(1200, 760)
        self.m.select("voice", a)
        before = self.height()
        self.ws.rec.notes[a] = "Speak louder. " * 8
        self.ws._show_voice()
        self.assertLess(self.height(), before)
        self.in_reach()

    def test_typing_in_a_cue_that_lost_its_clip(self):
        a, = self.add((40, "satu"))
        self.m.split(30)
        self.m.delete_clips([self.m.rows("clips")[1]["id"]])
        self.m.select("voice", a)
        self.write("dua")
        row = self.m.row("voice", a)
        self.assertEqual((row["text"], row["on"]), ("dua", None))
        self.assertIn("its clip was deleted", self.text())

    def test_a_low_window(self):
        a, = self.add((10, WORDS * 5))
        self.size(760, 520)
        self.m.select("voice", a)
        self.height()
        self.in_reach()

    def test_zen_settles(self):
        a, = self.add((10, WORDS * 60))
        self.m.select("voice", a)
        self.ws.set_zen(True)
        self.pump(0.6)
        first = self.height(), self.ws.side.winfo_height()
        self.pump(0.6)
        self.assertEqual((self.height(), self.ws.side.winfo_height()), first)
        self.assertLessEqual(first[0], 0.4 * self.ws.winfo_height() + 2)
        self.assertGreater(first[0], 96)
        self.ws.set_zen(False)


class Steps(Cues):
    def test_buttons(self):
        b, a, c = self.add((40, "dua"), (10, "satu"), (70, "tiga"))             # not made in the order of the timeline
        self.m.select("voice", a)
        self.pump()
        page = self.ws.page
        self.assertEqual([x.cget("state") for x in page.steps], ["disabled", "normal"])
        self.press("›")
        self.assertEqual((self.m.selected, self.ws.t), (("voice", b), 40))
        self.assertIs(self.ws.page, page)
        self.assertEqual((page.title.cget("text"), page.box.get("1.0", "end-1c")), ("Cue 2", "dua"))
        self.assertEqual(page.fields[0].entry.get(), vo.fmt_time(40))
        self.press("›")
        self.assertEqual([x.cget("state") for x in page.steps], ["normal", "disabled"])
        self.press("‹")
        self.press("‹")
        self.assertEqual((self.m.selected, self.ws.t), (("voice", a), 10))

    def test_keys_while_typing_and_at_the_ends(self):
        a, b = self.add((10, "satu\n\nlagi"), (40, "dua"))
        self.m.select("voice", a)
        self.pump()
        box = self.ws.page.box
        self.key("<Control-Up>", box._textbox)                                  # the first already
        self.assertEqual((self.m.selected, self.said()), (("voice", a), "There is no cue before it."))
        box.insert("end", "X")                                                  # typed, its key not yet let go
        box.mark_set("insert", "end")
        self.key("<Control-Down>", box._textbox)
        self.assertEqual((self.m.selected, self.ws.t), (("voice", b), 40))
        self.assertEqual(self.m.row("voice", a)["text"], "satu\n\nlagiX")
        self.assertEqual(self.m.row("voice", b)["text"], "dua")
        self.assertIs(self.focused(), self.ws.page.box._textbox)
        self.key("<Control-Down>", self.ws.page.box._textbox)
        self.assertEqual((self.m.selected, self.said()), (("voice", b), "There is no cue after it."))
        self.assertIs(self.focused(), self.ws.page.box._textbox)
        self.key("<Control-Up>")                                                # not typing: the focus stays away
        self.assertEqual(self.m.selected, ("voice", a))
        self.assertIsNot(self.focused(), self.ws.page.box._textbox)

    def test_from_the_playhead_and_from_another_page(self):
        self.key("<Control-Down>")
        self.assertEqual(self.said(), "There are no cues yet.")
        a, b = self.add((10, "satu"), (40, "dua"))
        self.go(20)
        self.key("<Control-Down>")
        self.assertEqual(self.m.selected, ("voice", b))
        self.ws.show_render()
        self.key("<Control-Up>")
        self.assertIsInstance(self.ws.page, CuePage)
        self.assertEqual(self.m.selected, ("voice", a))

    def test_the_text_of_an_overlay_keeps_the_key(self):
        self.add((10, "satu"))
        fx = self.m.add("overlay", 50, "text")
        self.pump()
        self.key("<Control-Up>", self.ws.page.box._textbox)
        self.assertEqual(self.m.selected, ("overlay", fx))

    def test_not_while_recording(self):
        a, b = self.add((10, "satu"), (40, "dua"))
        self.m.select("voice", a)
        self.pump()
        self.recording(a)
        self.assertEqual([x.cget("state") for x in self.ws.page.steps], ["disabled", "disabled"])
        self.key("<Control-Down>")
        self.key("<Control-Down>", self.ws.page.box._textbox)
        self.assertEqual((self.m.selected, self.said()), (("voice", a), "Stop the recording first."))
        self.idle()

    def test_a_cue_without_its_clip_leaves_the_playhead(self):
        a, b = self.add((10, "satu"), (40, "dua"))
        self.m.split(30)
        self.m.delete_clips([self.m.rows("clips")[1]["id"]])
        self.m.select("voice", a)
        self.go(5)
        self.key("<Control-Down>")
        self.assertEqual((self.m.selected, self.ws.t), (("voice", b), 5))


class Script(Cues):
    def script(self):
        self.ws.show_script()
        self.pump(0.3)
        self.assertIsInstance(self.ws.page, ScriptPage)
        return self.ws.page

    def write(self, cid, text):
        box = self.ws.page.rows[cid].text
        box.focus_force()
        self.pump()
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.event_generate("<KeyRelease>")
        self.pump(0.1)

    def line(self, cid):
        row = self.ws.page.rows[cid]
        return tuple(w.cget("text") for w in (row.number, row.time, row.budget, row.state, row.note))

    def test_ways_in_and_out(self):
        self.assertFalse(self.ws.page.script.winfo_manager())                    # Project without cues
        a, b = self.add((10, "satu"), (40, "dua"))
        usual = self.ws.side.winfo_width()
        self.press("Script: the text of all cues")
        self.pump(0.3)
        self.assertIsInstance(self.ws.page, ScriptPage)
        self.assertGreater(self.ws.side.winfo_width(), usual + 150)
        self.press("✕")
        self.pump(0.3)
        self.assertIsInstance(self.ws.page, ProjectPage)
        self.assertEqual(self.ws.side.winfo_width(), usual)
        self.m.select("voice", b)
        self.pump()
        self.press("Script")
        page = self.ws.page
        self.assertIsInstance(page, ScriptPage)
        self.key("<Escape>", page.rows[b].text)                                 # first out of the box, then out of the page
        self.assertIs(self.ws.page, page)
        self.key("<Escape>")
        self.pump(0.3)
        self.assertIsInstance(self.ws.page, ProjectPage)
        self.assertEqual((self.ws.side.winfo_width(), self.m.selected), (usual, None))
        self.ws.menu.invoke("Script")
        self.pump(0.3)
        self.assertIsInstance(self.ws.page, ScriptPage)
        self.click(20, self.y(0))                                               # a clip: its own page
        self.pump(0.3)
        self.assertIsInstance(self.ws.page, ClipPage)
        self.assertEqual(self.ws.side.winfo_width(), usual)

    def test_what_a_cue_says(self):
        b, a = self.add((14, "dua kata"), (10, "kata " * 20))
        page = self.script()
        self.assertEqual(page.count.cget("text"), "2 cues · 0 recorded")
        self.assertEqual(self.line(a), (1, "0:10", "8.0 of 3.7 s, too long", "○ not recorded", ""))
        self.assertEqual(self.line(b), (2, "0:14", "0.8 of 86 s", "○ not recorded", ""))
        self.write(a, "")
        self.assertEqual(self.line(a)[2], "no text, 3.7 s free")
        os.makedirs(vo.rec_dir(self.m.home))
        open(os.path.join(vo.rec_dir(self.m.home), "x.flac"), "w").close()
        self.m.add_take(b, {"id": "t1", "file": "x.flac", "duration": 2.0, "onset": 0.0, "speech_end": 2.0,
                            "text_hash": vo.text_hash("dua kata"), "created": ""})
        self.pump()
        self.assertEqual((self.line(b)[2:4], page.count.cget("text")), (("2.0 of 86 s", "● recorded"), "2 cues · 1 recorded"))
        self.write(b, "lain")
        self.assertEqual(self.line(b)[3], "● recorded, other text")
        self.recording(a)
        self.assertEqual(self.line(a)[3], "● recording")
        self.idle()
        self.m.set_voice(engine="elevenlabs")
        self.pump()
        self.assertEqual((self.line(b)[3], page.count.cget("text")), ("○ not generated", "2 cues · 0 generated"))
        with mock.patch.object(self.m, "cue_state", return_value="stale"):
            page.sync()
        self.assertEqual(self.line(b)[3], "◐ generate again")

    def test_editing_is_saved_and_undone_and_keeps_the_page(self):
        a, b = self.add((10, "satu"), (40, "dua"))
        page = self.script()
        self.write(a, WORDS * 4)
        self.assertIs(self.ws.page, page)
        self.assertEqual((self.m.row("voice", a)["text"], self.m.selected), (WORDS * 4, ("voice", a)))
        tall = page.rows[a].text.winfo_height()
        self.assertGreater(tall, page.rows[b].text.winfo_height() * 1.5)
        self.assertEqual(page.rows[a].text.yview(), (0.0, 1.0))
        self.assertEqual(page.rows[b].winfo_y(), page.rows[a].winfo_y() + page.rows[a].winfo_height())
        self.write(b, "lain")
        self.key("<Control-z>", page.rows[b].text)
        self.assertEqual((self.m.row("voice", b)["text"], page.rows[b].text.get("1.0", "end-1c")), ("dua", "dua"))
        self.key("<Control-z>", page.rows[b].text)
        self.pump(0.2)
        self.assertEqual(page.rows[a].text.get("1.0", "end-1c"), "satu")
        self.assertLess(page.rows[a].text.winfo_height(), tall)
        self.key("<Control-y>")
        self.assertEqual(page.rows[a].text.get("1.0", "end-1c"), WORDS * 4)
        self.assertIs(self.ws.page, page)
        self.click(70, self.y(1))                                                # an empty track: only the playhead
        self.assertIs(self.ws.page, page)
        self.m.save_now()
        self.open(self.other)
        self.open(self.video)
        self.assertEqual(self.m.row("voice", a)["text"], WORDS * 4)

    def test_time_open_and_keys(self):
        ids = self.add(*((2 + 3 * n, f"{n} " + WORDS * 3) for n in range(29)))
        page = self.script()
        self.assertLess(len(page.rows), 29)                                      # only what is near
        page.rows[ids[2]].time.invoke()
        self.pump()
        self.assertEqual((self.ws.t, self.m.selected), (8, ("voice", ids[2])))
        self.assertIs(self.ws.page, page)
        for n in range(3, 29):
            self.key("<Control-Down>", self.focused() if self.focused() in [r.text for r in page.rows.values()] else None)
            row = page.rows[ids[n]]
            self.assertIs(self.focused(), row.text)
            self.assertAlmostEqual(self.ws.t, 2 + 3 * n, delta=0.02)
            y = row.winfo_y()
            self.assertGreaterEqual(y, -1)
            self.assertLessEqual(y + row.winfo_height(), page.canvas.winfo_height() + 1)
        self.key("<Control-Down>", self.focused())
        self.assertIn("no cue after it", self.said())
        self.click(3, self.y(2))                                                  # on the timeline: the page goes there
        self.assertIs(self.ws.page, page)
        self.assertGreaterEqual(page.rows[ids[0]].winfo_y(), -1)
        self.recording(ids[0])
        self.key("<Control-Down>")
        self.assertEqual(self.m.selected, ("voice", ids[0]))
        self.idle()
        page.rows[ids[1]].open.invoke()
        self.pump()
        self.assertIsInstance(self.ws.page, CuePage)
        self.assertEqual(self.ws.page.row_id, ids[1])
        self.assertIn("● Record", self.buttons())

    def test_cues_without_a_place(self):
        a, b, c = self.add((10, "satu"), (40, "dua"), (80, "tiga"))
        self.m.split(30)
        self.m.split(60)
        self.m.delete_clips([self.m.rows("clips")[1]["id"]])
        self.m.trim(self.m.rows("clips")[1]["id"], "in", 90)
        self.m.select(None)
        page = self.script()
        self.assertIn("its clip was deleted", self.line(b)[4])
        self.assertIn("its place is trimmed away", self.line(c)[4])
        self.assertEqual((self.line(b)[1], self.line(a)[4]), ("–", ""))
        self.assertTrue(page.rows[b].note.winfo_ismapped())
        self.go(5)
        page.rows[b].time.invoke()
        self.assertEqual(self.ws.t, 5)
        self.write(b, "tetap bisa")
        self.assertEqual(self.m.row("voice", b)["text"], "tetap bisa")

    def test_cues_come_and_go(self):
        page = self.script()
        self.assertIn("There are no cues yet", self.text())
        a, b = self.add((40, "dua"), (10, "satu"))
        self.pump(0.2)
        self.assertIs(self.ws.page, page)
        self.assertEqual(page.order, [b, a])
        self.assertFalse(page.none.winfo_ismapped())
        self.m.delete("voice", b)
        self.pump(0.2)
        self.assertEqual((page.order, list(page.rows)), ([a], [a]))
        self.assertEqual(page.rows[a].winfo_y(), 0)
        self.ws.undo()
        self.pump(0.2)
        self.assertEqual((page.order, page.rows[b].text.get("1.0", "end-1c")), ([b, a], "satu"))

    def test_small_window_and_zen(self):
        a, b = self.add((10, WORDS * 3), (40, "dua"))
        page = self.script()
        self.size(1280, 700)
        wide = self.ws.side.winfo_width()
        self.size(760, 520)
        self.assertLess(self.ws.side.winfo_width(), wide)
        self.assertGreater(self.ws.stage.winfo_width(), 300)
        self.size(1280, 700)
        self.assertEqual(self.ws.side.winfo_width(), wide)
        self.ws.set_zen(True)
        self.pump(0.6)
        self.assertTrue(self.ws.side.winfo_ismapped())
        high = self.ws.side.winfo_height()
        self.write(a, WORDS * 5)
        self.pump(0.4)
        self.assertEqual(self.ws.side.winfo_height(), high)
        self.assertIs(self.ws.page, page)
        self.win.focus_set()
        self.key("<Escape>")
        self.assertIsNotNone(self.ws.zen)
        self.assertIsInstance(self.ws.page, ProjectPage)
        self.ws.set_zen(False)

    def test_budgets_at_once_are_those_one_by_one(self):
        ids = self.add((10, WORDS), (12, "dua " * 30), (50, ""))
        self.assertEqual(self.m.cue_budgets(), {i: self.m.cue_budget(i) for i in ids})


if __name__ == "__main__":
    unittest.main()
