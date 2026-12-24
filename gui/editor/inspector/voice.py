"""Page of a selected cue, and the parts about the voice that the Project page shows too: microphone, voice, key."""
import os

import customtkinter as ctk

from core import vo_record as vr
from core import voiceover as vo
from editor import key_store, theme
from editor.inspector.base import WRAP, BlockPage

SOURCES = {"My recording": "recorded", "ElevenLabs": "elevenlabs"}
NO_MIC, LOOKING, RESCAN = "No microphone found", "Looking for microphones…", "Look again…"
OTHER_VOICE = "Another voice ID…"


def source_name(model) -> str:
    return next((n for n, e in SOURCES.items() if e == model.spec["voice"]["engine"]), "")


class KeyForm(ctk.CTkFrame):
    """Type or paste a key. It is checked (free) before it is stored."""

    def __init__(self, parent, ws, on_cancel=None):
        super().__init__(parent, fg_color="transparent")
        self.eleven = ws.eleven
        theme.label(self, "Paste your ElevenLabs key (elevenlabs.io, Developers, API Keys):", muted=True, wrap=WRAP).pack(fill="x")
        self.entry = theme.entry(self, WRAP, show="•")
        self.entry.pack(fill="x", pady=(4, 4))
        self.entry.bind("<Return>", lambda e: self.save())
        r = ctk.CTkFrame(self, fg_color="transparent")
        r.pack(fill="x")
        self.button = theme.button(r, "Save key", self.save, "soft")
        self.button.pack(side="left")
        if on_cancel:
            theme.button(r, "Cancel", on_cancel).pack(side="left", padx=4)
        self.said = theme.label(self, "", wrap=WRAP, text_color=theme.WARN_TEXT)
        self.said.pack(fill="x", pady=(4, 0))
        theme.label(self, "It is kept in your Windows user settings, where the Voiceover panel of vfast finds it too.",
                    muted=True, wrap=WRAP).pack(fill="x", pady=(2, 0))
        self.sync()

    def save(self):
        why = self.eleven.save(self.entry.get())
        if why:
            self.said.configure(text=why)

    def sync(self):
        e = self.eleven
        self.button.configure(text="Checking…" if e.busy else "Save key", state="disabled" if e.busy else "normal")
        self.said.configure(text=e.note.text if e.note and not e.note.good else "")


class MicRow(ctk.CTkFrame):
    def __init__(self, parent, ws):
        super().__init__(parent, fg_color="transparent")
        self.mics = ws.mics
        theme.label(self, "Microphone", muted=True).pack(fill="x")
        self.menu = theme.dropdown(self, self._chosen)
        self.menu.pack(fill="x", pady=(2, 0))
        self.mics.want()
        self.sync()

    def _chosen(self, name: str):
        if name == RESCAN:
            self.mics.want(again=True)
        elif name in (self.mics.names or []):
            self.mics.choose(name)
        self.sync()

    def sync(self):
        m = self.mics
        now = LOOKING if m.looking or m.names is None else m.ready or (f"{m.wanted} (not found)" if m.wanted else NO_MIC)
        self.menu.configure(values=[*(m.names or []), RESCAN])
        self.menu.set(now)


