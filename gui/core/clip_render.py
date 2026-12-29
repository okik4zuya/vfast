"""Render of an edit made of clips (core/clipspec.py): one small encode per clip, joined without encoding. No tkinter.

    1 Picture  <base>.edit/clips/<quality>-<sig>.mp4   each clip with its overlays: project size and rate, exact frames
    2 Voice    <base>.edit/voice-<sig>.flac            the cues on final time (core/voiceover.py)
      Music    <base>.edit/music/<sig>.flac            the Music track in pieces (core/music_render.py), if there is one
               -> the output                           the clip files copied one after another + original sound, cut to
                                                       exact samples and fed through a pipe, + voice -> AAC

`sig` covers what is seen in a clip, not where it stands: another order, a copy or other narration encodes nothing, one
changed clip encodes one. As an audio file (core/formats.py) only the sound is made. A long clip is cut into pieces of a minute for this (`pieces`), so a change encodes that minute
and not an hour. Files are written as `.part` and renamed when complete, so after a Stop the finished clips are
used again. Clip files nobody uses are deleted after a successful render.

Frames: ffmpeg starts at a key frame well before the clip and hands over everything from there with its time stamps;
`fps=round=up` then takes, for each project frame, the last one at or before its moment (core/sequence.py). So variable
frame rates, missing frames and other rates need no special care.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
from dataclasses import dataclass, replace
from fractions import Fraction

from core import clipspec as cs
from core import edit_render as er
from core import music as mu
from core import music_render as mr
from core import style as st
from core import voiceover as vo
from core.cut import atempo_chain
from core.edit_render import RenderError, Result, Stopped, _FLAGS, _remove, _remove_part, sound_graph
from core.formats import FORMATS, rate_for
from core.media import is_audio
from core.overlay import build_filter
from core.overlay_assets import picture_effect
from core.paths import ffmpeg_path, ffprobe_path
from core.sequence import TOL, Clip, Media, Placed, Sequence

PIPELINE_VERSION = 1
LEAD = 0.5                   # s before a clip at which ffmpeg starts at the latest (open GOPs; sound decoders warm up)
FADE = 0.005                 # s of fade at both ends of a piece of original sound: a hard cut clicks
PIECE = 60.0                 # s of a long clip in one clip file; clips up to half as long again stay whole
AUDIO_GRID = Fraction(100)   # "frames" per second of an audio project
SAMPLE = 4                   # bytes: 16 bit, stereo


# ---- files -----------------------------------------------------------------------------------------------------
def _fraction(text, default=Fraction(0)) -> Fraction:
    try:
        return Fraction(str(text).replace(":", "/"))
    except (ValueError, ZeroDivisionError):
        return default


def _seconds(text) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def probe_media(path: str) -> Media:
    """Raises RenderError when the file has no video that can be read; an audio file (by its name) needs sound instead."""
    if is_audio(path):
        return probe_audio(path)
    src = er.probe(path)
    try:
        out = subprocess.run([ffprobe_path(), "-v", "error", "-show_entries",
                              "format=start_time:stream=codec_type,start_time,sample_aspect_ratio,pix_fmt,color_range,color_space,"
                              "color_primaries,color_transfer:stream_disposition=attached_pic", "-of", "json", path],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_FLAGS)
        data = json.loads(out.stdout or "{}")
    except (OSError, ValueError) as exc:
        raise RenderError(f"cannot read the video ({exc})") from exc
    v = next(s for s in data["streams"] if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic"))
    begin = _seconds((data.get("format") or {}).get("start_time"))
    sar = _fraction(v.get("sample_aspect_ratio", "1:1"), Fraction(1))
    sar = sar if sar > 0 else Fraction(1)
    colors = tuple("" if v.get(k) in (None, "unknown", "reserved") else v[k]
                   for k in ("color_range", "color_space", "color_primaries", "color_transfer"))
    return Media(path, src.duration, src.width, src.height, src.fps, src.codec, src.has_audio, src.rate, src.layout, src.rotation,
                 round(max(_seconds(v.get("start_time")) - begin, 0.0), 6), begin, 1 / sar if src.rotation in (90, 270) else sar,
                 v.get("pix_fmt", ""), colors)


def probe_audio(path: str) -> Media:
    """An audio file: no picture (a cover does not count), a grid of 10 ms for cuts (whole samples at 44.1 and 48 kHz)."""
    try:
        out = subprocess.run([ffprobe_path(), "-v", "error", "-select_streams", "a:0", "-show_entries",
                              "format=duration,start_time:stream=codec_name,sample_rate,channels", "-of", "json", path],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_FLAGS)
        data = json.loads(out.stdout or "{}")
    except (OSError, ValueError) as exc:
        raise RenderError(f"cannot read the audio file ({exc})") from exc
    if not data.get("streams"):
        raise RenderError("there is no sound in this file" if data.get("format") else (out.stderr or "").strip()[-300:] or "it cannot be read")
    a, whole = data["streams"][0], data.get("format") or {}
    begin, seconds = _seconds(whole.get("start_time")), _seconds(whole.get("duration"))
    if os.path.splitext(path)[1].lower() in (".mp3", ".aac"):
        counted = _packet_seconds(path)
        # A header that tells how much silence the encoder put in front (begin) is exact to the sample; the packets have the silence
        # at the end too. Without one ffprobe guesses from the bit rate: a file that is half silent came out as 1168 s for 120.
        if counted > 0 and not (begin > 0 and 0 <= counted - seconds < 0.08):
            seconds = counted
    if seconds <= 0:
        seconds = mr.measure(path)[2]                # nothing says it: all of it is read
    return Media(path, seconds, fps=AUDIO_GRID, codec=a.get("codec_name", ""), has_audio=True, rate=int(a.get("sample_rate") or 44100),
                 layout="mono" if a.get("channels") == 1 else "stereo", begin=begin, has_video=False)


def _packet_seconds(path: str) -> float:
    """The length by going through all packets without decoding them (1 h: about a second); 0 = it did not work."""
    out = subprocess.run([ffmpeg_path(), "-v", "error", "-nostats", "-nostdin", "-progress", "pipe:1", "-i", path, "-map", "0:a:0", "-c", "copy",
                          "-f", "null", "-"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                         creationflags=_FLAGS)
    found = re.findall(r"out_time_us=(\d+)", out.stdout)
    return int(found[-1]) / 1e6 if found and not out.returncode else 0.0


def probe_beside(path: str, main: Media) -> Media:
    """A further file of the edit. A video takes no audio files as clips: its clips need a picture."""
    m = probe_media(path)
    if main.has_video and not m.has_video:
        raise RenderError("no video in this file")
    return m


def load_media(video: str, spec: dict, main: Media | None = None) -> dict[str, Media]:
    """file id -> Media of every file of the edit. Only m1 must be there; one that cannot be read is `missing`."""
    main = main or probe_media(video)
    out = {cs.MAIN: main}
    for f in spec["files"]:
        if f["id"] != cs.MAIN:
            path = cs.real_path(video, f)
            try:
                out[f["id"]] = probe_beside(path, main)
            except RenderError:
                out[f["id"]] = cs.missing_media(path, f["source"], main.fps)
    return out


# ---- picture ------------------------------------------------------------------------------------------------------
def fit_box(m: Media, main: Media) -> tuple[int, int, int, int]:
    """(w, h, x, y): where a file's picture goes in the project's frame, in whole even pixels, bars round it."""
    W, H = main.width, main.height
    if (m.width, m.height, m.sar) == (W, H, main.sar):
        return W, H, 0, 0
    aspect = Fraction(m.width, m.height) * m.sar / main.sar            # width : height in pixels of the project
    w, h = (W, W / aspect) if aspect >= Fraction(W, H) else (H * aspect, H)
    w, h = (min(max(round(x / 2) * 2, 2), full) for x, full in ((w, W), (h, H)))
    return w, h, (W - w) // 4 * 2, (H - h) // 4 * 2


def _rgb(m: Media) -> bool:
    return m.pix_fmt.startswith(("rgb", "bgr", "gbr", "argb", "abgr", "0rgb", "0bgr", "pal"))


def _matrix(m: Media) -> str:
    """What a player assumes when the file does not say it."""
    known = "" if _rgb(m) else m.colors[1]
    return known or ("bt709" if m.width >= 1280 or m.height > 576 else "smpte170m")


def _full_range(m: Media) -> bool:
    return not _rgb(m) and (m.colors[0] in ("pc", "jpeg", "full") or m.pix_fmt.startswith("yuvj"))


def fit_filters(m: Media, main: Media) -> str:
    """Any picture -> the project's size, pixel format and colours. The colour tags are written out in full, also as
    "unknown": they end up in the header of the clip file, and that must be the same in all of them."""
    w, h, x, y = fit_box(m, main)
    out = []
    if m.path != main.path or _rgb(main):
        source = "" if _rgb(m) else f":in_color_matrix={_matrix(m)}:in_range={'pc' if _full_range(m) else 'tv'}"
        out.append(f"scale={w}:{h}{source}:out_color_matrix={_matrix(main)}:out_range={'pc' if _full_range(main) else 'tv'}")
    out.append("format=yuv420p")
    if (w, h) != (main.width, main.height):
        out.append(f"pad={main.width}:{main.height}:{x}:{y}")
    _, matrix, primaries, transfer = ("",) * 4 if _rgb(main) else main.colors
    rng = "pc" if _full_range(main) else "tv" if main.colors[0] and not _rgb(main) else "unknown"
    out.append(f"setsar={main.sar.numerator}/{main.sar.denominator}")
    out.append(f"setparams=range={rng}:colorspace={matrix or 'unknown'}:color_primaries={primaries or 'unknown'}"
               f":color_trc={transfer or 'unknown'}:chroma_location=left")
    return ",".join(out)


def pick_filters(seq: Sequence, p: Placed, seek: float) -> str:
    """Exactly p.n frames at the project's rate out of what ffmpeg reads from `seek` on."""
    c = p.clip
    at = c.start + seq.slack(c.file) - seek
    speed = "" if c.speed == 1 else f"/{c.speed:.6g}"
    return (f"settb=AVTB,setpts='(PTS-{at:.6f}/TB){speed}',fps={seq.fps}:start_time=0:round=up,"
            f"tpad=stop=-1:stop_mode=clone,trim=end_frame={p.n}")


