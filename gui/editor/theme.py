"""Look of vfast Editor (from the agreed mockup, memory `vfast-editor.md` > Style) and the few widgets every page uses."""
import os
import tkinter as tk
from tkinter import font as tkfont

import customtkinter as ctk
from PIL import Image, ImageDraw

BG, VIDEO_BG, LINE = "#18191b", "#111214", "#25272a"
RAISED, HOVER = "#34363a", "#2b2d31"
TEXT, MUTED, OFF = "#ececec", "#a5a7ab", "#5e6166"
ACCENT, ACCENT_TEXT, ACCENT_HOVER = "#378add", "#042c53", "#85b7eb"
DANGER = "#f09595"
WARN_BG, WARN_TEXT = "#633806", "#fac775"
BAD, REC = "#e24b4a", "#ff6b6b"
# (fill, text) per track
TRACK = {"clips": ("#085041", "#9fe1cb"), "overlay": ("#3c3489", "#cecbf6"),
         "voice": ("#633806", "#fac775"), "music": ("#0c447c", "#b5d4f4")}


def font(size: int = 12, bold: bool = False) -> ctk.CTkFont:
    return ctk.CTkFont(family="Segoe UI", size=size, weight="bold" if bold else "normal")


def label(parent, text: str = "", muted: bool = False, size: int = 12, bold: bool = False, wrap: int = 0, **kw):
    kw.setdefault("text_color", MUTED if muted else TEXT)
    return ctk.CTkLabel(parent, text=text, font=font(size, bold), anchor="w", justify="left", wraplength=wrap,
                        height=20, **kw)


def button(parent, text: str, command, kind: str = "ghost", width: int = 0, **kw):
    """kind: ghost (flat) | soft (raised) | main (the accent, one per screen) | danger (red text)"""
    fill = {"ghost": "transparent", "soft": RAISED, "main": ACCENT, "danger": "transparent"}[kind]
    ink = {"main": ACCENT_TEXT, "danger": DANGER}.get(kind, TEXT)
    b = ctk.CTkButton(parent, text=text, command=command, width=width or 10, height=28, corner_radius=6, fg_color=fill,
                      text_color=ink, hover_color=ACCENT_HOVER if kind == "main" else HOVER, font=font(12, kind == "main"),
                      text_color_disabled=OFF, **kw)
    return b


def set_kind(b, kind: str):
    b.configure(fg_color=ACCENT if kind == "main" else RAISED if kind == "soft" else "transparent",
                text_color=ACCENT_TEXT if kind == "main" else TEXT,
                hover_color=ACCENT_HOVER if kind == "main" else HOVER, font=font(12, kind == "main"))


def entry(parent, width: int = 110, **kw):
    return ctk.CTkEntry(parent, width=width, height=28, corner_radius=6, fg_color=VIDEO_BG, border_color=RAISED,
                        border_width=1, text_color=TEXT, font=font(12), **kw)


def choice(parent, values: list[str], command, again=None):
    """A row of buttons of which one is chosen. again(): the chosen one was pressed once more."""
    row = ctk.CTkSegmentedButton(parent, values=values, command=command, height=28, corner_radius=6, fg_color=LINE,
                                  selected_color=RAISED, selected_hover_color=RAISED, unselected_color=LINE,
                                  unselected_hover_color=HOVER, text_color=TEXT, font=font(12))
    if again is not None:
        for name, b in row._buttons_dict.items():
            b.configure(command=lambda n=name: again() if row.get() == n else row.set(n, from_button_callback=True))
    return row


def text_width(widget, text: str, size: int = 12, bold: bool = False) -> int:
    """Pixels on the screen."""
    k = widget._get_widget_scaling()
    return tkfont.Font(root=widget, family="Segoe UI", size=-round(size * k), weight="bold" if bold else "normal").measure(text)


def tick(parent, text: str, command):
    """A box to tick. command(on)."""
    box = ctk.CTkCheckBox(parent, text=text, height=24, checkbox_width=18, checkbox_height=18, corner_radius=4, border_width=1, border_color=MUTED,
                          fg_color=ACCENT, hover_color=HOVER, text_color=TEXT, font=font(12), command=lambda: command(bool(box.get())))
    return box


