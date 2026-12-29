"""The edited video as a row of clips (vfast Editor on clips; plan: memory `vfast-editor-clips.md`). Pure.

Three clocks:

    file time     seconds in one file, counted from the file's start (as ffmpeg -ss and mpv count)
    player time   the clips one after another at 1x: what mpv plays (`edl`)
    final time    the finished video: with speeds, every clip a whole number of project frames

A moment of a file can be in the edit twice, so file time -> final time always needs the clip too.

Which frame is shown: project frame j of a clip shows the last frame of the file whose time stamp is at or before
`in + j * speed / fps + slack`. The slack (a fifth of a frame) absorbs rounded time stamps (1 ms in mkv). A player is
told to start a QUARTER of a frame before the first frame of a clip; with the exact time, rounding shows a wrong one.
"""
import math
from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction

SLACK = 0.2033            # of a frame. Not 0.2: no speed with two decimals then lands exactly on the limit
QUARTER = 0.25
TOL = 1e-5                # s: file times are stored with 6 decimals


@dataclass(frozen=True)
class Media:
    """What the editor knows about a file (core/clip_render.probe_media). `missing` = only what was saved about it."""
    path: str
    duration: float
    width: int = 0               # as shown (rotation applied), in pixels of the file
    height: int = 0
    fps: Fraction = Fraction(30)
    codec: str = ""
    has_audio: bool = False
    rate: int = 44100
    layout: str = "stereo"
    rotation: int = 0            # degrees clockwise needed to show it upright
    first: float = 0.0           # time stamp of the first frame
    begin: float = 0.0           # the container's own start time (file time 0)
    sar: Fraction = Fraction(1)  # shape of a pixel, as shown
    pix_fmt: str = ""
    colors: tuple = ("", "", "", "")      # range, matrix, primaries, transfer; "" = not said
    missing: bool = False
    has_video: bool = True       # False: an audio file; its fps is then the grid for cuts

    def snap(self, t: float) -> float:
        """The time stamp of the frame nearest to t (0 stays 0: a file may start before its first frame)."""
        fps = float(self.fps)
        return round(max(self.first + round((t - self.first) * fps) / fps, 0.0), 6) if t > 0 else 0.0

    def frame_at(self, t: float) -> float:
        """The time stamp of the frame shown at t."""
        fps = float(self.fps)
        return max(self.first + math.floor((t - self.first) * fps + SLACK) / fps, 0.0)

    @property
    def end(self) -> float:
        return max(self.snap(self.duration), round(1 / float(self.fps), 6))


@dataclass(frozen=True)
class Clip:
    id: str
    file: str
    start: float                 # "in" of the spec: file time
    end: float                   # "out"
    speed: float = 1.0
    mute: bool = False           # its own sound is not heard
    gain: float = 0.0            # dB of its own sound
    style: str = ""              # its own Style (core/style.py); "" = that of the video


@dataclass(frozen=True)
class Placed:
    clip: Clip
    out: int                     # first project frame
    n: int                       # project frames
    player: float                # player time at which it starts

    @property
    def length(self) -> float:   # on player time
        return self.clip.end - self.clip.start


