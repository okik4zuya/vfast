"""Generic zoomable timeline view: ruler, item lanes, background spans, playhead line and a minimap of the whole
video, all on ONE tk.Canvas. It holds no data of its own beyond what it draws: the owner gives it Items
(core.timeline_geom.Item) and gets callbacks; every number comes from core/timeline_geom.py (tested without Tk).

    on_select(index)                 a block was clicked (pressed)
    on_seek(seconds, final)          click / drag on empty track, or a click on a block (its start); final=False
                                     while dragging (owner scrubs with seek_to_throttled)
    on_edit(index, start, end, final) a block was moved / resized; final=False while dragging (view only),
                                     True once on release (owner writes the spec only then, D-plan)
    on_add_at(seconds)               double-click on empty track

Mouse: wheel = zoom at the cursor, Shift+wheel = pan, middle-drag = pan, drag on the minimap = move the window.
Wheel handlers return "break": panels put timelines inside a CTkScrollableFrame.
Status is never shown by colour alone (D19): suggested = dashed outline, over = thick red outline, plus the
label text the owner gives. widgets/timeline.py (the old Cut/Trim bar) is untouched; it migrates later (phase 7).
"""
import time
import tkinter as tk
from typing import Callable, Optional

import customtkinter as ctk

from core import timeline_geom as tg

BG = "#1a1a1a"
TRACK = "#262626"
RULER_FG = "#9a9a9a"
TICK = "#4a4a4a"
PLAYHEAD = "#f43f5e"
MINIMAP_BG = "#2a2a2a"
MINIMAP_BOX = "#e5e5e5"
FONT = ("Segoe UI", 8)
LABEL_FONT = ("Segoe UI", 8, "bold")

# One palette for every timeline user. A style string may combine keys with "+": "suggested+over".
STYLES = {
    "": {"fill": "#2563eb", "outline": "#3b82f6"},
    "estimate": {"fill": "#1e3a5f", "outline": "#3b82f6"},          # length is an estimate (not generated)
    "generated": {"fill": "#2563eb", "outline": "#60a5fa"},
    "stale": {"fill": "#57534e", "outline": "#a8a29e"},              # clip no longer matches the text
    "suggested": {"fill": "", "outline": "#94a3b8", "dash": (4, 3)},
    "tight": {"outline": "#f59e0b", "width": 2},
    "over": {"outline": "#ef4444", "width": 3},
    "selected": {"outline": "#ffd43b", "width": 2},
    # background spans
    "fast": {"fill": "#14532d", "text": "#4ade80"},
    "removed": {"fill": "#7f1d1d", "text": "#fca5a5"},
}
SELECTED_OUTLINE = "#ffd43b"


def style_of(style: str, selected: bool = False) -> dict:
    out = {"fill": STYLES[""]["fill"], "outline": STYLES[""]["outline"], "width": 1, "dash": ()}
    for key in [k for k in (style or "").split("+") if k] + (["selected"] if selected else []):
        out.update(STYLES.get(key, {}))
    if selected:                       # selection must stay visible on top of 'over'
        out["outline"], out["width"] = SELECTED_OUTLINE, max(out["width"], 2)
    return out


