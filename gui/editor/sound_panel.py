"""What an audio project shows in place of the picture: the file, a large clock, Play, and the clip under the playhead."""
import customtkinter as ctk

from editor import theme


class SoundPanel(ctk.CTkFrame):
    def __init__(self, parent, name: str, on_play):
        super().__init__(parent, fg_color="transparent")
        self.name = theme.label(self, name, muted=True)
        self.name.pack()
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(pady=(2, 8))
        self.now, self.whole = theme.label(row, size=34, bold=True), theme.label(row, size=16, muted=True)
        self.now.pack(side="left")
        self.whole.pack(side="left", padx=(10, 0), pady=(12, 0))
        self.play = theme.button(self, "▶  Play", on_play, "soft", 120)
        self.play.pack()
        self.clip = theme.label(self, muted=True)
        self.clip.pack(pady=(8, 0))

    def show(self, t: float, total: float, clip: str):
        """`clip`: the one under the playhead, "" = none."""
        for w, text in ((self.now, theme.clock(t, 2)), (self.whole, f"/ {theme.clock(total, 2)}"), (self.clip, clip)):
            if w.cget("text") != text:                   # called 30 times a second
                w.configure(text=text)

    def playing(self, on: bool):
        self.play.configure(text="❚❚  Pause" if on else "▶  Play")
