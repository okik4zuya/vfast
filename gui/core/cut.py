import subprocess
import sys
from dataclasses import dataclass

from core.paths import ffmpeg_path
from core.media import audio_params, has_audio_stream, video_fps

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def parse_time(t: str) -> float:
    """HH:MM:SS[.mmm] -> seconds (float)."""
    t = t.strip()
    if not t:
        raise ValueError("empty time")
    main, _, frac = t.partition(".")
    parts = main.split(":")
    parts = [int(p) for p in parts]
    while len(parts) < 3:
        parts.insert(0, 0)
    hh, mm, ss = parts[-3:]
    seconds = hh * 3600 + mm * 60 + ss
    if frac:
        seconds += float(f"0.{frac}")
    return float(seconds)


def cut_media(input_path: str, remove_ranges: list[tuple[str, str]], total_duration: float,
              output_path: str, is_video: bool, log=print,
              preset: str = "fast", crf: int = 18) -> bool:
    """Keeps everything NOT covered by remove_ranges (complement cut)."""
    # Normalize + sort ranges by start, drop unparsable/empty rows.
    parsed = []
    for start, end in remove_ranges:
        if not start or not end:
            continue
        try:
            s, e = parse_time(start), parse_time(end)
        except ValueError:
            continue
        if e > s:
            parsed.append((s, e))
    parsed.sort(key=lambda r: r[0])

    has_audio = has_audio_stream(input_path) if is_video else True

    segments = []
    prev = 0.0
    idx = 0
    for start, end in parsed:
        if start > prev:
            idx += 1
            v_label = f"v{idx}"
            a_label = f"a{idx}"
            if is_video:
                segments.append(f"[0:v]trim=start={prev}:end={start},setpts=PTS-STARTPTS[{v_label}]")
            if has_audio:
                segments.append(f"[0:a]atrim=start={prev}:end={start},asetpts=PTS-STARTPTS[{a_label}]")
        prev = max(prev, end)

    if prev < total_duration:
        idx += 1
        v_label = f"v{idx}"
        a_label = f"a{idx}"
        if is_video:
            segments.append(f"[0:v]trim=start={prev}:end={total_duration},setpts=PTS-STARTPTS[{v_label}]")
        if has_audio:
            segments.append(f"[0:a]atrim=start={prev}:end={total_duration},asetpts=PTS-STARTPTS[{a_label}]")

    if idx == 0:
        log("[Cut] No valid segments to keep (whole file is removed?).")
        return False

    concat_parts = []
    for i in range(1, idx + 1):
        if is_video:
            concat_parts.append(f"[v{i}]")
        if has_audio:
            concat_parts.append(f"[a{i}]")

    v_flag = 1 if is_video else 0
    a_flag = 1 if has_audio else 0
    out_labels = []
    if is_video:
        out_labels.append("[outv]")
    if has_audio:
        out_labels.append("[outa]")

    filter_complex = ";".join(segments) + ";" + "".join(concat_parts) + \
        f"concat=n={idx}:v={v_flag}:a={a_flag}" + "".join(out_labels)

    cmd = [ffmpeg_path(), "-y", "-i", input_path, "-filter_complex", filter_complex]
    if is_video:
        cmd += ["-map", "[outv]"]
        if has_audio:
            cmd += ["-map", "[outa]"]
        cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-map", "[outa]", "-c:a", "libmp3lame", "-b:a", "192k"]
    cmd.append(output_path)

    log("[Cut] Cutting...")
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        encoding="utf-8",
        errors="replace",
        creationflags=_CREATE_NO_WINDOW,
    )
    for line in proc.stdout:
        log(line.rstrip())
    proc.wait()

    ok = proc.returncode == 0
    log("[Cut] Done." if ok else "[Cut] Failed.")
    return ok


# ---- speed-up ranges ------------------------------------------------------------------------------
MIN_SEG = 0.04          # shorter than ~1 frame: dropped from the plan
FACTOR_MIN, FACTOR_MAX = 1.25, 8.0


@dataclass(frozen=True)
class Seg:
    start: float
    end: float
    kind: str           # "keep" | "fast"


def parse_ranges(rows, total: float = 0.0) -> list[tuple[float, float]]:
    """[(start_text, end_text)] -> [(s, e)] seconds. Empty / unparsable / backwards rows are dropped, like
    cut_media does; with total > 0 rows are clipped to [0, total] (a row wholly outside disappears)."""
    out = []
    for start, end in rows:
        if not start or not end:
            continue
        try:
            s, e = parse_time(start), parse_time(end)
        except ValueError:
            continue
        if total > 0:
            s, e = max(s, 0.0), min(e, total)
        if e > s:
            out.append((s, e))
    return out


def merge_ranges(ranges) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def subtract_ranges(ranges, cuts) -> list[tuple[float, float]]:
    """`ranges` minus `cuts`; both must be sorted and non-overlapping (merge_ranges output)."""
    out = []
    for s, e in ranges:
        pos = s
        for cs, ce in cuts:
            if ce <= pos or cs >= e:
                continue
            if cs > pos:
                out.append((pos, cs))
            pos = max(pos, ce)
            if pos >= e:
                break
        if pos < e:
            out.append((pos, e))
    return out


