"""Puts the cues of a voiceover plan (Markdown) into the edit of a video, so that vfast Editor shows them ready to record.

Run from gui/:  ..\\venv-gui\\Scripts\\python -m core.cueplan <video> [plan.md] [--dry-run]
Default plan: <video base>_edit.vo-plan.md. The video may be open in the editor, which shows the new cues after a few seconds; only an
editor from before 2026-12-24 must be closed first: it would write its own edit over this one.

One cue in the plan (anything else in the file is ignored):

    ### C01 · 0:02-0:38
    ... jangkar `v2` @ 7.3 dtk          the clip, and the second in that clip's FILE (as "on" / "at" in core/clipspec.py)
    > the text, on one or more lines

- Cues are only added. One that already stands at the same place is left alone, with its text and its takes: a plan can be read twice.
- A cue whose clip is gone, or does not show that moment any more, is left out and named.
- The edit as it was is kept as <base>.edit.before-cues.json (-2, -3, ...). No tkinter.
"""
import copy
import json
import os
import re
import shutil
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field

from core import clipspec as cs
from core import voiceover as vo
from core.sequence import Sequence
from core.sidecar import read_file, sidecar_path, write_sidecar

HEAD = re.compile(r"^###\s+(C\d+)\b", re.M)
ANCHOR = re.compile(r"(?:jangkar|anchor)\s+`(v\d+)`\s*@\s*(\d+(?:\.\d+)?)")
SAME = 0.05                             # seconds: closer than this is the same place


class PlanError(Exception):
    pass


@dataclass
class PlanCue:
    name: str
    on: str
    at: float
    text: str


@dataclass
class Result:
    spec: dict
    added: list[str] = field(default_factory=list)
    there: list[str] = field(default_factory=list)          # already in the edit
    left_out: list[str] = field(default_factory=list)       # "C07: why"


def parse(text: str) -> list[PlanCue]:
    heads, out = list(HEAD.finditer(text)), []
    for h, nxt in zip(heads, [*heads[1:], None]):
        body = re.split(r"^#{1,3}\s", text[h.end():nxt.start() if nxt else len(text)], maxsplit=1, flags=re.M)[0]
        a = ANCHOR.search(body)
        if not a:
            raise PlanError(f"{h[1]} has no anchor (jangkar `v2` @ 7.3).")
        said = " ".join(line.lstrip()[1:].strip() for line in body.splitlines() if line.lstrip().startswith(">"))
        out.append(PlanCue(h[1], a[1], float(a[2]), " ".join(said.split())))
    if not out:
        raise PlanError("No cues found in the plan.")
    return out


def add_cues(spec: dict, seq: Sequence, plan: list[PlanCue]) -> Result:
    res = Result(copy.deepcopy(spec))
    cues = res.spec["voice"]["cues"]
    for p in plan:
        if p.on not in seq or seq.final(p.on, p.at) is None:
            res.left_out.append(f"{p.name}: clip {p.on} " + ("does not show that moment" if p.on in seq else "is not in the edit"))
        elif any(c["on"] == p.on and abs(c["at"] - p.at) < SAME for c in cues):
            res.there.append(p.name)
        elif len(cues) >= vo.MAX_CUES:
            res.left_out.append(f"{p.name}: the edit is full ({vo.MAX_CUES} cues)")
        else:
            row = vo.new_cue(cs.next_id(cues, "voice"), "", p.text)
            cues.append({**{k: v for k, v in row.items() if k not in ("start", "end", "anchor")}, "on": p.on, "at": round(p.at, 6)})
            res.added.append(p.name)
    return res


def _keep(path: str) -> str:
    base = path[:-len(".json")] + ".before-cues"
    n = 1
    while os.path.exists(to := f"{base}{f'-{n}' if n > 1 else ''}.json"):
        n += 1
    shutil.copy2(path, to)
    return to


@contextmanager
def edit_of(video: str):
    """The edit of a video, to be changed by a program while the editor may be open: yields (spec, clips, save).
    save(spec) keeps the old file and returns its new name; it refuses when the file changed since it was read here."""
    from core.clip_render import load_media
    from editor.claim import Claim, follows
    path, open_there = sidecar_path(video, cs.EDIT), follows(video)
    if open_there is False:
        raise PlanError("The video is open in an older vfast Editor. Close it there first.")
    claim = None if open_there else Claim(video)              # an editor that opens it meanwhile says so
    try:
        was = cs.stamp(path)
        try:
            with open(path, encoding="utf-8") as f:
                version = json.load(f).get("version")
        except (OSError, ValueError, AttributeError) as exc:
            raise PlanError(f"The edit cannot be read: {exc}") from exc
        if version != cs.SPEC_VERSION:
            raise PlanError("The edit is of another version. Open the video once in vfast Editor, close it, and try again.")
        spec, warns = read_file(path, cs.EDIT)
        if spec is None or warns:                      # writing it back would lose what could not be read
            raise PlanError("The edit has parts that cannot be used: " + "; ".join(warns))

        def save(new: dict) -> str:
            kept = _keep(path)
            if cs.stamp(path) != was:
                os.remove(kept)
                raise PlanError("The edit was changed in the editor just now. Try again.")
            write_sidecar(video, new, cs.EDIT)
            return kept
        yield spec, cs.sequence_of(spec, load_media(video, spec)), save
    finally:
        if claim:
            claim.release()


def import_plan(video: str, plan_path: str, dry_run: bool = False) -> tuple[Result, Sequence, str]:
    """-> (what was done, the clips, the copy of the old edit or "")."""
    with open(plan_path, encoding="utf-8-sig") as f:
        plan = parse(f.read())
    with edit_of(video) as (spec, seq, save):
        res = add_cues(spec, seq, plan)
        return res, seq, save(res.spec) if res.added and not dry_run else ""


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--dry-run"]
    if not 1 <= len(args) <= 2:
        print(__doc__)
        return 2
    video = os.path.abspath(args[0])
    plan = args[1] if len(args) > 1 else os.path.splitext(video)[0] + "_edit.vo-plan.md"
    try:
        res, seq, kept = import_plan(video, plan, "--dry-run" in argv)
    except (PlanError, OSError, RuntimeError) as exc:
        print(f"Nothing changed. {exc}")
        return 1
    print(f"added {len(res.added)}, already there {len(res.there)}, left out {len(res.left_out)}"
          + (" (dry run, nothing written)" if "--dry-run" in argv else ""))
    for line in res.left_out:
        print("  left out", line)
    if kept:
        print("old edit kept as", kept)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
