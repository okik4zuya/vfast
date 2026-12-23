"""The editor's timeline: Remove, Speed-up, Overlay and Voice on source time. Draws the model and writes every finished
gesture back to it; blocks are addressed as (track, id).

Click on a block = select it and go to that moment; on an empty track = go there, nothing selected; on the ruler = go
there, the selection stays. Double-click on an empty track = `on_add(track, seconds)`. A cue's length follows from its
speech, so it can only be moved.
"""
import tkinter as tk
from typing import Callable, Optional

from core import editspec as es
from core import timeline_geom as tg
from core import voiceover as vo
from editor import theme
from editor.model import TRACKS, EditModel
from widgets.timeline_view import FONT, LABEL_FONT, TimelineView

NAMES = {"remove": "Remove", "fast": "Speed-up", "overlay": "Overlay", "voice": "Voice"}


def length_text(seconds: float) -> str:
    return f"{seconds:.1f} s" if seconds < 60 else tg.fmt_tick(seconds, 1)


def block_label(model: EditModel, track: str, row: dict, span) -> str:
    """"what · more": only the first part is drawn when there is little room."""
    if track == "remove":
        return f"Remove · {length_text(span[1] - span[0])}"
    if track == "fast":
        return f"{es.factor_of(model.spec):g}x · {length_text(span[1] - span[0])}"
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
        super().__init__(parent, model.total, on_select=self._picked, on_seek=on_seek, on_edit=self._edited,
                         on_add_track=lambda k, t: self._add(TRACKS[k], t), click="point")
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
        bad = {(w.track, w.id) for w in m.warnings}
        for k, track in enumerate(TRACKS):
            for row in sorted(m.rows(track), key=lambda r: (len(r["id"]), r["id"])):      # a stable order: cues are kept by time
                span = self._voice_span(row) if track == "voice" else m.span(track, row["id"])
                if span is None:
                    continue
                label = ("! " if (track, row["id"]) in bad else "") + block_label(m, track, row, span)
                items.append(tg.Item(*span, label, track + ("+warn" if (track, row["id"]) in bad else ""), True,
                                     track != "voice", (track, row["id"]), k))
        self.set_items(items, self._index(m.selected, items), open_end=m.total)

    def _voice_span(self, cue: dict):
        m = self.model
        seconds, _ = es.cue_seconds(cue, m.spec["voice"], m.home, vo.DEFAULT_RATE)
        return es.cue_block(cue, seconds, m.tmap)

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
            if track == "remove":                       # a gap, two arrows, a frame, a microphone: drawn, no icon font needed
                g.create_rectangle(4, y - 4, 7, y + 4, **icon)
                g.create_rectangle(12, y - 4, 15, y + 4, **icon)
            elif track == "fast":
                g.create_polygon(4, y - 5, 9, y, 4, y + 5, **icon)
                g.create_polygon(10, y - 5, 15, y, 10, y + 5, **icon)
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
        if x2 - x1 < 3:
            x1, x2 = (x1 + x2) / 2 - 1.5, (x1 + x2) / 2 + 1.5
        tag, chosen = f"item{i}", i == self.selected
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
        if final:
            self._waiting = False
            self.model.set_span(*self.items[index].key, start, end)
            self.refresh()                    # also when the model refused or nothing changed

    def _on_press(self, event):
        lane = self.track_at(event.y) is not None
        if lane and self._hit(event.x, event.y).kind == "empty":
            self.model.select(None)
        super()._on_press(event)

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
