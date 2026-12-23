"""Pure geometry for the zoomable timeline (no tkinter): time <-> pixel, zoom/pan, ruler ticks, lanes,
hit-testing, snapping, drag maths, minimap. Written generic: Voiceover is the first user, Trim/Cut/Overlay
follow (plan: memory `voiceover-panel.md`, D11-D13). The view (widgets/timeline_view.py, phase 3) only draws
what these functions return and turns mouse events into calls here.

All times are seconds on the video's own timeline; x is in canvas pixels. A Viewport is immutable: every
operation returns a new one, so the view can compare old and new and the tests stay simple.
"""
import math
from dataclasses import dataclass, replace

MIN_SPAN = 0.5          # never zoom in further than half a second across the whole width
PAD = 10                # px left/right of the track


@dataclass(frozen=True)
class Viewport:
    duration: float     # whole video
    width: int          # canvas width in px (including PAD on both sides)
    t0: float = 0.0     # visible window [t0, t1]
    t1: float = 0.0

    @staticmethod
    def full(duration: float, width: int) -> "Viewport":
        d = max(float(duration), 0.001)
        return Viewport(d, int(width), 0.0, d)

    # ---- mapping ----------------------------------------------------------------------------
    @property
    def span(self) -> float:
        return max(self.t1 - self.t0, 1e-9)

    @property
    def usable(self) -> int:
        return max(self.width - 2 * PAD, 1)

    @property
    def px_per_s(self) -> float:
        return self.usable / self.span

    def x_of(self, t: float) -> float:
        return PAD + (t - self.t0) * self.px_per_s

    def t_of(self, x: float, clamp: bool = True) -> float:
        t = self.t0 + (x - PAD) / self.px_per_s
        return min(max(t, 0.0), self.duration) if clamp else t

    def visible(self, start: float, end: float) -> bool:
        return end >= self.t0 and start <= self.t1

    # ---- changing the window ----------------------------------------------------------------
    def _window(self, t0: float, span: float) -> "Viewport":
        span = min(max(span, min(MIN_SPAN, self.duration)), self.duration)
        t0 = min(max(t0, 0.0), self.duration - span)
        return replace(self, t0=t0, t1=t0 + span)

    def resized(self, width: int) -> "Viewport":
        return replace(self, width=int(width))

    def with_duration(self, duration: float) -> "Viewport":
        d = max(float(duration), 0.001)
        if self.t1 - self.t0 >= self.duration - 1e-9:          # was showing everything: keep doing so
            return Viewport(d, self.width, 0.0, d)
        return replace(self, duration=d)._window(self.t0, self.span)

    def zoom_at(self, t: float, factor: float) -> "Viewport":
        """factor > 1 zooms in. The time under `t` (the mouse) stays under the mouse."""
        span = self.span / factor
        frac = (t - self.t0) / self.span
        span = min(max(span, min(MIN_SPAN, self.duration)), self.duration)
        return self._window(t - frac * span, span)

    def pan(self, dt: float) -> "Viewport":
        return self._window(self.t0 + dt, self.span)

    def pan_px(self, dx: float) -> "Viewport":
        """Content follows the mouse: dragging right by dx px shows earlier times."""
        return self.pan(-dx / self.px_per_s)

    def fit(self, start: float, end: float, margin: float = 0.1) -> "Viewport":
        """Show [start, end] with `margin` (fraction of its length, at least 0.5 s) on both sides."""
        length = max(end - start, 0.0)
        m = max(length * margin, 0.5)
        return self._window(start - m, length + 2 * m)

    def center_on(self, t: float) -> "Viewport":
        return self._window(t - self.span / 2, self.span)

    def follow(self, t: float, margin: float = 0.05) -> "Viewport":
        """Playhead running out of view: page so it reappears near the left edge (like editors do while
        playing). Unchanged when t is already inside the window."""
        if self.t0 <= t <= self.t1 - margin * self.span:
            return self
        return self._window(t - margin * self.span, self.span)


# ---- ruler ---------------------------------------------------------------------------------------
_STEPS = (0.04, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)


