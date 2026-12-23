"""vfast Editor's render: two steps, one video encode. No tkinter.

    1 Picture  <base>.edit/picture-<sig>.mp4   cut + speed-up + overlays in ONE ffmpeg graph; the original sound (cut the
                                               same way) as FLAC, so it is encoded to AAC only once, in step 2
    2 Voice    <base>.edit/voice-<sig>.flac    the cues on output time, then original sound (silent under the cues unless
               -> the output                   "keep") + voice -> AAC; the video stream is copied

`sig` covers everything that changes the picture. Same sig = step 1 is skipped: changed narration never encodes the
video again. An edit without cuts, speed-ups and overlays needs no step 1 at all (the source's own video is copied).
Files are written as `.part` and renamed when complete, so a stopped render never leaves one that looks finished.

Frames, not seconds: the source is first brought to a constant frame rate, `select` picks the frames TimeMap counted
and they are numbered anew. (cut.build_filter is not used: each of its segments may be a frame longer or shorter than
computed, which adds up over many cuts.)
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from fractions import Fraction

from core import editspec
from core import voiceover as vo
from core.cut import atempo_chain
from core.overlay import build_filter
from core.overlay_assets import picture_effect
from core.paths import ffmpeg_path, ffprobe_path
from core.render import SPEED_TIERS
from core.timemap import TimeMap, frame_rate

_FLAGS = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if sys.platform == "win32" else 0
PIPELINE_VERSION = 1
QUALITY = {"full": SPEED_TIERS["balanced"], "draft": ("ultrafast", 28)}
DRAFT_HEIGHT = 480
CACHE_PREFIX = {"full": "picture", "draft": "draft"}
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


# ---- step 1: the picture ---------------------------------------------------------------------------------------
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


def select_expr(tmap: TimeMap) -> str:
    f = f"{tmap.factor:.6g}"
    points, pos = [], 0
    for p in tmap.pieces:
        if p.a > pos:
            points.append((str(pos), "0"))
        m = f"(n-{p.a})"
        points.append((str(p.a), f"lt(ceil({m}/{f}-1e-9),ceil(({m}+1)/{f}-1e-9))" if p.fast else "1"))
        pos = p.b
    points.append((str(pos), "0"))
    return piecewise("n", points, "0")


def video_graph(tmap: TimeMap) -> str:
    """[0:v] -> [cut]: exactly tmap.output_frames frames, whatever the source's time stamps are."""
    last = tmap.pieces[-1].b
    base = f"[0:v]fps={tmap.fps}:start_time=0,tpad=stop=-1:stop_mode=clone,trim=end_frame={last}"
    pick = "" if tmap.unchanged else f",select='{select_expr(tmap)}'"
    return f"{base}{pick},setpts=N/({tmap.fps})/TB[cut]"


def audio_graph(tmap: TimeMap, src: Source, fast_audio: str) -> str:
    """[0:a] -> [outa]: every piece cut and padded to the samples its frames last."""
    fps, rate = tmap.fps, src.rate
    fmt = f"aformat=sample_fmts=s16:sample_rates={rate}:channel_layouts={src.layout}"
    heard = [k for k, p in enumerate(tmap.pieces) if not p.fast or fast_audio == "keep"]
    parts = []
    if heard:
        split = f",asplit={len(heard)}" if len(heard) > 1 else ""
        parts.append(f"[0:a]aresample={rate}:async=1:first_pts=0,{fmt}{split}" + "".join(f"[a{k}]" for k in heard))
    for k, p in enumerate(tmap.pieces):
        n = round((p.out + p.n) / fps * rate) - round(p.out / fps * rate)
        if k not in heard:
            parts.append(f"anullsrc=r={rate}:cl={src.layout},{fmt},atrim=end_sample={n}[p{k}]")
            continue
        tempo = f"{atempo_chain(tmap.factor)}," if p.fast else ""
        parts.append(f"[a{k}]atrim=start_sample={round(p.a / fps * rate)}:end_sample={round(p.b / fps * rate)},"
                     f"asetpts=PTS-STARTPTS,{tempo}{fmt},apad=whole_len={n},atrim=end_sample={n}[p{k}]")
    parts.append("".join(f"[p{k}]" for k in range(len(tmap.pieces))) + f"concat=n={len(tmap.pieces)}:v=0:a=1[outa]")
    return ";\n".join(parts)