class TimelineView(ctk.CTkFrame):
    RULER_H = 20
    LANE_H = 30
    BG_H = 8              # background span strip (speed-up / removed) above the lanes
    MINIMAP_H = 12
    GAP = 4
    MIN_LANES = 1
    MAX_LANES = 4         # more overlapping lanes than this share the last one
    EDGE_PX = 5
    SNAP_PX = 6
    FOLLOW_PAUSE = 2.5    # s after a manual zoom/pan during which the view does not follow the playhead

    def __init__(self, parent, duration: float = 0.0,
                 on_select: Optional[Callable[[int], None]] = None,
                 on_seek: Optional[Callable[[float, bool], None]] = None,
                 on_edit: Optional[Callable[[int, float, Optional[float], bool], None]] = None,
                 on_add_at: Optional[Callable[[float], None]] = None):
        super().__init__(parent, fg_color="transparent")
        self.on_select, self.on_seek, self.on_edit, self.on_add_at = on_select, on_seek, on_edit, on_add_at
        self.items: list[tg.Item] = []
        self.lanes: list[int] = []
        self.background: list[tuple] = []     # (start, end, style, label)
        self.selected: Optional[int] = None
        self.playhead: Optional[float] = None
        self.fps: Optional[float] = None
        self.open_end = 0.0
        self.vp = tg.Viewport.full(duration, 400)
        self._drag = None                     # dict while a block / seek / pan / minimap drag runs
        self._manual_view_at = 0.0

        self.canvas = tk.Canvas(self, height=self._height(), bg=BG, highlightthickness=0)
        self.canvas.pack(fill="x", expand=True)
        c = self.canvas
        c.bind("<Configure>", self._on_configure)
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_motion)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Double-Button-1>", self._on_double)
        c.bind("<MouseWheel>", self._on_wheel)
        c.bind("<Shift-MouseWheel>", self._on_shift_wheel)
        c.bind("<ButtonPress-2>", self._on_pan_press)
        c.bind("<B2-Motion>", self._on_pan_motion)
        c.bind("<ButtonRelease-2>", lambda e: self._end_drag())

    # ---- layout ------------------------------------------------------------------------------
    def _n_lanes(self) -> int:
        return min(max(max(self.lanes, default=-1) + 1, self.MIN_LANES), self.MAX_LANES)

    def _lane_y0(self) -> int:
        return self.RULER_H + self.BG_H + self.GAP

    def _minimap_y0(self) -> int:
        return self._lane_y0() + self._n_lanes() * self.LANE_H + self.GAP

    def _height(self) -> int:
        return self._minimap_y0() + self.MINIMAP_H + 2

    def _lane_of(self, i: int) -> int:
        return min(self.lanes[i], self.MAX_LANES - 1)

    # ---- owner API -----------------------------------------------------------------------------
    def set_duration(self, duration: float):
        self.vp = self.vp.with_duration(duration)
        self.redraw()

    def set_fps(self, fps: Optional[float]):
        self.fps = fps

    def set_items(self, items: list[tg.Item], selected: Optional[int] = None, open_end: Optional[float] = None):
        if self._drag and self._drag["kind"] in ("body", "left", "right"):
            self._drag = None                 # the owner replaced the data mid-drag: drop the drag
        self.items = list(items)
        self.open_end = self.vp.duration if open_end is None else open_end
        self.lanes = tg.assign_lanes(self.items, self.open_end)
        self.selected = selected if selected is not None and 0 <= selected < len(self.items) else None
        h = self._height()
        if int(self.canvas.cget("height")) != h:
            self.canvas.configure(height=h)
        self.redraw()

    def set_background(self, spans: list[tuple]):
        """[(start, end, style, label)], drawn in a thin strip above the lanes (e.g. Cut's speed-up 'x3')."""
        self.background = list(spans)
        self.redraw()

    def select(self, index: Optional[int], reveal: bool = True):
        self.selected = index if index is not None and 0 <= index < len(self.items) else None
        if reveal and self.selected is not None:
            it = self.items[self.selected]
            if not self.vp.visible(it.start, tg.item_end(it, self.open_end)):
                self.vp = self.vp.center_on(it.start)
        self.redraw()

    def set_playhead(self, t: Optional[float], follow: bool = True):
        self.playhead = t
        if (follow and t is not None and self._drag is None
                and time.monotonic() - self._manual_view_at > self.FOLLOW_PAUSE):
            self.vp = self.vp.follow(t)
        self._draw_playhead()

    def zoom_full(self):
        self.vp = tg.Viewport.full(self.vp.duration, self.vp.width)
        self.redraw()

    def fit_item(self, index: Optional[int] = None):
        i = self.selected if index is None else index
        if i is None or not 0 <= i < len(self.items):
            return
        it = self.items[i]
        self.vp = self.vp.fit(it.start, tg.item_end(it, self.open_end))
        self._manual_view_at = time.monotonic()
        self.redraw()

    def zoom(self, factor: float, t: Optional[float] = None):
        self.vp = self.vp.zoom_at(self.vp.t0 + self.vp.span / 2 if t is None else t, factor)
        self._manual_view_at = time.monotonic()
        self.redraw()

    # ---- drawing ----------------------------------------------------------------------------------
    def _on_configure(self, event):
        self.vp = self.vp.resized(event.width)
        self.redraw()

    def redraw(self):
        c = self.canvas
        c.delete("all")
        w = self.vp.width
        vp = self.vp
        # ruler
        for tick in tg.ruler_ticks(vp):
            if tick.label:
                c.create_line(tick.x, self.RULER_H - 7, tick.x, self.RULER_H, fill=RULER_FG)
                c.create_text(tick.x + 2, 2, text=tick.label, anchor="nw", fill=RULER_FG, font=FONT)
            else:
                c.create_line(tick.x, self.RULER_H - 3, tick.x, self.RULER_H, fill=TICK)
        # background spans
        y0 = self.RULER_H
        for s, e, style, label in self.background:
            if not vp.visible(s, e):
                continue
            st = STYLES.get(style, STYLES["fast"])
            x1, x2 = max(vp.x_of(s), 0), min(vp.x_of(e), w)
            c.create_rectangle(x1, y0 + 1, max(x2, x1 + 1), y0 + self.BG_H, fill=st.get("fill", "#333"), width=0)
            if label and x2 - x1 > 24:
                c.create_text(x1 + 2, y0 + self.BG_H / 2, text=label, anchor="w",
                              fill=st.get("text", "#ddd"), font=("Segoe UI", 6))
        # lanes
        ly = self._lane_y0()
        for lane in range(self._n_lanes()):
            top = ly + lane * self.LANE_H
            c.create_rectangle(tg.PAD, top + 2, w - tg.PAD, top + self.LANE_H - 2, fill=TRACK, width=0)
        order = [i for i in range(len(self.items)) if i != self.selected]
        if self.selected is not None:
            order.append(self.selected)               # drawn last = on top
        for i in order:
            self._draw_item(i)
        self._draw_minimap()
        self._draw_playhead()

    def _draw_item(self, i: int):
        it, vp, c = self.items[i], self.vp, self.canvas
        end = tg.item_end(it, self.open_end)
        if not vp.visible(it.start, end):
            return
        top = self._lane_y0() + self._lane_of(i) * self.LANE_H + 3
        bottom = top + self.LANE_H - 6
        x1, x2 = vp.x_of(it.start), vp.x_of(end)
        if x2 - x1 < 3:
            mid = (x1 + x2) / 2
            x1, x2 = mid - 1.5, mid + 1.5
        st = style_of(it.style, i == self.selected)
        tag = f"item{i}"                     # every canvas item of this block carries it (see _redraw_item)
        c.create_rectangle(x1, top, x2, bottom, fill=st["fill"], outline=st["outline"], width=st["width"],
                           dash=st["dash"] or "", tags=("item", tag))
        flags = (it.style or "").split("+")
        if i == self.selected and ("over" in flags or "tight" in flags) and x2 - x1 > 8:
            inner = STYLES["over" if "over" in flags else "tight"]["outline"]   # keep the warning visible
            c.create_rectangle(x1 + 3, top + 3, x2 - 3, bottom - 3, outline=inner, width=2, fill="", tags=(tag,))
        if it.editable and i == self.selected and x2 - x1 >= 3 * self.EDGE_PX:
            for x in ([x1] + ([x2] if it.resizable and it.end is not None else [])):
                c.create_rectangle(x - 2, top + 4, x + 2, bottom - 4, fill=SELECTED_OUTLINE, width=0, tags=(tag,))
        if it.label:
            vis1, vis2 = max(x1, tg.PAD), min(x2, vp.width - tg.PAD)
            room = int((vis2 - vis1 - 8) / 6)          # ~6 px per character at 8 pt bold
            short = it.label.split(" · ")[0]          # "3 · over" -> "3" when the words do not fit
            if len(it.label) <= room:
                text = it.label
            elif len(short) <= room:
                text = short
            else:
                text = ""
            if text:
                c.create_text(vis1 + 4, (top + bottom) / 2, text=text, anchor="w", fill="#f8fafc",
                              font=LABEL_FONT, tags=("label", tag))

    def _redraw_item(self, i: int):
        """Only block i (while it is dragged): a full redraw recreates every block, minimap tick and label -
        measured ~120 ms per mouse move with 500 cues; this is one block. Lanes and minimap catch up on release."""
        self.canvas.delete(f"item{i}")
        self._draw_item(i)
        self.canvas.tag_raise("playhead")

    def _draw_minimap(self):
        c, vp = self.canvas, self.vp
        y = self._minimap_y0()
        c.create_rectangle(tg.PAD, y, vp.width - tg.PAD, y + self.MINIMAP_H, fill=MINIMAP_BG, width=0)
        for i, it in enumerate(self.items):            # every item as a thin tick, whole duration
            x = tg.minimap_x(it.start, vp.duration, vp.width)
            c.create_line(x, y + 2, x, y + self.MINIMAP_H - 2,
                          fill=SELECTED_OUTLINE if i == self.selected else "#64748b")
        if vp.span < vp.duration - 1e-6:
            x1, x2 = tg.minimap_box(vp)
            c.create_rectangle(x1, y, x2, y + self.MINIMAP_H, outline=MINIMAP_BOX, width=1)

    def _draw_playhead(self):
        c = self.canvas
        c.delete("playhead")
        if self.playhead is None:
            return
        vp = self.vp
        y_mm = self._minimap_y0()
        mx = tg.minimap_x(self.playhead, vp.duration, vp.width)
        c.create_line(mx, y_mm, mx, y_mm + self.MINIMAP_H, fill=PLAYHEAD, width=1, tags="playhead")
        if vp.t0 <= self.playhead <= vp.t1:
            x = vp.x_of(self.playhead)
            c.create_line(x, 0, x, y_mm - 2, fill=PLAYHEAD, width=2, tags="playhead")
            c.create_polygon(x - 5, 0, x + 5, 0, x, 6, fill=PLAYHEAD, outline="", tags="playhead")

    # ---- mouse ------------------------------------------------------------------------------------
    def _in_minimap(self, y: float) -> bool:
        y0 = self._minimap_y0()
        return y0 - 2 <= y <= y0 + self.MINIMAP_H + 2

    def _hit(self, x, y) -> tg.Hit:
        lanes = [self._lane_of(i) for i in range(len(self.items))]
        return tg.hit_test(self.vp, x, y, self.items, lanes, self._lane_y0(), self.LANE_H, self.open_end,
                           self.EDGE_PX)

    def _snap(self, t: float, index: int) -> float:
        targets = [] if self.playhead is None else [self.playhead]
        for j, it in enumerate(self.items):
            if j != index:
                targets += [it.start, tg.item_end(it, self.open_end)]
        return tg.snap(t, self.fps, targets, self.SNAP_PX / self.vp.px_per_s)

    def _on_press(self, event):
        self.canvas.focus_set()
        if self._in_minimap(event.y):
            self._drag = {"kind": "minimap"}
            self._minimap_to(event.x)
            return
        hit = self._hit(event.x, event.y)
        if hit.kind == "empty":
            t = self.vp.t_of(event.x)
            self._drag = {"kind": "seek"}
            self._seek(t, False)
            return
        it = self.items[hit.index]
        self.selected = hit.index
        self.redraw()
        if self.on_select:
            self.on_select(hit.index)
        kind = hit.kind if it.editable else "click"
        if kind == "left" and not it.resizable and it.end is not None:
            kind = "body"      # its end is only drawn (e.g. an estimated length): moving the start moves it all
        self._drag = {"kind": kind, "index": hit.index, "x0": event.x, "start": it.start, "end": it.end,
                      "moved": False, "new": (it.start, it.end)}

    def _on_motion(self, event):
        d = self._drag
        if d is None:
            return
        if d["kind"] == "minimap":
            self._minimap_to(event.x)
            return
        if d["kind"] == "seek":
            self._seek(self.vp.t_of(event.x), False)
            return
        if d["kind"] == "click" or abs(event.x - d["x0"]) < 2 and not d["moved"]:
            return
        d["moved"] = True
        dt = (event.x - d["x0"]) / self.vp.px_per_s
        s, e = tg.drag(d["kind"], d["start"], d["end"], dt, self.vp.duration)
        i = d["index"]
        if d["kind"] in ("body", "left"):
            snapped = self._snap(s, i)
            shift = snapped - s
            s = snapped
            if d["kind"] == "body" and e is not None:
                e += shift
            s, e = tg.drag("body" if d["kind"] == "body" else "left", s, e, 0.0, self.vp.duration)
        else:
            e = self._snap(e, i) if e is not None else e
            s, e = tg.drag("right", s, e, 0.0, self.vp.duration)
        d["new"] = (s, e)
        old = self.items[i]
        self.items[i] = tg.Item(s, e, old.label, old.style, old.editable, old.resizable, old.key)
        self._redraw_item(i)
        if self.on_edit:
            self.on_edit(i, s, e, False)
        if self.on_seek:                               # show the frame under the grabbed edge
            self.on_seek(e if d["kind"] == "right" else s, False)

    def _on_release(self, event):
        d, self._drag = self._drag, None
        if d is None:
            return
        if d["kind"] == "seek":
            self._seek(self.vp.t_of(event.x), True)
        elif d["kind"] in ("body", "left", "right", "click"):
            if d.get("moved"):
                self.lanes = tg.assign_lanes(self.items, self.open_end)
                self.redraw()
                if self.on_edit:
                    s, e = d["new"]
                    self.on_edit(d["index"], s, e, True)
            elif self.on_seek:
                self.on_seek(self.items[d["index"]].start, True)

    def _on_double(self, event):
        # Tk sends a fast second click ONLY to the Double binding, not to <ButtonPress-1>: handle it as a press
        # too, or "click a block, then drag it at once" would lose the drag.
        empty = not self._in_minimap(event.y) and self._hit(event.x, event.y).kind == "empty"
        self._on_press(event)
        if empty and self.on_add_at:
            self.on_add_at(self.vp.t_of(event.x))

    def _seek(self, t: float, final: bool):
        self.playhead = t
        self._draw_playhead()
        if self.on_seek:
            self.on_seek(t, final)

    def _minimap_to(self, x: float):
        self.vp = tg.minimap_jump(self.vp, x)
        self._manual_view_at = time.monotonic()
        self.redraw()

    def _on_wheel(self, event):
        factor = 1.25 if event.delta > 0 else 0.8
        self.vp = self.vp.zoom_at(self.vp.t_of(event.x, clamp=False), factor)
        self._manual_view_at = time.monotonic()
        self.redraw()
        return "break"

    def _on_shift_wheel(self, event):
        self.vp = self.vp.pan(-self.vp.span * 0.15 * (1 if event.delta > 0 else -1))
        self._manual_view_at = time.monotonic()
        self.redraw()
        return "break"

    def _on_pan_press(self, event):
        self._drag = {"kind": "pan", "x": event.x, "vp": self.vp}

    def _on_pan_motion(self, event):
        d = self._drag
        if d and d["kind"] == "pan":
            self.vp = d["vp"].pan_px(event.x - d["x"])
            self._manual_view_at = time.monotonic()
            self.redraw()

    def _end_drag(self):
        self._drag = None
