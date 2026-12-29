"""vfast Editor on clips: the edit of one video, version 2 of `<video base>.edit.json` (memory `vfast-editor-clips.md`).

    {"version": 2,
     "files":   [{"id": "m1", "path": "", "source": null}, {"id": "m2", "path": "intro.mp4", "source": {fingerprint}}],
     "clips":   [{"id": "v1", "file": "m1", "in": 12.0, "out": 40.5, "speed": 1.0}],      list order = order on the track
     "overlay": [{"id": "o1", "type": "blur", ..look.., "parts": [{"clip": "v1", "from": 14.0, "to": 20.0}]}],   = stacking
     "voice":   {.., "cues": [{.., "on": "v1", "at": 16.0}]},
     "fast_audio": "mute" | "keep", "original": "mute" | "keep", "source": {fingerprint of the opened video},
     "music":   {..},                                       the Music track, on final time: core/music.py
     "style":   {..}}                                       the look of the whole video: core/style.py

- All times are seconds of the clip's FILE (core/sequence.py). A cue's length is final time.
- m1 is the opened video, always the file beside this one: no path, its fingerprint is "source" (core/sidecar.py stamps it).
- "clips": null = nothing cut yet, the whole video. So an untouched video needs no file.
- A part may reach outside its clip: the clip's edges hide the rest, pulling an edge out shows it again.
- A cue without a clip ("on": null) keeps "file" + "at", and "lost" = the final second where it was. It is not heard.
- "lead": true marks a copy made by "Copy to start"; "mute": true = the clip's own sound is not heard (a cue on it is).
- "gain": dB of the clip's own sound, only there when not 0; "mute" wins. "hush": true beside "mute" = "Music first" muted it, so
  "Background" may switch it on again; a clip the user muted has no "hush".
- "style" in a clip: only there when it has a Style of its own ("none" = plain); without it that of the video counts.
- "fast_audio" is about clips faster than 1x; a slow one always has its sound. Read it through fast_sound().

Reading and converting is here; changing an edit is core/clipedit.py, rendering core/clip_render.py. No tkinter.
"""
import copy
import json
import math
import os
import re
from fractions import Fraction

from core import editspec as v1
from core import music as mu
from core import style as st
from core import voiceover as vo
from core.editspec import Warn, overlay_problem, voice_home, work_dir  # noqa: F401  (the same in both versions)
from core.media import is_audio
from core.overlay import effect_problem
from core.overlayspec import clean_effect
from core.segspec import _source
from core.sequence import TOL, Clip, Media, Sequence
from core.sidecar import Schema, SpecSession, read_sidecar, sidecar_path, source_changed, write_sidecar

SPEC_VERSION = 2
MAIN = "m1"
MAX_CLIPS = 2000
SPEED_MIN, SPEED_MAX = 0.5, 8.0
PREFIX = {"files": "m", "clips": "v", "overlay": "o", "voice": "c", "songs": mu.FILE_ID, "music": mu.ITEM_ID}
EDITABLE = ("files", "clips", "overlay", "voice", "fast_audio", "original", "music", "style")


# ---- spec -----------------------------------------------------------------------------------------------------
def main_file() -> dict:
    return {"id": MAIN, "path": "", "source": None}


def default_edit() -> dict:
    return {"version": SPEC_VERSION, "files": [main_file()], "clips": None, "overlay": [], "voice": v1.default_voice(),
            "fast_audio": "mute", "original": "mute", "music": mu.default_music(), "style": st.default_style(),
            "source": None}


def is_default_edit(spec: dict) -> bool:
    d = default_edit()
    return all(spec.get(k) == d[k] for k in EDITABLE)


def next_id(rows: list[dict], track: str) -> str:
    p = PREFIX[track]
    used = [int(m[1]) for r in rows if (m := re.fullmatch(p + r"(\d+)", str(r.get("id", ""))))]
    return f"{p}{max(used, default=0) + 1}"