@dataclass
class Picture:
    graph: str
    folder: str                  # ffmpeg runs here: the overlay pictures are read by bare name
    sig: str
    quality: str


def prepare_picture(spec: dict, src: Source, tmap: TimeMap, quality: str, folder: str) -> Picture:
    """The step-1 graph; overlay pictures are written into `folder`."""
    effects = []
    half = 0.5 / float(tmap.fps)           # frames whose number is in [start, end), also after rounding
    for fx in editspec.overlay_out(spec, tmap):
        ready = picture_effect(dict(fx, start=fx["start"] - half, end=fx["end"] - half), folder)
        if ready:
            if ready.get("path"):
                ready["path"] = os.path.basename(ready["path"])
            effects.append(ready)
    parts = [video_graph(tmap)]
    label = "cut"
    if effects:
        parts.append(build_filter(effects, False, input_label="cut", output_label="over", prefix="o",
                                  movie_images=True)[0])
        label = "over"
    height = min(src.height, DRAFT_HEIGHT) if quality == "draft" else src.height
    size = "" if (src.width % 2 == 0 and src.height % 2 == 0 and height == src.height) else f"scale=-2:{height // 2 * 2},"
    parts.append(f"[{label}]{size}format=yuv420p[outv]")
    if src.has_audio:
        parts.append(audio_graph(tmap, src, spec["fast_audio"]))
    graph = ";\n".join(parts)
    st = os.stat(src.path)
    key = json.dumps([PIPELINE_VERSION, quality, QUALITY[quality], graph, st.st_size, st.st_mtime])
    return Picture(graph, folder, hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], quality)


def needs_picture(spec: dict, src: Source, tmap: TimeMap, quality: str) -> bool:
    return not (quality == "full" and tmap.unchanged and not editspec.overlay_out(spec, tmap)
                and src.codec in COPY_CODECS and os.path.splitext(src.path)[1].lower() in COPY_EXTS)


def picture_file(video: str, sig: str, quality: str) -> str:
    return os.path.join(editspec.work_dir(video), f"{CACHE_PREFIX[quality]}-{sig}.mp4")


# ---- step 2: the sound ------------------------------------------------------------------------------------------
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


def sound_graph(total: float, rate: int, original: bool, voice: bool, spans=()) -> str | None:
    """[0:a] original, [1:a] voice -> [out]; None = a video without any sound."""
    fmt = f"aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts=stereo"
    end = f"apad=whole_dur={total:.6f},atrim=end={total:.6f}[out]"
    parts = []
    if original:
        duck = f",asetnsamples=n=128:p=0,volume=eval=frame:volume='{duck_expr(list(spans))}'" if spans else ""
        parts.append(f"[0:a]aresample={rate}:async=1:first_pts=0,{fmt}{duck}" + ("[orig]" if voice else f",{end}"))
    if voice:
        parts.append(f"[1:a]{fmt}" + ("[voice]" if original else f",{end}"))
    if original and voice:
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


def default_output(video: str, quality: str = "full") -> str:
    return f"{os.path.splitext(video)[0]}_edit{'_draft' if quality == 'draft' else ''}.mp4"


def log_file(video: str) -> str:
    return os.path.join(editspec.work_dir(video), "render.log")


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


