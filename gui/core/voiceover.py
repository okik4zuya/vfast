"""Voiceover: a voice per cue, placed on a finished (cut) video. No tkinter.

The voice comes from the video's `engine` (per video, D23 / Q1): "elevenlabs" (text-to-speech, a clip per cue
in `cue["clip"]`) or "recorded" (the user's own takes per cue in `cue["takes"]`, the chosen one in `cue["take"]`;
recording itself lives in core/vo_record.py). Recordings are kept apart from TTS clips, so switching the engine
never loses either (D27). "edge" is reserved for edge-tts (phase E).

    spec  <video base>.voiceover.json   voice / model / settings + cues (times as the strings the user sees)
    clips <video base>.voiceover/<hash>.<ext>   one generated file per cue, reused while its inputs are unchanged
    takes <video base>.voiceover/rec/<cue id>-<take id>.flac   recorded takes (never deleted silently)
    out   <video base>_vo<ext>          video stream copied, audio = the clips at their start times, padded with
                                        silence to EXACTLY the video's duration (never -shortest: it cuts the video)

Pure parts (spec, slot, budget, calibration, hash, request context, mixer command) are testable without
network or ffmpeg; the HTTP transport and the settings store are injected. Plan and decisions: memory
`voiceover-panel.md` (D1-D22). The original audio is always dropped (D22).
"""
import base64
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from core import settings
from core.cut import parse_time
from core.paths import ffmpeg_path, ffprobe_path
from core.sidecar import SOURCE_KEYS, Issue, Schema, SpecSession, source_changed

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

VO_VERSION = 2                             # 2: engine, recording, takes (a v1 file reads as engine "elevenlabs")
SUFFIX = ".voiceover.json"
MAX_CUES = 500

DEFAULT_MODEL = "eleven_multilingual_v2"   # the API's own default; switchable per video (D21)
DEFAULT_LANGUAGE = "id"
DEFAULT_FORMAT = "mp3_44100_128"           # works on every tier; wav/pcm 44.1k needs Pro
DEFAULT_BREATH = 0.3                       # seconds kept free before the next cue
DEFAULT_VOICE_SETTINGS = {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0,
                          "use_speaker_boost": True, "speed": 1.0}
# Not on the docs pages read 2026-12-17; older docs said 0.7-1.2. The fit ladder never asks for > 1.1 anyway.
SPEED_MIN, SPEED_MAX = 0.7, 1.2
ANCHORS = ("start", "end", "span")         # end/span are stored now, used from phase 6
ORIGINS = ("manual", "suggested")
HASH_VERSION = 1                           # bump when the request changes in a way that changes the audio
ENGINES = ("elevenlabs", "recorded", "edge")
DEFAULT_ENGINE = "elevenlabs"
CLEAN_CHOICES = ("off", "natural", "clean")  # voice_clean presets for takes; Off by default (Q3: not judged by ear)
DEFAULT_RECORDING = {"clean": "off", "gain_db": 0.0}
GAIN_MIN, GAIN_MAX = 0.0, 24.0
MAX_TAKES = 20                             # per cue; a full list refuses a new take instead of deleting one
REC_FOLDER = "rec"


# ---- spec ---------------------------------------------------------------------------------------
def default_spec() -> dict:
    return {"version": VO_VERSION, "engine": DEFAULT_ENGINE, "voice_id": "", "voice_name": "",
            "model_id": DEFAULT_MODEL, "voice_settings": dict(DEFAULT_VOICE_SETTINGS),
            "language_code": DEFAULT_LANGUAGE, "output_format": DEFAULT_FORMAT, "breath": DEFAULT_BREATH,
            "recording": dict(DEFAULT_RECORDING), "cues": [], "source": None}


def new_cue(cue_id: str, start: str = "", text: str = "", origin: str = "manual") -> dict:
    return {"id": cue_id, "start": start, "end": "", "anchor": "start", "text": text,
            "origin": origin, "edited": origin == "manual", "clip": None, "takes": [], "take": ""}


def next_cue_id(cues: list[dict]) -> str:
    n = 0
    for c in cues:
        m = re.fullmatch(r"c(\d+)", str(c.get("id", "")))
        if m:
            n = max(n, int(m.group(1)))
    return f"c{n + 1}"


def _num(raw, default: float, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return default
    try:
        x = float(raw)
    except ValueError:
        return default
    if math.isnan(x) or (lo is not None and x < lo) or (hi is not None and x > hi):
        return default
    return x


def _text(raw) -> str:
    return str(raw).strip() if isinstance(raw, (str, int, float)) and not isinstance(raw, bool) else ""


def _supported_format(fmt) -> bool:
    return isinstance(fmt, str) and re.fullmatch(r"(mp3|wav)_\d+(_\d+)?", fmt) is not None


def _sanitize_clip(raw) -> dict | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("hash"), str) or not isinstance(raw.get("file"), str):
        return None
    if os.path.basename(raw["file"]) != raw["file"] or not raw["file"]:
        return None                       # only a bare name inside the cache folder, never a path
    return {"hash": raw["hash"], "file": raw["file"],
            "duration": _num(raw.get("duration"), 0.0, 0.0),
            "speech_end": _num(raw.get("speech_end"), 0.0, 0.0),
            "request_id": raw["request_id"] if isinstance(raw.get("request_id"), str) else "",
            "model_id": raw["model_id"] if isinstance(raw.get("model_id"), str) else "",
            "chars": int(_num(raw.get("chars"), 0, 0))}


def _sanitize_take(raw) -> dict | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not isinstance(raw.get("file"), str):
        return None
    if not re.fullmatch(r"t\d+", raw["id"]) or not raw["file"] or os.path.basename(raw["file"]) != raw["file"]:
        return None                       # a bare name inside <cache>/rec, never a path
    return {"id": raw["id"], "file": raw["file"],
            "duration": _num(raw.get("duration"), 0.0, 0.0),
            "onset": _num(raw.get("onset"), 0.0, 0.0),
            "speech_end": _num(raw.get("speech_end"), 0.0, 0.0),
            "text_hash": raw["text_hash"] if isinstance(raw.get("text_hash"), str) else "",
            "created": raw["created"] if isinstance(raw.get("created"), str) else ""}


