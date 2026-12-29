"""Changing an edit made of clips (core/clipspec.py). Pure: every function takes the spec and its Sequence and returns a
Change with a NEW spec; the old one is untouched (undo keeps it). The caller builds the Sequence again afterwards.

What overlays and cues do:
    split    a part of an overlay stays on every half that shows some of it, with its full reach: pulling an edge back
             out never uncovers something that was blurred. A cue goes to the half that holds its moment.
    trim     only hides; nothing is changed on overlays and cues
    delete   overlays go with their clip; cues stay, without a clip and silent
    copy     overlays are copied (as new, independent ones); cues only by "Copy to start": as new cues that use the same
             sound files. Pasting leaves them out, so narration is not doubled by accident
    move     both follow the content
"""
import copy as _copy
import os
from dataclasses import dataclass, field

from core import clipspec as cs
from core import music as mu
from core import voiceover as vo
from core.editspec import MIN_LENGTH
from core.sequence import TOL, Media, Sequence
from core.sidecar import fingerprint


@dataclass
class Change:
    spec: dict
    ids: list[str] = field(default_factory=list)     # the clips to select afterwards
    changed: bool = True
    cues: int = 0                # delete: cues that lost their clip; copy: cues that were not copied
    voice: list[str] = field(default_factory=list)   # Copy to start: ids of the cues it made
    overlays: int = 0            # delete: overlays that are gone; copy: overlays made
    file: str = ""               # relink: the id of the file
    left: int = 0                # paste: overlays that did not fit into the edit any more
    files: dict = field(default_factory=dict)        # new file id -> its id in the Clipping (paste), its place in the list (insert)


def _start(spec: dict, seq: Sequence) -> dict:
    """A copy to work on, its clips written out."""
    new = _copy.deepcopy(spec)
    if new["clips"] is None:
        new["clips"] = [{"id": p.clip.id, "file": p.clip.file, "in": p.clip.start, "out": p.clip.end, "speed": p.clip.speed,
                         **({"mute": True} if p.clip.mute else {}), **({"gain": p.clip.gain} if p.clip.gain else {}),
                         **({"style": p.clip.style} if p.clip.style else {})}
                        for p in seq.items]
    return new


def _row(spec: dict, clip_id: str) -> dict:
    return next(c for c in spec["clips"] if c["id"] == clip_id)


def _time(x: float) -> float:
    return round(x, 6)


# ---- clips ----------------------------------------------------------------------------------------------------
def split(spec: dict, seq: Sequence, t: float) -> Change:
    """At the frame border nearest to final second t. Nothing changes at the border of a clip."""
    new, at = _start(spec, seq), round(t * float(seq.fps))
    p = next((p for p in seq.items if p.out < at < p.out + p.n), None)
    if p is None or len(new["clips"]) >= cs.MAX_CLIPS:
        return Change(spec, changed=False)
    left, cut = _row(new, p.clip.id), _time(p.clip.start + (at - p.out) * p.clip.speed / float(seq.fps))
    right = dict(left, id=cs.next_id(new["clips"], "clips"), **{"in": cut})
    left["out"] = cut
    new["clips"].insert(new["clips"].index(left) + 1, right)
    for fx in new["overlay"]:
        parts = []
        for part in fx["parts"]:
            if part["clip"] != left["id"] or part["from"] < cut - TOL:
                parts.append(part)
            if part["clip"] == left["id"] and part["to"] > cut + TOL:
                parts.append(dict(part, clip=right["id"]))
        fx["parts"] = parts
    for c in new["voice"]["cues"]:
        if c["on"] == left["id"] and c["at"] >= cut - TOL:
            c["on"] = right["id"]
    return Change(new, [right["id"]])


def delete(spec: dict, seq: Sequence, ids) -> Change:
    new, ids = _start(spec, seq), {i for i in ids if i in seq}
    if not ids:
        return Change(spec, changed=False)
    new["clips"] = [c for c in new["clips"] if c["id"] not in ids]
    before, lost = len(new["overlay"]), 0
    for fx in new["overlay"]:
        fx["parts"] = [p for p in fx["parts"] if p["clip"] not in ids]
    new["overlay"] = [fx for fx in new["overlay"] if fx["parts"]]
    for c in new["voice"]["cues"]:
        if c["on"] in ids:
            c.update(lost=_time(cs.cue_place(c, seq)), file=seq[c["on"]].clip.file, on=None)
            lost += 1
    used = {c["file"] for c in [*new["clips"], *(c for c in new["voice"]["cues"] if c["on"] is None)]}
    new["files"] = [f for f in new["files"] if f["id"] == cs.MAIN or f["id"] in used]
    return Change(new, cues=lost, overlays=before - len(new["overlay"]))


