"""Voiceover panel: place cues on a finished video, write their text against a live budget, see them on the
zoomable timeline, voice them and render `<video>_vo<ext>`. The voice source is chosen per video (Source ▾):
ElevenLabs (Generate) or Recorded - the user's own takes, recorded per cue with ⏺ Rec (core/vo_record.py).
End at / Fill span anchors and holds come in phase 6. Plan and decisions: memory `voiceover-panel.md`,
`voiceover-engines.md` (R2).

Layout (mpv is a foreign Win32 window, so it can never sit inside a CTkScrollableFrame):
    [ VideoPane (mpv + transport) | scrollable: voice/model, cue editor + budget, cue list ]
    [ timeline, full width (outside any scroll frame)                                    ]
    [ summary ..................................... Fit cue  Full  Generate  Render      ]

Data flow like the other spec panels: spec -> widgets in `_sync_widgets` inside `session.applying()`; widgets ->
spec only through `_update_cues` / `session.update`. Cues are addressed by id (positions change on every re-sort).

Generate / Render / finishing a take run in a worker thread; the worker never touches Tk: it puts results into `self._jobs`, which
the panel drains on the Tk thread (`_poll_jobs`). While one runs `session.running` blocks switching video.
"""
import copy
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

import customtkinter as ctk

from core import settings
from core import spec as specmod
from core import timeline_geom as tg
from core import vo_record as vr
from core import voiceover as vo
from core.screen_record import list_microphones
from core.media import list_videos, video_fps
from core.playhead import PlayheadPoller
from core.range_nav import RangeNav
from widgets.cue_timeline import CueTimeline
from widgets.delete_control import confirm_delete, make_delete_button
from widgets.spec_bar import SpecBanner, ask_load_path, new_session, spec_menu
from widgets.tooltip import Tooltip
from widgets.video_pane import VideoPane

if TYPE_CHECKING:
    from app import App

TAG = "[Voiceover]"
_SPEEDS = ("0.90", "0.95", "1.00", "1.05", "1.10")      # the fit ladder never asks for more than ~1.1 (D4)
_NO_VOICES = "(no voices - press ↻ or enter an ID)"
_ENTER_ID = "Enter voice ID..."
_POLL_MS = 50
_PREVIEW_DELAY_MS = 800        # rebuild the synced preview this long after the clips/starts stop changing
_TEXT_DEBOUNCE_MS = 150
_FULL_REFRESH_MS = 600         # after typing pauses: timeline, summary, validation
_LEVEL_COLOURS = {"ok": "#22c55e", "tight": "#f59e0b", "over": "#ef4444"}
_KEYS = ("<KeyPress-m>", "<KeyPress-r>", "<Control-Up>", "<Control-Down>")
_KEYS_HINT = ("M = new cue at the playhead (not while typing) · R = record / stop (Recorded) · Ctrl+↑/↓ = previous / "
              "next cue · click a cue or a row to jump there · wheel on the timeline = zoom, Shift+wheel = pan.")
_SOURCES = {"ElevenLabs": "elevenlabs", "Recorded (my voice)": "recorded"}   # edge-tts joins in phase E3
_CLEANS = {"Off": "off", "Voice - Natural": "natural", "Voice - Clean": "clean"}
_GAINS = ("0", "6", "12", "18", "24")
_NO_MICS = "(no microphone found - press ↻)"
_MIC_KEY = "voiceover_mic"             # per machine (device names differ per PC), never in the spec (Q6)
_PICTURE_KEY = "voiceover_rec_picture"
_COUNTDOWN = ("3", "2", "1")
_COUNT_MS = 600                        # per countdown step; the countdown is recorded (room tone for Clean)
_REC_TICK_MS = 100
_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class _PlayerTap:
    """The player as RangeNav sees it, but every position it asks for is also drawn as the playhead (the poller
    is suspended while a cue preview runs: RangePreview polls on its own, one owner at a time)."""

    def __init__(self, mpv, on_pos):
        self._mpv, self._on_pos = mpv, on_pos

    def __getattr__(self, name):
        return getattr(self._mpv, name)

    def get_time_pos_async(self, callback):
        def seen(pos):
            if pos is not None:
                self._on_pos(pos)
            callback(pos)
        self._mpv.get_time_pos_async(seen)