def _sanitize_recording(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {"clean": raw.get("clean") if raw.get("clean") in CLEAN_CHOICES else DEFAULT_RECORDING["clean"],
            "gain_db": _num(raw.get("gain_db"), DEFAULT_RECORDING["gain_db"], GAIN_MIN, GAIN_MAX)}


def sanitize_spec(raw) -> tuple[dict, list[str]]:
    spec, warnings = default_spec(), []
    if not isinstance(raw, dict):
        return spec, ["isi spec bukan objek, dipakai default"]
    for key in ("voice_id", "voice_name", "model_id", "language_code"):
        v = _text(raw.get(key))
        if v or key in ("voice_id", "voice_name"):
            spec[key] = v
    fmt = raw.get("output_format")
    if _supported_format(fmt):
        spec["output_format"] = fmt
    elif fmt is not None:
        warnings.append(f"format audio {fmt!r} tidak didukung, dipakai {DEFAULT_FORMAT}")
    spec["breath"] = _num(raw.get("breath"), DEFAULT_BREATH, 0.0, 5.0)
    eng = raw.get("engine", DEFAULT_ENGINE)
    if eng in ENGINES:
        spec["engine"] = eng
    else:
        warnings.append(f"engine {eng!r} tidak dikenal, dipakai {DEFAULT_ENGINE}")
    spec["recording"] = _sanitize_recording(raw.get("recording"))
    vs = raw.get("voice_settings") if isinstance(raw.get("voice_settings"), dict) else {}
    out_vs = dict(DEFAULT_VOICE_SETTINGS)
    for k in ("stability", "similarity_boost", "style"):
        out_vs[k] = _num(vs.get(k), DEFAULT_VOICE_SETTINGS[k], 0.0, 1.0)
    out_vs["speed"] = _num(vs.get("speed"), 1.0, SPEED_MIN, SPEED_MAX)
    if isinstance(vs.get("use_speaker_boost"), bool):
        out_vs["use_speaker_boost"] = vs["use_speaker_boost"]
    spec["voice_settings"] = out_vs

    cues, seen = [], set()
    raw_cues = raw.get("cues") if isinstance(raw.get("cues"), list) else []
    for i, c in enumerate(raw_cues[:MAX_CUES]):
        if not isinstance(c, dict):
            warnings.append(f"cue #{i + 1} dibuang: bukan objek")
            continue
        cue = new_cue("", _text(c.get("start")), c["text"] if isinstance(c.get("text"), str) else "")
        cue["end"] = _text(c.get("end"))
        cue["anchor"] = c.get("anchor") if c.get("anchor") in ANCHORS else "start"
        cue["origin"] = c.get("origin") if c.get("origin") in ORIGINS else "manual"
        cue["edited"] = bool(c.get("edited")) if cue["origin"] == "suggested" else True
        cue["clip"] = _sanitize_clip(c.get("clip"))
        takes, tids = [], set()
        for t in (c.get("takes") if isinstance(c.get("takes"), list) else [])[:MAX_TAKES]:
            t = _sanitize_take(t)
            if t and t["id"] not in tids:
                tids.add(t["id"])
                takes.append(t)
        cue["takes"] = takes
        cue["take"] = c["take"] if isinstance(c.get("take"), str) and c["take"] in tids else ""
        cid = _text(c.get("id"))
        cue["id"] = cid if cid and cid not in seen else ""
        seen.add(cue["id"])
        cues.append(cue)
    for cue in cues:                       # missing / duplicate ids get fresh ones
        if not cue["id"]:
            cue["id"] = next_cue_id(cues)
    if len(raw_cues) > MAX_CUES:
        warnings.append(f"cue: hanya {MAX_CUES} pertama dipakai")
    spec["cues"] = cues
    normalize(spec)
    src = raw.get("source")
    spec["source"] = ({k: src[k] for k in SOURCE_KEYS}
                      if isinstance(src, dict) and all(k in src for k in SOURCE_KEYS) else None)
    return spec, warnings


def _start_key(cue: dict):
    try:
        return (0, parse_time(cue.get("start") or ""))
    except ValueError:
        return (1, 0.0)                    # unparsable / empty starts go last, in their own order


def normalize(spec: dict) -> None:
    """Cues ordered by start time (a stable sort: equal or unparsable starts keep their order)."""
    spec["cues"] = sorted(spec.get("cues") or [], key=_start_key)


def is_default_spec(spec: dict) -> bool:
    d = default_spec()
    return all(spec.get(k) == d[k] for k in ("engine", "voice_id", "model_id", "voice_settings", "language_code",
                                              "output_format", "breath", "recording", "cues"))


SCHEMA = Schema(suffix=SUFFIX, version=VO_VERSION,
                editable=("engine", "voice_id", "voice_name", "model_id", "voice_settings", "language_code",
                          "output_format", "breath", "recording", "cues"),
                default=default_spec, sanitize=sanitize_spec, is_default=is_default_spec, normalize=normalize)


# ---- times / slots --------------------------------------------------------------------------------
def time_or_none(text: str) -> float | None:
    try:
        return parse_time(text or "")
    except ValueError:
        return None


def cue_slot(cues: list[dict], i: int, total: float, breath: float = DEFAULT_BREATH) -> tuple[float, float] | None:
    """(start, end) of the time cue i may speak in, or None when its start is not a valid time.
    An explicit End (anchor span) is taken as is; otherwise the slot runs to the next cue's start minus
    `breath` (or to the video end). Cues are assumed sorted (normalize)."""
    start = time_or_none(cues[i].get("start", ""))
    if start is None:
        return None
    end = time_or_none(cues[i].get("end", "")) if cues[i].get("end") else None
    if end is not None and end > start:
        return start, end
    nxt = None
    for c in cues[i + 1:]:
        s = time_or_none(c.get("start", ""))
        if s is not None and s > start:
            nxt = s
            break
    limit = (nxt - breath) if nxt is not None else total
    return start, max(start, limit if total <= 0 else min(limit, total))


# ---- text budget ----------------------------------------------------------------------------------
DEFAULT_RATE = 2.5          # words/s for Indonesian: a guess, replaced by calibration after the first clips
PAUSE_SENTENCE = 0.35       # s per . ! ? inside the text (rule of thumb)
PAUSE_COMMA = 0.15          # s per , ; : and dashes
_WORD = re.compile(r"\w+(?:[-'’]\w+)*", re.UNICODE)


def count_words(text: str) -> int:
    return len(_WORD.findall(text or ""))


def pause_seconds(text: str) -> float:
    body = (text or "").strip().rstrip(".!?…\"')» ")          # the final full stop costs nothing
    sentences = len(re.findall(r"[.!?…]+(?=\s)", body))
    commas = len(re.findall(r"[,;:]|\s[-–—]\s", body))
    return sentences * PAUSE_SENTENCE + commas * PAUSE_COMMA


def estimate_duration(text: str, rate: float = DEFAULT_RATE, speed: float = 1.0) -> float:
    words = count_words(text)
    if not words:
        return 0.0
    return (words / max(rate, 0.1) + pause_seconds(text)) / max(speed, 0.1)


@dataclass
class Budget:
    words: int
    chars: int
    seconds: float              # estimate, or the measured clip length when `measured`
    measured: bool
    slot: float | None          # None = no usable slot (bad start time)
    allowed_words: int | None
    over_words: int             # words to cut (0 when it fits)
    ratio: float | None         # seconds / slot
    status: str                 # ok (<= 90 %) | tight (<= 100 %) | over | no_slot | empty


def text_budget(text: str, slot: float | None, rate: float = DEFAULT_RATE, speed: float = 1.0,
                measured: float | None = None) -> Budget:
    """Live budget while typing (no API call). `measured` = speech length of a generated clip whose text is
    unchanged: then that real number is shown instead of the estimate."""
    words, chars = count_words(text), len((text or "").strip())
    seconds = measured if measured is not None else estimate_duration(text, rate, speed)
    if slot is None or slot <= 0:
        return Budget(words, chars, seconds, measured is not None, slot, None, 0, None,
                      "empty" if not words else "no_slot")
    allowed = max(0, math.floor((slot * speed - pause_seconds(text)) * rate))
    ratio = seconds / slot
    if not words:
        status = "empty"
    elif ratio <= 0.9:
        status = "ok"
    elif ratio <= 1.0:
        status = "tight"
    else:
        status = "over"
    return Budget(words, chars, seconds, measured is not None, slot, allowed,
                  max(0, words - allowed) if status == "over" else 0, ratio, status)


# ---- calibration (words/s per voice + model, in settings.json) -----------------------------------------
RATES_KEY = "voiceover_rates"
_RATE_WINDOW = 20           # running average over about the last 20 clips, so it follows the voice


def measured_rate(text: str, speech_seconds: float, speed: float = 1.0) -> float | None:
    words = count_words(text)
    talk = speech_seconds * speed - pause_seconds(text)
    if words < 3 or talk <= 0.5:
        return None          # too short to say anything about the rate
    return words / talk


RECORDED_RATE_KEY = ("recorded", "me")     # takes teach the budget the user's own words/s


def rate_key(spec: dict) -> tuple[str, str]:
    """(voice, model) for the words/s calibration of this video's engine."""
    if spec.get("engine") == "recorded":
        return RECORDED_RATE_KEY
    return spec.get("voice_id", ""), spec.get("model_id", "")


def spec_speed(spec: dict) -> float:
    """The TTS speed setting; a recording is never sped up."""
    if spec.get("engine") == "recorded":
        return 1.0
    return (spec.get("voice_settings") or {}).get("speed", 1.0)


def get_rate(voice_id: str, model_id: str, store=settings) -> float:
    entry = (store.get(RATES_KEY) or {}).get(f"{voice_id}|{model_id}")
    return _num(entry.get("rate") if isinstance(entry, dict) else None, DEFAULT_RATE, 0.5, 8.0)


def update_rate(voice_id: str, model_id: str, text: str, speech_seconds: float, speed: float = 1.0,
                store=settings) -> float:
    """Fold one generated clip into the running words/s; returns the rate now in use."""
    r = measured_rate(text, speech_seconds, speed)
    rates = dict(store.get(RATES_KEY) or {})
    key = f"{voice_id}|{model_id}"
    entry = rates.get(key) if isinstance(rates.get(key), dict) else {}
    if r is None or not 0.5 <= r <= 8.0:
        return get_rate(voice_id, model_id, store)
    n = int(_num(entry.get("n"), 0, 0))
    old = _num(entry.get("rate"), r, 0.5, 8.0)
    k = min(n, _RATE_WINDOW - 1)
    new = (old * k + r) / (k + 1)
    rates[key] = {"rate": round(new, 4), "n": n + 1}
    store.set(RATES_KEY, rates)
    return new


# ---- models (switchable per video, D21) -----------------------------------------------------------------
@dataclass(frozen=True)
class ModelInfo:
    model_id: str
    name: str
    max_chars: int = 0                     # 0 = unknown
    cost_multiplier: float | None = None
    languages: tuple = ()                  # language ids; empty = unknown


# Used only when the model list cannot be fetched (no key / offline). Limits from the docs, 2026-12-17.
FALLBACK_MODELS = (
    ModelInfo("eleven_multilingual_v2", "Eleven Multilingual v2", 10000),
    ModelInfo("eleven_v4", "Eleven v4", 100000),
    ModelInfo("eleven_flash_v2_5", "Eleven Flash v2.5", 40000),
    ModelInfo("eleven_v3", "Eleven v3", 5000),
)
# The docs: language_code is "not supported for multilingual_v2 models"; the model list has no field for it.
NO_LANGUAGE_CODE = ("eleven_multilingual_v2",)
MODELS_KEY = "elevenlabs_models"


def accepts_language_code(model_id: str) -> bool:
    return model_id not in NO_LANGUAGE_CODE


def parse_models(data) -> list[ModelInfo]:
    """GET /v1/models answer -> TTS-capable models (Indonesian or unknown language list)."""
    out = []
    for m in data if isinstance(data, list) else []:
        if not isinstance(m, dict) or not isinstance(m.get("model_id"), str):
            continue
        if m.get("can_do_text_to_speech") is False:
            continue
        langs = tuple(str(x.get("language_id")) for x in m.get("languages") or [] if isinstance(x, dict))
        if langs and DEFAULT_LANGUAGE not in langs:
            continue
        rates = m.get("model_rates") if isinstance(m.get("model_rates"), dict) else {}
        out.append(ModelInfo(m["model_id"], str(m.get("name") or m["model_id"]),
                             int(_num(m.get("maximum_text_length_per_request"), 0, 0)),
                             _num(rates.get("character_cost_multiplier"), None, 0.0) if rates else None,
                             langs))
    return out


def cached_models(store=settings) -> list[ModelInfo]:
    raw = store.get(MODELS_KEY)
    try:
        got = [ModelInfo(m["model_id"], m["name"], int(m.get("max_chars", 0)), m.get("cost_multiplier"),
                         tuple(m.get("languages", ()))) for m in raw]
    except (TypeError, KeyError, ValueError):
        got = []
    return got or list(FALLBACK_MODELS)


def store_models(models: list[ModelInfo], store=settings) -> None:
    store.set(MODELS_KEY, [{"model_id": m.model_id, "name": m.name, "max_chars": m.max_chars,
                            "cost_multiplier": m.cost_multiplier, "languages": list(m.languages)}
                           for m in models])


def model_info(model_id: str, models: list[ModelInfo]) -> ModelInfo:
    for m in models:
        if m.model_id == model_id:
            return m
    return ModelInfo(model_id, model_id)


# ---- voices (GET /v2/voices, docs read 2026-12-17) ----------------------------------------------------------
@dataclass(frozen=True)
class VoiceInfo:
    voice_id: str
    name: str
    category: str = ""            # premade | cloned | generated | professional | ...
    languages: tuple = ()          # verified_languages[].language; empty = unknown
    preview_url: str = ""


VOICES_KEY = "elevenlabs_voices"
VOICE_PAGE_SIZE = 100              # the documented maximum
MAX_VOICE_PAGES = 20               # 2000 voices: a guard against a token that never ends


def parse_voices(data) -> tuple[list[VoiceInfo], str | None]:
    """One /v2/voices page -> (voices, next_page_token or None). Unknown / broken entries are skipped."""
    if not isinstance(data, dict):
        raise ValueError("voice list is not an object")
    out = []
    for v in data.get("voices") if isinstance(data.get("voices"), list) else []:
        if not isinstance(v, dict) or not isinstance(v.get("voice_id"), str) or not v["voice_id"]:
            continue
        langs = []
        for x in v.get("verified_languages") or []:
            lang = x.get("language") if isinstance(x, dict) else None
            if isinstance(lang, str) and lang and lang not in langs:
                langs.append(lang)
        out.append(VoiceInfo(v["voice_id"], str(v.get("name") or v["voice_id"]), str(v.get("category") or ""),
                             tuple(langs), v["preview_url"] if isinstance(v.get("preview_url"), str) else ""))
    token = data.get("next_page_token")
    more = data.get("has_more")
    return out, (token if isinstance(token, str) and token and more is not False else None)


def cached_voices(store=settings) -> list[VoiceInfo]:
    """Voices fetched last time (empty when never fetched: there is no sensible offline fallback for voices)."""
    raw = store.get(VOICES_KEY)
    try:
        return [VoiceInfo(v["voice_id"], v["name"], v.get("category", ""), tuple(v.get("languages", ())),
                          v.get("preview_url", "")) for v in raw]
    except (TypeError, KeyError, ValueError):
        return []


def store_voices(voices: list[VoiceInfo], store=settings) -> None:
    store.set(VOICES_KEY, [{"voice_id": v.voice_id, "name": v.name, "category": v.category,
                            "languages": list(v.languages), "preview_url": v.preview_url} for v in voices])


def valid_voice_id(text: str) -> bool:
    """ElevenLabs voice ids are short alphanumeric strings (20 chars today; not documented as fixed)."""
    return re.fullmatch(r"[A-Za-z0-9]{10,40}", (text or "").strip()) is not None


# Seen on the first live call (2026-12-17): a key restricted to text-to-speech answers 401 with
# detail.status "missing_permissions" and a message naming the permission (voices_read, models_read).
PERMISSION_HINT = ("This key may create speech but not read lists. In ElevenLabs (Developers -> API keys -> edit the "
                   "key) allow Voices: Read and Models: Read, or pick 'Enter voice ID...' in the Voice menu.")


def needs_permission(exc: "VoiceoverError") -> bool:
    return exc.status == 401 and "missing_permissions" in (exc.body or "")


def voice_label(v: VoiceInfo) -> str:
    """Dropdown text: 'Name · premade'. Ids stay out of sight; duplicates get a short id suffix (panel)."""
    return f"{v.name} · {v.category}" if v.category else v.name


# ---- API key -----------------------------------------------------------------------------------------
ENV_KEY = "ELEVENLABS_API_KEY"
MISSING_KEY = ("ElevenLabs API key not found. Create a key at elevenlabs.io and set it as the Windows User "
               f"environment variable {ENV_KEY}, then try again.")


def _registry_key() -> str | None:
    """The User environment as stored now: a key set after vfast started is not in os.environ yet."""
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            value, _ = winreg.QueryValueEx(k, ENV_KEY)
        return str(value).strip() or None
    except OSError:
        return None


def api_key(env=None, registry=_registry_key) -> str | None:
    """Never stored in a spec, settings.json or a log (D16)."""
    value = (os.environ if env is None else env).get(ENV_KEY, "").strip()
    return value or registry()


# ---- HTTP client -------------------------------------------------------------------------------------
API_BASE = "https://api.elevenlabs.io"


class VoiceoverError(Exception):
    def __init__(self, message: str, status: int = 0, body: str = ""):
        super().__init__(message)
        self.status, self.body = status, body


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    """-> (status, headers with lower-case names, body bytes). HTTP errors are answers, not exceptions."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, exc.read() or b""
    except (urllib.error.URLError, OSError) as exc:
        raise VoiceoverError(f"Cannot reach ElevenLabs: {getattr(exc, 'reason', exc)}") from exc


def _error_message(status: int, body: bytes) -> str:
    """The docs do not list the quota / bad-key codes, so the server's own words are shown as they are."""
    text = body.decode("utf-8", "replace")
    detail = None
    try:
        detail = json.loads(text).get("detail")
    except (ValueError, AttributeError):
        pass
    if isinstance(detail, dict):
        msg = detail.get("message") or detail.get("status") or json.dumps(detail)
    elif isinstance(detail, list):
        msg = "; ".join(str(d.get("msg", d)) if isinstance(d, dict) else str(d) for d in detail)
    elif isinstance(detail, str):
        msg = detail
    else:
        msg = text.strip()[:300] or "no details"
    return f"ElevenLabs error {status}: {msg}"


@dataclass
class Synthesis:
    audio: bytes
    speech_end: float | None      # end of the last character (alignment), None if not given
    request_id: str
    chars: int | None             # character-cost header


class ElevenLabsClient:
    def __init__(self, key: str, transport=urllib_transport, base: str = API_BASE, timeout: float = 120.0):
        if not key:
            raise VoiceoverError(MISSING_KEY)
        self._key, self._transport, self._base, self._timeout = key, transport, base.rstrip("/"), timeout

    def _call(self, method: str, path: str, query: dict | None = None, payload: dict | None = None):
        url = self._base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        headers = {"xi-api-key": self._key, "Accept": "application/json"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        status, rheaders, rbody = self._transport(method, url, headers, body, self._timeout)
        if status >= 400:
            raise VoiceoverError(_error_message(status, rbody), status, rbody.decode("utf-8", "replace"))
        return rheaders, rbody

    def list_models(self) -> list[ModelInfo]:
        _, body = self._call("GET", "/v1/models")
        try:
            return parse_models(json.loads(body))
        except ValueError as exc:
            raise VoiceoverError(f"Unexpected model list from ElevenLabs ({exc})") from exc

    def list_voices(self) -> list[VoiceInfo]:
        """Every voice the key can use (own, workspace, default), following next_page_token. The total count is
        not asked for (the docs: costly, use has_more)."""
        voices, token = [], None
        for _ in range(MAX_VOICE_PAGES):
            query = {"page_size": VOICE_PAGE_SIZE, "include_total_count": "false"}
            if token:
                query["next_page_token"] = token
            _, body = self._call("GET", "/v2/voices", query)
            try:
                page, token = parse_voices(json.loads(body))
            except ValueError as exc:
                raise VoiceoverError(f"Unexpected voice list from ElevenLabs ({exc})") from exc
            seen = {v.voice_id for v in voices}
            voices += [v for v in page if v.voice_id not in seen]
            if not token:
                break
        return voices

    def synthesize(self, voice_id: str, text: str, model_id: str, voice_settings: dict,
                   language_code: str | None = None, output_format: str = DEFAULT_FORMAT,
                   context: dict | None = None) -> Synthesis:
        """One cue. `context` = request_context(...) (previous/next text or request ids)."""
        if not voice_id:
            raise VoiceoverError("No voice selected.")
        payload = {"text": text, "model_id": model_id, "voice_settings": dict(voice_settings)}
        if language_code and accepts_language_code(model_id):
            payload["language_code"] = language_code
        for k, v in (context or {}).items():
            if v:
                payload[k] = v
        headers, body = self._call("POST", f"/v1/text-to-speech/{urllib.parse.quote(voice_id, safe='')}"
                                           "/with-timestamps", {"output_format": output_format}, payload)
        try:
            data = json.loads(body)
            audio = base64.b64decode(data["audio_base64"])
        except (ValueError, KeyError, TypeError) as exc:
            raise VoiceoverError(f"Unexpected answer from ElevenLabs ({exc})") from exc
        if not audio:
            raise VoiceoverError("ElevenLabs returned no audio.")
        speech_end = None
        for key in ("alignment", "normalized_alignment"):
            ends = (data.get(key) or {}).get("character_end_times_seconds") if isinstance(data.get(key), dict) else None
            if ends:
                speech_end = float(ends[-1])
                break
        cost = headers.get("character-cost")
        return Synthesis(audio, speech_end, headers.get("request-id", ""),
                         int(cost) if cost and str(cost).isdigit() else None)


# ---- cache / clip state -------------------------------------------------------------------------------
def cue_hash(text: str, spec: dict) -> str:
    """Everything that changes the audio. Switching model and back finds the old clip again (D2, D21)."""
    model = spec.get("model_id", "")
    key = {"v": HASH_VERSION, "text": (text or "").strip(), "voice": spec.get("voice_id", ""), "model": model,
           "settings": spec.get("voice_settings") or {},
           "language": spec.get("language_code", "") if accepts_language_code(model) else "",
           "format": spec.get("output_format", DEFAULT_FORMAT), "normalization": "auto", "seed": None}
    return hashlib.sha256(json.dumps(key, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]


class VoiceHome(str):
    """The video's path, with another folder for its clips and takes. Everything here takes the video only to find that
    folder, so the vfast Editor keeps its takes apart from this panel's (both name them by cue id)."""
    folder: str

    def __new__(cls, video: str, folder: str):
        self = super().__new__(cls, video)
        self.folder = folder
        return self


def cache_dir(video: str) -> str:
    return getattr(video, "folder", None) or os.path.splitext(video)[0] + ".voiceover"


def _ext(output_format: str) -> str:
    return ".wav" if output_format.startswith("wav_") else ".mp3"


def text_hash(text: str) -> str:
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()[:16]


def rec_dir(video: str) -> str:
    return os.path.join(cache_dir(video), REC_FOLDER)


def chosen_take(cue: dict) -> dict | None:
    tid = cue.get("take")
    return next((t for t in cue.get("takes") or [] if t.get("id") == tid), None) if tid else None


def script_changed(cue: dict) -> bool:
    """The chosen take was recorded from another text. The take is still used (Q2): the recording is the truth,
    the text was its script."""
    t = chosen_take(cue)
    return bool(t and t.get("text_hash") and t["text_hash"] != text_hash(cue.get("text", "")))


def active_clip(cue: dict, spec: dict) -> dict | None:
    """The audio this video's engine uses for the cue: the chosen take (recorded) or the TTS clip."""
    return chosen_take(cue) if spec.get("engine") == "recorded" else cue.get("clip")


def clip_path(cue: dict, spec: dict, video: str) -> str | None:
    clip = active_clip(cue, spec)
    if not clip:
        return None
    folder = rec_dir(video) if spec.get("engine") == "recorded" else cache_dir(video)
    return os.path.join(folder, clip["file"])


def clip_state(cue: dict, spec: dict, video: str) -> str:
    """none (never generated / recorded) | ok | stale (TTS: text/voice/model/settings changed since) |
    missing (file gone). A take is never stale (see script_changed)."""
    if spec.get("engine") == "recorded":
        path = clip_path(cue, spec, video)
        if path is None:
            return "none"
        return "ok" if os.path.isfile(path) else "missing"
    clip = cue.get("clip")
    if not clip:
        return "none"
    if not os.path.isfile(os.path.join(cache_dir(video), clip["file"])):
        return "missing"
    return "ok" if clip["hash"] == cue_hash(cue.get("text", ""), spec) else "stale"


def request_context(cues: list[dict], i: int, spec: dict, video: str) -> dict:
    """previous/next text for prosody continuity; request ids instead when the neighbour's clip is current
    and made with the SAME model (the docs: best with the same model; ids win over text when both are sent).
    Max 3 ids each side (API limit)."""
    ctx = {}
    model = spec.get("model_id", "")

    def ids(seq):
        out = []
        for c in seq:
            clip = c.get("clip")
            if not (c.get("text") or "").strip():
                continue
            if (clip and clip.get("request_id") and clip.get("model_id") == model
                    and clip_state(c, spec, video) == "ok"):
                out.append(clip["request_id"])
                if len(out) == 3:
                    break
            else:
                break                      # ids must be contiguous neighbours
        return out

    before = [c for c in cues[:i] if (c.get("text") or "").strip()]
    after = [c for c in cues[i + 1:] if (c.get("text") or "").strip()]
    if before:
        ctx["previous_text"] = before[-1]["text"].strip()
        prev_ids = ids(reversed(before))
        if prev_ids:
            ctx["previous_request_ids"] = list(reversed(prev_ids))
    if after:
        ctx["next_text"] = after[0]["text"].strip()
        next_ids = ids(after)
        if next_ids:
            ctx["next_request_ids"] = next_ids
    return ctx


def audio_duration(path: str) -> float:
    try:
        out = subprocess.check_output([ffprobe_path(), "-v", "error", "-show_entries", "format=duration",
                                       "-of", "csv=p=0", path], text=True, stderr=subprocess.DEVNULL,
                                      creationflags=_CREATE_NO_WINDOW)
        return float(out.strip() or 0.0)
    except (subprocess.CalledProcessError, OSError, ValueError):
        return 0.0


def generate_clip(client: ElevenLabsClient | None, video: str, spec: dict, index: int,
                  probe=audio_duration, log=print) -> dict:
    """The clip dict for cue `index` (does not change `spec`). A file already in the cache for the same hash is
    reused without an API call (D2). `client` may be None when only cache hits are expected."""
    return produce_clip(client, video, spec, index, probe, log)[0]


def cached_file(text: str, spec: dict, video: str) -> str:
    """Where the clip for this text + the spec's voice settings is (or would be) cached."""
    return os.path.join(cache_dir(video), cue_hash((text or "").strip(), spec)
                        + _ext(spec.get("output_format", DEFAULT_FORMAT)))


def produce_clip(client: ElevenLabsClient | None, video: str, spec: dict, index: int,
                 probe=audio_duration, log=print) -> tuple[dict, bool]:
    """(clip, fresh). fresh = the audio came from the API just now (only those calibrate words/s and cost
    credits); a cache hit is never fresh."""
    cues = spec["cues"]
    cue = cues[index]
    text = (cue.get("text") or "").strip()
    if not text:
        raise VoiceoverError(f"Cue {index + 1} has no text.")
    h = cue_hash(text, spec)
    folder = cache_dir(video)
    name = h + _ext(spec.get("output_format", DEFAULT_FORMAT))
    path = os.path.join(folder, name)
    old = cue.get("clip") or {}
    if os.path.isfile(path):
        if old.get("hash") == h and old.get("file") == name:
            return dict(old), False
        dur = probe(path)
        log(f"[Voiceover] Cue {index + 1}: reused cached clip.")
        return {"hash": h, "file": name, "duration": dur, "speech_end": dur, "request_id": "",
                "model_id": spec.get("model_id", ""), "chars": 0}, False
    if client is None:
        raise VoiceoverError(MISSING_KEY)
    log(f"[Voiceover] Cue {index + 1}: generating ({len(text)} chars)...")
    res = client.synthesize(spec.get("voice_id", ""), text, spec.get("model_id", DEFAULT_MODEL),
                            spec.get("voice_settings") or DEFAULT_VOICE_SETTINGS, spec.get("language_code"),
                            spec.get("output_format", DEFAULT_FORMAT), request_context(cues, index, spec, video))
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(res.audio)
    os.replace(tmp, path)
    dur = probe(path)
    speech_end = res.speech_end if res.speech_end is not None else dur
    cost = f", cost {res.chars} credits" if res.chars is not None else ""
    log(f"[Voiceover] Cue {index + 1}: done ({dur:.1f} s{cost}).")
    return {"hash": h, "file": name, "duration": dur, "speech_end": min(speech_end, dur) if dur else speech_end,
            "request_id": res.request_id, "model_id": spec.get("model_id", ""),
            "chars": res.chars if res.chars is not None else len(text)}, True


def pending_chars(spec: dict, video: str) -> tuple[int, int]:
    """(characters, cues) that 'Generate changed' would send: cues with text whose clip is not current."""
    chars = n = 0
    if spec.get("engine") == "recorded":
        return 0, 0
    for c in spec.get("cues") or []:
        text = (c.get("text") or "").strip()
        if text and clip_state(c, spec, video) != "ok" and not os.path.isfile(cached_file(text, spec, video)):
            chars += len(text)
            n += 1
    return chars, n


# ---- generate run (phase 4b): what to do, then do it in order ------------------------------------------------
CONFIRM_CUES = 1          # ask first when more than this many cues go to the API ...
CONFIRM_CHARS = 500       # ... or more than this many characters (D8)


@dataclass
class GenPlan:
    send: list[str] = field(default_factory=list)       # cue ids that need an API call
    reuse: list[str] = field(default_factory=list)      # cue ids whose clip is already cached: attached for free
    too_long: list[tuple[int, int, int]] = field(default_factory=list)   # (cue number, chars, model limit)
    numbers: dict = field(default_factory=dict)          # cue id -> cue number (1-based) at planning time
    chars: int = 0                                       # characters that will be sent
    model: ModelInfo | None = None

    @property
    def order(self) -> list[str]:
        """Cue order (by start): a cue made later in the run can stitch to the ones made before it."""
        todo = set(self.send) | set(self.reuse)
        return [cid for cid in self.numbers if cid in todo]

    @property
    def needs_confirm(self) -> bool:
        return len(self.send) > CONFIRM_CUES or self.chars > CONFIRM_CHARS

    @property
    def empty(self) -> bool:
        return not self.send and not self.reuse


def generation_plan(spec: dict, video: str, models: list[ModelInfo], ids: list[str] | None = None) -> GenPlan:
    """Which cues 'Generate changed' (ids None) or 'Generate cue' (ids = [one]) handles: text present, clip not
    current. Cues over the model's character limit are reported and never sent."""
    info = model_info(spec.get("model_id", ""), models)
    plan = GenPlan(model=info)
    for i, c in enumerate(spec.get("cues") or []):
        plan.numbers[c["id"]] = i + 1
        if spec.get("engine") == "recorded":
            continue                       # takes are recorded, never sent anywhere
        if ids is not None and c["id"] not in ids:
            continue
        text = (c.get("text") or "").strip()
        if not text or clip_state(c, spec, video) == "ok":
            continue
        if os.path.isfile(cached_file(text, spec, video)):
            plan.reuse.append(c["id"])
        elif info.max_chars and len(text) > info.max_chars:
            plan.too_long.append((i + 1, len(text), info.max_chars))
        else:
            plan.send.append(c["id"])
            plan.chars += len(text)
    return plan


def confirm_text(plan: GenPlan) -> str:
    """The question before a run that sends more than one cue or more than CONFIRM_CHARS characters."""
    m = plan.model or ModelInfo("", "?")
    n = len(plan.send)
    lines = [f"Generate {n} cue{'s' if n != 1 else ''} ({plan.chars} characters) with {m.name}?"]
    if m.cost_multiplier is not None:
        lines.append(f"Cost multiplier x{m.cost_multiplier:g}: about {round(plan.chars * m.cost_multiplier)} "
                     "credits.")
    else:
        lines.append("Cost multiplier unknown (the model list could not be fetched).")
    lines.append("ElevenLabs counts the cost itself; the real cost of each cue is written to the log.")
    if plan.reuse:
        lines.append(f"{len(plan.reuse)} more cue(s) reuse cached clips (free).")
    return "\n".join(lines)


@dataclass
class GenResult:
    done: int = 0             # clips attached (fresh + reused)
    fresh: int = 0
    stopped: bool = False
    error: str | None = None


def run_generation(client: ElevenLabsClient | None, video: str, spec: dict, plan: GenPlan,
                   should_stop=lambda: False, emit=lambda cue_id, clip, fresh, text: None,
                   log=print, probe=audio_duration) -> GenResult:
    """Make the planned clips one after another (no concurrency: the API limits it per account) on a COPY of the
    spec taken now; each clip goes into that copy so the next cue can stitch to it (request ids), and out through
    `emit(cue id, clip, fresh, text it was made from)` - the caller writes it into the live spec BY ID.
    Stops between cues when `should_stop()` says so, and at the first error (cost control: a bad key or an empty
    quota would fail every following cue too). A request already sent cannot be taken back."""
    snap = json.loads(json.dumps(spec))
    res = GenResult()
    for cid in plan.order:
        if should_stop():
            res.stopped = True
            log(f"[Voiceover] Stopped: {res.done} of {len(plan.order)} cue(s) done.")
            break
        i = cue_index(snap["cues"], cid)
        if i is None:
            continue
        try:
            clip, fresh = produce_clip(client, video, snap, i, probe, log)
        except VoiceoverError as exc:
            res.error = str(exc)
            log(f"[Voiceover] Cue {i + 1}: {exc}")
            log(f"[Voiceover] Generate stopped after the error: {res.done} of {len(plan.order)} cue(s) done.")
            break
        except OSError as exc:
            res.error = f"cannot write the clip ({exc})"
            log(f"[Voiceover] Cue {i + 1}: {res.error}")
            break
        snap["cues"][i]["clip"] = clip
        res.done += 1
        res.fresh += int(fresh)
        emit(cid, clip, fresh, snap["cues"][i]["text"])
    return res


# ---- editing helpers for the panel (pure: they return new cue lists, the panel hands them to session.update) --
STATE_WORDS = {"none": "not generated", "ok": "generated", "stale": "stale", "missing": "missing"}
REC_STATE_WORDS = {"none": "not recorded", "ok": "recorded", "missing": "take missing"}


def fmt_time(seconds: float) -> str:
    """The entry-field format (00:01:02.500); 0 is written out, never ''."""
    from core.media import format_duration
    return format_duration(seconds) if seconds > 0 else "00:00:00.000"


def short_time(seconds: float | None) -> str:
    """Compact list format: 1:02.5 / 1:02:03.5; '' for None."""
    if seconds is None:
        return ""
    t = round(max(seconds, 0.0), 1)
    hh, rem = divmod(t, 3600)
    mm, ss = divmod(rem, 60)
    return f"{int(hh)}:{int(mm):02d}:{ss:04.1f}" if hh else f"{int(mm)}:{ss:04.1f}"


def cue_index(cues: list[dict], cue_id: str | None) -> int | None:
    for i, c in enumerate(cues):
        if c.get("id") == cue_id:
            return i
    return None


def _sorted(cues: list[dict]) -> list[dict]:
    return sorted(cues, key=_start_key)


def add_cue_at(cues: list[dict], seconds: float, text: str = "") -> tuple[list[dict], str]:
    """(new sorted cue list, id of the new cue). Refused (ValueError) at MAX_CUES."""
    if len(cues) >= MAX_CUES:
        raise ValueError(f"at most {MAX_CUES} cues")
    out = [dict(c) for c in cues]
    cid = next_cue_id(out)
    out.append(new_cue(cid, fmt_time(seconds), text))
    return _sorted(out), cid


def with_cue(cues: list[dict], cue_id: str, **changes) -> list[dict]:
    """Copy with one cue changed (start/end/text). A suggested cue the user touches becomes 'edited' (D15)."""
    out = []
    for c in cues:
        c = dict(c)
        if c.get("id") == cue_id:
            c.update(changes)
            if c.get("origin") == "suggested":
                c["edited"] = True
        out.append(c)
    return _sorted(out)


def without_cue(cues: list[dict], cue_id: str) -> list[dict]:
    return [dict(c) for c in cues if c.get("id") != cue_id]


# ---- takes (recorded engine): pure, they return new cue lists; files are made by core/vo_record.py -------------
def next_take_id(cue: dict) -> str:
    n = 0
    for t in cue.get("takes") or []:
        m = re.fullmatch(r"t(\d+)", str(t.get("id", "")))
        if m:
            n = max(n, int(m.group(1)))
    return f"t{n + 1}"


def take_file_name(cue_id: str, take_id: str) -> str:
    return f"{cue_id}-{take_id}.flac"


def can_add_take(cue: dict) -> bool:
    return len(cue.get("takes") or []) < MAX_TAKES


def with_take(cues: list[dict], cue_id: str, take: dict) -> list[dict]:
    """Copy with `take` appended to the cue and chosen. Refused (ValueError) when the cue has MAX_TAKES takes:
    recordings are never deleted to make room."""
    out = []
    for c in cues:
        c = dict(c)
        if c.get("id") == cue_id:
            if not can_add_take(c):
                raise ValueError(f"at most {MAX_TAKES} takes per cue - delete one first")
            c["takes"] = list(c.get("takes") or []) + [dict(take)]
            c["take"] = take["id"]
        out.append(c)
    return out


def choosing_take(cues: list[dict], cue_id: str, take_id: str) -> list[dict]:
    """Copy with another take chosen ('' = none)."""
    out = []
    for c in cues:
        c = dict(c)
        if c.get("id") == cue_id and (take_id == "" or any(t["id"] == take_id for t in c.get("takes") or [])):
            c["take"] = take_id
        out.append(c)
    return out


def without_take(cues: list[dict], cue_id: str, take_id: str) -> tuple[list[dict], str | None]:
    """(copy without the take, its file name to delete or None). When the chosen take goes, the newest remaining
    one is chosen."""
    out, gone = [], None
    for c in cues:
        c = dict(c)
        if c.get("id") == cue_id:
            keep = [t for t in c.get("takes") or [] if t["id"] != take_id]
            if len(keep) != len(c.get("takes") or []):
                gone = next(t["file"] for t in c["takes"] if t["id"] == take_id)
                c["takes"] = keep
                if c.get("take") == take_id:
                    c["take"] = keep[-1]["id"] if keep else ""
        out.append(c)
    return out, gone


def next_unrecorded(spec: dict, video: str, after_id: str | None = None) -> str | None:
    """Id of the first cue after `after_id` (wrapping round) that has text and no usable take: 'Record next'."""
    cues = spec.get("cues") or []
    if not cues:
        return None
    start = cue_index(cues, after_id)
    order = cues[start + 1:] + cues[:start + 1] if start is not None else cues
    for c in order:
        if (c.get("text") or "").strip() and clip_state(c, dict(spec, engine="recorded"), video) != "ok":
            return c["id"]
    return None


def cue_budget(spec: dict, i: int, video: str | None, total: float, rate: float) -> Budget:
    """The live budget of cue i: measured speech length when its clip is current, else the estimate."""
    cues = spec.get("cues") or []
    c = cues[i]
    slot = cue_slot(cues, i, total, spec.get("breath", DEFAULT_BREATH))
    return text_budget(c.get("text", ""), None if slot is None else slot[1] - slot[0], rate, spec_speed(spec),
                       measured_seconds(c, spec, video))


def measured_seconds(cue: dict, spec: dict, video: str | None) -> float | None:
    """Speech length of the cue's current audio (clip or chosen take), None when there is none."""
    if not video or clip_state(cue, spec, video) != "ok":
        return None
    clip = active_clip(cue, spec)
    return clip.get("speech_end") or clip.get("duration")


@dataclass
class CueRow:
    number: int
    start: str           # short form, or the raw text when it is not a valid time
    slot: str            # "12.5s" / ""
    text: str            # one line, ellipsized
    budget: str          # "26/31 · 84 %" / "measured 84 %" / "no slot"
    status: str          # words, never colour alone (D19)
    level: str           # ok | tight | over | empty | no_slot (row tint key)
    chars: int = 0
    pending: bool = False   # 'Generate changed' would send it (text, clip not current, no cached file)
    cached: bool = False    # clip not current, but a cached file for this text exists (attached for free)


def _one_line(text: str, limit: int = 70) -> str:
    s = " ".join((text or "").split())
    return s if len(s) <= limit else s[:limit - 1] + "…"


def cue_row(spec: dict, i: int, video: str | None, total: float, rate: float) -> CueRow:
    """The list row of cue i (also used alone, for the cue being typed in)."""
    c = (spec.get("cues") or [])[i]
    b = cue_budget(spec, i, video, total, rate)
    start = time_or_none(c.get("start", ""))
    text = (c.get("text") or "").strip()
    if b.slot is None or b.ratio is None:     # bad start, or a zero slot (next cue closer than `breath`)
        budget = "no slot" if text else ""
    elif b.status == "empty":
        budget = f"0/{b.allowed_words}"
    elif b.measured:
        budget = f"measured {round(b.ratio * 100)} %"
    else:
        budget = f"{b.words}/{b.allowed_words} · {round(b.ratio * 100)} %"
    state = clip_state(c, spec, video) if video else "none"
    if spec.get("engine") == "recorded":
        cached = False
        if c.get("origin") == "suggested" and not c.get("edited") and state != "ok":
            status = "suggested"
        elif state == "ok":
            status = REC_STATE_WORDS["ok"] + (" · script changed" if script_changed(c) else "")
        elif not text:
            status = "no text"
        else:
            status = REC_STATE_WORDS[state]
        pending = bool(text and video and state != "ok")      # = still to record
    else:
        cached = bool(text and video and state != "ok" and os.path.isfile(cached_file(text, spec, video)))
        if c.get("origin") == "suggested" and not c.get("edited"):
            status = "suggested"
        elif not text:
            status = "no text"
        elif cached:
            status = "cached"          # a clip for exactly this text exists: Generate attaches it for free
        else:
            status = STATE_WORDS[state]
        pending = bool(text and video and state != "ok" and not cached)
    if b.status in ("over", "tight"):
        status = f"{b.status} · {status}"
    return CueRow(i + 1, short_time(start) if start is not None else (c.get("start") or "?"),
                  f"{b.slot:.1f}s" if start is not None else "", _one_line(c.get("text", "")),
                  budget, status, b.status, len(text), pending, cached)


def cue_rows(spec: dict, video: str | None, total: float, rate: float) -> list[CueRow]:
    return [cue_row(spec, i, video, total, rate) for i in range(len(spec.get("cues") or []))]


def summary(spec: dict, video: str | None, total: float, rate: float, rows: list[CueRow] | None = None) -> str:
    """Top-bar line: '4 cues · 1 over · 612 chars · 2 to generate'. Pass `rows` when they are computed anyway."""
    cues = spec.get("cues") or []
    if not cues:
        return "No cues yet"
    rows = rows if rows is not None else cue_rows(spec, video, total, rate)
    over = sum(1 for r in rows if r.level == "over")
    parts = [f"{len(cues)} cue{'s' if len(cues) != 1 else ''}"]
    if over:
        parts.append(f"{over} over")
    parts.append(f"{sum(r.chars for r in rows)} chars")
    pending = sum(1 for r in rows if r.pending)
    if pending:
        parts.append(f"{pending} to {'record' if spec.get('engine') == 'recorded' else 'generate'}")
    cached = sum(1 for r in rows if r.cached)
    if cached:
        parts.append(f"{cached} cached")
    return " · ".join(parts)


# ---- validation ----------------------------------------------------------------------------------------
def validate(spec: dict, current: dict, video: str | None = None) -> list[Issue]:
    issues = source_changed(spec, current)
    dur = current.get("duration") or 0.0
    cues = spec.get("cues") or []
    for i, c in enumerate(cues):
        if not c.get("start"):
            continue
        s = time_or_none(c["start"])
        if s is None:
            issues.append(Issue("bad_time", f"Cue {i + 1}: waktu mulai tidak valid ({c['start']}).", i))
            continue
        if dur > 0 and s >= dur:
            issues.append(Issue("cue_out_of_range", f"Cue {i + 1}: mulai di {c['start']}, setelah video berakhir "
                                                    f"({dur:.1f}s).", i))
        if c.get("end"):
            e = time_or_none(c["end"])
            if e is None or e <= s:
                issues.append(Issue("bad_range", f"Cue {i + 1}: akhir tidak setelah mulai.", i))
        spoken = measured_seconds(c, spec, video)
        if spoken is not None:
            nxt = next((time_or_none(x.get("start", "")) for x in cues[i + 1:] if time_or_none(x.get("start", "")) is not None), None)
            end = s + spoken
            if nxt is not None and end > nxt + 0.01:
                issues.append(Issue("cue_overlap", f"Cue {i + 1}: suara ({end - s:.1f}s) masih berjalan saat cue "
                                                   f"berikutnya mulai (tumpang {end - nxt:.1f}s).", i))
    return issues


class VoiceoverSession(SpecSession):
    def __init__(self, schedule, cancel, **kw):
        super().__init__(SCHEMA, schedule, cancel, **kw)

    def revalidate(self) -> list[Issue]:
        self.issues = ([] if self.video is None or self.current is None
                       else validate(self.spec, self.current, self.video))
        return self.issues


# ---- mixer / render -------------------------------------------------------------------------------------
MIX_RATE = 44100


@dataclass
class Placement:
    path: str
    start: float
    duration: float = 0.0       # the clip's length (0 = unknown); the render does not need it, the preview does


@dataclass
class MixPlan:
    placements: list[Placement] = field(default_factory=list)
    skipped: list[tuple[int, str]] = field(default_factory=list)   # (cue index, reason)


def mix_plan(spec: dict, video: str, total: float) -> MixPlan:
    """Which clips go into the render. Only current clips: a stale clip (text changed after generating) would
    put words in the video that are not in the editor, so it is skipped and reported, never used silently."""
    plan = MixPlan()
    recorded = spec.get("engine") == "recorded"
    for i, c in enumerate(spec.get("cues") or []):
        state = clip_state(c, spec, video)
        if not (c.get("text") or "").strip() and not (recorded and state == "ok"):
            continue                       # a take is used even without text: the recording is the truth (Q2)
        start = time_or_none(c.get("start", ""))
        if state != "ok":
            plan.skipped.append((i, {"none": "not recorded" if recorded else "not generated",
                                     "stale": "text or voice changed since generating",
                                     "missing": "take file missing" if recorded else "clip file missing"}[state]))
        elif start is None:
            plan.skipped.append((i, "start time is not valid"))
        elif total > 0 and start >= total:
            plan.skipped.append((i, "starts after the video ends"))
        else:
            plan.placements.append(Placement(clip_path(c, spec, video), start,
                                             active_clip(c, spec).get("duration") or 0.0))
    return plan


# One timeline builder for the render AND the preview (they must sound the same). Clips are read with
# `amovie=<bare file name>` and the graph is read from a file (`-/filter_complex`), ffmpeg running inside the cache
# folder: the command line stays ~300 characters whatever the number of clips (one `-i <full path>` per clip
# overflowed Windows' 32767-character limit at roughly 150 clips with D:\dosenberarti paths). Cost is linear:
# clips that overlap form an "island" mixed with amix; islands and the silence between them are joined with concat
# (padding every clip to the full video length and mixing them all took 40 s for 100 clips on 55 min).
_SAFE_NAME = re.compile(r"[A-Za-z0-9._-]+")
GRAPH_SUFFIX = ".graph.txt"


@dataclass
class Segment:
    first: int                 # sample positions on the video timeline (absolute: no drift over many pieces)
    end: int
    clips: list = field(default_factory=list)   # [(clip path, offset in the segment, length)] in samples; [] = silence


def timeline_segments(placements: list[Placement], total: float, rate: int = MIX_RATE) -> list[Segment]:
    """Segments covering exactly 0..total. A clip plays for its duration (unknown duration: until the next clip
    starts); clips that overlap are mixed together in one segment (an overlap is a validation warning, never
    silently cut); everything is cut at the video end; clips starting at or after it are left out."""
    end_all = round(total * rate)
    ps = sorted((p for p in placements if 0 <= p.start < total), key=lambda p: p.start)
    starts = [round(p.start * rate) for p in ps]
    spans = []
    for k, p in enumerate(ps):
        nxt = starts[k + 1] if k + 1 < len(ps) else end_all
        stop = starts[k] + round(p.duration * rate) if p.duration > 0 else max(nxt, starts[k])
        stop = min(stop, end_all)
        if stop > starts[k]:
            spans.append((p.path, starts[k], stop))
    segs, pos, i = [], 0, 0
    while i < len(spans):
        first, end = spans[i][1], spans[i][2]
        group = [spans[i]]
        i += 1
        while i < len(spans) and spans[i][1] < end:
            group.append(spans[i])
            end = max(end, spans[i][2])
            i += 1
        if first > pos:
            segs.append(Segment(pos, first))
        segs.append(Segment(first, end, [(path, a - first, b - a) for path, a, b in group]))
        pos = end
    if end_all > pos:
        segs.append(Segment(pos, end_all))
    return segs


def _bare(path: str) -> str:
    name = os.path.basename(path)
    if not _SAFE_NAME.fullmatch(name):
        raise ValueError(f"unexpected clip file name {name!r}")
    return name


def timeline_graph(segs: list[Segment], rate: int = MIX_RATE, layout: str = "stereo",
                   sample_fmt: str = "fltp") -> str:
    """concat of silence / single clips / amix islands, each trimmed to its exact sample count -> [aout]."""
    fmt = f"aformat=sample_fmts={sample_fmt}:sample_rates={rate}:channel_layouts={layout}"
    parts, labels = [], []
    for k, seg in enumerate(segs):
        n = seg.end - seg.first
        if n <= 0:
            continue
        if not seg.clips:
            parts.append(f"anullsrc=r={rate}:cl={layout},{fmt},atrim=end_sample={n}[s{k}]")
        else:
            ins = []
            for m, (path, off, length) in enumerate(seg.clips):
                delay = f",adelay=delays={off}S:all=1" if off else ""
                parts.append(f"amovie={_bare(path)},asetpts=PTS-STARTPTS,aresample={rate},{fmt},"
                             f"atrim=end_sample={length}{delay}[s{k}c{m}]")
                ins.append(f"[s{k}c{m}]")
            mix = (ins[0] if len(ins) == 1 else
                   f"{''.join(ins)}amix=inputs={len(ins)}:duration=longest:dropout_transition=0:normalize=0,")
            parts.append(f"{mix}apad=whole_len={n},atrim=end_sample={n},{fmt}[s{k}]")
        labels.append(f"[s{k}]")
    if not labels:
        raise ValueError("nothing to place")
    parts.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1[aout]")
    return ";\n".join(parts)


def clip_folder(placements: list[Placement]) -> str:
    """All clips live in one cache folder (mix_plan); ffmpeg runs there so the graph can use bare names."""
    folders = {os.path.normcase(os.path.dirname(os.path.abspath(p.path))) for p in placements}
    if len(folders) != 1:
        raise ValueError("clips must all be in the cache folder")
    return os.path.dirname(os.path.abspath(placements[0].path))


CHUNK_SEGMENTS = 60         # segments per ffmpeg run: one graph with hundreds of sources slows down more than
                            # linearly (measured: 100 clips / 55 min 3 s, 500 clips 39 s in one graph)


def _run_ffmpeg(args: list[str], cwd: str, what: str) -> None:
    r = subprocess.run([ffmpeg_path(), "-v", "error", "-y", *args], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=_CREATE_NO_WINDOW)
    if r.returncode != 0:
        raise VoiceoverError(f"{what} failed: {(r.stderr or '').strip()[-300:]}")


def build_timeline_audio(placements: list[Placement], total: float, out: str, rate: int = MIX_RATE,
                         progress=None) -> None:
    """The whole voice track (mono FLAC, exactly `total` long) -> `out`. Built in chunks of CHUNK_SEGMENTS segments
    (each its own ffmpeg run, cut on sample-exact segment borders), then joined losslessly by the concat demuxer.
    `progress(done, chunks)` after each chunk. Raises VoiceoverError."""
    if not placements or total <= 0:
        raise VoiceoverError("No generated clips to place.")
    try:
        folder = clip_folder(placements)
        segs = timeline_segments(placements, total, rate)
    except ValueError as exc:
        raise VoiceoverError(str(exc)) from exc
    chunks = [segs[i:i + CHUNK_SEGMENTS] for i in range(0, len(segs), CHUNK_SEGMENTS)]
    tag = f"tmp-{os.getpid()}-{id(segs):x}"
    made = []
    try:
        for k, chunk in enumerate(chunks):
            graph, part = f"{tag}-{k}{GRAPH_SUFFIX}", f"{tag}-{k}.flac"
            made += [graph, part]
            with open(os.path.join(folder, graph), "w", encoding="utf-8") as f:
                f.write(timeline_graph(chunk, rate, "mono", "s16"))
            _run_ffmpeg(["-/filter_complex", graph, "-map", "[aout]", "-c:a", "flac", "-f", "flac", part], folder,
                        "Building the voice track")
            if progress:
                progress(k + 1, len(chunks))
        joined = f"{tag}-all.flac"
        made.append(joined)
        if len(chunks) == 1:
            os.replace(os.path.join(folder, f"{tag}-0.flac"), os.path.join(folder, joined))
        else:
            listing = f"{tag}-list.txt"
            made.append(listing)
            with open(os.path.join(folder, listing), "w", encoding="utf-8") as f:
                f.write("".join(f"file '{tag}-{k}.flac'\n" for k in range(len(chunks))))
            # re-encoded, not -c copy: copying FLAC packets through the concat demuxer kept only ~8 s of 70 (tested)
            _run_ffmpeg(["-f", "concat", "-safe", "0", "-i", listing, "-c:a", "flac", "-f", "flac", joined], folder,
                        "Joining the voice track")
        os.replace(os.path.join(folder, joined), out)
    except OSError as exc:
        raise VoiceoverError(f"Cannot write the voice track: {exc}") from exc
    finally:
        for name in made:
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def build_mix_command(video: str, audio: str, output: str) -> list[str]:
    """Video stream copied, audio = the voice track from build_timeline_audio (already exactly the video's length),
    encoded AAC stereo. No -shortest anywhere (D9); the original audio is not mapped (D22). Two inputs only, so
    the command line stays short whatever the number of clips."""
    cmd = [ffmpeg_path(), "-y", "-i", os.path.abspath(video), "-i", os.path.abspath(audio),
           "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ac", "2",
           "-ar", str(MIX_RATE)]
    if os.path.splitext(output)[1].lower() in (".mp4", ".mov", ".m4v"):
        cmd += ["-movflags", "+faststart"]
    cmd.append(os.path.abspath(output))
    return cmd


def default_output(video: str) -> str:
    base, ext = os.path.splitext(video)
    return f"{base}_vo{ext or '.mp4'}"


def skipped_lines(plan: MixPlan) -> list[str]:
    return [f"Cue {i + 1}: {why}" for i, why in plan.skipped]


def render(video: str, spec: dict, total: float, output: str, log=print, plan: MixPlan | None = None) -> bool:
    """`plan` = the mix_plan the caller already showed to the user (its skipped cues were reported then)."""
    if os.path.normcase(os.path.abspath(output)) == os.path.normcase(os.path.abspath(video)):
        log("[Voiceover] Output must not be the source video.")
        return False
    if plan is None:
        plan = mix_plan(spec, video, total)
        for line in skipped_lines(plan):
            log(f"[Voiceover] {line} - skipped.")
    if not plan.placements:
        log("[Voiceover] No generated cues to place.")
        return False
    audio = os.path.join(os.path.dirname(os.path.abspath(plan.placements[0].path)), f"render-{os.getpid()}.flac")
    ok = False
    try:
        log(f"[Voiceover] Building the voice track from {len(plan.placements)} clip(s)...")
        build_timeline_audio(plan.placements, total, audio,
                             progress=lambda k, n: n > 1 and log(f"[Voiceover] Voice track part {k} of {n}."))
        log("[Voiceover] Putting it on the video (video stream copied)...")
        proc = subprocess.Popen(build_mix_command(video, audio, output), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1, encoding="utf-8", errors="replace",
                                creationflags=_CREATE_NO_WINDOW)
        for line in proc.stdout:
            log(line.rstrip())
        proc.wait()
        proc.stdout.close()
        ok = proc.returncode == 0
    except (VoiceoverError, OSError) as exc:
        log(f"[Voiceover] {exc}")
    finally:
        try:
            os.remove(audio)
        except OSError:
            pass
    log("[Voiceover] Done." if ok else "[Voiceover] Failed.")
    return ok


# ---- synced preview in mpv (phase 4b, option B) -------------------------------------------------------------
# One audio file covering the whole video (silence + the current clips at their starts), added to the running
# mpv as ONE external audio track: mpv keeps it in sync through seeks by itself. Measured 2026-12-17: onsets exact
# (2.0001 s), also after a seek into the middle of a clip; swapping the track 23 ms. Built by the SAME timeline
# builder as the render (mono s16 here), from the clips the render would use (mix_plan: current clips), so the
# preview never speaks words that are no longer in the editor. 55 min / 100 clips: ~3 s.
PREVIEW_VERSION = 1
PREVIEW_RATE = 44100
PREVIEW_PREFIX = "preview-"
VO_TRACK_TITLE = "vfast voiceover"


def preview_signature(placements: list[Placement], total: float) -> str | None:
    """Changes whenever what the preview would sound like changes; None = nothing to play."""
    if not placements or total <= 0:
        return None
    key = [PREVIEW_VERSION, round(total * 1000)] + [
        (os.path.basename(p.path), round(p.start * 1000), round(p.duration * 1000)) for p in placements]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()[:16]


def preview_file(video: str, signature: str) -> str:
    return os.path.join(cache_dir(video), f"{PREVIEW_PREFIX}{signature}.flac")


def build_preview(video: str, placements: list[Placement], total: float) -> str:
    """The preview file for these placements (reused when it already exists). Raises VoiceoverError."""
    sig = preview_signature(placements, total)
    if sig is None:
        raise VoiceoverError("No generated clips to preview.")
    out = preview_file(video, sig)
    if os.path.isfile(out):
        return out
    part = out + ".part"
    try:
        build_timeline_audio(placements, total, part, PREVIEW_RATE)
        os.replace(part, out)
    except OSError as exc:
        raise VoiceoverError(f"Preview could not be built: {exc}") from exc
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    return out


def clean_previews(video: str, keep: str | None) -> None:
    """Old preview files go (one still open in mpv cannot be removed on Windows: it goes next time)."""
    folder = cache_dir(video)
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        path = os.path.join(folder, name)
        if name.startswith(PREVIEW_PREFIX) and (keep is None or os.path.normcase(path) != os.path.normcase(keep)):
            try:
                os.remove(path)
            except OSError:
                pass


def apply_player_audio(send, query, path: str | None, hear_original: bool) -> bool:
    """Put the running mpv into the wanted audio state over IPC: our preview track present (only the newest one),
    and either the original track playing (hear_original), our track playing, or nothing (muted).
    `send(command) -> reply`, `query(property) -> value` (core.mpv_ipc with the pipe bound). False = mpv did not
    answer (not ready yet): try again."""
    tracks = query("track-list")
    if not isinstance(tracks, list):
        return False

    def ours(ts):
        return [t for t in ts if t.get("type") == "audio" and t.get("title") == VO_TRACK_TITLE]

    keep = None
    for t in ours(tracks):
        same = path and os.path.normcase(os.path.abspath(t.get("external-filename") or "")) == \
            os.path.normcase(os.path.abspath(path))
        if same and keep is None:
            keep = t
        else:
            send(["audio-remove", t["id"]])
    if path and keep is None:
        send(["audio-add", path, "auto", VO_TRACK_TITLE])
        tracks = query("track-list")
        if not isinstance(tracks, list):
            return False
        keep = next(iter(ours(tracks)), None)
    original = next((t for t in tracks if t.get("type") == "audio" and not t.get("external")), None)
    if hear_original and original:
        aid, mute = original["id"], False
    elif not hear_original and keep:
        aid, mute = keep["id"], False
    else:
        aid, mute = (original["id"] if original else "no"), True
    send(["set_property", "aid", aid])
    send(["set_property", "mute", mute])
    return True