def trim(spec: dict, seq: Sequence, clip_id: str, edge: str, t: float) -> Change:
    """edge "in" | "out" to file time t: onto a frame of the file, inside the file, at least MIN_LENGTH left."""
    new = _start(spec, seq)
    c, m = _row(new, clip_id), seq.media[seq[clip_id].clip.file]
    least = min(MIN_LENGTH * c["speed"], c["out"] - c["in"])
    limit = max(m.end, c["out"]) if m.missing else m.end
    if edge == "in":
        t = m.snap(min(max(t, 0.0), c["out"] - least))
        ok = t < c["out"] - TOL
    else:
        t = min(m.snap(max(t, c["in"] + least)), limit)
        ok = t > c["in"] + TOL
    if not ok or abs(t - c[edge]) < TOL:
        return Change(spec, [clip_id], changed=False)
    c[edge] = _time(t)
    return Change(new, [clip_id])


def set_speed(spec: dict, seq: Sequence, ids: str | list[str], speed: float) -> Change:
    """One clip or several."""
    speed = round(min(max(float(speed), cs.SPEED_MIN), cs.SPEED_MAX), 6)
    new, ids = _start(spec, seq), [i for i in ([ids] if isinstance(ids, str) else ids) if i in seq and seq[i].clip.speed != speed]
    for i in ids:
        _row(new, i)["speed"] = speed
    return Change(new, ids) if ids else Change(spec, changed=False)


def set_mute(spec: dict, seq: Sequence, ids, mute: bool) -> Change:
    """The clips' own sound off or on."""
    new, ids = _start(spec, seq), [i for i in ids if i in seq and seq[i].clip.mute != mute]
    for i in ids:
        row = _row(new, i)
        row.pop("mute", None)
        row.pop("hush", None)
        if mute:
            row["mute"] = True
    return Change(new, ids) if ids else Change(spec, changed=False)


def set_gain(spec: dict, seq: Sequence, ids: str | list[str], gain: float) -> Change:
    """The volume of the clips' own sound, in dB. A muted clip keeps it for later."""
    gain = round(min(max(float(gain), mu.GAIN_MIN), mu.GAIN_MAX), 6)
    new, ids = _start(spec, seq), [i for i in ([ids] if isinstance(ids, str) else ids) if i in seq and seq[i].clip.gain != gain]
    for i in ids:
        row = _row(new, i)
        row.pop("gain", None)
        if gain:
            row["gain"] = gain
    return Change(new, ids) if ids else Change(spec, changed=False)


def set_style(spec: dict, seq: Sequence, ids: str | list[str], style: str) -> Change:
    """A Style of their own for these clips; "" = that of the video again."""
    new, ids = _start(spec, seq), [i for i in ([ids] if isinstance(ids, str) else ids) if i in seq and seq[i].clip.style != style]
    for i in ids:
        row = _row(new, i)
        row.pop("style", None)
        if style:
            row["style"] = style
    return Change(new, ids) if ids else Change(spec, changed=False)


def move(spec: dict, seq: Sequence, ids, index: int) -> Change:
    """The clips `ids` (they keep their order) before the clip that is now at `index`; the number of clips = at the end."""
    new, ids = _start(spec, seq), set(ids)
    rows = new["clips"]
    taken = [c for c in rows if c["id"] in ids]
    new["clips"] = ([c for c in rows[:index] if c["id"] not in ids] + taken + [c for c in rows[index:] if c["id"] not in ids])
    return Change(new, [c["id"] for c in taken], changed=[c["id"] for c in new["clips"]] != [c["id"] for c in rows])


def make_room(spec: dict, seq: Sequence, t: float) -> tuple[dict, int]:
    """(spec, index) for something new at final second t; a clip in the way is split. On the very last frame (the End key)
    it goes behind the video, not before that frame."""
    at = round(t * float(seq.fps))
    if at >= max(seq.frames - 1, 1):
        return _start(spec, seq), len(seq.items)
    res = split(spec, seq, t)
    if res.changed:
        return res.spec, next(k for k, c in enumerate(res.spec["clips"]) if c["id"] == res.ids[0])
    return _start(spec, seq), sum(p.out < at for p in seq.items)


@dataclass
class Clipping:
    """Clips as they were when they were copied: what happens to the originals afterwards does not matter."""
    clips: list[dict]
    overlay: list[dict]          # whole overlays, with the parts on these clips only
    files: list[dict]
    cues: int                    # cues heard in these clips (they START there)
    voice: list[dict] = field(default_factory=list)  # these cues; only "Copy to start" uses them


