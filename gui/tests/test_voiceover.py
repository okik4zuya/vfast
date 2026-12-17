"""Voiceover core: spec, slot, budget, calibration, hash, ElevenLabs client (fake HTTP), cache, mixer + a REAL
ffmpeg render. No network, no tkinter.  Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest discover -s tests -t ."""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import sidecar, voiceover as vo  # noqa: E402
from core.paths import ffmpeg_path, ffprobe_path  # noqa: E402
from tests.test_spec import FakeClock, fp  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class Store:
    """Stands in for core.settings (get/set)."""

    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = json.loads(json.dumps(value))


def cue(cid, start, text="", end="", clip=None):
    c = vo.new_cue(cid, start, text)
    c["end"], c["clip"] = end, clip
    return c


def spec_with(*cues, **kw):
    s = vo.default_spec()
    s["voice_id"] = "voice1"
    s["cues"] = list(cues)
    s.update(kw)
    return s


# ---- spec -------------------------------------------------------------------------------------------
class Spec(unittest.TestCase):
    def test_default_is_default_and_round_trips(self):
        s = vo.default_spec()
        self.assertTrue(vo.is_default_spec(s))
        clean, warns = vo.sanitize_spec(json.loads(json.dumps(s)))
        self.assertEqual(clean, s)
        self.assertEqual(warns, [])

    def test_any_choice_makes_it_non_default(self):
        for change in ({"voice_id": "x"}, {"model_id": "eleven_v4"}, {"breath": 0.5},
                       {"cues": [vo.new_cue("c1", "00:00:01")]}):
            s = vo.default_spec()
            s.update(change)
            self.assertFalse(vo.is_default_spec(s), change)

    def test_sanitize_bad_values(self):
        raw = {"voice_id": 5, "model_id": "", "output_format": "pcm_44100", "breath": "abc",
               "voice_settings": {"speed": 3, "stability": 0.2, "use_speaker_boost": "yes"},
               "cues": [{"id": "c1", "start": "1", "text": "a", "anchor": "weird", "origin": "x",
                         "clip": {"hash": "h", "file": "..\\evil.mp3"}}, "junk"]}
        s, warns = vo.sanitize_spec(raw)
        self.assertEqual(s["model_id"], vo.DEFAULT_MODEL)
        self.assertEqual(s["output_format"], vo.DEFAULT_FORMAT)
        self.assertEqual(s["breath"], vo.DEFAULT_BREATH)
        self.assertEqual(s["voice_settings"]["speed"], 1.0)       # outside 0.7-1.2
        self.assertEqual(s["voice_settings"]["stability"], 0.2)
        self.assertTrue(s["voice_settings"]["use_speaker_boost"])
        self.assertEqual(len(s["cues"]), 1)
        c = s["cues"][0]
        self.assertEqual((c["anchor"], c["origin"], c["edited"], c["clip"]), ("start", "manual", True, None))
        self.assertTrue(any("pcm_44100" in w for w in warns))
        self.assertTrue(any("cue #2" in w for w in warns))

    def test_ids_made_unique_and_cues_sorted(self):
        s, _ = vo.sanitize_spec({"cues": [{"id": "c1", "start": "00:00:20"}, {"id": "c1", "start": "5"},
                                          {"start": ""}, {"id": "c9", "start": "00:00:01.5"}]})
        self.assertEqual([c["start"] for c in s["cues"]], ["00:00:01.5", "5", "00:00:20", ""])
        ids = [c["id"] for c in s["cues"]]
        self.assertEqual(len(set(ids)), 4)
        self.assertEqual(vo.next_cue_id(s["cues"]), "c12")

    def test_suggested_unedited_kept(self):
        s, _ = vo.sanitize_spec({"cues": [{"id": "c1", "start": "1", "origin": "suggested", "edited": False}]})
        self.assertEqual((s["cues"][0]["origin"], s["cues"][0]["edited"]), ("suggested", False))

    def test_file_round_trip_and_newer_version_refused(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            open(video, "wb").close()
            clip = {"hash": "h", "file": "h.mp3", "duration": 2.5, "speech_end": 2.3, "request_id": "r1",
                    "model_id": "eleven_v4", "chars": 12}
            s = spec_with(cue("c1", "00:00:01", "Halo semua.", clip=clip), model_id="eleven_v4")
            sidecar.write_sidecar(video, s, vo.SCHEMA)
            back, warns = sidecar.read_sidecar(video, vo.SCHEMA)
            self.assertEqual(warns, [])
            self.assertEqual(back["cues"][0]["clip"], clip)
            self.assertEqual(back["model_id"], "eleven_v4")
            with open(sidecar.sidecar_path(video, vo.SCHEMA), "w", encoding="utf-8") as f:
                json.dump({"version": vo.VO_VERSION + 1}, f)
            spec, warns = sidecar.read_sidecar(video, vo.SCHEMA)
            self.assertTrue(vo.is_default_spec(spec))
            self.assertTrue(os.path.exists(sidecar.sidecar_path(video, vo.SCHEMA) + ".bak"))

    def test_session_update_sorts_and_saves(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            open(video, "wb").close()
            clock = FakeClock()
            ses = vo.VoiceoverSession(clock.schedule, clock.cancel)
            ses.switch_video(video)
            ses.update(cues=[cue("c1", "00:00:09", "b"), cue("c2", "00:00:02", "a")])
            self.assertEqual([c["id"] for c in ses.spec["cues"]], ["c2", "c1"])
            clock.fire_all()
            self.assertTrue(os.path.exists(os.path.join(d, "v.voiceover.json")))

    def test_validate(self):
        s = spec_with(cue("c1", "00:00:01", "a"), cue("c2", "xx", "b"), cue("c3", "00:00:30", "c"),
                      cue("c4", "00:00:05", "d", end="00:00:04"))
        kinds = sorted(i.kind for i in vo.validate(s, fp(duration=20.0)))
        self.assertEqual(kinds, ["bad_range", "bad_time", "cue_out_of_range"])


# ---- slot + budget ----------------------------------------------------------------------------------------
class SlotBudget(unittest.TestCase):
    def test_slot_runs_to_next_cue_minus_breath(self):
        cues = [cue("c1", "00:00:02"), cue("c2", "00:00:10"), cue("c3", "bad")]
        self.assertEqual(vo.cue_slot(cues, 0, 60, 0.3), (2.0, 9.7))
        self.assertEqual(vo.cue_slot(cues, 1, 60, 0.3), (10.0, 60.0))   # bad start ahead is ignored
        self.assertIsNone(vo.cue_slot(cues, 2, 60, 0.3))

    def test_explicit_end_and_clipping(self):
        cues = [cue("c1", "00:00:02", end="00:00:05"), cue("c2", "00:00:58")]
        self.assertEqual(vo.cue_slot(cues, 0, 60), (2.0, 5.0))
        self.assertEqual(vo.cue_slot([cue("c1", "00:00:59")], 0, 60), (59.0, 60.0))
        self.assertEqual(vo.cue_slot([cue("c1", "00:00:05"), cue("c2", "00:00:05.1")], 0, 60, 0.3), (5.0, 5.0))

    def test_words_and_pauses(self):
        self.assertEqual(vo.count_words("Klik tombol Run-nya, lalu tunggu."), 5)
        self.assertAlmostEqual(vo.pause_seconds("Satu, dua. Tiga!"), vo.PAUSE_COMMA + vo.PAUSE_SENTENCE)
        self.assertEqual(vo.estimate_duration("", 2.5), 0.0)
        self.assertAlmostEqual(vo.estimate_duration("satu dua tiga empat lima", 2.5), 2.0)
        self.assertAlmostEqual(vo.estimate_duration("satu dua tiga empat lima", 2.5, speed=1.25), 1.6)

    def test_budget_status(self):
        ten = " ".join(["kata"] * 10)                   # 4.0 s at 2.5 w/s
        self.assertEqual(vo.text_budget(ten, 5.0).status, "ok")
        self.assertEqual(vo.text_budget(ten, 4.2).status, "tight")
        b = vo.text_budget(ten, 3.0)
        self.assertEqual((b.status, b.allowed_words, b.over_words), ("over", 7, 3))
        self.assertEqual(vo.text_budget(ten, None).status, "no_slot")
        self.assertEqual(vo.text_budget("", 3.0).status, "empty")

    def test_measured_replaces_estimate(self):
        b = vo.text_budget("satu dua tiga", 5.0, measured=4.8)
        self.assertTrue(b.measured)
        self.assertEqual((b.seconds, b.status), (4.8, "tight"))


class Calibration(unittest.TestCase):
    def test_default_then_running_average(self):
        store = Store()
        self.assertEqual(vo.get_rate("v", "m", store), vo.DEFAULT_RATE)
        text = " ".join(["kata"] * 12)
        r1 = vo.update_rate("v", "m", text, 4.0, store=store)       # 3.0 w/s
        self.assertAlmostEqual(r1, 3.0)
        r2 = vo.update_rate("v", "m", text, 6.0, store=store)       # 2.0 w/s -> mean 2.5
        self.assertAlmostEqual(r2, 2.5)
        self.assertAlmostEqual(vo.get_rate("v", "m", store), 2.5)
        self.assertEqual(vo.get_rate("v", "other-model", store), vo.DEFAULT_RATE)   # per voice|model

    def test_short_or_absurd_clips_ignored(self):
        store = Store()
        self.assertEqual(vo.update_rate("v", "m", "dua kata", 1.0, store=store), vo.DEFAULT_RATE)
        self.assertEqual(vo.update_rate("v", "m", " ".join(["k"] * 50), 1.0, store=store), vo.DEFAULT_RATE)
        self.assertEqual(store.data, {})


# ---- hash / state / context ------------------------------------------------------------------------------------
class HashState(unittest.TestCase):
    def test_hash_inputs(self):
        s = spec_with()
        h = vo.cue_hash("Halo.", s)
        self.assertEqual(h, vo.cue_hash("  Halo.  ", s))
        for change in ({"voice_id": "v2"}, {"model_id": "eleven_v4"}, {"output_format": "mp3_44100_64"},
                       {"voice_settings": dict(vo.DEFAULT_VOICE_SETTINGS, speed=1.05)}):
            self.assertNotEqual(vo.cue_hash("Halo.", dict(s, **change)), h, change)
        self.assertNotEqual(vo.cue_hash("Halo!", s), h)
        # multilingual_v2 does not take language_code -> it is not part of its hash
        self.assertEqual(vo.cue_hash("Halo.", dict(s, language_code="en")), h)
        v4 = dict(s, model_id="eleven_v4")
        self.assertNotEqual(vo.cue_hash("Halo.", dict(v4, language_code="en")), vo.cue_hash("Halo.", v4))

    def test_clip_state(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            s = spec_with()
            h = vo.cue_hash("Halo.", s)
            c = cue("c1", "1", "Halo.", clip={"hash": h, "file": h + ".mp3"})
            self.assertEqual(vo.clip_state(cue("c0", "1", "x"), s, video), "none")
            self.assertEqual(vo.clip_state(c, s, video), "missing")
            os.makedirs(vo.cache_dir(video))
            open(os.path.join(vo.cache_dir(video), h + ".mp3"), "wb").close()
            self.assertEqual(vo.clip_state(c, s, video), "ok")
            self.assertEqual(vo.clip_state(dict(c, text="Halo lagi."), s, video), "stale")
            self.assertEqual(vo.clip_state(c, dict(s, model_id="eleven_v4"), video), "stale")   # D21

    def _with_clips(self, d, s, texts, models):
        video = os.path.join(d, "v.mp4")
        os.makedirs(vo.cache_dir(video), exist_ok=True)
        cues = []
        for i, (t, m) in enumerate(zip(texts, models)):
            clip = None
            if m:
                h = vo.cue_hash(t, dict(s, model_id=m))
                open(os.path.join(vo.cache_dir(video), h + ".mp3"), "wb").close()
                clip = {"hash": h, "file": h + ".mp3", "request_id": f"r{i}", "model_id": m}
            cues.append(cue(f"c{i}", f"{i * 5}", t, clip=clip))
        return video, cues

    def test_context_uses_same_model_ids_only(self):
        with tempfile.TemporaryDirectory() as d:
            s = spec_with()
            m = s["model_id"]
            video, cues = self._with_clips(d, s, ["A.", "B.", "C.", "D.", "E."], [m, "eleven_v4", m, None, m])
            s["cues"] = cues
            ctx = vo.request_context(cues, 3, s, video)
            self.assertEqual(ctx["previous_text"], "C.")
            self.assertEqual(ctx["previous_request_ids"], ["r2"])      # r1 was another model -> stops there
            self.assertEqual(ctx["next_text"], "E.")
            self.assertEqual(ctx["next_request_ids"], ["r4"])
            ctx0 = vo.request_context(cues, 0, s, video)
            self.assertNotIn("previous_text", ctx0)
            self.assertNotIn("next_request_ids", ctx0)                 # neighbour made with eleven_v4

    def test_context_skips_ids_of_stale_neighbour(self):
        with tempfile.TemporaryDirectory() as d:
            s = spec_with()
            video, cues = self._with_clips(d, s, ["A.", "B."], [s["model_id"], None])
            cues[0]["text"] = "A changed."
            ctx = vo.request_context(cues, 1, s, video)
            self.assertEqual(ctx, {"previous_text": "A changed."})


# ---- client (fake HTTP) --------------------------------------------------------------------------------------
class FakeHTTP:
    def __init__(self, status=200, body=None, headers=None):
        self.calls = []
        self.status, self.headers = status, headers or {}
        self.body = body if body is not None else json.dumps({
            "audio_base64": base64.b64encode(b"ID3fakeaudio").decode(),
            "alignment": {"characters": list("Halo."), "character_start_times_seconds": [0, .1, .2, .3, .4],
                          "character_end_times_seconds": [.1, .2, .3, .4, 1.25]}}).encode()

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, json.loads(body) if body else None))
        return self.status, self.headers, self.body


class Client(unittest.TestCase):
    def test_missing_key(self):
        with self.assertRaises(vo.VoiceoverError) as cm:
            vo.ElevenLabsClient("", FakeHTTP())
        self.assertIn(vo.ENV_KEY, str(cm.exception))

    def test_api_key_sources(self):
        self.assertEqual(vo.api_key({vo.ENV_KEY: " k1 "}, registry=lambda: "k2"), "k1")
        self.assertEqual(vo.api_key({}, registry=lambda: "k2"), "k2")      # set after vfast started
        self.assertIsNone(vo.api_key({}, registry=lambda: None))

    def test_synthesize_request_and_result(self):
        http = FakeHTTP(headers={"request-id": "req-9", "character-cost": "5"})
        c = vo.ElevenLabsClient("SECRET", http)
        res = c.synthesize("voice/1", "Halo.", "eleven_v4", vo.DEFAULT_VOICE_SETTINGS, "id",
                           context={"previous_text": "A.", "next_request_ids": ["r1"], "next_text": ""})
        method, url, headers, body = http.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://api.elevenlabs.io/v1/text-to-speech/voice%2F1/with-timestamps"
                              "?output_format=mp3_44100_128")
        self.assertEqual(headers["xi-api-key"], "SECRET")
        self.assertEqual(body["model_id"], "eleven_v4")
        self.assertEqual(body["language_code"], "id")
        self.assertEqual(body["previous_text"], "A.")
        self.assertEqual(body["next_request_ids"], ["r1"])
        self.assertNotIn("next_text", body)                            # empty context values are not sent
        self.assertEqual((res.audio, res.speech_end, res.request_id, res.chars), (b"ID3fakeaudio", 1.25, "req-9", 5))

    def test_no_language_code_for_multilingual_v2(self):
        http = FakeHTTP()
        vo.ElevenLabsClient("k", http).synthesize("v", "Halo.", "eleven_multilingual_v2", {}, "id")
        self.assertNotIn("language_code", http.calls[0][3])

    def test_errors_shown_as_given(self):
        body = json.dumps({"detail": {"status": "quota_exceeded", "message": "You have 3 credits left."}}).encode()
        with self.assertRaises(vo.VoiceoverError) as cm:
            vo.ElevenLabsClient("k", FakeHTTP(401, body)).synthesize("v", "x", "m", {})
        self.assertEqual(cm.exception.status, 401)
        self.assertIn("3 credits left", str(cm.exception))
        val = json.dumps({"detail": [{"loc": ["body", "text"], "msg": "field required", "type": "x"}]}).encode()
        with self.assertRaises(vo.VoiceoverError) as cm:
            vo.ElevenLabsClient("k", FakeHTTP(422, val)).synthesize("v", "x", "m", {})
        self.assertIn("field required", str(cm.exception))
        with self.assertRaises(vo.VoiceoverError):
            vo.ElevenLabsClient("k", FakeHTTP(200, b"not json")).synthesize("v", "x", "m", {})
        with self.assertRaises(vo.VoiceoverError):
            vo.ElevenLabsClient("k", FakeHTTP()).synthesize("", "x", "m", {})

    def test_key_never_in_error_text(self):
        with self.assertRaises(vo.VoiceoverError) as cm:
            vo.ElevenLabsClient("SECRET-KEY", FakeHTTP(500, b"boom")).synthesize("v", "x", "m", {})
        self.assertNotIn("SECRET-KEY", str(cm.exception))

    def test_models(self):
        data = [{"model_id": "eleven_v4", "name": "v4", "can_do_text_to_speech": True,
                 "languages": [{"language_id": "en"}, {"language_id": "id"}],
                 "maximum_text_length_per_request": 100000, "model_rates": {"character_cost_multiplier": 1.0}},
                {"model_id": "eleven_flash_v2", "can_do_text_to_speech": True, "languages": [{"language_id": "en"}]},
                {"model_id": "sts", "can_do_text_to_speech": False},
                {"model_id": "new_model", "can_do_text_to_speech": True}]
        models = vo.ElevenLabsClient("k", FakeHTTP(body=json.dumps(data).encode())).list_models()
        self.assertEqual([m.model_id for m in models], ["eleven_v4", "new_model"])
        self.assertEqual((models[0].max_chars, models[0].cost_multiplier), (100000, 1.0))
        store = Store()
        self.assertEqual([m.model_id for m in vo.cached_models(store)],
                         [m.model_id for m in vo.FALLBACK_MODELS])
        vo.store_models(models, store)
        self.assertEqual(vo.cached_models(store), models)
        self.assertEqual(vo.model_info("nope", models).model_id, "nope")


