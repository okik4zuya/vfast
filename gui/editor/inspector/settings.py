"""Settings: the ElevenLabs key."""
from tkinter import messagebox

import customtkinter as ctk

from editor import key_store, theme
from editor.inspector.base import WRAP, Page
from editor.inspector.voice import KeyForm


class SettingsPage(Page):
    TITLE = "Settings"

    def build(self):
        self.heading("ElevenLabs")
        self.changing, self.body, self.form, self._shown = False, None, None, None

    def sync(self):
        e = self.ws.eleven
        if self.changing and e.key != self._shown[0]:
            self.changing = False                      # the new key was taken
        now = (e.key, self.changing, e.busy, e.note)
        if now == self._shown:
            return
        rebuild = self._shown is None or now[:2] != self._shown[:2] or self.form is None
        self._shown = now
        if not rebuild:
            self.form.sync()
            return
        if self.body is not None:
            self.body.destroy()
        self.body, self.form = ctk.CTkFrame(self, fg_color="transparent"), None
        self.body.pack(fill="x")
        if e.key and not self.changing:
            self._known(e)
        else:
            self.form = KeyForm(self.body, self.ws, (lambda: self._change(False)) if e.key else None)
            self.form.pack(fill="x")

    def _known(self, e):
        r = self.row("Key", self.body)
        theme.label(r, key_store.masked(e.key)).pack(side="right")
        r = ctk.CTkFrame(self.body, fg_color="transparent")
        r.pack(fill="x", pady=(6, 4))
        idle = "disabled" if e.busy else "normal"
        theme.button(r, "Check", e.check, "soft", state=idle).pack(side="left", padx=(0, 6))
        theme.button(r, "Change", lambda: self._change(True), "soft", state=idle).pack(side="left", padx=(0, 6))
        theme.button(r, "Remove", self._remove, "danger", state=idle).pack(side="left")
        text = "Checking…" if e.busy == "check" else e.note.text if e.note else "Not checked yet. A check is free."
        theme.label(self.body, text, wrap=WRAP, text_color=theme.WARN_TEXT if e.note and not e.note.good else theme.MUTED).pack(
            fill="x", pady=(2, 0))

    def _change(self, on: bool):
        self.changing = on
        if on:
            self.ws.eleven.note = None
        self.sync()

    def _remove(self):
        if messagebox.askyesno("Remove the key", "Remove the ElevenLabs key from this computer? The Voiceover panel of vfast uses "
                               "the same key. ElevenLabs does not show a key a second time.", icon="warning",
                               parent=self.winfo_toplevel()):
            self.ws.eleven.remove()
