"""The editor's timeline: Video, Overlay and Voice on FINAL time. Draws the model and writes every finished gesture back to it;
blocks are addressed as (track, id).

Click on a block = select it and go to that moment; on an empty track = go there, nothing selected; on the ruler = go
there, the selection stays. Double-click on an empty track = `on_add(track, seconds)`. A cue's length follows from its
speech, so it can only be moved. Clips stand one after another without gaps: dragging an edge trims (or brings back), and
the others close up when the mouse is released.
"""
from dataclasses import replace
import tkinter as tk
from typing import Callable, Optional

from core import timeline_geom as tg
from editor import theme
from editor.model import TRACKS, EditModel
from widgets.timeline_view import FONT, LABEL_FONT, TimelineView

NAMES = {"clips": "Video", "overlay": "Overlay", "voice": "Voice"}


def length_text(seconds: float) -> str:
    return f"{seconds:.1f} s" if seconds < 60 else tg.fmt_tick(seconds, 1)


def block_label(model: EditModel, track: str, row: dict, span) -> str:
    """"what · more": only the first part is drawn when there is little room."""
    if track == "clips":
        clip = model.seq[row["id"]].clip
        name = model.name(track, row["id"]) + ("" if clip.speed == 1 else f"  {clip.speed:g}x")
        return f"{name} · {length_text(span[1] - span[0])}"
    if track == "voice":
        words = " ".join(str(row.get("text") or "").split())
        name = model.name(track, row["id"])
        return f"{name} · {words}" if words else name
    if row["type"] == "text":
        return " ".join(str(row.get("text") or "").split()).replace(" · ", " ") or "Text"
    return {"blur": "Blur", "image": "Image"}[row["type"]]


