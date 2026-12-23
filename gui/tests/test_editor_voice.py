"""vfast Editor's voice without a window: room of a cue and its fixes, recording (REAL ffmpeg, a lavfi "microphone"), recovery,
the ElevenLabs key (fake registry, fake transport: no network, no credits).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_voice"""
import base64
import json
import os
import queue
import subprocess
import sys
import tempfile
import time
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import editspec as es, settings, vo_record as vr, voiceover as vo  # noqa: E402
from core.sequence import Media  # noqa: E402
from core.paths import ffmpeg_path  # noqa: E402
from editor import eleven as el, key_store, model as em, recording as rc  # noqa: E402
from tests.test_editor_window import FakeRegistry, no_network  # noqa: E402
from tests.test_vo_record import MIC  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
GOOD, WRONG, LIMITED = "sk_good_key_1234", "sk_wrong_key_0000", "sk_limited_key_5678"


def tone(seconds: float, path: str = "", rate: int = 44100) -> bytes:
    """An mp3 / flac of a 300 Hz tone."""
    out = path or "-"
    r = subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}:sample_rate={rate}",
                        "-ac", "1", *([] if path else ["-f", "mp3"]), out], capture_output=True, creationflags=NOWIN, check=True)
    return r.stdout


class FakeEleven:
    """api.elevenlabs.io as the editor sees it. Counts what would have cost credits."""

    def __init__(self, seconds=2.0):
        self.calls, self.sent, self.used, self.offline, self.audio, self.answer = [], [], 10, False, tone(seconds), None

    def __call__(self, method, url, headers, body, timeout):
        path = url.split("api.elevenlabs.io")[1].split("?")[0]
        self.calls.append((method, path))
        key = headers["xi-api-key"]

        def says(status, data):
            return status, {"request-id": "r1", "character-cost": "7"}, json.dumps(data).encode()
        if self.offline:
            raise vo.VoiceoverError("Cannot reach ElevenLabs: no route")
        if key == WRONG:
            return says(400, {"detail": {"status": "invalid_api_key", "message": "API key is invalid."}})
        if method == "GET" and key == LIMITED:
            return says(401, {"detail": {"status": "missing_permissions", "message": "missing the permission voices_read"}})
        if self.answer:
            return says(*self.answer)
        if path == "/v1/user/subscription":
            return says(200, {"character_count": self.used, "character_limit": 100})
        if path == "/v2/voices":
            return says(200, {"voices": [{"voice_id": "JBFqnCBsd6RMkjVDRZzb", "name": "George", "category": "premade"},
                                         {"voice_id": "XXXXXXXXXXXXXXXXXXXX", "name": "George", "category": "premade"}], "has_more": False})
        if path == "/v1/models":
            return says(200, [{"model_id": "eleven_multilingual_v2", "name": "Multilingual v2", "maximum_text_length_per_request": 40}])
        self.sent.append(json.loads(body)["text"])
        return says(200, {"audio_base64": base64.b64encode(self.audio).decode()})