class VoiceoverPanel(ctk.CTkFrame):
    def __init__(self, parent, app: "App"):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.videos = []
        self._media = None
        self._sel_id: str | None = None
        self._text_job = None
        self._full_job = None
        self._editor_id: str | None = None    # the cue whose text/times the editor fields show
        self._rate_cache: dict = {}
        self._models = vo.cached_models()
        self._voices = vo.cached_voices()
        self._voice_by_label: dict = {}
        self._model_by_label: dict = {}
        self._fetching = False
        self._jobs: queue.Queue = queue.Queue()     # worker -> Tk thread
        self._poll_job = None
        self._stop = threading.Event()
        self._job_kind: str | None = None           # "generate" | "render" | "record" while one runs
        # recording (engine "recorded")
        self._mics: list[str] | None = None         # None = not listed yet
        self._listing_mics = False
        self._recorder = vr.TakeRecorder()
        self._rec: dict | None = None               # {cue, take, raw, phase: count|rec|finish, step, t0}
        self._rec_job = None
        self._player = None                         # mpv process playing one take
        # synced preview (one external audio track in mpv, option B): wanted signature, built file, pending build
        self._pv_sig: str | None = None
        self._pv_path: str | None = None
        self._pv_job = None
        self._pv_building = 0
        self.session = new_session(self, vo.VoiceoverSession)
        self._build()
        self._bind_keys()
        self.poller.start()
        self._refresh_files()

    # ---- build ---------------------------------------------------------------------------------------
    def _build(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        paned = tk.PanedWindow(self, orient="horizontal", sashwidth=6, sashrelief="raised", bd=0,
                               bg=self.winfo_toplevel().cget("bg"))
        paned.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 4))
        pane = VideoPane(paned, self._on_video_change, hint="⏺ beside Start/End takes the player's current time.")
        paned.add(pane, minsize=240, width=400, stretch="always")
        self.video_menu, self.mpv_embed = pane.video_menu, pane.mpv_embed
        self.mpv_embed.log = self.app.log

        self.timeline = CueTimeline(self, on_select=self._on_timeline_select, on_seek=self._on_timeline_seek,
                                    on_cue_change=self._on_timeline_change, on_add_at=self._add_at)
        self.timeline.grid(row=1, column=0, sticky="ew", padx=10, pady=(4, 0))
        self.poller = PlayheadPoller(self.mpv_embed, self.after, self.after_cancel, self._on_playhead)
        self.nav = RangeNav(_PlayerTap(self.mpv_embed, self._on_preview_pos), self.after, self.after_cancel,
                            log=self.app.log, tag="Voiceover", on_preview_end=self.poller.resume)

        right = ctk.CTkScrollableFrame(paned, fg_color="transparent")
        right.grid_columnconfigure(0, weight=1)
        paned.add(right._parent_frame, minsize=250, width=360, stretch="always")
        self._right = right
        self._build_right(right)
        self._build_bottom()

    def _build_right(self, right):
        head = ctk.CTkFrame(right, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctk.CTkLabel(head, text="Voiceover", font=ctk.CTkFont(size=18, weight="bold")).pack(side="left")
        self.spec_menu = spec_menu(head, self._save_spec, self._load_spec, self._reset_spec)
        self.spec_menu.pack(side="right")

        self.banner = SpecBanner(right, on_keep=self._keep_spec)
        self.banner.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.banner.grid_remove()

        # source + its settings: one set per video (D21, Q1)
        # (below the cue list: set once per video, the editor needs the room above the fold at 760x520)
        ctk.CTkLabel(right, text="Voice for this video:").grid(row=5, column=0, sticky="w", pady=(10, 2))
        src = ctk.CTkFrame(right, fg_color="transparent")
        src.grid(row=6, column=0, sticky="ew")
        ctk.CTkLabel(src, text="Source:").pack(side="left", padx=(0, 8))
        self.source_menu = ctk.CTkOptionMenu(src, values=list(_SOURCES), width=170, command=self._on_source)
        self.source_menu.pack(side="left")
        self.orig_var = ctk.BooleanVar(value=bool(settings.get("voiceover_hear_original", False)))
        ctk.CTkCheckBox(src, text="Hear original", variable=self.orig_var, command=self._on_hear_original,
                        checkbox_width=18, checkbox_height=18, font=ctk.CTkFont(size=12)).pack(side="right")

        opts = ctk.CTkFrame(right, fg_color="transparent")
        opts.grid(row=7, column=0, sticky="ew", pady=(4, 0))
        self.el_opts = opts
        opts.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(opts, text="Voice:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.voice_menu = ctk.CTkOptionMenu(opts, values=[_NO_VOICES], dynamic_resizing=False,
                                            command=self._on_voice)
        self.voice_menu.grid(row=0, column=1, sticky="ew")
        self.fetch_btn = ctk.CTkButton(opts, text="↻", width=28, command=self._fetch_lists)
        self.fetch_btn.grid(row=0, column=2, padx=(4, 0))
        Tooltip(self.fetch_btn, "Fetch voices and models from ElevenLabs")
        ctk.CTkLabel(opts, text="Model:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(4, 0))
        self.model_menu = ctk.CTkOptionMenu(opts, values=["-"], dynamic_resizing=False, command=self._on_model)
        self.model_menu.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(4, 0))
        row = ctk.CTkFrame(opts, fg_color="transparent")
        row.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        ctk.CTkLabel(row, text="Speed:").pack(side="left", padx=(0, 8))
        self.speed_menu = ctk.CTkOptionMenu(row, values=list(_SPEEDS), width=76, command=self._on_speed)
        self.speed_menu.pack(side="left")
        self._build_rec_opts(right)

        # the selected cue
        ed = ctk.CTkFrame(right)
        ed.grid(row=2, column=0, sticky="ew")
        ed.grid_columnconfigure(1, weight=1)
        self.editor = ed
        top = ctk.CTkFrame(ed, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=4, sticky="ew", padx=8, pady=(6, 4))
        self.cue_title = ctk.CTkLabel(top, text="", font=ctk.CTkFont(weight="bold"))
        self.cue_title.pack(side="left")
        make_delete_button(top, self._delete_selected).pack(side="right")
        add = ctk.CTkButton(top, text="+ Add", width=60, command=self._add_at_playhead)
        add.pack(side="right", padx=(0, 6))
        Tooltip(add, "New cue at the playhead (M)")

        self.start_entry = self._time_row(ed, 1, "Start", "start")
        ctk.CTkButton(ed, text="▶", width=28, command=self._play_cue).grid(row=1, column=3, padx=(2, 8))
        self.end_entry = self._time_row(ed, 2, "End", "end")
        clear = ctk.CTkButton(ed, text="✕", width=28, fg_color="transparent", text_color="gray60",
                              command=self._clear_end)
        clear.grid(row=2, column=3, padx=(2, 8))
        Tooltip(clear, "Clear End: the slot runs to the next cue again")
        self.slot_label = ctk.CTkLabel(ed, text="", font=ctk.CTkFont(size=11), text_color="gray60", anchor="w")
        self.slot_label.grid(row=8, column=0, columnspan=4, sticky="w", padx=8, pady=(0, 6))  # secondary: under the budget

        self.text_box = ctk.CTkTextbox(ed, height=80, wrap="word")
        self.text_box.grid(row=4, column=0, columnspan=4, sticky="ew", padx=8, pady=(6, 0))
        inner = self.text_box._textbox
        inner.bind("<KeyRelease>", self._on_text_key, add="+")
        inner.bind("<<Paste>>", lambda e: self.after(1, self._on_text_key), add="+")
        inner.bind("<<Cut>>", lambda e: self.after(1, self._on_text_key), add="+")
        inner.bind("<FocusOut>", lambda e: self._commit_text(), add="+")
        inner.bind("<Control-Up>", lambda e: self._step(-1), add="+")
        inner.bind("<Control-Down>", lambda e: self._step(1), add="+")
        inner.bind("<MouseWheel>", lambda e: self._wheel(inner, e))

        # budget directly under the text (the eyes stay on the text)
        self.budget_bar = ctk.CTkProgressBar(ed, height=8)
        self.budget_bar.grid(row=5, column=0, columnspan=4, sticky="ew", padx=8, pady=(6, 2))
        self.budget_bar.set(0)
        self.budget_words = ctk.CTkLabel(ed, text="", anchor="w", font=ctk.CTkFont(weight="bold"))
        self.budget_words.grid(row=6, column=0, columnspan=2, sticky="w", padx=8)
        self.gen_cue_btn = ctk.CTkButton(ed, text="Generate", width=74, height=24, fg_color="transparent",
                                         border_width=1, command=self._cue_action)
        self.gen_cue_btn.grid(row=6, column=2, columnspan=2, sticky="e", padx=8, pady=(2, 0))
        self._gen_tip = Tooltip(self.gen_cue_btn, "Generate this cue's voice (ElevenLabs)")
        self.budget_secs = ctk.CTkLabel(ed, text="", anchor="w", font=ctk.CTkFont(size=11), text_color="gray60",
                                        wraplength=320, justify="left")
        self.budget_secs.grid(row=7, column=0, columnspan=4, sticky="w", padx=8)

        # recorded engine: the live recording line and the cue's takes (hidden for ElevenLabs)
        self.rec_label = ctk.CTkLabel(ed, text="", anchor="w", font=ctk.CTkFont(size=13, weight="bold"))
        self.rec_label.grid(row=9, column=0, columnspan=4, sticky="w", padx=8)
        takes = ctk.CTkFrame(ed, fg_color="transparent")
        takes.grid(row=10, column=0, columnspan=4, sticky="ew", padx=8, pady=(0, 2))
        self.takes_row = takes
        self.take_label = ctk.CTkLabel(takes, text="", anchor="w", font=ctk.CTkFont(size=12))
        self.take_label.pack(side="left")
        self.take_del_btn = ctk.CTkButton(takes, text="✕", width=26, height=24, fg_color="transparent",
                                          text_color="gray60", command=self._delete_take)
        self.take_del_btn.pack(side="right")
        Tooltip(self.take_del_btn, "Delete this take (the file is removed)")
        self.take_play_btn = ctk.CTkButton(takes, text="▶", width=26, height=24, command=self._play_take)
        self.take_play_btn.pack(side="right", padx=(2, 0))
        Tooltip(self.take_play_btn, "Hear this take alone (press again to stop)")
        self.take_next_btn = ctk.CTkButton(takes, text="▷", width=26, height=24, fg_color="transparent",
                                           border_width=1, command=lambda: self._step_take(1))
        self.take_next_btn.pack(side="right", padx=(2, 0))
        Tooltip(self.take_next_btn, "Next take")
        self.take_prev_btn = ctk.CTkButton(takes, text="◁", width=26, height=24, fg_color="transparent",
                                           border_width=1, command=lambda: self._step_take(-1))
        self.take_prev_btn.pack(side="right", padx=(2, 0))
        Tooltip(self.take_prev_btn, "Previous take")
        self.advice_label = ctk.CTkLabel(ed, text="", anchor="w", font=ctk.CTkFont(size=11), text_color="#f59e0b",
                                         wraplength=320, justify="left")
        self.advice_label.grid(row=11, column=0, columnspan=4, sticky="w", padx=8, pady=(0, 4))

        # all cues
        ctk.CTkLabel(right, text="Cues:").grid(row=3, column=0, sticky="w", pady=(10, 2))
        tf = ctk.CTkFrame(right, fg_color="transparent")
        tf.grid(row=4, column=0, sticky="ew")
        tf.grid_columnconfigure(0, weight=1)
        self._style_tree()
        cols = ("num", "start", "slot", "budget", "status", "text")
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", height=8, selectmode="browse",
                                 style="Vo.Treeview")
        for col, title, width, stretch in (("num", "#", 30, False), ("start", "Start", 58, False),
                                           ("slot", "Slot", 44, False), ("budget", "Budget", 92, False),
                                           ("status", "Status", 96, False), ("text", "Text", 160, True)):
            self.tree.heading(col, text=title, anchor="w")
            self.tree.column(col, width=width, minwidth=24, stretch=stretch, anchor="w")
        for level, colour in (("over", "#fca5a5"), ("tight", "#fcd34d"), ("no_slot", "#a8a29e")):
            self.tree.tag_configure(level, foreground=colour)
        self.tree.grid(row=0, column=0, sticky="ew")
        sb = ctk.CTkScrollbar(tf, command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<MouseWheel>", lambda e: self._wheel(self.tree, e))

        ctk.CTkLabel(right, text=_KEYS_HINT, font=ctk.CTkFont(size=11), text_color="gray60", wraplength=330,
                     justify="left", anchor="w").grid(row=9, column=0, sticky="w", pady=(6, 0))

    def _time_row(self, parent, row: int, label: str, field: str) -> ctk.CTkEntry:
        ctk.CTkLabel(parent, text=label, width=40, anchor="w").grid(row=row, column=0, sticky="w", padx=(8, 4))
        entry = ctk.CTkEntry(parent, placeholder_text="optional" if field == "end" else "")
        entry.grid(row=row, column=1, sticky="ew", pady=2)
        entry.bind("<Return>", lambda e: self._commit_time(field, seek=True))
        entry.bind("<FocusOut>", lambda e: self._commit_time(field))
        cap = ctk.CTkButton(parent, text="⏺", width=28, command=lambda: self._capture(field))
        cap.grid(row=row, column=2, padx=(4, 0))
        Tooltip(cap, f"Take the player's current time as {label}")
        return entry

    def _style_tree(self):
        style = ttk.Style(self)
        if style.theme_use() != "clam":
            style.theme_use("clam")       # the native Windows theme ignores row colours; only this tree uses ttk
        style.configure("Vo.Treeview", background="#242424", fieldbackground="#242424", foreground="#e5e5e5",
                        rowheight=22, borderwidth=0, font=("Segoe UI", 9))
        style.configure("Vo.Treeview.Heading", background="#333333", foreground="#d4d4d4", relief="flat",
                        font=("Segoe UI", 9, "bold"))
        style.map("Vo.Treeview", background=[("selected", "#1d4ed8")], foreground=[("selected", "#ffffff")])
        style.map("Vo.Treeview.Heading", background=[("active", "#3f3f3f")])

    def _build_bottom(self):
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", padx=10, pady=(4, 10))
        bar.grid_columnconfigure(0, weight=1)
        self.summary_label = ctk.CTkLabel(bar, text="", anchor="w")
        self.summary_label.grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(bar, text="Fit cue", width=64, fg_color="transparent", border_width=1,
                      command=self._fit_cue).grid(row=0, column=1, padx=(6, 0))
        ctk.CTkButton(bar, text="Full", width=48, fg_color="transparent", border_width=1,
                      command=self.timeline.zoom_full).grid(row=0, column=2, padx=(4, 0))
        self.generate_btn = ctk.CTkButton(bar, text="Generate changed", width=128, fg_color="transparent",
                                          border_width=1, command=self._bulk_action)
        self.generate_btn.grid(row=0, column=3, padx=(10, 0))
        self._bulk_tip = Tooltip(self.generate_btn,
                                 "Generate every cue whose text changed (asks first when it is more than one)")
        self.render_btn = ctk.CTkButton(bar, text="Render", width=80, command=self._render)
        self.render_btn.grid(row=0, column=4, padx=(6, 0))

    # ---- keys / wheel ----------------------------------------------------------------------------------
    def _bind_keys(self):
        bind = lambda seq, fn: tk.Misc.bind_all(self, seq, fn)   # CTk widgets refuse bind_all; Tk itself is fine
        bind("<KeyPress-m>", self._on_key_m)
        bind("<KeyPress-r>", self._on_key_r)
        bind("<Control-Up>", lambda e: self._on_key_step(e, -1))
        bind("<Control-Down>", lambda e: self._on_key_step(e, 1))

    def _typing(self) -> bool:
        try:
            return isinstance(self.focus_get(), (tk.Entry, tk.Text, ttk.Entry))
        except (KeyError, tk.TclError):
            return False

    def _on_key_m(self, event):
        if not self.winfo_exists() or self._typing():
            return None
        self._add_at_playhead()
        return "break"

    def _on_key_r(self, event):
        if not self.winfo_exists() or self._typing() or not self._recorded():
            return None
        self._toggle_record()
        return "break"

    def _on_key_step(self, event, delta: int):
        if not self.winfo_exists() or self._typing():
            return None          # inside the text box its own binding handles it
        return self._step(delta)

    @staticmethod
    def _wheel(widget, event):
        """Scroll this widget only: the surrounding CTkScrollableFrame would scroll too (it binds the wheel
        for every child), and a list that moves under the pointer together with the page is unusable."""
        widget.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    # ---- video ----------------------------------------------------------------------------------------
    def _refresh_files(self):
        project_dir = self.app.project.project_dir
        self.videos = list_videos(project_dir) if project_dir else []
        self.video_menu.configure(values=[v.name for v in self.videos] or ["(no videos found)"])
        self.video_menu.set(self.app.preferred_video(self.videos))
        self._on_video_change()

    def _current_video(self):
        name = self.video_menu.get()
        media = next((v for v in self.videos if v.name == name), None)
        if media:
            self.app.selected_video = media.path
        return media

    def _on_video_change(self):
        self.nav.stop()
        self._commit_text()                     # typing belongs to the video being left
        media = self._current_video()
        if not self.session.switch_video(media.path if media else None):
            # generate / render running: put the dropdown back, nothing else changes
            cur = self.session.video
            self.video_menu.set(os.path.basename(cur) if cur else "(no videos found)")
            if cur:
                self.app.selected_video = cur
            self.app.log(f"{TAG} Wait until {self._job_kind or 'the job'} finishes (or Stop it) to switch video.")
            return
        self._media = media
        self._pv_sig = self._pv_path = None
        self._cancel_preview()
        cues = self.session.spec["cues"]
        self._sel_id = cues[0]["id"] if cues else None
        self.timeline.set_fps(None)
        self.timeline.zoom_full()
        with self.session.applying():
            self._sync_widgets()
        if media:
            fp = specmod.fingerprint(media.path, media.duration, media.width, media.height)
            if fp:
                self.session.apply_probe(self.session.generation, fp)
            self._probe_fps(media.path, self.session.generation)
            self.mpv_embed.set_aspect(media.width, media.height)
            try:
                self.mpv_embed.load(media.path, mute=not self.orig_var.get())
            except OSError as e:
                self.app.log(f"{TAG} Failed to start mpv preview: {e}")
            self._apply_audio()                 # the new player gets the preview track (if already built)
            self.poller.jumped(0.0)
        else:
            self.mpv_embed.stop()
        self._show_issues()
        self._recover_leftovers()

    def _probe_fps(self, path: str, generation: int):
        def work():
            fps = tg.parse_fps(video_fps(path))
            try:
                self.after(0, lambda: generation == self.session.generation and self.timeline.set_fps(fps))
            except (tk.TclError, RuntimeError):
                pass                            # panel gone
        threading.Thread(target=work, daemon=True).start()

    def _total(self) -> float:
        return self._media.duration if self._media else 0.0

    def _video(self) -> str | None:
        return self.session.video

    def _rate(self) -> float:
        key = vo.rate_key(self.session.spec)
        if key not in self._rate_cache:
            self._rate_cache[key] = vo.get_rate(*key)
        return self._rate_cache[key]

    # ---- spec -> widgets ------------------------------------------------------------------------------
    def _sync_widgets(self):
        """spec -> widgets. Call inside `session.applying()`."""
        self._fill_voice_menu()
        self._fill_model_menu()
        self._sync_source()
        speed = f"{(self.session.spec.get('voice_settings') or {}).get('speed', 1.0):.2f}"
        self.speed_menu.configure(values=sorted(set(_SPEEDS) | {speed}))
        self.speed_menu.set(speed)
        if vo.cue_index(self.session.spec["cues"], self._sel_id) is None:
            cues = self.session.spec["cues"]
            self._sel_id = cues[0]["id"] if cues else None
        self._load_editor()
        self._refresh_views()

    def _fill_voice_menu(self):
        labels, self._voice_by_label = [], {}
        for v in self._voices:
            label = vo.voice_label(v)
            if label in self._voice_by_label:
                label = f"{label} ({v.voice_id[:6]})"
            labels.append(label)
            self._voice_by_label[label] = v
        vid = self.session.spec.get("voice_id", "")
        current = next((lab for lab, v in self._voice_by_label.items() if v.voice_id == vid), None)
        if vid and current is None:            # a voice no longer listed (or never fetched): show, don't drop
            current = f"{self.session.spec.get('voice_name') or vid} (saved)"
            labels.insert(0, current)
            self._voice_by_label[current] = vo.VoiceInfo(vid, self.session.spec.get("voice_name") or vid)
        self.voice_menu.configure(values=labels + [_ENTER_ID])
        self.voice_menu.set(current or ("Choose a voice" if labels else _NO_VOICES))

    def _fill_model_menu(self):
        self._model_by_label = {}
        for m in self._models:
            self._model_by_label[m.name if m.name not in self._model_by_label else f"{m.name} ({m.model_id})"] = m
        mid = self.session.spec.get("model_id", vo.DEFAULT_MODEL)
        current = next((lab for lab, m in self._model_by_label.items() if m.model_id == mid), None)
        if current is None:                   # not in the fetched list: still shown (and by name when known)
            known = vo.model_info(mid, list(vo.FALLBACK_MODELS))
            current = known.name if known.name not in self._model_by_label else mid
            self._model_by_label[current] = known
        self.model_menu.configure(values=list(self._model_by_label))
        self.model_menu.set(current)

    def _selected(self) -> tuple[int | None, dict | None]:
        cues = self.session.spec["cues"]
        i = vo.cue_index(cues, self._sel_id)
        return (i, cues[i]) if i is not None else (None, None)

    @staticmethod
    def _set_entry(entry: ctk.CTkEntry, text: str):
        state = entry.cget("state")
        entry.configure(state="normal")
        entry.delete(0, "end")
        if text:
            entry.insert(0, text)
        entry.configure(state=state)

    def _load_editor(self):
        """The selected cue into the fields (only on selection / sync, never while the user types in them)."""
        i, c = self._selected()
        self._editor_id = c["id"] if c else None
        state = "normal" if c is not None else "disabled"
        for e in (self.start_entry, self.end_entry):
            e.configure(state="normal")
        self._set_entry(self.start_entry, c["start"] if c else "")
        self._set_entry(self.end_entry, c["end"] if c else "")
        for e in (self.start_entry, self.end_entry):
            e.configure(state=state)
        self.text_box.configure(state="normal")
        self.text_box.delete("1.0", "end")
        if c:
            self.text_box.insert("1.0", c.get("text", ""))
        self.text_box.configure(state=state)
        self.text_box._textbox.edit_reset()

    def _refresh_views(self):
        self._cancel_full()
        spec, video, total, rate = self.session.spec, self._video(), self._total(), self._rate()
        rows = vo.cue_rows(spec, video, total, rate)
        self._refresh_tree(rows)
        i, _ = self._selected()
        self.timeline.set_cues(spec, video, total, rate, selected_cue=i)
        self._show_budget()
        self.summary_label.configure(text=vo.summary(spec, video, total, rate, rows) if video else "No video selected")
        self._schedule_preview()

    def _refresh_one(self, cue_id: str):
        """Typing changes one cue's text: its row and the budget now, the rest (timeline block length, summary,
        validation) once typing pauses. A full refresh costs ~200 ms with 500 cues, measured."""
        i = vo.cue_index(self.session.spec["cues"], cue_id)
        if i is not None and self.tree.exists(cue_id):
            r = vo.cue_row(self.session.spec, i, self._video(), self._total(), self._rate())
            self.tree.item(cue_id, values=self._row_values(r), tags=(r.level,))
        self._show_budget()
        self._cancel_full()
        self._full_job = self.after(_FULL_REFRESH_MS, self._full_refresh)

    def _cancel_full(self):
        if self._full_job is not None:
            try:
                self.after_cancel(self._full_job)
            except tk.TclError:
                pass
            self._full_job = None

    def _full_refresh(self):
        self._full_job = None
        self.session.revalidate()
        self._show_issues()
        self._refresh_views()

    def _refresh_tree(self, rows):
        """Programmatic selection_set also fires <<TreeviewSelect>> (later, from the queue); the handler reads the
        tree's CURRENT selection and ignores it when it is already the selected cue, so no guard flag is needed."""
        ids = [c["id"] for c in self.session.spec["cues"]]
        if list(self.tree.get_children()) != ids:
            self.tree.delete(*self.tree.get_children())
            for cid, r in zip(ids, rows):
                self.tree.insert("", "end", iid=cid, values=self._row_values(r), tags=(r.level,))
        else:
            for cid, r in zip(ids, rows):
                values = self._row_values(r)
                if tuple(str(v) for v in self.tree.item(cid, "values")) != tuple(str(v) for v in values):
                    self.tree.item(cid, values=values, tags=(r.level,))
        if self._sel_id in ids:
            if self.tree.selection() != (self._sel_id,):
                self.tree.selection_set(self._sel_id)
            self.tree.see(self._sel_id)
        elif self.tree.selection():
            self.tree.selection_remove(*self.tree.selection())

    @staticmethod
    def _row_values(r: vo.CueRow) -> tuple:
        return (r.number, r.start, r.slot, r.budget, r.status, r.text)

    def _show_budget(self):
        i, c = self._selected()
        n = len(self.session.spec["cues"])
        if c is None:
            self.cue_title.configure(text="No cue - press M or + Add" if self._video() else "No video")
            self.slot_label.configure(text="")
            self.budget_bar.set(0)
            self.budget_words.configure(text="")
            self.budget_secs.configure(text="")
            self._show_takes()
            return
        self.cue_title.configure(text=f"Cue {i + 1} of {n}")
        spec = self.session.spec
        b = vo.cue_budget(spec, i, self._video(), self._total(), self._rate())
        slot = vo.cue_slot(spec["cues"], i, self._total(), spec.get("breath", vo.DEFAULT_BREATH))
        if slot is None:
            self.slot_label.configure(text="Slot: start is not a valid time")
        else:
            how = "End set" if c.get("end") and vo.time_or_none(c["end"]) else "until the next cue"
            self.slot_label.configure(text=f"Slot {vo.short_time(slot[0])} → {vo.short_time(slot[1])} "
                                           f"({slot[1] - slot[0]:.1f} s, {how})")
        colour = _LEVEL_COLOURS.get(b.status, "gray50")
        self.budget_bar.configure(progress_color=colour)
        self.budget_bar.set(min(b.ratio, 1.0) if b.ratio is not None else 0)
        if b.allowed_words is None:
            words = f"{b.words} words · no slot"
        else:
            words = f"{b.words} / {b.allowed_words} words"
            if b.status == "over":
                words += f" · {b.over_words} over"
            elif b.status == "tight":
                words += " · tight"
            elif b.status == "ok":
                words += " · fits"
        self.budget_words.configure(text=words, text_color=colour if b.status in _LEVEL_COLOURS else "gray70")
        secs = f"≈ {b.seconds:.1f} s"
        if b.slot is not None:
            secs += f" of {b.slot:.1f} s"
        if self._recorded():
            secs += f" · {'take' if b.measured else 'estimate at your pace'}"
        else:
            secs += f" · {'measured' if b.measured else 'estimate'} · {b.chars} chars"
            limit = vo.model_info(spec.get("model_id", ""), self._models).max_chars
            if limit and b.chars > limit:
                secs += f" · over this model's limit of {limit} chars"
        self.budget_secs.configure(text=secs)
        self._show_takes()

    # ---- widgets -> spec ------------------------------------------------------------------------------
    def _update_cues(self, cues: list[dict]):
        if self.session.video is None:
            return
        self.session.update(cues=cues)
        self.session.revalidate()
        self._show_issues()
        self._refresh_views()

    def _on_text_key(self, event=None):
        if self._text_job is not None:
            self.after_cancel(self._text_job)
        self._text_job = self.after(_TEXT_DEBOUNCE_MS, self._commit_text)

    def _commit_text(self):
        if self._text_job is not None:
            try:
                self.after_cancel(self._text_job)
            except tk.TclError:
                pass
            self._text_job = None
        i, c = self._selected()
        if c is None or c["id"] != self._editor_id:
            return                             # the box shows another cue (or none): never write it across
        try:
            text = self.text_box.get("1.0", "end-1c")
        except tk.TclError:
            return
        if text != c.get("text", "") and self.session.video is not None:
            self.session.update(cues=vo.with_cue(self.session.spec["cues"], c["id"], text=text))
            self._refresh_one(c["id"])

    def _commit_time(self, field: str, seek: bool = False):
        i, c = self._selected()
        if c is None or c["id"] != self._editor_id:
            return
        entry = self.start_entry if field == "start" else self.end_entry
        value = entry.get().strip()
        if value != c.get(field, ""):
            self._update_cues(vo.with_cue(self.session.spec["cues"], c["id"], **{field: value}))
        if seek:
            t = vo.time_or_none(value)
            if t is not None:
                self._goto(t)

    def _clear_end(self):
        self._set_entry(self.end_entry, "")
        self._commit_time("end")

    def _capture(self, field: str):
        i, c = self._selected()
        if c is None:
            self.app.log(f"{TAG} Select or add a cue first.")
            return
        if not self.mpv_embed.is_running():
            self.app.log(f"{TAG} mpv preview is not running.")
            return
        cid = c["id"]

        def got(seconds):
            if seconds is None:
                self.app.log(f"{TAG} Could not read the player position - try again.")
                return
            if vo.cue_index(self.session.spec["cues"], cid) is None:
                return
            self._update_cues(vo.with_cue(self.session.spec["cues"], cid, **{field: vo.fmt_time(seconds)}))
            if cid == self._sel_id:
                self._set_entry(self.start_entry if field == "start" else self.end_entry,
                                self._selected()[1][field])
        self.mpv_embed.get_time_pos_async(got)

    # ---- cues: select / add / delete --------------------------------------------------------------------
    def _select(self, cue_id: str | None, seek: bool = True, reveal: bool = True):
        if cue_id != self._sel_id:
            self._commit_text()
        self._sel_id = cue_id
        self._load_editor()
        i, c = self._selected()
        self.timeline.select_cue(i, reveal)
        self._refresh_tree(vo.cue_rows(self.session.spec, self._video(), self._total(), self._rate()))
        self._show_budget()
        if seek and c is not None:
            t = vo.time_or_none(c.get("start", ""))
            if t is not None:
                self._goto(t)

    def _step(self, delta: int):
        cues = self.session.spec["cues"]
        if not cues:
            return "break"
        i, _ = self._selected()
        j = 0 if i is None else min(max(i + delta, 0), len(cues) - 1)
        self._select(cues[j]["id"])
        return "break"

    def _add_at_playhead(self):
        if self.session.video is None:
            self.app.log(f"{TAG} No video selected.")
            return
        if not self.mpv_embed.is_running():
            self._add_at(self.timeline.playhead or 0.0)
            return
        self.mpv_embed.get_time_pos_async(
            lambda pos: self._add_at(pos if pos is not None else (self.timeline.playhead or 0.0)))

    def _add_at(self, seconds: float):
        if self.session.video is None:
            return
        self._commit_text()
        try:
            cues, cid = vo.add_cue_at(self.session.spec["cues"], seconds)
        except ValueError as e:
            self.app.log(f"{TAG} {e}")
            return
        self._sel_id = cid
        self._update_cues(cues)
        self._load_editor()
        self.timeline.select_cue(vo.cue_index(self.session.spec["cues"], cid))
        self.text_box.focus_set()

    def _delete_selected(self):
        i, c = self._selected()
        if c is None:
            return
        if (c.get("text") or "").strip() and not confirm_delete(
                "Delete cue", f"Delete cue {i + 1} and its text?", parent=self):
            return
        cues = vo.without_cue(self.session.spec["cues"], c["id"])
        self._sel_id = cues[min(i, len(cues) - 1)]["id"] if cues else None
        self._update_cues(cues)
        self._load_editor()

    def _on_tree_select(self, event=None):
        """<<TreeviewSelect>> comes from the event queue: it can arrive after the panel was destroyed."""
        try:
            sel = self.tree.selection()
            if sel and sel[0] != self._sel_id:
                self._select(sel[0])
        except tk.TclError:
            pass

    def _fit_cue(self):
        i, _ = self._selected()
        if i is not None:
            self.timeline.fit_cue(i)

    # ---- timeline ---------------------------------------------------------------------------------------
    def _on_timeline_select(self, cue_index: int):
        cues = self.session.spec["cues"]
        if 0 <= cue_index < len(cues) and cues[cue_index]["id"] != self._sel_id:
            self._commit_text()
            self._sel_id = cues[cue_index]["id"]
            self._load_editor()
            self._refresh_tree(vo.cue_rows(self.session.spec, self._video(), self._total(), self._rate()))
            self._show_budget()

    def _on_timeline_seek(self, seconds: float, final: bool):
        self.poller.jumped(seconds)
        if final:
            self.nav.goto(seconds)
        else:
            self.nav.scrub(seconds)

    def _on_timeline_change(self, cue_index: int, start: str, end: str, final: bool):
        cues = self.session.spec["cues"]
        if not 0 <= cue_index < len(cues):
            return
        cid = cues[cue_index]["id"]
        if not final:                          # view only while dragging; the spec is written once on release
            if cid == self._sel_id:
                self._set_entry(self.start_entry, start)
                if end:
                    self._set_entry(self.end_entry, end)
            return
        self._sel_id = cid
        self._update_cues(vo.with_cue(cues, cid, start=start, end=end))
        self._load_editor()

    def _on_playhead(self, seconds):
        self.timeline.set_playhead(seconds)

    def _on_preview_pos(self, seconds: float):
        try:
            self.timeline.set_playhead(seconds)
        except tk.TclError:
            pass

    def _goto(self, seconds: float):
        self.poller.jumped(seconds)
        self.nav.goto(seconds)

    def _play_cue(self):
        """The cue's slot, with the voiceover preview track (or the original audio with 'Hear original')."""
        i, c = self._selected()
        if c is None:
            return
        spec = self.session.spec
        slot = vo.cue_slot(spec["cues"], i, self._total(), spec.get("breath", vo.DEFAULT_BREATH))
        if slot is None or slot[1] <= slot[0]:
            self.app.log(f"{TAG} Cue {i + 1}: no slot to play (check its Start).")
            return
        self.poller.suspend()
        self.nav.preview(vo.fmt_time(slot[0]), vo.fmt_time(slot[1]), duration=self._total())
        if not self.nav.previewing:
            self.poller.resume()

    # ---- voice / model / speed -----------------------------------------------------------------------------
    def _on_voice(self, label: str):
        if label == _ENTER_ID:
            self._enter_voice_id()
            return
        v = self._voice_by_label.get(label)
        if v is None:
            return
        self.session.update(voice_id=v.voice_id, voice_name=v.name)
        self._settings_changed()

    def _ask_voice_id(self) -> str | None:
        return ctk.CTkInputDialog(title="Voice ID", text="ElevenLabs voice ID\n(Voices -> a voice -> ... -> Copy voice ID):"
                                  ).get_input()

    def _ask_voice_name(self) -> str | None:
        return ctk.CTkInputDialog(title="Voice name", text="A name for this voice (optional):").get_input()

    def _enter_voice_id(self):
        """For a key that may not list voices (voices_read missing), or a voice that is not in the list."""
        vid = (self._ask_voice_id() or "").strip()
        if vid and not vo.valid_voice_id(vid):
            self.app.log(f"{TAG} '{vid[:60]}' does not look like a voice ID (letters and digits only).")
            vid = ""
        if vid:
            known = next((v for v in self._voices if v.voice_id == vid), None)
            if known is None:                  # remember it by name, like the user's "Rangga" (category "saved")
                name = (self._ask_voice_name() or "").strip() or vid
                known = vo.VoiceInfo(vid, name, "saved")
                self._voices = self._voices + [known]
                vo.store_voices(self._voices)
            if self.session.video is not None:
                self.session.update(voice_id=vid, voice_name=known.name)
                self._settings_changed()
        with self.session.applying():
            self._fill_voice_menu()            # the menu shows "Enter voice ID..." until refilled

    def _on_model(self, label: str):
        m = self._model_by_label.get(label)
        if m is None:
            return
        self.session.update(model_id=m.model_id)
        self._settings_changed()

    def _on_speed(self, value: str):
        try:
            speed = float(value)
        except ValueError:
            return
        vs = dict(self.session.spec.get("voice_settings") or vo.DEFAULT_VOICE_SETTINGS)
        vs["speed"] = speed
        self.session.update(voice_settings=vs)
        self._settings_changed()

    def _settings_changed(self):
        """Voice / model / speed change the hash of every clip (stale, never regenerated by themselves) and the
        calibrated words/s."""
        self.session.revalidate()
        self._show_issues()
        self._refresh_views()

    def _on_hear_original(self):
        settings.set("voiceover_hear_original", self.orig_var.get())
        self._apply_audio()

    # ---- synced preview (option B) -------------------------------------------------------------------------------
    def _schedule_preview(self):
        """Called after every refresh: when the current clips or their starts changed, rebuild the preview file a
        moment later in a thread (a file that already exists is used at once)."""
        video, total = self.session.video, self._total()
        placements = vo.mix_plan(self.session.spec, video, total).placements if video and total > 0 else []
        sig = vo.preview_signature(placements, total)
        if sig == self._pv_sig:
            return
        self._pv_sig = sig
        self._cancel_preview()
        if sig is None:
            self._pv_path = None
            self._apply_audio()
            return
        path = vo.preview_file(video, sig)
        if os.path.isfile(path):
            self._preview_ready(path)
            return
        gen = self.session.generation
        self._pv_job = self.after(_PREVIEW_DELAY_MS, lambda: self._build_preview(gen, sig, video, placements, total))

    def _cancel_preview(self):
        if self._pv_job is not None:
            try:
                self.after_cancel(self._pv_job)
            except tk.TclError:
                pass
            self._pv_job = None

    def _build_preview(self, gen: int, sig: str, video: str, placements, total: float):
        self._pv_job = None
        self._pv_building += 1
        jobs = self._jobs

        def work():
            path = err = None
            try:
                path = vo.build_preview(video, placements, total)
            except vo.VoiceoverError as exc:
                err = str(exc)
            jobs.put(("preview", gen, sig, path, err))
        threading.Thread(target=work, daemon=True).start()
        self._ensure_polling()

    def _preview_built(self, gen: int, sig: str, path: str | None, err: str | None):
        self._pv_building -= 1
        if gen != self.session.generation or sig != self._pv_sig:
            return                              # another video / the clips changed again meanwhile
        if err:
            self.app.log(f"{TAG} {err}")
            return
        self._preview_ready(path)

    def _preview_ready(self, path: str):
        self._pv_path = path
        self._apply_audio()
        vo.clean_previews(self.session.video, keep=path)

    def _apply_audio(self):
        """Hear original -> the video's own track; else the voiceover preview track; nothing generated -> muted."""
        self.mpv_embed.set_voiceover_audio(self._pv_path, self.orig_var.get())

    def _fetch_lists(self):
        if self._fetching:
            return
        key = vo.api_key()
        if not key:
            self.app.log(f"{TAG} {vo.MISSING_KEY}")
            return
        self._fetching = True
        self.fetch_btn.configure(state="disabled")
        self.app.log(f"{TAG} Fetching voices and models from ElevenLabs...")

        def work():
            voices = models = None
            errs, hint = [], False
            client = vo.ElevenLabsClient(key)
            for what in ("voices", "models"):       # one may be allowed for this key and the other not
                try:
                    if what == "voices":
                        voices = client.list_voices()
                    else:
                        models = client.list_models()
                except vo.VoiceoverError as e:
                    errs.append(str(e))
                    hint = hint or vo.needs_permission(e)
            if hint:
                errs.append(vo.PERMISSION_HINT)
            self._jobs.put(("lists", voices, models, "\n".join(errs) or None))
        threading.Thread(target=work, daemon=True).start()
        self._ensure_polling()

    def _lists_fetched(self, voices, models, err):
        self._fetching = False
        try:
            self.fetch_btn.configure(state="disabled" if self.session.running else "normal")
        except tk.TclError:
            return
        if voices is not None:
            ids = {v.voice_id for v in voices}         # voices entered by ID stay, unless the list has them
            self._voices = voices + [v for v in self._voices if v.category == "saved" and v.voice_id not in ids]
            vo.store_voices(self._voices)
        if models:
            self._models = models
            vo.store_models(models)
        if err:
            for line in err.splitlines():
                self.app.log(f"{TAG} {line}")
        if voices is not None or models:
            self.app.log(f"{TAG} {len(voices or [])} voices, {len(models or [])} models.")
        with self.session.applying():
            self._fill_voice_menu()
            self._fill_model_menu()
        self._refresh_views()

    # ---- source: ElevenLabs / Recorded ----------------------------------------------------------------------
    def _build_rec_opts(self, right):
        rec = ctk.CTkFrame(right, fg_color="transparent")
        rec.grid(row=7, column=0, sticky="ew", pady=(4, 0))
        rec.grid_columnconfigure(1, weight=1)
        self.rec_opts = rec
        ctk.CTkLabel(rec, text="Mic:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.mic_menu = ctk.CTkOptionMenu(rec, values=[_NO_MICS], dynamic_resizing=False, command=self._on_mic)
        self.mic_menu.grid(row=0, column=1, sticky="ew")
        self.mic_btn = ctk.CTkButton(rec, text="↻", width=28, command=self._list_mics)
        self.mic_btn.grid(row=0, column=2, padx=(4, 0))
        Tooltip(self.mic_btn, "Look for microphones again")
        row = ctk.CTkFrame(rec, fg_color="transparent")
        row.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        ctk.CTkLabel(row, text="Clean:").pack(side="left", padx=(0, 8))
        self.clean_menu = ctk.CTkOptionMenu(row, values=list(_CLEANS), width=130, command=self._on_clean)
        self.clean_menu.pack(side="left")
        ctk.CTkLabel(row, text="Gain:").pack(side="left", padx=(10, 6))
        self.gain_menu = ctk.CTkOptionMenu(row, values=[f"+{g} dB" for g in _GAINS], width=80,
                                           command=self._on_gain)
        self.gain_menu.pack(side="left")
        self.picture_var = ctk.BooleanVar(value=bool(settings.get(_PICTURE_KEY, True)))
        ctk.CTkCheckBox(rec, text="Play the picture while recording (muted)", variable=self.picture_var,
                        command=lambda: settings.set(_PICTURE_KEY, self.picture_var.get()),
                        checkbox_width=18, checkbox_height=18, font=ctk.CTkFont(size=12)
                        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
        rec.grid_remove()

    def _recorded(self) -> bool:
        return self.session.spec.get("engine") == "recorded"

    def _sync_source(self):
        """Source menu + which settings block shows. Call inside `session.applying()`."""
        engine = self.session.spec.get("engine", vo.DEFAULT_ENGINE)
        label = next((lab for lab, e in _SOURCES.items() if e == engine), engine)
        self.source_menu.set(label)
        if engine == "recorded":
            self.el_opts.grid_remove()
            self.rec_opts.grid()
            rec = self.session.spec.get("recording") or vo.DEFAULT_RECORDING
            self.clean_menu.set(next((lab for lab, c in _CLEANS.items() if c == rec.get("clean")), "Off"))
            self.gain_menu.set(f"+{float(rec.get('gain_db', 0)):g} dB")
            self._fill_mic_menu()
            if self._mics is None:
                self._list_mics()
        else:
            self.rec_opts.grid_remove()
            self.el_opts.grid()
        self._sync_action_labels()

    def _sync_action_labels(self):
        if self._job_kind == "generate":
            return                                  # "Stop" / "Stopping..." stay
        if self._recorded():
            self.gen_cue_btn.configure(text="■ Stop" if self._job_kind == "record" else "⏺ Rec")
            self._gen_tip.text = "Record a take for this cue (R); press again to stop"
            self.generate_btn.configure(text="Record next")
            self._bulk_tip.text = "Select the next cue that has text but no take"
        else:
            self.gen_cue_btn.configure(text="Generate")
            self._gen_tip.text = "Generate this cue's voice (ElevenLabs)"
            self.generate_btn.configure(text="Generate changed")
            self._bulk_tip.text = "Generate every cue whose text changed (asks first when it is more than one)"
        self._show_takes()

    def _on_source(self, label: str):
        engine = _SOURCES.get(label)
        if engine is None or self.session.video is None or engine == self.session.spec.get("engine"):
            return
        self._commit_text()
        self.session.update(engine=engine)
        with self.session.applying():
            self._sync_source()
        self._settings_changed()

    def _on_clean(self, label: str):
        rec = dict(self.session.spec.get("recording") or vo.DEFAULT_RECORDING)
        rec["clean"] = _CLEANS.get(label, "off")
        self.session.update(recording=rec)

    def _on_gain(self, label: str):
        rec = dict(self.session.spec.get("recording") or vo.DEFAULT_RECORDING)
        try:
            rec["gain_db"] = float(label.replace("+", "").replace("dB", "").strip())
        except ValueError:
            return
        self.session.update(recording=rec)

    # ---- microphones ---------------------------------------------------------------------------------------
    def _list_mics(self):
        if self._listing_mics:
            return
        self._listing_mics = True
        self.mic_btn.configure(state="disabled")
        jobs = self._jobs

        def work():
            try:
                mics = list_microphones()
            except Exception:                       # noqa: BLE001 - no ffmpeg / dshow: an empty list says it
                mics = []
            jobs.put(("mics", mics))
        threading.Thread(target=work, daemon=True).start()
        self._ensure_polling()

    def _mics_listed(self, mics: list[str]):
        self._listing_mics = False
        self._mics = mics
        try:
            self.mic_btn.configure(state="disabled" if self.session.running else "normal")
        except tk.TclError:
            return
        saved = settings.get(_MIC_KEY, "")
        if not saved and mics:
            settings.set(_MIC_KEY, mics[0])         # one choice is still a choice; the menu shows it
        self.app.log(f"{TAG} {len(mics)} microphone(s) found." if mics else
                     f"{TAG} No microphone found (Windows Settings -> Privacy -> Microphone, or plug one in).")
        self._fill_mic_menu()

    def _fill_mic_menu(self):
        mics, saved = self._mics or [], settings.get(_MIC_KEY, "")
        labels = list(mics)
        current = saved if saved in mics else None
        if saved and current is None:
            current = f"{saved} (not found)" if self._mics is not None else saved
            labels.insert(0, current)
        self.mic_menu.configure(values=labels or [_NO_MICS])
        self.mic_menu.set(current or (_NO_MICS if self._mics is not None else "Looking for microphones..."))

    def _on_mic(self, label: str):
        if label in (self._mics or []):
            settings.set(_MIC_KEY, label)
            self.app.log(f"{TAG} Microphone: {label}")
        self._fill_mic_menu()

    def _mic(self) -> str | None:
        saved = settings.get(_MIC_KEY, "")
        return saved if saved and saved in (self._mics or []) else None

    # ---- recording -------------------------------------------------------------------------------------------
    def _cue_action(self):
        if self._recorded():
            self._toggle_record()
        else:
            self._generate_cue()

    def _bulk_action(self):
        if self._recorded() and self._job_kind != "generate":
            self._record_next()
        else:
            self._generate_changed()

    def _record_next(self):
        video = self.session.video
        if video is None:
            return
        cid = vo.next_unrecorded(self.session.spec, video, self._sel_id)
        if cid is None:
            self.app.log(f"{TAG} Every cue with text has a take.")
            return
        self._select(cid)

    def _toggle_record(self):
        if self._rec is not None:
            if self._rec["phase"] in ("count", "rec"):
                self._stop_record()
            return
        self._start_record()

    def _start_record(self):
        if self.session.running:
            return
        video = self.session.video
        i, c = self._selected()
        if video is None or c is None:
            self.app.log(f"{TAG} Select or add a cue first.")
            return
        mic = self._mic()
        if mic is None:
            self.app.log(f"{TAG} Choose a microphone first (Mic, below the cue list)"
                         + (" - the saved one is not connected." if settings.get(_MIC_KEY, "") else "."))
            return
        if not vo.can_add_take(c):
            self.app.log(f"{TAG} Cue {i + 1} has {vo.MAX_TAKES} takes - delete one first.")
            return
        self._commit_text()
        self._stop_player()
        tid = vo.next_take_id(c)
        while (os.path.exists(vr.take_path(video, vo.take_file_name(c["id"], tid)))
               or os.path.exists(vr.raw_path(video, c["id"], tid))):
            tid = f"t{int(tid[1:]) + 1}"            # a file left by a deleted cue with the same id: never overwrite
        raw = vr.raw_path(video, c["id"], tid)
        try:
            self._recorder.start(vr.dshow_input(mic), raw, log=self.app.log)
        except vr.RecordError as e:
            self.app.log(f"{TAG} {e}")
            return
        self.nav.stop()
        self.mpv_embed.set_mute(True)               # nothing from the speakers may reach the mic
        self._rec = {"cue": c["id"], "take": tid, "raw": raw, "phase": "count", "step": 0, "t0": 0.0,
                     "gen": self.session.generation}
        self.advice_label.configure(text="")
        self._set_busy("record")
        self._rec_tick()

    def _rec_tick(self):
        self._rec_job = None
        r = self._rec
        if r is None:
            return
        fail = self._recorder.failure()
        if fail:
            self._rec_failed(fail)
            return
        if r["phase"] == "count":
            if r["step"] < len(_COUNTDOWN):
                self.rec_label.configure(text=f"Recording starts in {_COUNTDOWN[r['step']]}...",
                                         text_color="#f59e0b")
                r["step"] += 1
                self._rec_job = self.after(_COUNT_MS, self._rec_tick)
                return
            r["phase"], r["t0"] = "rec", self._recorder.elapsed()
            self._rec_picture()
        spoken = self._recorder.elapsed() - r["t0"]
        slot = self._rec_slot()
        if slot is not None and slot[1] > slot[0]:
            room = slot[1] - slot[0]
            over = spoken > room
            self.rec_label.configure(text=f"● REC  {spoken:.1f} s of {room:.1f} s" + (" · over the slot" if over else ""),
                                     text_color="#ef4444" if over else "#22c55e")
        else:
            self.rec_label.configure(text=f"● REC  {spoken:.1f} s", text_color="#22c55e")
        self._rec_job = self.after(_REC_TICK_MS, self._rec_tick)

    def _rec_picture(self):
        """Q4: the cue's slot plays (muted) while the user speaks, for pacing. The take itself is placed by its
        speech onset, so the player's timing never has to match the mic."""
        if not self.picture_var.get() or not self.mpv_embed.is_running():
            return
        slot = self._rec_slot()
        if slot is None or slot[1] <= slot[0]:
            return
        self.poller.suspend()
        self.nav.preview(vo.fmt_time(slot[0]), vo.fmt_time(slot[1]), duration=self._total())
        if not self.nav.previewing:
            self.poller.resume()

    def _rec_slot(self):
        """Slot of the cue being recorded (the selection may move meanwhile; the take goes to this cue)."""
        cues = self.session.spec["cues"]
        i = vo.cue_index(cues, (self._rec or {}).get("cue"))
        return None if i is None else vo.cue_slot(cues, i, self._total(),
                                                  self.session.spec.get("breath", vo.DEFAULT_BREATH))

    def _cancel_rec_job(self):
        if self._rec_job is not None:
            try:
                self.after_cancel(self._rec_job)
            except tk.TclError:
                pass
            self._rec_job = None

    def _stop_record(self):
        r = self._rec
        self._cancel_rec_job()
        r["phase"] = "finish"
        self.nav.stop()
        self.poller.resume()
        self.gen_cue_btn.configure(state="disabled")
        self.rec_label.configure(text="Finishing the take...", text_color="gray70")
        video, spec = self.session.video, self.session.spec
        c = spec["cues"][vo.cue_index(spec["cues"], r["cue"])] if vo.cue_index(spec["cues"], r["cue"]) is not None else {}
        text, recording = c.get("text", ""), dict(spec.get("recording") or vo.DEFAULT_RECORDING)
        recorder, jobs, log = self._recorder, self._jobs, self.app.log

        def work():
            take = levels = err = None
            try:
                raw = recorder.stop()
                take, levels = vr.make_take(raw, video, r["cue"], r["take"], text, recording, log=log)
            except vr.RecordError as exc:
                err = str(exc)
            except Exception as exc:                # noqa: BLE001 - never leave the panel locked
                err = f"take failed: {exc}"
            jobs.put(("take", r["gen"], r["cue"], take, levels, err))
        threading.Thread(target=work, daemon=True).start()
        self._ensure_polling()

    def _rec_failed(self, message: str):
        self._cancel_rec_job()
        try:
            self._recorder.stop()
        except vr.RecordError:
            pass
        self._rec = None
        self.nav.stop()
        self.poller.resume()
        self._set_busy(None)
        self._apply_audio()
        self.rec_label.configure(text="")
        self.app.log(f"{TAG} Recording failed: {message}")
        self.advice_label.configure(text="Recording failed - see the log. Is the mic used by another app?")

    def _take_done(self, gen: int, cue_id: str, take: dict | None, levels, err: str | None):
        r = self._rec
        if r is not None and r.get("left", 0) > 1:     # recovering several leftovers: stay busy until the last
            r["left"] -= 1
        else:
            self._rec = None
            self._set_busy(None)
            self._apply_audio()
            self.rec_label.configure(text="")
        if err:
            self.app.log(f"{TAG} {err}")
            self.advice_label.configure(text=err.split(" - ")[0] if len(err) > 160 else err)
            return
        cues = self.session.spec["cues"]
        if gen != self.session.generation or vo.cue_index(cues, cue_id) is None:
            self.app.log(f"{TAG} The cue is gone; the take stays in {vo.rec_dir(self.session.video or '')}.")
            return
        try:
            new = vo.with_take(cues, cue_id, take)
        except ValueError as e:
            self.app.log(f"{TAG} {e}")
            return
        self.session.update(cues=new)
        c = new[vo.cue_index(new, cue_id)]
        if (c.get("text") or "").strip() and take.get("speech_end"):
            vo.update_rate(*vo.RECORDED_RATE_KEY, c["text"], take["speech_end"], 1.0)
            self._rate_cache.clear()
        self.session.revalidate()
        self._show_issues()
        self._refresh_views()
        self.advice_label.configure(text=vr.level_advice(levels) if levels is not None else "")

    def _abandon_recording(self):
        """Panel closing while recording: stop ffmpeg in the background; the raw file stays as a leftover and
        is turned into a take the next time this video is opened here."""
        self._cancel_rec_job()
        if self._rec is not None and self._rec["phase"] != "finish":
            recorder = self._recorder

            def work():
                try:
                    recorder.stop()
                except vr.RecordError:
                    pass
            threading.Thread(target=work, daemon=True).start()
        self._rec = None

    def _recover_leftovers(self):
        """Raw recordings left by a closed panel or a crash become takes of their cue (or stay, logged)."""
        video = self.session.video
        if video is None:
            return
        found = vr.leftovers(video)
        if not found:
            return
        cues = self.session.spec["cues"]
        todo = [(cid, tid, raw) for cid, tid, raw in found if vo.cue_index(cues, cid) is not None]
        for cid, tid, raw in found:
            if vo.cue_index(cues, cid) is None:
                self.app.log(f"{TAG} Unfinished recording for a cue that no longer exists: {raw}")
        if not todo:
            return
        self.app.log(f"{TAG} Finishing {len(todo)} unfinished recording(s)...")
        texts = {cid: cues[vo.cue_index(cues, cid)].get("text", "") for cid, _, _ in todo}
        recording, gen, jobs, log = dict(self.session.spec.get("recording") or {}), self.session.generation, \
            self._jobs, self.app.log

        def work():
            for cid, tid, raw in todo:
                take = levels = err = None
                try:
                    take, levels = vr.make_take(raw, video, cid, tid, texts[cid], recording, log=log)
                except Exception as exc:            # noqa: BLE001
                    err = f"Unfinished recording {os.path.basename(raw)} kept: {exc}"
                jobs.put(("take", gen, cid, take, levels, err))
        self._set_busy("record")
        self._rec = {"cue": "", "take": "", "raw": "", "phase": "finish", "step": 0, "t0": 0.0, "gen": gen,
                     "left": len(todo)}
        threading.Thread(target=work, daemon=True).start()
        self._ensure_polling()

    # ---- takes ----------------------------------------------------------------------------------------------
    def _show_takes(self):
        """The take row under the budget (Recorded only)."""
        try:
            if not self._recorded():
                for w in (self.rec_label, self.takes_row, self.advice_label):
                    w.grid_remove()
                return
            for w in (self.takes_row, self.advice_label):
                w.grid()
            if self._rec is not None:              # the REC line only while recording: no empty gap otherwise
                self.rec_label.grid()
            else:
                self.rec_label.grid_remove()
        except tk.TclError:
            return
        _, c = self._selected()
        takes = (c or {}).get("takes") or []
        chosen = vo.chosen_take(c) if c else None
        if not takes:
            self.take_label.configure(text="No take yet - press ⏺ Rec or R" if c else "")
        else:
            n = next((k + 1 for k, t in enumerate(takes) if chosen and t["id"] == chosen["id"]), 0)
            txt = f"Take {n} of {len(takes)}" if n else f"{len(takes)} take(s), none chosen"
            if chosen:
                txt += f" · {chosen.get('speech_end') or chosen.get('duration') or 0:.1f} s"
                if not os.path.isfile(vr.take_path(self.session.video or "", chosen["file"])):
                    txt += " · file missing"
                elif vo.script_changed(c):
                    txt += " · script changed"
            self.take_label.configure(text=txt)
        busy = self.session.running
        for w, ok in ((self.take_prev_btn, len(takes) > 1), (self.take_next_btn, len(takes) > 1),
                      (self.take_play_btn, chosen is not None), (self.take_del_btn, chosen is not None)):
            w.configure(state="normal" if ok and (not busy or w is self.take_play_btn) else "disabled")
        self.take_play_btn.configure(text="■" if self._player_running() else "▶")

    def _step_take(self, delta: int):
        _, c = self._selected()
        takes = (c or {}).get("takes") or []
        if len(takes) < 2 or self.session.running:
            return
        ids = [t["id"] for t in takes]
        k = ids.index(c["take"]) if c.get("take") in ids else len(ids) - 1
        self._stop_player()
        self._update_cues(vo.choosing_take(self.session.spec["cues"], c["id"], ids[(k + delta) % len(ids)]))
        self.advice_label.configure(text="")

    def _delete_take(self):
        i, c = self._selected()
        t = vo.chosen_take(c) if c else None
        if t is None or self.session.running:
            return
        n = [x["id"] for x in c["takes"]].index(t["id"]) + 1
        if not confirm_delete("Delete take", f"Delete take {n} of cue {i + 1}? The recording file is removed "
                                             "and cannot be restored.", parent=self):
            return
        self._stop_player()
        cues, gone = vo.without_take(self.session.spec["cues"], c["id"], t["id"])
        self._update_cues(cues)
        if gone:
            try:
                os.remove(vr.take_path(self.session.video, gone))
            except OSError as e:
                self.app.log(f"{TAG} Could not delete {gone}: {e}")
        self.advice_label.configure(text="")

    def _player_running(self) -> bool:
        return self._player is not None and self._player.poll() is None

    def _play_take(self):
        if self._player_running():
            self._stop_player()
            self._show_takes()
            return
        _, c = self._selected()
        t = vo.chosen_take(c) if c else None
        path = vr.take_path(self.session.video or "", t["file"]) if t else None
        if not path or not os.path.isfile(path):
            self.app.log(f"{TAG} No take file to play.")
            return
        try:
            self._player = subprocess.Popen(vr.play_command(path), stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, creationflags=_NOWIN)
        except OSError as e:
            self.app.log(f"{TAG} Cannot play the take: {e}")
            return
        self._show_takes()
        self._watch_player()

    def _watch_player(self):
        if self._player_running():
            self.after(200, self._watch_player)
        else:
            self._player = None
            try:
                self._show_takes()
            except tk.TclError:
                pass

    def _stop_player(self):
        if self._player_running():
            try:
                self._player.terminate()
            except OSError:
                pass
        self._player = None

    # ---- spec file -----------------------------------------------------------------------------------------
    def _show_issues(self):
        s = self.session
        msgs = list(s.warnings) + [i.message for i in s.issues] + ([s.save_error] if s.save_error else [])
        self.banner.show(msgs, can_keep=any(i.kind in ("file_changed", "resolution_changed") for i in s.issues))

    def _keep_spec(self):
        self.session.accept_source()
        self._show_issues()

    def _reset_spec(self):
        n = len(self.session.spec["cues"])
        if n and not confirm_delete("Reset spec", f"Remove all {n} cue(s) of this video? Generated clips stay "
                                                  "in the cache folder.", parent=self):
            return
        self.session.reset()
        self._sel_id = None
        with self.session.applying():
            self._sync_widgets()
        self._show_issues()

    def _save_spec(self):
        if self.session.video is None:
            self.app.log(f"{TAG} No video selected.")
            return
        self._commit_text()
        path = self.session.default_export_path()
        try:
            self.session.export_to(path)
            self.app.log(f"{TAG} Spec saved: {path}")
        except OSError as e:
            self.app.log(f"{TAG} Could not save spec: {e}")

    def _load_spec(self):
        if self.session.video is None:
            self.app.log(f"{TAG} No video selected.")
            return
        path = ask_load_path(self.session.video, "Voiceover")
        if not path:
            return
        ok, warns = self.session.import_from(path)
        for w in warns:
            self.app.log(f"{TAG} {os.path.basename(path)}: {w}")
        if ok:
            self._sel_id = None
            with self.session.applying():
                self._sync_widgets()
            self.app.log(f"{TAG} Spec loaded: {os.path.basename(path)}")
        self._show_issues()

    # ---- generate / render ------------------------------------------------------------------------------------
    def _ask_ok(self, title: str, message: str) -> bool:
        return messagebox.askokcancel(title, message, parent=self)

    def _ensure_polling(self):
        if self._poll_job is None:
            self._poll_job = self.after(_POLL_MS, self._poll_jobs)

    def _poll_jobs(self):
        self._poll_job = None
        try:
            while True:
                self._handle_job(self._jobs.get_nowait())
        except queue.Empty:
            pass
        except tk.TclError:
            return                                 # panel being destroyed
        if self.session.running or self._fetching or self._pv_building > 0 or self._listing_mics:
            self._poll_job = self.after(_POLL_MS, self._poll_jobs)

    def _handle_job(self, item):
        kind = item[0]
        if kind == "clip":
            self._attach_clip(*item[1:])
        elif kind == "gen_done":
            self._generation_done(item[1])
        elif kind == "render_done":
            self._render_done(*item[1:])
        elif kind == "lists":
            self._lists_fetched(*item[1:])
        elif kind == "preview":
            self._preview_built(*item[1:])
        elif kind == "take":
            self._take_done(*item[1:])
        elif kind == "mics":
            self._mics_listed(item[1])

    def _set_busy(self, kind: str | None):
        self._job_kind = kind
        self.session.running = kind is not None
        state = "disabled" if kind else "normal"
        for w in (self.video_menu, self.voice_menu, self.model_menu, self.speed_menu, self.fetch_btn,
                  self.spec_menu, self.render_btn, self.gen_cue_btn, self.source_menu, self.mic_menu,
                  self.mic_btn, self.clean_menu, self.gain_menu, self.take_prev_btn, self.take_next_btn,
                  self.take_del_btn):
            w.configure(state=state)
        if kind == "generate":
            self.generate_btn.configure(text="Stop", state="normal")
        else:
            self.generate_btn.configure(state="disabled" if kind else "normal")
        if kind == "record":
            self.gen_cue_btn.configure(state="normal")       # it is the Stop button now
        self._sync_action_labels()
        if kind is None and self._fetching:
            self.fetch_btn.configure(state="disabled")
        if kind is None and self._listing_mics:
            self.mic_btn.configure(state="disabled")

    def _generate_changed(self):
        if self._job_kind == "generate":
            self._stop.set()
            self.generate_btn.configure(text="Stopping...", state="disabled")
            self.app.log(f"{TAG} Stopping after the cue that is being made now...")
            return
        self._generate(None)

    def _generate_cue(self):
        _, c = self._selected()
        if c is None:
            self.app.log(f"{TAG} Select or add a cue first.")
            return
        self._generate([c["id"]])

    def _generate(self, ids: list[str] | None):
        if self.session.running:
            return
        video = self.session.video
        if video is None:
            self.app.log(f"{TAG} No video selected.")
            return
        self._commit_text()
        spec = self.session.spec
        plan = vo.generation_plan(spec, video, self._models, ids)
        for n, chars, limit in plan.too_long:
            self.app.log(f"{TAG} Cue {n}: {chars} characters, over the limit of {plan.model.name} ({limit}) - "
                         "not sent. Split it into two cues.")
        if plan.empty:
            if not plan.too_long:
                if ids is None:
                    self.app.log(f"{TAG} Nothing to generate: every cue with text has its clip.")
                else:
                    c = spec["cues"][vo.cue_index(spec["cues"], ids[0])]
                    self.app.log(f"{TAG} Cue {plan.numbers[ids[0]]}: "
                                 + ("no text." if not (c.get("text") or "").strip() else "already generated."))
            return
        if plan.send and not spec.get("voice_id"):
            self.app.log(f"{TAG} Choose a voice first (Voice for this video, below the cue list).")
            return
        key = vo.api_key() if plan.send else None
        if plan.send and not key:
            self.app.log(f"{TAG} {vo.MISSING_KEY}")
            if not plan.reuse:
                return
            plan.send, plan.chars = [], 0          # still attach the cached clips: they cost nothing
        if plan.send and plan.needs_confirm and not self._ask_ok("Generate voiceover", vo.confirm_text(plan)):
            return
        self._start_generation(plan, vo.ElevenLabsClient(key) if key else None)

    def _start_generation(self, plan: "vo.GenPlan", client):
        video, snap = self.session.video, copy.deepcopy(self.session.spec)
        vs = snap.get("voice_settings") or {}
        who = (snap.get("voice_id", ""), snap.get("model_id", ""), float(vs.get("speed", 1.0)))
        self._stop.clear()
        self._set_busy("generate")
        if plan.send:
            self.app.log(f"{TAG} Generating {len(plan.send)} cue(s), {plan.chars} characters"
                         + (f", reusing {len(plan.reuse)} cached" if plan.reuse else "") + "...")
        stop, jobs, log = self._stop, self._jobs, self.app.log

        def emit(cid, clip, fresh, text):
            jobs.put(("clip", cid, clip, fresh, text, who))

        def work():
            try:
                res = vo.run_generation(client, video, snap, plan, stop.is_set, emit, log)
            except Exception as exc:               # never leave the panel locked
                log(f"{TAG} Generate failed: {exc}")
                res = vo.GenResult(error=str(exc))
            jobs.put(("gen_done", res))
        threading.Thread(target=work, daemon=True).start()
        self._ensure_polling()

    def _attach_clip(self, cue_id: str, clip: dict, fresh: bool, text: str, who: tuple):
        """Written BY ID: the cue may have moved (new start, cues added) while its clip was being made. If its text
        changed meanwhile the clip is attached anyway (paid for) and simply shows as stale."""
        cues = self.session.spec["cues"]
        if vo.cue_index(cues, cue_id) is None or self.session.video is None:
            return                                  # deleted meanwhile: the file stays in the cache
        new = [dict(c, clip=clip) if c["id"] == cue_id else c for c in cues]
        self.session.update(cues=new)
        if fresh:
            voice, model, speed = who
            vo.update_rate(voice, model, text, clip.get("speech_end") or clip.get("duration") or 0.0, speed)
            self._rate_cache.clear()
        self.session.revalidate()
        self._show_issues()
        self._refresh_views()

    def _generation_done(self, res: "vo.GenResult"):
        self._set_busy(None)
        if res.error is None and not res.stopped:
            self.app.log(f"{TAG} Generate done: {res.fresh} new, {res.done - res.fresh} reused.")
        self._refresh_views()

    def _render(self):
        if self.session.running:
            return
        video, total = self.session.video, self._total()
        if video is None:
            self.app.log(f"{TAG} No video selected.")
            return
        if total <= 0:
            self.app.log(f"{TAG} Video duration unknown: cannot render.")
            return
        self._commit_text()
        self.session.flush()
        spec = copy.deepcopy(self.session.spec)
        plan = vo.mix_plan(spec, video, total)
        skipped = vo.skipped_lines(plan)
        for line in skipped:
            self.app.log(f"{TAG} {line} - not in the render.")
        if not plan.placements:
            self.app.log(f"{TAG} Nothing to render: no cue has a current "
                         + ("take. Record first." if spec.get("engine") == "recorded"
                            else "generated clip. Generate first."))
            return
        out = vo.default_output(video)
        parts = []
        if skipped:
            shown = skipped[:8] + ([f"... and {len(skipped) - 8} more (see the log)"] if len(skipped) > 8 else [])
            parts.append(f"{len(skipped)} cue(s) will NOT be in the render:\n" + "\n".join("  " + s for s in shown))
        if os.path.exists(out):
            parts.append(f"{os.path.basename(out)} already exists and will be replaced.")
        if parts and not self._ask_ok("Render voiceover", f"Render {len(plan.placements)} cue(s) onto "
                                      f"{os.path.basename(video)}?\n\n" + "\n\n".join(parts)):
            return
        self._set_busy("render")
        jobs, log, app = self._jobs, self.app.log, self.app

        def work():
            ok = False
            try:
                ok = vo.render(video, spec, total, out, log=log, plan=plan)
                if ok:
                    app.log_result(f"{TAG} Done: {os.path.basename(out)}", out)   # thread-safe (log queue)
            except Exception as exc:
                log(f"{TAG} Render failed: {exc}")
            jobs.put(("render_done", ok, out))
        threading.Thread(target=work, daemon=True).start()
        self._ensure_polling()

    def _render_done(self, ok: bool, out: str):
        self._set_busy(None)

    def destroy(self):
        try:
            self._stop.set()                        # a running Generate ends after its current cue
            self._abandon_recording()
            self._stop_player()
            self._cancel_preview()
            if self._poll_job is not None:
                self.after_cancel(self._poll_job)
                self._poll_job = None
            for seq in _KEYS:
                tk.Misc.unbind_all(self, seq)
            self._commit_text()
            self._cancel_full()
            self.nav.stop()
            self.poller.stop()
            self.session.flush()
        except Exception:
            pass
        super().destroy()
