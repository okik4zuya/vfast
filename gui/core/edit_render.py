"""What every render of vfast Editor needs, whatever the edit looks like: reading a video (`probe`), the sound of the
result (original sound silent under the cues, voice) and `Render`, which runs ffmpeg with progress, Stop and a log.
The render itself is core/clip_render.py. No tkinter.

Files are written as `.part` and renamed when complete, so a stopped render never leaves one that looks finished.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from fractions import Fraction

from core import editspec
from core import voiceover as vo
from core.formats import EXTS, FORMATS
from core.paths import ffmpeg_path, ffprobe_path
from core.render import SPEED_TIERS
from core.timemap import frame_rate

_FLAGS = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if sys.platform == "win32" else 0
QUALITY = {"full": SPEED_TIERS["balanced"], "draft": ("ultrafast", 28)}
DRAFT_HEIGHT = 480
RAMP = 0.02               # s: fade of the original sound at a cue's edges (inside the cue; no click)
COPY_CODECS = ("h264", "hevc")
COPY_EXTS = (".mp4", ".m4v", ".mov", ".mkv")


class RenderError(Exception):
    pass


class Stopped(Exception):
    pass


# ---- source ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Source:
    path: str
    duration: float
    width: int                   # as shown (a phone video's rotation applied)
    height: int
    fps: Fraction
    codec: str = ""
    has_audio: bool = False
    rate: int = 44100
    layout: str = "stereo"
    rotation: int = 0            # degrees clockwise needed to show it upright: 0 | 90 | 180 | 270


def pick_fps(real: str, average: str) -> Fraction:
    """r_frame_rate, unless it is a time base in disguise (variable frame rate): then the average, rounded."""
    def read(text):
        try:
            return Fraction(text)
        except (ValueError, ZeroDivisionError):
            return Fraction(0)
    r, avg = read(real), read(average)
    if 1 <= r <= 120 and (avg <= 0 or r <= 2.5 * avg or r <= 30):
        return r
    return Fraction(min(max(round(avg), 1), 120)) if avg > 0 else frame_rate(None)


def probe(path: str) -> Source:
    """Raises RenderError when the file has no video that can be read."""
    try:
        out = subprocess.run([ffprobe_path(), "-v", "error", "-show_entries",
                              "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,"
                              "sample_rate,channels:stream_disposition=attached_pic:stream_side_data=rotation",
                              "-of", "json", path], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             creationflags=_FLAGS)
        data = json.loads(out.stdout or "{}")
    except (OSError, ValueError) as exc:
        raise RenderError(f"cannot read the video ({exc})") from exc
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float((data.get("format") or {}).get("duration") or 0.0)
    if not v or not v.get("width") or duration <= 0:
        raise RenderError((out.stderr or "").strip()[-300:] or "no video in this file")
    turn = next((int(d["rotation"]) for d in v.get("side_data_list") or [] if "rotation" in d), 0)
    rotation = -turn % 360
    w, h = int(v["width"]), int(v["height"])
    if rotation in (90, 270):
        w, h = h, w
    return Source(path, duration, w, h, pick_fps(v.get("r_frame_rate", ""), v.get("avg_frame_rate", "")),
                  v.get("codec_name", ""), a is not None, int((a or {}).get("sample_rate") or 44100),
                  "mono" if (a or {}).get("channels") == 1 else "stereo", rotation if rotation % 90 == 0 else 0)


# ---- the sound ------------------------------------------------------------------------------------------------
def piecewise(var: str, points: list[tuple[str, str]], first: str) -> str:
    """ffmpeg expression: `first` before the first point, then the value of the last (limit, value) with var >= limit.
    A balanced tree: hundreds of points cost ~10 comparisons per frame and never reach the parser's depth limit."""
    values = [first] + [v for _, v in points]

    def tree(lo: int, hi: int) -> str:
        if lo == hi:
            return values[lo]
        mid = (lo + hi + 1) // 2
        return f"if(lt({var},{points[mid - 1][0]}),{tree(lo, mid - 1)},{tree(mid, hi)})"
    return tree(0, len(points))


