"""vfast Editor: the edit of one video, `<video base>.edit.json` beside it (plan: memory `vfast-editor.md`). Pure.

    {"version": 1,
     "remove": [{"id": "r1", "start": "00:00:28.000", "end": "00:00:40.000"}], "fast": [{"id": "f1", ...}],
     "fast_factor": "3", "fast_audio": "mute" | "keep",
     "overlay": [{"id": "o1", "type": "text" | "blur" | "image", "start": .., "end": .., keys of core/overlay.py}],
     "voice": {the voiceover spec: engine, voice_id, ..., cues}, "original": "mute" | "keep", "source": {...}}

ALL times are SOURCE time, cue starts too; only a cue's length is output time (speech is never sped up). What the output
looks like follows from `time_map` (core/timemap.py): `overlay_out` and `voice_out` are the same edit on output time.
"""
import os
import re
from dataclasses import dataclass

from core import voiceover as vo
from core.cut import FACTOR_MAX, FACTOR_MIN, merge_ranges, parse_ranges, plan_segments, subtract_ranges
from core.overlay import effect_problem
from core.overlayspec import clean_effect
from core.segspec import DEFAULT_FACTOR, MAX_ROWS, _factor_text, _source
from core.sidecar import Schema, SpecSession, source_changed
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
    return os.path.splitext(video)[0] + ".edit"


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


def is_default_edit(spec: dict) -> bool:
    d = default_edit()
    return all(spec.get(k) == d[k] for k in EDITABLE)


EDITABLE = ("remove", "fast", "fast_factor", "fast_audio", "overlay", "voice", "original")
EDIT = Schema(suffix=SUFFIX, version=SPEC_VERSION, editable=EDITABLE, default=default_edit, sanitize=sanitize_edit,
              is_default=is_default_edit, normalize=lambda spec: vo.normalize(spec["voice"]))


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


def overlay_out(spec: dict, tmap: TimeMap) -> list[dict]:
    """The overlays that can be drawn, start / end as output seconds. One that lies wholly in removed parts is left
    out."""
    out = []
    for fx in spec["overlay"]:
        span = span_of(fx, tmap.total)
        if span is None or effect_problem(fx) is not None:
            continue
        s, e = tmap.to_output(span[0]), tmap.to_output(span[1])
        if (e - s) * float(tmap.fps) >= 0.5:
            out.append({**{k: v for k, v in fx.items() if k != "id"}, "start": s, "end": e})
    return out


def voice_out(spec: dict, tmap: TimeMap) -> dict:
    """The voice part with cue starts on output time: core.voiceover (slots, budget, mix_plan) works on it as on a cut
    video. Cues keep their ids and order; one with an unusable start keeps that text."""
    cues = []
    for c in spec["voice"]["cues"]:
        s = vo.time_or_none(c.get("start", ""))
        c = dict(c, end="", anchor="start")
        if s is not None:
            c["start"] = vo.fmt_time(tmap.to_output(s) if s < tmap.total else tmap.output_length + 1.0)
        cues.append(c)
    return dict(spec["voice"], cues=cues)


MIN_CUE = 1.0             # s: a cue without text or audio still has a block one can grab


def cue_seconds(cue: dict, voice: dict, home: str, rate: float) -> tuple[float, bool]:
    """(length in output seconds, measured?): its audio's length, else an estimate from the text."""
    clip = vo.active_clip(cue, voice)
    if clip and clip.get("duration") and vo.clip_state(cue, voice, home) in ("ok", "stale"):
        return clip["duration"], True
    return max(vo.estimate_duration(cue.get("text", ""), rate, vo.spec_speed(voice)), MIN_CUE), False


def cue_block(cue: dict, seconds: float, tmap: TimeMap) -> tuple[float, float] | None:
    """The cue's block in SOURCE time: 10 s of speech over a 3x part covers 30 s of source."""
    s = vo.time_or_none(cue.get("start", ""))
    if s is None or s >= tmap.total > 0:
        return None
    first = tmap.next_kept(s)
    if first is None:
        return s, min(s + 0.5, tmap.total)
    return s, max(tmap.to_source(min(tmap.to_output(s) + seconds, tmap.output_length)), first + 0.05)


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


