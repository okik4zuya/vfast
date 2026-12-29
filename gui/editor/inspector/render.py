"""Render: ready, running, done, failed - all on one page of the panel."""
import os
import re

import customtkinter as ctk

from core import clipspec as cs
from core import music as mu
from core import style as st
from core.clip_render import each_folder, each_outputs
from core.edit_render import log_file
from editor import rendered, theme, trouble
from editor.inspector.base import WRAP, Page, WarningBox


ONE, EACH = "One video", "Each clip as a file"


def size_text(*paths: str) -> str:
    try:
        n = sum(os.path.getsize(p) for p in paths)
    except OSError:
        return ""
    return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"


class RenderPage(Page):
    TITLE = "Render"

    def build(self):
        self.body, self._shown, self._bars, self._about = None, None, {}, None

    @property
    def clips(self) -> list[str] | None:
        """The clips that become a file each; None = one video."""
        m = self.model
        if not self.ws.each or len(m.seq.items) < 2:
            return None
        return m.selected_clips if self.ws.only and m.selected_clips else m.all_clips

    def _outputs(self, clips: list[str], quality: str) -> list[str]:
        files = each_outputs(self.model.video, self.model.seq, quality)
        return [files[i] for i in clips if i in files]

    def _pick(self, **how):
        for k, v in how.items():
            setattr(self.ws, k, v)
        self.sync()

    def _gone(self, music: bool) -> str:
        """A file without which nothing can be rendered. A song that is not heard is not needed."""
        m = self.model
        heard = {p.file for p in m.playlist.parts} if music else ()
        songs = [w.message for w in m.warnings if w.kind == "song_missing" and w.value in heard]
        return next((w.message for w in m.warnings if w.kind == "file_missing"), "") or (
            f"{songs[0]}{f' {len(songs) - 1} more too.' if len(songs) > 1 else ''} Click it on the Music track to choose the file again or to "
            f"delete it{', or render without the music' if self.ws.each and len(m.seq.items) > 1 else ''}." if songs else "")

    def sync(self):
        m, job = self.model, self.ws.job
        left_out = tuple(w.message for w in m.warnings if w.kind in ("incomplete", "overlay_hidden", "cue_lost", "cue_hidden", "audio_missing", "audio_stale"))
        left_out += tuple(f"{name} has no voice yet." for name in m.silent_cues())
        if job.running and self._shown and self._shown[:2] == (job.state, job.stopping):
            self._progress()
            return
        clips = self.clips if job.state in ("idle", "stopped") else job.clips
        music = clips is None or (self.ws.each_music if job.state in ("idle", "stopped") else job.music)
        gone, shows = self._gone(music), m.spec if music else rendered.without_music(m.spec)
        files = () if job.running else self._states() if clips is None else \
            tuple(tuple(rendered.states(m.video, shows, self._outputs(clips, q))) for q in ("full", "draft"))
        if clips is not None and job.state in ("idle", "stopped"):
            left_out += tuple(cs.cues_cut(m.spec, m.seq, m.home, clips))
        state = (job.state, job.stopping, m.writable, gone, m.total, left_out, files, clips and tuple(clips), len(m.selected_clips), len(m.seq.items),
                 music, mu.has_songs(m.spec["music"]), st.title(m.spec["style"]), m.own_styles, not job.running and self._style_is_new(clips))
        if state == self._shown:
            return
        self._shown = state
        self.fields.clear()
        self._about = None
        if self.body is not None:
            self.body.destroy()
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="x")
        getattr(self, "_" + ("idle" if job.state == "stopped" else job.state))(left_out)

    def _style_is_new(self, clips) -> bool:
        """Another one than in the file that is there: then no picture of the last render can be used again."""
        there = [self.ws.render_output()] if clips is None else self._outputs(clips, "full")
        was = next(filter(None, (rendered.last_style(self.model.video, p) for p in there)), None)
        return was is not None and not st.same_picture(was, self.model.spec["style"])

    def _tell_style(self):
        text, own, new = self._shown[-3:]
        if text or own:
            self._pair("Style", (text or "None") + (f"\n{own} clip{'s have their' if own > 1 else ' has its'} own" if own else ""))
        if new:
            n = len(self.model.seq.items)
            WarningBox(self.body, f"The Style is new: {f'all {n} clips are' if n > 1 else 'the whole video is'} rendered again. This takes longer than "
                                  "usual.").pack(fill="x", pady=6)

    def _pair(self, name: str, text: str):
        r = self.row(name, self.body)
        theme.label(r, text, wrap=WRAP - 50).pack(side="right")

    def _note(self, text: str, muted: bool = True, parent=None):
        theme.label(parent or self.body, text, muted=muted, wrap=WRAP).pack(fill="x", pady=4)

    def _buttons(self, *rows):
        r = ctk.CTkFrame(self.body, fg_color="transparent")
        r.pack(fill="x", pady=(12, 0))
        for text, command, kind in rows:
            theme.button(r, text, command, kind).pack(side="left", padx=(0, 6))

    def _states(self) -> tuple[str, str]:
        """Of the full file and the draft; "foreign" = a file of that name which no render of this edit made."""
        m, ws, found = self.model, self.ws, []
        if ws.render_name_problem():
            return "none", "none"
        for q in ("full", "draft"):
            out = ws.render_output(q)
            state = rendered.states(m.video, m.spec, [out])[0]
            found.append("foreign" if state != "none" and ws.render_name and not rendered.ours(m.video, out) else state)
        return found[0], found[1]

    def _plain_name(self) -> str:
        return os.path.splitext(os.path.basename(self.ws.render_output()))[0]

    def _name_text(self) -> str:
        return self.ws.render_name.removesuffix(".mp4") or self._plain_name()

    def _rename(self, text: str) -> str:
        """At every key. The page is not built anew: the field and the buttons stay."""
        ws = self.ws
        ws.render_name = ""
        ws.render_name = "" if text.strip().lower().removesuffix(".mp4") == self._plain_name().lower() else text.strip()
        self._shown = (*self._shown[:6], self._states(), *self._shown[7:])
        self._tell_files()
        return ""

    def _tell_files(self):
        """What the name means for files that exist."""
        if self._about is None:
            return
        above, below = self._about
        for w in (*above.winfo_children(), *below.winfo_children()):
            w.destroy()
        for w in (above, below):
            w.configure(height=1)                             # an empty frame keeps the height it had
        problem = self.ws.render_name_problem()
        if problem:
            WarningBox(above, problem).pack(fill="x", pady=6)
            return
        full, draft = self._shown[6]
        if full == "foreign":
            WarningBox(above, "Another file has this name already. Start replaces it.").pack(fill="x", pady=6)
        elif full == "older":
            WarningBox(above, "This file is older than the last edit. Start makes it new; the old one will be replaced.").pack(fill="x", pady=6)
        elif full != "none":
            self._note(("The file shows this edit already. " if full == "current" else "The file exists already. ") + "It will be replaced.",
                       parent=above)
        self._note({"none": "A draft is small and quick, to check the edit. It has its own file.", "unknown": "There is a draft already.",
                    "older": "The draft is older than the last edit.", "current": "The draft shows this edit.",
                    "foreign": f"Draft 480p replaces another file: {os.path.basename(self.ws.render_output('draft'))}"}[draft], parent=below)

    def _idle(self, left_out):
        m = self.model
        self.title.configure(text="Render")
        if self.ws.job.state == "stopped":
            self._note(f"Stopped. {self._finished()}", muted=False)
        clips = self.clips
        if len(m.seq.items) > 1:
            pick = theme.choice(self.body, [ONE, EACH], lambda v: self._pick(each=v == EACH))
            pick.set(ONE if clips is None else EACH)
            pick.pack(fill="x", pady=(0, 6))
        if clips is not None:
            self._idle_each(clips, left_out)
            return
        was, now = theme.clock(m.source.duration), theme.clock(m.total)
        self._pair("Length", now if was == now else f"{was}  →  {now}")
        self._tell_style()
        theme.label(self.row("File name", self.body), ".mp4", muted=True).pack(side="right")
        name = self.field(self.body, self._name_text, self._rename, WRAP, live=True)
        name.pack(fill="x", pady=(0, 4))
        name.entry.pack_configure(fill="x")
        if not self._can_start(left_out):
            return
        above, below = (ctk.CTkFrame(self.body, fg_color="transparent", height=1) for _ in range(2))
        above.pack(fill="x")
        self._buttons(("Start", self.ws.start_render, "main"), ("Draft 480p", lambda: self.ws.start_render("draft"), "soft"))
        below.pack(fill="x")
        self._about = above, below
        self._tell_files()

    def _can_start(self, left_out) -> bool:
        m = self.model
        problem = "This folder is read-only: the video cannot be written here." if not m.writable else \
            "Everything is removed: there is nothing to render." if not m.seq.items else self._shown[3]
        if problem:
            WarningBox(self.body, problem).pack(fill="x", pady=6)
        elif left_out:
            WarningBox(self.body, "Will be left out:\n" + "\n".join(left_out[:5]) + ("\n…" if len(left_out) > 5 else "")).pack(
                fill="x", pady=6)
        return not problem

    def _idle_each(self, clips: list[str], left_out):
        """A file per clip."""
        m, n = self.model, len(clips)
        whole, chosen = f"All {len(m.seq.items)}", f"Selected: {len(m.selected_clips)}"
        if 0 < len(m.selected_clips) < len(m.seq.items):
            pick = theme.choice(self.body, [whole, chosen], lambda v: self._pick(only=v == chosen))
            pick.set(chosen if self.ws.only else whole)
            pick.pack(fill="x", pady=(0, 6))
        names = [os.path.basename(p) for p in self._outputs(clips, "full")]
        self._pair("Files" if n > 1 else "File", names[0] if n == 1 else f"{names[0]}\n{'…' if n > 2 else 'and'} {names[-1]}")
        self._pair("Folder", os.path.basename(each_folder(m.video)))
        self._tell_style()
        if mu.has_songs(m.spec["music"]):
            box = theme.tick(self.body, "With the music under each clip", lambda on: self._pick(each_music=on))
            box.select() if self.ws.each_music else box.deselect()
            box.pack(fill="x", pady=(6, 2))
        if not self._can_start(left_out):
            return
        full, draft = ([s for s in states if s != "none"] for states in self._shown[6])
        there = "All of these files exist" if len(full) == n else f"{len(full)} of these files exist{'s' if len(full) == 1 else ''}"
        if "older" in full:
            WarningBox(self.body, f"{there} already, older than the last edit. Start replaces them.").pack(fill="x", pady=6)
        elif full:
            self._note(f"{there} already and will be replaced.")
        old = self._left_over()
        if old:
            one = old == 1
            self._note(f"{old} file{'' if one else 's'} of an earlier render belong{'s' if one else ''} to no clip now and stay{'s' if one else ''} in the folder.")
        self._buttons(("Start", lambda: self.ws.start_render("full", clips), "main"),
                      ("Draft 480p", lambda: self.ws.start_render("draft", clips), "soft"))
        self._note("The drafts are older than the last edit." if "older" in draft else "Drafts are small and quick, and go into a folder of their own.")

    def _left_over(self) -> int:
        """Files of a render with more clips than there are now: they are told, never deleted."""
        names = {os.path.basename(p) for p in self._outputs(self.model.all_clips, "full")}
        base = re.escape(os.path.splitext(os.path.basename(self.model.video))[0])
        try:
            there = os.listdir(each_folder(self.model.video))
        except OSError:
            return 0
        return sum(bool(re.fullmatch(base + r"_\d{2,}\.mp4", n)) and n not in names for n in there)

    def _finished(self) -> str:
        """After Stop or an error: what there is."""
        res, clips = self.ws.job.result, self.ws.job.clips
        if clips is None or not res.outputs:
            return "No video was written."
        return f"{len(res.outputs)} of {len(clips)} files were finished."

    def _running(self, _):
        full, clips = self.ws.job.quality == "full", self.ws.job.clips
        self.title.configure(text=("Rendering" if full else "Rendering the draft") if clips is None else
                             f"Rendering {len(clips)} {'file' if full else 'draft'}{'s' if len(clips) > 1 else ''}")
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
        res, full = self.ws.job.result, self.ws.job.quality == "full"
        each, state = self.ws.job.clips is not None, self._shown[6][0 if full else 1]
        older = "older" in state if each else state == "older"
        self.title.configure(text="Done" if full else "Drafts done" if each else "Draft done")
        if each:
            self._pair("Files", str(len(res.outputs)))
        self._pair("Folder" if each else "File", os.path.basename(res.output))
        self._pair("Size", size_text(*(res.outputs if each else [res.output])))
        if older:
            WarningBox(self.body, "The edit was changed after this render was started: " + (
                "these files are" if each else "this file is") + " older than the last edit.").pack(fill="x", pady=6)
        if res.skipped:
            WarningBox(self.body, "Left out:\n" + "\n".join(res.skipped[:5])).pack(fill="x", pady=6)
        self._buttons(*([] if each else [("Play", self.ws.play_result, "soft")]),
                      ("Open folder", self.ws.open_result_folder, "soft" if each else "ghost"),
                      ("Render again", self.again, "main" if older else "ghost"))

    def _failed(self, _):
        self.title.configure(text="Render failed" if self.ws.job.quality == "full" else "Draft failed")
        why = self._shown[3] or trouble.explain(self.ws.job.result.error or "Unknown error", os.path.dirname(self.model.video))
        WarningBox(self.body, why).pack(fill="x", pady=6)
        self._note(f"{self._finished()} An older result was left as it is.")
        self._buttons(("Try again", lambda: self.ws.start_render(self.ws.job.quality, self.ws.job.clips), "main"), ("Details", self._details, "soft"))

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