def cue_spans(placements: list, total: float) -> list[tuple[float, float]]:
    """Output seconds in which a cue sounds, joined where they touch."""
    out: list[list[float]] = []
    for p in sorted(placements, key=lambda p: p.start):
        s, e = p.start, min(p.start + p.duration, total)
        if e <= s:
            continue
        if out and s <= out[-1][1] + 2 * RAMP:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def duck_expr(spans: list[tuple[float, float]]) -> str:
    """Volume of the original sound over t: 0 inside the spans, 1 outside, short ramps just inside."""
    points = []
    for s, e in spans:
        r = min(RAMP, (e - s) / 2)
        points += [(f"{s:.4f}", f"1-(t-{s:.4f})/{r:.4f}"), (f"{s + r:.4f}", "0"),
                   (f"{e - r:.4f}", f"(t-{e - r:.4f})/{r:.4f}"), (f"{e:.4f}", "1")]
    return piecewise("t", points, "1")


def sound_graph(total: float, rate: int, original: bool, voice: bool, spans=(), music: str = "", fade: float = 0.0) -> str | None:
    """[0:a] original, [1:a] voice -> [out]; None = a video without any sound. `music`: the filters of the input after these two
    ([2:a], or [1:a] without a voice); it brings its own volume, and there is always a limiter then.
    `fade`: seconds in which the original comes in at the start and goes out at the end; voice and music do not."""
    fmt = f"aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts=stereo"
    end = f"apad=whole_dur={total:.6f},atrim=end={total:.6f}[out]"
    parts, more = [], voice or bool(music)
    if original:
        duck = f",asetnsamples=n=128:p=0,volume=eval=frame:volume='{duck_expr(list(spans))}'" if spans else ""
        duck += f",afade=t=in:d={fade:.6f},afade=t=out:st={total - fade:.6f}:d={fade:.6f}" if fade else ""
        parts.append(f"[0:a]aresample={rate}:async=1:first_pts=0,{fmt}{duck}" + ("[orig]" if more else f",{end}"))
    if voice:
        parts.append(f"[1:a]{fmt}" + ("[voice]" if original or music else f",{end}"))
    if music:
        names = ["[orig]"] * original + ["[voice]"] * voice + ["[music]"]
        parts.append(f"[{1 + voice}:a]{music},aresample={rate},{fmt}[music]")
        mix = f"amix=inputs={len(names)}:duration=longest:dropout_transition=0:normalize=0," if len(names) > 1 else ""
        parts.append(f"{''.join(names)}{mix}alimiter=limit=0.97:level=0:latency=1,{end}")
    elif original and voice:
        limit = "" if spans else "alimiter=limit=0.97:level=0:latency=1,"      # both at once can get too loud
        parts.append(f"[orig][voice]amix=inputs=2:duration=longest:normalize=0,{limit}{end}")
    return ";\n".join(parts) or None


# ---- running ------------------------------------------------------------------------------------------------------
@dataclass
class Result:
    ok: bool = False
    stopped: bool = False
    error: str = ""
    output: str = ""
    picture: str = ""            # made | reused | copied (no step 1 needed)
    skipped: tuple = ()          # voiceover.skipped_lines of cues without usable audio
    outputs: list = field(default_factory=list)      # a file per clip: the finished ones (`output` is their folder)


def default_output(video: str, quality: str = "full", fmt: str = "mp4") -> str:
    return f"{os.path.splitext(video)[0]}_edit{'_draft' if quality == 'draft' else ''}{FORMATS[fmt].ext}"


def named_output(video: str, name: str = "", quality: str = "full", fmt: str = "mp4") -> str:
    """The file beside the video that gets `name` (with or without .mp4, .mp3, ...); "" = the usual one."""
    name = _base(name)
    if not name:
        return default_output(video, quality, fmt)
    return os.path.join(os.path.dirname(video), f"{name}{'_draft' if quality == 'draft' else ''}{FORMATS[fmt].ext}")


def _base(name: str) -> str:
    name = name.strip()
    ext = next((x for x in EXTS if name.lower().endswith(x)), "")
    return name[:-len(ext)].rstrip() if ext else name