def warnings_of(spec: dict, tmap: TimeMap, home: str, current: dict | None = None) -> list[Warn]:
    out = []
    total = tmap.total
    if current:
        for i in source_changed(spec, current):
            out.append(Warn(i.kind, "", "", "The video file changed since this edit was saved: the times may be off."
                            if i.kind == "file_changed" else
                            "The video has another size now: overlay positions may be off.", "Keep the edit"))
    if total > 0 and not tmap.pieces:
        out.append(Warn("all_removed", "", "", "Everything is removed: there is nothing to render."))
    for track in ("remove", "fast"):
        for r in spec[track]:
            if span_of(r, total) is None:
                out.append(Warn("bad_time", track, r["id"], f"{block_name(spec, track, r['id'])}: its times cannot be used."))
    removed = merge_ranges(parse_ranges(pairs(spec["remove"]), total))
    for r in spec["fast"]:
        span = span_of(r, total)
        if span and not subtract_ranges([span], removed):
            out.append(Warn("fast_removed", "fast", r["id"], f"{block_name(spec, 'fast', r['id'])} lies in a removed part "
                                                             "and does nothing."))
    for fx in spec["overlay"]:
        name, span, problem = block_name(spec, "overlay", fx["id"]), span_of(fx, total), overlay_problem(fx)
        if problem:
            out.append(Warn("incomplete", "overlay", fx["id"], f"{name}: {problem}."))
        elif span is None:
            out.append(Warn("bad_time", "overlay", fx["id"], f"{name}: its times cannot be used."))
        elif (tmap.to_output(span[1]) - tmap.to_output(span[0])) * float(tmap.fps) < 0.5:
            out.append(Warn("overlay_removed", "overlay", fx["id"], f"{name} lies in a removed part: it will not be seen."))
    out += _cue_warnings(spec, tmap, home)
    return out


def after_speech(spec: dict, tmap: TimeMap, end: float) -> float | None:
    """Source time at which the next cue can start when speech ends at output second `end`; None = no room left."""
    t = end + spec["voice"]["breath"]
    return tmap.to_source(t) if t < tmap.output_length - 0.1 else None


def _cue_warnings(spec: dict, tmap: TimeMap, home: str) -> list[Warn]:
    out, voice = [], spec["voice"]
    recorded = voice["engine"] == "recorded"
    placed = []            # (output start, output end, id, name) of the cues that have audio
    for c in voice["cues"]:
        name, s = block_name(spec, "voice", c["id"]), vo.time_or_none(c.get("start", ""))
        if s is None or s >= tmap.total:
            out.append(Warn("bad_time", "voice", c["id"], f"{name} does not start inside the video."))
            continue
        if tmap.is_removed(s) and tmap.pieces:
            to = tmap.next_kept(s)
            out.append(Warn("cue_removed", "voice", c["id"], f"{name} starts in a removed part: it will play at the cut.",
                            "Move after it" if to is not None else "", to))
        state = vo.clip_state(c, voice, home)
        if state == "missing":
            out.append(Warn("audio_missing", "voice", c["id"], f"{name}: its audio file is gone.",
                            "Remove the take" if recorded else "Generate again"))
        elif state == "stale":
            out.append(Warn("audio_stale", "voice", c["id"], f"{name}: the text or the voice changed after it was generated.",
                            "Generate again"))
        if state == "ok":
            start = tmap.to_output(s)
            placed.append((start, start + (vo.active_clip(c, voice).get("duration") or 0.0), c["id"], name))
    placed.sort()
    spoken = 0.0           # output second at which the cues before this one are finished
    for k, (start, end, cid, name) in enumerate(placed):
        if k + 1 < len(placed) and end > placed[k + 1][0] + 0.01:
            other, to = placed[k + 1], after_speech(spec, tmap, end)
            out.append(Warn("cue_overlap", "voice", cid,
                            f"{name} is still speaking when {other[3]} starts ({end - other[0]:.1f} s).",
                            f"Move {other[3]} after it" if to is not None else "", (other[2], to)))
        elif end > tmap.output_length + 0.05:
            first = tmap.output_length - (end - start)
            to = tmap.to_source(first) if first >= spoken else None
            out.append(Warn("cue_long", "voice", cid, f"{name} runs {end - tmap.output_length:.1f} s past the end of the "
                                                      "video: that part is cut off.",
                            "Start it earlier" if to is not None else "", (cid, to)))
        spoken = max(spoken, end)
    return out


class EditSession(SpecSession):
    def __init__(self, schedule, cancel, **kw):
        super().__init__(EDIT, schedule, cancel, **kw)
