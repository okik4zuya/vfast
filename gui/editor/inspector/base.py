"""What the pages of the right-hand panel share. A page is a view of the model: `sync()` shows the edit, `commit()`
writes what was typed but not confirmed yet (called before the page goes away)."""
import customtkinter as ctk

from core.cut import parse_time
from editor import theme

WRAP = 226


class Page(ctk.CTkFrame):
    TITLE = ""

    def __init__(self, parent, ws):
        super().__init__(parent, fg_color="transparent")
        self.ws, self.model = ws, ws.model
        self.fields: list[Field] = []
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", pady=(0, 6))
        self.title = theme.label(head, self.TITLE, size=14, bold=True)
        self.title.pack(side="left")
        if self.closable:
            theme.button(head, "✕", self.close, width=28).pack(side="right")
        self.build()

    closable = True
    FILLS = False                      # True: takes the whole panel, wider, and scrolls by itself
    BOX_H = (0, 0)                     # height of the text box (self.box) in a normal and in a low window

    def squeeze(self):
        if hasattr(self, "box"):
            self.box.configure(height=self.BOX_H[self.ws.low])

    def room_changed(self):
        """The panel has another height."""

    def build(self):
        pass

    def sync(self):
        for f in self.fields:
            f.sync()

    def commit(self):
        for f in self.fields:
            f.commit()

    def close(self):
        self.ws.show_block()

    def clock(self, seconds: float) -> str:
        """An audio project is cut on hundredths."""
        return theme.clock(seconds, 2 if self.model.audio else 1)

    # ---- parts ----------------------------------------------------------------------------------------------
    def row(self, name: str = "", parent=None) -> ctk.CTkFrame:
        """name on the left, the caller packs the rest on the right"""
        r = ctk.CTkFrame(parent or self, fg_color="transparent")
        r.pack(fill="x", pady=2)
        if name:
            theme.label(r, name, muted=True).pack(side="left")
        return r

    def value(self, name: str):
        r = self.row(name)
        lab = theme.label(r)
        lab.pack(side="right")
        return lab

    def heading(self, text: str):
        theme.label(self, text, muted=True).pack(fill="x", pady=(10, 2))

    def text(self, text: str = "", muted: bool = True):
        lab = theme.label(self, text, muted=muted, wrap=WRAP)
        lab.pack(fill="x", pady=2)
        return lab

    def number(self, name: str, read, write, lo: float, hi: float, width: int = 64) -> ctk.CTkFrame:
        """A row with one number. read() -> it, None = not one but several; write(number)."""
        def shown():
            x = read()
            return "" if x is None else f"{round(x, 2) + 0:g}"

        def typed(text: str) -> str:
            try:
                x = float(text.lower().replace("db", "").replace("\u2212", "-").replace(",", ".").strip().rstrip("s"))
            except ValueError:
                x = float("nan")
            if not lo <= x <= hi:
                self.ws.toast(f"A number from {lo:g} to {hi:g}, please.")
                return "bad"
            write(x)
            return ""
        r = self.row(name)
        r.field = self.field(r, shown, typed, width)
        r.field.pack(side="right")
        return r

    def field(self, parent, read, write, width: int = 110, live: bool = False) -> "Field":
        f = Field(parent, read, write, width, live)
        self.fields.append(f)
        return f


class Field(ctk.CTkFrame):
    """One value. read() -> text; write(text) -> "" or why it cannot be used (then the old value comes back).
    live: written at every key, not only on Enter / leaving."""

    def __init__(self, parent, read, write, width: int, live: bool):
        super().__init__(parent, fg_color="transparent")
        self._read, self._write = read, write
        self.entry = theme.entry(self, width)
        self.entry.pack()
        self._shown = None
        self.entry.bind("<Return>", lambda e: self._entered())
        self.entry.bind("<FocusOut>", lambda e: self.commit())
        if live:
            self.entry.bind("<KeyRelease>", lambda e: self._live())
        self.sync()

    def _entered(self):
        """Enter also ends typing, so S, Space and Delete mean the video again. A value that was refused can be typed again."""
        if self.commit():
            self.winfo_toplevel().focus_set()

    @property
    def dirty(self) -> bool:
        return self.entry.get() != self._shown

    def sync(self):
        value = self._read()
        if value != self._shown:
            self._shown = value
            if self.entry.get() != value:
                self.entry.delete(0, "end")
                self.entry.insert(0, value)

    def _live(self):
        if self.dirty:
            text = self.entry.get()
            bad = self._write(text)
            self.entry.configure(border_color=theme.BAD if bad else theme.RAISED)
            if not bad:
                self._shown = text                 # keep what is being typed ("007"), not the tidy form

    def commit(self) -> bool:
        ok = not (self.dirty and self._write(self.entry.get()))
        self.entry.configure(border_color=theme.RAISED)
        self._shown = None
        self.sync()
        return ok