def output_size(main: Media, quality: str) -> tuple[int, int]:
    W, H = main.width // 2 * 2, main.height // 2 * 2
    if quality == "draft" and H > er.DRAFT_HEIGHT:
        return max(round(main.width * er.DRAFT_HEIGHT / main.height / 2) * 2, 2), er.DRAFT_HEIGHT
    return W, H


def timescale(fps: Fraction) -> int:
    """Ticks per second in which a frame is a whole number, fine enough for the joined file (30 fps: 15360)."""
    k = 1
    while fps.numerator * k < 10000:
        k *= 2
    return fps.numerator * k


@dataclass
class ClipJob:
    placed: Placed
    graph: str
    seek: float
    sig: str


def clip_job(spec: dict, seq: Sequence, p: Placed, quality: str, folder: str) -> ClipJob:
    """What has to be encoded for one clip; the pictures of its overlays are written into `folder`."""
    m, main, fps = seq.media[p.clip.file], seq.media[cs.MAIN], float(seq.fps)
    effects = []
    for look, a, b in cs.clip_overlays(spec, seq, p.clip.id):
        ready = picture_effect(dict(look, start=max((a - 0.5) / fps, 0.0), end=(b - 0.5) / fps), folder)
        if ready:
            if ready.get("path"):
                ready["path"] = os.path.basename(ready["path"])
            effects.append(ready)
    seek = round(max(p.clip.start - LEAD, 0.0), 6)
    # noise goes before the frames are picked: there it knows the pictures before the clip, so nothing is seen where a piece begins
    first = st.denoise(st.name_of(spec["style"], p.clip.style))
    colors = "".join(f",{x}" for x in st.clip_colors(spec["style"], p.clip.style, _full_range(main)))
    parts = [f"[0:v]{first + ',' if first else ''}{pick_filters(seq, p, seek)},{fit_filters(m, main)}{colors}[fit]"]
    label = "fit"
    if effects:
        parts.append(build_filter(effects, False, input_label="fit", output_label="over", prefix="o", movie_images=True)[0])
        label = "over"
    w, h = output_size(main, quality)
    size = "" if (w, h) == (main.width, main.height) else f"scale={w}:{h},setsar={main.sar.numerator}/{main.sar.denominator},"
    fade = st.fade_filters(st.fade_frames(spec["style"], seq.frames, seq.fps), p.out, p.n, seq.frames, seq.fps)
    parts.append(f"[{label}]{fade + ',' if fade else ''}{size}format=yuv420p[outv]")
    graph = ";\n".join(parts)
    file = os.stat(m.path)
    key = json.dumps([PIPELINE_VERSION, quality, er.QUALITY[quality], graph, seek, file.st_size, file.st_mtime])
    return ClipJob(p, graph, seek, hashlib.sha256(key.encode("utf-8")).hexdigest()[:20])


