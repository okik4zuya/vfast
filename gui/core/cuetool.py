"""What Claude needs to write and revise the voiceover of an edit, without opening the editor (skill `vfast-voiceover`).

Run from gui/:  ..\\venv-gui\\Scripts\\python -m core.cuetool <command> <video> ...

    cues   <video> [--out work.json]        every cue: start, words, time; --out: the texts, to be edited and given to `set`
    set    <video> work.json [--dry-run]    writes the texts that were changed in work.json; nothing else of the edit
    look   <video> --out DIR [--every 2] [--from S] [--to S] [--cols 2]      pictures of the finished video, only where it changes
    anchor <video> S [S ...]                final seconds (or m:ss) -> clip and second, as a plan names a place
    check  <video> [plan.md]                what a plan would give: cues without a place, too long, too close

<video> is the ORIGINAL recording, not the render; its edit is <base>.edit.json. All times are those of the finished video.
The editor may be open: it shows what `set` wrote after a few seconds, as one step of undo. No tkinter."""
import argparse
import copy
import json
import os
import subprocess
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

from core import clipspec as cs
from core import cueplan as cp
from core import voiceover as vo
from core.paths import ffmpeg_path
from core.sequence import Sequence

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
WIDTH = {1: 1366, 2: 760, 3: 520, 4: 400}         # px of one picture, by the number beside each other
SAME = 0.004                                      # part of the picture that must be another one to count as a change


def clock(t: float) -> str:
    return f"{int(t) // 60}:{t % 60:04.1f}"


def seconds(text: str) -> float:
    out = 0.0
    for part in str(text).split(":"):
        out = out * 60 + float(part)
    return out


# ---- cues ---------------------------------------------------------------------------------------------------
def facts(video: str, spec: dict, seq: Sequence) -> list[dict]:
    """The cues in the order of the video; start None = not heard."""
    voice, home = cs.voice_out(spec, seq), cs.voice_home(video)
    rate, out = vo.get_rate(*vo.rate_key(spec["voice"])), []
    for n, cue in enumerate(cs.ordered_cues(spec, seq), 1):
        i = vo.cue_index(voice["cues"], cue["id"])
        b = None if i is None else vo.cue_budget(voice, i, home, seq.length, rate)
        out.append({"n": n, "id": cue["id"], "start": cs.cue_start(cue, seq), "text": cue["text"], "words": vo.count_words(cue["text"]),
                    "seconds": b.seconds if b else 0.0, "slot": b.slot if b else None, "over": bool(b and b.status == "over"),
                    "recorded": bool(cue["take"] or cue["clip"])})
    return out


def line(f: dict) -> str:
    where = "not heard" if f["start"] is None else clock(f["start"])
    room = "" if f["slot"] is None else f" of {f['slot']:.0f}"
    return (f"Cue {f['n']} ({f['id']})  {where}  {f['words']} words, {f['seconds']:.0f}{room} s" + (", TOO LONG" if f["over"] else "")
            + (", recorded" if f["recorded"] else ""))


def read(video: str) -> tuple[dict, Sequence]:
    with cp.edit_of(video) as (spec, seq, _):
        return spec, seq


def texts(rows: list[dict]) -> dict:
    return {f["id"]: {"cue": f["n"], "was": f["text"], "text": f["text"]} for f in rows}


def set_texts(video: str, work: dict, dry_run: bool = False) -> tuple[list[str], list[str], str]:
    """-> (ids that were changed, "c5: why not" of the others, the copy of the old edit or ""). A cue whose text is not `was` any
    more was edited meanwhile: it stays as it is."""
    done, left = [], []
    with cp.edit_of(video) as (spec, _, save):
        new = copy.deepcopy(spec)
        cues = {c["id"]: c for c in new["voice"]["cues"]}
        for i, w in work.items():
            if not (isinstance(w, dict) and isinstance(w.get("was"), str) and isinstance(w.get("text"), str)):
                raise cp.PlanError(f"{i} needs \"was\" and \"text\".")
            if w["text"] == w["was"]:
                continue
            if i not in cues:
                left.append(f"{i}: there is no such cue any more")
            elif cues[i]["text"] != w["was"]:
                left.append(f"{i}: edited by the user meanwhile")
            else:
                cues[i]["text"] = w["text"]
                done.append(i)
        return done, left, save(new) if done and not dry_run else ""