def _ids(rows: list[dict], track: str) -> list[dict]:
    seen = set()
    for r in rows:
        if not re.fullmatch(PREFIX[track] + r"\d+", str(r.get("id", ""))) or r["id"] in seen:
            r["id"] = ""
        seen.add(r["id"])
    for r in rows:
        r["id"] = r["id"] or next_id(rows, track)
    return rows


def number(x) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        return None
    return round(float(x), 6)


def _in(x, ids: set) -> bool:
    return isinstance(x, str) and x in ids


def _list(raw: dict, key: str) -> list:
    return raw[key] if isinstance(raw.get(key), list) else []


def sanitize_edit(raw) -> tuple[dict, list[str]]:
    spec, warnings = default_edit(), []
    if not isinstance(raw, dict):
        return spec, ["the edit file is not an object, starting empty"]
    for r in _list(raw, "files"):
        if (isinstance(r, dict) and re.fullmatch(r"m\d+", str(r.get("id"))) and isinstance(r.get("path"), str) and r["path"]
                and r["id"] not in {f["id"] for f in spec["files"]}):
            spec["files"].append({"id": r["id"], "path": r["path"], "source": _source(r)})
        elif not (isinstance(r, dict) and r.get("id") == MAIN):
            warnings.append("a file of the edit left out: it has no usable name")
    files = {f["id"] for f in spec["files"]}

    if isinstance(raw.get("clips"), list):
        clips = []
        for i, r in enumerate(raw["clips"][:MAX_CLIPS]):
            a, b = (number(r.get("in")), number(r.get("out"))) if isinstance(r, dict) else (None, None)
            if a is None or b is None or a < 0 or b - a < TOL or not _in(r.get("file"), files):
                warnings.append(f"clip {i + 1} left out: it cannot be used")
                continue
            speed = min(max(number(r.get("speed")) or 1.0, SPEED_MIN), SPEED_MAX)
            gain = min(max(number(r.get("gain")) or 0.0, mu.GAIN_MIN), mu.GAIN_MAX)
            clips.append({"id": r.get("id", ""), "file": r["file"], "in": a, "out": b, "speed": speed,
                          **{k: True for k in ("lead", "mute") if r.get(k) is True}, **({"gain": gain} if gain else {}),
                          **({"style": r["style"]} if st.is_style(r.get("style")) else {}),
                          **({"hush": True} if r.get("hush") is True and r.get("mute") is True else {})})
        if len(raw["clips"]) > MAX_CLIPS:
            warnings.append(f"only the first {MAX_CLIPS} clips are used")
        spec["clips"] = _ids(clips, "clips")
    ids = {c["id"] for c in spec["clips"] or []}

    overlay = []
    for i, fx in enumerate(_list(raw, "overlay")):
        parts = [{"clip": p["clip"], "from": number(p.get("from")), "to": number(p.get("to"))}
                 for p in (_list(fx, "parts") if isinstance(fx, dict) else []) if isinstance(p, dict) and _in(p.get("clip"), ids)]
        parts = [p for p in parts if p["from"] is not None and p["to"] is not None and p["to"] - p["from"] > TOL]
        if parts and fx.get("type") in v1.OVERLAY_TYPES and len(overlay) < v1.MAX_OVERLAYS:
            look = clean_effect({k: v for k, v in fx.items() if k not in ("parts", "start", "end")})
            overlay.append({**look, "parts": parts})
        else:
            warnings.append(f"overlay {i + 1} left out: unknown type or on no clip")
    spec["overlay"] = _ids(overlay, "overlay")

    if isinstance(raw.get("voice"), dict):
        spec["voice"] = _voice(raw["voice"], ids, files, warnings)
    for key in ("fast_audio", "original"):
        if raw.get(key) in ("mute", "keep"):
            spec[key] = raw[key]
    spec["music"], warns = mu.sanitize(raw.get("music"))
    warnings += warns
    spec["style"] = st.sanitize(raw.get("style"))
    spec["source"] = _source(raw)
    return spec, warnings


