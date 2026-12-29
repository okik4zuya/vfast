"""An audio project in the editor's window (memory `vfast-editor-audio.md`): what is shown, what is left out, what goes together. mpv is faked.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_audio_window"""
import os
import sys
import tempfile
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import customtkinter as ctk  # noqa: E402

from core import clipspec as cs  # noqa: E402
from core.edit_render import Result  # noqa: E402
from core.sequence import Clip, Media, Sequence  # noqa: E402
from editor import preview, theme  # noqa: E402
from editor.edit_timeline import LOW, TALL  # noqa: E402
from tests.test_editor_window import WindowBase  # noqa: E402


class AudioBase(WindowBase):
    def setUp(self):
        super().setUp()
        self.audio = self.make("a.mp3")
        for p in (mock.patch("editor.workspace.probe_media", self.probe), mock.patch("editor.model.probe_media", self.probe)):
            p.start()
            self.addCleanup(p.stop)

    def make(self, name):
        path = os.path.join(self.dir, name)
        open(path, "w").close()
        return path

    def probe(self, path):
        if path.endswith(".mp4"):
            return super().probe(path)
        return Media(path, self.TOTAL, fps=Fraction(100), codec="mp3", has_audio=True, rate=44100, layout="mono", has_video=False)

    def choose(self, where, paths, do):
        with mock.patch(f"editor.{where}.filedialog.askopenfilenames", return_value=paths) as ask:
            do()
            for _ in range(60):
                self.pump(0.02)
        return ask.call_args.kwargs

    def bar(self):
        return [b.cget("text") for b in self.widgets(self.ws.bar, ctk.CTkButton) if b.winfo_ismapped()]

    def seen(self):
        """Only the words that are on the screen."""
        return "\n".join(str(w.cget("text")) for w in self.widgets(self.ws.page, ctk.CTkLabel) if w.winfo_ismapped())

    def choices(self):
        return [w.cget("values") for w in self.widgets(self.ws.page, ctk.CTkSegmentedButton)]