def tick_step(vp: Viewport, min_px: float = 70.0) -> float:
    """Smallest 'nice' step whose labels are at least min_px apart."""
    for s in _STEPS:
        if s * vp.px_per_s >= min_px:
            return float(s)
    return float(_STEPS[-1])


def fmt_tick(t: float, step: float) -> str:
    """0:05 / 1:02:30 / 0:05.2 (tenths when the step is below a second, hundredths below 0.1 s)."""
    decimals = 0 if step >= 1 else (1 if step >= 0.1 else 2)
    t = round(max(t, 0.0), decimals)
    whole = int(t)
    hh, rem = divmod(whole, 3600)
    mm, ss = divmod(rem, 60)
    frac = f"{t - whole:.{decimals}f}"[1:] if decimals else ""
    return f"{hh}:{mm:02d}:{ss:02d}{frac}" if hh else f"{mm}:{ss:02d}{frac}"


@dataclass(frozen=True)
class Tick:
    t: float
    x: float
    label: str          # "" for a minor tick


def ruler_ticks(vp: Viewport, min_px: float = 70.0, minor_per_major: int = 5) -> list[Tick]:
    step = tick_step(vp, min_px)
    minor = step / minor_per_major
    out = []
    k = math.floor(vp.t0 / minor)
    while True:
        t = k * minor
        if t > vp.t1 + 1e-9:
            break
        if t >= vp.t0 - 1e-9 and t <= vp.duration + 1e-9:
            major = abs(t / step - round(t / step)) < 1e-6
            out.append(Tick(t, vp.x_of(t), fmt_tick(t, step) if major else ""))
        k += 1
    return out


# ---- items + lanes -------------------------------------------------------------------------------
@dataclass(frozen=True)
class Item:
    """One block. end=None: open-ended (drawn to `open_end`, e.g. a cue not generated yet or an Overlay effect
    running to the video end). `resizable` = the end can be dragged (Voiceover: only cues with an End)."""
    start: float
    end: float | None = None
    label: str = ""
    style: str = ""            # the palette key the view draws with (suggested / over / active / fast / ...)
    editable: bool = True
    resizable: bool = True
    key: object = None         # owner's id (cue id, row index)
    track: int = 0             # named track (Cut: 0 = Remove, 1 = Speed-up); items only stack inside their track


def item_end(item: Item, open_end: float) -> float:
    return item.end if item.end is not None else max(open_end, item.start)


def assign_lanes(items: list[Item], open_end: float = 0.0, gap: float = 0.0) -> list[int]:
    """Greedy: each item goes in the first lane free at its start (so overlaps become visible stacks).
    Returns the lane per item, in the items' own order."""
    order = sorted(range(len(items)), key=lambda i: (items[i].start, item_end(items[i], open_end)))
    lane_ends: list[float] = []
    lanes = [0] * len(items)
    for i in order:
        s, e = items[i].start, item_end(items[i], open_end)
        for lane, last in enumerate(lane_ends):
            if s >= last + gap - 1e-9:
                lanes[i], lane_ends[lane] = lane, e
                break
        else:
            lanes[i] = len(lane_ends)
            lane_ends.append(e)
    return lanes


def track_rows(items: list[Item], n_tracks: int = 1, open_end: float = 0.0,
               max_lanes: int = 4) -> tuple[list[int], list[int]]:
    """(row per item, first row per track + the total row count as last entry). Every track has at least one row,
    so an empty track stays visible; overlaps stack inside their own track, at most max_lanes deep (the rest
    share the last row). An item with an unknown track goes to the nearest one."""
    n = max(n_tracks, 1)
    rows, first = [0] * len(items), [0]
    track = [min(max(it.track, 0), n - 1) for it in items]
    for k in range(n):
        mine = [i for i in range(len(items)) if track[i] == k]
        lanes = [min(lane, max_lanes - 1) for lane in assign_lanes([items[i] for i in mine], open_end)]
        for i, lane in zip(mine, lanes):
            rows[i] = first[k] + lane
        first.append(first[k] + max(lanes, default=0) + 1)
    return rows, first


# ---- hit testing ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class Hit:
    kind: str           # body | left | right | empty
    index: int = -1     # item index, -1 for empty