def _voice(raw: dict, clips: set, files: set, warnings: list[str]) -> dict:
    """The voiceover part through its own sanitizer. That one knows nothing of anchors, so they are put back after it."""
    rows = [dict(c, start="", end="") for c in _list(raw, "cues") if isinstance(c, dict)]
    warnings += ["a cue left out: not an object"] * (len(_list(raw, "cues")) - len(rows))
    rows = _ids(rows, "voice")
    voice, warns = vo.sanitize_spec({"engine": "recorded", **raw, "cues": rows})
    warnings += warns
    cues = []
    for c, r in zip(voice["cues"], rows):              # no start times: the sanitizer keeps the order
        at = number(r.get("at"))
        c = {k: v for k, v in c.items() if k not in ("start", "end", "anchor")}
        if _in(r.get("on"), clips) and at is not None:
            cues.append({**c, "on": r["on"], "at": at})
        else:
            cues.append({**c, "on": None, "file": r["file"] if _in(r.get("file"), files) else MAIN, "at": at or 0.0,
                         "lost": max(number(r.get("lost")) or 0.0, 0.0)})
    return {**{k: voice[k] for k in v1.VOICE_KEYS}, "cues": cues}


EDIT = Schema(suffix=v1.SUFFIX, version=SPEC_VERSION, editable=EDITABLE, default=default_edit, sanitize=sanitize_edit,
              is_default=is_default_edit)


class EditSession(SpecSession):
    """`media()` = the opened video's Media: an edit of version 1 needs it to be converted."""

    def __init__(self, schedule, cancel, media, **kw):
        super().__init__(EDIT, schedule, cancel, **{"reader": lambda video: read_edit(video, media()), **kw})


# ---- the file while it is open --------------------------------------------------------------------------------------
def stamp(path: str) -> tuple | None:
    """Tells one state of the file from another; None = it is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


def read_outside(path: str) -> dict | None:
    """An edit that another program wrote. None = something in it cannot be used: taking the rest would lose that."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get("version") != SPEC_VERSION:
        return None
    spec, warns = sanitize_edit(raw)
    return None if warns else spec


# ---- files ------------------------------------------------------------------------------------------------------
def store_path(video: str, path: str) -> str:
    """Relative for a file in the video's folder or below it (the folder can be moved as a whole), else the full path."""
    folder, full = os.path.dirname(os.path.abspath(video)), os.path.abspath(path)
    try:
        rel = os.path.relpath(full, folder)
    except ValueError:                                 # another drive
        return full
    return full if rel.split(os.sep)[0] == os.pardir else rel.replace(os.sep, "/")


def real_path(video: str, row: dict) -> str:
    if row["id"] == MAIN:
        return os.path.abspath(video)
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(video)), row["path"]))


def missing_media(path: str, source: dict | None, fps: Fraction) -> Media:
    """Stands in for a file that is gone, so that its clips keep their place and length."""
    s = source or {}
    return Media(path, float(s.get("duration") or 0.0), int(s.get("width") or 0), int(s.get("height") or 0), fps, missing=True, has_video=not is_audio(path))