class Render:
    """One render. run() blocks (call it from a worker), stop() may come from another thread.
    on_progress(step, fraction): step "picture" | "voice", 0..1."""

    def __init__(self, video: str, spec: dict, output: str = "", quality: str = "full",
                 on_progress=lambda step, fraction: None):
        self.video, self.spec, self.quality = video, spec, quality
        self.output = output or default_output(video, quality)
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
        src = probe(self.video)
        tmap = editspec.time_map(self.spec, src.fps, src.duration)
        if not tmap.pieces:
            raise RenderError("everything is removed: there is nothing to render")
        if needs_picture(self.spec, src, tmap, self.quality):
            picture = self._picture(src, tmap, res)
        else:
            picture, res.picture = self.video, "copied"
        self.on_progress("picture", 1.0)
        self._sound(src, tmap, picture, res)
        self.on_progress("voice", 1.0)

    def _picture(self, src: Source, tmap: TimeMap, res: Result) -> str:
        tmp = tempfile.mkdtemp(prefix="vfast-editor-render-")
        try:
            pic = prepare_picture(self.spec, src, tmap, self.quality, tmp)
            out = picture_file(self.video, pic.sig, self.quality)
            if os.path.isfile(out) and abs(vo.audio_duration(out) - tmap.output_length) < 0.5:
                res.picture = "reused"
                return out
            part = out + ".part"
            with open(os.path.join(tmp, "graph.txt"), "w", encoding="utf-8") as f:
                f.write(pic.graph)
            preset, crf = QUALITY[self.quality]
            cmd = ["-i", os.path.abspath(self.video), "-/filter_complex", "graph.txt", "-map", "[outv]"]
            cmd += ["-map", "[outa]", "-c:a", "flac"] if src.has_audio else []
            cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-f", "mp4", os.path.abspath(part)]
            self._ffmpeg(cmd, "picture", tmap.output_length, part, tmp)
            os.replace(part, out)
            res.picture = "made"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self._keep_only(CACHE_PREFIX[self.quality] + "-", out)
        return out

    def _sound(self, src: Source, tmap: TimeMap, picture: str, res: Result):
        total, home = tmap.output_length, editspec.voice_home(self.video)
        plan = vo.mix_plan(editspec.voice_out(self.spec, tmap), home, total)
        res.skipped = tuple(vo.skipped_lines(plan))
        voice = None
        if plan.placements:
            sig = hashlib.sha256(f"{vo.preview_signature(plan.placements, total)}|{src.rate}".encode()).hexdigest()[:16]
            voice = os.path.join(editspec.work_dir(self.video), f"voice-{sig}.flac")
            if not os.path.isfile(voice):
                part = voice + ".part"
                try:
                    vo.build_timeline_audio(plan.placements, total, part, src.rate, progress=lambda k, n: self._check())
                    self._check()
                    os.replace(part, voice)
                finally:
                    _remove(part)
            self._keep_only("voice-", voice)
        self.on_progress("voice", 0.1)
        spans = cue_spans(plan.placements, total) if self.spec["original"] != "keep" else []
        graph = sound_graph(total, src.rate, src.has_audio, voice is not None, spans)
        part = self.output + ".part"
        cmd = ["-i", os.path.abspath(picture)] + (["-i", os.path.abspath(voice)] if voice else [])
        tmp = tempfile.mkdtemp(prefix="vfast-editor-render-")
        try:
            if graph:
                with open(os.path.join(tmp, "graph.txt"), "w", encoding="utf-8") as f:
                    f.write(graph)
                cmd += ["-/filter_complex", "graph.txt"]
            cmd += ["-map", "0:v:0", "-c:v", "copy"]
            cmd += ["-map", "[out]", "-c:a", "aac", "-b:a", "192k"] if graph else []
            cmd += ["-movflags", "+faststart", "-f", "mp4", os.path.abspath(part)]
            self._ffmpeg(cmd, "voice", total, part, tmp, 0.1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        try:
            os.replace(part, self.output)
        except OSError as exc:
            _remove(part)
            raise RenderError(f"cannot write {os.path.basename(self.output)}: is it open in a player?") from exc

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
                _remove(part)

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
