"""The Script page: the text of every cue, one below the other, edited in place.

It fills the panel itself (no CTkScrollableFrame: a Tk window ends at 32767 px, 200 long cues do not). Every cue is an item of a
canvas; its widgets are made when it comes into view. The text boxes are plain tk.Text: they are always as high as their text, so
they need no scrollbar, and CTk's box checks its own in an endless timer, 200 times over. How many lines a text takes is asked from
one hidden box of the same width, because one that is not on the screen does not know its width."""
import tkinter as tk
import tkinter.font
from bisect import bisect_right

import customtkinter as ctk

from core import clipspec as cs
from core import voiceover as vo
from editor import theme
from editor.inspector.base import Page
from editor.inspector.voice import put_text, step_keys

AHEAD = 300               # px above and below the view in which the cues are made already
WHEEL = 60                # px per notch


def minutes(t: float) -> str:
    s = int(round(t, 1))                       # 3:35.97 is where the clock of the video says 3:36.0
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def seconds(t: float) -> str:
    return f"{t:.0f}" if t >= 10 else f"{t:.1f}"


class Row(tk.Frame):
    HEAD, NOTE, GAP = 30, 20, 12       # px: line with the numbers, line with the problem, air below the box

    def __init__(self, page, cue_id: str):
        super().__init__(page.canvas, bg=theme.BG)
        self.page, self.cue_id = page, cue_id
        self._fact, self._chosen = None, None
        k = page.k
        head = tk.Frame(self, bg=theme.BG, height=round(self.HEAD * k))
        head.pack(fill="x")
        head.pack_propagate(False)

        def label(parent, side="left", **kw):
            w = tk.Label(parent, bg=theme.BG, fg=theme.MUTED, font=page.small, anchor="w", bd=0, **kw)
            w.pack(side=side, padx=(0, round(6 * k)))
            return w
        self.number = label(head, width=3)
        self.time = theme.button(head, "", lambda: page.go(cue_id))
        self.time.pack(side="left", padx=(0, 6))
        self.open = theme.button(head, "Open ›", lambda: page.open_cue(cue_id))
        self.open.pack(side="right")
        self.budget, self.state = label(head), label(head, "right")
        self.note = tk.Label(self, bg=theme.BG, fg=theme.WARN_TEXT, font=page.small, anchor="w", bd=0)
        self.text = page.text_box(self)
        self.text.pack(fill="both", expand=True, pady=(0, round(self.GAP * k)))
        self.text.bind("<KeyPress>", lambda e: page._later(cue_id, lambda: page.typed(self)))     # the box grows at once
        self.text.bind("<KeyRelease>", lambda e: page.typed(self))
        for seq in ("<<Paste>>", "<<Cut>>"):
            self.text.bind(seq, lambda e: self.after_idle(self._pasted))
        self.text.bind("<FocusIn>", lambda e: page.entered(cue_id))
        step_keys(self.text, page.ws)
        self._wheel(self)

    def _pasted(self):
        if self.winfo_exists():
            self.page.typed(self)

    def _wheel(self, w):
        tk.Misc.bind(w, "<MouseWheel>", self.page.wheel)
        for c in w.winfo_children():
            self._wheel(c)

    def show(self, fact: tuple, chosen: bool):
        if fact != self._fact:
            self._fact = fact
            number, time, budget, over, state, done, note = fact
            self.number.configure(text=number)
            self.time.configure(text=time)
            self.budget.configure(text=budget, fg=theme.WARN_TEXT if over else theme.TEXT)
            self.state.configure(text=state, fg=theme.TEXT if done else theme.MUTED)
            self.note.configure(text=note)
            if note:
                self.note.pack(fill="x", before=self.text)
            else:
                self.note.pack_forget()
        if chosen != self._chosen:
            self._chosen = chosen
            self.number.configure(fg=theme.TEXT if chosen else theme.MUTED)
            self.text.configure(highlightbackground=theme.MUTED if chosen else theme.RAISED)