# ---- places -------------------------------------------------------------------------------------------------
def anchor(seq: Sequence, t: float) -> str:
    here = seq.at(t) if 0 <= t < seq.length else None
    if here is None:
        raise cp.PlanError(f"{clock(t)} is not in the video ({clock(seq.length)} long).")
    return f"`{here[0].id}` @ {here[1]:.1f}"


def check(video: str, spec: dict, seq: Sequence, plan: list | None) -> tuple[list[str], list[str]]:
    """(problems, a line for every cue) of the edit, with the cues of the plan in it."""
    problems, names = [], {}
    if plan is not None:
        names = {}
        double = {p.name for k, p in enumerate(plan) if p.name in {q.name for q in plan[:k]}}
        problems += [f"{n} is there twice" for n in sorted(double)]
        res = cp.add_cues(spec, seq, plan)
        problems += res.left_out
        old = {c["id"] for c in spec["voice"]["cues"]}
        names = dict(zip([c["id"] for c in res.spec["voice"]["cues"] if c["id"] not in old], res.added))
        spec = res.spec
    rows = facts(video, spec, seq)
    for f in rows:
        name = names.get(f["id"], f"Cue {f['n']}")
        if f["start"] is None:
            problems.append(f"{name} is not heard: its place is not in the video")
        elif not f["text"].strip():
            problems.append(f"{name} has no text")
        elif f["over"]:
            problems.append(f"{name} is too long: about {f['seconds']:.0f} s, {f['slot']:.0f} s free")
        elif f["slot"] is None or f["slot"] <= 0:
            problems.append(f"{name} has no time before the next cue")
    return problems, [(names[f["id"]] + " = " if f["id"] in names else "") + line(f) for f in rows]


# ---- pictures ------------------------------------------------------------------------------------------------
def pictures(seq: Sequence, a: float, b: float, every: float, width: int):
    """(final second, picture) every so many seconds, clip after clip, each read in one go."""
    main = seq.media[cs.MAIN]
    height = round(width * main.height / main.width / 2) * 2
    ticks = [a + k * every for k in range(int(max(b - a - 1e-6, 0) / every) + 1)]
    for p in seq.items:
        start, end = seq.seconds(p)
        mine, m = [t for t in ticks if start <= t < end], seq.media[p.clip.file]
        if not mine or m.missing:
            continue
        at, step = seq.at(mine[0])[1], every * p.clip.speed
        cmd = [ffmpeg_path(), "-v", "error", "-ss", f"{at:.3f}", "-i", m.path, "-an", "-sn",
               "-vf", f"fps={1 / step:.8f}:round=up:start_time=0,scale={width}:{height}:force_original_aspect_ratio=decrease,"
                      f"pad={width}:{height}:-1:-1", "-frames:v", str(len(mine)), "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, creationflags=NOWIN) as proc:
            for t in mine:
                data = proc.stdout.read(width * height * 3)
                if len(data) < width * height * 3:
                    break
                yield t, Image.frombytes("RGB", (width, height), data)


def changed(a: Image.Image, b: Image.Image) -> bool:
    red, green, blue = ImageChops.difference(a, b).split()
    diff = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda v: 255 if v > 32 else 0)
    return diff.histogram()[255] / (a.width * a.height) > SAME


