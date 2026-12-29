"""How an open video is arranged: header, picture, panel, timeline. What the buttons do is in workspace.py."""
import os
import tkinter as tk

import customtkinter as ctk

from editor import theme, trouble
from editor.edit_timeline import EditTimeline
from editor.inspector.bunch import BunchPage
from editor.inspector.clip import ClipPage, ClipsPage
from editor.inspector.music import MusicPage, SongPage, SongsPage
from editor.inspector.overlay import OverlayPage
from editor.inspector.project import AboutPage, ProjectPage, ShortcutsPage
from editor.inspector.render import RenderPage
from editor.inspector.script import ScriptPage
from editor.inspector.settings import SettingsPage
from editor.inspector.style import StylePage
from editor.inspector.voice import CuePage
from editor.sound_panel import SoundPanel
from editor.stage import Stage
from editor.zen import Zen

PAGES = {"clips": ClipPage, "overlay": OverlayPage, "voice": CuePage, "music": SongPage}
PANEL_W = 268
SCRIPT_W, SCRIPT_MIN = 460, 300        # inside of the Script page; narrower in a small window:
VIDEO_W = 380             # what it leaves to the video
ZEN_ENTRY = 4             # its place in the ... menu
LOW_H = 620               # a window lower than this gives the panel every pixel that is only air elsewhere