class EditTimeline(TimelineView):
    BG_H = 0
    LANE_H = 30
    GUTTER_W = 78
    TRACK_FILL, HEAD_FILL, MARK_FILL = "#1f2023", "#ed93b1", "#ffffff"
    STILL_MS = 450            # no new position for this long = not playing

    def __init__(self, parent, model: EditModel, on_seek: Callable[[float, bool], None],
                 on_add: Callable[[str, float], None]):
        self.model, self._add = model, on_add
        self._waiting = False                 # the model changed while a block was being dragged
        self._moves, self._still_job = 0, None
        self._trim = None                     # (edge, file time) while the edge of a clip is dragged
        super().__init__(parent, model.total, on_select=self._picked, on_seek=on_seek, on_edit=self._edited,
                         on_add_track=self._add_there, click="point")
        self.canvas.configure(bg=theme.BG)
        self.set_tracks([NAMES[t] for t in TRACKS], 3)
        self._gutter.configure(bg=theme.BG)

    def destroy(self):
        if self._still_job is not None:
            self.after_cancel(self._still_job)
            self._still_job = None
        super().destroy()

    # ---- model -> view -----------------------------------------------------------------------------------
    def refresh(self):
        if self._drag and self._drag["kind"] in ("body", "left", "right"):
            self._waiting = True              # e.g. the field left by this very press reports its change
            return
        self._waiting = False
        m, items = self.model, []
        if abs(self.vp.duration - max(m.total, 0.001)) > 1e-6:
            self.vp = self.vp.with_duration(m.total)
        bad = {(w.track, w.id) for w in m.warnings}
        for k, track in enumerate(TRACKS):
            rows = m.rows(track)
            for row in rows if track == "clips" else sorted(rows, key=lambda r: (len(r["id"]), r["id"])):      # a stable order
                key = (track, row["id"])
                for start, end in m.spans(*key):
                    if track == "voice":                 # what stands at the very end, or speaks beyond it, stays in reach
                        start = min(start, max(m.total - 0.3, 0.0))
                        end = min(end, max(m.total, start + 0.3))
                    label = ("! " if key in bad else "") + block_label(m, track, row, (start, end))
                    items.append(tg.Item(start, end, label, track + ("+warn" if key in bad else ""), True, track != "voice", key, k))
        self.set_items(items, self._index(m.selected, items), open_end=m.total)

    def _add_there(self, track: int, t: float):
        if TRACKS[track] != "clips":
            self._add(TRACKS[track], t)

    @staticmethod
    def _index(key, items) -> Optional[int]:
        return next((n for n, it in enumerate(items) if it.key == key), None)

    def show_selection(self, reveal: bool = True):
        self.select(self._index(self.model.selected, self.items), reveal)

    # ---- playing? ----------------------------------------------------------------------------------------
    @property
    def playing(self) -> bool:
        """The player does not tell: two small steps shortly after each other mean it."""
        return self._moves >= 2

    def set_playhead(self, t: Optional[float], follow: bool = True):
        if t is not None and self.playhead is not None and 1e-3 < abs(t - self.playhead) < 5.0 and self._drag is None:
            self._moves += 1
            if self._still_job is not None:
                self.after_cancel(self._still_job)
            self._still_job = self.after(self.STILL_MS, self._stands_still)
        super().set_playhead(t, follow)

    def _stands_still(self):
        self._still_job, self._moves = None, 0

    # ---- drawing --------------------------------------------------------------------------------------------
    def _draw_gutter(self, height: int):
        g = self._gutter
        if g is None:
            return
        g.delete("all")
        g.configure(height=height)
        for k, track in enumerate(TRACKS):
            y = self._lane_y0() + self._first_row[k] * self.LANE_H + self.LANE_H / 2
            fill, ink = theme.TRACK[track]
            icon = {"tags": "icon", "fill": ink, "outline": ""}
            if track == "clips":                        # two pieces of film, a frame, a microphone: drawn, no icon font needed
                g.create_rectangle(4, y - 4, 8, y + 4, **icon)
                g.create_rectangle(10, y - 4, 15, y + 4, **icon)
            elif track == "overlay":
                g.create_rectangle(4, y - 4, 14, y + 4, outline=ink, tags="icon")
            else:
                g.create_oval(7, y - 6, 12, y + 2, **icon)
                g.create_line(4, y - 1, 5, y + 3, 9.5, y + 5, 14, y + 3, 15, y - 1, fill=ink, smooth=True, tags="icon")
            g.create_text(21, y, text=NAMES[track], anchor="w", fill=theme.MUTED, font=FONT)

    def _draw_item(self, i: int):
        it, vp, c = self.items[i], self.vp, self.canvas
        if not vp.visible(it.start, it.end):
            return
        track, warn = it.key[0], it.style.endswith("+warn")
        fill, ink = theme.TRACK[track]
        top = self._lane_y0() + self.lanes[i] * self.LANE_H + 3
        bottom, x1, x2 = top + self.LANE_H - 6, vp.x_of(it.start), vp.x_of(it.end)
        if track == "clips" and x2 - x1 > 5:
            x1, x2 = x1 + 1, x2 - 1                     # a border stays visible
        if x2 - x1 < 3:
            x1, x2 = (x1 + x2) / 2 - 1.5, (x1 + x2) / 2 + 1.5
        tag, chosen = f"item{i}", self.selected is not None and it.key == self.items[self.selected].key
        c.create_rectangle(x1, top, x2, bottom, fill=fill, outline="#ffffff" if chosen else fill, width=2 if chosen else 1,
                           tags=("item", tag))
        if warn:
            d = 3 if chosen and x2 - x1 > 10 else 0
            c.create_rectangle(x1 + d, top + d, x2 - d, bottom - d, outline=theme.WARN_TEXT, dash=(4, 3), tags=("warn", tag))
        left, right = max(x1, tg.PAD), min(x2, vp.width - tg.PAD)
        room, first = int((right - left - 10) / 6), it.label.split(" · ")[0]
        text = it.label if len(it.label) <= room else first if len(first) <= room else ""
        if not text and room >= 4:
            text = first.replace("Cue ", "") if track == "voice" else first[:room - 1] + "…"
        elif not text and warn and room >= 1:
            text = "!"
        if text:
            c.create_text(left + 6, (top + bottom) / 2, text=text, anchor="w", fill=ink, font=LABEL_FONT, tags=("label", tag))

    # ---- view -> model -----------------------------------------------------------------------------------------
    def _picked(self, index: int):
        self.model.select(*self.items[index].key)

    def _edited(self, index: int, start: float, end: float, final: bool):
        if not final:
            return
        self._waiting, m = False, self.model
        key, trim, self._trim = self.items[index].key, self._trim, None
        if trim is not None:
            if m.trim(key[1], *trim):
                a, b = m.span(*key)
                self.on_seek(a if trim[0] == "in" else b - m.frame, True)         # the edge as it is now
        elif key[0] == "overlay":
            mine = [n for n, it in enumerate(self.items) if it.key == key]
            whole, was = m.span(*key), m.spans(*key)[mine.index(index)]
            # an overlay with a gap: its outer edges, or all of it, can be moved; the gap is filled
            if abs((end - start) - (was[1] - was[0])) < 1e-6:
                m.set_span(*key, whole[0] + start - was[0], whole[1] + start - was[0])
            else:
                m.set_span(*key, start if index == mine[0] else whole[0], end if index == mine[-1] else whole[1])
        else:
            m.set_span(*key, start)
        self.refresh()                        # also when the model refused or nothing changed

    # ---- clips: edges only, in the time of their file -----------------------------------------------------------
    def _hit(self, x, y) -> tg.Hit:
        """Where two clips meet, the edge on the mouse's side is meant; at the selected clip, its own edge."""
        hit = super()._hit(x, y)
        if hit.kind != "left" or self.items[hit.index].key[0] != "clips" or hit.index == 0:
            return hit
        before, border = hit.index - 1, self.vp.x_of(self.items[hit.index].start)
        wide = border - self.vp.x_of(self.items[before].start) >= 3 * self.EDGE_PX
        mine = self.selected if self.selected in (before, hit.index) else before if x < border else hit.index
        return tg.Hit("right", before) if mine == before and wide else hit

    def _on_motion(self, event):
        d = self._drag
        if not d or d["kind"] not in ("left", "right") or self.items[d["index"]].key[0] != "clips":
            super()._on_motion(event)
            return
        if abs(event.x - d["x0"]) < 2 and not d["moved"]:
            return
        d["moved"], i, m = True, d["index"], self.model
        clip_id, edge = self.items[i].key[1], "in" if d["kind"] == "left" else "out"
        placed = m.seq[clip_id]
        c, (a, b), speed = placed.clip, m.seq.seconds(placed), placed.clip.speed
        at = (c.start if edge == "in" else c.end) + (event.x - d["x0"]) / self.vp.px_per_s * speed
        new_in, new_out = m.trimmed(clip_id, edge, self._snap_file(c, a, at, d["playhead"]))
        self._trim = (edge, new_in if edge == "in" else new_out)
        start, end = (b - (new_out - new_in) / speed, b) if edge == "in" else (a, a + (new_out - new_in) / speed)
        d["new"] = (start, end)
        self.items[i] = replace(self.items[i], start=start, end=end, label=length_text(end - start))
        self._redraw_item(i)
        shown = start if edge == "in" else end - m.frame
        if a <= shown < b:                               # what is brought back can be seen when the mouse is released
            self.on_seek(shown, False)

    def _snap_file(self, c, a: float, t: float, playhead) -> float:
        """The playhead, and where another clip of the same file begins or ends (there nothing is missing or twice)."""
        near = [x for p in self.model.seq.items if p.clip.file == c.file and p.clip.id != c.id for x in (p.clip.start, p.clip.end)]
        if playhead is not None and a <= playhead <= a + (c.end - c.start) / c.speed:
            near.append(c.start + (playhead - a) * c.speed)
        return tg.snap(t, None, near, self.SNAP_PX / self.vp.px_per_s * c.speed)

    def _on_press(self, event):
        lane = self.track_at(event.y) is not None
        if lane and self._hit(event.x, event.y).kind == "empty":
            self.model.select(None)
        self._trim = None
        super()._on_press(event)
        d = self._drag
        if d and d["kind"] == "body" and self.items[d["index"]].key[0] == "clips":
            d["kind"] = "click"                          # clips cannot be put in another order yet

    def _on_release(self, event):
        super()._on_release(event)
        if self._waiting:
            self.refresh()

    def _end_drag(self):
        super()._end_drag()
        if self._waiting:
            self.refresh()


def focus_is_text(widget: tk.Misc) -> bool:
    try:
        return isinstance(widget.focus_get(), (tk.Entry, tk.Text))
    except (KeyError, tk.TclError):
        return False