class VoiceRow(ctk.CTkFrame):
    """The voice of this video: from the list, or by its ID (a restricted key cannot read the list)."""

    def __init__(self, parent, ws):
        super().__init__(parent, fg_color="transparent")
        self.ws, self.model, self.eleven = ws, ws.model, ws.eleven
        self.by_id = False
        theme.label(self, "Voice", muted=True).pack(fill="x")
        self.menu = theme.dropdown(self, self._chosen)
        self.id_box = ctk.CTkFrame(self, fg_color="transparent")
        theme.label(self.id_box, "Voice ID", muted=True).pack(side="left")
        self.entry = theme.entry(self.id_box, 160)
        self.entry.pack(side="right")
        for seq in ("<Return>", "<FocusOut>"):
            self.entry.bind(seq, lambda e: self.commit())
        self.note = theme.label(self, "", muted=True, wrap=WRAP)
        self.eleven.want_voices()
        self.sync()

    def _chosen(self, label: str):
        v = self.eleven.labels().get(label)
        self.by_id = label == OTHER_VOICE
        if v:
            self.model.set_voice(voice_id=v.voice_id, voice_name=v.name)
        self.sync()

    def commit(self):
        text, now = self.entry.get().strip(), self.model.spec["voice"]["voice_id"]
        if not self.id_box.winfo_manager() or text == now or not text:
            return
        if not vo.valid_voice_id(text):
            self.ws.toast("This is not a voice ID. It looks like JBFqnCBsd6RMkjVDRZzb.")
            return
        known = next((v.name for v in self.eleven.voices if v.voice_id == text), "")
        self.model.set_voice(voice_id=text, voice_name=known)

    def sync(self):
        e, voice = self.eleven, self.model.spec["voice"]
        labels = e.labels()
        now = next((n for n, v in labels.items() if v.voice_id == voice["voice_id"]), "")
        by_id = self.by_id or not labels or bool(voice["voice_id"] and not now)
        if labels:
            self.menu.configure(values=[*labels, OTHER_VOICE])
            self.menu.set(OTHER_VOICE if by_id else now or "Choose a voice")
            self.menu.pack(fill="x", pady=(2, 0))
        else:
            self.menu.pack_forget()
        text = "Reading the voices…" if e.busy == "voices" else \
            e.note.text if e.note and not e.note.good else \
            "This key may not read the list of voices. Copy the ID of a voice at elevenlabs.io." if e.unlisted and by_id else ""
        for w in (self.id_box, self.note):
            w.pack_forget()
        if by_id and e.busy != "voices":
            self.id_box.pack(fill="x", pady=(4, 0))
            if self.focus_get() is not self.entry._entry and self.entry.get() != voice["voice_id"]:
                self.entry.delete(0, "end")
                self.entry.insert(0, voice["voice_id"])
        if text:
            self.note.configure(text=text)
            self.note.pack(fill="x", pady=(2, 0))


class VoiceSetup(ctk.CTkFrame):
    """What the voice source of this video needs: a microphone, or a key and then a voice."""

    def __init__(self, parent, ws):
        super().__init__(parent, fg_color="transparent")
        self.ws, self.part = ws, None
        self.sync()

    @property
    def ready(self) -> bool:
        return not isinstance(self.part, KeyForm)

    def sync(self):
        cls = MicRow if self.ws.model.spec["voice"]["engine"] == "recorded" else VoiceRow if self.ws.eleven.key else KeyForm
        if type(self.part) is cls:
            self.part.sync()
            return
        if self.part is not None:
            self.part.destroy()
        self.part = cls(self, self.ws)
        self.part.pack(fill="x")

    def commit(self):
        if isinstance(self.part, VoiceRow):
            self.part.commit()


def put_text(box, text: str):
    """Another text in the box (undo, another cue); the cursor stays where it was as far as possible."""
    at = box.index("insert")
    box.delete("1.0", "end")
    box.insert("1.0", text)
    box.mark_set("insert", at)


def step_keys(box, ws):
    """Ctrl+Up / Down in a text box: Tk would move the cursor by a paragraph first."""
    def go(event, n):
        if event.state & 1:                        # with Shift: select, as Tk does
            return None
        ws.step_cue(n)
        return "break"
    for key, n in (("Up", -1), ("Down", 1)):
        box.bind(f"<Control-{key}>", lambda e, n=n: go(e, n))


