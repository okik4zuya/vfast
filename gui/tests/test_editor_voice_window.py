"""The Voice pages of vfast Editor in the real window: Add Voice, the cue page, Record, Generate, Project, Settings. No mpv, no
network, no microphone (ffmpeg's lavfi speaks instead).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_voice_window"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import vo_record as vr, voiceover as vo  # noqa: E402
from core.edit_render import Result  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from editor.inspector.voice import CuePage, KeyForm, MicRow, VoiceRow  # noqa: E402
from tests.test_editor_voice import GOOD, LIMITED, WRONG, FakeEleven, tone  # noqa: E402
from tests.test_editor_window import WindowBase  # noqa: E402
from tests.test_vo_record import MIC  # noqa: E402


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class VoiceWindow(WindowBase):
    def setUp(self):
        super().setUp()
        self.api = FakeEleven()
        for p in (mock.patch("core.voiceover.urllib_transport", self.api),
                  mock.patch("core.vo_record.dshow_input", lambda mic: ["-re", "-f", "lavfi", "-i", MIC])):
            p.start()
            self.addCleanup(p.stop)
        self.open()

    def until(self, what, seconds=15):
        for _ in range(int(seconds / 0.03)):
            if what():
                self.pump(0.05)
                return
            self.pump(0.03)
        self.fail("waited in vain: " + self.text())

    def add(self, t, text=""):
        self.go(t)
        self.press("Voice", self.win)
        if text:
            self.write(text)
        return self.m.selected[1]

    def write(self, text):
        box = self.ws.page.box
        box.delete("1.0", "end")
        box.insert("1.0", text)
        self.ws.page._typed()
        self.pump()

    def put_take(self, cid, tid, seconds):
        os.makedirs(vo.rec_dir(self.m.home), exist_ok=True)
        name = vo.take_file_name(cid, tid)
        tone(seconds, vr.take_path(self.m.home, name), 48000)
        self.m.add_take(cid, {"id": tid, "file": name, "duration": seconds, "onset": 0.05, "speech_end": seconds,
                              "text_hash": vo.text_hash(self.m.row("voice", cid)["text"]), "created": ""})
        self.pump()

    def parts(self, cls):
        return self.widgets(self.ws.page, cls)


class Cue(VoiceWindow):
    def test_text_room_and_the_fix(self):
        a = self.add(10)
        self.assertIsInstance(self.ws.page, CuePage)
        self.assertIn("no text yet", self.text())
        self.assertIn("90.0 s, until the end", self.text())
        self.assertEqual(self.buttons()["▶ Play"].cget("state"), "disabled")
        b = self.add(14)
        self.m.select("voice", a)
        self.write("kata " * 20)
        self.assertIn("3.7 s, until Cue 2", self.text())
        self.assertIn("about 8.0 s, 20 words", self.text())
        self.assertIn("4.3 s more than there is", self.text())
        self.press("Move Cue 2 later")
        self.assertAlmostEqual(self.m.span("voice", b)[0], 18.3, delta=0.01)
        self.assertNotIn("more than there is", self.text())
        self.ws.undo()
        self.assertEqual(self.m.span("voice", b)[0], 14)
        self.press("Delete cue")
        self.assertEqual([c["id"] for c in self.m.rows("voice")], [b])

    def test_a_take_longer_than_its_room(self):
        a, b = self.add(10, "satu"), self.add(14, "dua")
        self.put_take(a, "t1", 5.0)
        self.m.select("voice", a)
        self.pump()
        self.assertIn("This voice is 1.3 s longer than there is room for.", self.text())      # Cue 2 is still silent
        self.put_take(b, "t1", 1.0)
        self.assertNotIn("longer than there is room for", self.text())                         # now core tells it, once
        self.assertIn("still speaking when Cue 2 starts", self.text())
        self.press("Move Cue 2 after it")
        self.assertEqual(self.m.warnings, [])

    def test_typing_keeps_the_widgets_and_the_cursor(self):
        self.add(10, "halo")
        page, area = self.ws.page, self.ws.page.area
        page.box.mark_set("insert", "1.2")
        self.m.update_row("voice", "c1", "text", text="halo")
        page.box.insert("insert", "X")
        page._typed()
        self.pump()
        self.assertIs(self.ws.page.area, area)
        self.assertEqual((page.box.index("insert"), self.m.current["text"]), ("1.3", "haXlo"))

    def test_record_with_the_key_and_look_elsewhere(self):
        a = self.add(10, "halo semua selamat datang")
        self.until(lambda: self.ws.mics.names)
        self.assertEqual(self.parts(MicRow)[0].menu.get(), "USB Mic")
        self.key("<KeyPress-r>")
        self.assertIn("Speak in 3", self.text())
        self.assertIn("Cancel", self.buttons())
        self.until(lambda: self.ws.rec.state == "rec")
        self.pump(0.3)
        self.assertIn("● 0.", self.text())
        self.assertIn("of 90.0 s", self.text())
        self.key("<KeyPress-Delete>")                                       # not while it is being recorded
        self.assertIn("Stop the recording first", self.said())
        self.ws.show_render()
        self.press("Start")
        self.assertFalse(self.ws.job.running)
        self.m.add("overlay", 50)                                           # another page: it goes on, Stop is in the header
        self.until(lambda: self.ws.rec.seconds > 2.0)
        self.assertTrue(self.ws.rec_button.winfo_ismapped())
        self.ws.rec_button.invoke()
        self.until(lambda: not self.ws.rec.busy)
        self.assertFalse(self.ws.rec_button.winfo_ismapped())
        self.m.select("voice", a)
        self.pump()
        self.assertTrue(any(b.startswith("◉  Take 1 · ") for b in self.buttons()), list(self.buttons()))
        self.assertEqual(self.m.cue_state(a), "ok")

    def test_takes(self):
        a = self.add(10, "halo")
        self.put_take(a, "t1", 1.0)
        self.put_take(a, "t2", 2.0)
        self.press("○  Take 1 · 1.0 s")
        self.assertEqual(self.m.current["take"], "t1")
        self.write("lain")
        self.assertIn("◉  Take 1 · 1.0 s · another text", self.buttons())
        self.write("halo")
        [b for b in self.widgets(self.ws.page.area, type(self.ws.undo_button)) if b.cget("text") == "✕"][0].invoke()
        self.pump()
        self.assertEqual((self.m.current["take"], len(self.m.current["takes"])), ("t2", 1))
        self.ws.undo()
        self.assertEqual(len(self.m.current["takes"]), 2)
        os.remove(vr.take_path(self.m.home, "c1-t1.flac"))
        self.m.refresh()
        self.pump()
        self.assertIn("file is gone", "".join(self.buttons()))
        self.press("Remove the take")
        self.assertEqual(self.m.current["take"], "t2")

    def test_missing_microphone(self):
        self.MICS.clear()
        self.addCleanup(self.MICS.extend, ["USB Mic", "Webcam"])
        self.add(10)
        self.until(lambda: self.ws.mics.names == [])
        self.assertEqual(self.parts(MicRow)[0].menu.get(), "No microphone found")
        self.press("● Record")
        self.assertIn("Choose a microphone", self.said())
        self.MICS.extend(["USB Mic", "Webcam"])
        self.parts(MicRow)[0]._chosen("Look again…")
        self.until(lambda: self.ws.mics.ready)
        self.parts(MicRow)[0]._chosen("Webcam")
        self.assertEqual(self.ws.mics.ready, "Webcam")
        self.MICS.clear()

    def test_interrupted_recording(self):
        a = self.add(10, "halo semua")
        os.makedirs(vo.rec_dir(self.m.home))
        import subprocess
        subprocess.run([ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", MIC.replace("d=30", "d=3"), "-c:a", "flac",
                        vr.raw_path(self.m.home, a, "t1")], check=True, creationflags=0x08000000)
        self.open(self.other)
        self.open(self.video)
        self.assertIn("A recording of Cue 1 was interrupted", self.text())
        self.assertIn("Show", self.buttons())
        self.press("Show")
        self.assertIn("Discard", self.buttons())
        self.press("Recover")
        self.until(lambda: self.m.current["takes"])
        self.assertNotIn("interrupted", self.text())

    def test_closing_while_recording(self):
        a = self.add(10, "halo semua")
        self.until(lambda: self.ws.mics.names)
        self.press("● Record")
        self.until(lambda: self.ws.rec.seconds > 1.5)
        with mock.patch("editor.workspace.messagebox.askyesno", return_value=False):
            self.win.on_close()
        self.assertTrue(self.ws.rec.active)
        self.open(self.other) if False else None
        with mock.patch("editor.workspace.messagebox.askyesno", return_value=True):
            self.win.on_close()
        self.new_window()
        self.open()
        self.assertEqual(len(self.m.row("voice", a)["takes"]), 1)
        self.assertEqual(self.m.warnings, [])

    def test_play_uses_the_clip_and_the_right_moment(self):
        self.m.trim("v1", "in", 5)                                          # final 10 = the file's 15
        a = self.add(10, "halo")
        self.put_take(a, "t1", 1.0)
        with mock.patch.object(self.ws.cue_player, "play") as play:
            self.press("▶ Play")
            self.m.change(original="keep")
            self.press("▶ Play")
        path = vr.take_path(self.m.home, "c1-t1.flac")
        self.assertEqual([(c[0][0], c[0][1], c[0][3]) for c in play.call_args_list], [(a, path, True), (a, path, False)])
        self.assertAlmostEqual(play.call_args_list[0][0][2], 10.0, delta=0.01)
        self.m.split(5)
        self.m.trim("v2", "in", 25)                                         # its moment is trimmed away
        self.m.select("voice", a)
        self.pump()
        with mock.patch.object(self.ws.cue_player, "play") as play:
            self.press("▶ Play")
        self.assertFalse(play.called)
        self.assertIn("no place in the video", self.said())


class Sources(VoiceWindow):
    def to_eleven(self):
        self.m.select(None)
        self.ws.page._set_source("ElevenLabs")
        self.pump()

    def test_project_page(self):
        self.assertNotIn("Voice comes from", self.text())                   # nothing about voices before there is one
        a = self.add(10, "halo")
        self.press("My recording  ›")
        self.assertIn("Voice comes from", self.text())
        self.assertEqual(len(self.parts(MicRow)), 1)
        self.ws.page.sound._command("Keep")
        self.assertEqual(self.m.spec["original"], "keep")
        self.ws.page._set_source("ElevenLabs")
        self.pump()
        self.assertEqual((len(self.parts(MicRow)), len(self.parts(KeyForm))), (0, 1))
        self.m.select("voice", a)
        self.pump()
        self.assertEqual(len(self.parts(KeyForm)), 1)                       # no key: the cue page asks for it
        self.assertNotIn("Generate", self.buttons())
        self.key("<KeyPress-r>")
        self.assertFalse(self.ws.rec.busy)

    def give_key(self, key):
        form = self.parts(KeyForm)[0]
        form.entry.delete(0, "end")
        form.entry.insert(0, key)
        self.press("Save key")
        self.until(lambda: not self.ws.eleven.busy)

    def test_key_voice_generate(self):
        a = self.add(10, "halo semua")
        self.to_eleven()
        self.m.select("voice", a)
        self.pump()
        self.give_key(WRONG)
        self.assertIn("does not accept", self.text())
        self.assertIsNone(self.registry.key)
        self.give_key(GOOD)
        row = self.parts(VoiceRow)[0]
        self.assertEqual(row.menu.get(), "Choose a voice")
        self.press("Generate")
        self.assertIn("Choose a voice first", self.text())
        row._chosen("George · premade")
        self.pump()
        self.press("Generate")
        self.until(lambda: self.m.cue_state(a) == "ok")
        self.assertIn("up to date", self.text())
        self.assertEqual(self.buttons()["▶ Play"].cget("state"), "normal")
        self.write("teks baru")
        self.assertIn("changed after it was generated", self.text())
        self.m.select(None)
        self.pump()
        self.press("Generate again")                                         # from the list of problems: shows its cue
        self.until(lambda: self.m.cue_state(a) == "ok")
        self.assertEqual((self.m.selected, self.api.sent), (("voice", a), ["halo semua", "teks baru"]))
        self.api.offline = True
        self.write("lagi")
        self.press("Generate again", self.ws.page.area)
        self.until(lambda: not self.ws.eleven.busy)
        self.assertIn("cannot be reached", self.text())

    def test_limited_key_takes_a_voice_id(self):
        self.registry.key = LIMITED
        self.open(self.other)
        self.add(10, "halo")
        self.to_eleven()
        self.until(lambda: self.ws.eleven.unlisted)
        row = self.parts(VoiceRow)[0]
        self.assertFalse(row.menu.winfo_ismapped())
        self.assertIn("may not read the list", self.text())
        row.entry.insert(0, "??")
        row.commit()
        self.assertIn("not a voice ID", self.said())
        row.entry.delete(0, "end")
        row.entry.insert(0, "JBFqnCBsd6RMkjVDRZzb")
        self.m.select("voice", "c1")                                         # leaving the page keeps it
        self.pump()
        self.assertEqual(self.m.spec["voice"]["voice_id"], "JBFqnCBsd6RMkjVDRZzb")
        self.press("Generate")
        self.until(lambda: self.m.cue_state("c1") == "ok")

    def test_settings(self):
        self.key("<Control-comma>")
        self.assertIn("Settings", self.text())
        self.assertNotIn("Cancel", self.buttons())
        self.give_key(GOOD)
        self.assertIn("••••••••1234", self.text())
        self.assertNotIn(GOOD, self.text())
        self.assertIn("The key works", self.text())
        self.press("Change")
        self.press("Cancel")
        self.press("Change")
        self.give_key(WRONG)
        self.assertEqual(self.registry.key, GOOD)
        self.press("Cancel")
        self.api.used = 100
        self.press("Check")
        self.until(lambda: not self.ws.eleven.busy)
        self.assertIn("used up", self.text())
        with mock.patch("editor.inspector.settings.messagebox.askyesno", return_value=False):
            self.press("Remove")
        self.assertEqual(self.registry.key, GOOD)
        with mock.patch("editor.inspector.settings.messagebox.askyesno", return_value=True):
            self.press("Remove")
        self.assertIsNone(self.registry.key)
        self.assertEqual(len(self.parts(KeyForm)), 1)
        self.press("✕")
        self.assertIn("Project", self.text())

    def test_render_page_names_what_will_be_silent(self):
        self.add(10, "halo")
        self.ws.show_render()
        self.assertIn("Cue 1 has no voice yet", self.text())
        self.ws.job._render = lambda *a, **k: mock.Mock(run=lambda: Result(ok=True, output="x"))
        self.press("Start")
        self.pump(0.2)


if __name__ == "__main__":
    unittest.main()
