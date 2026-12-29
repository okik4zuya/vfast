"""The editor's timeline: Video, Overlay, Voice and (when there is some) Music on FINAL time. Draws the model and writes every finished gesture back to it;
blocks are addressed as (track, id).

Click on a block = select it and go to that moment; on an empty track = go there, nothing selected; on the ruler = go
there, the selection stays (dragging there moves the playhead). Dragging from an empty place of a track pulls a box: every block it
touches is selected, whole, on all tracks it covers; with Shift from anywhere, and besides what is selected. Double-click on an empty track = `on_add(track, seconds)`. A cue's length follows from its
speech, so it can only be moved. Clips stand one after another without gaps: dragging an edge trims (or brings back), and
the others close up when the mouse is released; dragging the body puts the clip, or all selected ones, at the marked place.
Shift+click selects one more block of any track. While something is dragged at the left or right end, the view moves on.
Overlays stand in their stacking order: what is in front stands higher.
Songs are handled like clips, but the picture stays where it is while one is trimmed. The track's name "Music" is a button.
A song can be dragged to any moment: silence comes in front of it, shown with its length; a double-click on it closes it. Near
another song, the playhead or the border of a clip it is drawn there. Let go on another song it changes the order, as clips do.
Music that is longer than the video is shown to its end: paler behind the line "End of video". It can be edited there, but the
playhead, cues and overlays stay in the video.
"""
from dataclasses import replace
import os
import time
import tkinter as tk
from types import SimpleNamespace
from typing import Callable, Optional

from core import music as mu
from core import timeline_geom as tg
from core.clipspec import MAIN, fast_sound
from editor import theme
from core.style import NONE, STYLES
from editor.geometry import cuts, stack_rows
from editor.model import ROWS, EditModel, Strip
from editor.waves import RATE
from widgets.timeline_view import FONT, LABEL_FONT, TimelineView

TALL, LOW = 180, 56        # px: the clips of an audio project, whose waveform is the main thing; by the height of the window
NAMES = {"clips": "Video", "overlay": "Overlay", "voice": "Voice", "music": "Music"}


def length_text(seconds: float) -> str:
    return f"{seconds:.1f} s" if seconds < 60 else tg.fmt_tick(seconds, 1)