class CuePage(BlockPage):
    BOX_H = (96, 44)                   # the smallest; it grows with the text while the panel has room
    ZEN_PART = 0.4                     # in zen mode the panel is as high as the page: the box ends at this part of the screen

    def build(self):
        self._fit_job = None
        self.steps = []
        for text, n in (("‹", -1), ("›", 1)):
            b = theme.button(self.title.master, text, lambda n=n: self.ws.step_cue(n), width=26)
            b.pack(side="left", padx=(6 if n < 0 else 0, 0))
            self.steps.append(b)
        self.script = theme.button(self.title.master, "Script", self.ws.show_script)
        self.script.pack(side="right")
        self.times(end=False)
        self.box = theme.Textbox(self, height=self.BOX_H[self.ws.low], corner_radius=6, fg_color=theme.VIDEO_BG, border_color=theme.RAISED,
                                  border_width=1, text_color=theme.TEXT, font=theme.font(13), wrap="word")
        self.box.pack(fill="x", pady=(8, 4))
        step_keys(self.box, self.ws)
        self.box._textbox.bind("<KeyPress>", lambda e: self._fit_soon(), add="+")       # at once, else the scrollbar flashes up
        self.box._textbox.bind("<Configure>", lambda e: self._fit_soon(), add="+")      # another width: other line breaks
        self.bind("<Configure>", lambda e: self._fit_soon(), add="+")                   # what stands below it changed
        self.box.bind("<KeyRelease>", lambda e: self._typed())
        for seq in ("<<Paste>>", "<<Cut>>"):
            self.box.bind(seq, lambda e: self.after_idle(self._typed))
        self.room, self.speech = self.value("Time available"), self.value("Speech")
        self.area, self._shown, self.clock = None, None, None
        self.setup = VoiceSetup(self, self.ws)
        self.setup.pack(fill="x", pady=(8, 0))
        r = self.row()
        theme.button(r, "Delete cue", self.ws.delete_selected, "danger").pack(side="left")
        self.other = theme.button(r, "", lambda: self.ws.show_block())
        self.other.pack(side="right")
        self.low = r

    def show(self, cue_id: str):
        """Another cue on the same page."""
        if cue_id != self.row_id:
            self.commit()
            self.row_id, self.warnings.key = cue_id, (self.track, cue_id)
            self.box.mark_set("insert", "1.0")
        self.sync()

    def edit(self, cue_id: str):
        self.box.focus_set()
        self.box.see("insert")

    # ---- height of the text box -------------------------------------------------------------------------------------
    def squeeze(self):
        self._fit_soon()

    room_changed = squeeze

    def _fit_soon(self):
        if self._fit_job is None:
            self._fit_job = self.after_idle(self._fit)

    def _fit(self):
        """As high as its text, at most what the rest of the page leaves free in the panel, at least BOX_H."""
        self._fit_job = None
        text, k = self.box._textbox, self.ws.scale
        if text.winfo_width() <= 1:                # not on the screen yet; <Configure> comes
            return
        lines = int(self.tk.call(text, "count", "-update", "-displaylines", "1.0", "end-1c") or 0) + 1
        line = int(self.tk.call("font", "metrics", text.cget("font"), "-displayof", text, "-linespace"))
        need = lines * line + 2 * int(str(text.cget("pady"))) + 2 * round(6 * k) + 2       # 6: corner radius, the air CTk leaves
        if self.ws.zen:
            room = self.ZEN_PART * self.ws.winfo_height()
        else:
            room = self.ws.panel._parent_canvas.winfo_height() - (self.winfo_reqheight() - self.box.winfo_reqheight()) - 4
        height = round(max(min(need, room), self.BOX_H[self.ws.low] * k) / k)
        if height != self.box.cget("height"):
            self.box.configure(height=height)
            self.box.after_idle(lambda: self.box.see("insert") if self.box.winfo_exists() else None)

    def destroy(self):
        if self._fit_job is not None:
            self.after_cancel(self._fit_job)
        super().destroy()

    def _typed(self):
        text = self.box.get("1.0", "end-1c")
        if self.data and text != self.data["text"]:
            self.model.update_row("voice", self.row_id, "text", text=text)

    def commit(self):
        if self.data:
            self._typed()
            self.setup.commit()
        super().commit()

    # ---- showing ------------------------------------------------------------------------------------------------
    def sync(self):
        if not self.data:
            return
        super().sync()
        if self.box.get("1.0", "end-1c") != self.data["text"]:
            put_text(self.box, self.data["text"])
        for b, n in zip(self.steps, (-1, 1)):
            state = "normal" if self.model.cue_beside(self.row_id, n) and not self.ws.rec.busy else "disabled"
            if state != b.cget("state"):           # configure() draws it anew, at every key
                b.configure(state=state)
        self._budget()
        self.setup.sync()
        self.other.configure(text=f"{source_name(self.model)}  ›")
        self._area()
        self._fit_soon()

    def _budget(self):
        b, nxt = self.model.cue_budget(self.row_id), self.model.next_cue(self.row_id)
        if b is None or b.slot is None:
            self.room.configure(text="none")
        else:
            self.room.configure(text=f"{b.slot:.1f} s, until " + (self.model.name("voice", nxt) if nxt else "the end"))
        text = "" if b is None or (not b.words and not b.measured) else \
            f"{b.seconds:.1f} s" if b.measured else f"about {b.seconds:.1f} s, {b.words} word{'s' if b.words != 1 else ''}"
        self.speech.configure(text=text or "no text yet", text_color=theme.WARN_TEXT if b and b.status == "over" else theme.TEXT)

    def _area(self):
        """The buttons and the takes; built anew only when something about them changed (not at every key)."""
        ws, rec, cue = self.ws, self.ws.rec, self.data
        recorded = self.model.spec["voice"]["engine"] == "recorded"
        mine, state = rec.cue == self.row_id, self.model.cue_state(self.row_id)
        if mine and rec.busy:
            now = ("recording", rec.state)
        elif recorded:
            now = ("takes", rec.busy, tuple((t["id"], t["duration"], self._take_note(t)) for t in cue["takes"]), cue["take"],
                   state, ws.cue_player.cue == self.row_id, rec.notes.get(self.row_id, ""))
        elif not self.setup.ready:
            now = ("no key",)
        else:
            e = ws.eleven
            now = ("made", e.busy, e.cue == self.row_id, state, ws.cue_player.cue == self.row_id, bool(cue["text"].strip()),
                   e.problems.get(self.row_id, ""))
        if now != self._shown:
            self._shown = now
            if self.area is not None:
                self.area.destroy()
            self.area = ctk.CTkFrame(self, fg_color="transparent", height=1)
            self.area.pack(fill="x", pady=(10, 6), before=self.low)
            self.clock = None
            {"recording": self._recording, "takes": self._takes, "no key": lambda: None, "made": self._made}[now[0]]()
        if self.clock is not None:
            self._tick()

    def _buttons(self, *rows):
        r = ctk.CTkFrame(self.area, fg_color="transparent")
        r.pack(fill="x")
        for text, command, kind, on in rows:
            theme.button(r, text, command, kind, state="normal" if on else "disabled").pack(side="left", padx=(0, 6))

    def _say(self, text: str, warn: bool = False):
        theme.label(self.area, text, wrap=WRAP, text_color=theme.WARN_TEXT if warn else theme.MUTED).pack(fill="x", pady=(6, 0))

    def _play_button(self, state: str):
        playing = self.ws.cue_player.cue == self.row_id
        return ("■ Stop" if playing else "▶ Play", self.ws.toggle_cue, "soft", state in ("ok", "stale") and not self.ws.rec.busy)

    # ---- recording ---------------------------------------------------------------------------------------------------
    def _recording(self):
        if self.ws.rec.state == "finish":
            self._say("Finishing the take…")
            return
        self.clock = theme.label(self.area, "", size=20, bold=True, text_color=theme.REC)
        self.clock.pack(fill="x")
        self.bar = ctk.CTkProgressBar(self.area, height=4, corner_radius=2, fg_color=theme.RAISED, progress_color=theme.REC)
        self.bar.pack(fill="x", pady=(4, 8))
        counting = self.ws.rec.state == "count"
        self._buttons(("Cancel" if counting else "■ Stop", self.ws.rec.stop, "soft", True))

    def _tick(self):
        rec, b = self.ws.rec, self.model.cue_budget(self.row_id)
        room = b.slot if b and b.slot else 0.0
        if rec.state == "count":
            self.clock.configure(text=f"Speak in {rec.count}…")
            self.bar.set(0)
            return
        over = room and rec.seconds > room
        self.clock.configure(text=f"● {rec.seconds:.1f} s" + (f" of {room:.1f} s" if room else ""),
                             text_color=theme.WARN_TEXT if over else theme.REC)
        self.bar.set(min(rec.seconds / room, 1.0) if room else 0)

    def _take_note(self, take: dict) -> str:
        if not os.path.isfile(vr.take_path(self.model.home, take["file"])):
            return "file is gone"
        return "another text" if take["text_hash"] and take["text_hash"] != vo.text_hash(self.data["text"]) else ""

    def _takes(self):
        cue, rec, state = self.data, self.ws.rec, self._shown[4]
        self._buttons(("● Record", self.ws.record, "soft", not rec.busy), self._play_button(state))
        if rec.notes.get(self.row_id):
            self._say(rec.notes[self.row_id], True)
        for t in cue["takes"]:
            chosen, note = t["id"] == cue["take"], self._take_note(t)
            r = ctk.CTkFrame(self.area, fg_color="transparent")
            r.pack(fill="x", pady=(6 if t is cue["takes"][0] else 1, 0))
            theme.button(r, "✕", lambda i=t["id"]: self.model.drop_take(self.row_id, i), width=26,
                         state="disabled" if rec.busy else "normal").pack(side="right")
            b = theme.button(r, f"{'◉' if chosen else '○'}  Take {t['id'][1:]} · {t['duration']:.1f} s" + (f" · {note}" if note else ""),
                             lambda i=t["id"]: self.model.choose_take(self.row_id, i), "soft" if chosen else "ghost", anchor="w")
            b.pack(side="left", fill="x", expand=True)

    # ---- ElevenLabs --------------------------------------------------------------------------------------------------------
    def _made(self):
        _, busy, making, state, _, text, problem = self._shown
        label = "Generating…" if making else "Generate" if state == "none" else "Generate again"
        self._buttons((label, self.ws.generate, "soft", text and state != "ok" and not busy), self._play_button(state))
        if problem:
            self._say(problem, True)
        elif state == "ok":
            self._say("The voice is up to date.")
        elif text and not making:
            self._say(f"Generate sends {len(self.data['text'].strip())} characters to ElevenLabs, which uses credits.")