# ---- cache / generate -------------------------------------------------------------------------------------
class Generate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.video = os.path.join(self.tmp.name, "lesson_cut.mp4")
        self.spec = spec_with(cue("c1", "00:00:01", "Halo."), cue("c2", "00:00:05", "Kedua."))

    def test_generate_then_cache_hit_without_api(self):
        http = FakeHTTP(headers={"request-id": "r1"})
        client = vo.ElevenLabsClient("k", http)
        clip = vo.generate_clip(client, self.video, self.spec, 0, probe=lambda p: 1.5, log=lambda *_: None)
        path = os.path.join(vo.cache_dir(self.video), clip["file"])
        self.assertTrue(os.path.isfile(path))
        self.assertEqual((clip["duration"], clip["speech_end"], clip["request_id"], clip["chars"]),
                         (1.5, 1.25, "r1", 5))
        self.assertEqual(http.calls[0][3]["next_text"], "Kedua.")
        self.spec["cues"][0]["clip"] = clip
        self.assertEqual(vo.clip_state(self.spec["cues"][0], self.spec, self.video), "ok")
        again = vo.generate_clip(client, self.video, self.spec, 0, probe=lambda p: 9.9)
        self.assertEqual(again, clip)
        self.assertEqual(len(http.calls), 1)
        self.assertEqual(vo.pending_chars(self.spec, self.video), (len("Kedua."), 1))

    def test_switch_model_and_back_reuses_old_file(self):
        client = vo.ElevenLabsClient("k", FakeHTTP())
        c1 = vo.generate_clip(client, self.video, self.spec, 0, probe=lambda p: 1.5, log=lambda *_: None)
        self.spec["cues"][0]["clip"] = c1
        self.spec["model_id"] = "eleven_v4"
        self.assertEqual(vo.clip_state(self.spec["cues"][0], self.spec, self.video), "stale")
        c2 = vo.generate_clip(client, self.video, self.spec, 0, probe=lambda p: 1.4, log=lambda *_: None)
        self.spec["cues"][0]["clip"] = c2
        self.spec["model_id"] = vo.DEFAULT_MODEL
        back = vo.generate_clip(None, self.video, self.spec, 0, probe=lambda p: 1.5, log=lambda *_: None)
        self.assertEqual(back["hash"], c1["hash"])                    # no client needed: file still cached

    def test_empty_text_and_no_client(self):
        self.spec["cues"][1]["text"] = "  "
        with self.assertRaises(vo.VoiceoverError):
            vo.generate_clip(None, self.video, self.spec, 1)
        with self.assertRaises(vo.VoiceoverError) as cm:
            vo.generate_clip(None, self.video, self.spec, 0)
        self.assertIn(vo.ENV_KEY, str(cm.exception))
        self.assertFalse(os.path.exists(vo.cache_dir(self.video)))