def block_label(model: EditModel, track: str, row: dict, span) -> str:
    """"what · more": only the first part is drawn when there is little room."""
    if track == "clips":
        clip = model.seq[row["id"]].clip
        other = "" if clip.file == MAIN else os.path.splitext(os.path.basename(model.media[clip.file].path))[0].replace(" · ", " ")
        name = (other or model.name(track, row["id"])) + ("" if clip.speed == 1 else f"  {clip.speed:g}x") + (
            f"  {STYLES[clip.style].label}" if clip.style not in ("", NONE) else "  No style" if clip.style else "") + ("  muted" if clip.mute else "")
        return f"{name} · {length_text(span[1] - span[0])}"
    if track == "music":
        return f"{model.name(track, row['id']).replace(' · ', ' ')} · {length_text(row['out'] - row['in'])}"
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
    SONG_WAVE, CROSS, AGAIN = "#378add", "#85b7eb", "#12304f"      # AGAIN: a song that is played once more
    PALE_WAVE, SILENCE = "#23507c", "#4a4d53"
    END = "#d6d6d6"           # the line at the end of the video
    ZONE = 26                 # px at both ends in which a drag moves the view
    SCROLL_MS = 40
    GHOST_W = 150             # px: widest picture of the clips that are carried

    def __init__(self, parent, model: EditModel, on_seek: Callable[[float, bool], None],
                 on_add: Callable[[str, float], None]):
        self.model, self._add = model, on_add
        if model.audio:
            self.LANE_H, self.WAVE = 96, "#2ea98a"
        self._waiting = False                 # the model changed while a block was being dragged
        self._moves, self._still_job = 0, None
        self._trim = None                     # (edge, file time) while the edge of a clip is dragged
        self._cuts: list[float] = []
        self._hold = False                    # this press is on one of several selected clips
        self._at, self._scroll_job = None, None
        self.wave = lambda media: b""         # editor/waves.py: the sound of a file
        self.making = lambda media: None      # percent of it that is done while it is being made, else None
        self.on_name = lambda track: None     # a click on the name of the Music track
        self.on_playhead = lambda t: None     # it was drawn at another moment
        self.on_tail = lambda there: None     # music behind the end of the video: there is some now, or no more
        self._tail = False
        self._tracks: tuple[str, ...] = model.tracks
        self._strips: dict[int, Strip] = {}   # item -> its clip or song
        super().__init__(parent, model.reach, on_select=self._picked, on_seek=on_seek, on_edit=self._edited,
                         on_add_track=self._add_there, click="point")
        self.canvas.configure(bg=theme.BG)
        self.set_tracks([self.track_name(t) for t in self._tracks], 3)
        self._gutter.configure(bg=theme.BG)
        self._gutter.bind("<Button-1>", self._on_gutter)
        self._gutter.bind("<Motion>", lambda e: self._gutter.configure(cursor="hand2" if self._name_at(e.y) else ""))

    def destroy(self):
        if self._still_job is not None:
            self.after_cancel(self._still_job)
            self._still_job = None
        self._stop_scroll()
        super().destroy()

    def track_name(self, track: str) -> str:
        return "Audio" if track == "clips" and self.model.audio else NAMES[track]

    def fit_height(self, window: float):
        """`window`: its height without scaling. Only an audio project uses it: the more room, the taller the waveform."""
        lane = round(min(max(LOW + (window - 520) * 0.35, LOW), TALL) / 4) * 4
        if self.model.audio and lane != self.LANE_H and self._drag is None:
            self.LANE_H = lane
            self._relayout()
            self.redraw()

    # ---- model -> view -----------------------------------------------------------------------------------
    def refresh(self):
        if self._drag and self._drag["kind"] in ("body", "left", "right", "clips"):
            self._waiting = True              # e.g. the field left by this very press reports its change
            return
        self._waiting = False
        m, items = self.model, []
        if abs(self.vp.duration - max(m.reach, 0.001)) > 1e-6:
            self.vp = self.vp.with_duration(m.reach)
        if (m.reach > m.total) != self._tail:
            self._tail = not self._tail
            self.on_tail(self._tail)
        bad = {(w.track, w.id) for w in m.warnings}
        self._strips = {}
        if m.tracks != self._tracks:                    # Music comes and goes
            self._tracks = m.tracks
            self.tracks = [self.track_name(t) for t in m.tracks]
        for k, track in enumerate(self._tracks):
            if track in ROWS:
                rows = {r["id"]: r for r in m.rows(track)}
                for s in m.strips(track):
                    key = (track, s.id)
                    warn = key in bad or track == "music" and s.file in m.song_state
                    label = ("! " if warn else "") + ("↻ " if s.again else "") + block_label(m, track, rows[s.id], (s.a, s.b))
                    self._strips[len(items)] = s
                    items.append(tg.Item(s.a, s.b, label, track + ("+warn" if warn else ""), not s.again, True, key, k))
                continue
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
        if "overlay" not in self._tracks:
            return rows, first
        k = self._tracks.index("overlay")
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

    @property
    def limit(self) -> float:
        return max(self.model.total, 0.001)

    def _seek(self, t: float, final: bool):
        super()._seek(min(t, self.limit), final)           # behind the video there is no picture

    def fit_video(self):
        """The video fills the view; a little of what lies behind it shows that there is more."""
        self.vp = self.vp._window(0.0, self.limit * 1.03)
        self.redraw()

    def _add_there(self, track: int, t: float):
        if self._tracks[track] == "music":
            self.model.close_silence(t)
        elif self._tracks[track] not in ROWS and t <= self.limit:
            self._add(self._tracks[track], t)

    def _name_at(self, y: float) -> str:
        """The track whose name can be clicked."""
        k = self.track_at(y)
        return "music" if k is not None and self._tracks[k] == "music" else ""

    def _on_gutter(self, event):
        if self._name_at(event.y):
            self.on_name("music")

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
        if t is not None:
            self.on_playhead(t)

    def _stands_still(self):
        self._still_job, self._moves = None, 0

    # ---- drawing --------------------------------------------------------------------------------------------
    def wave_ready(self):
        """The sound of one more file is known."""
        if self._drag is None:
            self.redraw()
        else:
            self._waiting = True

    def wave_progress(self):
        """Only the texts "Waveform 40%" anew."""
        if self._drag is None:
            self.canvas.delete("making")
            for i in self._strips:
                self._draw_making(i)

    def _draw_making(self, i: int):
        """On a block whose waveform is still being made: how far it is."""
        it, vp = self.items[i], self.vp
        if it.key[0] not in ROWS or not vp.visible(it.start, it.end):
            return
        file = self._strips[i].file
        done = self.making(self.model.song_file(file) if it.key[0] == "music" else self.model.media.get(file))
        if done is None:
            return
        left, right = max(vp.x_of(it.start), tg.PAD), min(vp.x_of(it.end), vp.width - tg.PAD)
        tag, audio = f"item{i}", self.model.audio       # there is room in the middle; else it stands behind the name
        y = self._lane_y0() + self.lanes[i] * self.LANE_H + self.LANE_H / 2
        item = self.canvas.create_text((left + right) / 2 if audio else right - 8, y + (8 if audio else 0), text=f"Waveform {done}%",
                                       anchor="center" if audio else "e", fill=theme.TRACK[it.key[0]][1], font=FONT, tags=("making", tag))
        box, name = self.canvas.bbox(item), [x for x in self.canvas.find_withtag(tag) if "label" in self.canvas.gettags(x)]
        start = self.canvas.bbox(name[0])[2] + 8 if name and not audio else left + 4
        if box[0] < start or box[2] > right:
            self.canvas.delete(item)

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
        if self._tail:
            self._draw_end()
        if "music" in self._tracks:
            self._draw_silences()
        c.tag_raise("playhead")

    def _draw_silences(self):
        c, vp = self.canvas, self.vp
        top = self._lane_y0() + self._first_row[self._tracks.index("music")] * self.LANE_H + 3
        for _, a, b in self.model.silences:
            x1, x2 = max(vp.x_of(a), tg.PAD) + 2, min(vp.x_of(b), vp.width - tg.PAD) - 2
            if x2 - x1 < 4:
                continue
            c.create_rectangle(x1, top, x2, top + self.LANE_H - 6, outline=self.SILENCE, dash=(3, 3), tags="silence")
            item = c.create_text((x1 + x2) / 2, top + self.LANE_H / 2 - 3, text=length_text(b - a), fill=theme.MUTED, font=FONT, tags="silence")
            box = c.bbox(item)
            if box[2] - box[0] > x2 - x1 - 4:
                c.delete(item)

    def _draw_end(self):
        """The line at the end of the video, how long the music goes on, and the empty tracks behind it darker."""
        c, vp, m, top, low = self.canvas, self.vp, self.model, self._lane_y0(), self._minimap_y0()
        mx = tg.minimap_x(m.total, vp.duration, vp.width)
        c.create_line(mx, low, mx, low + self.MINIMAP_H, fill=self.END, tags="end")
        x, right = max(vp.x_of(m.total), 0.0), vp.width - tg.PAD
        if m.total > vp.t1:
            return
        if x < right:
            c.tag_lower(c.create_rectangle(x, top, right, low - self.GAP, fill=theme.BG, width=0, tags="tail"), "item")
        if vp.visible(m.total, m.total):
            c.create_line(x, self.TOP + self.RULER_H - 7, x, low - self.GAP, fill=self.END, dash=(4, 3), tags="end")
        more = f"+{theme.clock(m.reach - m.total)}"
        for text in (f"End of video   {more}", more):
            item = c.create_text(x + 7, top + self.LANE_H / 2, text=text, anchor="w", fill=theme.MUTED, font=FONT, tags="end")
            if c.bbox(item)[2] <= right:
                break
            c.delete(item)

    def _draw_wave(self, i: int, x1: float, x2: float, top: float, bottom: float, tag: str, pale: str = ""):
        """The sound that will be heard, in the time of the file (also of what an edge being dragged brings back)."""
        m, it, s = self.model, self.items[i], self._strips.get(i)
        a, b = max(x1 + 1, 0.0), min(x2 - 1, float(self.vp.width))
        if s is None or b - a < 6:
            return
        if it.key[0] == "music":
            row = m.row(*it.key)
            if row is None:
                return
            data, gain, color = self.wave(m.song_file(s.file)), row["gain"], pale or self.SONG_WAVE
        else:
            if s.id not in m.seq:
                return
            clip = m.seq[s.id].clip
            if clip.mute or (clip.speed > 1 and fast_sound(m.spec, m.source) == "mute"):
                return
            data, gain, color = self.wave(m.media.get(clip.file)), clip.gain, self.WAVE
        if not data:
            return
        start = s.start
        if self._trim is not None and self._drag and self._drag["index"] == i and self._trim[0] == "in":
            start = self._trim[1]
        per_px = s.speed / self.vp.px_per_s * RATE
        first, middle, high = (start + (a - self.vp.x_of(it.start)) * s.speed / self.vp.px_per_s) * RATE, (top + bottom) / 2, (bottom - top) / 2 - 1
        upper, lower = [], []
        for n in range(int((b - a) // 2) + 1):
            k = max(int(first + 2 * n * per_px), 0)
            y = max(data[k:max(int(first + 2 * (n + 1) * per_px), k + 1)], default=0) / 255 * high
            loud = gain + (mu.level_at(m.envelope, self.vp.t_of(a + 2 * n)) if it.key[0] == "music" else 0.0)
            if loud:                                     # drawn on the same curve as the wave itself (editor/waves.level)
                y = min(y * 10 ** (loud / 20 * 0.6), high)
            upper += (a + 2 * n, middle - y)
            lower += (middle + y, a + 2 * n)
        if len(upper) >= 4:
            self.canvas.create_polygon(*upper, *reversed(lower), fill=color, outline=color, tags=("wave", tag))

    def _draw_gutter(self, height: int):
        g = self._gutter
        if g is None:
            return
        g.delete("all")
        g.configure(height=height)
        for k, track in enumerate(self._tracks):
            y = self._lane_y0() + self._first_row[k] * self.LANE_H + self.LANE_H / 2
            fill, ink = theme.TRACK[track]
            icon = {"tags": "icon", "fill": ink, "outline": ""}
            if track == "clips" and self.model.audio:   # a sound wave
                for x, h in ((4, 2), (7, 5), (10, 7), (13, 4), (16, 2)):
                    g.create_line(x, y - h, x, y + h + 1, fill=ink, width=2, tags="icon")
            elif track == "clips":                      # two pieces of film, a frame, a microphone: drawn, no icon font needed
                g.create_rectangle(4, y - 4, 8, y + 4, **icon)
                g.create_rectangle(10, y - 4, 15, y + 4, **icon)
            elif track == "overlay":
                g.create_rectangle(4, y - 4, 14, y + 4, outline=ink, tags="icon")
            elif track == "music":                      # two notes
                g.create_oval(3, y + 2, 8, y + 6, **icon)
                g.create_oval(10, y + 1, 15, y + 5, **icon)
                g.create_line(7, y + 4, 7, y - 5, 14, y - 6, 14, y + 3, fill=ink, width=2, tags="icon")
            else:
                g.create_oval(7, y - 6, 12, y + 2, **icon)
                g.create_line(4, y - 1, 5, y + 3, 9.5, y + 5, 14, y + 3, 15, y - 1, fill=ink, smooth=True, tags="icon")
            music = track == "music"                    # lighter and with "›": it can be clicked
            g.create_text(21, y, text=self.track_name(track) + ("  ›" if music else ""), anchor="w", fill=theme.TEXT if music else theme.MUTED, font=FONT)

    def _draw_item(self, i: int):
        it, vp, c = self.items[i], self.vp, self.canvas
        if not vp.visible(it.start, it.end):
            return
        track, warn = it.key[0], it.style.endswith("+warn")
        fill, ink = theme.TRACK[track]
        fill = self.AGAIN if track == "music" and not it.editable else fill
        top = self._lane_y0() + self.lanes[i] * self.LANE_H + 3
        bottom, x1, x2 = top + self.LANE_H - 6, vp.x_of(it.start), vp.x_of(it.end)
        if track in ROWS and x2 - x1 > 5:
            x1, x2 = x1 + 1, x2 - 1                     # a border stays visible
        if x2 - x1 < 3:
            x1, x2 = (x1 + x2) / 2 - 1.5, (x1 + x2) / 2 + 1.5
        strip = 16 if self.model.audio else 0           # its name stands above the waveform, not on it
        tag, chosen = f"item{i}", self.selected is not None and it.key == self.items[self.selected].key
        if track in ROWS and len(self.model.selected_on(track)) > 1:
            chosen = it.key[1] in self.model.selected_on(track)
        if self.model.bunch:
            chosen = it.key in self.model.bunch
        chosen = chosen and it.editable
        c.create_rectangle(x1, top, x2, bottom, fill=fill, outline="#ffffff" if chosen else fill, width=2 if chosen else 1,
                           tags=("item", tag))
        d, end = 1 if chosen else 0, max(vp.x_of(self.model.total), x1)
        if track == "music" and self.model.total < it.end and x2 - d > max(end, 0):          # behind the end of the video: not heard, paler
            c.create_rectangle(max(end, x1 + d, -5), top + d, min(x2 - d, vp.width + 5), bottom - d, fill=self.AGAIN, width=0, tags=("unheard", tag))
            self._draw_wave(i, x1, end, top + 1, bottom - 1, tag)
            self._draw_wave(i, end, x2, top + 1, bottom - 1, tag, self.PALE_WAVE)
        elif track in ROWS:
            self._draw_wave(i, x1, x2, top + 1 + strip, bottom - 1, tag)
        if i in self._strips and self._strips[i].crossed and x2 - x1 >= 4:       # it fades in while the one before it fades out
            c.create_line(x1, top - 2, x1, bottom + 2, fill=self.CROSS, width=2, tags=("cross", tag))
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
            c.create_text(left + 6, top + 10 if strip else (top + bottom) / 2, text=text, anchor="w", fill=ink, font=LABEL_FONT, tags=("label", tag))
        if i in self._strips:
            self._draw_making(i)

    # ---- view -> model -----------------------------------------------------------------------------------------
    def _picked(self, index: int):
        if not self._hold:
            self.model.select(*self.items[index].key)

    def _edited(self, index: int, start: float, end: float, final: bool):
        if not final:
            return
        self._waiting, m = False, self.model
        key, trim, self._trim = self.items[index].key, self._trim, None
        if trim is not None and key[0] == "music":
            m.trim_song(key[1], *trim)
        elif trim is not None:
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

    # ---- clips and songs: edges, in the time of their file ---------------------------------------------------------
    def _hit(self, x, y) -> tg.Hit:
        """Where two clips meet, the edge on the mouse's side is meant; at the selected clip, its own edge."""
        hit = super()._hit(x, y)
        if hit.kind != "left" or hit.index == 0 or self.items[hit.index].key[0] not in ROWS:
            return hit
        before, border = hit.index - 1, self.vp.x_of(self.items[hit.index].start)
        if self.items[before].track != self.items[hit.index].track or self.vp.x_of(self.items[before].end) < border - 1:
            return hit                                   # the first song, or one with silence before it
        wide = border - self.vp.x_of(self.items[before].start) >= 3 * self.EDGE_PX
        mine = self.selected if self.selected in (before, hit.index) else before if x < border else hit.index
        return tg.Hit("right", before) if mine == before and wide else hit

    def _on_motion(self, event):
        d = self._drag
        if d and d["kind"] == "box":
            self._pull_box(event)
        elif d and d["kind"] == "clips":
            self._carry(event)
        elif d and d["kind"] in ("left", "right") and self.items[d["index"]].key[0] in ROWS:
            self._trim_to(event)
        else:
            super()._on_motion(event)
        self._scroll_at(event)

    def _trim_to(self, event):
        d = self._drag
        if abs(event.x - d["x0"]) < 2 and not d["moved"]:
            return
        d["moved"], i, m = True, d["index"], self.model
        (track, clip_id), edge = self.items[i].key, "in" if d["kind"] == "left" else "out"
        s, song = self._strips[i], track == "music"
        if m.row(track, clip_id) is None:                # undone with the keys meanwhile
            return
        a, b, speed = s.a, s.b, s.speed
        at = (s.start if edge == "in" else s.end) + (event.x - d["x0"]) / self.vp.px_per_s * speed
        at = self._snap_file(track, s, at, d["playhead"])
        new_in, new_out = (m.trimmed_song if song else m.trimmed)(clip_id, edge, at)
        self._trim = (edge, new_in if edge == "in" else new_out)
        # of a song only what is seen counts: the crossfade at its end lies under the next one
        start, end = (b - (s.end - new_in) / speed, b) if edge == "in" else (a, a + (new_out - s.start) / speed)
        end = max(end, start + self.model.frame)
        d["new"] = (start, end)
        self.items[i] = replace(self.items[i], start=start, end=end, label=length_text(end - start))
        self._redraw_item(i)
        if song:
            return
        shown = start if edge == "in" else end - m.frame
        if a <= shown < b:                               # what is brought back can be seen when the mouse is released
            self.on_seek(shown, False)

    def _snap_file(self, track: str, s: Strip, t: float, playhead) -> float:
        """The playhead, and where another clip of the same file begins or ends (there nothing is missing or twice)."""
        if track == "clips":
            near = [x for p in self.model.seq.items if p.clip.file == s.file and p.clip.id != s.id for x in (p.clip.start, p.clip.end)]
        else:
            near = [x for r in self.model.rows(track) if r["file"] == s.file and r["id"] != s.id for x in (r["in"], r["out"])]
        if playhead is not None and s.a <= playhead <= s.a + (s.end - s.start) / s.speed:
            near.append(s.start + (playhead - s.a) * s.speed)
        return tg.snap(t, None, near, self.SNAP_PX / self.vp.px_per_s * s.speed)

    def _on_press(self, event):
        self._trim, self._hold = None, False
        shift, lane = bool(event.state & 1), not self._in_minimap(event.y) and self.track_at(event.y) is not None
        hit = tg.Hit("empty") if self._in_minimap(event.y) else self._hit(event.x, event.y)
        key = self.items[hit.index].key if hit.kind != "empty" else None
        clip = key is not None and key[0] in ROWS
        if lane and (shift or key is None):              # a click, or the first corner of a box
            self.canvas.focus_set()
            was = self.model.chosen if shift else []
            self._drag = {"kind": "box", "x0": event.x, "y0": event.y, "moved": False, "was": was, "keys": [], "seek": not shift}
            if not shift:
                self.model.select(None)
            elif key is not None:                        # Shift: the playhead stays where it is
                self.model.toggle(*key)
            return
        # one of several: they are all carried; without a drag it is a click on this one (_on_release)
        self._hold = (clip and hit.kind == "body" and self.items[hit.index].editable and len(self.model.selected_on(key[0])) > 1
                      and key[1] in self.model.selected_on(key[0]))
        super()._on_press(event)
        d = self._drag
        if d and d["kind"] == "body" and clip:
            d.update(kind="clips", track=key[0], ids=self.model.selected_on(key[0]), to=None, start=None)
        elif d and d["kind"] == "seek":
            d["x0"] = event.x

    # ---- a box around blocks ---------------------------------------------------------------------------------------
    def _pull_box(self, event):
        """What it touches is marked; it becomes the selection when the mouse is released."""
        d, c = self._drag, self.canvas
        if max(abs(event.x - d["x0"]), abs(event.y - d["y0"])) < 5 and not d["moved"]:
            return
        if not d["moved"]:
            d["moved"] = True
            self.model.pick(d["was"])                    # the block under the first corner was toggled by the press
        (x1, x2), (y1, y2) = sorted((d["x0"], event.x)), sorted((d["y0"], event.y))
        c.delete("box")
        d["keys"] = []
        for i, it in enumerate(self.items):
            top = self._lane_y0() + self.lanes[i] * self.LANE_H + 3
            low, a, b = top + self.LANE_H - 6, self.vp.x_of(it.start), self.vp.x_of(it.end)
            if it.editable and a < x2 and b > x1 and top < y2 and low > y1:
                d["keys"].append(it.key)
                c.create_rectangle(max(a, -5) + 1, top, min(b, self.vp.width + 5) - 1, low, outline="#ffffff", width=2, tags=("box", "boxed"))
        c.create_rectangle(x1, y1, x2, y2, outline=self.END, dash=(4, 3), tags="box")

    # ---- clips and songs: another order --------------------------------------------------------------------------
    def _row_of(self, track: str) -> list[Strip]:
        return [s for s in self.model.strips(track) if not s.again]

    def _order_at(self, x: float, ids: list[str], track: str) -> tuple[int, bool]:
        """(number of the clip before which `ids` would go when they are let go at x, is that another order?)"""
        rows, seen, t = self.model.ids(track), self._row_of(track), self.vp.t_of(x)
        k = next((rows.index(s.id) for s in seen if t < (s.a + s.b) / 2), rows.index(seen[-1].id) + 1 if seen else len(rows))
        new = [i for i in rows[:k] if i not in ids] + [i for i in rows if i in ids] + [i for i in rows[k:] if i not in ids]
        return k, new != rows

    def _place_at(self, x: float, ids: list[str], track: str = "clips") -> Optional[int]:
        """The number; None = they stay where they are."""
        k, other = self._order_at(x, ids, track)
        return k if other else None

    @property
    def _reach_s(self) -> float:
        """Seconds within which a dragged song is drawn to something."""
        return self.SNAP_PX / self.vp.px_per_s

    def _song_at(self, x: float) -> tuple[int, Optional[float], bool]:
        """(number, final second or None = right behind the song before, let go on another song?) for the songs being dragged."""
        d, m, t = self._drag, self.model, self.vp.t_of(x)
        ids, rows = d["ids"], m.ids("music")
        k, other = self._order_at(x, ids, "music")
        together = rows.index(ids[-1]) - rows.index(ids[0]) == len(ids) - 1
        first, last = m.span("music", ids[0]), m.span("music", ids[-1])
        if not (together and first and last) or other and any(s.a <= t < s.b for s in self._row_of("music") if s.id not in ids):
            return k, None, True
        start, length = max(first[0] + (x - d["x0"]) / self.vp.px_per_s, 0.0), last[1] - first[0]
        targets = [0.0, m.total, *(e for p in m.seq.items for e in m.seq.seconds(p)), *([d["playhead"]] if d["playhead"] is not None else [])]
        off = min((e - at for e in targets for at in (start, start + length)), key=abs)
        return k, max(start + off, 0.0) if abs(off) <= self._reach_s else start, False

    def _carry(self, event):
        """The clips stay where they are until the mouse is released; what moves is a small picture of them and the mark."""
        d, c = self._drag, self.canvas
        track, row = d["track"], self._row_of(d["track"])
        if abs(event.x - d["x0"]) < 5 and not d["moved"]:
            return
        ids = self.model.ids(track)
        if not all(i in ids for i in d["ids"]):          # undone with the keys meanwhile
            return
        at_s = {s.id: (s.a, s.b) for s in row}
        grabbed = at_s.get(self.items[d["index"]].key[1])
        if grabbed is None:
            return
        if not d["moved"]:
            d["moved"] = True
            c.configure(cursor="fleur")
        joins = True
        if track == "music":
            d["to"], d["start"], joins = self._song_at(event.x)
        else:
            d["to"] = self._place_at(event.x, d["ids"], track)
        c.delete("carry")
        top = self._lane_y0() + self._first_row[self._tracks.index(track)] * self.LANE_H + 3
        low = top + self.LANE_H - 6
        for i in d["ids"]:                               # paler where they are
            a, b = (min(max(self.vp.x_of(t), 0), self.vp.width) for t in at_s.get(i, (0, 0)))
            if b > a:
                c.create_rectangle(a, top, b, low, fill=theme.BG, stipple="gray50", outline="", tags="carry")
        if not joins:                                    # a song on its way to a moment: shown where it will be
            self._show_landing(d, top, low)
            return
        whole = [self.vp.x_of(t) for t in grabbed]
        w = min(max(whole[1] - whole[0], 24), self.GHOST_W)
        x = event.x - min(max(event.x - whole[0], 0), w) if whole[1] - whole[0] <= self.GHOST_W else event.x - w / 2
        fill, ink = theme.TRACK[track]
        text = f"{len(d['ids'])} {'clips' if track == 'clips' else 'songs'}" if len(d["ids"]) > 1 else self.items[d["index"]].label.split(" · ")[0].removeprefix("! ")
        c.create_rectangle(x, top + 5, x + w, low + 5, fill=fill, outline=ink, tags="carry")
        if w >= 6 * len(text) + 10:
            c.create_text(x + 6, (top + low) / 2 + 5, text=text, anchor="w", fill=ink, font=LABEL_FONT, tags="carry")
        if d["to"] is not None:
            at = self.vp.x_of(at_s[ids[d["to"]]][0] if d["to"] < len(ids) and ids[d["to"]] in at_s else row[-1].b)
            c.create_line(at, top - 3, at, low + 3, fill="#ffffff", width=3, tags="carry")
            for y, tip in ((top - 5, 1), (low + 5, -1)):
                c.create_polygon(at - 5, y, at + 5, y, at, y + 5 * tip, fill="#ffffff", tags="carry")

    def _show_landing(self, d: dict, top: float, low: float):
        c, (fill, ink) = self.canvas, theme.TRACK["music"]
        spans = self.model.songs_placed(d["ids"], d["to"], d["start"], self._reach_s)
        for a, b in spans:
            c.create_rectangle(max(self.vp.x_of(a), -5), top, min(self.vp.x_of(b), self.vp.width + 5), low, fill=fill, outline="#ffffff", tags=("carry", "landing"))
        if spans:
            at = min(max(self.vp.x_of(spans[0][0]), tg.PAD), self.vp.width - 60)
            c.create_text(at + 6, (top + low) / 2, text=theme.clock(spans[0][0]), anchor="w", fill=ink, font=LABEL_FONT, tags="carry")

    # ---- the view moves on while something is dragged at its end ----------------------------------------------------
    def _scroll_at(self, event):
        d = self._drag
        self._at = (event.x, event.y, event.state)
        if d and self._scroll_job is None and self._pull():
            self._scroll_job = self.after(self.SCROLL_MS, self._scroll_on)

    def _pull(self) -> float:
        """px per step, by how far the mouse is in the zone or beyond it; 0 = nowhere near."""
        d = self._drag
        if not d or not self._at or d["kind"] not in ("clips", "body", "left", "right", "seek", "box"):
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
        return bool(d and d["kind"] in ("clips", "body", "left", "right", "box") and d["moved"])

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
        if d and d["kind"] == "box":
            self._drag = None
            self.canvas.delete("box")
            self._on_hover(event)
            if d["moved"]:
                self.model.pick([*d["was"], *d["keys"]])
            elif d["seek"]:
                self._seek(self.vp.t_of(event.x), True)
        elif d and d["kind"] == "clips":
            self._drag, key = None, self.items[d["index"]].key
            self.canvas.delete("carry")
            self._on_hover(event)
            if d["moved"]:
                self._waiting = False
                if d["to"] is None or not (self.model.place_songs(d["ids"], d["to"], d["start"], self._reach_s) if d["track"] == "music" else
                                           self.model.move(d["track"], d["ids"], d["to"])):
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
