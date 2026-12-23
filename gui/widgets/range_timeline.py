"""Timeline for panels that edit Start/End ranges in named tracks (Trim: Keep + Clips; Cut: Remove + Speed-up). Owns no data:
the panel calls `set_rows` after every change and writes its fields / spec in the callbacks.

A block is addressed as (track, row), row = the index in the list the panel passed for that track. Rows that are
empty, unparsable or backwards are left off the timeline (the panel's banner and list still show them).

    on_select(track, row)                       a block was pressed
    on_seek(seconds, final)                     TimelinePlayer.seek
    on_change(track, row, start, end, final)    seconds; final=False while dragging: update the fields only
    on_add(track, seconds, end)                 double-click on empty track (end=None: the panel picks a length), or a
                                                range finished with the playhead flag
    on_deselect()                               [+] on the flag: the panel drops its selection (only with 2+ add tracks)
    on_mark(track, row, is_start)               key I / O: put Start / End of the selected block at the playhead
    on_delete(track, row)                       key Delete on the selected block (the panel confirms)

The flag on top of the red playhead line always names what its buttons act on:
    nothing selected     [+ Remove] 0:12.0 [+ Speed-up]
    a block selected     Speed-up 1 [Start] 0:12.0 [End] [+]      (one add track: [+ Clip] instead of [+])
    range being made     [End Remove] 0:12.0 [x]                  dashed block from its start to the playhead (`draft`;
                                                                  view only, the panel hears of it when it is ended)
While the video plays only the time is shown (moving buttons cannot be hit); I / O keep working.
The line itself can be dragged, also over a block; there a block's edge wins over the line, the line over the body.

Keys work anywhere in the window except while typing in a field.
"""
import threading
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Optional

import customtkinter as ctk

from core import timeline_geom as tg
from core.cut import parse_time
from core.media import video_fps
from widgets.timeline_view import LABEL_FONT, PLAYHEAD, TimelineView, style_of


def row_seconds(start: str, end: str, duration: float) -> Optional[tuple[float, float]]:
    """The part of a row that can be drawn, or None."""
    try:
        s, e = parse_time(start), parse_time(end)
    except ValueError:
        return None
    if duration > 0:
        e = min(e, duration)
    return (s, e) if e > s else None


def length_text(seconds: float) -> str:
    return f"{seconds:.1f} s" if seconds < 60 else tg.fmt_tick(seconds, 1)


MIN_RANGE = 0.05          # s between Start and End
BUTTON, BUTTON_OFF, TEXT, TEXT_OFF = "#3f3f46", "#262626", "#f8fafc", "#6b7280"


