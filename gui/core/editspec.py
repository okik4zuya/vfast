"""Version 1 of vfast Editor's edit file: ranges to remove and to speed up, everything in SOURCE time. It is only read here, to
become version 2 (core/clipspec.py `convert`); also what both versions share: warnings, the voice folder, a cue's length.

    {"version": 1,
     "remove": [{"id": "r1", "start": "00:00:28.000", "end": "00:00:40.000"}], "fast": [{"id": "f1", ...}],
     "fast_factor": "3", "fast_audio": "mute" | "keep",
     "overlay": [{"id": "o1", "type": "text" | "blur" | "image", "start": .., "end": .., keys of core/overlay.py}],
     "voice": {the voiceover spec: engine, voice_id, ..., cues}, "original": "mute" | "keep", "source": {...}}
"""
import os
import re
from dataclasses import dataclass

from core import voiceover as vo
from core.cut import FACTOR_MAX, FACTOR_MIN, plan_segments
from core.overlay import effect_problem
from core.overlayspec import clean_effect
from core.segspec import DEFAULT_FACTOR, MAX_ROWS, _factor_text, _source
from core.sidecar import stem
from core.timemap import TimeMap

SPEC_VERSION = 1
SUFFIX = ".edit.json"
OVERLAY_TYPES = ("text", "blur", "image")
MAX_OVERLAYS = 500
VOICE_KEYS = ("engine", "voice_id", "voice_name", "model_id", "voice_settings", "language_code", "output_format",
              "breath", "recording", "cues")
PREFIX = {"remove": "r", "fast": "f", "overlay": "o", "voice": "c"}
MIN_LENGTH = 0.1          # s, of any block


def work_dir(video: str) -> str:
    return stem(video) + ".edit"


def voice_home(video: str) -> vo.VoiceHome:
    return vo.VoiceHome(video, os.path.join(work_dir(video), "voice"))


# ---- spec -----------------------------------------------------------------------------------------------
def default_voice() -> dict:
    d = vo.default_spec()
    return dict({k: d[k] for k in VOICE_KEYS}, engine="recorded")


def default_edit() -> dict:
    return {"version": SPEC_VERSION, "remove": [], "fast": [], "fast_factor": DEFAULT_FACTOR, "fast_audio": "mute",
            "overlay": [], "voice": default_voice(), "original": "mute", "source": None}


def next_id(rows: list[dict], track: str) -> str:
    p = PREFIX[track]
    n = max([int(m.group(1)) for r in rows if (m := re.fullmatch(p + r"(\d+)", str(r.get("id", ""))))], default=0)
    return f"{p}{n + 1}"


def _ids(rows: list[dict], track: str) -> list[dict]:
    seen = set()
    for r in rows:
        if not re.fullmatch(PREFIX[track] + r"\d+", str(r.get("id", ""))) or r["id"] in seen:
            r["id"] = ""
        seen.add(r["id"])
    for r in rows:
        r["id"] = r["id"] or next_id(rows, track)
    return rows


def _ranges(raw, track: str, warnings: list[str]) -> list[dict]:
    out = []
    for i, r in enumerate(raw if isinstance(raw, list) else []):
        if len(out) >= MAX_ROWS:
            warnings.append(f"{track}: only the first {MAX_ROWS} are used")
            break
        if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("start", "end")):
            out.append({"id": r.get("id", ""), "start": r["start"].strip(), "end": r["end"].strip()})
        else:
            warnings.append(f"{track} {i + 1} left out: not a range")
    return _ids(out, track)


