"""Page of a selected overlay: Text, Blur or Image."""
import os
from tkinter import colorchooser

import customtkinter as ctk

from editor import theme
from editor.inspector.base import WRAP, BlockPage

COLORS = ("white", "#ffd43b", "#ff6b6b", "#69db7c", "#74c0fc", "black")
BACKS = {"None": None, "Dark": "black@0.6", "Black": "black", "White": "white"}


class OverlayPage(BlockPage):
    BOX_H = (74, 44)

    def options(self):
        getattr(self, "_" + self.data["type"])()
        self.order = theme.label(self, "Order", muted=True)
        self.stack = self.row()
        self.back_button = theme.button(self.stack, "Send backward", lambda: self.model.restack(self.row_id, -1), "soft")
        self.front_button = theme.button(self.stack, "Bring forward", lambda: self.model.restack(self.row_id, 1), "soft")
        for b in (self.back_button, self.front_button):
            b.pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.where = theme.label(self, "Position in the video", muted=True)
        self.where.pack(fill="x", pady=(10, 2))
        self.move = theme.button(self, "Move on the video", self.ws.toggle_move, "soft")
        self.move.pack(fill="x", pady=(2, 4))
        keys = ("x", "y", "w", "h") if self.data["type"] == "blur" else ("x", "y", "w") if self.data["type"] == "image" else ("x", "y")
        for pair in (keys[:2], keys[2:]):
            if not pair:
                continue
            r = self.row()
            for key in pair:
                theme.label(r, {"x": "X", "y": "Y", "w": "Width", "h": "Height"}[key], muted=True, width=40).pack(side="left")
                self.field(r, lambda k=key: str(self.data.get(k, "")), lambda text, k=key: self._set_box(k, text), 58).pack(
                    side="left", padx=(0, 12))

    def _set_box(self, key: str, text: str) -> str:
        try:
            self.model.place(self.row_id, **{key: int(float(text))})
            return ""
        except (ValueError, OverflowError):
            self.ws.toast("Position and size are whole numbers of pixels.")
            return "bad"

    # ---- text ------------------------------------------------------------------------------------------------
    def _text(self):
        self.box = theme.Textbox(self, height=self.BOX_H[self.ws.low], corner_radius=6, fg_color=theme.VIDEO_BG, border_color=theme.RAISED,
                                  border_width=1, text_color=theme.TEXT, font=theme.font(12), wrap="word")
        self.box.pack(fill="x", pady=(8, 4))
        self.box.bind("<KeyRelease>", lambda e: self._typed())
        for seq in ("<<Paste>>", "<<Cut>>"):
            self.box.bind(seq, lambda e: self.after_idle(self._typed))
        r = self.row("Size")
        self.field(r, lambda: str(self.data.get("size", "")), self._set_size, 58, live=True).pack(side="right")
        r = self.row("Colour")
        theme.button(r, "…", self._other_color, width=26).pack(side="right")
        self.dots = {}
        for color in reversed(COLORS):
            b = ctk.CTkButton(r, text="", width=20, height=20, corner_radius=10, fg_color=color, hover_color=color,
                              border_color="#ffffff", command=lambda c=color: self.model.update_row("overlay", self.row_id, color=c))
            b.pack(side="right", padx=2)
            self.dots[color] = b
        self.heading("Background")
        self.back = theme.choice(self, list(BACKS), lambda v: self.model.update_row("overlay", self.row_id, bg=BACKS[v]))
        self.back.pack(fill="x")

    def _typed(self):
        text = self.box.get("1.0", "end-1c")
        if self.data and text != str(self.data.get("text") or ""):
            self.model.update_row("overlay", self.row_id, "text", text=text)

    def _set_size(self, text: str) -> str:
        try:
            size = int(float(text))
        except (ValueError, OverflowError):
            size = 0
        if not 8 <= size <= 500:
            return "bad"
        self.model.update_row("overlay", self.row_id, "size", size=size)
        return ""

    def _other_color(self):
        _, color = colorchooser.askcolor(parent=self.winfo_toplevel(), title="Text colour")
        if color:
            self.model.update_row("overlay", self.row_id, color=color)

    # ---- blur --------------------------------------------------------------------------------------------------
    def _blur(self):
        r = self.row("Strength")
        self.strength_text = theme.label(r)
        self.strength_text.pack(side="right")
        self.strength = ctk.CTkSlider(self, from_=2, to=60, number_of_steps=58, height=16, progress_color=theme.OFF,
                                      button_color=theme.TEXT, button_hover_color=theme.TEXT, fg_color=theme.LINE,
                                      command=lambda v: self.model.update_row("overlay", self.row_id, "strength", strength=round(v)))
        self.strength.pack(fill="x", pady=(2, 4))

    # ---- image -------------------------------------------------------------------------------------------------
    def _image(self):
        self.file = theme.label(self, wrap=WRAP)
        self.file.pack(fill="x", pady=(8, 2))
        theme.button(self, "Choose another image", self._replace, "soft").pack(fill="x", pady=2)

    def _replace(self):
        path = self.ws.ask_image()
        if path:
            self.model.replace_image(self.row_id, path)

    def commit(self):
        if self.data and hasattr(self, "box"):
            self._typed()
        super().commit()

    def sync(self):
        fx = self.data
        if not fx:
            return
        super().sync()
        can = [self.model.can_restack(self.row_id, s) for s in (-1, 1)]
        for w in (self.order, self.stack):
            w.pack_forget()
        if any(can):                                   # only where another overlay is on at the same time
            self.order.pack(fill="x", pady=(10, 2), before=self.where)
            self.stack.pack(fill="x", before=self.where)
        for b, yes in zip((self.back_button, self.front_button), can):
            b.configure(state="normal" if yes else "disabled")
        self.move.configure(text="Done moving" if self.ws.moving else "Move on the video")
        if fx["type"] == "text":
            text = str(fx.get("text") or "")
            if self.box.get("1.0", "end-1c") != text:
                self.box.delete("1.0", "end")
                self.box.insert("1.0", text)
            for color, b in self.dots.items():
                b.configure(border_width=2 if color == fx.get("color") else 0)
            self.back.set(next((n for n, v in BACKS.items() if v == fx.get("bg")), ""))
        elif fx["type"] == "blur":
            self.strength.set(int(fx.get("strength", 20)))
            self.strength_text.configure(text=str(fx.get("strength", 20)))
        else:
            self.file.configure(text=os.path.basename(str(fx.get("path") or "")))
