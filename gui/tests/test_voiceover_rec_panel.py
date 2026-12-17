"""Voiceover panel, engine "recorded" (R2) inside the real App: Source switch, microphone menu, ⏺ Rec with a REAL
ffmpeg capture from a lavfi "microphone" (dshow is replaced), takes (choose / delete / play), Record next, leftover
recovery, a failing mic. mpv is not started (MpvEmbed.load stubbed).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_voiceover_rec_panel"""
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import settings, vo_record as vr, voiceover as vo  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from tests.test_vo_record import MIC  # noqa: E402
from tests.test_voiceover_panel import PanelBase  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
FAKE_MIC = "Mikrofon Palsu (USB)"


def fake_input(mic):
    return ["-re", "-f", "lavfi", "-i", MIC]


class RecBase(PanelBase):
    def setUp(self):
        for target, value in (("panels.voiceover.list_microphones", lambda: [FAKE_MIC]),
                              ("core.vo_record.dshow_input", fake_input),
                              ("panels.voiceover.confirm_delete", lambda *a, **k: True)):
            p = mock.patch(target, value)
            p.start()
            self.addCleanup(p.stop)
        super().setUp()

    def to_recorded(self):
        self.p._on_source("Recorded (my voice)")
        self.wait(lambda: self.p._mics is not None)

    def wait(self, cond, sec=20.0):
        end = time.time() + sec
        while time.time() < end:
            self.app.update()
            if cond():
                return
            time.sleep(0.01)
        self.fail("condition not reached")

    def add_cue(self, seconds, text):
        self.p._add_at(seconds)
        self.type_text(text)
        return self.p._sel_id

    def cue(self, cid):
        cues = self.p.session.spec["cues"]
        return cues[vo.cue_index(cues, cid)]

    def put_take(self, cid, tid, seconds=1.0, text=""):
        """A finished take file made directly with ffmpeg + the spec entry."""
        video = self.p.session.video
        os.makedirs(vo.rec_dir(video), exist_ok=True)
        name = vo.take_file_name(cid, tid)
        subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"sine=frequency=300:duration={seconds}:sample_rate=48000", "-ac", "1", "-c:a", "flac",
                        vr.take_path(video, name)], check=True, creationflags=NOWIN)
        take = {"id": tid, "file": name, "duration": seconds, "onset": 0.05, "speech_end": seconds,
                "text_hash": vo.text_hash(text), "created": ""}
        self.p._update_cues(vo.with_take(self.p.session.spec["cues"], cid, take))


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class SourceAndMic(RecBase):
    def test_switch_source_swaps_settings_and_buttons(self):
        self.assertEqual(self.p.source_menu.get(), "ElevenLabs")
        self.assertEqual(self.p.gen_cue_btn.cget("text"), "Generate")
        self.to_recorded()
        self.pump(0.05)
        self.assertEqual(self.p.session.spec["engine"], "recorded")
        self.assertTrue(self.p.rec_opts.winfo_ismapped())
        self.assertFalse(self.p.el_opts.winfo_ismapped())
        self.assertEqual(self.p.gen_cue_btn.cget("text"), "⏺ Rec")
        self.assertEqual(self.p.generate_btn.cget("text"), "Record next")
        self.assertEqual(self.saved()["engine"], "recorded")
        self.p._on_source("ElevenLabs")
        self.pump(0.05)
        self.assertTrue(self.p.el_opts.winfo_ismapped())
        self.assertEqual(self.p.generate_btn.cget("text"), "Generate changed")

    def test_mic_listed_and_remembered_per_machine(self):
        self.to_recorded()
        self.assertEqual(self.p.mic_menu.get(), FAKE_MIC)
        self.assertEqual(settings.get("voiceover_mic"), FAKE_MIC)
        self.assertNotIn("mic", self.saved())                      # never in the spec (Q6)

    def test_missing_saved_mic_is_shown_and_blocks_rec(self):
        settings.set("voiceover_mic", "Old headset")
        self.to_recorded()
        self.assertEqual(self.p.mic_menu.get(), "Old headset (not found)")
        self.add_cue(2.0, "Halo")
        self.p._toggle_record()
        self.assertIsNone(self.p._rec)
        self.assertTrue(any("Choose a microphone" in m for m in self.logs), self.logs)

    def test_clean_and_gain_go_to_the_spec(self):
        self.to_recorded()
        self.p._on_clean("Voice - Natural")
        self.p._on_gain("+12 dB")
        self.assertEqual(self.saved()["recording"], {"clean": "natural", "gain_db": 12.0})


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Recording(RecBase):
    def test_record_a_take_end_to_end(self):
        self.to_recorded()
        cid = self.add_cue(5.0, "Halo semua, selamat datang")
        self.p.focus_set()
        self.p._on_key_r(None)                                     # R starts
        self.assertIsNotNone(self.p._rec)
        self.assertEqual(self.p.gen_cue_btn.cget("text"), "■ Stop")
        self.assertEqual(self.p.gen_cue_btn.cget("state"), "normal")
        self.assertEqual(self.p.video_menu.cget("state"), "disabled")
        self.assertEqual(self.p.source_menu.cget("state"), "disabled")
        self.assertTrue(self.p.session.running)
        self.wait(lambda: self.p._rec["phase"] == "rec", 5)
        self.assertIn("● REC", self.p.rec_label.cget("text"))
        self.pump(4.8 - 3 * 0.6)                                   # the fake speech ends 4.0 s after the start
        self.p._toggle_record()                                    # Stop
        self.assertEqual(self.p._rec["phase"], "finish")
        self.wait(lambda: self.p._rec is None)
        c = self.cue(cid)
        self.assertEqual([t["id"] for t in c["takes"]], ["t1"])
        self.assertEqual(c["take"], "t1")
        self.assertTrue(os.path.isfile(vr.take_path(self.p.session.video, c["takes"][0]["file"])))
        self.assertFalse(vr.leftovers(self.p.session.video))
        self.assertFalse(self.p.session.running)
        self.assertEqual(self.p.video_menu.cget("state"), "normal")
        self.assertEqual(self.p.gen_cue_btn.cget("text"), "⏺ Rec")
        self.assertIn("Take 1 of 1", self.p.take_label.cget("text"))
        self.assertEqual(self.p.tree.item(cid, "values")[4], "recorded")
        self.assertNotEqual(vo.get_rate(*vo.RECORDED_RATE_KEY), vo.DEFAULT_RATE)     # your pace, calibrated
        plan = vo.mix_plan(self.p.session.spec, self.p.session.video, self.p._total())
        self.assertEqual(len(plan.placements), 1)
        self.assertIsNotNone(self.p._pv_sig)                       # the synced preview follows the take

    def test_failing_mic_unlocks_the_panel(self):
        self.to_recorded()
        self.add_cue(2.0, "Halo")
        with mock.patch("core.vo_record.dshow_input", lambda mic: ["-f", "lavfi", "-i", "nosuchsource=x"]):
            self.p._toggle_record()
            self.wait(lambda: self.p._rec is None, 10)
        self.assertFalse(self.p.session.running)
        self.assertIn("Recording failed", self.p.advice_label.cget("text"))
        self.assertTrue(any("Recording failed" in m for m in self.logs), self.logs)


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Takes(RecBase):
    def test_choose_play_delete(self):
        self.to_recorded()
        cid = self.add_cue(2.0, "Halo")
        self.put_take(cid, "t1", text="Halo")
        self.put_take(cid, "t2", 2.0, text="Halo")
        self.assertIn("Take 2 of 2 · 2.0 s", self.p.take_label.cget("text"))
        self.p._step_take(-1)
        self.assertEqual(self.cue(cid)["take"], "t1")
        self.assertIn("Take 1 of 2", self.p.take_label.cget("text"))
        with mock.patch("subprocess.Popen") as popen:
            popen.return_value.poll.return_value = None
            self.p._play_take()
            self.assertIn("--no-video", popen.call_args[0][0])
            self.assertEqual(self.p.take_play_btn.cget("text"), "■")
            self.p._play_take()                                    # again = stop
            popen.return_value.terminate.assert_called()
        path = vr.take_path(self.p.session.video, "c1-t1.flac")
        self.p._delete_take()
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.cue(cid)["take"], "t2")
        self.assertIn("Take 1 of 1", self.p.take_label.cget("text"))

    def test_script_changed_shown_take_kept(self):
        self.to_recorded()
        cid = self.add_cue(2.0, "Halo")
        self.put_take(cid, "t1", text="Halo")
        self.type_text("Halo, ini teks baru")
        self.assertIn("script changed", self.p.take_label.cget("text"))
        self.assertEqual(self.p.tree.item(cid, "values")[4], "recorded · script changed")

    def test_record_next_selects_the_next_cue_without_take(self):
        self.to_recorded()
        a = self.add_cue(1.0, "Satu")
        b = self.add_cue(5.0, "Dua")
        c = self.add_cue(9.0, "Tiga")
        self.put_take(b, "t1", text="Dua")
        self.p._select(a)
        self.p._bulk_action()
        self.assertEqual(self.p._sel_id, c)

    def test_leftover_becomes_a_take_when_the_video_opens(self):
        self.to_recorded()
        cid = self.add_cue(2.0, "Halo semua")
        video = self.p.session.video
        os.makedirs(vo.rec_dir(video), exist_ok=True)
        raw = vr.raw_path(video, cid, "t4")
        subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", MIC.replace("d=30", "d=5"),
                        "-ac", "1", "-c:a", "flac", raw], check=True, creationflags=NOWIN)
        self.choose_video("b.mp4")
        self.choose_video("a.mp4")
        self.wait(lambda: self.p._rec is None and self.cue(cid)["takes"])
        self.assertEqual(self.cue(cid)["take"], "t4")
        self.assertFalse(os.path.exists(raw))
        self.assertTrue(any("unfinished recording" in m for m in self.logs), self.logs)


if __name__ == "__main__":
    unittest.main()