def sanitize_edit(raw) -> tuple[dict, list[str]]:
    spec, warnings = default_edit(), []
    if not isinstance(raw, dict):
        return spec, ["the edit file is not an object, starting empty"]
    spec["remove"] = _ranges(raw.get("remove"), "remove", warnings)
    spec["fast"] = _ranges(raw.get("fast"), "fast", warnings)
    spec["fast_factor"] = _factor_text(raw.get("fast_factor"), warnings)
    for key in ("fast_audio", "original"):
        if raw.get(key) in ("mute", "keep"):
            spec[key] = raw[key]
    overlay = []
    for i, fx in enumerate(raw.get("overlay") if isinstance(raw.get("overlay"), list) else []):
        if isinstance(fx, dict) and fx.get("type") in OVERLAY_TYPES and len(overlay) < MAX_OVERLAYS:
            overlay.append(clean_effect(fx))
        else:
            warnings.append(f"overlay {i + 1} left out: unknown type")
    spec["overlay"] = _ids(overlay, "overlay")
    if isinstance(raw.get("voice"), dict):
        voice, warns = vo.sanitize_spec({"engine": "recorded", **raw["voice"]})
        spec["voice"] = {k: voice[k] for k in VOICE_KEYS}
        warnings += warns
    spec["source"] = _source(raw)
    return spec, warnings


# ---- source time -> output time ---------------------------------------------------------------------------
def pairs(rows: list[dict]) -> list[tuple[str, str]]:
    return [(r["start"], r["end"]) for r in rows]


def factor_of(spec: dict) -> float:
    try:
        return min(max(float(spec.get("fast_factor") or DEFAULT_FACTOR), FACTOR_MIN), FACTOR_MAX)
    except ValueError:
        return float(DEFAULT_FACTOR)


def plan_of(spec: dict, total: float):
    return plan_segments(pairs(spec["remove"]), pairs(spec["fast"]), total)


def time_map(spec: dict, fps, total: float) -> TimeMap:
    return TimeMap(plan_of(spec, total), fps, total, factor_of(spec))


def span_of(row: dict, total: float) -> tuple[float, float] | None:
    """(start, end) in source seconds, None when a time cannot be used. An overlay without them covers the video."""
    s = vo.time_or_none(row["start"]) if row.get("start") else 0.0
    e = vo.time_or_none(row["end"]) if row.get("end") else total
    if s is None or e is None:
        return None
    e = min(e, total) if total > 0 else e
    return (s, e) if e > s else None


MIN_CUE = 1.0             # s: a cue without text or audio still has a block one can grab


def cue_seconds(cue: dict, voice: dict, home: str, rate: float) -> tuple[float, bool]:
    """(length in output seconds, measured?): its audio's length, else an estimate from the text."""
    clip = vo.active_clip(cue, voice)
    if clip and clip.get("duration") and vo.clip_state(cue, voice, home) in ("ok", "stale"):
        return clip["duration"], True
    return max(vo.estimate_duration(cue.get("text", ""), rate, vo.spec_speed(voice)), MIN_CUE), False


# ---- warnings ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Warn:
    kind: str
    track: str           # remove | fast | overlay | voice | "" (the project)
    id: str
    message: str
    fix: str = ""        # button text; "" = nothing to press
    value: object = None # what the fix sets


def _name(track: str, n: int, row: dict) -> str:
    if track == "overlay":
        return {"text": "Text", "blur": "Blur", "image": "Image"}[row["type"]] + f" {n}"
    return {"remove": "Remove", "fast": "Speed-up", "voice": "Cue"}[track] + f" {n}"


def ordered(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: vo.time_or_none(r.get("start", "")) or 0.0)


def block_name(spec: dict, track: str, row_id: str) -> str:
    """"Remove 2", "Blur 1", "Cue 3": numbered in time order, every kind of overlay for itself."""
    rows = ordered(spec["voice"]["cues"] if track == "voice" else spec[track])
    kind = next((r.get("type") for r in rows if r["id"] == row_id), None)
    rows = [r for r in rows if r.get("type") == kind]
    for n, r in enumerate(rows, 1):
        if r["id"] == row_id:
            return _name(track, n, r)
    return ""


def overlay_problem(fx: dict) -> str:
    """Why an overlay is not drawn yet, in the user's words; "" = complete."""
    if fx["type"] == "text" and not str(fx.get("text") or "").strip():
        return "it has no text yet"
    if fx["type"] == "image":
        if not fx.get("path"):
            return "no image chosen yet"
        if not os.path.isfile(str(fx["path"])):
            return f"the image is gone: {fx['path']}"
    return "its position is not complete" if effect_problem(fx) else ""