def hit_test(vp: Viewport, x: float, y: float, items: list[Item], lanes: list[int], lane_y0: float,
             lane_h: float, open_end: float = 0.0, edge_px: float = 5.0, min_px: float = 3.0,
             open_resize: bool = False) -> Hit:
    """What is under (x, y). Items drawn narrower than min_px are widened to min_px so a short cue on a zoomed
    out timeline can still be grabbed. Edges win over the body only when the block is wide enough to have a
    body left between them (>= 3 x edge_px); the last-drawn (topmost, later) item wins on overlap.
    open_resize: the right edge of an open-ended item can be grabbed too (it gets an end by dragging it)."""
    for i in range(len(items) - 1, -1, -1):
        it = items[i]
        top = lane_y0 + lanes[i] * lane_h
        if not top <= y < top + lane_h:
            continue
        x1, x2 = vp.x_of(it.start), vp.x_of(item_end(it, open_end))
        if x2 - x1 < min_px:
            mid = (x1 + x2) / 2
            x1, x2 = mid - min_px / 2, mid + min_px / 2
        if not x1 - edge_px <= x <= x2 + edge_px:
            continue
        if it.editable and x2 - x1 >= 3 * edge_px:
            if abs(x - x1) <= edge_px:
                return Hit("left", i)
            if it.resizable and (it.end is not None or open_resize) and abs(x - x2) <= edge_px:
                return Hit("right", i)
        if x1 <= x <= x2:
            return Hit("body", i)
    return Hit("empty")


# ---- snapping / dragging ------------------------------------------------------------------------
def parse_fps(text: str | float | None, default: float = 30.0) -> float:
    """"30000/1001" (core.media.video_fps) -> 29.97."""
    if isinstance(text, (int, float)):
        return float(text) if text > 0 else default
    try:
        num, _, den = str(text or "").partition("/")
        value = float(num) / float(den or 1)
        return value if value > 0 else default
    except (ValueError, ZeroDivisionError):
        return default


def snap(t: float, fps: float | None = None, targets=(), tol: float = 0.0) -> float:
    """A nearby target (another block's edge, the playhead) within `tol` seconds wins; otherwise the time is
    rounded to the nearest frame when fps is given."""
    best, dist = None, tol
    for target in targets:
        d = abs(target - t)
        if d <= dist:
            best, dist = target, d
    if best is not None:
        return best
    if fps:
        return round(t * fps) / fps
    return t


def drag(kind: str, start: float, end: float | None, dt: float, duration: float,
         min_len: float = 0.1) -> tuple[float, float | None]:
    """New (start, end) after dragging by dt seconds. body moves the whole block (kept inside the video);
    left moves only the start (not past end - min_len); right moves only the end."""
    if kind == "body":
        length = (end - start) if end is not None else 0.0
        s = min(max(start + dt, 0.0), max(duration - length, 0.0))
        return s, (s + length if end is not None else None)
    if kind == "left":
        hi = (end - min_len) if end is not None else duration
        return min(max(start + dt, 0.0), max(hi, 0.0)), end
    if kind == "right" and end is not None:
        return start, max(min(end + dt, duration), start + min_len)
    return start, end


# ---- minimap -------------------------------------------------------------------------------------
def minimap_x(t: float, duration: float, width: int) -> float:
    return PAD + (t / max(duration, 1e-9)) * max(width - 2 * PAD, 1)


def minimap_box(vp: Viewport) -> tuple[float, float]:
    """The visible window drawn on the whole-video strip (same width as the timeline); at least 4 px wide."""
    x1, x2 = minimap_x(vp.t0, vp.duration, vp.width), minimap_x(vp.t1, vp.duration, vp.width)
    if x2 - x1 < 4:
        mid = (x1 + x2) / 2
        x1, x2 = mid - 2, mid + 2
    return x1, x2


def minimap_jump(vp: Viewport, x: float) -> Viewport:
    """Click / drag on the minimap: centre the window on that time."""
    t = (x - PAD) / max(vp.width - 2 * PAD, 1) * vp.duration
    return vp.center_on(t)
