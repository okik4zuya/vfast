import tkinter as tk
from typing import Callable, Optional

import customtkinter as ctk

BG = "#1a1a1a"
TRACK = "#3a3a3a"
KEPT = "#2563eb"
REMOVED = "#b91c1c"
ACTIVE_REMOVED = "#f97316"
FAST = "#16a34a"
ACTIVE_FAST = "#4ade80"
HANDLE = "#f0f0f0"
HANDLE_ACTIVE = "#ffd43b"


class Timeline(ctk.CTkFrame):
    """Canvas-based range bar scaled to a known duration. No thumbnails.

    mode="single": one draggable start/end handle pair (Trim panel).
    mode="multi": every range renders as a shaded block; only the active
    range's handles are draggable (Cut panel); others are static. A second, independent layer
    (`set_fast_ranges`, green) holds the speed-up ranges; the active layer is "remove" or "fast".
    """

    HANDLE_RADIUS = 6
    TRACK_Y = 28
    HEIGHT = 56

    def __init__(self, parent, duration: float = 0.0, mode: str = "single",
                 on_change: Optional[Callable] = None,
                 on_scrub: Optional[Callable[[float], None]] = None,
                 on_change_layer: Optional[Callable] = None):
        """on_scrub(seconds): called while a handle is dragged, with the time under that handle
        (the owner shows that frame in the player).
        on_change_layer(layer, idx, start, end): if given it is called instead of on_change, so the
        owner knows which layer ("remove"|"fast") was dragged."""
        super().__init__(parent, fg_color="transparent")
        self.duration = max(duration, 0.001)
        self.mode = mode
        self.on_change = on_change
        self.on_scrub = on_scrub
        self.on_change_layer = on_change_layer

        self.ranges: list[list[float]] = []  # [start, end] per range
        self.active_index = 0
        self.fast_ranges: list[list[float]] = []
        self.fast_active = 0
        self.active_layer = "remove"

        self.canvas = tk.Canvas(self, height=self.HEIGHT, bg=BG, highlightthickness=0)
        self.canvas.pack(fill="x", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._redraw())
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        self._drag_target = None  # ("start"|"end", range_index)

    def set_duration(self, duration: float):
        self.duration = max(duration, 0.001)
        self._redraw()

    def set_range(self, start: float, end: float):
        self.ranges = [[start, end]]
        self.active_index = 0
        self._redraw()

    def get_range(self) -> tuple[float, float]:
        if not self.ranges:
            return (0.0, self.duration)
        s, e = self.ranges[0]
        return (s, e)

    def set_ranges(self, ranges: list[tuple[float, float]], active_index: int = 0):
        self.ranges = [[s, e] for s, e in ranges]
        self.active_index = active_index if ranges else 0
        self._redraw()

    def set_fast_ranges(self, ranges: list[tuple[float, float]], active_index: int = 0):
        self.fast_ranges = [[s, e] for s, e in ranges]
        self.fast_active = active_index if ranges else 0
        self._redraw()

    def set_active(self, index: int, layer: str = "remove"):
        self.active_layer = layer
        if layer == "fast":
            self.fast_active = index
        else:
            self.active_index = index
        self._redraw()

    def _x_of(self, t: float) -> int:
        w = max(self.canvas.winfo_width(), 1)
        pad = 10
        usable = max(w - 2 * pad, 1)
        return pad + int((t / self.duration) * usable)

    def _t_of(self, x: int) -> float:
        w = max(self.canvas.winfo_width(), 1)
        pad = 10
        usable = max(w - 2 * pad, 1)
        t = ((x - pad) / usable) * self.duration
        return max(0.0, min(self.duration, t))

    def _redraw(self):
        c = self.canvas
        c.delete("all")
        w = max(c.winfo_width(), 1)
        y = self.TRACK_Y

        c.create_line(10, y, w - 10, y, fill=TRACK, width=4, capstyle="round")
        c.create_text(10, y + 16, text=_fmt(0), fill="#999", anchor="w", font=("Segoe UI", 8))
        c.create_text(w - 10, y + 16, text=_fmt(self.duration), fill="#999", anchor="e", font=("Segoe UI", 8))

        if self.mode == "multi":
            for i, (s, e) in enumerate(self.fast_ranges):  # first: a removed stretch is drawn over it
                active = self.active_layer == "fast" and i == self.fast_active
                self._draw_range(s, e, ACTIVE_FAST if active else FAST, 8 if active else 6, active)
            if self.fast_ranges:
                c.create_text(10, 9, text="red = removed   green = speed-up", fill="#999",
                              anchor="w", font=("Segoe UI", 8))
        for i, (s, e) in enumerate(self.ranges):
            if self.mode == "multi":
                active = self.active_layer == "remove" and i == self.active_index
                self._draw_range(s, e, ACTIVE_REMOVED if active else REMOVED, 8 if active else 6, active)
            else:
                self._draw_range(s, e, KEPT, 6, i == self.active_index, handles=True)

    def _draw_range(self, s: float, e: float, color: str, width: int, active: bool, handles: bool = False):
        c, y = self.canvas, self.TRACK_Y
        x1, x2 = self._x_of(s), self._x_of(e)
        c.create_line(x1, y, x2, y, fill=color, width=width, capstyle="round")
        if handles or active:
            r = self.HANDLE_RADIUS
            hc = HANDLE_ACTIVE if active else HANDLE
            c.create_oval(x1 - r, y - r, x1 + r, y + r, fill=hc, outline="")
            c.create_oval(x2 - r, y - r, x2 + r, y + r, fill=hc, outline="")

    def _layer_ranges(self, layer: str) -> list[list[float]]:
        return self.fast_ranges if layer == "fast" else self.ranges

    def _on_press(self, event):
        layer = self.active_layer if self.mode == "multi" else "remove"
        ranges = self._layer_ranges(layer)
        idx = (self.fast_active if layer == "fast" else self.active_index) if self.mode == "multi" else 0
        if not ranges or idx >= len(ranges):
            self._drag_target = None
            return
        s, e = ranges[idx]
        xs, xe = self._x_of(s), self._x_of(e)
        if abs(event.x - xs) <= self.HANDLE_RADIUS + 3:
            self._drag_target = ("start", idx, layer)
        elif abs(event.x - xe) <= self.HANDLE_RADIUS + 3:
            self._drag_target = ("end", idx, layer)
        else:
            self._drag_target = None

    def _on_drag(self, event):
        if not self._drag_target:
            return
        which, idx, layer = self._drag_target
        ranges = self._layer_ranges(layer)
        if idx >= len(ranges):
            return
        t = self._t_of(event.x)
        s, e = ranges[idx]
        if which == "start":
            ranges[idx][0] = min(t, e - 0.05)
        else:
            ranges[idx][1] = max(t, s + 0.05)
        self._redraw()
        if self.on_change_layer:
            self.on_change_layer(layer, idx, ranges[idx][0], ranges[idx][1])
        elif self.on_change:
            self.on_change(idx, ranges[idx][0], ranges[idx][1])
        if self.on_scrub:
            self.on_scrub(ranges[idx][0] if which == "start" else ranges[idx][1])

    def _on_release(self, event):
        self._drag_target = None


def _fmt(seconds: float) -> str:
    seconds = max(0, int(seconds))
    mm, ss = divmod(seconds, 60)
    hh, mm = divmod(mm, 60)
    if hh:
        return f"{hh}:{mm:02d}:{ss:02d}"
    return f"{mm}:{ss:02d}"