class Look(AudioBase):
    def test_only_what_makes_sense_for_sound(self):
        self.open(self.audio)
        ws = self.ws
        self.assertEqual((self.m.tracks, ws.timeline.tracks), (("clips",), ["Audio"]))
        self.assertEqual(self.bar(), ["Split", "Delete", "Add audio…", "Fit"])
        self.assertFalse(ws.style_button.winfo_ismapped() or ws.embed.winfo_ismapped())
        self.assertTrue(ws.sound.winfo_ismapped())
        self.assertFalse(ws.embed.picture)
        labels = [ws.menu.entrycget(i, "label") for i in range(ws.menu.index("end") + 1)]
        self.assertEqual(labels, ["Open…", "Open file location", "Keyboard shortcuts", "About"])
        self.assertIn("44.1 kHz, mono", self.text())
        self.m.split(40)
        self.assertNotIn("video", self.text().lower())
        for key in ("<F1>", "<F11>", "<Control-comma>", "<KeyPress-h>", "<KeyPress-r>", "<Control-Down>"):
            self.key(key)
            self.assertEqual((self.said(), ws.zen), ("", None), key)
        self.assertNotIn("zen", self.text().lower())
        self.assertIn("10 ms back / on", self.text())
        ws.show_block("clips", self.m.all_clips[0])
        self.pump()
        self.assertNotIn("Style", self.seen())
        self.m.set_speed(self.m.all_clips[0], 2)
        self.assertNotIn("sped-up", self.seen())                    # they are always heard here
        self.assertEqual(self.speeds[-1]["audio"], "keep")
        self.assertEqual(self.graphs[-1], "")

    def test_a_video_is_as_it_was(self):
        self.open()
        self.assertEqual(self.ws.timeline.tracks, ["Video", "Overlay", "Voice"])
        self.assertEqual((self.ws.timeline.LANE_H, self.ws.sound, self.ws.embed.picture), (30, None, True))
        self.assertEqual(self.bar(), ["Split", "Delete", "Video…", "Audio…", "Overlay ▾", "Voice", "", "Fit"])
        self.assertTrue(self.ws.embed.winfo_ismapped())

    def test_clock_follows_and_steps_are_ten_ms(self):
        self.open(self.audio)
        panel = self.ws.sound
        self.go(12.34)
        self.m.split(12.34)
        self.ws.timeline.set_playhead(12.34)
        self.assertEqual([w.cget("text") for w in (panel.now, panel.whole, panel.clip)], ["0:12.34", "/ 1:40.00", "Clip 2"])
        for key, want in (("<KeyPress-period>", 12.35), ("<KeyPress-comma>", 12.34), ("<KeyPress-comma>", 12.33)):
            self.key(key)
            self.assertAlmostEqual(self.ws.t, want, places=6)
        self.press("▶  Play", panel)
        self.assertEqual(len(self.toggles), 1)
        self.ws._playing(True)
        self.assertEqual(panel.play.cget("text"), "❚❚  Pause")
        self.m.delete_clips(self.m.all_clips[:1])
        self.assertEqual(panel.whole.cget("text"), "/ 1:27.66")

    def test_height_of_the_waveform_and_the_mouse(self):
        self.open(self.audio)
        v = self.ws.timeline
        for w, h in ((760, 520), (1366, 728), (1240, 1000)):
            self.win.geometry(f"{w}x{h}+0+0")
            self.pump(0.3)
            self.assertTrue(LOW <= v.LANE_H <= TALL)
            self.assertEqual(int(v.canvas.cget("height")), v._height())
            self.assertGreaterEqual(self.ws.stage.winfo_height(), self.ws.sound.winfo_height(), (w, h))
        self.m.split(50)
        top, low = v._lane_y0() + 6, v._lane_y0() + v.LANE_H - 6
        for y in (top, low):                                        # all of the block can be grabbed
            self.click(70, y)
            self.assertEqual(self.m.selected_clips, [self.m.all_clips[1]])
            self.click(20, y)
            self.assertEqual(self.m.selected_clips, [self.m.all_clips[0]])
        self.drag(70, 10, low)
        self.assertEqual(self.m.seq.items[0].clip.start, 50)
        self.assertEqual(LOW, 56)

    def test_tracks_that_came_from_outside_are_shown(self):
        self.open(self.audio)
        self.m.add("voice", 5)
        self.pump()
        self.assertEqual(self.ws.timeline.tracks, ["Audio", "Voice"])


class Open(AudioBase):
    def test_names_beside_a_video_of_the_same_name(self):
        self.open(self.audio)
        self.m.split(30)
        self.open()
        self.assertEqual(len(self.m.all_clips), 1)
        self.m.split(60)
        self.open(self.audio)
        self.assertEqual([p.clip.start for p in self.m.seq.items], [0, 30])
        self.assertTrue(all(os.path.exists(os.path.join(self.dir, n)) for n in ("a.edit.json", "a.mp3.edit.json")))

    def test_several_audio_files(self):
        more = [self.make("b.wav"), self.make("c10.flac"), self.make("c9.m4a")]
        said = self.choose("window", [more[1], self.audio, *more[::2], more[0]][:4], self.win.browse)
        self.assertIn("*.mp3", said["filetypes"][0][1])
        self.assertIn("*.mp4", said["filetypes"][0][1])
        self.ws, self.m = self.win.ws, self.win.ws.model
        self.assertEqual([os.path.basename(self.m.media[p.clip.file].path) for p in self.m.seq.items], ["a.mp3", "b.wav", "c9.m4a", "c10.flac"])
        self.assertIn("4 audio files", self.said())

    def test_mixed_files(self):
        video = self.make("z.mp4")
        self.choose("window", [self.audio, video], self.win.browse)
        self.ws, self.m = self.win.ws, self.win.ws.model
        self.assertEqual((self.m.video, len(self.m.seq.items)), (video, 1))
        self.assertIn("a.mp3 is an audio file: “Audio…”", self.text())

    def test_add_audio(self):
        self.open(self.audio)
        other = self.make("b.ogg")
        said = self.choose("workspace", [other, self.video], lambda: self.ws.add_video(end=True))
        self.assertNotIn("mp4", said["filetypes"][0][1])
        self.assertEqual([p.clip.file for p in self.m.seq.items], ["m1", "m2"])
        self.assertIn("a.mp4 was not added", self.said())

    def test_out_of_zen(self):
        self.open()
        self.ws.set_zen(True)
        self.pump(0.2)
        self.open(self.audio)
        self.assertIsNone(self.ws.zen)
        self.assertFalse(self.win.attributes("-fullscreen"))
        self.assertTrue(self.ws.header.winfo_ismapped() and self.ws.sound.winfo_ismapped())

    def test_gone_file_is_silent(self):
        m = Media("x.mp3", 90, fps=Fraction(100), has_audio=True, has_video=False, missing=True)
        with tempfile.TemporaryDirectory() as folder:
            row, track = preview.row(Sequence([Clip("c1", cs.MAIN, 0, 90)], Fraction(100), {cs.MAIN: m}), folder)
            self.assertEqual((os.listdir(folder), track), (["silence-2.flac"], 1))
            self.assertIn("silence-2.flac", row)


