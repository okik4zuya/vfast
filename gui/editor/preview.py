"""What the player gets for an edit: the row of clips, the graph drawn over it, and the speeds. No tkinter."""
from dataclasses import replace

from core import clipspec as cs
from core import style as st
from core.clip_render import _full_range, black_file, silence_file
from core.sequence import Media, Sequence, edl, joined, silence_needed

ROTATE = {0: "", 90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}


def row(seq: Sequence, folder: str) -> tuple[str, int]:
    """(EDL, audio track); ("", 1) = no clips. A clip whose file is gone is black and silent (of an audio project only silent). What that needs is made in
    `folder`. The same text means: the player shows the right row already."""
    if not seq.items:
        return "", 1
    longest = {}
    for p in seq.items:
        if seq.media[p.clip.file].missing:
            longest[p.clip.file] = max(longest.get(p.clip.file, 0.0), p.clip.end)
    if seq.media[cs.MAIN].has_video:
        black = {k: Media(black_file(folder, t), t, 64, 36, fps=seq.fps) for k, t in longest.items()}
    else:
        black = {k: Media(silence_file(folder, t), t, fps=seq.fps, has_audio=True, has_video=False) for k, t in longest.items()}
    line = joined(Sequence([replace(p.clip, speed=1.0) for p in seq.items], seq.fps, {**seq.media, **black}))
    quiet = silence_needed(line)
    return edl(line, silence_file(folder, quiet) if quiet else "")


def fit(seq: Sequence) -> str:
    """Filters that turn the picture upright and bring files of another shape to the size of the project. The player itself
    must not turn anything (--video-rotate=no): it would do so after these filters."""
    main, used = seq.media[cs.MAIN], [seq.media[p.clip.file] for p in seq.items]
    size = ""
    if any((m.width, m.height, m.sar) != (main.width, main.height, main.sar) for m in used):
        size = (f"scale={main.width}:{main.height}:force_original_aspect_ratio=decrease,"
                f"pad={main.width}:{main.height}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    turns = sorted({m.rotation for m in used})
    if len(turns) < 2:
        return ",".join(x for x in (ROTATE[turns[0]] if turns else "", size) if x)
    # A filter cannot turn some frames and not others. So every frame is turned each way that occurs and brought to the size of
    # the project, and the one that is right for the clip lies on top.
    size = size or f"scale={main.width}:{main.height},setsar=1"
    parts = ["split" + (f"={len(turns)}" if len(turns) > 2 else "") + "".join(f"[turn{r}]" for r in turns)]
    parts += [f"[turn{r}]{ROTATE[r] + ',' if r else ''}{size}[up{r}]" for r in turns]
    under = f"up{turns[0]}"
    for r in turns[1:]:
        spans: list[list[float]] = []
        for p, m in zip(seq.items, used):
            if m.rotation == r:
                if spans and abs(spans[-1][1] - p.player) < 1e-6:
                    spans[-1][1] = p.player + p.length
                else:
                    spans.append([p.player, p.player + p.length])
        on = "+".join(f"gte(t,{a:.6f})*lt(t,{b:.6f})" for a, b in spans)
        parts.append(f"[{under}][up{r}]overlay=enable='{on}'" + (f"[on{r}]" if r != turns[-1] else ""))
        under = f"on{r}"
    return ";".join(parts)


def under(spec: dict, seq: Sequence) -> str:
    """All that happens to the picture before the overlays: fit(), then the Styles."""
    return ",".join(x for x in (fit(seq), st.player_colors(spec["style"], seq, _full_range(seq.media[cs.MAIN]))) if x)


def speeds(spec: dict, seq: Sequence) -> dict:
    """For assets/mpv/vfast_clips.lua."""
    fps = float(seq.fps)
    fade = st.fade_frames(spec["style"], seq.frames, seq.fps) / fps
    return {"segs": [[round(p.player, 6), round(p.player + p.length, 6), p.clip.speed, round(p.out / fps, 6),
                      *([p.clip.mute, p.clip.gain] if p.clip.gain else [True] if p.clip.mute else [])] for p in seq.items],
            "length": round(seq.length, 6), "audio": cs.fast_sound(spec, seq.media[cs.MAIN]), **({"fade": round(fade, 6)} if fade else {})}
