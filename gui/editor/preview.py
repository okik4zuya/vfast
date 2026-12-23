"""What the player gets for an edit: the row of clips, the graph drawn over it, and the speeds. No tkinter."""
from dataclasses import replace

from core import clipspec as cs
from core.clip_render import black_file, silence_file
from core.sequence import Media, Sequence, edl, joined, silence_needed

ROTATE = {0: "", 90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}


def row(seq: Sequence, folder: str) -> tuple[str, int]:
    """(EDL, audio track); ("", 1) = no clips. A clip whose file is gone is black and silent. What that needs is made in
    `folder`. The same text means: the player shows the right row already."""
    if not seq.items:
        return "", 1
    longest = {}
    for p in seq.items:
        if seq.media[p.clip.file].missing:
            longest[p.clip.file] = max(longest.get(p.clip.file, 0.0), p.clip.end)
    black = {k: Media(black_file(folder, t), t, 64, 36, fps=seq.fps) for k, t in longest.items()}
    line = joined(Sequence([replace(p.clip, speed=1.0) for p in seq.items], seq.fps, {**seq.media, **black}))
    quiet = silence_needed(line)
    return edl(line, silence_file(folder, quiet) if quiet else "")


def fit(seq: Sequence) -> str:
    """Filters that turn the picture upright and bring files of another shape to the size of the project."""
    main = seq.media[cs.MAIN]
    out = [ROTATE[main.rotation]] if main.rotation else []
    if any((m.width, m.height, m.sar) != (main.width, main.height, main.sar) for m in (seq.media[p.clip.file] for p in seq.items)):
        out.append(f"scale={main.width}:{main.height}:force_original_aspect_ratio=decrease,"
                   f"pad={main.width}:{main.height}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    return ",".join(out)


def speeds(spec: dict, seq: Sequence) -> dict:
    """For assets/mpv/vfast_clips.lua."""
    fps = float(seq.fps)
    return {"segs": [[round(p.player, 6), round(p.player + p.length, 6), p.clip.speed, round(p.out / fps, 6)] for p in seq.items],
            "length": round(seq.length, 6), "audio": spec["fast_audio"]}
