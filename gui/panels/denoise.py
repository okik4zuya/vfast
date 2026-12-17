import os
import threading
from typing import TYPE_CHECKING

import customtkinter as ctk

from core import settings
from core.media import list_videos
from core.audio import denoise_audio
from core.voice_clean import (ANALYSE_SECONDS, GATE_DEPTHS, PRESETS, VoiceAnalysis, analyze,
                              assess, clean_voice)

if TYPE_CHECKING:
    from app import App

_MODE_LABELS = {"natural": PRESETS["natural"]["label"], "clean": PRESETS["clean"]["label"],
                "manual": "Manual"}
_MANUAL_HELP = ("Raw filters with a strength slider. RNN denoise rewrites the voice itself and "
                "can sound robotic/watery on a webcam mic - prefer the Voice presets for speech.")
# None = automatic (from the analysis pass)
_BOOSTS = {"Auto": None, "Off": 0.0, "+3 dB": 3.0, "+6 dB": 6.0, "+9 dB": 9.0, "+12 dB": 12.0}
_DEPTH_LABELS = {k: v[1] for k, v in GATE_DEPTHS.items()}
_STATUS_COLORS = {"good": "#5cb85c", "fair": "#e0b030", "low": "#e57373", "none": "#e57373",
                  "busy": "gray60", "error": "#e57373"}
_STATUS_ICONS = {"good": "●", "fair": "●", "low": "▲", "none": "✕", "busy": "…", "error": "✕"}

# Analysis results outlive the panel (it is destroyed on every tab switch).
# Keyed on (path, mtime, size) so a replaced file is analysed again.
_CACHE: dict[tuple, VoiceAnalysis] = {}
_ERRORS: dict[tuple, str] = {}
_INFLIGHT: set[tuple] = set()
_LOCK = threading.Lock()


def _key(path: str):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (os.path.normcase(os.path.abspath(path)), st.st_mtime, st.st_size)


def _dur(seconds: float) -> str:
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _db_to_bar(db: float | None) -> float:
    if db is None:
        return 0.0
    return max(0.0, min(1.0, (db + 70.0) / 70.0))   # -70 dB .. 0 dB