class ScriptPage(Page):
    TITLE = "Script"
    FILLS = True

    def build(self):
        self.k = k = self.ws.scale
        self.small, self.font = (("Segoe UI", -round(size * k)) for size in (12, 13))
        self.leaving = False                       # ✕, Esc or "Open": else choosing a cue does not close this page
        self.rows: dict[str, Row] = {}             # those that were in view
        self.order: list[str] = []
        self._facts: dict[str, tuple] = {}
        self._texts: dict[str, str] = {}
        self._lines: dict[str, int] = {}
        self._tops: list[int] = []                 # y of every cue, and of the end
        self._placed: dict[str, tuple] = {}
        self._width = 0
        self._chosen = self._typing = None
        self._entering = False                     # a click into a box chooses its cue: nothing may move under the mouse
        self._jobs: dict = {}
        self.count = theme.label(self.title.master, "", muted=True)
        self.count.pack(side="right", padx=8)
        body = tk.Frame(self, bg=theme.BG)
        body.pack(fill="both", expand=True)
        self.bar = ctk.CTkScrollbar(body, command=self._bar, fg_color=theme.BG, button_color=theme.LINE, button_hover_color=theme.RAISED)
        self.bar.pack(side="right", fill="y")
        self.ruler = self.text_box(body)
        self.ruler.configure(takefocus=0)
        self.canvas = tk.Canvas(body, bg=theme.BG, highlightthickness=0, height=100, width=round(self.ws.page_width * k))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=self._scrolled)
        self.canvas.bind("<Configure>", self._resized)
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.ruler.bind("<Configure>", self._ruled)
        self.none = theme.label(self, "There are no cues yet. Voice, above the timeline, adds one at the playhead.", muted=True, wrap=260)
        font = tkinter.font.Font(self, font=self.font)
        self._line = font.metrics("linespace")

    def text_box(self, parent) -> tk.Text:
        k = self.k
        return tk.Text(parent, width=1, height=1, wrap="word", font=self.font, bg=theme.VIDEO_BG, fg=theme.TEXT, insertbackground=theme.TEXT,
                       relief="flat", bd=0, padx=round(8 * k), pady=round(6 * k), highlightthickness=1, highlightbackground=theme.RAISED,
                       highlightcolor=theme.MUTED)

    def _later(self, name: str, do):
        """Many calls in a row are one."""
        if name not in self._jobs:
            def run():
                del self._jobs[name]
                do()
            self._jobs[name] = self.after_idle(run)

    def destroy(self):
        for job in self._jobs.values():
            self.after_cancel(job)
        self._jobs = {}
        super().destroy()

    # ---- what the window asks ---------------------------------------------------------------------------------------
    def set_width(self, width: int):
        self.canvas.configure(width=round(width * self.k))

    def follow(self):
        """Another cue is chosen (or none)."""
        cid = self.ws.cue_id
        if cid != self._chosen:
            self._chosen = cid
            for i, row in self.rows.items():
                row.show(self._facts[i], i == cid)
        if cid and not self._entering:
            self.reveal(cid)

    def edit(self, cue_id: str):
        self.reveal(cue_id)
        self._fill()
        if cue_id in self.rows:
            self.rows[cue_id].text.focus_set()

    def commit(self):
        for row in list(self.rows.values()):
            self._save(row)

    def close(self):
        self.leaving = True
        self.ws.show_block()

    def open_cue(self, cue_id: str):
        self.leaving = True
        self.ws.show_block("voice", cue_id)

    def go(self, cue_id: str):
        self.model.select("voice", cue_id)
        self.ws.go_cue(cue_id)

    # ---- typing -----------------------------------------------------------------------------------------------------------
    def entered(self, cue_id: str):
        self._entering = True
        try:
            self.model.select("voice", cue_id)
        finally:
            self._entering = False

    def _save(self, row: Row):
        text, cue = row.text.get("1.0", "end-1c"), self.model.row("voice", row.cue_id)
        if cue and text != cue["text"]:
            self._typing = row.cue_id
            try:
                self.model.update_row("voice", row.cue_id, "text", text=text)
            finally:
                self._typing = None

    def typed(self, row: Row):
        self._save(row)
        self._later("caret", lambda: self._see_caret(row))

    def _see_caret(self, row: Row):
        if self.rows.get(row.cue_id) is not row:
            return
        row.text.yview_moveto(0)                   # it moved while the box was one line too low
        box = row.text.bbox("insert")
        if box:
            y = self._tops[self.order.index(row.cue_id)] + row.text.winfo_y() + box[1]
            self._show(y - 4, y + box[3] + 4)

    # ---- showing ----------------------------------------------------------------------------------------------------------
    def _fact(self, n: int, cue: dict, b, voice: dict) -> tuple:
        ws, m, cid = self.ws, self.model, cue["id"]
        start, state, mine = cs.cue_start(cue, m.seq), m.cue_state(cid), voice["engine"] == "recorded"
        if ws.rec.busy and ws.rec.cue == cid:
            said, done = "● recording", True
        elif ws.eleven.busy and ws.eleven.cue == cid:
            said, done = "generating…", True
        elif state == "ok":
            take = vo.active_clip(cue, voice) if mine else None
            other = take and take.get("text_hash") and take["text_hash"] != vo.text_hash(cue["text"])
            said, done = ("● recorded, other text" if other else "● recorded" if mine else "● generated"), True
        else:
            said = {"missing": "○ file is gone", "stale": "◐ generate again"}.get(state, "○ not recorded" if mine else "○ not generated")
            done = False
        over = False
        if b is None or b.slot is None:
            budget = f"{seconds(b.seconds)} s" if b and b.seconds else ""
        elif not b.words and not b.measured:
            budget = f"no text, {seconds(b.slot)} s free"
        else:
            over = b.seconds > b.slot
            budget = f"{seconds(b.seconds)} of {seconds(b.slot)} s" + (", too long" if over else "")
        note = "" if start is not None else f"Not heard: {cs.cue_problem(cue, m.seq)}. Open it to move it."
        return n, "–" if start is None else minutes(start), budget, over, said, done, note

    def sync(self):
        m, voice = self.model, self.model.spec["voice"]
        cues, budgets, first = {c["id"]: c for c in m.rows("voice")}, m.cue_budgets(), not self._texts
        order = m.cue_order
        facts = {i: self._fact(n, cues[i], budgets.get(i), voice) for n, i in enumerate(order, 1)}
        texts = {i: cues[i]["text"] for i in order}
        changed = [i for i in order if texts[i] != self._texts.get(i)]
        top = self._top_cue() if m.taking and self._tops else None
        moved = order != self.order or any(bool(facts[i][-1]) != bool(self._facts[i][-1]) for i in order)
        self.order, self._facts, self._texts, self._chosen = order, facts, texts, self.ws.cue_id
        for i in [i for i in self.rows if i not in facts]:
            self.rows.pop(i).destroy()
            self.canvas.delete(self._placed.pop(i)[0])
        for i in changed:
            if i in self.rows and self.rows[i].text.get("1.0", "end-1c") != texts[i]:
                put_text(self.rows[i].text, texts[i])
            if self._width:
                lines = self._count(texts[i])
                moved, self._lines[i] = moved or lines != self._lines.get(i), lines
        for i, row in self.rows.items():
            row.show(facts[i], i == self._chosen)
        done = sum(m.cue_state(i) == "ok" for i in order)
        self.count.configure(text=f"{len(order)} cue{'s' if len(order) != 1 else ''} · {done} "
                                  f"{'recorded' if voice['engine'] == 'recorded' else 'generated'}" if order else "")
        if order:
            self.none.pack_forget()
        elif not self.none.winfo_manager():
            self.none.pack(fill="x", before=self.canvas.master)
        if moved and self._width:
            self._layout()
        if top and top[0] in order:
            self._to(self._tops[order.index(top[0])] + top[1])
        elif changed and not first and self._typing is None:       # undo: it can be somewhere else
            self.reveal(changed[0])

    def _top_cue(self) -> tuple[str, float] | None:
        """(the cue at the upper edge, how far it is scrolled out)"""
        y = self.canvas.canvasy(0)
        k = max(bisect_right(self._tops, y) - 1, 0)
        return (self.order[k], y - self._tops[k]) if k < len(self.order) else None

    def _count(self, text: str) -> int:
        r = self.ruler
        r.delete("1.0", "end")
        r.insert("1.0", text)
        return int(self.tk.call(r, "count", "-update", "-displaylines", "1.0", "end-1c") or 0) + 1

    def _resized(self, event):
        self.ruler.place(x=0, y=0, width=event.width, height=2)          # behind the canvas; its <Configure> does the rest
        self.ruler.lower()
        if event.width == self._width:
            self._layout()                                                  # only another height

    def _ruled(self, event):
        if event.width > 10 and event.width != self._width:
            first, self._width = not self._width, event.width
            self._lines = {i: self._count(self._texts[i]) for i in self.order}
            self._layout()
            if first and self.ws.cue_id:
                self.reveal(self.ws.cue_id)

    def _height(self, cue_id: str) -> int:
        k = self.k
        return (round(Row.HEAD * k) + round(Row.GAP * k) + self._lines[cue_id] * self._line + 2 * round(6 * k) + 2
                + (round(Row.NOTE * k) if self._facts[cue_id][-1] else 0))

    def _layout(self):
        y, self._tops = 0, []
        for i in self.order:
            self._tops.append(y)
            y += self._height(i)
        self._tops.append(y)
        for i, top in zip(self.order, self._tops):
            if i in self.rows:
                self._place(i, top)
        self.canvas.configure(scrollregion=(0, 0, self._width, max(y, self.canvas.winfo_height())))
        self._later("fill", self._fill)

    def _place(self, cue_id: str, top: int):
        size, was = (top, self._width, self._height(cue_id)), self._placed.get(cue_id)
        if was is None:
            item = self.canvas.create_window(0, top, anchor="nw", window=self.rows[cue_id], width=size[1], height=size[2])
        elif was[1] == size:
            return
        else:
            item = was[0]
            self.canvas.coords(item, 0, top)
            self.canvas.itemconfigure(item, width=size[1], height=size[2])
        self._placed[cue_id] = item, size

    def _fill(self):
        """Makes the cues that are in view, or nearly."""
        if not self._tops:
            return
        y = self.canvas.canvasy(0)
        k = max(bisect_right(self._tops, y - AHEAD) - 1, 0)
        while k < len(self.order) and self._tops[k] < y + self.canvas.winfo_height() + AHEAD:
            i = self.order[k]
            if i not in self.rows:
                row = self.rows[i] = Row(self, i)
                row.text.insert("1.0", self._texts[i])
                row.text.mark_set("insert", "1.0")
                row.show(self._facts[i], i == self._chosen)
                self._place(i, self._tops[k])
            k += 1

    # ---- scrolling ------------------------------------------------------------------------------------------------------------
    def _scrolled(self, a, b):
        self.bar.set(float(a), float(b))
        self._later("fill", self._fill)

    def _bar(self, *how):
        self.canvas.yview(*how)

    def wheel(self, event):
        self._to(self.canvas.canvasy(0) - event.delta / 120 * WHEEL * self.k)
        return "break"

    def _to(self, y: float):
        whole = max(self._tops[-1] if self._tops else 0, self.canvas.winfo_height(), 1)
        self.canvas.yview_moveto(max(y, 0) / whole)

    def _show(self, a: float, b: float):
        y, h = self.canvas.canvasy(0), self.canvas.winfo_height()
        if a < y or b - a > h:
            self._to(a)
        elif b > y + h:
            self._to(b - h)

    def reveal(self, cue_id: str):
        if self._width and cue_id in self.order:
            n = self.order.index(cue_id)
            self._show(self._tops[n], self._tops[n + 1])