class VoiceBase(unittest.TestCase):
    TOTAL = 60.0

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.video = os.path.join(self.dir, "v.mp4")
        open(self.video, "w").close()
        self.registry = FakeRegistry()
        for p in (mock.patch.dict(os.environ, {"VFAST_SETTINGS": os.path.join(self.dir, "settings.json")}),
                  mock.patch("editor.key_store.registry", self.registry), mock.patch("core.voiceover.urllib_transport", no_network)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop(vo.ENV_KEY, None)
        self.m = em.EditModel(lambda ms, fn: None, lambda job: None)
        self.m.open({"m1": Media(self.video, self.TOTAL, 640, 360, Fraction(30), "h264", True)})
        self.calls, self.jobs, self.changes = queue.Queue(), {}, 0

    # a small event loop: post(), after() and cancel()
    def after(self, ms, fn):
        job = object()
        self.jobs[job] = (time.monotonic() + ms / 1000, fn)
        return job

    def cancel(self, job):
        self.jobs.pop(job, None)

    def changed(self):
        self.changes += 1

    def until(self, what, seconds=20.0):
        end = time.monotonic() + seconds
        while not what():
            self.assertLess(time.monotonic(), end, "waited in vain")
            while not self.calls.empty():
                self.calls.get()()
            for job, (at, fn) in list(self.jobs.items()):
                if at <= time.monotonic() and self.jobs.pop(job, None):
                    fn()
            time.sleep(0.005)

    def cut_out(self, a, b):
        """Split at both ends, delete what is between."""
        self.m.split(a)
        self.m.split(b)
        self.m.delete("clips", self.m.selected[1])

    def cue(self, start, text="", **fields):
        cid = self.m.add("voice", start)
        self.m.update_row("voice", cid, text=text, **fields)
        return cid

    def take(self, cid, seconds, tid="t1"):
        os.makedirs(vo.rec_dir(self.m.home), exist_ok=True)
        name = vo.take_file_name(cid, tid)
        open(vr.take_path(self.m.home, name), "wb").close()
        self.assertTrue(self.m.add_take(cid, {"id": tid, "file": name, "duration": seconds, "onset": 0.0, "speech_end": seconds,
                                              "text_hash": "", "created": ""}))


class Room(VoiceBase):
    def test_room_is_counted_in_the_finished_video(self):
        a, b = self.cue(10, "satu dua tiga empat lima"), self.cue(40)
        self.assertAlmostEqual(self.m.cue_budget(a).slot, 29.7, delta=0.02)
        self.cut_out(12, 18)
        self.m.split(14)                                                    # the file's 20
        self.m.split(26)
        self.m.set_speed(self.m.selected[1], 3)                             # 12 s last 4 s
        self.assertAlmostEqual(self.m.span("voice", b)[0], 40 - 6 - 8, delta=0.05)
        self.assertAlmostEqual(self.m.cue_budget(a).slot, 30 - 6 - 8 - 0.3, delta=0.05)
        self.assertEqual((self.m.next_cue(a), self.m.next_cue(b)), (b, None))
        self.assertAlmostEqual(self.m.cue_budget(b).slot, 20, delta=0.05)
        self.assertAlmostEqual(self.m.cue_budget(a).seconds, 2.0, delta=0.01)          # 5 words at 2.5 / s
        self.assertEqual(self.m.silent_cues(), ["Cue 1", "Cue 2"])

    def test_text_that_is_too_long_moves_the_next_cue(self):
        a, b = self.cue(10, "kata " * 20), self.cue(14)
        w, = self.m.warnings_for("voice", a)
        self.assertEqual((w.kind, self.m.fix_label(w)), ("cue_text", "Move Cue 2 later"))
        self.assertEqual(self.m.warnings, [])                               # an estimate marks nothing on the timeline
        self.m.fix(w)
        self.assertAlmostEqual(self.m.span("voice", b)[0], 18.3, delta=0.01)
        self.assertEqual(self.m.warnings_for("voice", a), [])

    def test_overlap_is_solved_over_a_cut(self):
        a, b, c = self.cue(12), self.cue(14), self.cue(50)
        self.cut_out(15, 25)
        self.take(a, 6.0)
        self.take(b, 1.0)
        w, = self.m.warnings
        self.assertEqual((w.kind, w.id, self.m.fix_label(w)), ("cue_overlap", a, "Move Cue 2 after it"))
        self.m.fix(w)
        self.assertAlmostEqual(self.m.span("voice", b)[0], 12 + 6 + 0.3, delta=0.04)
        self.assertAlmostEqual(self.m.span("voice", c)[0], 40, delta=0.04)
        self.assertEqual(self.m.warnings, [])

    def test_past_the_end_starts_earlier_unless_someone_speaks(self):
        a = self.cue(57)
        self.take(a, 5.0)
        w, = self.m.warnings
        self.assertEqual((w.kind, w.fix), ("cue_long", "Start it earlier"))
        self.m.fix(w)
        self.assertAlmostEqual(self.m.span("voice", a)[0], 55, delta=0.01)
        self.assertEqual(self.m.warnings, [])
        self.m.set_span("voice", a, 57)
        b = self.cue(52)
        self.take(b, 4.5)
        w, = self.m.warnings
        self.assertEqual((w.id, w.fix), (a, ""))

    def test_a_take_whose_file_is_gone_and_a_cue_whose_clip_is_gone(self):
        a = self.cue(10)
        self.take(a, 2.0)
        os.remove(vr.take_path(self.m.home, "c1-t1.flac"))
        self.m.refresh()
        w, = self.m.warnings
        self.assertEqual((w.kind, w.fix), ("audio_missing", "Remove the take"))
        self.m.fix(w)
        self.assertEqual((self.m.row("voice", a)["takes"], self.m.warnings), ([], []))
        self.m.set_span("voice", a, 55)
        self.m.split(50)
        said = self.m.delete("clips", "v2")
        self.assertIn("1 cue lost its place", said)
        w, = self.m.warnings
        self.assertEqual((w.kind, self.m.fix_label(w)), ("cue_lost", "Move to playhead"))
        self.assertEqual(self.m.silent_cues(), [])                          # nothing is generated for a cue nobody hears
        self.m.fix(w, 20)
        self.assertEqual((self.m.span("voice", a)[0], self.m.warnings), (20, []))

    def test_takes_are_chosen_dropped_and_come_back(self):
        a = self.cue(10)
        self.take(a, 2.0)
        self.take(a, 3.0, "t2")
        self.assertEqual(self.m.row("voice", a)["take"], "t2")
        self.m.choose_take(a, "t1")
        self.m.drop_take(a, "t1")
        self.assertEqual([t["id"] for t in self.m.row("voice", a)["takes"]], ["t2"])
        self.assertTrue(os.path.isfile(vr.take_path(self.m.home, "c1-t1.flac")))       # the file stays
        self.m.undo()
        self.assertEqual((len(self.m.row("voice", a)["takes"]), self.m.row("voice", a)["take"]), (2, "t1"))


class Picture:
    def __init__(self):
        self.did = []

    def hush(self, t):
        self.did.append(("hush", t))

    def roll(self):
        self.did.append("roll")

    def stop(self):
        self.did.append("stop")


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class Recording(VoiceBase):
    def setUp(self):
        super().setUp()
        self.source = ["-re", "-f", "lavfi", "-i", MIC]                    # speaks from 1.0 to 4.0 s
        p = mock.patch("core.vo_record.dshow_input", lambda mic: self.source)
        p.start()
        self.addCleanup(p.stop)
        self.pic = Picture()
        self.rec = rc.Recording(self.m, self.calls.put, self.after, self.cancel, self.pic, self.changed)
        self.addCleanup(self.rec.settle)
        self.a = self.cue(10, "halo semua selamat datang di sini")

    def files(self):
        folder = vo.rec_dir(self.m.home)
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def test_countdown_take_and_a_second_one(self):
        self.assertEqual(self.rec.start(self.a, "USB", 10.0), "")
        self.assertEqual((self.rec.state, self.rec.count, self.rec.seconds), ("count", 3, 0))
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "v.edit.json")))        # the cue is saved before its recording
        self.until(lambda: self.rec.state == "rec")
        self.until(lambda: self.rec.seconds > 2.9)
        self.rec.stop()
        self.assertEqual(self.rec.state, "finish")
        self.until(lambda: not self.rec.busy)
        t, = self.m.row("voice", self.a)["takes"]
        self.assertAlmostEqual(t["duration"], 3.2, delta=0.1)                         # 3.0 s of speech + 0.05 + 0.15
        self.assertAlmostEqual(vo.audio_duration(vr.take_path(self.m.home, t["file"])), 3.2, delta=0.1)
        self.assertEqual((self.m.row("voice", self.a)["take"], self.files()), ("t1", ["c1-t1.flac"]))
        self.assertEqual(self.pic.did, [("hush", 10.0), "roll", "stop"])
        self.assertAlmostEqual(self.m.cue_budget(self.a).seconds, 3.05, delta=0.1)
        self.assertNotEqual(self.m.rate, vo.DEFAULT_RATE)                             # learned how fast the user speaks
        self.m.drop_take(self.a, "t1")
        self.rec.start(self.a, "USB", 10.0)
        self.until(lambda: self.rec.state == "rec" and self.rec.seconds > 0.6)
        self.rec.settle()                                                             # leaving: finished at once
        self.assertFalse(self.rec.busy)
        self.assertEqual([t["id"] for t in self.m.row("voice", self.a)["takes"]], ["t2"])      # t1's file was not written over
        self.assertEqual(self.files(), ["c1-t1.flac", "c1-t2.flac"])

    def test_cancel_in_the_countdown_leaves_nothing(self):
        self.rec.start(self.a, "USB", 10.0)
        self.until(lambda: self.rec.count == 2)
        self.rec.stop()
        self.assertEqual((self.rec.state, self.files(), self.m.row("voice", self.a)["takes"]), ("idle", [], []))

    def test_microphone_that_does_not_work_and_refusals(self):
        self.source = ["-f", "lavfi", "-i", "nosuchsource=x"]
        self.assertEqual(self.rec.start(self.a, "", 0), "Choose a microphone first.")
        self.assertEqual(self.rec.start(self.a, "USB", 0), "")
        self.until(lambda: not self.rec.busy)
        self.assertIn("cannot be used", self.rec.notes[self.a])
        self.assertEqual(self.files(), [])
        self.m.writable = False
        self.assertIn("read-only", self.rec.start(self.a, "USB", 0))

    def test_microphone_pulled_out_keeps_what_was_said(self):
        self.source = ["-re", "-f", "lavfi", "-i", MIC.replace("d=30", "d=3")]
        self.rec.start(self.a, "USB", 10.0)
        self.until(lambda: self.m.row("voice", self.a)["takes"])
        self.assertIn("stopped by itself", self.rec.notes[self.a])
        self.assertAlmostEqual(self.m.row("voice", self.a)["takes"][0]["speech_end"], 1.55, delta=0.1)

    def test_nobody_speaks(self):
        self.source = ["-re", "-f", "lavfi", "-i", "anoisesrc=a=0.002:r=48000"]
        self.rec.start(self.a, "USB", 10.0)
        self.until(lambda: self.rec.state == "rec" and self.rec.seconds > 0.5)
        self.rec.stop()
        self.until(lambda: not self.rec.busy)
        self.assertIn("Nobody was heard", self.rec.notes[self.a])
        self.assertEqual((self.files(), self.m.warnings), (["c1-t1.rec.mka.dropped"], []))

    def test_recording_of_a_cue_that_was_undone(self):
        self.rec.start(self.a, "USB", 10.0)
        self.until(lambda: self.rec.state == "rec" and self.rec.seconds > 0.6)
        while self.m.undo():
            pass
        self.rec.stop()
        self.until(lambda: not self.rec.busy)
        self.assertEqual(self.m.rows("voice"), [])
        self.assertEqual(self.files(), ["c1-t1.flac"])

    def test_the_program_dies_while_recording(self):
        """Another process records and is killed: its ffmpeg ends too, and the recording comes back as a take."""
        self.m.save_now()
        raw = vr.raw_path(self.m.home, self.a, "t1")
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from core import vo_record as vr; r = vr.TakeRecorder(popen=vr.tied_popen);"
                "r.start(sys.argv[3:], sys.argv[2], log=lambda t: None); print(r._proc.pid, flush=True); time.sleep(60)")
        p = subprocess.Popen([sys.executable, "-c", code, os.path.join(os.path.dirname(__file__), ".."), raw, *self.source],
                             stdout=subprocess.PIPE, creationflags=NOWIN)
        ffmpeg = int(p.stdout.readline())
        time.sleep(3.5)
        p.kill()
        p.wait()
        p.stdout.close()

        def recording():
            out = subprocess.run(["tasklist", "/fi", f"PID eq {ffmpeg}"], capture_output=True, text=True, creationflags=NOWIN).stdout
            return "ffmpeg" in out
        self.until(lambda: not recording(), 5)                               # it does not go on listening
        self.m.open({"m1": self.m.source})
        w, = self.m.warnings
        self.assertEqual((w.kind, w.id, self.m.fix_label(w)), ("leftover", self.a, "Recover"))
        self.rec.recover(self.a)
        self.until(lambda: not self.rec.busy)
        self.assertEqual((self.m.warnings, self.files()), ([], ["c1-t1.flac"]))
        self.assertGreater(self.m.row("voice", self.a)["takes"][0]["speech_end"], 1.4)

    def test_discard_and_an_empty_leftover(self):
        os.makedirs(vo.rec_dir(self.m.home))
        open(vr.raw_path(self.m.home, self.a, "t1"), "wb").close()
        self.rec._look_again()
        self.rec.recover(self.a)
        self.until(lambda: not self.rec.busy)
        self.assertIn("could not be finished", self.rec.notes[self.a])
        self.assertEqual([w.kind for w in self.m.warnings], ["leftover"])
        self.rec.discard(self.a)
        self.assertEqual((self.m.warnings, self.files()), ([], ["c1-t1.rec.mka.dropped"]))