class DenoisePanel(ctk.CTkFrame):
    def __init__(self, parent, app: "App"):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self._running = False
        self._status = "busy"
        self._shown_key = None
        self._run_finished = False
        self.videos = []
        self._build()
        self._refresh_files()
        self._poll_analysis()

    # ---- layout --------------------------------------------------------------------------------
    def _build(self):
        self.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(self, text="Denoise Audio", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, columnspan=2, padx=16, pady=(16, 8), sticky="w"
        )

        ctk.CTkLabel(self, text="Video:").grid(row=1, column=0, padx=16, sticky="w")
        self.video_menu = ctk.CTkOptionMenu(self, values=["(no videos found)"], command=lambda _: self._on_change())
        self.video_menu.grid(row=1, column=1, padx=16, sticky="ew", pady=4)

        # Preset first: the two voice presets need no tuning; Manual keeps the raw filters.
        ctk.CTkLabel(self, text="Mode:").grid(row=2, column=0, padx=16, pady=(12, 4), sticky="w")
        saved = settings.get("denoise_mode", "natural")
        self.mode_seg = ctk.CTkSegmentedButton(self, values=list(_MODE_LABELS.values()),
                                               command=lambda _: self._on_mode())
        self.mode_seg.set(_MODE_LABELS.get(saved, _MODE_LABELS["natural"]))
        self.mode_seg.grid(row=2, column=1, padx=16, pady=(12, 4), sticky="w")
        self.help_label = ctk.CTkLabel(self, text="", anchor="w", justify="left", wraplength=620,
                                       text_color="gray65")
        self.help_label.grid(row=3, column=0, columnspan=2, padx=16, pady=(0, 6), sticky="w")

        self._build_card(row=4)

        # Preset options
        self.preset_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.preset_frame.grid(row=5, column=0, columnspan=2, padx=16, pady=(8, 4), sticky="w")
        ctk.CTkLabel(self.preset_frame, text="Volume boost:").grid(row=0, column=0, sticky="w")
        self.boost_menu = ctk.CTkOptionMenu(self.preset_frame, values=list(_BOOSTS), width=110)
        saved_boost = settings.get("denoise_boost", "Auto")
        self.boost_menu.set(saved_boost if saved_boost in _BOOSTS else "Auto")
        self.boost_menu.grid(row=0, column=1, padx=(8, 12), pady=3, sticky="w")
        ctk.CTkLabel(self.preset_frame, text="Auto = speech brought to normal video loudness "
                     "(peaks limited).", text_color="gray60").grid(row=0, column=2, sticky="w")
        ctk.CTkLabel(self.preset_frame, text="Pause noise:").grid(row=1, column=0, sticky="w")
        self.depth_seg = ctk.CTkSegmentedButton(self.preset_frame, values=list(_DEPTH_LABELS.values()))
        saved_depth = settings.get("denoise_gate", "medium")
        self.depth_seg.set(_DEPTH_LABELS.get(saved_depth, _DEPTH_LABELS["medium"]))
        self.depth_seg.grid(row=1, column=1, columnspan=2, padx=(8, 0), pady=3, sticky="w")

        # Manual options (the original filters)
        self.manual_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.manual_frame.grid(row=6, column=0, columnspan=2, sticky="ew")
        self.manual_frame.grid_columnconfigure(1, weight=1)
        self._build_manual(self.manual_frame)

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=7, column=0, columnspan=2, padx=16, pady=(16, 16), sticky="ew")
        bottom.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(bottom, text="Output filename:").grid(row=0, column=0, sticky="w")
        self.output_entry = ctk.CTkEntry(bottom)
        self.output_entry.grid(row=0, column=1, padx=8, sticky="ew")

        self.run_btn = ctk.CTkButton(bottom, text="Run Denoise", command=self._run)
        self.run_btn.grid(row=0, column=2, padx=(8, 0))
        self._on_mode(regen_name=False)

    def _build_card(self, row: int):
        card = ctk.CTkFrame(self, corner_radius=8, fg_color=("gray88", "gray17"))
        card.grid(row=row, column=0, columnspan=2, padx=16, pady=(4, 4), sticky="ew")
        card.grid_columnconfigure(2, weight=1)
        self.card = card

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=4, padx=12, pady=(8, 2), sticky="ew")
        head.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(head, text="Audio analysis", font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, sticky="w")
        self.reanalyse_btn = ctk.CTkButton(head, text="Re-analyse", width=90, height=24,
                                           fg_color="transparent", border_width=1,
                                           command=lambda: self._start_analysis(force=True))
        self.reanalyse_btn.grid(row=0, column=2, sticky="e")

        self.status_label = ctk.CTkLabel(card, text="", anchor="w", justify="left", wraplength=620,
                                         font=ctk.CTkFont(weight="bold"))
        self.status_label.grid(row=1, column=0, columnspan=4, padx=12, pady=(0, 4), sticky="w")

        self.bar_rows = []
        for r, name in enumerate(("Speech", "Noise"), start=2):
            lbl = ctk.CTkLabel(card, text=name, width=80, anchor="w")
            bar = ctk.CTkProgressBar(card, width=260, height=10,
                                     progress_color=("#3b8ed0", "#1f6aa5") if name == "Speech" else "gray50")
            val = ctk.CTkLabel(card, text="", width=70, anchor="e")
            lbl.grid(row=r, column=0, padx=(12, 4), pady=1, sticky="w")
            bar.grid(row=r, column=1, padx=4, pady=1, sticky="w")
            val.grid(row=r, column=2, padx=4, pady=1, sticky="w")
            bar.set(0)
            self.bar_rows.append((lbl, bar, val))

        self.gap_label = ctk.CTkLabel(card, text="", anchor="w", justify="left")
        self.gap_label.grid(row=4, column=0, columnspan=4, padx=12, pady=(2, 0), sticky="w")
        self.detail_label = ctk.CTkLabel(card, text="", anchor="w", justify="left", text_color="gray60")
        self.detail_label.grid(row=5, column=0, columnspan=4, padx=12, pady=(0, 2), sticky="w")
        self.advice_label = ctk.CTkLabel(card, text="", anchor="w", justify="left", wraplength=620,
                                         text_color="gray70")
        self.advice_label.grid(row=6, column=0, columnspan=4, padx=12, pady=(0, 8), sticky="w")

    def _build_manual(self, parent):
        mode_frame = ctk.CTkFrame(parent, fg_color="transparent")
        mode_frame.grid(row=0, column=0, columnspan=2, padx=16, pady=(4, 4), sticky="w")
        self.method_var = ctk.StringVar(value="afftdn")
        ctk.CTkRadioButton(mode_frame, text="FFT denoise, general purpose", variable=self.method_var,
                           value="afftdn").pack(side="left", padx=(0, 12))
        ctk.CTkRadioButton(mode_frame, text="Non-local means, steady hiss/hum", variable=self.method_var,
                           value="anlmdn").pack(side="left", padx=(0, 12))
        ctk.CTkRadioButton(mode_frame, text="RNN denoise, strong (may sound robotic)", variable=self.method_var,
                           value="arnndn").pack(side="left")

        strength_frame = ctk.CTkFrame(parent, fg_color="transparent")
        strength_frame.grid(row=1, column=0, columnspan=2, padx=16, pady=(8, 4), sticky="ew")
        strength_frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(strength_frame, text="Strength:").grid(row=0, column=0, sticky="w")
        self.strength_var = ctk.DoubleVar(value=25)
        self.strength_slider = ctk.CTkSlider(strength_frame, from_=1, to=100, variable=self.strength_var)
        self.strength_slider.grid(row=0, column=1, padx=8, sticky="ew")
        self.strength_label = ctk.CTkLabel(strength_frame, text="25")
        self.strength_label.grid(row=0, column=2, padx=(0, 8))
        self.strength_var.trace_add("write", lambda *_: self.strength_label.configure(
            text=str(int(self.strength_var.get()))
        ))

        self.highpass_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(parent, text="Also cut low-frequency rumble (highpass 100Hz)",
                        variable=self.highpass_var).grid(row=2, column=0, columnspan=2, padx=16, pady=(4, 4), sticky="w")

    # ---- mode / video --------------------------------------------------------------------------
    def _mode(self) -> str:
        label = self.mode_seg.get()
        return next((k for k, v in _MODE_LABELS.items() if v == label), "natural")

    def _depth(self) -> str:
        label = self.depth_seg.get()
        return next((k for k, v in _DEPTH_LABELS.items() if v == label), "medium")

    def _on_mode(self, regen_name: bool = True):
        mode = self._mode()
        settings.set("denoise_mode", mode)
        if mode == "manual":
            self.help_label.configure(text=_MANUAL_HELP)
            self.preset_frame.grid_remove()
            self.manual_frame.grid()
        else:
            self.help_label.configure(text=PRESETS[mode]["help"])
            self.manual_frame.grid_remove()
            self.preset_frame.grid()
        if regen_name:
            self._on_change()
        self._update_run_state()

    def _refresh_files(self):
        project_dir = self.app.project.project_dir
        self.videos = list_videos(project_dir) if project_dir else []
        self.video_menu.configure(values=[v.name for v in self.videos] or ["(no videos found)"])
        self.video_menu.set(self.app.preferred_video(self.videos))
        self._on_change()

    def _current_video(self):
        name = self.video_menu.get()
        media = next((v for v in self.videos if v.name == name), None)
        if media:
            self.app.selected_video = media.path  # survives switching panels
        return media

    def _on_change(self):
        media = self._current_video()
        if media and hasattr(self, "output_entry"):
            base, ext = os.path.splitext(media.name)
            mode = self._mode()
            suffix = PRESETS[mode]["suffix"] if mode in PRESETS else "_denoised"
            self.output_entry.delete(0, "end")
            self.output_entry.insert(0, f"{base}{suffix}{ext}")
        self._start_analysis()

    # ---- analysis card -------------------------------------------------------------------------
    def _start_analysis(self, force: bool = False):
        media = self._current_video()
        key = _key(media.path) if media else None
        self._shown_key = None          # force a redraw on the next poll
        if key is None:
            return
        with _LOCK:
            if force:
                _CACHE.pop(key, None)
                _ERRORS.pop(key, None)
            busy = key in _CACHE or key in _ERRORS or key in _INFLIGHT
            if not busy:
                _INFLIGHT.add(key)
        if hasattr(self, "_run_finished"):   # panel fully built: show the new video's state now
            self._refresh_card()
        if busy:
            return

        def worker():
            try:
                result = analyze(media.path)
                with _LOCK:
                    _CACHE[key] = result
            except Exception as e:  # noqa: BLE001 - shown on the card
                with _LOCK:
                    _ERRORS[key] = str(e).splitlines()[-1] if str(e) else "analysis failed"
            finally:
                with _LOCK:
                    _INFLIGHT.discard(key)

        threading.Thread(target=worker, daemon=True).start()

    def _poll_analysis(self):
        # Workers never touch Tk: the card is redrawn and a finished run is wrapped up here, on
        # the Tk thread. The panel is destroyed on a tab switch; stop polling then.
        if not self.winfo_exists():
            return
        self._refresh_card()
        if self._run_finished:
            self._run_finished = False
            self._on_done()
        self.after(250, self._poll_analysis)

    def _refresh_card(self):
        media = self._current_video()
        key = _key(media.path) if media else None
        with _LOCK:
            state = (key, key in _CACHE, key in _ERRORS, key in _INFLIGHT)
        if state != self._shown_key:
            self._shown_key = state
            self._render_card(media, key)

    def _render_card(self, media, key):
        self._render_card_body(media, key)
        # empty text rows would still take their height and leave a hole in the card
        for lbl in (self.gap_label, self.detail_label, self.advice_label):
            lbl.grid() if lbl.cget("text") else lbl.grid_remove()

    def _render_card_body(self, media, key):
        def bars(visible: bool):
            for lbl, bar, val in self.bar_rows:
                for w in (lbl, bar, val):
                    w.grid() if visible else w.grid_remove()

        with _LOCK:
            a, err = _CACHE.get(key), _ERRORS.get(key)
        if media is None:
            self._set_status("busy", "No video selected.")
            bars(False)
            self.gap_label.configure(text=""); self.detail_label.configure(text=""); self.advice_label.configure(text="")
            return
        if err:
            self._set_status("error", f"Analysis failed: {err}")
            bars(False)
            self.gap_label.configure(text=""); self.detail_label.configure(text="")
            self.advice_label.configure(text="Use Re-analyse to try again; the presets will analyse on Run.")
            return
        if a is None:
            part = (f"first {_dur(ANALYSE_SECONDS)} of {_dur(media.duration)}"
                    if media.duration > ANALYSE_SECONDS else _dur(media.duration))
            self._set_status("busy", f"Analysing {part}...")
            bars(False)
            self.gap_label.configure(text=""); self.detail_label.configure(text=""); self.advice_label.configure(text="")
            return

        status, headline, advice = assess(a)
        self._set_status(status, headline)
        bars(status != "none")
        if status != "none":
            for (lbl, bar, val), db in zip(self.bar_rows, (a.speech_db, a.noise_db)):
                bar.set(_db_to_bar(db))
                val.configure(text=f"{db:.0f} dB" if db is not None else "-")
            parts = []
            if a.gap_db is not None:
                parts.append(f"Gap {a.gap_db:.0f} dB")
            if a.hf_gap_db is not None:
                parts.append(f"Consonants {a.hf_gap_db:.0f} dB above noise")
            self.gap_label.configure(text="   ·   ".join(parts))
            scope = (f"analysed first {_dur(ANALYSE_SECONDS)} of {_dur(media.duration)}"
                     if media.duration > ANALYSE_SECONDS else f"{_dur(media.duration)} analysed")
            quiet = f"{a.quiet[0]:.1f}-{a.quiet[1]:.1f} s" if a.quiet else "none (noise level only)"
            self.detail_label.configure(
                text=f"Auto boost {a.auto_gain_db:+g} dB   ·   Noise profile {quiet}   ·   {scope}")
        else:
            self.gap_label.configure(text=""); self.detail_label.configure(text="")
        self.advice_label.configure(text=advice)

    def _set_status(self, status: str, text: str):
        self._status = status
        self.status_label.configure(text=f"{_STATUS_ICONS[status]}  {text}",
                                    text_color=_STATUS_COLORS[status])
        self._update_run_state()

    def _update_run_state(self):
        if self._running or not hasattr(self, "run_btn"):
            return
        # A preset on audio without recognisable speech would silence the whole file.
        blocked = self._mode() in PRESETS and self._status == "none"
        self.run_btn.configure(state="disabled" if blocked else "normal")

    # ---- run -----------------------------------------------------------------------------------
    def _run(self):
        if self._running:
            return
        if not self.app.ensure_project_dir():
            return

        video = self._current_video()
        if not video:
            self.app.log("[Denoise] No video selected.")
            return

        output_name = self.output_entry.get().strip()
        if not output_name:
            self.app.log("[Denoise] Output filename required.")
            return
        output_path = os.path.join(self.app.project.project_dir, output_name)
        if os.path.normcase(os.path.abspath(output_path)) == os.path.normcase(os.path.abspath(video.path)):
            self.app.log("[Denoise] Output must differ from the input video.")
            return
        mode = self._mode()
        method = self.method_var.get()
        strength = self.strength_var.get()
        highpass = self.highpass_var.get()
        boost = self.boost_menu.get()
        depth = self._depth()
        settings.set("denoise_boost", boost)
        settings.set("denoise_gate", depth)
        with _LOCK:
            analysis = _CACHE.get(_key(video.path))

        self._running = True
        self.run_btn.configure(state="disabled", text="Working...")

        def worker():
            try:
                if mode in PRESETS:
                    ok = clean_voice(video.path, output_path, mode, _BOOSTS[boost], depth=depth,
                                     analysis=analysis, log=self.app.log)
                else:
                    ok = denoise_audio(video.path, output_path, method, strength, highpass, log=self.app.log)
                if ok:
                    self.app.log_result(f"[Denoise] Done: {os.path.basename(output_path)}", output_path)
            finally:
                self._running = False
                self._run_finished = True    # picked up by _poll_analysis on the Tk thread

        threading.Thread(target=worker, daemon=True).start()

    def _on_done(self):
        if not self.winfo_exists():
            return
        self.run_btn.configure(text="Run Denoise")
        self._update_run_state()