def pieces(spec: dict, seq: Sequence) -> tuple[dict, Sequence]:
    """The same frames with every long clip cut up, only for the clip files. The cuts stand at whole minutes of the FILE, so a
    trimmed start or a split somewhere leaves the other pieces as they are, and their files are used again."""
    clips, parts = [], {}
    for p in seq.items:
        c, m, fps = p.clip, seq.media[p.clip.file], float(seq.fps)
        step, cuts = PIECE * max(round(c.speed), 1), []
        if p.length > 1.5 * step:
            for k in range(int(c.start // step) + 1, int(c.end // step) + 1):
                cut = c.start + seq.span(c.id, m.snap(k * step), c.end)[0] * c.speed / fps          # a border between two project frames
                near = m.snap(cut)
                cut = near if abs(near - cut) < TOL else round(cut, 6)
                if min(cut - c.start, c.end - cut) > step / 12:
                    cuts.append(cut)
        new, edges = [], [c.start, *cuts, c.end]
        for k, (a, b) in enumerate(zip(edges, edges[1:])):
            early = 0.0
            if k and c.speed == 1 and m.fps == seq.fps:            # frame for frame: begin on the frame that is shown there, so a
                early = a - m.snap(m.frame_at(a))                  # clip that began between two frames gives the same pieces
            new.append((replace(c, id=f"{c.id}/{k}", start=round(a - early, 6), end=round(b - early, 6)), early))
        if len(new) > 1 and Sequence([n for n, _ in new], seq.fps, seq.media).frames == p.n:
            parts[c.id] = new
            clips += [n for n, _ in new]
        else:
            clips.append(c)
    if not parts:
        return spec, seq

    def spread(part):
        if part["clip"] not in parts:
            return [part]
        return [dict(part, clip=c.id, **{"from": part["from"] - early, "to": part["to"] - early}) for c, early in parts[part["clip"]]
                if part["from"] - early < c.end and part["to"] - early > c.start]
    overlay = [dict(fx, parts=[x for part in fx["parts"] for x in spread(part)]) for fx in spec["overlay"]]
    return dict(spec, overlay=overlay), Sequence(clips, seq.fps, seq.media)


def untouched(spec: dict, seq: Sequence, quality: str) -> bool:
    """The whole video as it is: its own picture is copied."""
    m = seq.media[cs.MAIN]
    if len(seq.items) != 1 or quality != "full":
        return False
    p = seq.items[0]
    return (p.clip.file == cs.MAIN and p.clip.speed == 1 and p.clip.start <= m.first + seq.slack(cs.MAIN)
            and p.clip.end >= m.end - seq.slack(cs.MAIN) and not cs.clip_overlays(spec, seq, p.clip.id)
            and not st.clip_colors(spec["style"], p.clip.style) and not st.denoise(st.name_of(spec["style"], p.clip.style))
            and not st.fade_frames(spec["style"], seq.frames, seq.fps)
            and m.codec in er.COPY_CODECS and os.path.splitext(m.path)[1].lower() in er.COPY_EXTS)


# ---- clip files -----------------------------------------------------------------------------------------------------
def clips_dir(video: str) -> str:
    return os.path.join(cs.work_dir(video), "clips")


def mp4_info(path: str) -> tuple[int, bytes] | None:
    """(frames, decoder settings) of a clip file, read from its index. None = not a complete file.
    Read here and not by ffprobe: 0.1 s for each of 100 finished clips would be the longest part of a render."""
    def boxes(f, start, end):
        while start + 8 <= end:
            f.seek(start)
            size, kind = struct.unpack(">I4s", f.read(8))
            head = 8
            if size == 1:
                size, head = struct.unpack(">Q", f.read(8))[0], 16
            size = size or end - start
            if size < head or start + size > end:
                return
            yield kind, start + head, start + size
            start += size

    def find(f, start, end, *names):
        for kind, a, b in boxes(f, start, end):
            if kind == names[0]:
                return (a, b) if len(names) == 1 else find(f, a, b, *names[1:])
        return None

    try:
        total = os.path.getsize(path)
        with open(path, "rb") as f:
            table = find(f, 0, total, b"moov", b"trak", b"mdia", b"minf", b"stbl")
            sizes, desc = (find(f, *table, k) for k in (b"stsz", b"stsd")) if table else (None, None)
            if not sizes or not desc:
                return None
            f.seek(sizes[0] + 8)
            count = struct.unpack(">I", f.read(4))[0]
            f.seek(desc[0])
            settings = f.read(desc[1] - desc[0])
            k = settings.find(b"avcC")
            return count, settings[k:k - 4 + struct.unpack(">I", settings[k - 4:k])[0]] if k >= 4 else b""
    except (OSError, struct.error, TypeError):
        return None


# ---- original sound ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class SoundRun:
    """Clips whose sound follows on without a cut (a split alone must not be heard)."""
    file: str
    start: float
    end: float
    speed: float
    first: int                   # samples of the finished sound
    last: int
    mute: bool = False
    gain: float = 0.0            # dB


def sound_runs(seq: Sequence, rate: int) -> list[SoundRun]:
    runs: list[SoundRun] = []
    whole = True                 # the clip before lasts exactly its frames
    for p in seq.items:
        c = p.clip
        a, b = (round(k * rate / seq.fps) for k in (p.out, p.out + p.n))
        last = runs[-1] if runs else None
        if last and whole and (last.file, last.speed, last.mute, last.gain) == (c.file, c.speed, c.mute, c.gain) and abs(last.end - c.start) < 1e-4:
            runs[-1] = replace(last, end=c.end, last=b)
        else:
            runs.append(SoundRun(c.file, c.start, c.end, c.speed, a, b, c.mute, c.gain))
        whole = abs(p.n * c.speed / float(seq.fps) - p.length) < 1e-3
    return runs


def sound_filters(run: SoundRun, rate: int, lead: float, mono: bool = False) -> str:
    """mono: a mono file as it is on both sides; ffmpeg's own way to stereo makes it 3 dB quieter."""
    n = run.last - run.first
    fade = min(max(round(FADE * rate), 1), max(n // 2, 1))
    tempo = "" if run.speed == 1 else f"{atempo_chain(run.speed)},"
    fmt = f"aformat=sample_fmts=s16:sample_rates={rate}:channel_layouts=stereo"
    gain = f"volume={run.gain:.6f}dB:precision=float," if run.gain else ""
    if run.gain > 0:                                 # louder than the file can be: a limiter, not a cut
        gain += f"alimiter=limit=0.97:level=0:latency=1,apad=whole_len={n},atrim=end_sample={n},"
    return (f"aresample={rate}:async=1:first_pts=0,{'pan=stereo|c0=c0|c1=c0,' if mono else ''}{fmt},atrim=start_sample={round(lead * rate)}"
            f":end_sample={round((lead + run.end - run.start) * rate)},asetpts=PTS-STARTPTS,{tempo}{fmt},apad=whole_len={n},"
            f"atrim=end_sample={n},{gain}afade=t=in:ss=0:ns={fade},afade=t=out:ss={n - fade}:ns={fade}")


# ---- running --------------------------------------------------------------------------------------------------------------
@dataclass
class ClipResult(Result):
    encoded: int = 0             # clip files made in this render
    reused: int = 0              # clips (or pieces) of the edit whose file was already there (a copy of a clip counts too)


class ClipRender(er.Render):
    """Same use as edit_render.Render: run() blocks, stop() from another thread, on_progress("picture" | "voice", 0..1)."""

    def __init__(self, video: str, spec: dict, output: str = "", quality: str = "full",
                 on_progress=lambda step, fraction: None, fmt: str = "mp4"):
        """fmt: of core/formats.py; all but "mp4" are the sound alone."""
        super().__init__(video, spec, output, quality, self._relay, fmt)
        self._tell = on_progress
        self._share = (0.0, 0.0)             # of the picture: done before this clip, this clip
        self._helper = None
        self._voice_folder = None            # None = kept beside the clip files, for the next render
        self._row = None                     # the Music track of the whole video in pieces; None = no music
        self._part_of = None                 # final second at which the clip starts that becomes a file of its own
        self._mono = False                   # all that is heard is mono, and so is the file

    def _relay(self, step: str, fraction: float):
        if step == "clip":
            step, fraction = "picture", self._share[0] + self._share[1] * fraction
        self._tell(step, fraction)

    def stop(self):
        super().stop()
        proc = self._helper
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def run(self) -> ClipResult:
        self._res = ClipResult(output=self.output)
        res = super().run()
        for k in ("ok", "stopped", "error"):
            setattr(self._res, k, getattr(res, k))
        return self._res

    def _run(self, _res):
        seq = cs.sequence_of(self.spec, load_media(self.video, self.spec))
        if not seq.items:
            raise RenderError("everything is removed: there is nothing to render")
        self._usable(seq, seq.items, [self.output])
        self._protect_songs([self.output])
        self._read_music(seq)
        with tempfile.TemporaryDirectory(prefix="vfast-editor-render-", ignore_cleanup_errors=True) as tmp:
            files = self._make(seq, tmp, self._res)
        if files is not None:
            self._tidy({os.path.basename(p) for p in files})
        mr.tidy(self.video, self._row or [], self._began)
        for name in os.listdir(cs.work_dir(self.video)):          # big files of the first version, of no use any more
            if re.fullmatch(r"(picture|draft)-[0-9a-f]{16}\.mp4", name):
                _remove(os.path.join(cs.work_dir(self.video), name))
        self.on_progress("voice", 1.0)

    def _usable(self, seq: Sequence, items: list[Placed], outputs: list[str]):
        def key(path):
            return os.path.normcase(os.path.abspath(path))
        for p in items:
            if seq.media[p.clip.file].missing:
                raise RenderError(f"a file of this edit is gone: {seq.media[p.clip.file].path}")
        if FORMATS[self.fmt].picture and not seq.media[cs.MAIN].has_video:
            raise RenderError("an audio file has no picture: choose an audio format")
        if {key(p) for p in outputs} & {key(seq.media[p.clip.file].path) for p in seq.items}:
            raise RenderError("the output must not be a file that is used in the edit")

    def _protect_songs(self, outputs: list[str]):
        def key(path):
            return os.path.normcase(os.path.abspath(path))
        if {key(p) for p in outputs} & {key(cs.real_path(self.video, f)) for f in (self.spec.get("music") or {}).get("files", ())}:
            raise RenderError("the output must not be a song that is used in the edit")

    def _make(self, seq: Sequence, tmp: str, res: ClipResult) -> list[str] | None:
        """self.spec -> self.output. The clip files it is made of; None = the source's own picture, or no
        picture at all."""
        if not FORMATS[self.fmt].picture:
            self.on_progress("picture", 1.0)
            self._write_sound(seq, tmp, res)
            return None
        if untouched(self.spec, seq, self.quality):
            picture, res.picture, files = ["-i", os.path.abspath(self.video)], "copied", None
        else:
            files = self._clips(seq, tmp, res)
            with open(os.path.join(tmp, "clips.txt"), "w", encoding="utf-8") as f:
                f.writelines("file '{}'\n".format(path.replace(os.sep, "/").replace("'", "'\\''")) for path in files)
            picture = ["-f", "concat", "-safe", "0", "-i", "clips.txt"]
        self.on_progress("picture", 1.0)
        self._finish(seq, picture, files is not None, tmp, res)
        return files

    # ---- music --------------------------------------------------------------------------------------------------
    def _read_music(self, seq: Sequence):
        """Before anything is encoded: what is wrong with the songs should be known at once."""
        self._began = time.time()
        music = self.spec.get("music")
        if not mu.has_songs(music):
            return
        heard = {p.file for p in mu.Playlist(music, seq.length).parts if p.file}
        for f in music["files"]:
            if f["id"] in heard and not os.path.isfile(cs.real_path(self.video, f)):
                raise RenderError(f"a song of this edit is gone: {cs.real_path(self.video, f)}")

        def running(proc):
            self._helper = proc
        try:
            music = mr.complete(music, self.video, running, self._check)
        except RenderError:
            self._check()                            # stopped: that is why the song could not be read
            raise
        finally:
            self._helper = None
        self.spec = dict(self.spec, music=music)
        self._row = mu.pieces(mu.Playlist(music, seq.length))

    def _bed(self, total: float, placements: list, tmp: str) -> mr.Bed | None:
        """The music under this file, its pieces made where there are none yet."""
        if not self._row:
            return None
        first = self._part_of or 0.0
        spans = [(a + first, b + first) for a, b in er.cue_spans(placements, total)]
        start, n = round(first * mu.RATE), round(total * mu.RATE)
        bed = mr.Bed(self._row, mr.folder_of(self.video), start, min(n, self._row[-1].start + self._row[-1].n - start),
                     mu.envelope(self.spec["music"], spans), self._part_of is not None)
        if not any(p.layers for p in bed.pieces()):
            return None
        mr.make(bed.pieces(), self.video, lambda args: self._ffmpeg(args, "voice", 0, args[-1], tmp), lambda k, n: self.on_progress("voice", 0.1 * k / max(n, 1)))
        return bed

    # ---- step 1 -------------------------------------------------------------------------------------------------
    def _clips(self, seq: Sequence, tmp: str, res: ClipResult) -> list[str]:
        """The clip files in the order of the track, made where there is none yet."""
        folder = clips_dir(self.video)
        os.makedirs(folder, exist_ok=True)
        spec, seq = pieces(self.spec, seq)
        jobs = [clip_job(spec, seq, p, self.quality, tmp) for p in seq.items]
        files = [os.path.join(folder, f"{self.quality}-{j.sig}.mp4") for j in jobs]
        info = {}
        for j, path in zip(jobs, files):
            if path not in info:
                got = mp4_info(path)
                info[path] = got if got and got[0] == j.placed.n else None
        todo = sum(j.placed.n for j, path in {p: (j, p) for j, p in zip(jobs, files)}.values() if info[path] is None)
        done = 0
        for j, path in zip(jobs, files):
            if info[path] is not None:
                res.reused += 1
                continue
            self._share = (done / todo, j.placed.n / todo)
            info[path] = self._encode(seq, j, path, tmp)
            done += j.placed.n
            res.encoded += 1
        res.picture = "made" if res.encoded else "reused"
        if len({settings for _, settings in info.values()}) > 1:       # one header serves the whole joined file
            raise RenderError("the clips do not fit together (different encoder settings)")
        return files

    def _encode(self, seq: Sequence, job: ClipJob, path: str, tmp: str) -> tuple[int, bytes]:
        part, n, ticks = path + ".part", job.placed.n, timescale(seq.fps)
        with open(os.path.join(tmp, "graph.txt"), "w", encoding="utf-8") as f:
            f.write(job.graph)
        preset, crf = er.QUALITY[self.quality]
        source = os.path.abspath(seq.media[job.placed.clip.file].path)
        self._ffmpeg([*(["-noaccurate_seek", "-ss", f"{job.seek:.6f}"] if job.seek else []), "-i", source,
                      "-/filter_complex", "graph.txt", "-map", "[outv]", "-frames:v", str(n), "-an", "-sn", "-dn",
                      "-map_metadata", "-1", "-map_chapters", "-1", "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                      "-x264-params", "stitchable=1", "-video_track_timescale", str(ticks), "-movie_timescale", str(ticks),
                      "-f", "mp4", os.path.abspath(part)], "clip", n / float(seq.fps), part, tmp)
        got = mp4_info(part)
        if not got or got[0] != n:
            _remove(part)
            raise RenderError(f"a clip came out with {got[0] if got else 0} frames instead of {n}")
        os.replace(part, path)
        return got

    def _tidy(self, used: set[str]):
        folder = clips_dir(self.video)
        for name in os.listdir(folder):
            if name.startswith(f"{self.quality}-") and name not in used:
                _remove(os.path.join(folder, name))

    # ---- step 2 --------------------------------------------------------------------------------------------------
    def _voice(self, seq: Sequence, rate: int, res: ClipResult) -> tuple[str | None, list]:
        """(the voice track or None, its placements)"""
        total, home = seq.length, cs.voice_home(self.video)
        plan = vo.mix_plan(cs.voice_out(self.spec, seq), home, total)
        cues = cs.ordered_cues(self.spec, seq)
        if self._voice_folder is None:
            res.skipped = tuple(f"Cue {i + 1}: {cs.cue_problem(cues[i], seq) or why}" for i, why in plan.skipped)
        if not plan.placements:
            return None, []
        sig = hashlib.sha256(f"{vo.preview_signature(plan.placements, total)}|{rate}".encode()).hexdigest()[:16]
        voice, own = os.path.join(self._voice_folder or cs.work_dir(self.video), f"voice-{sig}.flac"), "voice-"
        if self._voice_folder is None and self.quality == "draft" and not os.path.isfile(voice):      # a draft uses that of the full render, but never replaces it
            voice, own = os.path.join(cs.work_dir(self.video), f"draft-voice-{sig}.flac"), "draft-voice-"
        if not os.path.isfile(voice):
            part = voice + ".part"
            try:
                vo.build_timeline_audio(plan.placements, total, part, rate, progress=lambda k, n: self._check())
                self._check()
                os.replace(part, voice)
            finally:
                _remove(part)
        if self._voice_folder is None and (self.quality != "draft" or own != "voice-"):
            self._keep_only(own, voice)
        return voice, plan.placements

    def _heard(self, seq: Sequence) -> list[Media]:
        """The files of the clips that are not muted. In an audio file sped-up clips without sound do not count either."""
        fast = FORMATS[self.fmt].picture or cs.fast_sound(self.spec, seq.media[cs.MAIN]) == "keep"
        return [seq.media[p.clip.file] for p in seq.items if not p.clip.mute and (fast or p.clip.speed <= 1)]

    def _sound(self, seq: Sequence, tmp: str, res: ClipResult) -> tuple[str | None, int, bool, list[str], list[str]]:
        """(graph, rate, original?, its input, the other inputs): all that is heard. The graph reads the original from input 0, the
        voice from input 1 and the music from the one after it; without an original, input 0 is something else."""
        used = self._heard(seq)                      # all muted: a video without a sound track
        main, total = seq.media[cs.MAIN], seq.length
        original = any(m.has_audio for m in used)
        rate = main.rate if main.has_audio else next((m.rate for m in used if m.has_audio), 44100)
        if self._row:                                # never worse than the music; a muted clip has no say in it
            rate = max(rate, mu.RATE) if original else mu.RATE
        rate = rate_for(self.fmt, rate)
        voice, placements = self._voice(seq, rate, res)
        bed = self._bed(total, placements, tmp)
        self.on_progress("voice", 0.1)
        self._mono = (not FORMATS[self.fmt].picture and original and not voice and not bed
                      and all(m.layout == "mono" for m in used if m.has_audio))
        spans = er.cue_spans(placements, total) if self.spec["original"] != "keep" else []
        graph = sound_graph(total, rate, original, voice is not None, spans, bed.filters() if bed else "",
                            st.fade_frames(self.spec["style"], seq.frames, seq.fps) / float(seq.fps))
        return (graph, rate, original, ["-f", "s16le", "-ar", str(rate), "-ac", "2", "-i", "pipe:0"] if original else [],
                [*(["-i", os.path.abspath(voice)] if voice else []), *(bed.input(tmp) if bed else [])])

    def _finish(self, seq: Sequence, picture: list[str], joined: bool, tmp: str, res: ClipResult):
        graph, rate, original, sound, track = self._sound(seq, tmp, res)
        inputs, v = ([*sound, *track, *picture], 1 + track.count("-i")) if original else ([*picture, *track], 0)
        cmd = [*inputs, "-map", f"{v}:v:0", "-c:v", "copy", "-map_metadata", "-1" if joined else str(v)]
        if joined:                                   # the joined file's times come in microseconds: back onto the frames
            ticks = timescale(seq.fps)
            step = ticks * seq.fps.denominator // seq.fps.numerator
            cmd += ["-bsf:v", f"setts=pts=round(PTS/{step})*{step}:dts=round(DTS/{step})*{step}", "-video_track_timescale", str(ticks)]
        if graph:
            cmd += [*self._graph(graph, tmp), "-c:a", "aac", *(["-aac_coder", "fast"] if self.quality == "draft" else []), "-b:a", "192k"]
        self._write([*cmd, "-movflags", "+faststart"], seq, rate, original, tmp)

    def _write_sound(self, seq: Sequence, tmp: str, res: ClipResult):
        """The sound alone, without the source's title, artist and cover: they are those of the whole."""
        graph, rate, original, sound, track = self._sound(seq, tmp, res)
        if not graph:
            raise RenderError("there is no sound in this edit")
        n = round(seq.frames * rate / seq.fps)       # to the sample: a limiter alone gives 2 ms less
        end = f",apad=whole_len={n},atrim=end_sample={n}{',pan=mono|c0=c0' if self._mono else ''}[out]"       # -ac 1 adds 3 dB before some encoders
        graph = graph.removesuffix("[out]") + end
        first = sound or ["-f", "lavfi", "-t", "1", "-i", "anullsrc"]       # never read: the voice must be input 1
        self._write([*first, *track, *self._graph(graph, tmp), "-map_metadata", "-1", *FORMATS[self.fmt].encode], seq, rate, original, tmp)

    @staticmethod
    def _graph(graph: str, tmp: str) -> list[str]:
        with open(os.path.join(tmp, "graph.txt"), "w", encoding="utf-8") as f:
            f.write(graph)
        return ["-/filter_complex", "graph.txt", "-map", "[out]"]

    def _write(self, cmd: list[str], seq: Sequence, rate: int, original: bool, tmp: str):
        part = self.output + ".part"
        cmd = [*cmd, "-f", FORMATS[self.fmt].muxer, os.path.abspath(part)]
        if original:
            self._feed(cmd, seq, rate, part, tmp)
        else:
            self._ffmpeg(cmd, "voice", seq.length, part, tmp, 0.1)
        try:
            os.replace(part, self.output)
        except OSError as exc:
            _remove(part)
            raise RenderError(f"cannot write {os.path.basename(self.output)}: is it open in a player?") from exc

    def _feed(self, args: list[str], seq: Sequence, rate: int, part: str, cwd: str):
        """Runs ffmpeg and gives it the original sound, piece by piece; `part` is removed unless it finished."""
        self._check()
        cmd = [ffmpeg_path(), "-hide_banner", "-nostats", "-y", *args]
        self._log.write(subprocess.list2cmdline(cmd) + "\n")
        self._log.flush()
        ok, size = False, round(seq.frames * rate / seq.fps) * SAMPLE
        try:
            self._proc = proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self._log,
                                                 creationflags=_FLAGS)
            try:
                sent = 0
                for data in self._original(seq, rate):
                    self._check()
                    proc.stdin.write(data)
                    sent += len(data)
                    self.on_progress("voice", 0.1 + 0.85 * sent / max(size, 1))
                proc.stdin.close()
            except (BrokenPipeError, OSError):       # ffmpeg ended first: its own words say why
                pass
            finally:
                if self._stop.is_set() and proc.poll() is None:
                    proc.terminate()
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                proc.wait()
            self._check()
            if proc.returncode != 0:
                raise RenderError(self._last_words())
            ok = True
        finally:
            self._proc = None
            if not ok:
                _remove_part(part)

    def _original(self, seq: Sequence, rate: int):
        """The original sound of the whole edit as raw 16 bit stereo, exact to the sample."""
        for run in sound_runs(seq, rate):
            m, need = seq.media[run.file], (run.last - run.first) * SAMPLE
            if m.has_audio and not run.mute and (run.speed <= 1 or cs.fast_sound(self.spec, seq.media[cs.MAIN]) == "keep"):
                lead = min(LEAD, run.start)
                cmd = [ffmpeg_path(), "-v", "error", "-nostdin", "-ss", f"{run.start - lead:.6f}",
                       "-t", f"{lead + run.end - run.start + 0.5:.6f}", "-i", os.path.abspath(m.path), "-map", "0:a:0", "-af",
                       sound_filters(run, rate, lead, self._mono), "-f", "s16le", "-"]
                self._helper = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=self._log,
                                                creationflags=_FLAGS)
                try:
                    while need > 0:
                        self._check()
                        data = self._helper.stdout.read(min(1 << 17, need))
                        if not data:
                            break
                        need -= len(data)
                        yield data
                finally:
                    self._helper.stdout.close()
                    if self._helper.poll() is None and need > 0:
                        self._helper.terminate()
                    code = self._helper.wait()
                    self._helper = None
                self._check()
                if code and need > 0:
                    raise RenderError(f"the sound of {os.path.basename(m.path)} cannot be read")
            while need > 0:
                self._check()
                yield bytes(min(1 << 17, need))
                need -= min(1 << 17, need)


def each_folder(video: str, quality: str = "full") -> str:
    return f"{os.path.splitext(video)[0]}_clips{'_draft' if quality == 'draft' else ''}"


def each_outputs(video: str, seq: Sequence, quality: str = "full", fmt: str = "mp4") -> dict[str, str]:
    """clip id -> its file: <base>_clips/<base>_01.mp4, ... numbered as on the timeline. A folder of their own: beside the video
    there may be recordings with such names."""
    folder, name = each_folder(video, quality), os.path.splitext(os.path.basename(video))[0]
    digits = max(len(str(len(seq.items))), 2)
    return {p.clip.id: os.path.join(folder, f"{name}_{k:0{digits}d}{FORMATS[fmt].ext}") for k, p in enumerate(seq.items, 1)}


class EachRender(ClipRender):
    """Every clip (or only `clips`) as a file of its own, with its overlays and the cues that start on it. The clip files are
    those of the whole video, so one render helps the other. Result.outputs: the finished files, also after Stop or an error.
    Each file gets the music that lies under its clip, with short fades; `music` False leaves it out."""

    def __init__(self, video: str, spec: dict, clips=(), quality: str = "full", on_progress=lambda step, fraction: None, music: bool = True,
                 fmt: str = "mp4"):
        super().__init__(video, spec, each_folder(video, quality), quality, self._whole, fmt)
        self._want, self._report, self._music = set(clips), on_progress, music
        self._part = (0.0, 1.0)              # of all files: done before this one, this one

    @staticmethod
    def _alone(whole: dict, seq: Sequence, p: Placed) -> dict:
        """The edit with this clip only, and the cues that start on it."""
        rows = [c for c in cs.clip_rows(whole, seq.media[cs.MAIN]) if c["id"] == p.clip.id]
        return dict(whole, clips=rows, voice=dict(whole["voice"], cues=[c for c in whole["voice"]["cues"] if c["on"] == p.clip.id]))

    def _all_heard(self, whole: dict, seq: Sequence, items: list[Placed]):
        """An audio file without sound is of no use: said before the first file is written, not in the middle."""
        for p in items if not FORMATS[self.fmt].picture else ():
            spec = self._alone(whole, seq, p)
            own = cs.sequence_of(spec, seq.media)
            if not (any(m.has_audio for m in self._heard(own))
                    or any(x.layers and x.start < (p.out + p.n) * mu.RATE / seq.fps and x.start + x.n > p.out * mu.RATE / seq.fps for x in self._row or ())
                    or vo.mix_plan(cs.voice_out(spec, own), cs.voice_home(self.video), own.length).placements):
                raise RenderError(f"there is no sound in {cs.names(whole, seq)['clips', p.clip.id]}: switch it on, or leave the clip out")

    def _whole(self, step: str, fraction: float):
        self._report(step, self._part[0] + self._part[1] * fraction)

    def _run(self, _res):
        whole, folder, res = self.spec, self.output, self._res
        seq = cs.sequence_of(whole, load_media(self.video, whole))
        items = [p for p in seq.items if not self._want or p.clip.id in self._want]
        if not items:
            raise RenderError("there is no clip to render")
        outputs = each_outputs(self.video, seq, self.quality, self.fmt)
        self._usable(seq, items, [outputs[p.clip.id] for p in items])
        self._protect_songs([outputs[p.clip.id] for p in items])
        if self._music:
            self._read_music(seq)
            whole = self.spec
        self._all_heard(whole, seq, items)
        os.makedirs(folder, exist_ok=True)
        cues, ids = cs.ordered_cues(whole, seq), {p.clip.id for p in items}
        res.skipped = tuple(f"Cue {i + 1}: {cs.cue_problem(cues[i], seq) or why}" for i, why in vo.mix_plan(
            cs.voice_out(whole, seq), cs.voice_home(self.video), seq.length).skipped if cues[i]["on"] in ids)
        used, done, total = set(), 0, sum(p.n for p in items)
        try:
            for p in items:
                self._part = (done / total, p.n / total)
                self.spec, self.output = self._alone(whole, seq, p), outputs[p.clip.id]
                with tempfile.TemporaryDirectory(prefix="vfast-editor-render-", ignore_cleanup_errors=True) as tmp:
                    self._voice_folder, self._part_of = tmp, seq.seconds(p)[0]
                    files = self._make(cs.sequence_of(self.spec, seq.media), tmp, res)
                self.on_progress("voice", 1.0)
                used |= {os.path.basename(f) for f in files or []}
                res.outputs.append(self.output)
                done += p.n
        finally:
            self.spec, self.output, self._voice_folder, self._part_of = whole, folder, None, None
        if len(items) == len(seq.items) and used:
            self._tidy(used)
        if self._music:
            mr.tidy(self.video, self._row or [], self._began)


def silence_file(folder: str, seconds: float) -> str:
    """Silence for core/sequence.edl, at least `seconds` long, made once (an hour is about 0.6 MB)."""
    minutes = int(max(seconds, 1.0) // 60) + 1
    path = os.path.join(folder, f"silence-{minutes}.flac")
    if not os.path.isfile(path):
        os.makedirs(folder, exist_ok=True)
        r = subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", str(minutes * 60),
                            "-c:a", "flac", "-f", "flac", path + ".part"], stdin=subprocess.DEVNULL, capture_output=True, creationflags=_FLAGS)
        if r.returncode:
            _remove(path + ".part")
            raise RenderError("cannot write the silence file")
        os.replace(path + ".part", path)
    return path


def black_file(folder: str, seconds: float) -> str:
    """A small black video, at least `seconds` long, made once: stands in for a file that is gone in the preview."""
    minutes = int(max(seconds, 1.0) // 60) + 1
    path = os.path.join(folder, f"black-{minutes}.mp4")
    if not os.path.isfile(path):
        os.makedirs(folder, exist_ok=True)
        r = subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=64x36:r=5", "-t", str(minutes * 60),
                            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-f", "mp4", path + ".part"],
                           stdin=subprocess.DEVNULL, capture_output=True, creationflags=_FLAGS)
        if r.returncode:
            _remove(path + ".part")
            raise RenderError("cannot write the black video")
        os.replace(path + ".part", path)
    return path
