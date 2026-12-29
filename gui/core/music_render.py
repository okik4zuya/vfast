"""The Music track with ffmpeg (core/music.py says what stands where): reading a song file, measuring its loudness, making the pieces
in `<base>.edit/music/`, and what the render needs to mix them in. No tkinter.

A song is always decoded from its beginning: a jump into an mp3 or m4a is not exact to the sample, and the pieces of one song
must fit together without a click. Pieces are written as `.part` and renamed when complete."""
import json
import os
import re
import subprocess
import threading
from contextlib import contextmanager
from dataclasses import dataclass

from core import clipspec as cs
from core import music as mu
from core.edit_render import _FLAGS, RenderError, _remove, piecewise
from core.paths import ffmpeg_path, ffprobe_path
from core.sidecar import fingerprint

FORMAT = f"aresample={mu.RATE},aformat=sample_fmts=fltp:sample_rates={mu.RATE}:channel_layouts=stereo"
EDGE = 0.5                    # s: fade of the music at both ends of a clip that becomes a file of its own


# ---- one song ------------------------------------------------------------------------------------------------------
def _seconds(x) -> float:
    try:
        return max(float(x), 0.0)
    except (TypeError, ValueError):
        return 0.0


def probe_song(path: str) -> dict:
    """The facts core.musicedit.add needs, not measured yet. RenderError when there is no sound in it. The cover in an mp3 or m4a is
    a video stream and does not count."""
    try:
        out = subprocess.run([ffprobe_path(), "-v", "error", "-select_streams", "a:0", "-show_entries",
                              "format=duration:format_tags=title:stream=codec_type,duration:stream_tags=title", "-of", "json", path],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_FLAGS)
        data = json.loads(out.stdout or "{}")
    except (OSError, ValueError) as exc:
        raise RenderError(f"cannot read the song ({exc})") from exc
    if not data.get("streams"):
        raise RenderError("there is no sound in this file" if data.get("format") else (out.stderr or "").strip()[-300:] or "it cannot be read")
    stream, whole = data["streams"][0], data.get("format") or {}
    seconds = _seconds(stream.get("duration")) or _seconds(whole.get("duration"))
    if seconds <= 0:
        raise RenderError("the length of this song cannot be read")
    tags = {k.lower(): v for t in (stream.get("tags"), whole.get("tags")) for k, v in (t or {}).items()}
    return {"path": os.path.abspath(path), "source": fingerprint(path, seconds, 0, 0), "title": mu.clean_title(tags.get("title"), path),
            "seconds": round(seconds, 6), "lufs": None, "peak": None}