def look(seq: Sequence, folder: str, every: float = 2.0, a: float = 0.0, b: float | None = None, cols: int = 2) -> list[str]:
    """Sheets of pictures, each with its time and until when it stays the same."""
    if any(not m.width for m in seq.media.values()):
        raise cp.PlanError("A file of the edit is missing.")
    os.makedirs(folder, exist_ok=True)
    b, shots = min(b or seq.length, seq.length), []           # [from, until, picture]
    font, bar = ImageFont.truetype("segoeui.ttf", 18), 26
    out, per = [], cols * (cols + 1 if cols > 1 else 1)

    def sheet():
        w, h = shots[0][2].size
        rows = -(-len(shots) // cols)
        img = Image.new("RGB", (cols * w + (cols - 1) * 4, rows * (h + bar)), "black")
        draw = ImageDraw.Draw(img)
        for k, (t, until, pic) in enumerate(shots):
            x, y = k % cols * (w + 4), k // cols * (h + bar)
            draw.text((x + 6, y + 1), f"{clock(t)} - {clock(until)}", fill="yellow", font=font)
            img.paste(pic, (x, y + bar))
        out.append(os.path.join(folder, f"{len(out) + 1:03d}_{int(shots[0][0]) // 60:02d}m{int(shots[0][0]) % 60:02d}s.png"))
        img.save(out[-1])
        shots.clear()
    last = None
    for t, pic in pictures(seq, a, b, every, WIDTH.get(cols, 400)):
        if last is not None and not changed(last, pic):
            shots[-1][1] = min(t + every, b)
            continue
        if len(shots) == per:
            sheet()
        shots.append([t, min(t + every, b), pic])
        last = pic
    if shots:
        sheet()
    return out


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="core.cuetool", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    for name in ("cues", "set", "look", "anchor", "check"):
        p = sub.add_parser(name)
        p.add_argument("video")
        if name == "cues":
            p.add_argument("--out")
        elif name == "set":
            p.add_argument("work")
            p.add_argument("--dry-run", action="store_true")
        elif name == "look":
            p.add_argument("--out", required=True)
            p.add_argument("--every", type=float, default=2.0)
            p.add_argument("--from", dest="a", type=seconds, default=0.0)
            p.add_argument("--to", dest="b", type=seconds)
            p.add_argument("--cols", type=int, choices=sorted(WIDTH), default=2)
        elif name == "anchor":
            p.add_argument("at", nargs="+", type=seconds)
        else:
            p.add_argument("plan", nargs="?")
    o = ap.parse_args(argv)
    video = os.path.abspath(o.video)
    try:
        if o.do == "set":
            with open(o.work, encoding="utf-8-sig") as f:
                done, left, kept = set_texts(video, json.load(f), o.dry_run)
            print(f"changed {len(done)}: {', '.join(done) or '-'}" + (" (dry run, nothing written)" if o.dry_run else ""))
            for text in left:
                print("  left as it is:", text)
            if kept:
                print("old edit kept as", kept)
            return 1 if left else 0
        spec, seq = read(video)
        if o.do == "cues":
            rows = facts(video, spec, seq)
            print(f"{len(rows)} cues, video {clock(seq.length)}, {vo.get_rate(*vo.rate_key(spec['voice'])):.2f} words/s")
            for f in rows:
                print(f"\n{line(f)}\n{f['text']}")
            if o.out:
                with open(o.out, "w", encoding="utf-8") as f:
                    json.dump(texts(rows), f, ensure_ascii=False, indent=2)
        elif o.do == "anchor":
            for t in o.at:
                print(f"{clock(t)}  jangkar {anchor(seq, t)}")
        elif o.do == "look":
            made = look(seq, o.out, max(o.every, 0.1), o.a, o.b, o.cols)
            print(f"{len(made)} pictures in {o.out}, video {clock(seq.length)}")
        else:
            plan = None
            if o.plan:
                with open(o.plan, encoding="utf-8-sig") as f:
                    plan = cp.parse(f.read())
            problems, lines = check(video, spec, seq, plan)
            print("\n".join(lines))
            print(f"\n{len(problems)} problems" + "".join(f"\n  {p}" for p in problems))
            return 1 if problems else 0
    except (cp.PlanError, OSError, RuntimeError, ValueError) as exc:
        print(f"Nothing changed. {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
