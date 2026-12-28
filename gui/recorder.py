"""vfast Screen Recorder — standalone fast-launch front end for the Screen Record feature.

Plain tkinter/ttk (no customtkinter, mpv, or the vfast App), so it starts in well under a second.
All recording logic is shared with the main app via core/screen_record.py.
"""
import datetime
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, ttk

from core import settings
from core.screen_record import (FAILED, GAIN_CHOICES_DB, INTERRUPTED, ScreenRecorder, list_microphones,
                                recover_unfinished)

BG = "#1e1e1e"
FG = "#e6e6e6"
MUTED = "#9a9a9a"
ACCENT = "#1f6aa5"
REC_RED = "#e51c23"
WARN = "#ffb300"


def _resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


GITHUB_URL = "https://github.com/okik4zuya/vfast"


def _version() -> str:
    # Frozen: VERSION sits at the bundle root (see recorder.spec); dev: gui/VERSION.
    for path in (os.path.join(getattr(sys, "_MEIPASS", ""), "VERSION"),
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSION")):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            continue
    return "?"


def _gain_label(db: int) -> str:
    return "Off" if db == 0 else f"+{db} dB"


def _parse_gain(label: str) -> int:
    for g in GAIN_CHOICES_DB:
        if _gain_label(g) == label:
            return g
    return 0


def _default_filename() -> str:
    return f"recording_{datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S')}.mp4"


class RecorderApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("vfast Screen Recorder")
        self.configure(bg=BG)
        self.geometry("460x465")
        self.resizable(False, False)
        try:
            self.iconbitmap(_resource_path("assets/icon/recorder-icon.ico"))
        except tk.TclError:
            pass

        self.recorder = ScreenRecorder()
        self._start_time = None
        self._tick_job = None
        self._last_output = None
        self._busy = False
        self._q = queue.Queue()

        self.folder = settings.get("recorder_dir") or os.path.expanduser("~/Videos")
        os.makedirs(self.folder, exist_ok=True)

        self._style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._pump()
        self._load_mics()
        self._recover()

    # ---- UI -------------------------------------------------------------
    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=FG, fieldbackground="#2b2b2b")
        st.configure("TLabel", background=BG, foreground=FG)
        st.configure("TButton", background="#333333", foreground=FG, padding=6, borderwidth=0)
        st.map("TButton", background=[("active", "#444444"), ("disabled", "#262626")],
               foreground=[("disabled", "#666666")])
        st.configure("Start.TButton", background=ACCENT, foreground="white", font=("Segoe UI", 10, "bold"))
        st.map("Start.TButton", background=[("active", "#2a7fc0"), ("disabled", "#26394a")])
        st.configure("Stop.TButton", background=REC_RED, foreground="white", font=("Segoe UI", 10, "bold"))
        st.map("Stop.TButton", background=[("active", "#ff3a40"), ("disabled", "#4a2628")])
        st.configure("TCombobox", arrowcolor=FG, background="#333333", foreground=FG,
                     selectbackground="#2b2b2b", selectforeground=FG)
        # clam paints readonly/disabled fields light grey with grey text unless mapped explicitly.
        st.map("TCombobox",
               fieldbackground=[("readonly", "#2b2b2b"), ("disabled", "#262626")],
               foreground=[("readonly", FG), ("disabled", MUTED)],
               background=[("readonly", "#333333"), ("disabled", "#262626")],
               selectbackground=[("readonly", "#2b2b2b")],
               selectforeground=[("readonly", FG)],
               arrowcolor=[("disabled", MUTED)])
        st.configure("TEntry", foreground=FG, insertcolor=FG)
        st.map("TEntry", fieldbackground=[("readonly", "#2b2b2b"), ("disabled", "#262626")],
               foreground=[("readonly", FG), ("disabled", MUTED)])
        # The dropdown list is a plain Tk listbox, styled through the option database.
        self.option_add("*TCombobox*Listbox.background", "#2b2b2b")
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "white")

    def _build(self):
        pad = {"padx": 16}
        f = tk.Frame(self, bg=BG)
        f.pack(fill="both", expand=True, **pad, pady=14)
        f.columnconfigure(1, weight=1)

        ttk.Label(f, text="Microphone").grid(row=0, column=0, sticky="w", pady=4)
        self.mic_var = tk.StringVar(value="(loading...)")
        self.mic_box = ttk.Combobox(f, textvariable=self.mic_var, state="readonly", values=["(loading...)"])
        self.mic_box.grid(row=0, column=1, columnspan=2, sticky="ew", pady=4, padx=(10, 0))

        ttk.Label(f, text="Folder").grid(row=1, column=0, sticky="w", pady=4)
        self.folder_var = tk.StringVar(value=self.folder)
        ttk.Entry(f, textvariable=self.folder_var, state="readonly").grid(
            row=1, column=1, sticky="ew", pady=4, padx=(10, 6))
        self.browse_btn = ttk.Button(f, text="…", width=3, command=self._browse)
        self.browse_btn.grid(row=1, column=2, pady=4)

        ttk.Label(f, text="Filename").grid(row=2, column=0, sticky="w", pady=4)
        self.name_var = tk.StringVar(value=_default_filename())
        self.name_entry = ttk.Entry(f, textvariable=self.name_var)
        self.name_entry.grid(row=2, column=1, columnspan=2, sticky="ew", pady=4, padx=(10, 0))

        ttk.Label(f, text="Mic boost").grid(row=3, column=0, sticky="w", pady=4)
        boost = tk.Frame(f, bg=BG)
        boost.grid(row=3, column=1, columnspan=2, sticky="w", pady=4, padx=(10, 0))
        saved_gain = settings.get("recorder_gain", 0)
        self.gain_var = tk.StringVar(value=_gain_label(saved_gain if saved_gain in GAIN_CHOICES_DB else 0))
        self.gain_box = ttk.Combobox(boost, textvariable=self.gain_var, state="readonly", width=8,
                                     values=[_gain_label(g) for g in GAIN_CHOICES_DB])
        self.gain_box.pack(side="left")
        self.norm_var = tk.BooleanVar(value=bool(settings.get("recorder_normalize", False)))
        self.norm_chk = tk.Checkbutton(boost, text="Normalize (experimental)", variable=self.norm_var, bg=BG, fg=FG,
                                       selectcolor="#2b2b2b", activebackground=BG, activeforeground=FG,
                                       disabledforeground=MUTED, highlightthickness=0, bd=0)
        self.norm_chk.pack(side="left", padx=(14, 0))

        ttk.Label(f, text="Capture: full screen", foreground=MUTED).grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(2, 0))

        self.status = tk.Label(f, text="Ready", bg=BG, fg=MUTED, font=("Segoe UI", 15, "bold"))
        self.status.grid(row=5, column=0, columnspan=3, pady=(10, 6))

        btns = tk.Frame(f, bg=BG)
        btns.grid(row=6, column=0, columnspan=3)
        self.start_btn = ttk.Button(btns, text="Start Recording", style="Start.TButton",
                                    width=16, command=self._start)
        self.start_btn.pack(side="left", padx=6)
        self.stop_btn = ttk.Button(btns, text="Stop Recording", style="Stop.TButton",
                                   width=16, command=self._stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)

        # Console: status lines from the recorder, plus clickable result paths.
        self.console = tk.Text(f, height=7, bg="#141414", fg=MUTED, relief="flat", wrap="word",
                               font=("Consolas", 9), state="disabled", padx=6, pady=4,
                               highlightthickness=1, highlightbackground="#333333")
        self.console.grid(row=7, column=0, columnspan=3, sticky="nsew", pady=(10, 0))
        f.rowconfigure(7, weight=1)

        about = tk.Label(f, text="About", bg=BG, fg=MUTED, cursor="hand2", font=("Segoe UI", 9, "underline"))
        about.grid(row=8, column=2, sticky="e", pady=(4, 0))
        about.bind("<Button-1>", lambda _e: self._about())
        self.console.tag_configure("link", foreground="#4aa3ff", underline=True)
        self.console.tag_bind("link", "<Enter>", lambda _e: self.console.configure(cursor="hand2"))
        self.console.tag_bind("link", "<Leave>", lambda _e: self.console.configure(cursor=""))

    # ---- helpers --------------------------------------------------------
    def _log(self, msg: str):
        print(msg)
        self._ui(lambda: self._console_write(msg))

    def _log_result(self, label: str, path: str):
        """Console line with a clickable path (opens Explorer with the file selected)."""
        self._ui(lambda: self._console_write(label + " ", path))

    def _console_write(self, text: str, link_path: str | None = None):
        c = self.console
        c.configure(state="normal")
        c.insert("end", text)
        if link_path:
            tag = f"link{c.index('end')}"
            c.insert("end", link_path, ("link", tag))
            c.tag_bind(tag, "<Button-1>", lambda _e, p=link_path: self._reveal(p))
        c.insert("end", "\n")
        c.see("end")
        c.configure(state="disabled")

    def _about(self):
        win = tk.Toplevel(self)
        win.title("About")
        win.configure(bg=BG)
        win.resizable(False, False)
        win.transient(self)
        try:
            win.iconbitmap(_resource_path("assets/icon/recorder-icon.ico"))
        except tk.TclError:
            pass
        tk.Label(win, text="vfast Screen Recorder", bg=BG, fg=FG, font=("Segoe UI", 14, "bold")).pack(
            padx=30, pady=(22, 2))
        tk.Label(win, text=f"Version {_version()}", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack()
        tk.Label(win, text="Fast-launch full-screen + microphone recorder\n"
                           "from the vfast video toolkit.\n"
                           "Records crash-safe to MKV, saves as MP4.",
                 bg=BG, fg=FG, justify="center", font=("Segoe UI", 10)).pack(padx=30, pady=14)
        link = tk.Label(win, text=GITHUB_URL, bg=BG, fg="#4aa3ff", cursor="hand2",
                        font=("Segoe UI", 10, "underline"))
        link.pack()
        link.bind("<Button-1>", lambda _e: webbrowser.open(GITHUB_URL))
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=(18, 20))
        win.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - win.winfo_width()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{x}+{y}")
        win.grab_set()

    def _reveal(self, path: str):
        if os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(os.path.dirname(path) or self.folder)

    def _ui(self, fn):
        # Worker threads must not touch Tk directly: queue the callback, the main thread runs it.
        self._q.put(fn)

    def _pump(self):
        try:
            while True:
                self._q.get_nowait()()
        except queue.Empty:
            pass
        self.after(50, self._pump)

    def _load_mics(self):
        def worker():
            mics = list_microphones()
            saved = settings.get("recorder_mic")

            def apply():
                if mics:
                    self.mic_box.configure(values=mics)
                    self.mic_var.set(saved if saved in mics else mics[0])
                else:
                    self.mic_box.configure(values=["(no microphones found)"])
                    self.mic_var.set("(no microphones found)")
            self._ui(apply)
        threading.Thread(target=worker, daemon=True).start()

    def _recover(self, exclude: str | None = None):
        folder = self.folder

        def worker():
            for path in recover_unfinished(folder, log=self._log, exclude=exclude):
                self._log_result("[ScreenRecord] Recovered", path)
        threading.Thread(target=worker, daemon=True).start()

    def _browse(self):
        picked = filedialog.askdirectory(initialdir=self.folder, title="Output folder")
        if picked:
            self.folder = os.path.normpath(picked)
            self.folder_var.set(self.folder)
            settings.set("recorder_dir", self.folder)
            self._recover()

    # ---- recording ------------------------------------------------------
    def _start(self):
        mic = self.mic_var.get()
        if not mic or mic.startswith("("):
            self.status.configure(text="No microphone selected", fg=REC_RED)
            return
        settings.set("recorder_mic", mic)
        name = self.name_var.get().strip() or _default_filename()
        if not name.lower().endswith(".mp4"):
            name += ".mp4"
        out = os.path.join(self.folder, name)
        self._last_output = out
        self._recover(exclude=os.path.splitext(out)[0] + ".rec.mkv")

        self._set_locked(True)
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self._start_time = time.monotonic()
        self._tick()
        gain = _parse_gain(self.gain_var.get())
        norm = bool(self.norm_var.get())
        settings.set("recorder_gain", gain)
        settings.set("recorder_normalize", norm)
        threading.Thread(
            target=lambda: self.recorder.start(mic, out, log=self._log, gain_db=gain, normalize=norm),
            daemon=True).start()

    def _stop(self):
        self.stop_btn.configure(state="disabled")
        self._busy = True
        self.status.configure(text="Finalizing…", fg=MUTED)
        if self._tick_job:
            self.after_cancel(self._tick_job)
            self._tick_job = None

        def worker():
            self.recorder.stop(log=self._log)
            self._ui(self._on_stopped)
        threading.Thread(target=worker, daemon=True).start()

    def _on_stopped(self):
        self._busy = False
        saved = self._last_output and os.path.exists(self._last_output)
        self.status.configure(text="Saved ✓" if saved else "Stopped", fg=MUTED)
        self.title("vfast Screen Recorder")
        if saved:
            self._log_result("[ScreenRecord] Saved", self._last_output)
        self.start_btn.configure(state="normal")
        self._set_locked(False)
        self.name_var.set(_default_filename())
        self._start_time = None

    def _set_locked(self, locked: bool):
        state = "disabled" if locked else "normal"
        self.mic_box.configure(state="disabled" if locked else "readonly")
        self.name_entry.configure(state=state)
        self.browse_btn.configure(state=state)
        self.gain_box.configure(state="disabled" if locked else "readonly")
        self.norm_chk.configure(state=state)

    def _tick(self):
        if self._start_time is None:
            return
        e = int(time.monotonic() - self._start_time)
        mm, ss = divmod(e, 60)
        hh, mm = divmod(mm, 60)
        clock = f"{hh:02d}:{mm:02d}:{ss:02d}"
        state = self.recorder.state if self.recorder.running else None
        if state == INTERRUPTED:
            self.status.configure(text="⚠ NOT RECORDING - resuming…", fg=WARN)
            self.title("⚠ NOT RECORDING — vfast Screen Recorder")
        elif state == FAILED:
            self.status.configure(text="⚠ RECORDING ENDED - press Stop", fg=WARN)
            self.title("⚠ RECORDING ENDED — vfast Screen Recorder")
        else:
            n = self.recorder.interruptions if state else 0
            self.status.configure(text=f"● REC  {clock}" + (f"  (resumed {n}×)" if n else ""), fg=REC_RED)
            self.title(f"● REC {clock} — vfast Screen Recorder")
        self._tick_job = self.after(500, self._tick)

    def _on_close(self):
        if self.recorder.running or self._busy:
            if not tk.messagebox.askyesno(
                "Recording in progress", "Stop recording and save before closing?", parent=self
            ):
                return
            self.recorder.stop(log=self._log)
        self.destroy()


def main():
    import tkinter.messagebox  # noqa: F401  (so tk.messagebox resolves)
    RecorderApp().mainloop()


if __name__ == "__main__":
    main()