def measure(path: str, running=lambda proc: None) -> tuple[float | None, float | None, float]:
    """(LUFS, peak in dBFS, exact length in seconds) of a whole song as it is mixed later; None = silent. Reads all of it, so do it in
    the background. running(proc): the ffmpeg at work, to be able to end it."""
    proc = subprocess.Popen([ffmpeg_path(), "-hide_banner", "-nostats", "-nostdin", "-i", path, "-map", "0:a:0", "-af",
                             f"{FORMAT},astats=measure_perchannel=none:measure_overall=Peak_level+Number_of_samples,ebur128=framelog=quiet",
                             "-f", "null", "-"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", creationflags=_FLAGS)
    running(proc)
    said = proc.communicate()[1]

    def last(pattern):
        found = re.findall(pattern, said)
        return found[-1] if found else None
    samples = last(r"Number of samples: (\d+)")
    if proc.returncode or not samples or not int(samples):
        raise RenderError(f"the song {os.path.basename(path)} cannot be read")
    lufs, peak = last(r"I:\s+(-?[\d.]+) LUFS"), last(r"Peak level dB: (-?[\d.]+)")
    silent = lufs is None or peak is None or float(lufs) <= -70
    return None if silent else float(lufs), None if silent else round(float(peak), 3), int(samples) / mu.RATE


# ---- pieces ------------------------------------------------------------------------------------------------------------
def folder_of(video: str) -> str:
    return os.path.join(cs.work_dir(video), "music")


def _layer(k: int, x: mu.Layer) -> str:
    """[k:a:0] -> [mk]: this song in the window, from the window's start on."""
    n, volume, steps = x.end - x.first, x.volume, []
    for at, new in x.steps:                          # afade knows no gain above 1: the louder side is the one that counts as 1
        if new < volume:
            steps.append(f"afade=t=out:ss={at}:ns={mu.STEP}:silence={10 ** ((new - volume) / 20):.9f}")
        else:
            steps.append(f"afade=t=in:ss={at}:ns={mu.STEP}:silence={10 ** ((volume - new) / 20):.9f},volume={new - volume:.6f}dB:precision=float")
        volume = new
    curve = ["qsin" if c else "tri" for c in x.crossed]
    chain = [FORMAT, f"atrim=start_sample={x.at}:end_sample={x.at + n}", "asetpts=PTS-STARTPTS", f"apad=whole_len={n}",
             *([f"volume={x.volume:.6f}dB:precision=float"] if x.volume else []), *steps,
             *([f"afade=t=in:ss=0:ns={x.fade_in}:curve={curve[0]}"] if x.fade_in else []),
             *([f"afade=t=out:ss={n - x.fade_out}:ns={x.fade_out}:curve={curve[1]}"] if x.fade_out else []),
             *([f"adelay=delays={x.first}S:all=1"] if x.first else [])]
    return f"[{k}:a:0]{','.join(chain)}[m{k}]"


def piece_graph(p: mu.Piece) -> str:
    """The songs of a piece as inputs 0, 1, .. -> [out]"""
    parts = [_layer(k, x) for k, x in enumerate(p.layers)]
    names = "".join(f"[m{k}]" for k in range(len(p.layers)))
    chain = [*([f"amix=inputs={len(p.layers)}:duration=longest:dropout_transition=0:normalize=0"] if len(p.layers) > 1 else []),
             f"apad=whole_len={p.window}", f"atrim=end_sample={p.window}",
             *(f"afade=t={kind}:ss={at}:ns={n}" for kind, at, n in p.fades),
             *([f"alimiter=limit={mu.LIMIT}:level=0:latency=1", f"apad=whole_len={p.window}"] if p.limited else []),
             f"atrim=start_sample={p.before}:end_sample={p.before + p.n}", "asetpts=PTS-STARTPTS", "aformat=sample_fmts=s16"]
    return ";\n".join([*parts, f"{names}{','.join(chain)}[out]"])


def piece_command(p: mu.Piece, video: str, out: str) -> list[str]:
    if not p.layers:
        return ["-f", "lavfi", "-i", f"anullsrc=r={mu.RATE}:cl=stereo", "-af", f"atrim=end_sample={p.n},aformat=sample_fmts=s16", "-c:a", "flac",
                "-f", "flac", out]
    inputs = [x for layer in p.layers for x in ("-i", cs.real_path(video, p.songs[layer.file]))]
    return [*inputs, "-filter_complex", piece_graph(p), "-map", "[out]", "-map_metadata", "-1", "-c:a", "flac", "-f", "flac", out]


_busy: set[str] = set()              # the pieces being written now, by the preview or by a render
_free = threading.Condition()


@contextmanager
def _alone(path: str):
    """Whoever comes second waits until the piece is written, and finds it there."""
    key = os.path.normcase(os.path.abspath(path))
    with _free:
        _free.wait_for(lambda: key not in _busy)
        _busy.add(key)
    try:
        yield
    finally:
        with _free:
            _busy.discard(key)
            _free.notify_all()


def make(row: list[mu.Piece], video: str, run=None, progress=lambda done, total: None, folder: str = "") -> int:
    """Every piece of the row as a file, one ffmpeg after another; those that are there are used again. -> how many were made.
    run(arguments): runs ffmpeg and raises when it fails or is stopped."""
    folder = folder or folder_of(video)
    os.makedirs(folder, exist_ok=True)
    made = 0
    todo = [p for p in {p.name: p for p in row}.values() if not os.path.isfile(os.path.join(folder, p.name))]
    for k, p in enumerate(todo):
        progress(k, len(todo))
        path = os.path.join(folder, p.name)
        with _alone(path):
            if os.path.isfile(path):
                continue
            try:
                (run or _run)(piece_command(p, video, path + ".part"))
                os.replace(path + ".part", path)
                made += 1
            finally:
                _remove(path + ".part")
    progress(len(todo), len(todo))
    return made


def _run(args: list[str]) -> None:
    r = subprocess.run([ffmpeg_path(), "-v", "error", "-nostdin", "-y", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=_FLAGS)
    if r.returncode:
        raise RenderError(f"the music cannot be made: {(r.stderr or '').strip()[-300:]}")


def tidy(video: str, row: list[mu.Piece], before: float) -> None:
    """Pieces that are not in the row any more are deleted (after a successful render), but not those made after `before`: the
    edit went on meanwhile, and its preview plays them."""
    folder, used = folder_of(video), {p.name for p in row}
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        path = os.path.join(folder, name)
        try:
            if re.fullmatch(r"([0-9a-f]{20}|silence-\d+)\.flac(\.part)?", name) and name not in used and os.path.getmtime(path) < before:
                _remove(path)
        except OSError:
            pass


def complete(music: dict, video: str, running=lambda proc: None, check=lambda: None) -> dict:
    """The music with every song that is used measured: a render must not be louder or quieter because the window did not get to it."""
    used, files = {r["file"] for r in music["items"] if "file" in r}, []
    for f in music["files"]:
        if f["id"] in used and f["lufs"] is None and f["peak"] is None:
            check()
            lufs, peak, seconds = measure(cs.real_path(video, f), running)
            check()
            f = {**f, "lufs": lufs, "peak": peak, "seconds": round(seconds, 6)}
        files.append(f)
    return {**music, "files": files}


# ---- into the render ---------------------------------------------------------------------------------------------------
def volume_expr(points: list[tuple[float, float]], first: float = 0.0) -> str:
    """core.music.envelope as an ffmpeg expression of t, which starts at final second `first`."""
    def gain(k):
        (t0, a), (t1, b) = points[k], points[k + 1] if k + 1 < len(points) else points[k]
        line = f"{a:.4f}" if abs(b - a) < 1e-9 or t1 <= t0 else f"({a:.4f}+({(b - a) / (t1 - t0):.6f})*(t-({t0 - first:.4f})))"
        return f"pow(10,{line}/20)"
    return piecewise("t", [(f"{t - first:.4f}", gain(k)) for k, (t, _) in enumerate(points)][1:], gain(0))


@dataclass
class Bed:
    """The music of one render: the pieces from final sample `start` on, `n` samples, as one input of ffmpeg."""
    row: list
    folder: str
    start: int
    n: int
    points: list
    edges: bool = False              # short fades at both ends (a clip as a file of its own)

    def pieces(self) -> list[mu.Piece]:
        return [p for p in self.row if p.start < self.start + self.n and p.start + p.n > self.start]

    def input(self, tmp: str) -> list[str]:
        with open(os.path.join(tmp, "music.txt"), "w", encoding="utf-8") as f:
            f.writelines("file '{}'\n".format(os.path.join(self.folder, p.name).replace(os.sep, "/").replace("'", "'\\''")) for p in self.pieces())
        return ["-f", "concat", "-safe", "0", "-i", "music.txt"]

    def filters(self) -> str:
        """From that input to the finished sound of the music. Samples are counted, the time stamps of the list are not used."""
        skip, edge = self.start - self.pieces()[0].start, min(round(EDGE * mu.RATE), self.n // 2)
        ends = f"afade=t=in:ss=0:ns={edge},afade=t=out:ss={self.n - edge}:ns={edge}," if self.edges and edge else ""
        return (f"aformat=sample_fmts=fltp:sample_rates={mu.RATE}:channel_layouts=stereo,asetpts=N/SR/TB,"
                f"atrim=start_sample={skip}:end_sample={skip + self.n},asetpts=N/SR/TB,{ends}"
                f"asetnsamples=n=128:p=0,volume=eval=frame:volume='{volume_expr(self.points, self.start / mu.RATE)}'")
