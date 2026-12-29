"""The Style of the whole video (page Style, from the button beside Render), and of single clips (a part of their page)."""
import tkinter as tk

import customtkinter as ctk
from PIL import Image

from core import style as st
from editor import theme
from editor.inspector.base import WRAP, Page

VIDEO, OWN = "Same as video", "Own"
NOTE_BG, CHOSEN = "#212327", "#1d3d5e"
STRENGTHS = {"Light": "light", "Normal": "normal", "Strong": "strong"}
BRIGHTER = {"Off": 0, "1": 1, "2": 2, "3": 3}
COLS, WIDTH = 3, WRAP     # of the pictures together
EDGE = 16                 # what a button adds around its picture


class Looks(ctk.CTkFrame):
    """The Styles as small pictures of the user's own video. Three beside each other, smaller in a low window."""

    def __init__(self, page: Page, pick, parent=None):
        """pick(name)"""
        super().__init__(parent or page, fg_color="transparent")
        self.page, self.pick = page, pick
        self._shown = self._asked = None
        self._low = None
        self._pics = page.ws.pictures.made
        self.tiles = {}
        for name, style in st.STYLES.items():
            self.tiles[name] = b = ctk.CTkButton(self, text=style.label, command=lambda n=name: self.pick(n), compound="top", corner_radius=6, border_width=2,
                                                 border_spacing=1, fg_color=theme.LINE, border_color=theme.LINE, hover_color=theme.HOVER, font=theme.font(12),
                                                 text_color=theme.TEXT if style.ready else theme.OFF)
        self.arrange()

    def arrange(self):
        low = self.page.ws.low
        if low == self._low:
            return
        self._low, w = low, WIDTH // COLS - 4
        wide = 44 if low else w - EDGE
        self._size = wide, round(wide * 9 / 16)
        for k, b in enumerate(self.tiles.values()):
            b.configure(width=w, height=self._size[1] + (20 if low else 24), font=theme.font(11 if low else 12))
            b.grid(row=k // COLS, column=k % COLS, padx=2, pady=1 if low else 2)
        self._paint_tiles()

    def _paint_tiles(self):
        for name, b in self.tiles.items():
            pic = self._pics.get(name) or Image.new("RGB", (16, 9), theme.VIDEO_BG)
            b.configure(image=ctk.CTkImage(light_image=pic, dark_image=pic, size=self._size))

    def sync(self, chosen: str | None, clip: str = ""):
        """`chosen` None = several. `clip`: the pictures are of this clip."""
        if chosen != self._shown:
            self._shown = chosen
            for name, b in self.tiles.items():
                on = name == chosen
                b.configure(border_color=theme.ACCENT if on else theme.LINE, fg_color=CHOSEN if on else theme.LINE)
        ws, how = self.page.ws, self.page.model.spec["style"]
        want = (clip, how["strength"], how["brighter"])
        if want != self._asked:
            fresh, self._asked = self._asked is None or self._asked[0] != clip, want
            if fresh:
                self._t = ws.moment_of(clip)
            ws.want_pictures(self._t, how["strength"], how["brighter"], self._show)

    def _show(self, pics):
        try:
            if self.winfo_exists():
                self._pics = pics
                self._paint_tiles()
        except tk.TclError:                    # the page went away meanwhile
            pass


class OwnStyle(ctk.CTkFrame):
    """Style of one clip or several: that of the video, or an own one."""

    def __init__(self, page: Page, ids, name: str):
        """ids() -> the clips"""
        super().__init__(page, fg_color="transparent")
        self.page, self.ids = page, ids
        theme.label(self, name, muted=True).pack(fill="x", pady=(10, 2))
        self.which = theme.choice(self, [VIDEO, OWN], self._which)
        self.which.pack(fill="x")
        self.looks = None

    def _styles(self) -> set[str]:
        seq = self.page.model.seq
        return {seq[i].clip.style for i in self.ids() if i in seq}

    def _which(self, value: str):
        m = self.page.model
        if not m.set_clip_style(self.ids(), "" if value == VIDEO else m.spec["style"]["name"]):
            self.sync()

    def _pick(self, name: str):
        if st.STYLES[name].ready:
            self.page.model.set_clip_style(self.ids(), name)
        else:
            self.page.ws.toast(st.STYLES[name].says)

    def sync(self):
        now = self._styles()
        self.which.set(VIDEO if now == {""} else OWN if "" not in now else "")
        if now and "" not in now:
            if self.looks is None:             # made when it is needed: seven buttons with pictures take a moment
                self.looks = Looks(self.page, self._pick, self)
            if not self.looks.winfo_manager():
                self.looks.pack(anchor="w", pady=(4, 0))
            self.looks.sync(next(iter(now)) if len(now) == 1 else None, self.ids()[0])
        elif self.looks is not None:
            self.looks.pack_forget()

    def squeeze(self):
        if self.looks is not None:
            self.looks.arrange()


class StylePage(Page):
    """One choice for the whole video."""
    TITLE = "Style"

    def build(self):
        self.scope = theme.label(self.title.master, "", muted=True)
        self.scope.pack(side="left", padx=8)
        self.parts = ctk.CTkFrame(self, fg_color="transparent")          # first: what is shown in it must lie above it
        self.parts.pack(fill="x")
        self.parts.grid_columnconfigure(1, weight=1)
        self.bright_name = theme.label(self, "Brighter", muted=True)
        self.bright = theme.choice(self, list(BRIGHTER), lambda v: self.ws.pick_style(brighter=BRIGHTER[v]))
        self.look_name = theme.label(self, "Look", muted=True)
        self.looks = Looks(self, self._pick)
        self.says = ctk.CTkFrame(self, fg_color=NOTE_BG, corner_radius=6)
        self.note = theme.label(self.says, "", wrap=WRAP - 16)
        self.strength_name = theme.label(self, "Strength of the colours", muted=True)
        self.strength = theme.choice(self, list(STRENGTHS), lambda v: self.ws.pick_style(strength=STRENGTHS[v]))
        self.squeeze()

    def squeeze(self):
        """A low window has room for the pictures and the two rows when the words stand beside them."""
        low = self.ws.low
        self.looks.arrange()
        self.strength_name.configure(text="Strength" if low else "Strength of the colours")
        rows = ((self.bright_name, self.bright, 6), (self.look_name, self.looks, 2), (self.says, None, 2), (self.strength_name, self.strength, 8))
        for name, what, _ in rows:
            for w in filter(None, (name, what)):
                w.grid_forget()
        self.note.pack(fill="x", padx=8, pady=2 if low else 6)
        r = 0
        for name, what, gap in rows:
            gap = 2 if low else gap
            if what is None:
                name.grid(in_=self.parts, row=r, column=0, columnspan=2, sticky="ew", pady=(gap, 4))
            elif what is self.looks:
                if not low:
                    name.grid(in_=self.parts, row=r, column=0, columnspan=2, sticky="w", pady=(gap, 0))
                    r += 1
                what.grid(in_=self.parts, row=r, column=0, columnspan=2, sticky="w")
            elif low:
                name.grid(in_=self.parts, row=r, column=0, sticky="w", padx=(0, 8))
                what.grid(in_=self.parts, row=r, column=1, sticky="ew", pady=2)
            else:
                name.grid(in_=self.parts, row=r, column=0, columnspan=2, sticky="w", pady=(gap, 2))
                r += 1
                what.grid(in_=self.parts, row=r, column=0, columnspan=2, sticky="ew")
            r += 1

    def _pick(self, name: str):
        style = st.STYLES[name]
        if style.ready:
            self.ws.pick_style(name=name)
        self.note.configure(text=style.says)

    def sync(self):
        super().sync()
        now, own = self.model.spec["style"], self.model.own_styles
        self.scope.configure(text=f"{own} clip{'s have their' if own > 1 else ' has its'} own" if own else "for the whole video")
        self.bright.set(next(k for k, v in BRIGHTER.items() if v == now["brighter"]))
        self.strength.set(next(k for k, v in STRENGTHS.items() if v == now["strength"]))
        self.strength.configure(state="normal" if now["name"] != st.NONE or own else "disabled")
        self.note.configure(text=st.STYLES[now["name"]].says)
        self.looks.sync(now["name"])
