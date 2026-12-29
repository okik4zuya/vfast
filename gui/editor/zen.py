"""Zen mode: the video fills the screen, the timeline floats at the bottom and the panel of the selected block above it.

`Rules` decides what is seen (no Tk, seconds are given to it); `Zen` puts the same widgets of the layout in other places and
asks the rules. Entering and leaving changes neither the edit nor the player: nothing is built anew, nothing is loaded."""
import ctypes
import sys
import time
from ctypes import wintypes

import customtkinter as ctk

from editor import theme
from editor.edit_timeline import focus_is_text
from editor.inspector.bunch import BunchPage
from editor.inspector.clip import ClipPage, ClipsPage
from editor.inspector.music import SongPage, SongsPage
from editor.inspector.overlay import OverlayPage
from editor.inspector.project import ProjectPage
from editor.inspector.voice import CuePage

GRACE = 1.5               # s after Play before everything goes: Space twice quickly must not make it flicker
LEAVE = 1.0               # s after the pointer has left the timeline while the video plays
TICK_MS = 80
ZONE = 90                 # px at the bottom that call the timeline
GAP = 8
NARROW = 1150             # px: a screen with less has no room for the name of the Style
BLOCK_PAGES = (BunchPage, ClipPage, ClipsPage, OverlayPage, CuePage, SongPage, SongsPage)


class Rules:
    """What happened goes in through the methods, `look()` gives (timeline, panel)."""

    def __init__(self, playing: bool, now: float):
        self.playing, self.since = playing, now
        self.hidden = False               # with H
        self.called = False               # with H while playing: stays until H or the next Play
        self.pinned = False
        self.picked = False               # a block was chosen on the timeline while the video plays
        self.timeline, self.panel = True, True
        self._grace = (True, True)        # what was there when Play was pressed: only that stays for a moment
        self._armed, self._low, self._low_at = True, False, -LEAVE

    def play(self, on: bool, now: float):
        if on != self.playing:
            self.playing = on
            if on:
                self.since, self._grace, self.called, self.picked = now, (self.timeline, self.panel), False, False

    def pointer(self, low: bool, now: float):
        """low: it is on the timeline, or at the bottom where the timeline will be."""
        if not low:
            self._armed = True
        self._low = low and self._armed           # after H it has to leave first, else H would do nothing down there
        if self._low:
            self.hidden, self._low_at = False, now

    def toggle(self):
        """H"""
        if self.timeline or self.panel:
            self.hidden, self.called, self._armed, self._low, self._low_at = True, False, not self._low, False, -LEAVE
        else:
            self.hidden, self.called = False, self.playing

    def opened(self):
        """Render, Settings, ... was asked for."""
        self.hidden = False

    def pick(self):
        self.picked = self.playing and self.timeline

    def look(self, now: float, content: bool, opened: bool = False, typing: bool = False, moving: bool = False,
             dragging: bool = False, busy: bool = False) -> tuple[bool, bool]:
        """content: the panel has something to show; opened: a page that stays until it is closed; moving: an overlay is being
        moved on the still frame, dragging: right now; busy: the mouse holds something on the timeline, or a menu is open."""
        fresh = self.playing and now - self.since < GRACE
        if self.hidden:
            self.timeline = self.panel = False
        elif moving:                              # the picture has to be free, also at the bottom; the panel has Done
            self.timeline, self.panel = False, content and not dragging
        else:
            self.timeline = (not self.playing or busy or self.called or self._low or now - self._low_at < LEAVE
                             or fresh and self._grace[0])
            self.panel = content and (not self.playing or opened or typing or self.pinned or self.called
                                      or self.picked and self.timeline or fresh and self._grace[1])
        return self.timeline, self.panel


def on_window(widget, x: int, y: int) -> bool:
    """Is this window (mpv's part of it too, which Tk does not know) what is seen at this place of the screen?"""
    if sys.platform != "win32":
        return True
    user32 = ctypes.WinDLL("user32")
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    there = user32.WindowFromPoint(wintypes.POINT(x, y))
    return bool(there) and user32.GetAncestor(there, 2) == user32.GetAncestor(widget.winfo_id(), 2)       # 2 = GA_ROOT


class RecBox(ctk.CTkFrame):
    """All that is seen of the panel during a recording: time, bar, Stop."""

    def __init__(self, ws):
        super().__init__(ws, fg_color=theme.BG, border_color=theme.RAISED, border_width=1, corner_radius=0)
        self.ws = ws
        r = ctk.CTkFrame(self, fg_color="transparent")
        r.pack(fill="x", padx=12, pady=(8, 4))
        self.clock = theme.label(r, "", size=16, bold=True, text_color=theme.REC, width=150)
        self.clock.pack(side="left")
        self.stop = theme.button(r, "■ Stop", ws.stop_recording, "soft", 64)
        self.stop.pack(side="right")
        self.bar = ctk.CTkProgressBar(self, width=226, height=4, corner_radius=2, fg_color=theme.RAISED, progress_color=theme.REC)
        self.bar.pack(fill="x", padx=12, pady=(2, 12))
        self._shown = None

    def sync(self):
        rec = self.ws.rec
        budget = self.ws.model.cue_budget(rec.cue) if self.ws.model.row("voice", rec.cue) else None
        room = budget.slot if budget and budget.slot else 0.0
        text = {"count": f"Speak in {rec.count}…", "finish": "Finishing…"}.get(
            rec.state, f"● {rec.seconds:.1f} s" + (f" of {room:.1f} s" if room else ""))
        if text != self._shown:
            self._shown = text
            self.clock.configure(text=text, text_color=theme.WARN_TEXT if room and rec.seconds > room else theme.REC)
            self.bar.set(min(rec.seconds / room, 1.0) if room else 0)
            self.stop.configure(text="Cancel" if rec.state == "count" else "■ Stop", state="normal" if rec.active else "disabled")