class SeqHTTP(FakeHTTP):
    """FakeHTTP whose n-th call answers statuses[n] (an error body for >= 400); request ids r1, r2, ..."""

    def __init__(self, statuses):
        super().__init__()
        self.statuses = list(statuses)

    def __call__(self, method, url, headers, body, timeout):
        n = len(self.calls)
        self.calls.append((method, url, headers, json.loads(body) if body else None))
        status = self.statuses[n] if n < len(self.statuses) else 200
        if status >= 400:
            return status, {}, json.dumps({"detail": {"status": "quota_exceeded", "message": "No credits."}}).encode()
        return 200, {"request-id": f"r{n + 1}", "character-cost": "4"}, self.body


class GenerateRun(unittest.TestCase):
    """Phase 4b: what a Generate run does (plan, confirm text, the ordered run, fresh vs cached)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.video = os.path.join(self.tmp.name, "lesson_cut.mp4")
        self.spec = spec_with(cue("c1", "00:00:01", "Satu."), cue("c2", "00:00:05", "Dua."),
                              cue("c3", "00:00:09", "Tiga."), cue("c4", "00:00:12", "  "))
        self.models = [vo.ModelInfo(vo.DEFAULT_MODEL, "Multi v2", 10000, 1.0)]

    def run_plan(self, http, plan=None, stop_after=None, client=True):
        emitted = []
        c = vo.ElevenLabsClient("k", http) if client else None
        plan = plan or vo.generation_plan(self.spec, self.video, self.models)
        res = vo.run_generation(c, self.video, self.spec, plan,
                                should_stop=lambda: stop_after is not None and len(emitted) >= stop_after,
                                emit=lambda *a: emitted.append(a), log=lambda *_: None, probe=lambda p: 1.0)
        return res, emitted

    def test_fresh_flag(self):
        client = vo.ElevenLabsClient("k", FakeHTTP())
        clip, fresh = vo.produce_clip(client, self.video, self.spec, 0, probe=lambda p: 1.0, log=lambda *_: None)
        self.assertTrue(fresh)
        self.spec["cues"][0]["clip"] = clip
        self.assertEqual(vo.produce_clip(client, self.video, self.spec, 0, probe=lambda p: 1.0), (clip, False))
        self.spec["cues"][0]["clip"] = None                       # file cached, not attached: still not fresh
        again, fresh = vo.produce_clip(None, self.video, self.spec, 0, probe=lambda p: 1.0, log=lambda *_: None)
        self.assertFalse(fresh)
        self.assertEqual(again["hash"], clip["hash"])

    def test_plan_send_reuse_skip(self):
        plan = vo.generation_plan(self.spec, self.video, self.models)
        self.assertEqual((plan.send, plan.reuse, plan.chars), (["c1", "c2", "c3"], [], 14))
        self.assertTrue(plan.needs_confirm)                          # more than one cue
        one = vo.generation_plan(self.spec, self.video, self.models, ids=["c2"])
        self.assertEqual((one.send, one.needs_confirm, one.numbers["c2"]), (["c2"], False, 2))
        self.spec["cues"][1]["text"] = "x" * 501
        self.assertTrue(vo.generation_plan(self.spec, self.video, self.models, ids=["c2"]).needs_confirm)
        small = [vo.ModelInfo(vo.DEFAULT_MODEL, "Tiny", 100)]
        p = vo.generation_plan(self.spec, self.video, small)
        self.assertEqual(p.too_long, [(2, 501, 100)])
        self.assertNotIn("c2", p.send)
        self.assertTrue(vo.generation_plan(self.spec, self.video, self.models, ids=["c4"]).empty)  # no text

    def test_plan_reuses_cached_and_skips_current(self):
        self.run_plan(FakeHTTP())
        self.spec["cues"][0]["clip"] = vo.generate_clip(None, self.video, self.spec, 0, probe=lambda p: 1.0,
                                                        log=lambda *_: None)
        plan = vo.generation_plan(self.spec, self.video, self.models)
        self.assertEqual((plan.send, plan.reuse, plan.chars), ([], ["c2", "c3"], 0))   # c1 current: nothing to do
        self.assertFalse(plan.needs_confirm)
        res, emitted = self.run_plan(FakeHTTP(), plan, client=False)         # no key needed for cache hits
        self.assertEqual((res.done, res.fresh, [e[0] for e in emitted]), (2, 0, ["c2", "c3"]))

    def test_confirm_text(self):
        plan = vo.generation_plan(self.spec, self.video, [vo.ModelInfo(vo.DEFAULT_MODEL, "Multi v2", 0, 2.0)])
        text = vo.confirm_text(plan)
        self.assertIn("Generate 3 cues (14 characters) with Multi v2?", text)
        self.assertIn("x2: about 28 credits", text)
        unknown = vo.confirm_text(vo.generation_plan(self.spec, self.video, []))
        self.assertIn("multiplier unknown", unknown)

    def test_run_in_order_stitches_within_the_run(self):
        http = SeqHTTP([])
        res, emitted = self.run_plan(http)
        self.assertEqual((res.done, res.fresh, res.error, res.stopped), (3, 3, None, False))
        self.assertEqual([e[0] for e in emitted], ["c1", "c2", "c3"])
        self.assertEqual([e[2] for e in emitted], [True] * 3)
        self.assertEqual(emitted[1][3], "Dua.")                           # the text it was made from
        self.assertNotIn("previous_request_ids", http.calls[0][3])
        self.assertEqual(http.calls[1][3]["previous_request_ids"], ["r1"])  # made earlier in the same run
        self.assertEqual(http.calls[2][3]["previous_request_ids"], ["r1", "r2"])
        self.assertIsNone(self.spec["cues"][0]["clip"])                     # the caller's spec is untouched

    def test_stop_between_cues(self):
        http = SeqHTTP([])
        res, emitted = self.run_plan(http, stop_after=1)
        self.assertTrue(res.stopped)
        self.assertEqual((res.done, len(http.calls)), (1, 1))

    def test_first_error_stops_the_run(self):
        http = SeqHTTP([200, 401])
        res, emitted = self.run_plan(http)
        self.assertEqual((res.done, len(http.calls)), (1, 2))
        self.assertIn("No credits", res.error)

    def test_cached_status_and_summary(self):
        self.run_plan(FakeHTTP())                                          # files cached, nothing attached
        rows = vo.cue_rows(self.spec, self.video, 20.0, 2.5)
        self.assertEqual([r.status for r in rows[:3]], ["cached"] * 3)
        self.assertEqual([r.pending for r in rows[:3]], [False] * 3)
        self.assertIn("3 cached", vo.summary(self.spec, self.video, 20.0, 2.5, rows))

    def test_permission_hint_and_voice_id(self):
        body = json.dumps({"detail": {"type": "authentication_error", "code": "unauthorized", "status":
                                      "missing_permissions", "message": "missing the permission voices_read"}})
        self.assertTrue(vo.needs_permission(vo.VoiceoverError("x", 401, body)))
        self.assertFalse(vo.needs_permission(vo.VoiceoverError("x", 400, '{"detail":{"status":"invalid_api_key"}}')))
        self.assertTrue(vo.valid_voice_id("JBFqnCBsd6RMkjVDRZzb"))
        for bad in ("", "abc", "has space in it 1234", "x" * 60):
            self.assertFalse(vo.valid_voice_id(bad), bad)


# ---- mixer ------------------------------------------------------------------------------------------------
class MixCommand(unittest.TestCase):
    def test_plan_skips_and_reports(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            s = spec_with()
            os.makedirs(vo.cache_dir(video))

            def ok_clip(t):
                h = vo.cue_hash(t, s)
                open(os.path.join(vo.cache_dir(video), h + ".mp3"), "wb").close()
                return {"hash": h, "file": h + ".mp3"}

            s["cues"] = [cue("c1", "00:00:01", "A.", clip=ok_clip("A.")), cue("c2", "00:00:03", "B."),
                         cue("c3", "00:00:30", "C.", clip=ok_clip("C.")), cue("c4", "00:00:04", "")]
            stale = cue("c5", "00:00:06", "D new.", clip=ok_clip("D."))
            s["cues"].append(stale)
            plan = vo.mix_plan(s, video, 20.0)
            self.assertEqual([p.start for p in plan.placements], [1.0])
            self.assertEqual([i for i, _ in plan.skipped], [1, 2, 4])

    def test_command_shape(self):
        cmd = vo.build_mix_command("in.mp4", "C:/c/voice.flac", "out.mp4")
        self.assertNotIn("-shortest", cmd)
        self.assertEqual([cmd[i + 1] for i, x in enumerate(cmd) if x == "-map"], ["0:v:0", "1:a:0"])   # no 0:a (D22)
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")
        self.assertEqual(cmd.count("-i"), 2)                       # video + the one voice track, whatever the clips
        self.assertIn("+faststart", cmd)
        self.assertNotIn("+faststart", vo.build_mix_command("in.mp4", "a.flac", "o.mkv"))

    def test_chunks_and_folder(self):
        folder = "D:/dosenberarti/arti-framework/record_261209/recording_2026-12-09_095347_cut.voiceover"
        many = [vo.Placement(f"{folder}/{k:020x}.mp3", k * 6.0, 2.0) for k in range(500)]
        segs = vo.timeline_segments(many, 3300.0)
        self.assertEqual(len(segs), 1000)                            # clip + silence before it, x 500
        g = vo.timeline_graph(segs[:vo.CHUNK_SEGMENTS])
        self.assertEqual(g.count("amovie="), vo.CHUNK_SEGMENTS // 2)
        self.assertEqual(vo.clip_folder(many), os.path.abspath(folder))
        with self.assertRaises(ValueError):
            vo.clip_folder([vo.Placement("C:/a/x.mp3", 0), vo.Placement("C:/b/y.mp3", 1)])

    def test_graph_islands(self):
        R = vo.MIX_RATE
        segs = vo.timeline_segments([vo.Placement("c/a.mp3", 2.0, 1.0), vo.Placement("c/b.mp3", 6.0, 3.0),
                                     vo.Placement("c/c.mp3", 8.0, 1.5)], 10.0)
        self.assertEqual([(g.first, g.end, g.clips) for g in segs], [
            (0, 2 * R, []), (2 * R, 3 * R, [("c/a.mp3", 0, R)]), (3 * R, 6 * R, []),
            (6 * R, round(9.5 * R), [("c/b.mp3", 0, 3 * R), ("c/c.mp3", 2 * R, round(1.5 * R))]),   # overlap: mixed
            (round(9.5 * R), 10 * R, [])])
        g = vo.timeline_graph(segs)
        self.assertEqual(g.count("amix=inputs=2"), 1)               # only the overlapping island is mixed
        self.assertIn(f"adelay=delays={2 * R}S:all=1", g)
        self.assertIn("amovie=a.mp3,asetpts=PTS-STARTPTS", g)
        self.assertIn("concat=n=5:v=0:a=1[aout]", g)
        self.assertNotIn("c/a.mp3", g)                              # bare names only
        with self.assertRaises(ValueError):
            vo.timeline_graph([vo.Segment(0, 10, [("c/bad name.mp3", 0, 10)])])

    def test_render_refuses_source_as_output(self):
        logs = []
        self.assertFalse(vo.render("C:/x/v.mp4", spec_with(), 10.0, "C:/x/V.MP4", log=logs.append))
        self.assertIn("must not be the source", logs[0])
        self.assertEqual(vo.default_output("D:/a/lesson_cut.mp4"), "D:/a/lesson_cut_vo.mp4")


def _ff(*args):
    return subprocess.run([ffmpeg_path(), "-hide_banner", *args], capture_output=True, text=True,
                          creationflags=NOWIN)


def _probe(path, entries, stream):
    return subprocess.run([ffprobe_path(), "-v", "error", "-select_streams", stream, "-count_packets",
                           "-show_entries", entries, "-of", "csv=p=0", path], capture_output=True, text=True,
                          creationflags=NOWIN).stdout.strip()


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class RealRender(unittest.TestCase):
    """20 s testsrc2 with a 1 kHz tone (the 'original voice'); three generated 'clips' (sine mp3s):
    2 s at 2 s, 2 s at 10 s, 3 s at 18.5 s (runs past the end)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.video = os.path.join(d, "lesson_cut.mp4")
        r = _ff("-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30", "-f", "lavfi",
                "-i", "sine=frequency=1000:sample_rate=44100", "-t", "20", "-c:v", "libx264", "-preset",
                "ultrafast", "-c:a", "aac", "-ac", "2", cls.video)
        assert r.returncode == 0, r.stderr
        cls.spec = spec_with()
        os.makedirs(vo.cache_dir(cls.video))
        cues = []
        for i, (start, length, freq) in enumerate(((2, 2, 440), (10, 2, 660), (18.5, 3, 880))):
            text = f"Kalimat nomor {i + 1}."
            h = vo.cue_hash(text, cls.spec)
            clip = os.path.join(vo.cache_dir(cls.video), h + ".mp3")
            r = _ff("-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration={length}",
                    "-ac", "1", "-c:a", "libmp3lame", "-b:a", "128k", clip)
            assert r.returncode == 0, r.stderr
            c = cue(f"c{i + 1}", str(start), text, clip={"hash": h, "file": h + ".mp3"})
            cues.append(c)
        cls.spec["cues"] = cues
        cls.out = vo.default_output(cls.video)
        cls.ok = vo.render(cls.video, cls.spec, 20.0, cls.out, log=lambda *_: None)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def mean_db(self, ss, t):
        r = _ff("-ss", str(ss), "-t", str(t), "-i", self.out, "-vn", "-af", "volumedetect", "-f", "null", "-")
        m = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", r.stderr)
        return -200.0 if m is None or m.group(1) == "-inf" else float(m.group(1))

    def test_rendered(self):
        self.assertTrue(self.ok)
        self.assertTrue(os.path.isfile(self.out))

    def test_exact_duration_no_truncation(self):
        v = float(_probe(self.out, "stream=duration", "v:0").splitlines()[0])
        a = float(_probe(self.out, "stream=duration", "a:0").splitlines()[0])
        self.assertAlmostEqual(v, 20.0, delta=0.05)
        self.assertAlmostEqual(a, 20.0, delta=0.05)

    def test_video_stream_copied(self):
        self.assertEqual(_probe(self.out, "stream=nb_read_packets", "v:0"),
                         _probe(self.video, "stream=nb_read_packets", "v:0"))
        self.assertEqual(_probe(self.out, "stream=codec_name", "v:0"), "h264")

    def test_clips_at_their_times_original_dropped(self):
        self.assertLess(self.mean_db(0.2, 1.5), -80)     # before clip 1: silence (the 1 kHz original is gone)
        self.assertGreater(self.mean_db(2.3, 1.4), -30)  # clip 1
        self.assertLess(self.mean_db(4.4, 5.2), -80)     # between clips
        self.assertGreater(self.mean_db(10.3, 1.4), -30)  # clip 2
        self.assertLess(self.mean_db(12.4, 5.8), -80)
        self.assertGreater(self.mean_db(18.7, 1.1), -30)  # clip 3, cut at the video end

    def test_clip_onset_is_on_time(self):
        r = _ff("-i", self.out, "-vn", "-af", "silencedetect=noise=-50dB:d=0.3", "-f", "null", "-")
        ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
        self.assertTrue(any(abs(e - 2.0) < 0.06 for e in ends), ends)
        self.assertTrue(any(abs(e - 10.0) < 0.06 for e in ends), ends)
        self.assertTrue(any(abs(e - 18.5) < 0.06 for e in ends), ends)


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class RealRenderMany(unittest.TestCase):
    """300 clips (would have overflowed the old command line in a long folder) + two overlapping clips mixed."""

    def test_300_clips_and_an_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            deep = os.path.join(d, "a_very_long_folder_name_like_the_lesson_recordings_" * 3)
            os.makedirs(deep)
            video = os.path.join(deep, "recording_2026-12-09_095347_cut.mp4")
            r = _ff("-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=30", "-t", "70", "-c:v", "libx264",
                    "-preset", "ultrafast", video)
            assert r.returncode == 0, r.stderr
            folder = vo.cache_dir(video)
            os.makedirs(folder)
            placements = []
            for k in range(300):                                   # 0.1 s beeps every 0.2 s from 0 to 60 s
                path = os.path.join(folder, f"{k:020x}.mp3")
                if k == 0:
                    assert _ff("-y", "-f", "lavfi", "-i", "sine=frequency=500:sample_rate=44100:duration=0.1",
                               "-c:a", "libmp3lame", path).returncode == 0
                    first = path
                else:
                    import shutil
                    shutil.copyfile(first, path)
                placements.append(vo.Placement(path, k * 0.2, 0.1))
            for name, freq, start in (("lowtone.mp3", 300, 62.0), ("hightone.mp3", 3000, 63.0)):
                path = os.path.join(folder, name)
                assert _ff("-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration=3",
                           "-c:a", "libmp3lame", path).returncode == 0
                placements.append(vo.Placement(path, start, 3.0))
            self.assertGreater(len(subprocess.list2cmdline(
                ["-i"] + [p.path for p in placements])), 32767)    # the old way could not even start
            plan = vo.MixPlan(placements=placements)
            out = vo.default_output(video)
            logs = []
            self.assertTrue(vo.render(video, {}, 70.0, out, log=logs.append, plan=plan), logs[-5:])
            dur = float(_probe(out, "stream=duration", "a:0").splitlines()[0])
            self.assertAlmostEqual(dur, 70.0, delta=0.05)
            self.assertEqual([n for n in os.listdir(folder) if n.startswith(("tmp-", "render-"))], [])   # cleaned
            self.assertTrue(any("Voice track part 2 of" in m for m in logs))      # 600+ segments -> chunks
            # both tones audible in 63-65 s (mixed, not cut): check each band separately
            for band in ("lowpass=f=600", "highpass=f=2000"):
                r = _ff("-ss", "63.3", "-t", "1.4", "-i", out, "-vn", "-af", f"{band},volumedetect", "-f", "null", "-")
                m = re.search(r"mean_volume: (-?[\d.]+) dB", r.stderr)
                self.assertGreater(float(m.group(1)), -35, band)
            r = _ff("-i", out, "-vn", "-af", "silencedetect=noise=-50dB:d=0.05", "-f", "null", "-")
            ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
            for t in (0.2, 30.0, 59.8):                            # beeps stay on time to the end (no drift)
                self.assertTrue(any(abs(e - t) < 0.01 for e in ends), (t, ends[:5]))


