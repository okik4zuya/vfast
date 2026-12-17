"""Voiceover panel (phase 4a) inside the real App: a real Tk window, real ffmpeg-made videos, mpv NOT started
(MpvEmbed.load is stubbed; the player position is faked where a test needs one).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_voiceover_panel"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import voiceover as vo  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def make_video(path, seconds=20):
    subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size=320x180:rate=30:duration={seconds}", "-c:v", "libx264", "-preset", "ultrafast",
                    path], check=True, creationflags=NOWIN)


class PanelBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = cls.tmp.name
        make_video(os.path.join(cls.dir, "a.mp4"), 20)
        make_video(os.path.join(cls.dir, "b.mp4"), 12)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        for f in os.listdir(self.dir):
            path = os.path.join(self.dir, f)
            if ".voiceover" in f or f.endswith("_vo.mp4") or f == "settings.json":   # no state between tests
                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
        env = mock.patch.dict(os.environ, {"VFAST_SETTINGS": os.path.join(self.dir, "settings.json")})
        env.start()
        self.addCleanup(env.stop)
        load = mock.patch("widgets.mpv_embed.MpvEmbed.load", lambda *a, **k: None)
        load.start()
        self.addCleanup(load.stop)
        import app as appmod
        try:
            self.app = appmod.App()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        self.app.geometry("960x680+40+40")
        self.logs = []
        self.app.log = self.logs.append
        self.addCleanup(self._close)
        self.app.set_project_dir(self.dir)
        self.p = self.open_panel()

    def _close(self):
        try:
            for job in self.app.tk.call("after", "info"):   # app/customtkinter/poller timers: no noise on exit
                self.app.after_cancel(job)
            self.app.destroy()
        except tk.TclError:
            pass

    def pump(self, sec=0.2):
        end = time.time() + sec
        while time.time() < end:
            self.app.update()
            time.sleep(0.005)

    def open_panel(self, name="voiceover"):
        self.app.show_panel(name)
        for _ in range(400):
            self.app.update()
            found = [w for w in self.app.panel_frame.winfo_children()
                     if type(w).__name__ == ("VoiceoverPanel" if name == "voiceover" else "MergePanel")]
            if found:
                self.pump(0.1)
                return found[0]
            time.sleep(0.01)
        self.fail("panel did not open")

    def choose_video(self, name):
        self.p.video_menu.set(name)
        self.p._on_video_change()
        self.pump(0.05)

    def type_text(self, text, settle=True):
        self.p.text_box.delete("1.0", "end")
        self.p.text_box.insert("1.0", text)
        self.p._commit_text()
        if settle and self.p._full_job is not None:      # what the 600 ms pause would do
            self.p._full_refresh()

    def saved(self, video="a.mp4"):
        self.p.session.flush()
        path = os.path.join(self.dir, os.path.splitext(video)[0] + vo.SUFFIX)
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)


class Editing(PanelBase):
    def test_opens_on_first_video_with_empty_editor(self):
        self.assertTrue(self.p.session.video.endswith("a.mp4"))
        self.assertEqual(self.p._total(), 20.0)
        self.assertEqual(self.p.cue_title.cget("text"), "No cue - press M or + Add")
        self.assertEqual(self.p.start_entry.cget("state"), "disabled")
        self.assertEqual(self.p.summary_label.cget("text"), "No cues yet")
        self.assertIn("voiceover", self.app.sidebar.buttons)

    def test_add_type_and_budget(self):
        self.p._add_at(2.0)
        self.type_text("Halo semua, selamat datang.")
        self.p._add_at(8.0)
        self.type_text(" ".join(["kata"] * 35))
        cues = self.saved()["cues"]
        self.assertEqual([(c["start"], c["text"][:4]) for c in cues],
                         [("00:00:02.000", "Halo"), ("00:00:08.000", "kata")])
        self.assertEqual(self.p.cue_title.cget("text"), "Cue 2 of 2")
        self.assertIn("over", self.p.budget_words.cget("text"))            # 35 words in a 12 s slot at 2.5 w/s
        self.assertIn("estimate", self.p.budget_secs.cget("text"))
        rows = [self.p.tree.item(i, "values") for i in self.p.tree.get_children()]
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1][4].startswith("over"))
        self.assertIn("1 over", self.p.summary_label.cget("text"))
        self.assertEqual(self.p.tree.selection(), (cues[1]["id"],))

    def test_typing_updates_row_now_and_the_rest_after_a_pause(self):
        self.p._add_at(2.0)
        self.type_text("Halo")
        self.type_text(" ".join(["kata"] * 60), settle=False)
        row = self.p.tree.item(self.p._sel_id, "values")
        self.assertTrue(row[4].startswith("over"))                       # the row at once
        self.assertIn("over", self.p.budget_words.cget("text"))          # the budget at once
        self.assertNotIn("over", self.p.summary_label.cget("text"))      # summary waits for the pause
        self.assertEqual(self.p.session.spec["cues"][0]["text"].count("kata"), 60)   # spec already written
        self.pump(0.8)
        self.assertIn("1 over", self.p.summary_label.cget("text"))
        self.assertIn("over", self.p.timeline.items[0].label)

    def test_restored_after_leaving_the_panel(self):
        self.p._add_at(3.0)
        self.type_text("Tersimpan?")
        self.p.text_box.insert("end", " Ya.")      # never committed by a key: destroy() must keep it
        self.open_panel("merge")
        self.p = self.open_panel()
        self.assertEqual([c["text"] for c in self.p.session.spec["cues"]], ["Tersimpan? Ya."])
        self.assertEqual(self.p.text_box.get("1.0", "end-1c"), "Tersimpan? Ya.")

    def test_no_leak_between_videos(self):
        self.p._add_at(1.0)
        self.type_text("Video A")
        self.choose_video("b.mp4")
        self.assertEqual(self.p.session.spec["cues"], [])
        self.assertEqual(self.p.tree.get_children(), ())
        self.assertEqual(self.p.timeline.items, [])
        self.assertEqual(self.p._total(), 12.0)
        self.choose_video("a.mp4")
        self.assertEqual([c["text"] for c in self.p.session.spec["cues"]], ["Video A"])

    def test_times_reorder_and_selection_follows_the_cue(self):
        self.p._add_at(2.0)
        self.type_text("satu")
        self.p._add_at(10.0)
        self.type_text("dua")
        second = self.p._sel_id
        self.p.start_entry.delete(0, "end")
        self.p.start_entry.insert(0, "00:00:01")
        self.p._commit_time("start")
        self.assertEqual([c["text"] for c in self.p.session.spec["cues"]], ["dua", "satu"])
        self.assertEqual(self.p._sel_id, second)
        self.assertEqual(self.p.cue_title.cget("text"), "Cue 1 of 2")
        self.p.start_entry.delete(0, "end")
        self.p.start_entry.insert(0, "abc")
        self.p._commit_time("start")
        self.assertTrue(any("tidak valid" in m for m in [i.message for i in self.p.session.issues]))
        self.assertTrue(self.p.banner.visible)
        self.assertEqual(self.p.slot_label.cget("text"), "Slot: start is not a valid time")

    def test_editor_never_writes_into_a_cue_it_does_not_show(self):
        self.p._add_at(2.0)
        self.type_text("milik cue satu")
        self.p._add_at(8.0)
        self.type_text("milik cue dua")
        first = self.p.session.spec["cues"][0]["id"]
        self.p._sel_id = first                     # selection moved without loading the editor
        self.p._commit_text()
        self.p._commit_time("start")
        self.assertEqual([c["text"] for c in self.p.session.spec["cues"]], ["milik cue satu", "milik cue dua"])
        self.assertEqual(self.p.session.spec["cues"][0]["start"], "00:00:02.000")

    def test_end_limits_the_slot_and_clears(self):
        self.p._add_at(2.0)
        self.type_text("Halo")
        self.p.end_entry.insert(0, "00:00:05")
        self.p._commit_time("end")
        self.assertIn("3.0 s, End set", self.p.slot_label.cget("text"))
        self.assertTrue(self.p.timeline.items[0].resizable)
        self.p._clear_end()
        self.assertEqual(self.p.session.spec["cues"][0]["end"], "")
        self.assertIn("until the next cue", self.p.slot_label.cget("text"))

    def test_capture_from_the_player(self):
        self.p._add_at(2.0)
        with mock.patch.object(self.p.mpv_embed, "is_running", return_value=True), \
                mock.patch.object(self.p.mpv_embed, "get_time_pos_async", side_effect=lambda cb: cb(7.25)):
            self.p._capture("end")
            self.p._capture("start")
        c = self.p.session.spec["cues"][0]
        self.assertEqual((c["start"], c["end"]), ("00:00:07.250", "00:00:07.250"))
        self.assertEqual(self.p.start_entry.get(), "00:00:07.250")

    def test_add_at_playhead_and_keys(self):
        with mock.patch.object(self.p.mpv_embed, "is_running", return_value=True), \
                mock.patch.object(self.p.mpv_embed, "get_time_pos_async", side_effect=lambda cb: cb(4.5)):
            self.p.focus_set()
            self.pump(0.05)
            self.assertEqual(self.p._on_key_m(None), "break")
        self.assertEqual(self.p.session.spec["cues"][0]["start"], "00:00:04.500")
        self.assertIs(self.app.focus_get(), self.p.text_box._textbox)
        self.assertIsNone(self.p._on_key_m(None))            # typing in the text box: M is a letter
        self.assertEqual(len(self.p.session.spec["cues"]), 1)
        self.p._add_at(9.0)
        ids = [c["id"] for c in self.p.session.spec["cues"]]
        self.assertEqual(self.p._step(-1), "break")
        self.assertEqual(self.p._sel_id, ids[0])
        self.p._step(-1)
        self.assertEqual(self.p._sel_id, ids[0])                # clamps at the first cue
        self.p._step(1)
        self.assertEqual(self.p._sel_id, ids[1])

    def test_delete_asks_only_when_there_is_text(self):
        self.p._add_at(1.0)
        self.p._add_at(5.0)
        self.type_text("isi")
        with mock.patch("panels.voiceover.confirm_delete", return_value=False) as ask:
            self.p._delete_selected()
            self.assertEqual(ask.call_count, 1)
        self.assertEqual(len(self.p.session.spec["cues"]), 2)
        with mock.patch("panels.voiceover.confirm_delete", return_value=True):
            self.p._delete_selected()
        with mock.patch("panels.voiceover.confirm_delete") as ask:
            self.p._delete_selected()                          # the empty cue: no question
            ask.assert_not_called()
        self.assertEqual(self.p.session.spec["cues"], [])
        self.assertEqual(self.p.cue_title.cget("text"), "No cue - press M or + Add")

    def test_reset_asks(self):
        self.p._add_at(1.0)
        with mock.patch("panels.voiceover.confirm_delete", return_value=False):
            self.p._reset_spec()
        self.assertEqual(len(self.p.session.spec["cues"]), 1)
        with mock.patch("panels.voiceover.confirm_delete", return_value=True):
            self.p._reset_spec()
        self.assertEqual(self.p.session.spec["cues"], [])


class TimelineAndList(PanelBase):
    def test_tree_click_selects_and_seeks(self):
        self.p._add_at(2.0)
        self.p._add_at(9.0)
        first = self.p.session.spec["cues"][0]["id"]
        with mock.patch.object(self.p.nav, "goto") as goto:
            self.p.tree.selection_set(first)
            self.pump(0.05)
            goto.assert_called_once_with(2.0)
        self.assertEqual(self.p._sel_id, first)
        self.assertEqual(self.p.start_entry.get(), "00:00:02.000")

    def test_drag_writes_spec_only_on_release(self):
        self.p._add_at(2.0)
        self.type_text("geser")
        cid = self.p._sel_id
        self.p._on_timeline_change(0, "00:00:03.000", "", False)
        self.assertEqual(self.p.session.spec["cues"][0]["start"], "00:00:02.000")
        self.assertEqual(self.p.start_entry.get(), "00:00:03.000")    # the field follows the drag
        self.p._on_timeline_change(0, "00:00:04.000", "", True)
        self.assertEqual(self.saved()["cues"][0]["start"], "00:00:04.000")
        self.assertEqual(self.p._sel_id, cid)

    def test_timeline_seek_scrubs_then_goes(self):
        with mock.patch.object(self.p.nav, "scrub") as scrub, mock.patch.object(self.p.nav, "goto") as goto:
            self.p._on_timeline_seek(5.0, False)
            self.p._on_timeline_seek(6.0, True)
        scrub.assert_called_once_with(5.0)
        goto.assert_called_once_with(6.0)
        self.assertEqual(self.p.timeline.playhead, 6.0)

    def test_double_click_on_track_adds_a_cue(self):
        self.p.timeline.on_add_at(12.0)
        self.assertEqual(self.p.session.spec["cues"][0]["start"], "00:00:12.000")

    def test_wheel_on_tree_and_text_does_not_scroll_the_page(self):
        for i in range(30):
            self.p._add_at(i * 0.5)
        self.pump(0.1)
        page = self.p._right._parent_canvas
        before = page.yview()
        self.p.tree.event_generate("<MouseWheel>", delta=-120)
        self.p.text_box._textbox.event_generate("<MouseWheel>", delta=-120)
        self.pump(0.05)
        self.assertEqual(page.yview(), before)
        self.assertGreater(self.p.tree.yview()[0], 0.0)

    def test_wheel_on_timeline_zooms(self):
        c = self.p.timeline.canvas
        span = self.p.timeline.vp.span
        c.event_generate("<MouseWheel>", delta=120, x=200, y=40)
        self.pump(0.05)
        self.assertLess(self.p.timeline.vp.span, span)

    def test_play_cue_previews_the_slot_and_suspends_polling(self):
        self.p._add_at(2.0)
        self.p._add_at(6.0)
        self.p._step(-1)
        with mock.patch.object(self.p.nav, "preview") as prev, \
                mock.patch.object(type(self.p.nav), "previewing", new=mock.PropertyMock(return_value=True)):
            self.p._play_cue()
        prev.assert_called_once_with("00:00:02.000", "00:00:05.700", duration=20.0)
        self.assertTrue(self.p.poller.suspended)


class VoiceAndModel(PanelBase):
    def test_voice_model_speed_go_into_the_spec(self):
        self.p._voices = [vo.VoiceInfo("v1", "Rachel", "premade"), vo.VoiceInfo("v2", "Rachel", "premade")]
        self.p._fill_voice_menu()
        labels = self.p.voice_menu.cget("values")
        self.assertEqual(labels[0], "Rachel · premade")
        self.assertTrue(labels[1].startswith("Rachel · premade ("))
        self.p._on_voice(labels[1])
        self.assertEqual((self.p.session.spec["voice_id"], self.p.session.spec["voice_name"]), ("v2", "Rachel"))
        self.p._on_model("Eleven v4")
        self.assertEqual(self.p.session.spec["model_id"], "eleven_v4")
        self.p._on_speed("1.05")
        self.assertEqual(self.p.session.spec["voice_settings"]["speed"], 1.05)
        saved = self.saved()
        self.assertEqual((saved["voice_id"], saved["model_id"]), ("v2", "eleven_v4"))

    def test_unknown_saved_voice_is_shown_not_dropped(self):
        self.p.session.update(voice_id="gone", voice_name="Old voice")
        with self.p.session.applying():
            self.p._sync_widgets()
        self.assertEqual(self.p.voice_menu.get(), "Old voice (saved)")
        self.assertEqual(self.p.session.spec["voice_id"], "gone")

    def test_fetch_without_key_explains(self):
        with mock.patch("core.voiceover.api_key", return_value=None):
            self.p._fetch_lists()
        self.assertTrue(any("ELEVENLABS_API_KEY" in m for m in self.logs))

    def test_fetched_lists_are_cached(self):
        self.p._lists_fetched([vo.VoiceInfo("v9", "Budi", "cloned")], [vo.ModelInfo("eleven_v4", "Eleven v4")], None)
        self.assertEqual(self.p.voice_menu.cget("values"), ["Budi · cloned", "Enter voice ID..."])
        self.assertEqual([v.voice_id for v in vo.cached_voices()], ["v9"])
        self.assertIn("Eleven Multilingual v2", self.p.model_menu.cget("values"))   # the spec's model stays listed


REAL_CLIENT = vo.ElevenLabsClient
PERMISSION_BODY = json.dumps({"detail": {"type": "authentication_error", "code": "unauthorized",
                                         "status": "missing_permissions",
                                         "message": "The API key you used is missing the permission voices_read."}})


class Net:
    """Fake ElevenLabs transport answering with a REAL 1.5 s mp3 (made once by ffmpeg). `fail` = call numbers
    (1-based) that get a 401; `gate` = an Event each call waits for; `on_call(n)` runs inside the worker."""

    def __init__(self, audio_b64, fail=(), gate=None, on_call=None, status=200, body=None):
        self.audio_b64, self.fail, self.gate, self.on_call = audio_b64, set(fail), gate, on_call
        self.status, self.body = status, body
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((url, json.loads(body) if body else None))
        n = len(self.calls)
        if self.on_call:
            self.on_call(n)
        if self.gate is not None:
            self.gate.wait(10)
        if self.body is not None:
            return self.status, {}, self.body.encode()
        if n in self.fail:
            return 401, {}, json.dumps({"detail": {"status": "quota_exceeded", "message": "No credits."}}).encode()
        out = {"audio_base64": self.audio_b64,
               "alignment": {"characters": ["x"], "character_start_times_seconds": [0.0],
                             "character_end_times_seconds": [1.4]}}
        return 200, {"request-id": f"r{n}", "character-cost": "10"}, json.dumps(out).encode()


class GenBase(PanelBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        mp3 = os.path.join(cls.dir, "tone.mp3")
        subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=44100:duration=1.5", "-c:a", "libmp3lame", mp3],
                       check=True, creationflags=NOWIN)
        with open(mp3, "rb") as f:
            cls.audio_b64 = __import__("base64").b64encode(f.read()).decode()

    def setUp(self):
        super().setUp()
        self.results = []
        self.app.log_result = lambda msg, path: self.results.append((msg, path))

    def use_net(self, net, key="k"):
        for p in (mock.patch.object(vo, "api_key", return_value=key),
                  mock.patch.object(vo, "ElevenLabsClient", lambda k: REAL_CLIENT(k, net))):
            p.start()
            self.addCleanup(p.stop)
        return net

    def cues(self, *items, voice="JBFqnCBsd6RMkjVDRZzb"):
        if voice:
            self.p.session.update(voice_id=voice, voice_name="George")
        for t, text in items:
            self.p._add_at(t)
            self.type_text(text)

    def wait_idle(self, sec=15):
        end = time.time() + sec
        while self.p.session.running and time.time() < end:
            self.pump(0.05)
        self.assertFalse(self.p.session.running, "job did not finish")
        self.pump(0.1)

    def rates(self):
        from core import settings
        return settings.get(vo.RATES_KEY) or {}


class Generating(GenBase):
    def test_missing_key_explains_and_button_stays_enabled(self):
        self.cues((2.0, "satu dua tiga"))
        self.assertEqual(self.p.generate_btn.cget("state"), "normal")
        with mock.patch.object(vo, "api_key", return_value=None):
            self.p._generate_changed()
        self.assertTrue(any(vo.ENV_KEY in m for m in self.logs))
        self.assertFalse(self.p.session.running)

    def test_needs_a_voice(self):
        net = self.use_net(Net(self.audio_b64))
        self.cues((2.0, "satu dua tiga"), voice=None)
        self.p._generate_changed()
        self.assertTrue(any("Choose a voice" in m for m in self.logs))
        self.assertEqual(net.calls, [])

    def test_confirm_cancel_sends_nothing(self):
        net = self.use_net(Net(self.audio_b64))
        self.cues((2.0, "satu dua tiga"), (8.0, "empat lima enam"))
        with mock.patch.object(self.p, "_ask_ok", return_value=False) as ask:
            self.p._generate_changed()
        self.assertIn("Generate 2 cues (28 characters)", ask.call_args[0][1])
        self.assertIn("Eleven Multilingual v2", ask.call_args[0][1])
        self.assertEqual(net.calls, [])
        self.assertFalse(self.p.session.running)

    def test_results_by_id_while_cues_move_and_calibration_only_when_fresh(self):
        gate = __import__("threading").Event()
        net = self.use_net(Net(self.audio_b64, gate=gate))
        self.cues((2.0, "satu dua tiga empat"), (8.0, "lima enam tujuh delapan"))
        first, second = [c["id"] for c in self.p.session.spec["cues"]]
        with mock.patch.object(self.p, "_ask_ok", return_value=True):
            self.p._generate_changed()
        self.assertTrue(self.p.session.running)
        self.assertEqual(self.p.generate_btn.cget("text"), "Stop")
        self.assertEqual(self.p.video_menu.cget("state"), "disabled")
        self.p._update_cues(vo.with_cue(self.p.session.spec["cues"], second, start="00:00:01.000"))  # re-sorted
        self.assertEqual(self.p.session.spec["cues"][0]["id"], second)
        gate.set()
        self.wait_idle()
        spec = self.p.session.spec
        for c in spec["cues"]:
            self.assertEqual(c["clip"]["hash"], vo.cue_hash(c["text"], spec), c["id"])
            self.assertEqual(vo.clip_state(c, spec, self.p.session.video), "ok")
        self.assertEqual(len(net.calls), 2)
        self.assertEqual(self.p.generate_btn.cget("text"), "Generate changed")
        self.assertEqual(self.p.video_menu.cget("state"), "normal")
        self.assertEqual(list(self.rates().values())[0]["n"], 2)
        self.assertIn("generated", self.p.tree.item(first, "values")[4])
        self.assertTrue(any("2 new, 0 reused" in m for m in self.logs))
        # detach both clips: the files are cached -> attached again for free, no question, no calibration
        self.p._update_cues([dict(c, clip=None) for c in spec["cues"]])
        self.assertIn("2 cached", self.p.summary_label.cget("text"))
        with mock.patch.object(self.p, "_ask_ok") as ask:
            self.p._generate_changed()
            self.wait_idle()
            ask.assert_not_called()
        self.assertEqual(len(net.calls), 2)
        self.assertEqual(list(self.rates().values())[0]["n"], 2)
        self.assertTrue(all(c["clip"] for c in self.p.session.spec["cues"]))
        self.assertIn("generated", self.saved() and self.p.tree.item(first, "values")[4])
        self.assertEqual(len(self.saved()["cues"]), 2)

    def test_video_switch_refused_while_running(self):
        self.p._set_busy("generate")
        self.choose_video("b.mp4")
        self.assertTrue(self.p.session.video.endswith("a.mp4"))
        self.assertEqual(self.p.video_menu.get(), "a.mp4")
        self.assertTrue(any("Wait until generate finishes" in m for m in self.logs))
        self.p._set_busy(None)
        self.choose_video("b.mp4")
        self.assertTrue(self.p.session.video.endswith("b.mp4"))

    def test_stop_after_the_current_cue(self):
        net = self.use_net(Net(self.audio_b64, on_call=lambda n: self.p._stop.set()))   # Stop pressed meanwhile
        self.cues((2.0, "satu"), (6.0, "dua"), (10.0, "tiga"))
        with mock.patch.object(self.p, "_ask_ok", return_value=True):
            self.p._generate_changed()
        self.wait_idle()
        self.assertEqual(len(net.calls), 1)
        self.assertEqual(sum(1 for c in self.p.session.spec["cues"] if c["clip"]), 1)   # the paid one is kept
        self.assertTrue(any("Stopped: 1 of 3" in m for m in self.logs))
        self.assertEqual(self.p.generate_btn.cget("text"), "Generate changed")

    def test_stop_button_sets_the_flag(self):
        self.p._set_busy("generate")
        self.p._generate_changed()
        self.assertTrue(self.p._stop.is_set())
        self.assertEqual(self.p.generate_btn.cget("text"), "Stopping...")
        self.p._set_busy(None)

    def test_error_stops_and_unlocks(self):
        net = self.use_net(Net(self.audio_b64, fail={2}))
        self.cues((2.0, "satu"), (6.0, "dua"), (10.0, "tiga"))
        with mock.patch.object(self.p, "_ask_ok", return_value=True):
            self.p._generate_changed()
        self.wait_idle()
        self.assertEqual(len(net.calls), 2)
        self.assertTrue(any("No credits" in m for m in self.logs))
        self.assertEqual(self.p.generate_btn.cget("state"), "normal")
        self.assertEqual(self.p.render_btn.cget("state"), "normal")

    def test_generate_this_cue_only(self):
        net = self.use_net(Net(self.audio_b64))
        self.cues((2.0, "satu"), (6.0, "dua"))
        self.p._step(-1)
        with mock.patch.object(self.p, "_ask_ok") as ask:
            self.p._generate_cue()
            self.wait_idle()
            ask.assert_not_called()                 # one short cue: no question
        self.assertEqual([c["clip"] is not None for c in self.p.session.spec["cues"]], [True, False])
        self.assertEqual(len(net.calls), 1)
        self.p._step(-1)
        self.p._generate_cue()
        self.assertTrue(any("already generated" in m for m in self.logs))

    def test_over_the_model_limit_is_not_sent(self):
        net = self.use_net(Net(self.audio_b64))
        self.p._models = [vo.ModelInfo(vo.DEFAULT_MODEL, "Tiny", 10)]
        self.cues((2.0, "kalimat yang terlalu panjang"))
        self.p._generate_changed()
        self.assertTrue(any("over the limit of Tiny (10)" in m for m in self.logs))
        self.assertEqual(net.calls, [])

    def test_leaving_the_panel_mid_run(self):
        gate = __import__("threading").Event()
        net = self.use_net(Net(self.audio_b64, gate=gate))
        self.cues((2.0, "satu"), (6.0, "dua"))
        with mock.patch.object(self.p, "_ask_ok", return_value=True):
            self.p._generate_changed()
        self.open_panel("merge")                    # destroys the panel: Stop
        gate.set()
        end = time.time() + 10
        cache = vo.cache_dir(os.path.join(self.dir, "a.mp4"))
        while time.time() < end and not (os.path.isdir(cache) and os.listdir(cache)):
            self.pump(0.05)
        self.pump(0.3)
        self.assertEqual(len(net.calls), 1)
        self.p = self.open_panel()
        self.assertIn("1 cached", self.p.summary_label.cget("text"))   # attached for free by the next Generate

    def test_enter_voice_id(self):
        with mock.patch.object(self.p, "_ask_voice_id", return_value=" JBFqnCBsd6RMkjVDRZzb "), \
                mock.patch.object(self.p, "_ask_voice_name", return_value="George"):
            self.p._on_voice("Enter voice ID...")
        self.assertEqual((self.p.session.spec["voice_id"], self.p.session.spec["voice_name"]),
                         ("JBFqnCBsd6RMkjVDRZzb", "George"))
        self.assertEqual(self.p.voice_menu.get(), "George · saved")
        self.assertEqual([(v.voice_id, v.category) for v in vo.cached_voices()], [("JBFqnCBsd6RMkjVDRZzb", "saved")])
        # a later successful ↻ keeps the voice entered by ID
        self.p._lists_fetched([vo.VoiceInfo("v9", "Budi", "cloned")], None, None)
        self.assertEqual([v.name for v in vo.cached_voices()], ["Budi", "George"])
        with mock.patch.object(self.p, "_ask_voice_id", return_value="not an id!"):
            self.p._on_voice("Enter voice ID...")
        self.assertEqual(self.p.session.spec["voice_id"], "JBFqnCBsd6RMkjVDRZzb")
        self.assertTrue(any("does not look like a voice ID" in m for m in self.logs))

    def test_fetch_with_a_tts_only_key_explains(self):
        self.use_net(Net(self.audio_b64, status=401, body=PERMISSION_BODY))
        self.p._fetch_lists()
        end = time.time() + 5
        while self.p._fetching and time.time() < end:
            self.pump(0.05)
        self.assertTrue(any("missing the permission voices_read" in m for m in self.logs))
        self.assertTrue(any("Voices: Read" in m for m in self.logs))
        self.assertEqual(self.p.fetch_btn.cget("state"), "normal")


class SyncedPreview(GenBase):
    """Option B in the panel: the preview file follows the current clips and goes to the player as one track."""

    def setUp(self):
        super().setUp()
        self.audio_calls = []
        p = mock.patch.object(self.p.mpv_embed, "set_voiceover_audio",
                              side_effect=lambda path, orig: self.audio_calls.append((path, orig)))
        p.start()
        self.addCleanup(p.stop)

    def wait_preview(self, cond, sec=10):
        end = time.time() + sec
        while time.time() < end and not cond():
            self.pump(0.05)
        self.assertTrue(cond(), "preview did not reach the expected state")

    def test_built_after_generate_and_rebuilt_when_a_cue_moves(self):
        self.use_net(Net(self.audio_b64))
        self.cues((2.0, "satu"), (8.0, "dua"))
        with mock.patch.object(self.p, "_ask_ok", return_value=True):
            self.p._generate_changed()
        self.wait_idle()
        self.wait_preview(lambda: self.p._pv_path is not None)
        first = self.p._pv_path
        self.assertTrue(os.path.isfile(first))
        self.assertEqual(self.audio_calls[-1], (first, False))
        cid = self.p.session.spec["cues"][1]["id"]
        self.p._update_cues(vo.with_cue(self.p.session.spec["cues"], cid, start="00:00:12.000"))
        self.wait_preview(lambda: self.p._pv_path not in (None, first))
        self.assertEqual(self.audio_calls[-1], (self.p._pv_path, False))
        self.assertFalse(os.path.exists(first))                    # old preview cleaned up
        self.p.orig_var.set(True)
        self.p._on_hear_original()
        self.assertEqual(self.audio_calls[-1], (self.p._pv_path, True))

    def test_stale_clip_leaves_the_preview_and_none_left_means_silence(self):
        self.use_net(Net(self.audio_b64))
        self.cues((2.0, "satu"))
        self.p._generate_cue()
        self.wait_idle()
        self.wait_preview(lambda: self.p._pv_path is not None)
        self.type_text("satu diubah")                             # clip now stale: not in the preview any more
        self.wait_preview(lambda: self.p._pv_path is None)
        self.assertEqual(self.audio_calls[-1], (None, False))

    def test_switching_video_forgets_the_preview(self):
        self.use_net(Net(self.audio_b64))
        self.cues((2.0, "satu"))
        self.p._generate_cue()
        self.wait_idle()
        self.wait_preview(lambda: self.p._pv_path is not None)
        self.choose_video("b.mp4")
        self.assertIsNone(self.p._pv_path)
        self.assertEqual(self.audio_calls[-1], (None, False))
        self.choose_video("a.mp4")                                 # file still there: used at once, no rebuild
        self.assertIsNotNone(self.p._pv_path)
        self.assertEqual(self.p._pv_building, 0)


class Rendering(GenBase):
    def generate_all(self):
        self.use_net(Net(self.audio_b64))
        with mock.patch.object(self.p, "_ask_ok", return_value=True):
            self.p._generate_changed()
        self.wait_idle()

    def test_nothing_to_render(self):
        self.cues((2.0, "satu"))
        self.p._render()
        self.assertTrue(any("Nothing to render" in m for m in self.logs))
        self.assertTrue(any("Cue 1: not generated - not in the render" in m for m in self.logs))

    def test_render_reports_skipped_then_writes_vo(self):
        self.cues((2.0, "satu"), (8.0, "dua"))
        self.generate_all()
        self.p._add_at(14.0)
        self.type_text("tiga belum")
        with mock.patch.object(self.p, "_ask_ok", return_value=True) as ask:
            self.p._render()
            self.assertTrue(self.p.session.running)
            self.wait_idle(60)
        msg = ask.call_args[0][1]
        self.assertIn("Render 2 cue(s) onto a.mp4?", msg)
        self.assertIn("Cue 3: not generated", msg)
        out = os.path.join(self.dir, "a_vo.mp4")
        self.assertTrue(os.path.isfile(out))
        self.assertEqual(self.results, [("[Voiceover] Done: a_vo.mp4", out)])
        dur = float(subprocess.run([vo.ffprobe_path(), "-v", "error", "-show_entries", "format=duration", "-of",
                                    "csv=p=0", out], capture_output=True, text=True, creationflags=NOWIN).stdout)
        self.assertAlmostEqual(dur, 20.0, delta=0.1)
        # second render: the existing output is mentioned before it is replaced
        self.p._update_cues(vo.without_cue(self.p.session.spec["cues"], self.p._sel_id))
        with mock.patch.object(self.p, "_ask_ok", return_value=False) as ask:
            self.p._render()
        self.assertIn("a_vo.mp4 already exists", ask.call_args[0][1])
        self.assertFalse(self.p.session.running)
        os.remove(out)


class Lifecycle(PanelBase):
    def test_keys_unbound_after_leaving(self):
        self.assertTrue(self.app.bind_all("<KeyPress-m>"))
        self.open_panel("merge")
        self.assertFalse(self.app.bind_all("<KeyPress-m>"))
        self.assertFalse(self.app.bind_all("<Control-Up>"))


if __name__ == "__main__":
    unittest.main()