class Zen:
    def __init__(self, ws):
        self.ws, self.win = ws, ws.winfo_toplevel()
        self.rules = Rules(ws.playing, time.monotonic())
        self._job = self._soon_job = None
        self._seen = {}                               # what is on the screen, and where
        self._extra = []                              # in the head of the page: pin, or a way to close Project
        self._build()
        for w in (ws.header, ws.side, ws.foot):
            w.grid_remove()
        ws.stage.grid(row=0, column=0, rowspan=3, columnspan=2, sticky="nsew")
        if not self.win.attributes("-fullscreen"):     # it is already there after another video was opened in zen mode
            # Tk forgets the usual size of a maximised window when it goes from there to the whole screen
            self.win.zen_from = self.win.state()
            if self.win.zen_from == "zoomed":
                self.win.state("normal")
            self.win.attributes("-fullscreen", True)
        ws.embed.set_bar(False)
        self._dress()
        self._tick()

    def _build(self):
        """What the header has in the usual mode goes into the row of buttons, beside Fit."""
        ws = self.ws
        self.tools = ctk.CTkFrame(ws.bar, fg_color="transparent")
        self.tools.pack(side="right", before=ws.said)
        self.note = theme.label(self.tools, "", text_color=theme.WARN_TEXT)
        self.retry = theme.button(self.tools, "Try again", ws.save_again, "soft")
        self.mark = theme.button(self.tools, "", ws.show_project, "soft")
        self.mark.configure(text_color=theme.WARN_TEXT)
        self.undo = theme.button(self.tools, "↶", ws.undo, width=32)
        self.redo = theme.button(self.tools, "↷", ws.redo, width=32)
        for b in (self.undo, self.redo):
            b.configure(font=theme.font(16))
            b.pack(side="left", padx=2)
        self.more = theme.button(self.tools, "•••", lambda: ws.popup_menu(self.more), width=34)
        self.more.pack(side="left", padx=2)
        self.style = theme.button(self.tools, "Style", ws.show_style, "soft")
        self.style.pack(side="left", padx=(6, 0))
        self.render = theme.button(self.tools, "Render", ws.show_render, "main", 76)
        self.render.pack(side="left", padx=(6, 10))
        self.hide = theme.button(self.tools, "Hide (H)", self.toggle)
        self.hide.pack(side="left")
        self.rec = RecBox(ws)
        self.said = theme.label(ws, "", text_color=theme.WARN_TEXT, fg_color=theme.BG, padx=10, pady=4)      # a message while the timeline is away
        self.edge = ctk.CTkFrame(ws, fg_color=theme.RAISED, corner_radius=0)          # a line around the panel
        self.edge.lower(ws.side)

    # ---- what happens --------------------------------------------------------------------------------------------
    def playing(self, on: bool):
        self.rules.play(on, time.monotonic())
        self.update()

    def toggle(self):
        self.rules.toggle()
        self.update()

    def page_shown(self):
        """Another page is in the panel."""
        self._dress()
        if self.opened:
            self.rules.opened()
        self.soon()

    def picked(self):
        self.rules.pick()
        self.soon()

    @property
    def opened(self) -> bool:
        """A page that was asked for, not the one of a block or the empty Project."""
        return self.ws.project_open or not isinstance(self.ws.page, (*BLOCK_PAGES, ProjectPage))

    def _dress(self):
        for w in self._extra:
            w.destroy()
        self._extra, page = [], self.ws.page
        if page is None:
            return
        head = page.title.master
        if isinstance(page, BLOCK_PAGES):
            pin = theme.button(head, "", self._pin)
            theme.set_kind(pin, "soft" if self.rules.pinned else "ghost")
            pin.configure(text="Pinned" if self.rules.pinned else "Pin")
            pin.pack(side="right", padx=4)
            self._extra = [pin]
        elif isinstance(page, ProjectPage):
            close = theme.button(head, "✕", page.close, width=28)
            close.pack(side="right")
            self._extra = [close]

    def _pin(self):
        self.rules.pinned = not self.rules.pinned
        self._dress()
        self.soon()

    # ---- showing -----------------------------------------------------------------------------------------------------
    def _tick(self):
        self._job = self.ws.after(TICK_MS, self._tick)
        self.rules.pointer(not self.ws.moving and self.pointer_low(), time.monotonic())
        self.update()

    def pointer_low(self) -> bool:
        ws, (x, y) = self.ws, self.ws.winfo_pointerxy()
        down = ws.winfo_rooty() + ws.winfo_height() - y
        zone = ws.foot.winfo_reqheight() + GAP if self.rules.timeline else ZONE * ws.scale
        return 0 <= down <= zone and 0 <= x - ws.winfo_rootx() < ws.winfo_width() and on_window(ws, x, y)

    def soon(self):
        """After the page has its size; many calls in a row are one."""
        if self._soon_job is None:
            self._soon_job = self.ws.after_idle(self._now)

    def _now(self):
        self._soon_job = None
        if self.ws.page is not None:
            self.ws.update_idletasks()                 # the page gets its height
        self.update()

    def update(self):
        ws, page = self.ws, self.ws.page
        if page is None:                               # one is being built
            return
        opened, recording = self.opened, ws.rec.busy
        timeline, panel = self.rules.look(
            time.monotonic(), opened or isinstance(page, BLOCK_PAGES) and not recording, opened, focus_is_text(ws), ws.moving,
            ws.stage.dragging, ws.popped or ws.timeline.holding)
        self.refresh()
        if not timeline:
            ws.zen_tip.hide()
        self._put("foot", ws.foot, timeline, relx=0, rely=1, anchor="sw", relwidth=1)
        k, w, h = ws.scale, max(ws.winfo_width(), 1), max(ws.winfo_height(), 1)
        low = ws.foot.winfo_reqheight() + GAP
        most = max(h - low - GAP, 60)
        tall = most if page.FILLS else min(page.winfo_reqheight() + round((4 if ws.low else 12) * k) + 2, most)
        wide = ws.side.winfo_reqwidth()
        if not panel and focus_is_text(ws):            # what is typed must not go into something nobody sees
            self.win.focus_set()
        self._put("edge", self.edge, panel, relx=1, rely=1, x=-(GAP - 1) / k, y=-(low - 1) / k, anchor="se", relwidth=(wide + 2) / w,
                  relheight=(tall + 2) / h)
        self._put("side", ws.side, panel, relx=1, rely=1, x=-GAP / k, y=-low / k, anchor="se", relheight=tall / h)
        if recording:
            self.rec.sync()
        self._put("rec", self.rec, recording, relx=1, rely=1, x=-(GAP + (wide + GAP if panel else 0)) / k, y=-low / k, anchor="se")
        text = ws.said.cget("text")
        if text != self._seen.get("text"):
            self._seen["text"] = text
            self.said.configure(text=text)
        self._put("said", self.said, bool(text) and not timeline, relx=0.5, rely=1, y=-24, anchor="s")

    def _put(self, name: str, widget, on: bool, **where):
        """Only what changes: placing again what is there already could be seen."""
        wish = where if on else None
        if self._seen.get(name) != wish:
            self._seen[name] = wish
            widget.place(**where) if on else widget.place_forget()

    def refresh(self):
        """The buttons that stand for the header."""
        ws, m = self.ws, self.ws.model
        n = len(m.warnings) + len(m.notices)
        bad = m.save_state == "error" or not m.writable
        state = (m.history.can_undo, m.history.can_redo, ws.render_button.cget("text"), ws.showing_render, n,
                 ws.saved.cget("text") if bad else "", m.writable, "Style" if bad or ws.winfo_width() / ws.scale < NARROW else m.style_text)
        if state == self._seen.get("tools"):
            return
        self._seen["tools"] = state
        self.undo.configure(state="normal" if state[0] else "disabled")
        self.redo.configure(state="normal" if state[1] else "disabled")
        self.render.configure(text=state[2])
        theme.set_kind(self.render, "soft" if state[3] else "main")
        self.mark.configure(text=f"! {n}")
        self.note.configure(text=state[5])
        self.style.configure(text=state[7])
        for w in (self.note, self.retry, self.mark):
            w.pack_forget()
        if n:
            self.mark.pack(side="left", padx=4, before=self.undo)
        if bad:
            self.note.pack(side="left", padx=6, before=self.mark if n else self.undo)
            if m.writable:
                self.retry.pack(side="left", padx=4, before=self.mark if n else self.undo)

    # ---- leaving -------------------------------------------------------------------------------------------------------
    def close(self):
        """No more timers; the video is being left."""
        for job in (self._job, self._soon_job):
            if job is not None:
                self.ws.after_cancel(job)
        self._job = self._soon_job = None

    def leave(self):
        ws = self.ws
        self.close()
        for w in (*self._extra, self.tools, self.rec, self.said, self.edge):
            w.destroy()
        for w in (ws.foot, ws.side):
            w.place_forget()
        ws.stage.grid(row=1, column=0, rowspan=1, columnspan=1, sticky="nsew")
        for w in (ws.header, ws.side, ws.foot):
            w.grid()
        ws.embed.set_bar(True)
        self.win.attributes("-fullscreen", False)
        if self.win.zen_from == "zoomed":
            self.win.state("zoomed")