# ---- version 1 -> 2 -----------------------------------------------------------------------------------------------
def convert(old: dict, m: Media) -> tuple[dict, list[str]]:
    """An edit of version 1 (core/editspec.py) with the same result, frame by frame."""
    spec, notes = default_edit(), []
    tmap = v1.time_map(old, m.fps, m.duration)
    spec.update({k: copy.deepcopy(old[k]) for k in ("fast_audio", "original", "source")})
    if not (tmap.unchanged or m.duration <= 0) or old["overlay"] or old["voice"]["cues"]:
        spec["clips"] = [{"id": f"v{k + 1}", "file": MAIN, "in": m.snap(float(p.a / m.fps)),
                          "out": m.end if p.b == tmap.source_frames else m.snap(float(p.b / m.fps)),
                          "speed": round(tmap.factor, 6) if p.fast else 1.0} for k, p in enumerate(tmap.pieces)]
    clips = spec["clips"] or []
    for fx in old["overlay"]:
        span = v1.span_of(fx, m.duration)
        parts = [{"clip": c["id"], "from": round(span[0], 6), "to": round(span[1], 6)} for c in clips
                 if span and span[0] < c["out"] and span[1] > c["in"]]
        if parts:
            spec["overlay"].append({**{k: v for k, v in fx.items() if k not in ("start", "end")}, "parts": parts})
        else:
            notes.append(f"{v1.block_name(old, 'overlay', fx['id'])} was in a removed part and is left out.")
    cues = []
    for c in old["voice"]["cues"]:
        t = vo.time_or_none(c.get("start", ""))
        row = {k: v for k, v in copy.deepcopy(c).items() if k not in ("start", "end", "anchor")}
        on = next((k for k in clips if t is not None and t < k["out"] - TOL), None)
        if on is None:
            row.update(on=None, file=MAIN, at=t or 0.0, lost=tmap.output_length if t else 0.0)
            notes.append(f"{v1.block_name(old, 'voice', c['id'])} starts in no part of the video: move it to where it belongs.")
        else:
            if t < on["in"] - TOL:                     # version 1 played it at the cut: so does this
                notes.append(f"{v1.block_name(old, 'voice', c['id'])} started in a removed part; it now starts at the cut.")
            row.update(on=on["id"], at=round(max(t, on["in"]), 6))
        cues.append(row)
    spec["voice"] = {**{k: copy.deepcopy(old["voice"][k]) for k in v1.VOICE_KEYS}, "cues": cues}
    return spec, notes


def _keep_old(path: str) -> None:
    """x.edit.json -> x.edit.v1.json; an older, different one is never overwritten (x.edit.v1-2.json, ...)."""
    with open(path, "rb") as f:
        data = f.read()
    base = path[:-len(v1.SUFFIX)] + ".edit.v1"
    for n in range(1, 1000):
        to = f"{base}{f'-{n}' if n > 1 else ''}.json"
        if not os.path.exists(to):
            with open(to + ".tmp", "wb") as f:
                f.write(data)
            os.replace(to + ".tmp", to)
            return
        with open(to, "rb") as f:
            if f.read() == data:
                return


def read_edit(video: str, m: Media) -> tuple[dict, list[str]]:
    """What SpecSession reads. A file of version 1 is converted, written back, and kept as .edit.v1.json."""
    path = sidecar_path(video, EDIT)
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        old = isinstance(raw, dict) and int(raw.get("version", 1)) == 1
    except (OSError, ValueError, TypeError):
        old = False
    if not old:
        return read_sidecar(video, EDIT)
    clean, warns = v1.sanitize_edit(raw)
    spec, notes = convert(clean, m)
    try:
        _keep_old(path)
        write_sidecar(video, spec, EDIT)
    except OSError:                                    # read-only folder: the old file stays what it is
        notes.append("The converted edit could not be saved.")
    return spec, warns + notes


# ---- spec -> sequence ----------------------------------------------------------------------------------------------
def clip_rows(spec: dict, main: Media) -> list[dict]:
    if spec["clips"] is not None:
        return spec["clips"]
    return [{"id": "v1", "file": MAIN, "in": 0.0, "out": main.end, "speed": 1.0}]


def fast_sound(spec: dict, main: Media) -> str:
    """"mute" | "keep": the sound of clips faster than 1x. Without a picture there would be nothing left of them, so it is kept."""
    return spec["fast_audio"] if main.has_video else "keep"


def sequence_of(spec: dict, media: dict[str, Media]) -> Sequence:
    """`media`: file id -> Media, for every file of the edit (core/clip_render.load_media). The project has the rate of m1."""
    main = media[MAIN]
    return Sequence([Clip(r["id"], r["file"], r["in"], r["out"], r["speed"], r.get("mute", False), r.get("gain", 0.0), r.get("style", ""))
                     for r in clip_rows(spec, main)], main.fps, media)