class Render(AudioBase):
    def setUp(self):
        super().setUp()
        self.started = []

        def fake(kind):
            def make(video, spec, on_progress=None, **kw):
                self.started.append((kind, kw))
                return mock.Mock(run=lambda: Result(error="only a test"))
            return make
        self.fakes = fake("one"), fake("each")

    def ready(self):
        self.ws.job._render, self.ws.job._each = self.fakes

    def test_defaults_and_formats(self):
        self.open(self.audio)
        self.ready()
        self.ws.show_render()
        self.assertEqual(self.choices(), [["MP3", "M4A", "WAV", "FLAC"]])            # one clip: one file
        self.assertIn("File name", self.text())
        self.assertNotIn("Draft 480p", self.buttons())
        self.m.split(30)                                                             # shows the clip
        self.ws.show_render()
        self.assertEqual(self.choices(), [["One file", "Each clip as a file"], ["MP3", "M4A", "WAV", "FLAC"], ["All 2", "Selected: 1"]])
        self.assertIn("a_02.mp3", self.text())
        self.ws.page._pick(fmt="wav")
        self.assertIn("a_01.wav", self.text())
        self.press("Start")
        self.pump(0.2)
        self.assertEqual(self.started, [("each", {"clips": self.m.all_clips, "fmt": "wav"})])
        self.assertIn("No file was written", self.text())

    def test_remembered_for_audio_and_video(self):
        self.open(self.audio)
        self.ws.fmt = "flac"
        self.open()
        self.assertEqual(self.ws.fmt, "mp4")
        self.ws.fmt = "m4a"
        self.open(self.audio)
        self.assertEqual(self.ws.fmt, "flac")
        self.open()
        self.assertEqual(self.ws.fmt, "m4a")

    def test_sound_of_a_video(self):
        self.open()
        self.ready()
        self.ws.show_render()
        self.ws.page._pick(fmt="mp3")
        self.assertNotIn("Draft 480p", self.buttons())
        self.ws.render_name = "talk.mp4"
        self.assertTrue(self.ws.render_output().endswith("talk.mp3"))
        self.press("Start")
        self.assertEqual([(k, kw["fmt"], os.path.basename(kw["output"])) for k, kw in self.started], [("one", "mp3", "talk.mp3")])

    def test_clips_without_sound_are_told_before(self):
        self.open(self.audio)
        self.m.split(30)
        a, b = self.m.all_clips
        self.m.set_mute([b], True)
        self.ws.show_render()
        self.assertIn("There is no sound in Clip 2", self.text())
        self.assertNotIn("Start", self.buttons())
        self.ws.page._pick(each=False)                               # the other one is heard
        self.assertIn("Start", self.buttons())
        self.m.set_mute([a, b], True)
        self.assertIn("nothing would be heard", self.text())
        self.assertIn(theme.WARN_BG, [w.cget("fg_color") for w in self.widgets(self.ws.page, ctk.CTkFrame)])

    def test_progress_is_that_of_the_sound(self):
        self.open(self.audio)
        job = self.ws.job
        job.state, job.fmt, job.fractions = "running", "mp3", {"picture": 1.0, "voice": 0.25}
        self.ws.show_render()
        self.assertEqual((job.percent, list(self.ws.page._bars)), (25, ["voice"]))
        job.state = "idle"


if __name__ == "__main__":
    unittest.main()