def dropdown(parent, command):
    """One of a list that can be long; the caller sets `values` and the shown text."""
    return ctk.CTkOptionMenu(parent, values=[], command=command, height=28, corner_radius=6, fg_color=RAISED, button_color=RAISED,
                             button_hover_color=HOVER, text_color=TEXT, font=font(12), dropdown_font=font(12), dynamic_resizing=False,
                             dropdown_fg_color="#212327", dropdown_hover_color=RAISED, dropdown_text_color=TEXT, anchor="w")


def menu(parent) -> tk.Menu:
    return tk.Menu(parent, tearoff=0, bg="#212327", fg=TEXT, activebackground=RAISED, activeforeground=TEXT,
                   disabledforeground=OFF, bd=0, relief="flat", font=("Segoe UI", 9))


def popup(m: tk.Menu, widget):
    """Under `widget`."""
    try:
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height() + 2)
    finally:
        m.grab_release()


def zen_icon(leave: bool) -> ctk.CTkImage:
    """Four corners pointing out (fill the screen) or in (back to the window)."""
    n, k = 64, 4                                  # drawn large, shown at 16 px
    im = Image.new("RGBA", (n * k, n * k))
    d = ImageDraw.Draw(im)
    a, b = (24, 6) if leave else (8, 24)          # where the corner is, and where its two arms end
    for fx in (False, True):
        for fy in (False, True):
            def p(x, y):
                return ((n - x if fx else x) * k, (n - y if fy else y) * k)
            d.line([p(a, b), p(a, a), p(b, a)], fill=TEXT, width=7 * k, joint="curve")
    im = im.resize((n, n), Image.LANCZOS)
    return ctk.CTkImage(light_image=im, dark_image=im, size=(16, 16))


class Tip:
    """A word about a button without text while the mouse is on it. text(): what it says now."""
    WAIT_MS = 350

    def __init__(self, widget, text):
        self.widget, self.text, self.window, self._job = widget, text, None, None
        widget.bind("<Enter>", self._enter, add="+")
        for seq in ("<Leave>", "<ButtonPress>"):
            widget.bind(seq, self.hide, add="+")

    def _enter(self, event=None):
        self.hide()
        self._job = self.widget.after(self.WAIT_MS, self.show)

    def show(self):
        self._job = None
        w, top = self.widget, self.widget.winfo_toplevel()
        self.window = t = tk.Toplevel(w)
        t.withdraw()
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        tk.Label(t, text=self.text(), bg="#212327", fg=TEXT, font=("Segoe UI", 9), padx=8, pady=4, highlightthickness=1,
                 highlightbackground=RAISED).pack()
        t.update_idletasks()
        x = min(w.winfo_rootx(), top.winfo_rootx() + top.winfo_width() - t.winfo_reqwidth() - 4)
        t.geometry(f"+{x}+{w.winfo_rooty() - t.winfo_reqheight() - 6}")
        t.deiconify()

    def hide(self, event=None):
        if self._job is not None:
            self.widget.after_cancel(self._job)
            self._job = None
        if self.window is not None:
            self.window.destroy()
            self.window = None


def short_name(path: str, most: int = 34) -> str:
    """The name of a file for a message: a long one without its middle."""
    name = os.path.basename(path)
    return name if len(name) <= most else f"{name[:most - 13]}…{name[-12:]}"


class Moving(ctk.CTkProgressBar):
    """A bar that says "something is going on" as long as it is shown."""

    def __init__(self, parent, **kw):
        super().__init__(parent, height=4, corner_radius=0, fg_color=RAISED, progress_color=ACCENT, mode="indeterminate", **kw)

    def destroy(self):
        self.stop()                       # else its timer calls a widget that is gone
        super().destroy()


def clock(seconds: float, digits: int = 1) -> str:
    """0:05.0 / 1:02:30.0; digits 2: 0:05.00"""
    t = round(max(seconds, 0.0), digits)
    h, rest = divmod(int(t), 3600)
    tail = f"{rest % 60:02d}.{round((t - int(t)) * 10 ** digits):0{digits}d}"
    return f"{h}:{rest // 60:02d}:{tail}" if h else f"{rest // 60}:{tail}"


class Textbox(ctk.CTkTextbox):
    """CTkTextbox checks its scrollbars in an endless timer and leaves the last one behind when it is destroyed. Tcl then calls it
    by a name that tkinter may have given to another function by then (seen: a key binding was called without its event)."""

    def after(self, ms, func=None, *args):
        job = super().after(ms, func, *args)
        self._jobs = [*getattr(self, "_jobs", [])[-9:], job]
        return job

    def destroy(self):
        for job in self._jobs:
            self.after_cancel(job)
        super().destroy()