class Layout(ctk.CTkFrame):
    """Only the arrangement and what shows the model; Workspace adds the player, saving and rendering."""

    moving = False            # an overlay is being moved on the still frame
    low = False               # a low window: less air, shorter text boxes
    zen = None                # editor/zen.py while zen mode is on
    popped = False            # a menu is open
    project_open = False      # Project was asked for, it is not just what is there when nothing is selected

    def __init__(self, parent, model, job):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0)
        self.model, self.job = model, job
        self.page = None
        self._toast_job = None
        self._waits: dict[str, str] = {}      # what is going on ("add", "open") -> its text
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self._build_header()
        self.stage = Stage(self, self.placed, self.picked, self.toggle_move)
        self.stage.grid(row=1, column=0, sticky="nsew")
        self.sound = None
        if model.audio:
            self.sound = SoundPanel(self.stage, os.path.basename(model.video or ""), self.play_pause)
            self.stage.show_sound(self.sound)
        self.side = side = ctk.CTkFrame(self, fg_color=theme.BG, corner_radius=0)
        side.grid(row=1, column=1, sticky="ns")
        ctk.CTkFrame(side, fg_color=theme.LINE, width=1, corner_radius=0).pack(side="left", fill="y")
        self.panel = ctk.CTkScrollableFrame(side, fg_color=theme.BG, width=PANEL_W - 28, corner_radius=0,
                                            scrollbar_button_color=theme.LINE, scrollbar_button_hover_color=theme.RAISED)
        self._pack_panel()
        self._build_bottom()
        self.panel.bind("<Configure>", lambda e: self.zen and self.zen.soon(), add="+")
        self.panel._parent_canvas.bind("<Configure>", lambda e: self.page and self.page.room_changed(), add="+")
        self.bind("<Configure>", self._sized, add="+")

    def _pack_panel(self):
        self.panel.pack(side="left", fill="y", expand=True, padx=(8, 0), pady=2 if self.low else 6)     # not pack_configure: that is its inside

    def _build_header(self):
        bar = ctk.CTkFrame(self, fg_color=theme.BG, corner_radius=0, height=46)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        bar.pack_propagate(False)
        self.header = bar
        self.name = theme.label(bar, os.path.basename(self.model.video or ""), size=13, bold=True)
        self.name.pack(side="left", padx=(14, 10))
        self.render_button = theme.button(bar, "Render", self.show_render, "main", 76)
        self.render_button.pack(side="right", padx=(6, 12))
        self.style_button = theme.button(bar, "Style", self.show_style, "soft")
        if not self.model.audio:
            self.style_button.pack(side="right", padx=(6, 0))
        self.more = theme.button(bar, "•••", lambda: self.popup_menu(self.more), width=34)
        self.more.pack(side="right", padx=2)
        self.redo_button = theme.button(bar, "↷", self.redo, width=32)
        self.redo_button.pack(side="right", padx=2)
        self.undo_button = theme.button(bar, "↶", self.undo, width=32)
        self.undo_button.pack(side="right", padx=2)
        for b in (self.undo_button, self.redo_button):
            b.configure(font=theme.font(16))
        self.rec_button = theme.button(bar, "", self.stop_recording, "soft")
        self.saved = theme.label(bar, "Saved", muted=True)
        self.saved.pack(side="left")
        self.retry = theme.button(bar, "Try again", self.save_again, "soft")
        self.menu = theme.menu(self)
        for text, key, command in (("Open…", "Ctrl+O", self.open_other), ("Open file location", "", self.open_location),
                                   ("Script", "", self.show_script),
                                   ("Settings", "Ctrl+,", lambda: self.show_page(SettingsPage)),
                                   ("Zen mode", "F11", self.toggle_zen),
                                   ("Keyboard shortcuts", "F1", lambda: self.show_page(ShortcutsPage)),
                                   ("About", "", lambda: self.show_page(AboutPage))):
            if self.model.audio and text in ("Script", "Settings", "Zen mode"):      # Settings is about generated voices
                continue
            self.menu.add_command(label=text, accelerator=key, command=command)
        ctk.CTkFrame(self, fg_color=theme.LINE, height=1, corner_radius=0).grid(row=0, column=0, columnspan=2, sticky="sew")

    def _build_bottom(self):
        self.foot = low = ctk.CTkFrame(self, fg_color=theme.BG, corner_radius=0)
        low.grid(row=2, column=0, columnspan=2, sticky="ew")
        ctk.CTkFrame(low, fg_color=theme.LINE, height=1, corner_radius=0).pack(fill="x")
        self.moving_bar = theme.Moving(low)
        self.bar = bar = ctk.CTkFrame(low, fg_color="transparent", height=36)
        bar.pack(fill="x", padx=12, pady=(4, 0))
        theme.button(bar, "Split", self.split).pack(side="left")
        theme.button(bar, "Delete", self.delete_selected).pack(side="left")
        ctk.CTkFrame(bar, fg_color=theme.LINE, width=1, height=18, corner_radius=0).pack(side="left", padx=10)
        if not self.model.audio:
            theme.label(bar, "Add", muted=True).pack(side="left", padx=(0, 6))
        self.video_button = theme.button(bar, "Add audio…" if self.model.audio else "Video…", self.add_video)
        self.video_button.pack(side="left")
        self.audio_button = theme.button(bar, "Audio…", self.add_audio)
        self.overlay_button = theme.button(bar, "Overlay ▾", lambda: self.popup_overlay(None))
        self.voice_button = theme.button(bar, "Voice", lambda: self.add_here("voice"))
        for b in () if self.model.audio else (self.audio_button, self.overlay_button, self.voice_button):
            b.pack(side="left")
        self.zen_icons = [theme.zen_icon(leave) for leave in (False, True)]
        self.zen_button = theme.button(bar, "", self.toggle_zen, width=32, image=self.zen_icons[0])
        if not self.model.audio:
            self.zen_button.pack(side="right")
        self.zen_tip = theme.Tip(self.zen_button, lambda: "Exit zen mode (F11)" if self.zen else "Zen mode (F11)")
        fit = theme.button(bar, "Fit", lambda: self.timeline.zoom_full(), width=40)
        fit.pack(side="right")
        self.fit_video = theme.button(bar, "Fit video", lambda: self.timeline.fit_video(), width=40)      # only with music behind the video
        self.said = tk.Label(bar, text="", width=1, anchor="center", bg=theme.BG, fg=theme.WARN_TEXT, font=("Segoe UI", 9))
        self.said.pack(side="left", fill="x", expand=True, padx=8)
        self.timeline = EditTimeline(low, self.model, self.seek, self.add_at)
        self.timeline.pack(fill="x", padx=(12, 6), pady=(2, 8))
        self.timeline.on_name = lambda track: self.show_music()
        self.timeline.on_tail = lambda there: self.fit_video.pack(side="right", after=fit) if there else self.fit_video.pack_forget()
        if self.sound:
            self.timeline.on_playhead = self.show_sound
        self._add_time = None
        self.overlay_menu = theme.menu(self)
        for kind in ("text", "blur", "image"):
            self.overlay_menu.add_command(label=kind.capitalize() + ("…" if kind == "image" else ""),
                                          command=lambda k=kind: self.add_overlay(k))

    def _sized(self, event):
        low = event.height < LOW_H * self._get_widget_scaling()
        if event.widget is not self and event.widget is not self._canvas:
            return
        if self.page is not None and self.page.FILLS:
            self.page.set_width(self.page_width)
        self._fit_header(event.width)
        self.timeline.fit_height(event.height / self._get_widget_scaling())
        if low == self.low:
            return
        self.low = low
        self.header.configure(height=38 if low else 46)
        if self.page is None or not self.page.FILLS:
            self._pack_panel()
        self.timeline.pack_configure(pady=(0, 4) if low else (2, 8))
        if self.page is not None:
            self.page.squeeze()

    # ---- showing ------------------------------------------------------------------------------------------
    @property
    def scale(self) -> float:
        return self._get_widget_scaling()

    @property
    def page_width(self) -> int:
        """Of a page that fills the panel."""
        return round(min(SCRIPT_W, max(self.winfo_width() / self.scale - VIDEO_W, SCRIPT_MIN)))

    def show_sound(self, t: float):
        """The clock of an audio project."""
        m, here = self.model, self.model.seq.at(t)
        self.sound.show(t, m.total, m.name("clips", here[0].id) if here else "")

    def popup_menu(self, button):
        self._popup(lambda: theme.popup(self.menu, button))

    def _popup(self, show):
        self.popped = True                         # it returns when the menu is closed
        try:
            show()
        finally:
            self.popped = False

    def popup_overlay(self, seconds):
        """seconds None = at the playhead"""
        self._add_time = seconds
        if seconds is None:
            self._popup(lambda: theme.popup(self.overlay_menu, self.overlay_button))
        else:
            try:
                self._popup(lambda: self.overlay_menu.tk_popup(*self.winfo_pointerxy()))
            finally:
                self.overlay_menu.grab_release()

    def toast(self, text: str):
        """A message for 5 s; then what is still going on is shown again."""
        self.said.configure(text=text, fg=theme.WARN_TEXT)
        if self._toast_job is not None:
            self.after_cancel(self._toast_job)
        self._toast_job = self.after(5000, self._show_waits)

    def _show_waits(self):
        if self._toast_job is not None:
            self.after_cancel(self._toast_job)
            self._toast_job = None
        self.said.configure(text=next(reversed(self._waits.values()), ""), fg=theme.TEXT if self._waits else theme.WARN_TEXT)

    def wait_for(self, what: str, text: str = ""):
        """Something that takes time: its text and a moving bar above the buttons stay until it is called with "". While files are
        being added, no more can be."""
        before = dict(self._waits)
        self._waits.pop(what, None)
        if text:
            self._waits[what] = text
        if self._waits == before:
            return
        self._show_waits()
        if self._waits and not before:
            self.moving_bar.place(x=0, y=0, relwidth=1)
            self.moving_bar.lift()
            self.moving_bar.start()
        elif before and not self._waits:
            self.moving_bar.stop()
            self.moving_bar.place_forget()
        for b in (self.video_button, self.audio_button):
            b.configure(state="disabled" if "add" in self._waits else "normal")

    def show_page(self, cls, *args):
        if self.page is not None:
            self.page.commit()
            self.page.destroy()
            self.page, self.project_open = None, False      # building the next one lets Tk run idle calls: they must not find this one
        if cls.FILLS:
            self.panel.pack_forget()
            page = cls(self.side, self, *args)
            page.pack(side="left", fill="both", expand=True, padx=(10, 2), pady=6)
        else:
            self._pack_panel()
            page = cls(self.panel, self, *args)
            page.pack(fill="x", padx=(2, 4))
        self.page = page
        self.page.sync()
        self.panel._parent_canvas.yview_moveto(0)
        self.refresh_header()
        if self.zen:
            self.zen.page_shown()

    def show_script(self):
        if not isinstance(self.page, ScriptPage):
            self.show_page(ScriptPage)

    def show_style(self):
        """The button opens the page, and closes it."""
        self.page.close() if isinstance(self.page, StylePage) else self.show_page(StylePage)

    def show_project(self):
        self.show_page(ProjectPage)
        self.project_open = True
        if self.zen:
            self.zen.page_shown()

    def show_music(self):
        """What counts for all songs. Nothing is selected then, so that Delete means nothing."""
        self.model.select(None)
        self.show_page(MusicPage)

    # ---- zen mode ------------------------------------------------------------------------------------------
    def toggle_zen(self):
        self.set_zen(self.zen is None)

    def set_zen(self, on: bool):
        if self.model.audio or on == (self.zen is not None):
            return
        self.zen_tip.hide()
        if on:
            self.zen = Zen(self)
            self.menu.insert_command(ZEN_ENTRY, label="Project", command=self.show_project)
        else:
            self.menu.delete(ZEN_ENTRY)
            self.zen, zen = None, self.zen
            zen.leave()
        self.menu.entryconfigure(ZEN_ENTRY + on, label="Exit zen mode" if on else "Zen mode")
        self.zen_button.configure(image=self.zen_icons[on])

    def toggle_panels(self):
        if self.zen:
            self.zen.toggle()

    def show_selected(self):
        key = self.model.selected
        if self.model.bunch:
            if isinstance(self.page, BunchPage):
                self.page.sync()
            else:
                self.show_page(BunchPage)
        elif isinstance(self.page, ScriptPage) and not self.page.leaving and (key is None or key[0] == "voice"):
            self.page.follow()                     # it stays until ✕, Esc, or a clip or overlay is chosen
        elif len(self.model.selected_clips) > 1 or len(self.model.selected_songs) > 1:
            cls = ClipsPage if key[0] == "clips" else SongsPage
            if isinstance(self.page, cls):
                self.page.sync()
            else:
                self.show_page(cls)
        elif key and key[0] == "music" and isinstance(self.page, SongPage):
            self.page.show(key[1])
        elif key and key[0] == "clips" and isinstance(self.page, ClipPage):
            self.page.show(key[1])                 # the same page: Split, Split, Delete goes quickly
        elif key and key[0] == "voice" and isinstance(self.page, CuePage):
            self.page.show(key[1])                 # so does cue after cue
            self.panel._parent_canvas.yview_moveto(0)
        elif key:
            self.show_page(PAGES[key[0]], *key)
        else:
            self.show_page(ProjectPage)

    def show_block(self, track=None, row_id: str = ""):
        """Also when it is selected already but another page is open."""
        if self.model.selected == ((track, row_id) if track else None) and not self.model.bunch:
            self.show_selected()
        else:
            self.model.select(track, row_id)

    def show_render(self):
        self.show_page(RenderPage)

    @property
    def showing_render(self) -> bool:
        return isinstance(self.page, RenderPage)

    def _disk_full(self) -> bool:
        return trouble.is_full(self.model.session.save_error or "", os.path.dirname(self.model.video or ""))

    def refresh_header(self):
        m = self.model
        state = "read-only" if not m.writable else m.save_state
        text, color = {"saved": ("Saved", theme.MUTED), "saving": ("Saving…", theme.MUTED),
                       "read-only": ("Read-only folder: changes cannot be saved", theme.WARN_TEXT),
                       "error": ("Not saved: the disk is full" if state == "error" and self._disk_full() else
                                 "Not saved: the edit file cannot be written", theme.WARN_TEXT)}[state]
        self.saved.configure(text=text, text_color=color)
        if state == "error":
            self.retry.pack(side="left", padx=8)
        else:
            self.retry.pack_forget()
        self.undo_button.configure(state="normal" if m.history.can_undo else "disabled")
        self.redo_button.configure(state="normal" if m.history.can_redo else "disabled")
        self.render_button.configure(text=f"Rendering {self.job.percent}%" if self.job.running else "Render")
        theme.set_kind(self.render_button, "soft" if self.showing_render else "main")
        self._fit_header()
        if self.sound:
            self.show_sound(self.t)

    def _fit_header(self, width: int = 0):
        """What a narrow window has no room for: first the name of the Style, then the end of the file name."""
        if (width or self.winfo_width()) < 2:
            return
        k, name, style = self.scale, os.path.basename(self.model.video or ""), self.model.style_text

        def wide(b):
            return max(theme.text_width(self, b.cget("text")) + 18 * k, b.cget("width") * k) + 16 * k
        room = (width or self.winfo_width()) - sum(wide(b) for b in (self.render_button, self.more, self.redo_button, self.undo_button)) - \
            theme.text_width(self, self.saved.cget("text")) - sum(wide(b) for b in (self.retry, self.rec_button) if b.winfo_manager()) - 44 * k
        if self.model.audio:                           # it has no Style button
            room, style = room + theme.text_width(self, "Style") + 30 * k, "Style"
        full = theme.text_width(self, name, 13, True)
        if full + theme.text_width(self, style) + 30 * k > room:
            style = "Style"
        room -= theme.text_width(self, style) + 30 * k
        if full > room:
            while len(name) > 4 and theme.text_width(self, name + "…", 13, True) > room:
                name = name[:-1]
            name = name.rstrip() + "…"
        if (name, style) != (self.name.cget("text"), self.style_button.cget("text")):
            self.name.configure(text=name)
            self.style_button.configure(text=style)