def take(spec: dict, seq: Sequence, ids) -> Clipping:
    old, ids = _start(spec, seq), set(ids)
    clips = [c for c in old["clips"] if c["id"] in ids]
    overlay = [dict(fx, parts=parts) for fx in old["overlay"] if (parts := [p for p in fx["parts"] if p["clip"] in ids])]
    used = {c["file"] for c in clips}
    voice = [c for c in old["voice"]["cues"] if c["on"] in ids and cs.cue_start(c, seq) is not None]
    return Clipping(clips, overlay, [f for f in old["files"] if f["id"] in used], len(voice), voice)


def paste(spec: dict, seq: Sequence, what: Clipping, t: float | None = None) -> Change:
    """Independent copies at final second t; t None = "Copy to start", after the copies already made that way: there the cues
    come along."""
    if not what.clips or len(seq.items) + len(what.clips) >= cs.MAX_CLIPS:
        return Change(spec, changed=False)
    if t is None:
        new = _start(spec, seq)
        index = next((k for k, c in enumerate(new["clips"]) if not c.get("lead")), len(new["clips"]))
    else:
        new, index = make_room(spec, seq, t)
    file_of, brought = {}, {}
    for f in what.files:                               # its file may be out of the edit by now, its id even given to another
        same = next((x["id"] for x in new["files"] if x["path"] == f["path"]), "")
        file_of[f["id"]] = same or cs.next_id(new["files"], "files")
        if not same:
            new["files"].append(dict(_copy.deepcopy(f), id=file_of[f["id"]]))
            brought[file_of[f["id"]]] = f["id"]
    twin = {}
    for k, old in enumerate(what.clips):
        c = dict(old, id=cs.next_id(new["clips"], "clips"), file=file_of[old["file"]])
        twin[old["id"]] = c["id"]
        c.pop("lead", None)
        if t is None:
            c["lead"] = True
        new["clips"].insert(index + k, c)
    made = 0
    for old in what.overlay:
        if len(new["overlay"]) >= cs.v1.MAX_OVERLAYS:
            break
        # just above the one it was copied from; when that is gone, on top
        k = next((i for i, fx in enumerate(new["overlay"]) if fx["id"] == old["id"]), len(new["overlay"]) - 1)
        new["overlay"].insert(k + 1, {**_copy.deepcopy(old), "id": cs.next_id(new["overlay"], "overlay"),
                                      "parts": [dict(p, clip=twin[p["clip"]]) for p in old["parts"]]})
        made += 1
    voice, cues = [], new["voice"]["cues"]
    for old in what.voice if t is None else ():
        if len(cues) >= vo.MAX_CUES:
            break
        voice.append(cs.next_id(cues, "voice"))
        cues.append({**_copy.deepcopy(old), "id": voice[-1], "on": twin[old["on"]]})
    return Change(new, list(twin.values()), overlays=made, cues=what.cues - len(voice), voice=voice, left=len(what.overlay) - made,
                  files=brought)


def copy(spec: dict, seq: Sequence, ids, t: float | None = None) -> Change:
    """take() and paste() in one."""
    return paste(spec, seq, take(spec, seq, ids), t)


# ---- other files ----------------------------------------------------------------------------------------------------
def _stamp(m: Media) -> dict | None:
    return fingerprint(m.path, m.duration, m.width, m.height)


def insert(spec: dict, seq: Sequence, ms: list[Media], t: float) -> Change:
    """The whole of other files, one after another, at final second t. A file that is already in the edit is not listed twice.
    Change.files: id of a new file -> its place in `ms`."""
    def key(path):
        return os.path.normcase(os.path.abspath(path))
    if not ms or len(seq.items) + len(ms) >= cs.MAX_CLIPS:
        return Change(spec, changed=False)
    listed = {f["id"] for f in spec["files"]}
    known = {key(x.path): k for k, x in seq.media.items() if not x.missing and k in listed}
    new, index = make_room(spec, seq, t)
    ids, brought = [], {}
    for k, m in enumerate(ms):
        fid = known.get(key(m.path))
        if fid is None:
            fid = known[key(m.path)] = cs.next_id(new["files"], "files")
            new["files"].append({"id": fid, "path": cs.store_path(seq.media[cs.MAIN].path, m.path), "source": _stamp(m)})
            brought[fid] = k
        ids.append(cs.next_id(new["clips"], "clips"))
        new["clips"].insert(index + k, {"id": ids[-1], "file": fid, "in": 0.0, "out": m.end, "speed": 1.0})
    return Change(new, ids, files=brought)


