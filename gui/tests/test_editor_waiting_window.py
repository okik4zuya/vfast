"""What is seen while the editor reads files: adding, opening, waveforms (memory `vfast-editor-audio.md`). mpv is faked.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_waiting_window"""
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from editor import theme  # noqa: E402
from tests.test_editor_audio_window import AudioBase  # noqa: E402


class Waiting(AudioBase):
    def setUp(self):
        super().setUp()
        self.go = threading.Semaphore(0)
        self.addCleanup(self.go.release, 50)
        self.new = [self.make(f"n{i}.mp3") for i in (1, 2, 3)]

    def slowly(self, path):
        self.go.acquire(timeout=10)
        return self.probe(path)

    def until(self, what):
        for _ in range(300):
            if what():
                return
            self.pump(0.02)
        self.fail("it did not happen")

    def start(self, paths, do=None):
        """A dialog that gives `paths`; returns before anything of them is read."""
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=paths) as ask:
            (do or self.ws.add_video)()
        return ask

    def slow(self):
        return mock.patch("editor.workspace.probe_media", self.slowly)

    def states(self):
        return self.ws.moving_bar.winfo_ismapped(), self.ws.video_button.cget("state"), self.ws.audio_button.cget("state")

    def test_seen_from_the_first_moment_to_the_end(self):
        self.open(self.audio)
        with self.slow():
            self.start(self.new)
            self.assertEqual((self.said(), self.states()), ("Reading n1.mp3…  (1 of 3)", (1, "disabled", "disabled")))
            self.assertEqual(self.ws.said.cget("fg"), theme.TEXT)
            ask = self.start(self.new)                                  # a second time, from the menu
            self.assertFalse(ask.called)
            self.assertIn("still being read", self.said())
            self.go.release()
            self.until(lambda: self.said() == "Reading n2.mp3…  (2 of 3)")
            self.ws.toast("Something else.")
            self.ws._show_waits()                                       # what its timer does
            self.assertEqual(self.said(), "Reading n2.mp3…  (2 of 3)")
            self.go.release(2)
            self.until(lambda: len(self.m.seq.items) == 4)
        self.assertEqual(self.said(), "3 audio files added at 0:00.0.")
        self.assertEqual((self.states(), self.ws.moving_bar._loop_running), ((0, "normal", "normal"), False))

    def test_one_file_and_where_it_went(self):
        self.open(self.audio)
        self.choose("workspace", self.new[:1], lambda: self.ws.add_video(end=True))
        self.assertEqual(self.said(), "n1.mp3 added at 1:40.0.")

    def test_songs(self):
        self.open()
        with mock.patch("editor.workspace.read_songs", side_effect=lambda paths: self.go.acquire(timeout=10) and ([], ["no song"])):
            self.start(self.new[:1], self.ws.add_audio)
            self.assertEqual((self.said(), self.states()), ("Reading n1.mp3…", (1, "disabled", "disabled")))
            self.go.release()
            self.until(lambda: self.said() == "no song")
        self.assertEqual(self.states(), (0, "normal", "normal"))

    def test_an_error_nobody_thought_of_ends_it_too(self):
        self.open(self.audio)
        with mock.patch("editor.workspace.probe_media", side_effect=ValueError("odd")):
            self.start(self.new[:1])
            self.until(lambda: not self.ws._waits)
        self.assertEqual((self.said(), self.states()[0]), ("n1.mp3 cannot be used: odd", 0))

    def test_another_file_is_opened_meanwhile(self):
        self.open(self.audio)
        old = self.ws
        with self.slow():
            self.start(self.new[:1])
            self.open()
            with mock.patch.object(old, "_insert") as insert:
                self.go.release()
                self.pump(0.3)
        self.assertFalse(insert.called)
        self.assertEqual((self.said(), self.states()[0], len(self.m.seq.items)), ("", 0, 1))

    def test_opening(self):
        read = threading.Event()
        self.addCleanup(read.set)
        with mock.patch("editor.window.open_media", side_effect=lambda path: read.wait(10) and None):
            self.win.open_video(self.audio)
            start = self.win.start
            self.assertEqual((start.message.cget("text"), start.moving.winfo_ismapped()), ("Opening a.mp3…", 1))
            read.set()
            self.until(lambda: "cannot be opened" in start.message.cget("text"))
            self.assertFalse(start.moving.winfo_ismapped())
        self.open(self.audio)
        read.clear()
        with mock.patch("editor.window.open_media", side_effect=lambda path: read.wait(10) and None):
            self.win.open_video(self.video)
            self.assertTrue(self.said().startswith("Opening "))
            self.assertEqual(self.states()[:2], (1, "normal"))
            read.set()
            self.until(lambda: "cannot be opened" in self.said())
        self.assertFalse(self.states()[0])

    def test_waveform_that_is_being_made(self):
        for path in (self.audio, self.video):
            self.open(path)
            v = self.ws.timeline
            words = lambda: [v.canvas.itemcget(i, "text") for i in v.canvas.find_withtag("making")]  # noqa: E731
            self.assertEqual(words(), [])
            v.making = lambda media: 40
            v.wave_progress()
            v.wave_progress()
            self.assertEqual(words(), ["Waveform 40%"])
            self.m.split(98)                                            # no room on the short one
            self.assertEqual(words(), ["Waveform 40%"])
            v.making = lambda media: None
            v.wave_ready()
            self.assertEqual(words(), [])

    def test_a_long_name(self):
        self.assertEqual(theme.short_name("C:/x/" + "a" * 50 + " part 2.mp3"), "a" * 21 + "…a part 2.mp3"[:1] + ("a" * 50 + " part 2.mp3")[-12:])


if __name__ == "__main__":
    unittest.main()