def plan_segments(remove, fast, total: float) -> list[Seg]:
    """THE single source of truth for what the output contains (render, badge and simulation all use it).
    `remove`/`fast` are lists of (start_text, end_text) on the SOURCE timeline. Result: sorted, non-overlapping
    Seg(start, end, kind) with kind keep|fast. Remove wins over fast; overlapping fast rows are merged;
    segments shorter than MIN_SEG are dropped."""
    rem = merge_ranges(parse_ranges(remove, total))
    fst = subtract_ranges(merge_ranges(parse_ranges(fast, total)), rem)
    keep = subtract_ranges(subtract_ranges([(0.0, total)], rem), fst) if total > 0 else []
    plan = [Seg(s, e, "keep") for s, e in keep] + [Seg(s, e, "fast") for s, e in fst]
    plan.sort(key=lambda g: g.start)
    return [g for g in plan if g.end - g.start >= MIN_SEG]


def ranges_payload(plan: list[Seg], total: float, factor: float, audio_mode: str) -> dict:
    """What the mpv badge/simulation script gets: the render's own plan (never recomputed in Lua; whatever the
    segments do not cover is 'removed'). A plan that is just the whole video as one keep -> empty segs (nothing to show)."""
    trivial = (len(plan) == 1 and plan[0].kind == "keep" and plan[0].start <= 0.0005
               and plan[0].end >= total - 0.0005)
    segs = [] if trivial else [[round(g.start, 4), round(g.end, 4), g.kind] for g in plan]
    return {"segs": segs, "total": round(total, 4), "factor": float(factor),
            "audio": "keep" if audio_mode == "keep" else "mute"}


def atempo_chain(factor: float) -> str:
    """atempo only accepts 0.5-2.0 per stage in older builds: split e.g. 3 -> atempo=2,atempo=1.5."""
    stages, f = [], float(factor)
    while f > 2.0 + 1e-9:
        stages.append(2.0)
        f /= 2.0
    stages.append(f)
    return ",".join(f"atempo={round(x, 6):g}" for x in stages)


def _num(x: float) -> str:
    return f"{x:.6f}".rstrip("0").rstrip(".") or "0"


def build_filter(plan: list[Seg], has_audio: bool, factor: float, audio_mode: str, fps: str,
                 audio_rate: int = 44100, audio_layout: str = "stereo") -> str:
    """One filter_complex: trim every segment, speed the `fast` ones up, concat. Every video branch ends in
    fps=<source fps> and every audio branch in the same rate/format, so concat inputs are uniform."""
    parts, concat = [], []
    f = _num(factor)
    a_tail = f"aresample={audio_rate},aformat=sample_fmts=fltp:channel_layouts={audio_layout}"
    for i, g in enumerate(plan, 1):
        s, e = _num(g.start), _num(g.end)
        if g.kind == "fast":
            v = f"[0:v]trim=start={s}:end={e},setpts=(PTS-STARTPTS)/{f},fps={fps}[v{i}]"
        else:
            v = f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS,fps={fps}[v{i}]"
        parts.append(v)
        concat.append(f"[v{i}]")
        if has_audio:
            a = f"[0:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS"
            if g.kind == "fast":
                a += "," + atempo_chain(factor)
                if audio_mode != "keep":
                    a += ",volume=0"    # not anullsrc: the length stays exactly that of the sped-up video
            parts.append(f"{a},{a_tail}[a{i}]")
            concat.append(f"[a{i}]")
    n = len(plan)
    outs = "[outv][outa]" if has_audio else "[outv]"
    return ";".join(parts) + ";" + "".join(concat) + f"concat=n={n}:v=1:a={1 if has_audio else 0}{outs}"


def cut_speed_media(input_path: str, remove_ranges, fast_ranges, factor: float, audio_mode: str,
                    total_duration: float, output_path: str, log=print,
                    preset: str = "fast", crf: int = 18) -> bool:
    """Cut + speed-up in ONE re-encode. Without usable fast rows it IS cut_media (identical command)."""
    if not parse_ranges(fast_ranges, total_duration):
        return cut_media(input_path, remove_ranges, total_duration, output_path, is_video=True,
                         log=log, preset=preset, crf=crf)
    if not FACTOR_MIN <= factor <= FACTOR_MAX:
        log(f"[Cut] Speed factor must be between {FACTOR_MIN:g} and {FACTOR_MAX:g}.")
        return False
    plan = plan_segments(remove_ranges, fast_ranges, total_duration)
    if not plan:
        log("[Cut] No valid segments to keep (whole file is removed?).")
        return False

    has_audio = has_audio_stream(input_path)
    rate, layout = audio_params(input_path) if has_audio else (44100, "stereo")
    graph = build_filter(plan, has_audio, factor, audio_mode, video_fps(input_path), rate, layout)
    cmd = [ffmpeg_path(), "-y", "-i", input_path, "-filter_complex", graph, "-map", "[outv]"]
    if has_audio:
        cmd += ["-map", "[outa]"]
    cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    cmd.append(output_path)

    n_fast = sum(1 for g in plan if g.kind == "fast")
    log(f"[Cut] Cutting + speeding up {n_fast} range(s) at {factor:g}x ({len(plan)} segments)...")
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
        encoding="utf-8", errors="replace", creationflags=_CREATE_NO_WINDOW,
    )
    for line in proc.stdout:
        log(line.rstrip())
    proc.wait()
    proc.stdout.close()
    ok = proc.returncode == 0
    log("[Cut] Done." if ok else "[Cut] Failed.")
    return ok