def name_problem(name: str) -> str:
    """Why Windows cannot have a file of this name; "" = it can."""
    name = _base(name)
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        return 'A file name cannot have any of these:  < > : " / \\ | ? *'
    if name.endswith("."):
        return "A file name cannot end with a dot."
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.IGNORECASE):
        return f"Windows keeps the name {name} for itself."
    return "This name is too long." if len(name) > 200 else ""


def log_file(video: str) -> str:
    return os.path.join(editspec.work_dir(video), "render.log")


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _remove_part(path: str) -> None:
    """The file of an ffmpeg that was just ended: Windows may hold it for a moment longer."""
    for _ in range(20):
        _remove(path)
        if not os.path.exists(path):
            return
        time.sleep(0.05)


class Render:
    """One render. run() blocks (call it from a worker), stop() may come from another thread.
    on_progress(step, fraction): step "picture" | "voice", 0..1."""

    def __init__(self, video: str, spec: dict, output: str = "", quality: str = "full",
                 on_progress=lambda step, fraction: None, fmt: str = "mp4"):
        self.video, self.spec, self.quality, self.fmt = video, spec, quality, fmt
        self.output = output or default_output(video, quality, fmt)
        self.on_progress = on_progress
        self._proc = None
        self._stop = threading.Event()
        self._log = None

    def stop(self):
        self._stop.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def run(self) -> Result:
        res = Result(output=self.output)
        work = editspec.work_dir(self.video)
        try:
            if os.path.normcase(os.path.abspath(self.output)) == os.path.normcase(os.path.abspath(self.video)):
                raise RenderError("the output must not be the source video")
            os.makedirs(work, exist_ok=True)
            with open(log_file(self.video), "w", encoding="utf-8") as self._log:
                self._run(res)
            res.ok = True
        except Stopped:
            res.stopped = True
        except (RenderError, vo.VoiceoverError, OSError, ValueError, KeyError) as exc:
            res.error = str(exc) or type(exc).__name__
            try:
                with open(log_file(self.video), "a", encoding="utf-8") as f:
                    f.write(f"\nFAILED: {res.error}\n")
            except OSError:
                pass
        return res

    def _run(self, res: Result):
        raise NotImplementedError

    def _keep_only(self, prefix: str, keep: str):
        folder = os.path.dirname(keep)
        for name in os.listdir(folder):
            if name.startswith(prefix) and name != os.path.basename(keep):
                _remove(os.path.join(folder, name))

    def _check(self):
        if self._stop.is_set():
            raise Stopped

    def _ffmpeg(self, args: list[str], step: str, total: float, part: str, cwd: str, first: float = 0.0):
        """Runs ffmpeg; `part` is removed unless it finished."""
        self._check()
        cmd = [ffmpeg_path(), "-hide_banner", "-nostats", "-progress", "pipe:1", "-y", *args]
        self._log.write(subprocess.list2cmdline(cmd) + "\n")
        self._log.flush()
        ok = False
        try:
            self._proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                          stderr=self._log, text=True, encoding="utf-8", errors="replace",
                                          creationflags=_FLAGS)
            if self._stop.is_set():                # stop() came while it was being started
                self._proc.terminate()
            with self._proc as proc:
                for line in proc.stdout:
                    key, _, value = line.strip().partition("=")
                    if key == "out_time_us" and value.lstrip("-").isdigit() and total > 0:
                        done = min(max(int(value) / 1e6 / total, 0.0), 1.0)
                        self.on_progress(step, first + (1 - first) * done)
            self._check()
            if proc.returncode != 0:
                raise RenderError(self._last_words())
            ok = True
        finally:
            self._proc = None
            if not ok:
                _remove_part(part)

    def _last_words(self) -> str:
        """ffmpeg's own reason, from the log."""
        self._log.flush()
        with open(self._log.name, encoding="utf-8", errors="replace") as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
        for ln in reversed(lines):
            if "No space left" in ln:
                return "the disk is full"
        errors = [ln for ln in lines if "rror" in ln or "nvalid" in ln]
        return (errors or lines or ["ffmpeg failed"])[-1][-300:]