# ---- voices (phase 4a) ----------------------------------------------------------------------------------
class PagedHTTP:
    """Answers /v2/voices page by page, keyed on next_page_token."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers))
        token = re.search(r"next_page_token=([^&]+)", url)
        return 200, {}, json.dumps(self.pages[token.group(1) if token else ""]).encode()


def voice(vid, name, category="premade", langs=()):
    return {"voice_id": vid, "name": name, "category": category, "preview_url": f"https://x/{vid}.mp3",
            "verified_languages": [{"language": lang, "model_id": "eleven_v4"} for lang in langs]}


class Voices(unittest.TestCase):
    def test_parse_page(self):
        got, token = vo.parse_voices({"voices": [voice("a", "Rachel", langs=("en", "id", "id")), {"name": "no id"},
                                                 "junk", {"voice_id": "b"}],
                                      "has_more": True, "next_page_token": "t2"})
        self.assertEqual([v.voice_id for v in got], ["a", "b"])
        self.assertEqual(got[0].languages, ("en", "id"))
        self.assertEqual(got[1].name, "b")
        self.assertEqual(token, "t2")
        self.assertIsNone(vo.parse_voices({"voices": [], "has_more": False, "next_page_token": "t3"})[1])
        self.assertIsNone(vo.parse_voices({"voices": [], "next_page_token": None})[1])
        with self.assertRaises(ValueError):
            vo.parse_voices([])

    def test_list_voices_follows_pages(self):
        http = PagedHTTP({"": {"voices": [voice("a", "A"), voice("b", "B")], "has_more": True,
                               "next_page_token": "p2"},
                          "p2": {"voices": [voice("b", "B"), voice("c", "C", "cloned")], "has_more": False,
                                 "next_page_token": None}})
        got = vo.ElevenLabsClient("k", http).list_voices()
        self.assertEqual([v.voice_id for v in got], ["a", "b", "c"])       # duplicate across pages dropped
        self.assertEqual(len(http.calls), 2)
        method, url, headers = http.calls[0]
        self.assertEqual(method, "GET")
        self.assertTrue(url.startswith("https://api.elevenlabs.io/v2/voices?"), url)
        self.assertIn("page_size=100", url)
        self.assertIn("include_total_count=false", url)
        self.assertNotIn("next_page_token", url)
        self.assertIn("next_page_token=p2", http.calls[1][1])
        self.assertEqual(headers["xi-api-key"], "k")

    def test_list_voices_stops_on_endless_token(self):
        http = PagedHTTP({"": {"voices": [voice("a", "A")], "has_more": True, "next_page_token": "x"},
                          "x": {"voices": [voice("a", "A")], "has_more": True, "next_page_token": "x"}})
        vo.ElevenLabsClient("k", http).list_voices()
        self.assertEqual(len(http.calls), vo.MAX_VOICE_PAGES)

    def test_list_voices_errors(self):
        with self.assertRaises(vo.VoiceoverError) as cm:
            vo.ElevenLabsClient("k", FakeHTTP(401, b'{"detail": {"status": "invalid_api_key", '
                                                   b'"message": "Invalid API key"}}')).list_voices()
        self.assertEqual(cm.exception.status, 401)
        self.assertIn("Invalid API key", str(cm.exception))
        with self.assertRaises(vo.VoiceoverError):
            vo.ElevenLabsClient("k", FakeHTTP(200, b"not json")).list_voices()

    def test_cache_round_trip(self):
        store = Store()
        self.assertEqual(vo.cached_voices(store), [])
        vs = [vo.VoiceInfo("a", "Rachel", "premade", ("en",), "u")]
        vo.store_voices(vs, store)
        self.assertEqual(vo.cached_voices(store), vs)
        store.set(vo.VOICES_KEY, [{"bad": 1}])
        self.assertEqual(vo.cached_voices(store), [])
        self.assertEqual(vo.voice_label(vs[0]), "Rachel · premade")
        self.assertEqual(vo.voice_label(vo.VoiceInfo("b", "Own")), "Own")


# ---- panel helpers (phase 4a) ------------------------------------------------------------------------------
class Helpers(unittest.TestCase):
    def test_times(self):
        self.assertEqual(vo.fmt_time(0), "00:00:00.000")
        self.assertEqual(vo.fmt_time(62.5), "00:01:02.500")
        self.assertEqual(vo.short_time(62.54), "1:02.5")
        self.assertEqual(vo.short_time(3723.5), "1:02:03.5")
        self.assertEqual(vo.short_time(None), "")

    def test_add_edit_delete_keep_order(self):
        cues = [cue("c1", "00:00:10"), cue("c2", "00:00:30")]
        cues2, cid = vo.add_cue_at(cues, 20.0, "tengah")
        self.assertEqual(cid, "c3")
        self.assertEqual([c["id"] for c in cues2], ["c1", "c3", "c2"])
        self.assertEqual(cues2[1]["start"], "00:00:20.000")
        self.assertEqual(len(cues), 2)                                  # input untouched
        moved = vo.with_cue(cues2, "c1", start="00:00:40")
        self.assertEqual([c["id"] for c in moved], ["c3", "c2", "c1"])
        self.assertEqual(vo.cue_index(moved, "c1"), 2)
        self.assertIsNone(vo.cue_index(moved, "zz"))
        self.assertEqual([c["id"] for c in vo.without_cue(moved, "c3")], ["c2", "c1"])
        with self.assertRaises(ValueError):
            vo.add_cue_at([cue(f"c{i}", "1") for i in range(vo.MAX_CUES)], 1.0)

    def test_touching_a_suggestion_makes_it_edited(self):
        s = vo.new_cue("c1", "00:00:01", origin="suggested")
        self.assertFalse(s["edited"])
        self.assertTrue(vo.with_cue([s], "c1", text="Halo")[0]["edited"])

    def test_rows_and_summary(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            words = " ".join(["kata"] * 40)
            s = spec_with(cue("c1", "00:00:00", "Halo semua, selamat datang."), cue("c2", "00:00:05", words),
                          cue("c3", "abc", "x"), cue("c4", "00:00:15", ""))
            vo.normalize(s)                                                # unparsable start sorted last
            self.assertEqual([c["id"] for c in s["cues"]], ["c1", "c2", "c4", "c3"])
            rows = vo.cue_rows(s, video, 60.0, 2.5)
            self.assertEqual([r.number for r in rows], [1, 2, 3, 4])
            r1, r2, r4, r3 = rows
            self.assertEqual((r1.start, r1.slot, r1.level), ("0:00.0", "4.7s", "ok"))
            self.assertEqual(r1.status, "not generated")
            self.assertRegex(r1.budget, r"^4/\d+ · \d+ %$")
            self.assertEqual(r2.level, "over")
            self.assertTrue(r2.status.startswith("over · "))
            self.assertEqual((r3.start, r3.slot, r3.budget, r3.level), ("abc", "", "no slot", "no_slot"))
            self.assertEqual((r4.status, r4.level), ("no text", "empty"))
            self.assertEqual(vo.summary(s, video, 60.0, 2.5), "4 cues · 1 over · 227 chars · 3 to generate")
            self.assertEqual(vo.summary(vo.default_spec(), video, 60.0, 2.5), "No cues yet")

    def test_cues_closer_than_breath_get_a_zero_slot_not_a_crash(self):
        s = spec_with(cue("c1", "00:00:01.000", "Halo semua."), cue("c2", "00:00:01.200", "Lagi."))
        r1, r2 = vo.cue_rows(s, None, 20.0, 2.5)
        self.assertEqual((r1.slot, r1.budget, r1.level), ("0.0s", "no slot", "no_slot"))
        self.assertEqual(r2.level, "ok")
        self.assertIn("2 cues", vo.summary(s, None, 20.0, 2.5))

    def test_row_uses_measured_clip(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            s = spec_with(cue("c1", "00:00:00", "Halo semua."), cue("c2", "00:00:10", "Lagi."))
            h = vo.cue_hash("Halo semua.", s)
            os.makedirs(vo.cache_dir(video))
            open(os.path.join(vo.cache_dir(video), h + ".mp3"), "wb").close()
            s["cues"][0]["clip"] = {"hash": h, "file": h + ".mp3", "duration": 2.0, "speech_end": 1.94,
                                    "request_id": "r", "model_id": s["model_id"], "chars": 11}
            r = vo.cue_rows(s, video, 20.0, 2.5)[0]
            self.assertEqual(r.status, "generated")
            self.assertEqual(r.budget, "measured 20 %")                      # 1.94 / 9.7
            self.assertEqual(vo.summary(s, video, 20.0, 2.5), "2 cues · 16 chars · 1 to generate")


if __name__ == "__main__":
    unittest.main()