class WarningBox(ctk.CTkFrame):
    def __init__(self, parent, text: str, action: str = "", command=None, second: str = "", second_command=None):
        super().__init__(parent, fg_color=theme.WARN_BG, corner_radius=6)
        theme.label(self, text, wrap=WRAP - 16, text_color=theme.WARN_TEXT).pack(fill="x", padx=8, pady=(6, 6))
        if action or second:
            r = ctk.CTkFrame(self, fg_color="transparent")
            r.pack(fill="x", padx=8, pady=(0, 8))
            for name, cmd in ((action, command), (second, second_command)):
                if name:
                    theme.button(r, name, cmd, "soft").pack(side="left", padx=(0, 6))


class Warnings(ctk.CTkFrame):
    """The model's warnings for one block, or all of them (Project)."""

    def __init__(self, page: Page, key: tuple[str, str] | None):
        super().__init__(page, fg_color="transparent", height=1)
        self.page, self.key, self._shown = page, key, None
        self.sync()

    def sync(self):
        m = self.page.model
        rows = m.warnings if self.key is None else m.warnings_for(*self.key)
        notes = m.notices if self.key is None else []
        state = (tuple(notes), tuple((w.kind, w.id, w.message, m.fix_label(w)) for w in rows))
        if state == self._shown:
            return
        self._shown = state
        for w in self.winfo_children():
            w.destroy()
        for text in notes:
            WarningBox(self, text, "OK", self.page.ws.drop_notices).pack(fill="x", pady=3)
        for w in rows:
            show = "Show" if self.key is None and w.id else ""
            second, do = ("Discard", self.page.ws.discard) if w.kind == "leftover" and not show else (show, self._show)
            WarningBox(self, w.message, m.fix_label(w), lambda w=w: self.page.ws.fix(w), second, lambda w=w, do=do: do(w)).pack(
                fill="x", pady=3)
        self.configure(height=1)
        if state != ((), ()):
            self.pack(fill="x", pady=(0, 6), after=self.page.title.master)
        else:
            self.pack_forget()

    def _show(self, w):
        self.page.ws.show_block(w.track, w.id)


class BlockPage(Page):
    """A selected block: its times, its warnings, Delete."""

    def __init__(self, parent, ws, track: str, row_id: str):
        self.track, self.row_id = track, row_id
        super().__init__(parent, ws)
        self.warnings = Warnings(self, (track, row_id))
        self.sync()

    @property
    def data(self) -> dict:
        return self.model.row(self.track, self.row_id) or {}

    def build(self):
        self.times()
        self.options()
        theme.button(self, "Delete", lambda: self.model.delete(self.track, self.row_id), "danger").pack(anchor="w", pady=(14, 0))

    def options(self):
        pass

    def times(self, end: bool = True):
        for name, is_start in (("Start", True), ("End", False))[:2 if end else 1]:
            r = self.row()
            theme.button(r, name, lambda s=is_start: self.ws.mark(s), "soft", 52).pack(side="left")
            self.field(r, lambda s=is_start: self._time(s), lambda text, s=is_start: self._set_time(s, text)).pack(side="right")
        self.length = self.value("Length") if end else None

    def _time(self, is_start: bool) -> str:
        from core import voiceover as vo
        span = self.model.span(self.track, self.row_id)
        if span is None:
            return ""
        return vo.fmt_time(span[0 if is_start else 1])

    def _set_time(self, is_start: bool, text: str) -> str:
        try:
            t = parse_time(text)
        except ValueError:
            bad = "Not a time. Write it as 1:23.5 or 00:01:23.500."
        else:
            bad = "" if self.model.mark(self.track, self.row_id, is_start, min(max(t, 0.0), self.model.total)) else \
                "Start must be before End."
        if bad:
            self.ws.toast(bad)
        return bad

    def sync(self):
        if not self.data:
            return
        super().sync()
        self.title.configure(text=self.model.name(self.track, self.row_id))
        if self.track == "clips":
            self.warnings.sync() if hasattr(self, "warnings") else None
            return
        span = self.model.span(self.track, self.row_id)
        if getattr(self, "length", None) is not None and span:
            self.length.configure(text=f"{span[1] - span[0]:.1f} s")
        if hasattr(self, "warnings"):
            self.warnings.sync()