# ---- overlays --------------------------------------------------------------------------------------------------------
def look_of(fx: dict) -> dict:
    return {k: v for k, v in fx.items() if k not in ("id", "parts")}


def visible(fx: dict, seq: Sequence) -> list[tuple[int, int]]:
    """Project frames a..b-1 in which an overlay is on, in order; what touches is one block."""
    spans = []
    for p in fx["parts"]:
        if p["clip"] in seq:
            a, b = seq.span(p["clip"], p["from"], p["to"])
            if b > a:
                spans.append((seq[p["clip"]].out + a, seq[p["clip"]].out + b))
    out: list[tuple[int, int]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


def clip_overlays(spec: dict, seq: Sequence, clip_id: str) -> list[tuple[dict, int, int]]:
    """(look, first frame, end frame) of what is drawn on one clip, frames counted from the clip's start."""
    out = []
    for fx in spec["overlay"]:
        if effect_problem(fx) is None:
            for p in fx["parts"]:
                a, b = seq.span(clip_id, p["from"], p["to"]) if p["clip"] == clip_id else (0, 0)
                if b > a:
                    out.append((look_of(fx), a, b))
    return out


def player_overlays(spec: dict, seq: Sequence) -> list[dict]:
    """For core/live_overlay.py on player time. A player starts a clip a quarter frame early, so its first frame comes a
    quarter frame after the border: the borders themselves are the right limits."""
    fps = float(seq.fps)
    return [dict(look_of(fx), start=seq.to_player(a / fps), end=seq.to_player(b / fps)) for fx in spec["overlay"]
            if effect_problem(fx) is None for a, b in visible(fx, seq)]


# ---- cues ---------------------------------------------------------------------------------------------------------------
def cue_start(cue: dict, seq: Sequence) -> float | None:
    """Final second at which it starts; None = its clip is gone or does not show that moment."""
    return seq.final(cue["on"], cue["at"]) if cue["on"] else None


def cue_place(cue: dict, seq: Sequence) -> float:
    """Where its block stands on the timeline, also when it is not heard: at the edge that hides it, or where it was."""
    t = cue_start(cue, seq)
    if t is not None:
        return t
    if cue["on"] and cue["on"] in seq:
        p = seq[cue["on"]]
        return seq.seconds(p)[0 if cue["at"] < p.clip.start else 1]
    return min(cue.get("lost", 0.0), seq.length)


def ordered_cues(spec: dict, seq: Sequence) -> list[dict]:
    return sorted(spec["voice"]["cues"], key=lambda c: cue_place(c, seq))


def voice_out(spec: dict, seq: Sequence) -> dict:
    """The voice on final time, as core.voiceover knows it (slots, budget, mix_plan). A cue that is not heard has no start."""
    cues = []
    for c in ordered_cues(spec, seq):
        t = cue_start(c, seq)
        cues.append({**{k: v for k, v in c.items() if k not in ("on", "at", "file", "lost")}, "end": "", "anchor": "start",
                     "start": "" if t is None else vo.fmt_time(t)})
    return dict(spec["voice"], cues=cues)


def cues_cut(spec: dict, seq: Sequence, home: str, ids) -> list[str]:
    """What to tell before each of the clips `ids` becomes a file: a cue that goes on behind its clip ends with that file."""
    called, out = names(spec, seq), []
    for c in ordered_cues(spec, seq):
        t = cue_start(c, seq)
        if t is None or c["on"] not in ids or vo.clip_state(c, spec["voice"], home) != "ok":
            continue
        over = t + (vo.active_clip(c, spec["voice"]).get("duration") or 0.0) - seq.seconds(seq[c["on"]])[1]
        if over > 0.05:
            out.append(f"{called['voice', c['id']]} goes on for {over:.1f} s after {called['clips', c['on']]}: that part is cut off.")
    return out


def cue_problem(cue: dict, seq: Sequence) -> str:
    if cue_start(cue, seq) is not None:
        return ""
    return "its place is trimmed away" if cue["on"] in seq else "its clip was deleted"


# ---- names and warnings ---------------------------------------------------------------------------------------------------
def names(spec: dict, seq: Sequence) -> dict[tuple[str, str], str]:
    """("clips" | "overlay" | "voice", id) -> "Clip 2", "Blur 1", "Cue 3": numbered in the order of the timeline."""
    out = {("clips", p.clip.id): f"Clip {k}" for k, p in enumerate(seq.items, 1)}
    count: dict[str, int] = {}
    for fx in sorted(spec["overlay"], key=lambda f: (visible(f, seq) or [(seq.frames, 0)])[0]):
        count[fx["type"]] = count.get(fx["type"], 0) + 1
        out["overlay", fx["id"]] = f"{fx['type'].capitalize()} {count[fx['type']]}"
    out.update({("voice", c["id"]): f"Cue {k}" for k, c in enumerate(ordered_cues(spec, seq), 1)})
    return out


def after_speech(spec: dict, seq: Sequence, end: float) -> float | None:
    """Final second at which the next cue can start when speech ends at `end`; None = no room left."""
    t = end + spec["voice"]["breath"]
    return t if t < seq.length - 0.1 else None


def song_state(video: str, music: dict) -> dict[str, str]:
    """file id -> "missing" | "changed" of the songs that are not as they were (core/music.warnings_of)."""
    out = {}
    for f in music["files"]:
        now, was = stamp(real_path(video, f)), f["source"]
        if now is None:
            out[f["id"]] = "missing"
        elif was and (was["size"] != now[1] or abs(was["mtime"] - now[0] / 1e9) > 1.0):
            out[f["id"]] = "changed"
    return out


def warnings_of(spec: dict, seq: Sequence, home: str, current: dict[str, dict] | None = None) -> list[Warn]:
    """`current`: file id -> fingerprint of the file as it is now. Times in Warn.value are final seconds."""
    out, called, current = [], names(spec, seq), current or {}
    for f in spec["files"]:
        m, name = seq.media.get(f["id"]), os.path.basename(f["path"]) or "The video file"
        used = [p.clip.id for p in seq.items if p.clip.file == f["id"]]
        if f["id"] != MAIN and not used:
            continue
        if f["id"] == MAIN and m is not None and m.missing:            # gone while it is open; the edit belongs to its place
            out.append(Warn("file_missing", "", "", f"The {'video' if m.has_video else 'audio file'} itself is gone. Put it back: {m.path}", "", MAIN))
        elif m is None or m.missing:
            out.append(Warn("file_missing", "clips", used[0] if used else "", f"{name} is gone: {len(used)} clip"
                            f"{'s' if len(used) != 1 else ''} cannot be shown.", "Choose the file again", f["id"]))
        elif f["id"] in current:
            saved = spec if f["id"] == MAIN else f
            for i in source_changed(saved, current[f["id"]]):
                out.append(Warn(i.kind, "" if f["id"] == MAIN else "clips", "" if f["id"] == MAIN else used[0],
                                f"{name} changed since this edit was saved: the times may be off." if i.kind == "file_changed"
                                else f"{name} has another size now: overlay positions may be off.", "Keep the edit", f["id"]))
    if not seq.items:
        out.append(Warn("all_removed", "", "", "Everything is removed: there is nothing to render."))
    for p in seq.items:
        m = seq.media.get(p.clip.file)
        if m and not m.missing and p.clip.end > m.end + 1.5 / float(m.fps):
            out.append(Warn("past_end", "clips", p.clip.id, f"{called['clips', p.clip.id]} is longer than its file: "
                            + ("the last picture stands still." if m.has_video else "its end is silent."), "Shorten it", m.end))
    for fx in spec["overlay"]:
        problem = overlay_problem(fx)
        if problem:
            out.append(Warn("incomplete", "overlay", fx["id"], f"{called['overlay', fx['id']]}: {problem}."))
        elif not visible(fx, seq):
            out.append(Warn("overlay_hidden", "overlay", fx["id"], f"{called['overlay', fx['id']]} lies in a part that is trimmed "
                                                                   "away: it will not be seen.", "Delete it"))
    music = spec.get("music")
    if mu.has_songs(music) and seq.items:
        out += mu.warnings_of(music, seq.length, song_state(seq.media[MAIN].path, music))
    return out + _cue_warnings(spec, seq, home, called)


def highlight_end(spec: dict, seq: Sequence, clip_id: str) -> float | None:
    """Final second at which a copy made by "Copy to start" ends: with the clips after it as long as they follow one another in
    the video itself too. None = it is no such copy."""
    rows = spec["clips"] or []
    k = next((k for k, c in enumerate(rows) if c["id"] == clip_id and c.get("lead")), None)
    if k is None:
        return None

    def cut(a, b):
        return (a["file"], round(a["out"], 3)), (b["file"], round(b["in"], 3))
    own = [c for c in rows if not c.get("lead")]
    cuts = {cut(a, b) for a, b in zip(own, own[1:])}
    while k + 1 < len(rows):
        end, start = cut(rows[k], rows[k + 1])
        if end != start and (end, start) not in cuts:
            break
        k += 1
    return seq.seconds(seq[rows[k]["id"]])[1]


def _cue_warnings(spec: dict, seq: Sequence, home: str, called: dict) -> list[Warn]:
    out, voice = [], spec["voice"]
    on = {c["id"]: c["on"] for c in voice["cues"]}
    recorded, placed = voice["engine"] == "recorded", []
    for c in voice["cues"]:
        name, s, state = called["voice", c["id"]], cue_start(c, seq), vo.clip_state(c, voice, home)
        if s is None:
            out.append(Warn("cue_lost" if cue_problem(c, seq) == "its clip was deleted" else "cue_hidden", "voice", c["id"],
                            f"{name} will not be heard: {cue_problem(c, seq)}.", "Move to playhead"))
        if state == "missing":
            out.append(Warn("audio_missing", "voice", c["id"], f"{name}: its audio file is gone.",
                            "Remove the take" if recorded else "Generate again"))
        elif state == "stale":
            out.append(Warn("audio_stale", "voice", c["id"], f"{name}: the text or the voice changed after it was generated.",
                            "Generate again"))
        elif state == "ok" and s is not None:
            placed.append((s, s + (vo.active_clip(c, voice).get("duration") or 0.0), c["id"], name))
    placed.sort()
    spoken = 0.0                       # final second at which the cues before this one are finished
    for k, (start, end, cid, name) in enumerate(placed):
        if k + 1 < len(placed) and end > placed[k + 1][0] + 0.01:
            other, to = placed[k + 1], after_speech(spec, seq, end)
            out.append(Warn("cue_overlap", "voice", cid, f"{name} is still speaking when {other[3]} starts ({end - other[0]:.1f} s).",
                            f"Move {other[3]} after it" if to is not None else "", (other[2], to)))
        elif end > seq.length + 0.05:
            to = seq.length - (end - start)
            to = to if to >= spoken else None
            out.append(Warn("cue_long", "voice", cid, f"{name} runs {end - seq.length:.1f} s past the end of the video: that part is "
                                                      "cut off.", "Start it earlier" if to is not None else "", (cid, to)))
        elif (stop := highlight_end(spec, seq, on[cid])) is not None and end > stop + 0.05:
            out.append(Warn("cue_over", "voice", cid, f"{name} goes on for {end - stop:.1f} s after its highlight, over the next clip."))
        spoken = max(spoken, end)
    return out
