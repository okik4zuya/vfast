"""First screen: Open a video or audio, and the files opened lately."""
import os

import customtkinter as ctk

from editor import recent, theme


class StartScreen(ctk.CTkFrame):
    def __init__(self, parent, on_browse, on_open, problem: str = "", can_open: bool = True, on_retry=None):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0)
        self.on_open = on_open
        box = ctk.CTkFrame(self, fg_color="transparent")
        box.place(relx=0.5, rely=0.46, anchor="center")
        theme.label(box, "vfast Editor", size=18, bold=True).pack(anchor="w", pady=(0, 14))
        self.open_button = ctk.CTkButton(box, text="Open a video or audio", command=on_browse, width=460, height=110, corner_radius=12,
                                         fg_color="transparent", hover_color=theme.HOVER, border_width=1, border_color=theme.OFF,
                                         text_color=theme.TEXT, font=theme.font(14, True), text_color_disabled=theme.OFF,
                                         state="normal" if can_open else "disabled")
        self.open_button.pack()
        self.message = theme.label(box, problem, wrap=450, text_color=theme.WARN_TEXT)
        self.message.pack(fill="x", pady=(8, 0))
        self.moving = theme.Moving(box, width=460)            # while a file is being opened
        self.list = ctk.CTkFrame(box, fg_color="transparent")
        self.list.pack(fill="x", pady=(8, 0))
        if can_open:
            self.refresh()
        else:
            theme.button(self.list, "Look again", on_retry, "soft").pack(anchor="w")

    def say(self, text: str, busy: bool = False):
        self.message.configure(text=text, text_color=theme.TEXT if busy else theme.WARN_TEXT)
        if busy:
            self.moving.pack(pady=(8, 0), before=self.message)
            self.moving.start()
        else:
            self.moving.stop()
            self.moving.pack_forget()

    def refresh(self):
        for w in self.list.winfo_children():
            w.destroy()
        paths = recent.videos()
        if not paths:
            return
        theme.label(self.list, "Recent", muted=True).pack(fill="x", pady=(0, 4))
        for path in paths:
            there = os.path.isfile(path)
            r = ctk.CTkFrame(self.list, fg_color="transparent", corner_radius=6, height=34)
            r.pack(fill="x")
            r.pack_propagate(False)
            theme.button(r, "✕", lambda p=path: self._forget(p), width=28).pack(side="right")
            name = theme.label(r, os.path.basename(path), text_color=theme.TEXT if there else theme.OFF)
            name.pack(side="left", padx=(8, 0))
            where = theme.label(r, _short(os.path.dirname(path)) if there else "File not found", muted=True,
                                **({} if there else {"text_color": theme.WARN_TEXT}))
            where.pack(side="right", padx=8)
            for w in (r, name, where):
                w.bind("<Button-1>", lambda e, p=path: self._choose(p))
                w.bind("<Enter>", lambda e, r=r: r.configure(fg_color=theme.HOVER))
                w.bind("<Leave>", lambda e, r=r: r.configure(fg_color="transparent"))

    def _choose(self, path: str):
        if os.path.isfile(path):
            self.on_open(path)
        else:
            self.say(f"{path} is not there any more. ✕ takes it off the list.")
            self.refresh()

    def _forget(self, path: str):
        recent.forget(path)
        self.say("")
        self.refresh()


def _short(folder: str, most: int = 34) -> str:
    return folder if len(folder) <= most else "…" + folder[-(most - 1):]