class RangeTimeline(TimelineView):
    TOP = 22              # the flag's strip
    BG_H = 0              # no background spans here
    GRAB_PX = 4           # the playhead line can be grabbed this close
    STILL_MS = 450        # no new position for this long = not playing

    def __init__(self, parent, tracks: list[str], styles: list[str], add_tracks: set[int],
                 on_select: Callable[[int, int], None], on_seek: Callable[[float, bool], None],
                 on_change: Callable[[int, int, float, float, bool], None],
                 on_add: Callable[[int, float], None],
                 on_mark: Callable[[int, int, bool], None],
                 on_delete: Callable[[int, int], None], on_deselect: Callable[[], None] = lambda: None,
                 names: Optional[list[str]] = None, max_lanes: int = 2):
        """styles: palette key per track (timeline_view.STYLES); add_tracks: where ranges can be added;
        names: what one block of a track is called on the flag (default: the track names)."""
        self._cb_deselect, self._names = on_deselect, names or tracks
        self.draft: Optional[tuple[int, float]] = None    # (track, start) of the range being made
        self._flag_boxes = []         # (x1, x2, action | None = disabled) of the drawn buttons
        self._flag_span = None        # (x1, x2) of the drawn time: a grip
        self._moves, self._still_job = 0, None            # playing? see set_playhead
        self._font = None
        self._cb_select, self._cb_change, self._cb_add = on_select, on_change, on_add
        self._cb_mark, self._cb_delete = on_mark, on_delete
        self._styles, self._add_tracks = styles, add_tracks
        self._pending = None          # rows that arrived while a block was being dragged
        self._video_gen = 0
        super().__init__(parent, 0.0, on_select=self._item_selected, on_seek=on_seek, on_edit=self._item_edited,
                         on_add_track=self._add_in, click="point")
        self.set_tracks(tracks, max_lanes)
        self._keys = {"<KeyPress-i>": lambda e: self._key_mark(True), "<KeyPress-I>": lambda e: self._key_mark(True),
                      "<KeyPress-o>": lambda e: self._key_mark(False), "<KeyPress-O>": lambda e: self._key_mark(False),
                      "<KeyPress-Delete>": self._key_delete, "<KeyPress-Escape>": self._key_cancel}
        for seq, fn in self._keys.items():
            tk.Misc.bind_all(self, seq, fn)       # CTk widgets refuse bind_all; Tk itself is fine

    def destroy(self):
        self._video_gen += 1
        if self._still_job is not None:
            self.after_cancel(self._still_job)
        for seq in self._keys:
            tk.Misc.unbind_all(self, seq)
        super().destroy()

    # ---- owner API ------------------------------------------------------------------------------
    def load_video(self, path: Optional[str], duration: float):
        """New video: full view, playhead at 0, frame rate read off the Tk thread (drags then snap to frames)."""
        self._video_gen += 1
        gen = self._video_gen
        self._drag = self._pending = self.draft = None
        self.set_fps(None)
        self.vp = tg.Viewport.full(duration, self.vp.width)
        self._manual_view_at = 0.0
        self.set_playhead(0.0 if path else None)
        self.redraw()
        if not path:
            return

        def work():
            fps = tg.parse_fps(video_fps(path))
            try:
                self.after(0, lambda: gen == self._video_gen and self.set_fps(fps))
            except (tk.TclError, RuntimeError):
                pass                              # panel gone
        threading.Thread(target=work, daemon=True).start()

    def set_rows(self, rows: list[list[tuple[str, str]]], selected: Optional[tuple[int, int]] = None,
                 labels: Optional[Callable[[int, int], str]] = None):
        """rows[track] = [(start text, end text)]; selected = (track, row); labels(track, row) -> block name."""
        if self._drag and self._drag["kind"] in ("body", "left", "right"):
            self._pending = (rows, selected, labels)     # e.g. the field left by this very press reports its change
            return
        self._pending = None
        items = []
        for k, track in enumerate(rows):
            for i, (start, end) in enumerate(track):
                got = row_seconds(start, end, self.vp.duration)
                if got:
                    name = labels(k, i) if labels else str(i + 1)
                    items.append(tg.Item(*got, f"{name} · {length_text(got[1] - got[0])}", self._styles[k],
                                         key=(k, i), track=k))
        self.set_items(items, self._find(selected, items), open_end=self.vp.duration)

    def select_row(self, track: int, row: int, reveal: bool = True):
        self.select(self._find((track, row), self.items), reveal)

    @staticmethod
    def _find(key, items) -> Optional[int]:
        return next((n for n, it in enumerate(items) if it.key == key), None)

    @property
    def selected_key(self) -> Optional[tuple[int, int]]:
        return self.items[self.selected].key if self.selected is not None else None

    # ---- playhead flag ----------------------------------------------------------------------------
    @property
    def playing(self) -> bool:
        return self._moves >= 2

    def set_playhead(self, t: Optional[float], follow: bool = True):
        """The player's position. Nobody tells us 'playing': two small steps shortly after each other mean it."""
        if t is not None and self.playhead is not None and 0.06 < abs(t - self.playhead) < 2.0:
            self._moves += 1
            if self._still_job is not None:
                self.after_cancel(self._still_job)
            self._still_job = self.after(self.STILL_MS, self._stands_still)
        super().set_playhead(t, follow)

    def _stands_still(self):
        self._still_job, self._moves = None, 0
        self._draw_playhead()

    def _flag_parts(self) -> list[tuple]:
        """[(text, action, fill)] left to right; action: None = disabled, "" = plain text, "time" = the time itself."""
        t = self.playhead
        time_part = (tg.fmt_tick(t, 0.1), "time", PLAYHEAD)
        if self.playing:
            return [time_part]
        if self.draft:
            track, start = self.draft
            ok = t - start >= MIN_RANGE
            return [(f"End {self._names[track]}", "finish" if ok else None, self._colour(track)), time_part,
                    ("✕", "cancel", BUTTON)]
        room = self.vp.duration - t >= MIN_RANGE       # nothing can start at the very end
        new = [(f"+ {self._names[k]}", ("new", k) if room else None, self._colour(k)) for k in sorted(self._add_tracks)]
        if self.selected_key is None:
            return new[:1] + [time_part] + new[1:]
        (track, row), it = self.selected_key, self.items[self.selected]
        name = self._names[track] + (f" {row + 1}" if track in self._add_tracks else "")
        return [(name, "", self._colour(track)),
                ("Start", "start" if it.end - t >= MIN_RANGE else None, BUTTON), time_part,
                ("End", "end" if t - it.start >= MIN_RANGE else None, BUTTON),
                *(new if len(new) == 1 else [("+", "deselect", BUTTON)])]

    def _colour(self, track: int) -> str:
        return style_of(self._styles[track])["fill"]

    def _draw_playhead(self):
        super()._draw_playhead()
        self._flag_boxes, self._flag_span = [], None
        t, vp, c = self.playhead, self.vp, self.canvas
        if t is None or vp.duration <= 0.01:
            return
        if self.draft:
            self._draw_draft(t)
        if not vp.t0 <= t <= vp.t1:
            return
        if self._font is None:
            self._font = tkfont.Font(root=self, font=LABEL_FONT)
        parts = self._flag_parts()
        gap, pad = 3, 6
        widths = [self._font.measure(p[0]) + 2 * pad for p in parts]
        n = next(i for i, p in enumerate(parts) if p[1] == "time")
        total = sum(widths) + gap * (len(parts) - 1)
        x = vp.x_of(t) - sum(widths[:n]) - gap * n - widths[n] / 2       # the time sits on the line ...
        x = max(0, min(x, vp.width - total))                             # ... unless the flag would be cut off
        for (text, action, fill), w in zip(parts, widths):
            off = action is None
            c.create_rectangle(x, 1, x + w, self.TOP - 3, fill=BUTTON_OFF if off else fill, width=0, tags=("playhead", "flag"))
            c.create_text(x + w / 2, (self.TOP - 2) / 2, text=text, fill=TEXT_OFF if off else TEXT, font=LABEL_FONT,
                          tags=("playhead", "flag"))
            if action == "time":
                self._flag_span = (x, x + w)
            else:
                self._flag_boxes.append((x, x + w, action or None))
            x += w + gap

    def _draw_draft(self, t: float):
        track, start = self.draft
        x1, x2 = (min(max(self.vp.x_of(v), 0), self.vp.width) for v in (start, max(t, start)))
        top = self._lane_y0() + self._first_row[track] * self.LANE_H + 3
        self.canvas.create_rectangle(x1, top, max(x2, x1 + 2), top + self.LANE_H - 6, fill="", width=2, dash=(4, 3),
                                     outline=style_of(self._styles[track])["outline"], tags=("playhead", "draft"))

    def _flag_action(self, x: float, y: float):
        if y >= self.TOP:
            return None
        return next((a for x1, x2, a in self._flag_boxes if x1 <= x <= x2), None)

    def _on_head(self, x: float, y: float) -> bool:
        """Is (x, y) on the playhead: its time on the flag, or the line (where no block edge is)?"""
        if self.playhead is None or y >= self._minimap_y0() - 2:
            return False
        if y < self.TOP:
            return self._flag_span is not None and self._flag_span[0] <= x <= self._flag_span[1]
        return abs(x - self.vp.x_of(self.playhead)) <= self.GRAB_PX and self._hit(x, y).kind not in ("left", "right")

    def _do(self, action):
        if action in ("start", "end") and self.selected_key is not None:
            self._cb_mark(*self.selected_key, action == "start")
        elif action == "deselect":
            self._cb_deselect()
        elif action == "finish":
            self._finish_draft()
        elif action == "cancel":
            self.draft = None
        elif isinstance(action, tuple):
            self.draft = (action[1], self.playhead)
        self.redraw()

    def _finish_draft(self):
        (track, start), end = self.draft, self.playhead
        if end is not None and end - start >= MIN_RANGE:
            self.draft = None
            self._cb_add(track, start, end)

    def _cursor_at(self, event) -> str:
        if self._flag_action(event.x, event.y):
            return "hand2"
        return "sb_h_double_arrow" if self._on_head(event.x, event.y) else super()._cursor_at(event)

    def _on_press(self, event):
        action = self._flag_action(event.x, event.y)
        if action:
            self.canvas.focus_set()
            self._drag = {"kind": "flag", "action": action}
        elif event.y < self.TOP and any(x1 <= event.x <= x2 for x1, x2, _ in self._flag_boxes):
            self.canvas.focus_set()                    # a disabled button or the name: nothing, not a jump
        elif self._on_head(event.x, event.y):
            self.canvas.focus_set()
            self._drag = {"kind": "head", "x0": event.x, "t0": self.playhead, "moved": False}
        else:
            super()._on_press(event)

    def _on_motion(self, event):
        d = self._drag
        if not d or d["kind"] not in ("flag", "head"):
            super()._on_motion(event)
        elif d["kind"] == "head" and (d["moved"] or abs(event.x - d["x0"]) >= 2):
            d["moved"] = True
            self._seek(self._head_time(d, event.x), False)

    def _head_time(self, d, x: float) -> float:
        return min(max(d["t0"] + (x - d["x0"]) / self.vp.px_per_s, 0.0), self.vp.duration)

    def _on_double(self, event):
        # A quick second click lands on the line the first one put there: a block under it is meant, not the line.
        if (event.y >= self.TOP and self._hit(event.x, event.y).kind != "empty") or self._flag_action(event.x, event.y):
            (super()._on_press if event.y >= self.TOP else self._on_press)(event)
        else:
            super()._on_double(event)

    # ---- view -> owner -----------------------------------------------------------------------------
    def _item_selected(self, index: int):
        self._cb_select(*self.items[index].key)

    def _item_edited(self, index: int, start: float, end: float, final: bool):
        if final:
            self._pending = None                  # older than this edit; the owner sends fresh rows now
        self._cb_change(*self.items[index].key, start, end, final)

    def _add_in(self, track: int, seconds: float):
        if track in self._add_tracks and self.vp.duration > 0.01:
            self._cb_add(track, seconds, None)

    def _on_release(self, event):
        d = self._drag
        if d and d["kind"] in ("flag", "head"):
            self._drag = None
            if d["kind"] == "flag":
                if self._flag_action(event.x, event.y) == d["action"]:
                    self._do(d["action"])
            elif d["moved"]:
                self._seek(self._head_time(d, event.x), True)
            else:                                      # just a click: the block under the line, if any
                hit = self._hit(event.x, event.y)
                if event.y >= self.TOP and hit.kind != "empty":
                    self._item_selected(hit.index)
            self._on_hover(event)
        else:
            super()._on_release(event)
        if self._pending:
            self.set_rows(*self._pending)

    # ---- keys ----------------------------------------------------------------------------------------
    def _typing(self) -> bool:
        try:
            return isinstance(self.focus_get(), (tk.Entry, tk.Text))
        except (KeyError, tk.TclError):
            return False

    def _key_mark(self, is_start: bool):
        if self._typing() or self._drag:
            return None
        if self.draft and self.playhead is not None:
            if is_start:
                self.draft = (self.draft[0], self.playhead)
            else:
                self._finish_draft()
            self.redraw()
            return "break"
        if self.selected_key is None:
            return None
        self._cb_mark(*self.selected_key, is_start)
        return "break"

    def _key_cancel(self, event):
        if self._typing() or self._drag or not self.draft:
            return None
        self._do("cancel")
        return "break"

    def _key_delete(self, event):
        if self._typing() or self._drag or self.selected_key is None:
            return None
        self._cb_delete(*self.selected_key)
        return "break"


class TimelineBar(ctk.CTkFrame):
    """The line under a RangeTimeline: Fit / Full on the right."""

    def __init__(self, parent, timeline: TimelineView):
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        for col, (text, width, cmd) in enumerate((("Fit", 44, timeline.fit_item), ("Full", 48, timeline.zoom_full)), 1):
            ctk.CTkButton(self, text=text, width=width, height=24, fg_color="transparent", border_width=1,
                          text_color=("gray10", "gray90"), command=cmd).grid(row=0, column=col, padx=(6, 0), sticky="n")
