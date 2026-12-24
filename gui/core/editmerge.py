"""An edit that was changed in two places at once: in the open editor, and in its file by another program. Pure.

`merge(base, mine, theirs)`: base = the file as this editor last read or wrote it. What only one side changed is taken from that
side; what both changed stays as it is in the editor, and is named. Voice cues are compared one by one, and in a cue its text, its
place and its recordings apart, so new texts from outside and a recording made here meanwhile both stay. The rest of the edit
(clips, files, overlays, each voice setting) is compared as a whole: clips, files and overlays belong together."""
import copy
from dataclasses import dataclass, field

from core import clipspec as cs

GROUPS = (("text", "origin", "edited"), ("on", "at", "file", "lost"), ("takes", "take", "clip"))
PICTURE = ("files", "clips", "overlay")           # they name each other's ids: taken from one side together


@dataclass
class Merged:
    spec: dict                                               # only the keys of cs.EDITABLE
    cues: list[str] = field(default_factory=list)            # ids that are other ones than in the editor (new, changed, gone)
    other: bool = False                                      # something besides the cues is another one than in the editor
    kept: list[str] = field(default_factory=list)            # ids of cues that both changed: the editor's stayed
    kept_other: bool = False


def _part(row: dict, keys) -> dict:
    return {k: row[k] for k in keys if k in row}


def _cue(base: dict, mine: dict, theirs: dict) -> tuple[dict, bool]:
    out, clash = {"id": mine["id"]}, False
    for keys in GROUPS:
        b, m, t = (_part(r, keys) for r in (base, mine, theirs))
        out.update(m if t == b or m == t else t if m == b else m)
        clash = clash or not (t == b or m == t or m == b)
    return copy.deepcopy({**{k: v for k, v in mine.items() if not any(k in g for g in GROUPS)}, **out}), clash


def _cues(base: list[dict], mine: list[dict], theirs: list[dict], res: Merged) -> list[dict]:
    b, m, t = ({r["id"]: r for r in rows} for rows in (base, mine, theirs))
    out = []
    for i, row in m.items():
        if i in t and i in b:
            new, clash = _cue(b[i], row, t[i])
            if clash:
                res.kept.append(i)
        elif i in b and row == b[i]:                         # deleted outside
            res.cues.append(i)
            continue
        else:
            new = copy.deepcopy(row)
            if i in b:                                       # deleted outside, changed here
                res.kept.append(i)
        if new != row:
            res.cues.append(i)
        out.append(new)
    for i, row in t.items():
        if i in b:
            if i not in m and row != b[i]:                   # deleted here, changed outside
                res.kept.append(i)
        elif i not in m or row != m[i]:                      # new outside; its id can be taken here meanwhile
            new = copy.deepcopy(row)
            if i in m:
                new["id"] = cs.next_id([*out, *mine, *theirs], "voice")
            out.append(new)
            res.cues.append(new["id"])
    return out


def merge(base: dict, mine: dict, theirs: dict) -> Merged:
    res = Merged({k: copy.deepcopy(mine[k]) for k in cs.EDITABLE})

    def choose(b, m, t) -> bool:
        """True = take theirs."""
        if t == b or t == m:
            return False
        if m == b:
            res.other = True
            return True
        res.kept_other = True
        return False
    singles = [k for k in cs.EDITABLE if k not in PICTURE and k != "voice"]
    for keys in (PICTURE, *((k,) for k in singles)):
        if choose(*([s[k] for k in keys] for s in (base, mine, theirs))):
            res.spec.update({k: copy.deepcopy(theirs[k]) for k in keys})
    voice = res.spec["voice"]
    for k in voice:
        if k != "cues" and choose(*(s["voice"][k] for s in (base, mine, theirs))):
            voice[k] = copy.deepcopy(theirs["voice"][k])
    voice["cues"] = _cues(*(s["voice"]["cues"] for s in (base, mine, theirs)), res)
    clips = {r["id"] for r in res.spec["clips"]} if res.spec["clips"] is not None else {"v1"}
    files = {f["id"] for f in res.spec["files"]}
    for c in voice["cues"]:                                  # its clip can be gone on the side the clips came from
        if c["on"] is not None and c["on"] not in clips:
            c.update(on=None, file=cs.MAIN, lost=0.0)
        elif c["on"] is None and c.get("file") not in files:
            c["file"] = cs.MAIN
    return res
