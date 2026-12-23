"""Changing an edit made of clips (core/clipspec.py). Pure: every function takes the spec and its Sequence and returns a
Change with a NEW spec; the old one is untouched (undo keeps it). The caller builds the Sequence again afterwards.

What overlays and cues do:
    split    a part of an overlay stays on every half that shows some of it, with its full reach: pulling an edge back
             out never uncovers something that was blurred. A cue goes to the half that holds its moment.
    trim     only hides; nothing is changed on overlays and cues
    delete   overlays go with their clip; cues stay, without a clip and silent
    copy     overlays are copied (as new, independent ones), cues are not
    move     both follow the content
"""
import copy as _copy
import os
from dataclasses import dataclass, field

from core import clipspec as cs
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
    overlays: int = 0            # delete: overlays that are gone; copy: overlays made
    file: str = ""               # insert: the id of the file (its Media goes into the caller's table)


def _start(spec: dict, seq: Sequence) -> dict:
    """A copy to work on, its clips written out."""
    new = _copy.deepcopy(spec)
    if new["clips"] is None:
        new["clips"] = [{"id": p.clip.id, "file": p.clip.file, "in": p.clip.start, "out": p.clip.end, "speed": p.clip.speed}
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


def set_speed(spec: dict, seq: Sequence, clip_id: str, speed: float) -> Change:
    new = _start(spec, seq)
    _row(new, clip_id)["speed"] = round(min(max(float(speed), cs.SPEED_MIN), cs.SPEED_MAX), 6)
    return Change(new, [clip_id])


def move(spec: dict, seq: Sequence, ids, index: int) -> Change:
    """The clips `ids` (they keep their order) before the clip that is now at `index`; the number of clips = at the end."""
    new, ids = _start(spec, seq), set(ids)
    rows = new["clips"]
    taken = [c for c in rows if c["id"] in ids]
    new["clips"] = ([c for c in rows[:index] if c["id"] not in ids] + taken + [c for c in rows[index:] if c["id"] not in ids])
    return Change(new, [c["id"] for c in taken], changed=[c["id"] for c in new["clips"]] != [c["id"] for c in rows])


def make_room(spec: dict, seq: Sequence, t: float) -> tuple[dict, int]:
    """(spec, index) for something new at final second t; a clip in the way is split."""
    at = round(t * float(seq.fps))
    res = split(spec, seq, t)
    if res.changed:
        return res.spec, next(k for k, c in enumerate(res.spec["clips"]) if c["id"] == res.ids[0])
    return _start(spec, seq), sum(p.out < at for p in seq.items)


def copy(spec: dict, seq: Sequence, ids, t: float | None = None) -> Change:
    """Copies of the clips at final second t; t None = "Copy to start", after the copies already made that way."""
    chosen = [_copy.deepcopy(c) for c in _start(spec, seq)["clips"] if c["id"] in set(ids)]
    if not chosen or len(seq.items) + len(chosen) >= cs.MAX_CLIPS:
        return Change(spec, changed=False)
    # taken from the edit as it is: make_room may split the very clip that is copied
    looks = [(fx["id"], [dict(p) for p in fx["parts"]]) for fx in spec["overlay"]]
    if t is None:
        new = _start(spec, seq)
        index = next((k for k, c in enumerate(new["clips"]) if not c.get("lead")), len(new["clips"]))
    else:
        new, index = make_room(spec, seq, t)
    twin = {}
    for k, c in enumerate(chosen):
        twin[c["id"]] = cs.next_id(new["clips"], "clips")
        c["id"] = twin[c["id"]]
        c.pop("lead", None)
        if t is None:
            c["lead"] = True
        new["clips"].insert(index + k, c)
    made = 0
    for fx_id, parts in looks:
        parts = [dict(p, clip=twin[p["clip"]]) for p in parts if p["clip"] in twin]
        if parts and len(new["overlay"]) < cs.v1.MAX_OVERLAYS:
            k = next(i for i, fx in enumerate(new["overlay"]) if fx["id"] == fx_id)
            new["overlay"].insert(k + 1, {**_copy.deepcopy(new["overlay"][k]), "id": cs.next_id(new["overlay"], "overlay"),
                                          "parts": parts})
            made += 1
    return Change(new, list(twin.values()), overlays=made,
                  cues=sum(c["on"] in twin and cs.cue_start(c, seq) is not None for c in spec["voice"]["cues"]))


# ---- other files ----------------------------------------------------------------------------------------------------
def _stamp(m: Media) -> dict | None:
    return fingerprint(m.path, m.duration, m.width, m.height)


def insert(spec: dict, seq: Sequence, m: Media, t: float) -> Change:
    """The whole of another file as a clip at final second t. A file that is already in the edit is not listed twice."""
    same = next((k for k, x in seq.media.items() if not x.missing and any(f["id"] == k for f in spec["files"])
                 and os.path.normcase(os.path.abspath(x.path)) == os.path.normcase(os.path.abspath(m.path))), "")
    if len(seq.items) + 1 >= cs.MAX_CLIPS:
        return Change(spec, changed=False)
    new, index = make_room(spec, seq, t)
    fid = same or cs.next_id(new["files"], "files")
    if not same:
        new["files"].append({"id": fid, "path": cs.store_path(seq.media[cs.MAIN].path, m.path), "source": _stamp(m)})
    clip = {"id": cs.next_id(new["clips"], "clips"), "file": fid, "in": 0.0, "out": m.end, "speed": 1.0}
    new["clips"].insert(index, clip)
    return Change(new, [clip["id"]], file=fid)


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