def relink(spec: dict, seq: Sequence, file_id: str, m: Media) -> Change:
    """"Choose the file again", and "Keep the edit" for a file that changed: the clips keep their times."""
    new = _copy.deepcopy(spec)
    row = next(f for f in new["files"] if f["id"] == file_id)
    row.update(path=cs.store_path(seq.media[cs.MAIN].path, m.path), source=_stamp(m))
    return Change(new, file=file_id)


# ---- overlays and cues on the timeline ----------------------------------------------------------------------------------
def cover(seq: Sequence, start: float, end: float, old: list[dict] = ()) -> list[dict]:
    """Final seconds -> one part per clip. Where the overlay runs on over a clip's edge, `old` reach beyond it is kept."""
    fps = float(seq.fps)
    a, b = round(start * fps), round(end * fps)
    before = {p["clip"]: p for p in old}
    parts = []
    for p in seq.items:
        lo, hi, c = max(a, p.out), min(b, p.out + p.n), p.clip
        if hi <= lo:
            continue
        was = before.get(c.id, {"from": c.start, "to": c.end})
        parts.append({"clip": c.id,
                      "from": min(was["from"], c.start) if lo == p.out else _time(c.start + (lo - p.out) * c.speed / fps),
                      "to": max(was["to"], c.end) if hi == p.out + p.n else _time(c.start + (hi - p.out) * c.speed / fps)})
    return parts


def add_overlay(spec: dict, seq: Sequence, look: dict, start: float, end: float) -> tuple[Change, str]:
    """(change, id of the overlay): on top of the others."""
    new, parts = _start(spec, seq), cover(seq, start, end)
    if not parts or len(new["overlay"]) >= cs.v1.MAX_OVERLAYS:
        return Change(spec, changed=False), ""
    fid = cs.next_id(new["overlay"], "overlay")
    new["overlay"].append({"id": fid, **look, "parts": parts})
    return Change(new), fid


def set_overlay_span(spec: dict, seq: Sequence, overlay_id: str, start: float, end: float) -> Change:
    new = _start(spec, seq)
    fx = next(f for f in new["overlay"] if f["id"] == overlay_id)
    parts = cover(seq, start, end, fx["parts"])
    if not parts:
        return Change(spec, changed=False)
    fx["parts"] = parts
    return Change(new)


def _over(a: list[tuple[int, int]], b: list[tuple[int, int]]) -> bool:
    return any(x0 < y1 and y0 < x1 for x0, x1 in a for y0, y1 in b)


def restack(spec: dict, seq: Sequence, overlay_id: str, step: int) -> Change:
    """step 1: in front of the next overlay that is on at the same time, -1: behind it. So every step can be seen."""
    rows = spec["overlay"]
    i = next(k for k, fx in enumerate(rows) if fx["id"] == overlay_id)
    mine = cs.visible(rows[i], seq)
    to = next((k for k in (range(i + 1, len(rows)) if step > 0 else range(i - 1, -1, -1)) if _over(mine, cs.visible(rows[k], seq))), None)
    if to is None:
        return Change(spec, changed=False)
    new = _start(spec, seq)
    new["overlay"].insert(to, new["overlay"].pop(i))
    return Change(new)


def add_cue(spec: dict, seq: Sequence, t: float, text: str = "") -> tuple[Change, str]:
    here = seq.at(t) if t < seq.length else None
    if here is None or len(spec["voice"]["cues"]) >= vo.MAX_CUES:
        return Change(spec, changed=False), ""
    new = _start(spec, seq)
    cid = cs.next_id(new["voice"]["cues"], "voice")
    cue = {k: v for k, v in vo.new_cue(cid, "", text).items() if k not in ("start", "end", "anchor")}
    new["voice"]["cues"].append({**cue, "on": here[0].id, "at": _time(here[1])})
    return Change(new), cid


def place_cue(spec: dict, seq: Sequence, cue_id: str, t: float) -> Change:
    """Drag, "Move to playhead" and the fixes of the warnings: the cue starts at final second t."""
    here = seq.at(t) if 0 <= t < seq.length else None
    if here is None:
        return Change(spec, changed=False)
    new = _start(spec, seq)
    cue = next(c for c in new["voice"]["cues"] if c["id"] == cue_id)
    for k in ("file", "lost"):
        cue.pop(k, None)
    cue.update(on=here[0].id, at=_time(here[1]))
    return Change(new)
