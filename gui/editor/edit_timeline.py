"""The editor's timeline: Video, Overlay and Voice on FINAL time. Draws the model and writes every finished gesture back to it;
blocks are addressed as (track, id).

Click on a block = select it and go to that moment; on an empty track = go there, nothing selected; on the ruler = go
there, the selection stays. Double-click on an empty track = `on_add(track, seconds)`. A cue's length follows from its
speech, so it can only be moved. Clips stand one after another without gaps: dragging an edge trims (or brings back), and
the others close up when the mouse is released; dragging the body puts the clip, or all selected ones, at the marked place.
Shift+click selects several clips. While something is dragged at the left or right end, the view moves on.
Overlays stand in their stacking order: what is in front stands higher.
"""
from dataclasses import replace
import os
import time
import tkinter as tk
from types import SimpleNamespace
from typing import Callable, Optional

from core import timeline_geom as tg
from core.clipspec import MAIN
from editor import theme
from editor.geometry import cuts, stack_rows
from editor.model import TRACKS, EditModel
from editor.waves import RATE
from widgets.timeline_view import FONT, LABEL_FONT, TimelineView

NAMES = {"clips": "Video", "overlay": "Overlay", "voice": "Voice"}


def length_text(seconds: float) -> str:
    return f"{seconds:.1f} s" if seconds < 60 else tg.fmt_tick(seconds, 1)