class Sequence:
    def __init__(self, clips: list[Clip], fps, media: dict[str, Media] | None = None):
        self.fps = Fraction(fps)
        self.media = media or {}
        self.items: list[Placed] = []
        out, player = 0, 0.0
        for c in clips:
            n = max(self._frame(c, c.end), 1)
            self.items.append(Placed(c, out, n, player))
            out, player = out + n, player + c.end - c.start
        self.frames, self.player_length = out, player
        self._index = {p.clip.id: k for k, p in enumerate(self.items)}
        self._outs = [p.out for p in self.items]
        self._players = [p.player for p in self.items]

    # ---- frames --------------------------------------------------------------------------------------------
    def slack(self, file: str) -> float:
        """Seconds of file time: the fifth of a frame, of the finer of the file's and the project's rate."""
        m = self.media.get(file)
        return SLACK / float(max(self.fps, m.fps) if m else self.fps)

    def _frame(self, c: Clip, t: float) -> int:
        """The first project frame of the clip (from 0, not limited) that shows file time t or later."""
        return math.ceil((t - c.start - self.slack(c.file)) * float(self.fps) / c.speed)

    def span(self, clip_id: str, start: float, end: float) -> tuple[int, int]:
        """File times start..end in one clip -> its own project frames a..b-1 (a == b: not visible)."""
        p = self[clip_id]
        a = min(max(self._frame(p.clip, start), 0), p.n)
        return a, min(max(self._frame(p.clip, end), a), p.n)

    @property
    def length(self) -> float:
        return float(self.frames / self.fps)

    @property
    def borders(self) -> list[int]:
        """Project frames at which a clip starts, and the end."""
        return [*self._outs, self.frames]

    # ---- clips -----------------------------------------------------------------------------------------------
    def __getitem__(self, clip_id: str) -> Placed:
        return self.items[self._index[clip_id]]

    def __contains__(self, clip_id) -> bool:
        return clip_id in self._index

    def index(self, clip_id: str) -> int:
        return self._index[clip_id]

    def seconds(self, p: Placed) -> tuple[float, float]:
        """Final time of a clip."""
        return float(p.out / self.fps), float((p.out + p.n) / self.fps)

    # ---- final time ---------------------------------------------------------------------------------------------
    def _placed_at(self, t: float) -> Placed | None:
        k = bisect_right(self._outs, t * float(self.fps) + 1e-6) - 1
        return self.items[max(k, 0)] if self.items else None

    def at(self, t: float) -> tuple[Clip, float] | None:
        """(clip, file time) at final second t; a border belongs to the clip that starts there. None = no clips."""
        p = self._placed_at(t)
        if p is None:
            return None
        inside = max(t - float(p.out / self.fps), 0.0)
        return p.clip, max(min(p.clip.start + inside * p.clip.speed, p.clip.end - 2 * TOL), p.clip.start)

    def final(self, clip_id: str, t: float) -> float | None:
        """Final second at which the clip shows file time t; None = the clip is gone or t is trimmed away."""
        if clip_id not in self._index:
            return None
        p = self[clip_id]
        if not p.clip.start - TOL <= t < p.clip.end - TOL:
            return None
        a, b = self.seconds(p)
        return min(a + max(t - p.clip.start, 0.0) / p.clip.speed, b)

    # ---- player time ------------------------------------------------------------------------------------------
    def to_player(self, t: float) -> float:
        p = self._placed_at(t)
        if p is None:
            return 0.0
        return p.player + min(max(t - float(p.out / self.fps), 0.0) * p.clip.speed, p.length)

    def from_player(self, t: float) -> float:
        if not self.items:
            return 0.0
        p = self.items[max(bisect_right(self._players, t + 1e-6) - 1, 0)]
        a, b = self.seconds(p)
        return min(a + max(t - p.player, 0.0) / p.clip.speed, b)

    def player_seek(self, t: float) -> float:
        """Where to send the player so that it shows the project frame at final second t: a quarter frame early."""
        p = self._placed_at(t)
        if p is None:
            return 0.0
        return max(self.to_player(t) - QUARTER / float(self.fps), p.player)

    def start_of(self, p: Placed) -> float:
        """File time at which a player starts the clip: its first frame, a quarter of a frame early."""
        m = self.media.get(p.clip.file)
        if m is None:
            return max(p.clip.start - QUARTER / float(self.fps), 0.0)
        return max(m.frame_at(p.clip.start) - QUARTER / float(m.fps), 0.0)


# ---- mpv ----------------------------------------------------------------------------------------------------
def joined(seq: Sequence) -> Sequence:
    """The same on player time with as few clips as possible: what follows on in its file is one clip, whatever its speed.
    So a split or another speed gives the same `edl`, and the player need not load anything."""
    clips: list[Clip] = []
    for p in seq.items:
        last = clips[-1] if clips else None
        if last and last.file == p.clip.file and abs(last.end - p.clip.start) < TOL:
            clips[-1] = Clip(last.id, last.file, last.start, p.clip.end)
        else:
            clips.append(Clip(p.clip.id, p.clip.file, p.clip.start, p.clip.end))
    return Sequence(clips, seq.fps, seq.media)


def _entry(path: str, start: float, length: float) -> str:
    return f"%{len(path.encode('utf-8'))}%{path},{start:.6f},{length:.6f}"      # length-quoted: any name works


def edl(seq: Sequence, silence: str = "") -> tuple[str, int]:
    """(what mpv's `loadfile` gets, the audio track to choose). `silence`: a sound file at least as long as the longest
    clip of a file without sound. It is needed when such a clip stands between others (mpv then plays too fast):
    the clips are listed a second time, with silence for these."""
    items = [(seq.media[p.clip.file], p) for p in seq.items]
    video = ";".join(_entry(m.path, m.begin + seq.start_of(p), p.length) for m, p in items)
    mixed = {m.has_audio for m, _ in items} == {True, False}
    if not mixed:
        return f"edl://{video}", 1
    if not silence:
        raise ValueError("a clip without sound needs the silence file")
    sound = ";".join(_entry(m.path, m.begin + seq.start_of(p), p.length) if m.has_audio
                     else _entry(silence, 0.0, p.length) for m, p in items)
    return f"edl://{video};!new_stream;{sound}", 2


def silence_needed(seq: Sequence) -> float:
    """Seconds the silence file must have; 0 = `edl` needs none."""
    quiet = [p.length for p in seq.items if not seq.media[p.clip.file].has_audio]
    return max(quiet) + 1.0 if quiet and len(quiet) < len(seq.items) else 0.0
