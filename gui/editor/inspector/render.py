"""Render: ready, running, done, failed - all on one page of the panel."""
import os

import customtkinter as ctk

from core.edit_render import default_output, log_file
from editor import theme
from editor.inspector.base import WRAP, Page, WarningBox


def size_text(path: str) -> str:
    try:
        n = os.path.getsize(path)
    except OSError:
        return ""
    return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"


class RenderPage(Page):
    TITLE = "Render"

    def build(self):
        self.body, self._shown, self._bars = None, None, {}

    def sync(self):
        m, job = self.model, self.ws.job
        left_out = tuple(w.message for w in m.warnings if w.kind in ("incomplete", "overlay_hidden", "cue_lost", "cue_hidden", "audio_missing", "audio_stale"))
        gone = next((w.message for w in m.warnings if w.kind == "file_missing"), "")
        left_out += tuple(f"{name} has no voice yet." for name in m.silent_cues())
        state = (job.state, job.stopping, m.writable, gone, m.total, left_out)
        if job.running and self._shown and self._shown[:2] == state[:2]:
            self._progress()
            return
        if state == self._shown:
            return
        self._shown = state
        if self.body is not None:
            self.body.destroy()
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="x")
        getattr(self, "_" + ("idle" if job.state == "stopped" else job.state))(left_out)

    def _pair(self, name: str, text: str):
        r = self.row(name, self.body)
        theme.label(r, text, wrap=WRAP - 50).pack(side="right")

    def _note(self, text: str, muted: bool = True):
        theme.label(self.body, text, muted=muted, wrap=WRAP).pack(fill="x", pady=4)

    def _buttons(self, *rows):
        r = ctk.CTkFrame(self.body, fg_color="transparent")
        r.pack(fill="x", pady=(12, 0))
        for text, command, kind in rows:
            theme.button(r, text, command, kind).pack(side="left", padx=(0, 6))

    def _idle(self, left_out):
        m = self.model
        out = default_output(m.video)
        self.title.configure(text="Render")
        if self.ws.job.state == "stopped":
            self._note("Stopped. No video was written.", muted=False)
        self._pair("Length", f"{theme.clock(m.source.duration)}  →  {theme.clock(m.total)}")
        self._pair("File", os.path.basename(out))
        problem = "This folder is read-only: the video cannot be written here." if not m.writable else \
            "Everything is removed: there is nothing to render." if not m.seq.items else self._shown[3]
        if problem:
            WarningBox(self.body, problem).pack(fill="x", pady=6)
            return
        if left_out:
            WarningBox(self.body, "Will be left out:\n" + "\n".join(left_out[:5]) + ("\n…" if len(left_out) > 5 else "")).pack(
                fill="x", pady=6)
        if os.path.exists(out):
            self._note("The file exists already and will be replaced.")
        self._buttons(("Start", self.ws.start_render, "main"))

    def _running(self, _):
        self.title.configure(text="Rendering")
        self._bars = {}
        for step, name in (("picture", "1. Picture"), ("voice", "2. Sound")):
            r = self.row(name, self.body)
            text = theme.label(r)
            text.pack(side="right")
            bar = ctk.CTkProgressBar(self.body, height=4, corner_radius=2, fg_color=theme.RAISED, progress_color=theme.ACCENT)
            bar.pack(fill="x", pady=(0, 8))
            self._bars[step] = (text, bar)
        self._note("You can go on editing: this render uses the edit as it was at the start.")
        if self.ws.job.stopping:
            self._note("Stopping…", muted=False)
        else:
            self._buttons(("Stop", self.ws.job.stop, "soft"))
        self._progress()

    def _progress(self):
        for step, (text, bar) in self._bars.items():
            value = self.ws.job.fractions[step]
            text.configure(text=f"{value:.0%}")
            bar.set(value)

    def _done(self, _):
        res = self.ws.job.result
        self.title.configure(text="Done")
        self._pair("File", os.path.basename(res.output))
        self._pair("Size", size_text(res.output))
        if res.skipped:
            WarningBox(self.body, "Left out:\n" + "\n".join(res.skipped[:5])).pack(fill="x", pady=6)
        self._buttons(("Play", self.ws.play_result, "soft"), ("Open folder", self.ws.open_result_folder, "ghost"),
                      ("Render again", self.again, "ghost"))

    def _failed(self, _):
        self.title.configure(text="Render failed")
        WarningBox(self.body, self.ws.job.result.error or "Unknown error").pack(fill="x", pady=6)
        self._note("No video was written. An older result was left as it is.")
        self._buttons(("Try again", self.ws.start_render, "main"), ("Details", self._details, "soft"))

    def _details(self):
        try:
            with open(log_file(self.model.video), encoding="utf-8", errors="replace") as f:
                text = f.read()[-20000:]
        except OSError:
            text = "There is no log file."
        box = theme.Textbox(self.body, height=220, corner_radius=6, fg_color=theme.VIDEO_BG, text_color=theme.MUTED,
                             font=ctk.CTkFont(family="Consolas", size=10), wrap="char")
        box.pack(fill="x", pady=(10, 0))
        box.insert("1.0", text)
        box.see("end")
        box.configure(state="disabled")

    def again(self):
        self.ws.job.reset()
        self.sync()

    def close(self):
        self.ws.job.reset()
        super().close()
