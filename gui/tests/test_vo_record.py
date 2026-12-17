"""Voiceover engine "recorded" (R1): spec v2 + migration, takes, engine-aware state / rows / mix, speech finding,
and REAL ffmpeg: a lavfi "microphone" recorded through TakeRecorder, stopped with 'q', trimmed to the speech,
then rendered onto a video. No tkinter, no real microphone.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest discover -s tests -t ."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import sidecar, vo_record as vr, voiceover as vo  # noqa: E402
from core.paths import ffmpeg_path, ffprobe_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _ff(*args):
    return subprocess.run([ffmpeg_path(), "-hide_banner", *args], capture_output=True, text=True,
                          creationflags=NOWIN)


def _dur(path):
    out = subprocess.check_output([ffprobe_path(), "-v", "error", "-show_entries", "format=duration", "-of",
                                   "csv=p=0", path], text=True, creationflags=NOWIN)
    return float(out.strip())


def cue(cid, start, text="", takes=None, take="", clip=None):
    c = vo.new_cue(cid, start, text)
    c["takes"], c["take"], c["clip"] = list(takes or []), take, clip
    return c


def take(tid, cid="c1", text="", speech_end=2.0, duration=2.2):
    return {"id": tid, "file": vo.take_file_name(cid, tid), "duration": duration, "onset": 0.05,
            "speech_end": speech_end, "text_hash": vo.text_hash(text) if text else "", "created": ""}


def rec_spec(*cues, engine="recorded"):
    s = vo.default_spec()
    s["engine"] = engine
    s["cues"] = list(cues)
    return s


# ---- spec v2 -------------------------------------------------------------------------------------------
class SpecV2(unittest.TestCase):
    def test_v1_file_reads_as_elevenlabs(self):
        v1 = {"version": 1, "voice_id": "v", "model_id": "eleven_v4",
              "cues": [{"id": "c1", "start": "00:00:01", "text": "Halo", "clip": None}]}
        s, warns = vo.sanitize_spec(v1)
        self.assertEqual(warns, [])
        self.assertEqual(s["version"], 2)
        self.assertEqual(s["engine"], "elevenlabs")
        self.assertEqual(s["recording"], vo.DEFAULT_RECORDING)
        self.assertEqual((s["cues"][0]["takes"], s["cues"][0]["take"]), ([], ""))

    def test_unknown_engine_warns(self):
        s, warns = vo.sanitize_spec({"engine": "robot"})
        self.assertEqual(s["engine"], "elevenlabs")
        self.assertTrue(warns)

    def test_recording_invalid_values_fall_back(self):
        s, _ = vo.sanitize_spec({"recording": {"clean": "magic", "gain_db": 99}})
        self.assertEqual(s["recording"], vo.DEFAULT_RECORDING)       # like every other number in the schema
        s, _ = vo.sanitize_spec({"recording": {"clean": "clean", "gain_db": 12}})
        self.assertEqual(s["recording"], {"clean": "clean", "gain_db": 12.0})

    def test_takes_sanitized(self):
        raw = {"engine": "recorded", "cues": [{"id": "c1", "start": "1", "take": "t9", "takes": [
            take("t1"), {"id": "t2", "file": "..\\evil.flac"}, take("t1"), {"id": "x", "file": "a.flac"},
            take("t3")]}]}
        s, _ = vo.sanitize_spec(raw)
        c = s["cues"][0]
        self.assertEqual([t["id"] for t in c["takes"]], ["t1", "t3"])
        self.assertEqual(c["take"], "")              # t9 does not exist
        raw["cues"][0]["take"] = "t3"
        self.assertEqual(vo.sanitize_spec(raw)[0]["cues"][0]["take"], "t3")

    def test_engine_or_recording_makes_it_non_default(self):
        for change in ({"engine": "recorded"}, {"recording": {"clean": "natural", "gain_db": 0.0}}):
            s = vo.default_spec()
            s.update(change)
            self.assertFalse(vo.is_default_spec(s), change)

    def test_round_trip_through_file_and_newer_refused(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            s = rec_spec(cue("c1", "00:00:01.000", "Halo", [take("t1", text="Halo")], "t1"))
            s["recording"] = {"clean": "natural", "gain_db": 6.0}
            sidecar.write_sidecar(video, s, vo.SCHEMA)
            back, warns = sidecar.read_sidecar(video, vo.SCHEMA)
            self.assertEqual(warns, [])
            self.assertEqual(back["engine"], "recorded")
            self.assertEqual(back["recording"], s["recording"])
            self.assertEqual(back["cues"][0]["takes"], s["cues"][0]["takes"])
            path = sidecar.sidecar_path(video, vo.SCHEMA)
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            data["version"] = 3
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            spec, warns = sidecar.read_sidecar(video, vo.SCHEMA)
            self.assertEqual(spec["cues"], [])
            self.assertTrue(warns)


# ---- engine-aware state / rows / mix ------------------------------------------------------------------------
class EngineAware(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.video = os.path.join(self.tmp.name, "lesson.mp4")
        os.makedirs(vo.rec_dir(self.video))

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, name, folder=None):
        with open(os.path.join(folder or vo.rec_dir(self.video), name), "wb") as f:
            f.write(b"x")

    def test_states(self):
        self.touch("c1-t1.flac")
        s = rec_spec(cue("c1", "1", "Halo", [take("t1", text="Halo")], "t1"),
                     cue("c2", "5", "Dua"),
                     cue("c3", "9", "Tiga", [take("t1", "c3")], "t1"))       # file missing
        self.assertEqual([vo.clip_state(c, s, self.video) for c in s["cues"]], ["ok", "none", "missing"])

    def test_text_edit_marks_script_changed_never_stale(self):
        self.touch("c1-t1.flac")
        c = cue("c1", "1", "Halo dunia", [take("t1", text="Halo")], "t1")
        s = rec_spec(c)
        self.assertEqual(vo.clip_state(c, s, self.video), "ok")
        self.assertTrue(vo.script_changed(c))
        row = vo.cue_row(s, 0, self.video, 60.0, 2.5)
        self.assertIn("recorded · script changed", row.status)
        self.assertFalse(row.pending)

    def test_rows_summary_and_no_generation(self):
        self.touch("c1-t1.flac")
        s = rec_spec(cue("c1", "1", "Halo", [take("t1", text="Halo")], "t1"), cue("c2", "5", "Dua kata"))
        rows = vo.cue_rows(s, self.video, 60.0, 2.5)
        self.assertEqual([r.status for r in rows], ["recorded", "not recorded"])
        self.assertIn("1 to record", vo.summary(s, self.video, 60.0, 2.5, rows))
        self.assertTrue(vo.generation_plan(s, self.video, list(vo.FALLBACK_MODELS)).empty)
        self.assertEqual(vo.pending_chars(s, self.video), (0, 0))

    def test_budget_uses_the_take(self):
        self.touch("c1-t1.flac")
        s = rec_spec(cue("c1", "1", "Halo", [take("t1", text="Halo", speech_end=3.25)], "t1"))
        self.assertEqual(vo.measured_seconds(s["cues"][0], s, self.video), 3.25)
        self.assertTrue(vo.cue_budget(s, 0, self.video, 60.0, 2.5).measured)

    def test_mix_plan_uses_takes_and_switching_engine_keeps_both(self):
        self.touch("c1-t1.flac")
        self.touch("c2-t2.flac")
        tts = {"hash": "", "file": "abc.mp3"}
        s = rec_spec(cue("c1", "1", "Halo", [take("t1", text="Halo")], "t1", clip=dict(tts)),
                     cue("c2", "5", "", [take("t2", "c2")], "t2"),      # no text: still used (Q2)
                     cue("c3", "9", "Tiga"))
        plan = vo.mix_plan(s, self.video, 60.0)
        self.assertEqual([os.path.basename(p.path) for p in plan.placements], ["c1-t1.flac", "c2-t2.flac"])
        self.assertEqual([os.path.dirname(p.path) for p in plan.placements], [vo.rec_dir(self.video)] * 2)
        self.assertEqual(plan.skipped, [(2, "not recorded")])
        s["engine"] = "elevenlabs"                                   # the TTS clip is still there, unused meanwhile
        self.assertEqual(vo.active_clip(s["cues"][0], s), tts)
        self.assertEqual(s["cues"][0]["takes"][0]["id"], "t1")

    def test_overlap_issue_uses_the_take(self):
        self.touch("c1-t1.flac")
        s = rec_spec(cue("c1", "00:00:01", "Halo", [take("t1", text="Halo", speech_end=5.0)], "t1"),
                     cue("c2", "00:00:04", "Dua"))
        issues = vo.validate(s, {"duration": 60.0}, self.video)
        self.assertEqual([i.kind for i in issues], ["cue_overlap"])

    def test_rate_key_and_speed(self):
        s = vo.default_spec()
        s["voice_id"], s["voice_settings"]["speed"] = "v", 1.1
        self.assertEqual(vo.rate_key(s), ("v", vo.DEFAULT_MODEL))
        self.assertEqual(vo.spec_speed(s), 1.1)
        s["engine"] = "recorded"
        self.assertEqual(vo.rate_key(s), vo.RECORDED_RATE_KEY)
        self.assertEqual(vo.spec_speed(s), 1.0)


class TakeHelpers(unittest.TestCase):
    def test_add_choose_delete(self):
        cues = [cue("c1", "1", "Halo"), cue("c2", "5")]
        self.assertEqual(vo.next_take_id(cues[0]), "t1")
        cues = vo.with_take(cues, "c1", take("t1"))
        cues = vo.with_take(cues, "c1", take(vo.next_take_id(cues[0])))
        self.assertEqual([t["id"] for t in cues[0]["takes"]], ["t1", "t2"])
        self.assertEqual(cues[0]["take"], "t2")
        cues = vo.choosing_take(cues, "c1", "t1")
        self.assertEqual(cues[0]["take"], "t1")
        self.assertEqual(vo.choosing_take(cues, "c1", "t7")[0]["take"], "t1")   # unknown: unchanged
        cues, gone = vo.without_take(cues, "c1", "t1")
        self.assertEqual((gone, cues[0]["take"]), ("c1-t1.flac", "t2"))
        cues, gone = vo.without_take(cues, "c1", "t2")
        self.assertEqual((gone, cues[0]["take"], cues[0]["takes"]), ("c1-t2.flac", "", []))
        self.assertEqual(vo.without_take(cues, "c1", "t2")[1], None)
        self.assertEqual(vo.next_take_id(vo.with_take(cues, "c1", take("t5"))[0]), "t6")

    def test_full_cue_refuses_new_take(self):
        c = cue("c1", "1", takes=[take(f"t{i + 1}") for i in range(vo.MAX_TAKES)])
        with self.assertRaises(ValueError):
            vo.with_take([c], "c1", take("t99"))

    def test_next_unrecorded_wraps(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            os.makedirs(vo.rec_dir(video))
            open(os.path.join(vo.rec_dir(video), "c2-t1.flac"), "wb").close()
            s = rec_spec(cue("c1", "1", "Satu"), cue("c2", "2", "Dua", [take("t1", "c2")], "t1"),
                         cue("c3", "3", ""), cue("c4", "4", "Empat"))
            self.assertEqual(vo.next_unrecorded(s, video, "c1"), "c4")
            self.assertEqual(vo.next_unrecorded(s, video, "c4"), "c1")
            self.assertEqual(vo.next_unrecorded(s, video), "c1")


# ---- speech finding --------------------------------------------------------------------------------------------
def _levels(*runs):
    out = []
    for seconds, db in runs:
        out += [db] * round(seconds / vr.LEVEL_WIN)
    return out


class FindSpeech(unittest.TestCase):
    def test_speech_between_clicks_and_room_tone(self):
        # 1 s countdown room tone with a key click, speech 1.0-2.0, short pause, 2.3-3.5, room, end click
        lv = _levels((0.4, -62), (0.04, -20), (0.56, -62), (1.0, -24), (0.3, -60), (1.2, -26), (0.8, -61),
                     (0.06, -18), (0.2, -62))
        t = vr.find_speech(lv)
        self.assertTrue(t.found)
        self.assertAlmostEqual(t.onset, 1.0, delta=0.021)
        self.assertAlmostEqual(t.end, 3.5, delta=0.021)
        self.assertAlmostEqual(t.noise_db, -62, delta=1.5)
        self.assertGreater(t.speech_db, -27)
        self.assertEqual(vr.level_advice(t), "")
        self.assertEqual(vr.trim_window(t), (0.95, 3.65))

    def test_no_speech(self):
        t = vr.find_speech(_levels((3.0, -60)))
        self.assertFalse(t.found)
        self.assertIn("No speech", vr.level_advice(t))
        self.assertFalse(vr.find_speech([-120.0] * 50).found)

    def test_quiet_and_noisy_advice(self):
        quiet = vr.find_speech(_levels((1.0, -70), (2.0, -40), (1.0, -70)))
        self.assertIn("Too quiet", vr.level_advice(quiet))
        noisy = vr.find_speech(_levels((1.0, -40), (2.0, -25), (1.0, -40)))
        self.assertIn("Noisy", vr.level_advice(noisy))


class Commands(unittest.TestCase):
    def test_dshow_and_record_command(self):
        cmd = vr.record_command(vr.dshow_input("Mikrofon (Realtek(R) Audio)"), "x.rec.mka")
        self.assertIn("audio=Mikrofon (Realtek(R) Audio)", cmd)
        self.assertEqual(cmd[-7:], ["-ac", "1", "-ar", "48000", "-c:a", "flac", "x.rec.mka"])

    def test_finish_command_trims_as_output_option(self):
        cmd = vr.finish_command("r.mka", "o.part", 0.95, 3.65, gain_db=6)
        self.assertIn("volume=6dB", cmd[cmd.index("-af") + 1])
        self.assertEqual(cmd[cmd.index("-ss") + 1], "0.950")
        self.assertLess(cmd.index("-i"), cmd.index("-ss"))
        self.assertEqual(cmd[-3:], ["-f", "flac", "o.part"])

    def test_leftovers(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            os.makedirs(vo.rec_dir(video))
            for n in ("c3-t2.rec.mka", "c1-t1.flac", "junk.rec.mka"):
                open(os.path.join(vo.rec_dir(video), n), "wb").close()
            self.assertEqual([(c, t) for c, t, _ in vr.leftovers(video)], [("c3", "t2")])
        self.assertEqual(vr.leftovers(os.path.join(d, "gone.mp4")), [])


# ---- REAL ffmpeg ---------------------------------------------------------------------------------------------
# A fake microphone: room noise + "speech" (a 220 Hz tone with a 3 Hz wobble) at 1.0-2.5 s and 3.0-4.0 s,
# delivered in real time (-re) so the recorder is stopped with 'q' while it runs.
MIC = ("aevalsrc=exprs='0.002*(random(0)*2-1)+0.3*sin(2*PI*220*t)*(0.6+0.4*sin(2*PI*3*t))"
       "*(between(t\\,1\\,2.5)+between(t\\,3\\,4))':s=48000:d=30")


def fake_mic():
    return ["-re", "-f", "lavfi", "-i", MIC]


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class RealRecording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.video = os.path.join(cls.tmp.name, "lesson_cut.mp4")
        r = _ff("-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30", "-f", "lavfi",
                "-i", "sine=frequency=1000:sample_rate=44100", "-t", "12", "-c:v", "libx264", "-preset",
                "ultrafast", "-c:a", "aac", cls.video)
        assert r.returncode == 0, r.stderr
        cls.logs = []
        rec = vr.TakeRecorder()
        cls.raw = vr.raw_path(cls.video, "c1", "t1")
        rec.start(fake_mic(), cls.raw, log=cls.logs.append)
        time.sleep(4.8)
        cls.running_before_stop = rec.running
        cls.elapsed = rec.elapsed()
        cls.got = rec.stop()
        cls.raw_dur = _dur(cls.raw)
        cls.take, cls.levels = vr.make_take(cls.raw, cls.video, "c1", "t1", "Halo semua", log=cls.logs.append)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_recorded_and_stopped_with_q(self):
        self.assertTrue(self.running_before_stop)
        self.assertEqual(self.got, self.raw)
        self.assertGreater(self.elapsed, 4.5)
        # lavfi -re delivers a little ahead of the wall clock at its start; a real mic cannot
        self.assertTrue(4.0 < self.raw_dur < 6.5, self.raw_dur)
        self.assertFalse(os.path.exists(self.raw + ".log"))

    def test_speech_found_and_trimmed(self):
        self.assertAlmostEqual(self.levels.onset, 1.0, delta=0.06)
        self.assertAlmostEqual(self.levels.end, 4.0, delta=0.06)
        path = vr.take_path(self.video, self.take["file"])
        self.assertTrue(os.path.isfile(path))
        self.assertFalse(os.path.exists(self.raw))               # raw removed once the take exists
        self.assertAlmostEqual(_dur(path), 3.0 + vr.LEAD + vr.TAIL, delta=0.08)
        self.assertAlmostEqual(self.take["onset"], vr.LEAD, delta=0.06)
        self.assertAlmostEqual(self.take["speech_end"], 3.0 + vr.LEAD, delta=0.08)
        self.assertEqual(self.take["text_hash"], vo.text_hash("Halo semua"))

    def test_take_renders_onto_the_video(self):
        s = rec_spec(cue("c1", "00:00:05.000", "Halo semua"))
        s["cues"] = vo.with_take(s["cues"], "c1", self.take)
        out = os.path.join(self.tmp.name, "lesson_cut_vo.mp4")
        self.assertTrue(vo.render(self.video, s, 12.0, out, log=lambda *_: None))
        self.assertAlmostEqual(_dur(out), 12.0, delta=0.06)
        r = _ff("-i", out, "-vn", "-af", "silencedetect=noise=-50dB:d=0.3", "-f", "null", "-")
        ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
        self.assertTrue(any(abs(e - (5.0 + vr.LEAD)) < 0.06 for e in ends), ends)

    def test_clean_falls_back_when_no_speech_is_heard(self):
        # a tone is not speech to RNNoise: the take is still made, uncleaned, and the log says why
        raw = vr.raw_path(self.video, "c2", "t1")
        r = _ff("-y", "-f", "lavfi", "-i", MIC.replace("d=30", "d=5"), "-ac", "1", "-c:a", "flac", raw)
        self.assertEqual(r.returncode, 0, r.stderr)
        logs = []
        t, _ = vr.make_take(raw, self.video, "c2", "t1", "x", {"clean": "natural", "gain_db": 0}, log=logs.append)
        self.assertTrue(os.path.isfile(vr.take_path(self.video, t["file"])))
        self.assertTrue(any("Clean skipped" in m for m in logs), logs)


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class RealFailure(unittest.TestCase):
    def test_bad_input_reports_ffmpeg_message(self):
        with tempfile.TemporaryDirectory() as d:
            rec = vr.TakeRecorder()
            raw = os.path.join(d, "rec", "c1-t1.rec.mka")
            rec.start(["-f", "lavfi", "-i", "nosuchsource=x"], raw, log=lambda *_: None)
            for _ in range(50):
                if rec.failure():
                    break
                time.sleep(0.1)
            self.assertTrue(rec.failure())
            with self.assertRaises(vr.RecordError) as cm:
                rec.stop()
            self.assertIn("recording failed", str(cm.exception))

    def test_silent_take_is_refused_and_raw_kept(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            raw = vr.raw_path(video, "c1", "t1")
            os.makedirs(os.path.dirname(raw))
            r = _ff("-y", "-f", "lavfi", "-i", "anoisesrc=a=0.002:d=2:r=48000", "-ac", "1", "-c:a", "flac", raw)
            self.assertEqual(r.returncode, 0, r.stderr)
            with self.assertRaises(vr.RecordError):
                vr.make_take(raw, video, "c1", "t1", "x", log=lambda *_: None)
            self.assertTrue(os.path.isfile(raw))


if __name__ == "__main__":
    unittest.main()