def block_label(model: EditModel, track: str, row: dict, span) -> str:
    """"what · more": only the first part is drawn when there is little room."""
    if track == "clips":
        clip = model.seq[row["id"]].clip
        other = "" if clip.file == MAIN else os.path.splitext(os.path.basename(model.media[clip.file].path))[0].replace(" · ", " ")
        name = (other or model.name(track, row["id"])) + ("" if clip.speed == 1 else f"  {clip.speed:g}x") + ("  muted" if clip.mute else "")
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
    WAVE, CUT = "#1b806a", "#f09595"
    ZONE = 26                 # px at both ends in which a drag moves the view
    SCROLL_MS = 40
    GHOST_W = 150             # px: widest picture of the clips that are carried

    def __init__(self, parent, model: EditModel, on_seek: Callable[[float, bool], None],
                 on_add: Callable[[str, float], None]):
        self.model, self._add = model, on_add
        self._waiting = False                 # the model changed while a block was being dragged
        self._moves, self._still_job = 0, None
        self._trim = None                     # (edge, file time) while the edge of a clip is dragged
        self._cuts: list[float] = []
        self._hold = False                    # this press is on one of several selected clips
        self._at, self._scroll_job = None, None
        self.wave = lambda media: b""         # editor/waves.py: the sound of a file
        super().__init__(parent, model.total, on_select=self._picked, on_seek=on_seek, on_edit=self._edited,
                         on_add_track=self._add_there, click="point")
        self.canvas.configure(bg=theme.BG)
        self.set_tracks([NAMES[t] for t in TRACKS], 3)
        self._gutter.configure(bg=theme.BG)

    def destroy(self):
        if self._still_job is not None:
            self.after_cancel(self._still_job)
            self._still_job = None
        self._stop_scroll()
        super().destroy()

    # ---- model -> view -----------------------------------------------------------------------------------
    def refresh(self):
        if self._drag and self._drag["kind"] in ("body", "left", "right", "clips"):
            self._waiting = True              # e.g. the field left by this very press reports its change
            return
        self._waiting = False
        m, items = self.model, []
        if abs(self.vp.duration - max(m.total, 0.001)) > 1e-6:
            self.vp = self.vp.with_duration(m.total)
        bad = {(w.track, w.id) for w in m.warnings}
        for k, track in enumerate(TRACKS):
            rows = m.rows(track)
            for row in sorted(rows, key=lambda r: (len(r["id"]), r["id"])) if track == "voice" else rows:
                key = (track, row["id"])
                for start, end in m.spans(*key):
                    if track == "voice":                 # what stands at the very end, or speaks beyond it, stays in reach
                        start = min(start, max(m.total - 0.3, 0.0))
                        end = min(end, max(m.total, start + 0.3))
                    label = ("! " if key in bad else "") + block_label(m, track, row, (start, end))
                    items.append(tg.Item(start, end, label, track + ("+warn" if key in bad else ""), True, track != "voice", key, k))
        self._cuts = cuts(m.seq)
        self.set_items(items, self._index(m.selected, items), open_end=m.total)

    def _rows(self) -> tuple[list[int], list[int]]:
        rows, first = super()._rows()
        k = TRACKS.index("overlay")
        spans: dict = {}
        for it in self.items:                       # in stacking order; one with a gap has several blocks
            if it.track == k:
                spans.setdefault(it.key, []).append((it.start, it.end))
        if len(first) <= k + 1 or not spans:
            return rows, first
        row = dict(zip(spans, stack_rows(list(spans.values()), self.max_lanes)))
        more = max(row.values()) + 1 - (first[k + 1] - first[k])
        rows = [first[k] + row[it.key] if it.track == k else r + (more if it.track > k else 0) for it, r in zip(self.items, rows)]
        return rows, [*first[:k + 1], *(f + more for f in first[k + 1:])]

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
    def wave_ready(self):
        """The sound of one more file is known."""
        if self._drag is None:
            self.redraw()
        else:
            self._waiting = True

    def redraw(self):
        super().redraw()
        c, top = self.canvas, self._lane_y0()
        for item in c.find_enclosed(self.vp.width - 60, self.TOP - 2, self.vp.width + 200, self.TOP + self.RULER_H):
            if c.type(item) == "text" and c.bbox(item)[2] > self.vp.width:
                c.delete(item)                      # a time cut in half at the right edge says nothing
        for t in self._cuts:                        # here something was taken out: a thin line between the two clips
            if self.vp.visible(t, t):
                x = self.vp.x_of(t)
                c.create_line(x, top, x, top + self.LANE_H + 1, fill=self.CUT, width=2, tags="cut")
        c.tag_raise("playhead")

    def _draw_wave(self, i: int, x1: float, x2: float, top: float, bottom: float, tag: str):
        """The sound that will be heard, in the time of the file (also of what an edge being dragged brings back)."""
        m, it = self.model, self.items[i]
        if it.key[1] not in m.seq:
            return
        clip = m.seq[it.key[1]].clip
        data = self.wave(m.media.get(clip.file))
        a, b = max(x1 + 1, 0.0), min(x2 - 1, float(self.vp.width))
        if not data or b - a < 6 or clip.mute or (clip.speed != 1 and m.spec["fast_audio"] == "mute"):
            return
        start = clip.start
        if self._trim is not None and self._drag and self._drag["index"] == i and self._trim[0] == "in":
            start = self._trim[1]
        per_px = clip.speed / self.vp.px_per_s * RATE
        first, middle, high = (start + (a - self.vp.x_of(it.start)) * clip.speed / self.vp.px_per_s) * RATE, (top + bottom) / 2, (bottom - top) / 2 - 1
        upper, lower = [], []
        for n in range(int((b - a) // 2) + 1):
            k = max(int(first + 2 * n * per_px), 0)
            y = max(data[k:max(int(first + 2 * (n + 1) * per_px), k + 1)], default=0) / 255 * high
            upper += (a + 2 * n, middle - y)
            lower += (middle + y, a + 2 * n)
        if len(upper) >= 4:
            self.canvas.create_polygon(*upper, *reversed(lower), fill=self.WAVE, outline=self.WAVE, tags=("wave", tag))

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
        if track == "clips" and len(self.model.selected_clips) > 1:
            chosen = it.key[1] in self.model.selected_clips
        c.create_rectangle(x1, top, x2, bottom, fill=fill, outline="#ffffff" if chosen else fill, width=2 if chosen else 1,
                           tags=("item", tag))
        if track == "clips":
            self._draw_wave(i, x1, x2, top + 1, bottom - 1, tag)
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
        if not self._hold:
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

    # ---- clips: edges, in the time of their file ----------------------------------------------------------------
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
        if d and d["kind"] == "clips":
            self._carry(event)
        elif d and d["kind"] in ("left", "right") and self.items[d["index"]].key[0] == "clips":
            self._trim_to(event)
        else:
            super()._on_motion(event)
        self._scroll_at(event)

    def _trim_to(self, event):
        d = self._drag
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
        self._trim, self._hold = None, False
        hit = tg.Hit("empty") if self._in_minimap(event.y) else self._hit(event.x, event.y)
        key = self.items[hit.index].key if hit.kind != "empty" else None
        if key is None and self.track_at(event.y) is not None:
            self.model.select(None)
        clip = key is not None and key[0] == "clips"
        if clip and event.state & 1:                     # Shift: the playhead stays where it is
            self.canvas.focus_set()
            self._drag = None
            self.model.toggle_clip(key[1])
            return
        # one of several: they are all carried; without a drag it is a click on this one (_on_release)
        self._hold = clip and hit.kind == "body" and len(self.model.selected_clips) > 1 and key[1] in self.model.selected_clips
        super()._on_press(event)
        d = self._drag
        if d and d["kind"] == "body" and clip:
            d.update(kind="clips", ids=self.model.selected_clips, to=None)
        elif d and d["kind"] == "seek":
            d["x0"] = event.x

    # ---- clips: another order ------------------------------------------------------------------------------------
    def _place_at(self, x: float, ids: list[str]) -> Optional[int]:
        """The clip before which `ids` would go when they are let go at x; None = they stay where they are."""
        rows = [p.clip.id for p in self.model.seq.items]
        t = self.vp.t_of(x)
        k = next((k for k in range(len(rows)) if t < sum(self.model.seq.seconds(self.model.seq.items[k])) / 2), len(rows))
        new = [i for i in rows[:k] if i not in ids] + [i for i in rows if i in ids] + [i for i in rows[k:] if i not in ids]
        return k if new != rows else None

    def _carry(self, event):
        """The clips stay where they are until the mouse is released; what moves is a small picture of them and the mark."""
        d, c, seq = self._drag, self.canvas, self.model.seq
        if abs(event.x - d["x0"]) < 5 and not d["moved"]:
            return
        if not all(i in seq for i in d["ids"]):          # undone with the keys meanwhile
            return
        if not d["moved"]:
            d["moved"] = True
            c.configure(cursor="fleur")
        d["to"] = self._place_at(event.x, d["ids"])
        c.delete("carry")
        top, low = self._lane_y0() + 3, self._lane_y0() + self.LANE_H - 3
        for i in d["ids"]:                               # paler where they are
            a, b = (min(max(self.vp.x_of(t), 0), self.vp.width) for t in seq.seconds(seq[i]))
            if b > a:
                c.create_rectangle(a, top, b, low, fill=theme.BG, stipple="gray50", outline="", tags="carry")
        whole = [self.vp.x_of(t) for t in seq.seconds(seq[self.items[d["index"]].key[1]])]
        w = min(max(whole[1] - whole[0], 24), self.GHOST_W)
        x = event.x - min(max(event.x - whole[0], 0), w) if whole[1] - whole[0] <= self.GHOST_W else event.x - w / 2
        fill, ink = theme.TRACK["clips"]
        text = f"{len(d['ids'])} clips" if len(d["ids"]) > 1 else self.items[d["index"]].label.split(" · ")[0].removeprefix("! ")
        c.create_rectangle(x, top + 5, x + w, low + 5, fill=fill, outline=ink, tags="carry")
        if w >= 6 * len(text) + 10:
            c.create_text(x + 6, (top + low) / 2 + 5, text=text, anchor="w", fill=ink, font=LABEL_FONT, tags="carry")
        if d["to"] is not None:
            at = self.vp.x_of(seq.seconds(seq.items[d["to"]])[0] if d["to"] < len(seq.items) else seq.length)
            c.create_line(at, top - 3, at, low + 3, fill="#ffffff", width=3, tags="carry")
            for y, tip in ((top - 5, 1), (low + 5, -1)):
                c.create_polygon(at - 5, y, at + 5, y, at, y + 5 * tip, fill="#ffffff", tags="carry")

    # ---- the view moves on while something is dragged at its end ----------------------------------------------------
    def _scroll_at(self, event):
        d = self._drag
        self._at = (event.x, event.y, event.state)
        if d and self._scroll_job is None and self._pull():
            self._scroll_job = self.after(self.SCROLL_MS, self._scroll_on)

    def _pull(self) -> float:
        """px per step, by how far the mouse is in the zone or beyond it; 0 = nowhere near."""
        d = self._drag
        if not d or not self._at or d["kind"] not in ("clips", "body", "left", "right", "seek"):
            return 0.0
        x, zone, width = self._at[0], self.ZONE, self.vp.width
        if not (abs(x - d["x0"]) > 3 if d["kind"] == "seek" else d["moved"]):
            return 0.0
        deep = (x - zone) / zone if x < zone else (x - width + zone) / zone if x > width - zone else 0.0
        return 30 * min(max(deep, -2.5), 2.5)

    def _scroll_on(self):
        self._scroll_job, before = None, self.vp
        self.vp = before.pan_px(-self._pull())
        moved = (self.vp.t0 - before.t0) * before.px_per_s
        if abs(moved) < 1e-6:                            # the end of the video, or the mouse is back inside
            return
        self._manual_view_at = time.monotonic()
        self._drag["x0"] -= moved                        # what was grabbed went along with the view
        self.redraw()
        x, y, state = self._at
        self._on_motion(SimpleNamespace(x=x, y=y, state=state))

    def _stop_scroll(self):
        if self._scroll_job is not None:
            self.after_cancel(self._scroll_job)
            self._scroll_job = None

    @property
    def dragging(self) -> bool:
        """A block is being moved or trimmed: until it is let go the keys must not change the edit under it (Esc ends it)."""
        d = self._drag
        return bool(d and d["kind"] in ("clips", "body", "left", "right") and d["moved"])

    @property
    def holding(self) -> bool:
        """The mouse button is down on something here, also when nothing moves yet."""
        return self._drag is not None

    # ---- the end of a drag ----------------------------------------------------------------------------------------------
    def cancel_drag(self) -> bool:
        """Esc: everything stays as it was. False = nothing was being dragged."""
        if not self.dragging:
            return False
        self._drag = self._trim = None
        self._stop_scroll()
        self.canvas.configure(cursor="")
        self.refresh()
        return True

    def _on_release(self, event):
        self._stop_scroll()
        d = self._drag
        if d and d["kind"] == "clips":
            self._drag, key = None, self.items[d["index"]].key
            self.canvas.delete("carry")
            self._on_hover(event)
            if d["moved"]:
                self._waiting = False
                if d["to"] is None or not self.model.move_clips(d["ids"], d["to"]):
                    self.refresh()
            else:
                self._hold = False
                self.model.select(*key)
                self._seek(self.vp.t_of(event.x), True)
        else:
            super()._on_release(event)
        if self._waiting:
            self.refresh()

    def _end_drag(self):
        self._stop_scroll()
        super()._end_drag()
        if self._waiting:
            self.refresh()


def focus_is_text(widget: tk.Misc) -> bool:
    try:
        return isinstance(widget.focus_get(), (tk.Entry, tk.Text))
    except (KeyError, tk.TclError):
        return False
