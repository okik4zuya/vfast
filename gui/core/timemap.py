"""Source time <-> output time of an edit (vfast Editor). Pure.

Built from `cut.plan_segments` (the single source of truth for what is kept / sped up), with every border moved to the
nearest source frame and every length counted in whole output frames. core/edit_render.py makes exactly these frames,
so the map is what the file has, however many segments there are (no drift):

    keep   source frames a..b-1               -> b - a output frames
    fast   every factor-th of source a..b-1   -> ceil((b - a) / factor) output frames
"""
import math
from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction

from core.cut import Seg


def frame_rate(text) -> Fraction:
    """"30000/1001" (core.media.video_fps) -> Fraction; 30 when it makes no sense."""
    try:
        f = Fraction(str(text))
        return f if f > 0 else Fraction(30)
    except (ValueError, ZeroDivisionError):
        return Fraction(30)


@dataclass(frozen=True)
class Piece:
    a: int              # first source frame
    b: int              # one past the last source frame
    fast: bool
    out: int            # first output frame
    n: int              # output frames


class TimeMap:
    def __init__(self, plan: list[Seg], fps, total: float, factor: float = 1.0):
        self.fps = fps if isinstance(fps, Fraction) else frame_rate(fps)
        self.total, self.factor = max(float(total), 0.0), float(factor)
        self.source_frames = round(self.total * self.fps)
        self.pieces: list[Piece] = []
        out = 0
        for seg in plan:
            a, b = round(seg.start * self.fps), min(round(seg.end * self.fps), self.source_frames)
            if b <= a:
                continue
            fast = seg.kind == "fast"
            n = math.ceil((b - a) / self.factor - 1e-9) if fast else b - a
            last = self.pieces[-1] if self.pieces else None
            if last and last.b == a and not last.fast and not fast:       # two kept neighbours are one
                self.pieces[-1] = Piece(last.a, b, False, last.out, last.n + n)
            else:
                self.pieces.append(Piece(a, b, fast, out, n))
            out += n
        self.output_frames = out
        self._starts = [p.a for p in self.pieces]
        self._outs = [p.out for p in self.pieces]

    @property
    def output_length(self) -> float:
        return float(self.output_frames / self.fps)

    @property
    def unchanged(self) -> bool:
        return (len(self.pieces) == 1 and not self.pieces[0].fast and self.pieces[0].a == 0
                and self.pieces[0].b == self.source_frames)

    def to_output(self, t: float) -> float:
        """Never goes backwards; a time inside a removed part gives the moment of the cut."""
        x = t * float(self.fps)
        k = bisect_right(self._starts, x + 1e-6) - 1
        if k < 0:
            return 0.0
        p = self.pieces[k]
        if x + 1e-6 >= p.b:
            return (p.out + p.n) / float(self.fps)
        inside = max(x - p.a, 0.0)
        return min(p.out + (inside / self.factor if p.fast else inside), p.out + p.n) / float(self.fps)

    def to_source(self, t: float) -> float:
        """The other way; at a cut: the first moment after it (at the very end: the end of the last kept part)."""
        if not self.pieces:
            return 0.0
        x = max(t, 0.0) * float(self.fps)
        p = self.pieces[max(bisect_right(self._outs, x + 1e-6) - 1, 0)]
        inside = min(max(x - p.out, 0.0), p.n) * (self.factor if p.fast else 1.0)
        return min(p.a + inside, p.b) / float(self.fps)

    def is_removed(self, t: float) -> bool:
        x = t * float(self.fps)
        k = bisect_right(self._starts, x + 1e-6) - 1
        return k < 0 or x + 1e-6 >= self.pieces[k].b

    def next_kept(self, t: float) -> float | None:
        """`t` itself when it is kept, else the start of the next kept part; None = nothing is kept after it."""
        if not self.is_removed(t):
            return t
        x = t * float(self.fps)
        return next((float(p.a / self.fps) for p in self.pieces if p.a >= x - 1e-6), None)