class Microphones(VoiceBase):
    def test_choice(self):
        names = ["A", "B"]
        with mock.patch("editor.recording.list_microphones", lambda: names):
            mics = rc.Mics(self.calls.put, self.changed)
            mics.want()
            self.until(lambda: mics.names is not None)
            self.assertEqual(mics.ready, "A")
            settings.set("voiceover_mic", "B")                               # chosen in the Voiceover panel
            self.assertEqual(mics.ready, "B")
            mics.choose("A")
            self.assertEqual((mics.ready, settings.get("voiceover_mic")), ("A", "B"))
            names = ["B"]
            mics.want(again=True)
            self.until(lambda: not mics.looking)
        self.assertEqual((mics.wanted, mics.ready), ("A", ""))


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class ElevenLabs(VoiceBase):
    def setUp(self):
        super().setUp()
        self.api = FakeEleven()
        p = mock.patch("core.voiceover.urllib_transport", self.api)
        p.start()
        self.addCleanup(p.stop)
        self.asked = []
        self.e = self.new()

    def new(self, yes=True):
        return el.Eleven(self.m, self.calls.put, self.changed, lambda text: self.asked.append(text) or yes)

    def idle(self):
        self.until(lambda: not self.e.busy)

    def save(self, key):
        self.assertEqual(self.e.save(key), "")
        self.idle()

    def test_save_checks_first(self):
        self.assertIn("not an ElevenLabs key", self.e.save("two words are joined, but é is no key"))
        self.save(f" {GOOD}\n")
        self.assertEqual((self.registry.key, os.environ[vo.ENV_KEY], self.e.key), (GOOD, GOOD, GOOD))
        self.assertEqual((self.e.note.good, self.e.note.text), (True, "The key works."))
        self.assertEqual(list(self.e.labels()), ["George · premade", "George · premade · XXXXX"])
        self.save(WRONG)                                                     # a wrong one never replaces it
        self.assertFalse(self.e.note.good)
        self.assertEqual((self.registry.key, self.e.key), (GOOD, GOOD))
        self.e.remove()
        self.assertEqual((self.registry.key, os.environ.get(vo.ENV_KEY), self.e.key, self.e.voices), (None, None, None, []))
        with open(os.environ["VFAST_SETTINGS"], encoding="utf-8") as f:
            self.assertNotIn(GOOD, f.read())
        self.assertEqual({m for m, _ in self.api.calls}, {"GET"})            # nothing that costs credits

    def test_check_tells_problems_apart(self):
        def said(key):
            return el.check(key).note
        self.assertIn("does not accept", said(WRONG).text)
        self.assertTrue(said(LIMITED).good)
        self.assertIn("may not read", said(LIMITED).text)
        self.api.used = 100
        self.assertIn("used up", said(GOOD).text)
        self.api.offline = True
        self.assertIn("cannot be reached", said(GOOD).text)
        self.save(GOOD)                                                      # offline: kept, with the reason
        self.assertEqual((self.registry.key, self.e.note.good), (GOOD, False))

    def test_voices_are_read_once_and_a_limited_key_is_no_error(self):
        self.registry.key = LIMITED
        self.e = self.new()
        self.e.want_voices()
        self.idle()
        self.e.want_voices()
        self.assertEqual((self.e.unlisted, self.e.note, len(self.api.calls)), (True, None, 1))

    def test_generate(self):
        a = self.cue(10)
        self.m.set_voice(engine="elevenlabs")

        def problem():
            self.e.generate(a)
            self.idle()
            return self.e.problems.get(a, "")
        self.assertIn("Write the text", problem())
        self.m.update_row("voice", a, text="halo semua apa kabar")
        self.assertIn("Choose a voice", problem())
        self.m.set_voice(voice_id="JBFqnCBsd6RMkjVDRZzb")
        self.assertIn("Add your ElevenLabs key", problem())
        self.save(GOOD)
        self.assertEqual(problem(), "")
        self.assertEqual((self.m.cue_state(a), self.api.sent), ("ok", ["halo semua apa kabar"]))
        self.assertAlmostEqual(self.m.cue_budget(a).seconds, 2.0, delta=0.1)
        self.e.generate(a)                                                   # up to date: not sent again
        self.assertEqual((self.e.busy, len(self.api.sent)), ("", 1))
        self.m.update_row("voice", a, text="lain")
        w, = self.m.warnings
        self.assertEqual((w.kind, w.fix), ("audio_stale", "Generate again"))
        self.m.undo()
        self.assertEqual(self.m.warnings, [])
        self.m.undo()                                                        # without its clip: found again, free
        self.assertEqual(self.m.cue_state(a), "none")
        self.assertEqual(problem(), "")
        self.assertEqual((self.m.cue_state(a), len(self.api.sent)), ("ok", 1))
        self.m.update_row("voice", a, text="x" * 41)
        self.assertIn("too long: 41 of 40", problem())
        self.api.answer = (401, {"detail": {"status": "quota_exceeded", "message": "You have 3 credits"}})
        self.m.update_row("voice", a, text="baru")
        self.assertIn("used up", problem())
        self.assertEqual(self.m.cue_state(a), "stale")
        self.api.answer = None

    def test_a_long_text_is_asked_first(self):
        self.registry.key = GOOD
        self.e = self.new(yes=False)
        a = self.cue(10, "kata " * 120)
        self.m.set_voice(engine="elevenlabs", voice_id="JBFqnCBsd6RMkjVDRZzb")
        self.e.generate(a)
        self.assertIn("599 characters", self.asked[0])
        self.assertEqual((self.e.busy, self.api.sent), ("", []))


class KeyStore(unittest.TestCase):
    def test_the_registry_calls(self):
        """Against a fake winreg: the user's own environment is not touched."""
        reg = mock.MagicMock()
        with mock.patch.dict(sys.modules, {"winreg": reg}):
            key_store.Registry().write("sk_x")
            self.assertEqual(reg.OpenKey.call_args[0][:2], (reg.HKEY_CURRENT_USER, "Environment"))
            self.assertEqual(reg.SetValueEx.call_args[0][1:], (vo.ENV_KEY, 0, reg.REG_SZ, "sk_x"))
            key_store.Registry().delete()
            self.assertEqual(reg.DeleteValue.call_args[0][1], vo.ENV_KEY)
            reg.DeleteValue.side_effect = FileNotFoundError
            key_store.Registry().delete()
        self.assertEqual(key_store.masked("sk_abcdef9876"), "••••••••9876")


if __name__ == "__main__":
    unittest.main()
