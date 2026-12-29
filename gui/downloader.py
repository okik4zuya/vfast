"""vfast Downloader: fetches one or many videos. Run: python gui/downloader.py [link ...]
The window only; the work is in core/dl_queue.py and core/dl_engine.py."""
import ctypes
import io
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk
from PIL import Image

from core import dl_engine as engine, dl_queue as dq, dl_tools, settings
from core.dl_store import Store
from core.paths import get_tool_dir, mpv_path
from core.play import play
from editor import theme as th

NAME = "vfast Downloader"
GITHUB_URL = "https://github.com/okik4zuya/vfast"
THUMB = (96, 54)
VIDEO = [engine.QUALITIES[q] for q in ("1080", "720", "best")]
KEY = {label: key for key, label in engine.QUALITIES.items()}
SHORT = {"1080": "1080p", "720": "720p", "best": "Best", "audio": "Audio"}       # for a video that was not read yet
PAGE = 20                                                   # rows shown at a time: 60 took 18 s to build
ROWS_AT_ONCE = 2                                            # built per tick, so the window stays awake meanwhile


def size_text(n: float | None) -> str:
    if not n:
        return ""
    return f"{n / 2**30:.1f} GB" if n >= 2**30 else f"{n / 2**20:.0f} MB" if n >= 10 * 2**20 else f"{n / 2**20:.1f} MB"


def time_text(seconds: float | None) -> str:
    if seconds is None:
        return ""
    minutes, s = divmod(int(seconds), 60)
    h, m = divmod(minutes, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def dots(*parts: str) -> str:
    return "  ·  ".join(p for p in parts if p)


def tier_text(choice: engine.Choice) -> str:
    return f"{choice.tier}p" if choice.tier else "Audio"


def about_size(n: float | None) -> str:
    return "~" + size_text(n) if n else ""


def state_text(row: dq.Row) -> str:
    """The second line of a row."""
    info, p = row.info, row.progress
    about = (info.channel, time_text(info.duration)) if info else ()
    if row.state == dq.READING:
        return "Reading the link…"
    if row.state == dq.CHOOSE:
        return f"Playlist  ·  {len(info.entries)} videos"
    if row.state == dq.SKIPPED:
        return dots(*about, "Not started yet" if info.live == "is_upcoming" else "Live, cannot be fetched yet")
    if row.state == dq.SEEN:
        when = time.strftime("%d %b %Y", time.localtime(row.seen["when"])) if row.seen else ""
        return dots(f"Already downloaded{' on ' + when if when else ''}", time_text(info.duration))
    if row.state == dq.WAITING:
        return dots(*about, "Next in line" if row.wanted else "")
    if row.state == dq.FAILED:
        return row.failure.reason if row.failure else "The download failed."
    if row.state == dq.STOPPED:
        return dots("Stopped", f"{p.fraction:.0%} fetched" if p.fraction else "")
    if row.state == dq.DONE:
        # sound taken out of a file with a picture (old videos have no other): the size of that picture says nothing
        side = 0 if row.path.endswith(".m4a") else min(row.format.get("width") or 0, row.format.get("height") or 0)
        try:
            size = size_text(os.path.getsize(row.path))
        except OSError:
            return "Done, but the file is not there any more"
        return dots("Done", f"{side}p" if side else "", size)
    if p.stage == "finishing":
        return "Finishing the file…"
    if p.stage == "starting":
        return "Starting…"
    return dots(f"{p.fraction:.0%}" if p.fraction is not None else "", f"of {size_text(p.total)}" if p.total else "",
                f"{size_text(p.speed)}/s" if p.speed else "", f"{time_text(p.eta)} left" if p.eta is not None else "")


def version() -> str:
    """gui/DOWNLOADER_VERSION; frozen: packed beside the modules (downloader.spec)."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(base, "DOWNLOADER_VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "?"


def icon_path() -> str:
    return os.path.join(getattr(sys, "_MEIPASS", get_tool_dir()), "assets", "icon", "downloader-icon.ico")


def dress(box: ctk.CTkToplevel) -> None:
    """Dark title bar and our icon for a second window; customtkinter sets its own icon after 200 ms, and the bar stays white."""
    def do():
        if box.winfo_exists():
            try:
                box.iconbitmap(icon_path())
            except tk.TclError:
                pass
            on = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(ctypes.windll.user32.GetParent(box.winfo_id())), 20,
                                                       ctypes.byref(on), 4)
    box.after(20, do)
    box.after(260, do)


def editor_exe() -> str | None:
    path = os.path.join(get_tool_dir(), "vfast-editor.exe")
    return path if os.path.isfile(path) else None


class Thumbs:
    """Fetches the small pictures on one thread; done(row id, picture) is called there."""

    def __init__(self, done):
        self._done, self._jobs = done, queue.Queue()
        threading.Thread(target=self._work, daemon=True).start()

    def ask(self, key: int, url: str) -> None:
        if url.startswith(("http://", "https://")):
            self._jobs.put((key, url))

    def _work(self):
        while True:
            key, url = self._jobs.get()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=10) as answer:
                    picture = Image.open(io.BytesIO(answer.read(8 << 20)))
                    picture.draft("RGB", (THUMB[0] * 2, THUMB[1] * 2))
                    self._done(key, fill(picture.convert("RGB")))
            except Exception:                               # a missing picture is never worth a word
                continue


def fill(picture: Image.Image) -> Image.Image:
    """Cut to 16:9 around the middle, twice the shown size for sharp screens."""
    w, h = picture.size
    want = THUMB[0] / THUMB[1]
    cut_w, cut_h = (int(h * want), h) if w / h > want else (w, int(w / want))
    x, y = (w - cut_w) // 2, (h - cut_h) // 2
    return picture.resize((THUMB[0] * 2, THUMB[1] * 2), Image.LANCZOS, box=(x, y, x + cut_w, y + cut_h))


class RowView(ctk.CTkFrame):
    def __init__(self, parent, window, row: dq.Row):
        super().__init__(parent, fg_color=th.LINE, corner_radius=8)
        self.window, self.row, self._shown, self._title, self._asked = window, row, None, None, False
        self.grid_columnconfigure(1, weight=1)
        self.thumb = ctk.CTkLabel(self, text="", width=THUMB[0], height=THUMB[1], fg_color=th.VIDEO_BG, corner_radius=0)
        self.thumb.grid(row=0, column=0, rowspan=3, padx=10, pady=10)
        self.title = th.label(self, bold=True)
        self.title.grid(row=0, column=1, sticky="ew", pady=(9, 0))
        self.line = th.label(self, muted=True)
        self.line.grid(row=1, column=1, sticky="ew")
        self.bar = ctk.CTkProgressBar(self, height=5, corner_radius=2, fg_color=th.RAISED, progress_color=th.ACCENT)
        self.bar.set(0)
        if row.id in window._pictures:
            self._asked = True
            self.thumb.configure(image=window._pictures[row.id])
        self.side = ctk.CTkFrame(self, fg_color="transparent")
        self.side.grid(row=0, column=2, rowspan=3, padx=(8, 2))
        th.button(self, "✕", lambda: window.remove(row), width=28).grid(row=0, column=3, rowspan=3, padx=(0, 8))
        self.title.bind("<Configure>", lambda e: self._fit(), add="+")
        self.refresh()

    def _fit(self) -> None:
        """The title on one line, cut with "…" where it is too long."""
        text, room = self.row.title, self.title.winfo_width() - 4
        if room < 20:
            return
        if th.text_width(self, text, bold=True) > room:
            low, high = 0, len(text)
            while low < high:
                mid = (low + high + 1) // 2
                low, high = (mid, high) if th.text_width(self, text[:mid] + "…", bold=True) <= room else (low, mid - 1)
            text = text[:low].rstrip() + "…"
        if text != self.title.cget("text"):
            self.title.configure(text=text)

    def refresh(self) -> None:
        row = self.row
        if row.title != self._title:
            self._title = row.title
            self.title.configure(text=row.title)
            self._fit()
        self.line.configure(text=state_text(row), text_color=th.DANGER if row.state == dq.FAILED else th.MUTED)
        if row.state == dq.DOWNLOADING:
            self.bar.set(row.progress.fraction or 0)
        if row.info and not self._asked:
            self._asked = True
            self.window.thumbs.ask(row.id, row.info.thumbnail)
        shown = (row.state, row.wanted, self._quality_text())
        if shown != self._shown:
            self._shown = shown
            self._build_side()

    def _build_side(self) -> None:
        row, w = self.row, self.window
        if row.state == dq.DOWNLOADING:
            self.bar.grid(row=2, column=1, sticky="ew", pady=(2, 10))
        else:
            self.bar.grid_forget()
        for child in self.side.winfo_children():
            child.destroy()
        ctk.CTkFrame(self.side, width=1, height=1, fg_color="transparent").pack(side="left")   # lets an emptied side shrink

        def add(text, command, kind="soft"):
            th.button(self.side, text, command, kind).pack(side="left", padx=2)
        if row.state in (dq.READING, dq.WAITING) and not row.wanted:
            if row.state == dq.WAITING and row.in_a_list:
                add("Whole playlist", lambda: w.queue.read_list(row), "ghost")
            add(self._quality_text() + "  ▾", self._quality_menu)
        elif row.state == dq.SEEN:
            if os.path.isfile((row.seen or {}).get("path") or ""):
                add("Show in folder", lambda: w.show(row), "ghost")
            add("Download again", lambda: w.queue.again(row))
        elif row.state == dq.DOWNLOADING or row.wanted:
            add("Stop", lambda: w.queue.stop(row))
        elif row.state == dq.STOPPED:
            add("Continue", lambda: w.queue.retry(row))
        elif row.state == dq.FAILED:
            if row.failure and row.failure.update_may_help:
                add("Update and retry", lambda: w.update_and_retry(row))
            add("Retry", lambda: w.queue.retry(row))
        elif row.state == dq.CHOOSE:
            add("Choose…", lambda: Picker(w, row))
            add(f"Add all {len(row.info.entries)}", lambda: w.add_all(row))
        elif row.state == dq.DONE:
            add("Play", lambda: w.play(row))
            add("Show in folder", lambda: w.show(row))
            if editor_exe():
                add("Edit", lambda: subprocess.Popen([editor_exe(), row.path]))

    def _quality_menu(self) -> None:
        """A plain menu: a dropdown widget in every row makes a long list slow."""
        th.popup(self.quality_menu(), self.side)

    def _quality_text(self) -> str:
        """What will be fetched: "720p  153 MB"; only the wish while the video is not read."""
        wish = self.row.quality or self.window.queue.quality
        choice = self.row.choice(self.window.queue.quality)
        return f"{tier_text(choice)}  {size_text(choice.size)}".rstrip() if choice else SHORT.get(wish, wish + "p")

    def quality_menu(self) -> tk.Menu:
        """What this video has, with sizes; for a video that was not read the choices for all."""
        menu, info, wish = th.menu(self), self.row.info, self.row.quality or self.window.queue.quality
        offered = info.offered() if info else []
        now = self.row.choice(self.window.queue.quality)
        items = [(str(c.tier) if c.tier else "audio", dots({2160: "2160p (4K)", 0: "Audio only"}.get(c.tier, f"{c.tier}p"),
                                                         "easy to edit" if c.easy else ""), about_size(c.size), c is now) for c in offered] \
            or [(key, label, "", key == wish) for key, label in engine.QUALITIES.items()]
        for key, label, size, chosen in items:
            menu.add_command(label=("✓  " if chosen else "     ") + label, accelerator=size,
                             command=lambda k=key: self.window.set_quality(self.row, k))
        return menu


class Picker(ctk.CTkToplevel):
    """The videos of a playlist with ticks. One native table: 300 tick boxes would take a minute to build."""
    ON, OFF = "☑", "☐"

    def __init__(self, window, row: dq.Row):
        super().__init__(window, fg_color=th.BG)
        self.window, self.row = window, row
        self.title(row.title)
        self.geometry("620x520")
        self.minsize(420, 300)
        self.transient(window)
        dress(self)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.count = th.label(self, muted=True)
        self.count.grid(row=0, column=0, sticky="w", padx=16, pady=(12, 6))
        k = window._get_window_scaling()
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Pick.Treeview", background=th.VIDEO_BG, fieldbackground=th.VIDEO_BG, foreground=th.TEXT, borderwidth=0,
                        rowheight=round(28 * k), font=("Segoe UI", 10))
        style.map("Pick.Treeview", background=[("selected", th.RAISED)], foreground=[("selected", th.TEXT)])
        style.layout("Pick.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        self.table = ttk.Treeview(self, style="Pick.Treeview", show="", columns=("tick", "title", "time"), selectmode="browse")
        for name, width, grows, side in (("tick", 36, False, "center"), ("title", 200, True, "w"), ("time", 150, False, "e")):
            self.table.column(name, width=round(width * k), stretch=grows, anchor=side)
        self.table.tag_configure("off", foreground=th.MUTED)
        self.table.grid(row=1, column=0, sticky="nsew", padx=(16, 0))
        bar = ctk.CTkScrollbar(self, command=self.table.yview, button_color=th.RAISED, button_hover_color=th.HOVER)
        bar.grid(row=1, column=1, sticky="ns", padx=(2, 8))
        self.table.configure(yscrollcommand=bar.set)
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=12)
        foot.grid_columnconfigure(2, weight=1)
        th.button(foot, "All", lambda: self.tick(True), "soft").grid(row=0, column=0)
        th.button(foot, "None", lambda: self.tick(False), "soft").grid(row=0, column=1, padx=6)
        th.button(foot, "Cancel", self.destroy).grid(row=0, column=3, padx=6)
        self.ok = th.button(foot, "Add", self.add, "main", width=110)
        self.ok.grid(row=0, column=4)

        store = window.queue.store
        self.ticked: dict[str, bool] = {}
        for at, entry in enumerate(row.info.entries):
            seen = bool(store and store.seen(entry.key))
            self.ticked[str(at)] = not seen and not entry.live
            note = "downloaded" if seen else "live" if entry.live else ""
            self.table.insert("", "end", iid=str(at), values=("", f"{at + 1}.  {entry.title}", dots(note, time_text(entry.duration))))
        self._draw(*self.ticked)
        self.table.bind("<Button-1>", self._click)
        self.table.bind("<space>", lambda e: self._flip(self.table.focus()))
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._take_over)

    def _take_over(self) -> None:
        if self.winfo_exists():
            self.grab_set()
            self.table.focus_set()

    def _draw(self, *items: str) -> None:
        for item in items:
            self.table.set(item, "tick", self.ON if self.ticked[item] else self.OFF)
            self.table.item(item, tags=() if self.ticked[item] else ("off",))
        n = sum(self.ticked.values())
        self.count.configure(text=f"{n} of {len(self.ticked)} chosen")
        self.ok.configure(text=f"Add {n}", state="normal" if n else "disabled")

    def _click(self, event) -> None:
        self._flip(self.table.identify_row(event.y))

    def _flip(self, item: str) -> None:
        if item:
            self.ticked[item] = not self.ticked[item]
            self._draw(item)

    def tick(self, on: bool) -> None:
        self.ticked = dict.fromkeys(self.ticked, on)
        self._draw(*self.ticked)

    def add(self) -> None:
        ids = [entry.id for at, entry in enumerate(self.row.info.entries) if self.ticked[str(at)]]
        self.destroy()
        self.window.queue.choose(self.row, ids)
        self.window._sync()


class DownloaderWindow(ctk.CTk):
    def __init__(self, make_queue=dq.Queue):
        super().__init__(fg_color=th.BG)
        self.title(NAME)
        self.geometry("780x580")
        self.minsize(640, 420)
        try:
            self.iconbitmap(icon_path())
        except tk.TclError:
            pass
        self._inbox: queue.Queue = queue.Queue()            # filled by worker threads, emptied by _pump
        self.views: dict[int, RowView] = {}
        self._pictures: dict[int, ctk.CTkImage] = {}
        self._told: dict[int, str] = {}
        folder = settings.get("downloader_dir")
        folder = folder if isinstance(folder, str) and os.path.isdir(folder) else os.path.expanduser("~\\Videos")
        quality = settings.get("downloader_quality")
        self._video_quality = quality if quality in ("1080", "720", "best") else "1080"
        self.queue = make_queue(folder, quality if quality in engine.QUALITIES else "1080",
                                on_change=lambda row: self._inbox.put(("row", row)), store=Store())
        self.thumbs = Thumbs(lambda key, picture: self._inbox.put(("thumb", (key, picture))))
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        for key in ("<Control-v>", "<Control-V>"):
            self.bind(key, self._paste_key)
            self.entry.bind(key, self._paste_in_entry)
        self.show_quality()
        self._sync()
        threading.Thread(target=self._check_tools, daemon=True).start()
        self._job = self.after(60, self._pump)

    # ---- the window

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))
        top.grid_columnconfigure(0, weight=1)
        self.entry = th.entry(top, placeholder_text="Paste one or more links")
        self.entry.configure(height=36)
        self.entry.grid(row=0, column=0, sticky="ew")
        self.entry.bind("<Return>", lambda e: self.add_typed())
        self.paste_button = th.button(top, "Paste", self.paste, "soft", width=80)
        self.paste_button.configure(height=36)
        self.paste_button.grid(row=0, column=1, padx=(8, 0))

        options = ctk.CTkFrame(self, fg_color="transparent")
        options.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 10))
        options.grid_columnconfigure(3, weight=1)
        self.kind = th.choice(options, ["Video", "Audio"], self._kind_chosen)
        self.kind.grid(row=0, column=0)
        self.quality = th.dropdown(options, lambda label: self.choose_quality(KEY[label]))
        self.quality.configure(values=VIDEO, width=196)
        self.quality.grid(row=0, column=1, padx=(8, 0))
        th.label(options, "Save to", muted=True).grid(row=0, column=2, padx=(18, 8))
        self.folder = th.label(options)
        self.folder.grid(row=0, column=3, sticky="ew")
        self.folder.bind("<Configure>", lambda e: self._show_folder(), add="+")
        th.button(options, "Browse", self.browse, "soft").grid(row=0, column=4, padx=(8, 0))

        self.notice = ctk.CTkFrame(self, fg_color=th.WARN_BG, corner_radius=6)
        self.notice.grid_columnconfigure(0, weight=1)
        self.notice_text = th.label(self.notice, text_color=th.WARN_TEXT)
        self.notice_text.grid(row=0, column=0, sticky="w", padx=12, pady=6)
        self.notice_button = th.button(self.notice, "Update", self.update_ytdlp, "soft")
        self.notice_close = th.button(self.notice, "✕", self.notice.grid_forget, width=28)
        self.notice_close.grid(row=0, column=2, padx=(0, 6))

        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent", scrollbar_button_color=th.RAISED,
                                           scrollbar_button_hover_color=th.HOVER)
        self.list.grid(row=3, column=0, sticky="nsew", padx=(10, 6))
        self.list.grid_columnconfigure(0, weight=1)
        self.empty = ctk.CTkLabel(self, text="Copy a link, then press Ctrl+V here.\nSeveral links at once are fine.",
                                  font=th.font(13), text_color=th.MUTED)

        self.pager = ctk.CTkFrame(self, fg_color="transparent")
        self.back = th.button(self.pager, "‹", lambda: self.turn(-1), "soft", width=32)
        self.back.pack(side="left")
        self.page_text = th.label(self.pager, muted=True)
        self.page_text.pack(side="left", padx=12)
        self.on = th.button(self.pager, "›", lambda: self.turn(1), "soft", width=32)
        self.on.pack(side="left")

        self.details = th.Textbox(self, height=110, fg_color=th.VIDEO_BG, text_color=th.MUTED, font=th.font(11), corner_radius=6,
                                  wrap="word", state="disabled")

        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.grid(row=6, column=0, sticky="ew", padx=16, pady=(8, 14))
        foot.grid_columnconfigure(0, weight=1)
        self.count = th.label(foot, muted=True)
        self.count.grid(row=0, column=0, sticky="w")
        th.button(foot, "About", self.about).grid(row=0, column=1)
        self.details_button = th.button(foot, "Details", self.toggle_details)
        self.details_button.grid(row=0, column=2, padx=(0, 10))
        self.stop_button = th.button(foot, "Stop all", lambda: self.queue.stop(), "soft", width=80)
        self.stop_button.grid(row=0, column=3, padx=(0, 8))
        self.start_button = th.button(foot, "Download", lambda: self.queue.start(), "main", width=120)
        self.start_button.grid(row=0, column=4)
        for b in (self.stop_button, self.start_button):
            b.configure(height=34)

    def _show_folder(self) -> None:
        text, room = self.queue.folder, self.folder.winfo_width() - 4
        while len(text) > 4 and th.text_width(self.folder, text) > room > 20:
            text = "…" + text.lstrip("…")[1:]               # the end of a path says more than its start
        if text != self.folder.cget("text"):
            self.folder.configure(text=text)

    def toggle_details(self) -> None:
        if self.details.winfo_manager():
            self.details.grid_forget()
        else:
            self.details.grid(row=5, column=0, sticky="ew", padx=16, pady=(8, 0))

    def _log(self, text: str) -> None:
        self.details.configure(state="normal")
        self.details.insert("end", text + "\n")
        self.details.see("end")
        self.details.configure(state="disabled")

    def about(self) -> None:
        box = ctk.CTkToplevel(self, fg_color=th.BG)
        box.title("About")
        box.resizable(False, False)
        box.transient(self)
        dress(box)
        th.label(box, NAME, bold=True, size=16).pack(padx=32, pady=(22, 0))
        th.label(box, f"Version {version()}", muted=True).pack()
        th.label(box, "yt-dlp fetches the videos, ffmpeg joins picture and sound.").pack(padx=32, pady=(12, 4))
        self.tool_text = th.label(box, "yt-dlp …", muted=True)
        self.tool_text.pack()
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(pady=(16, 20))

        def check():
            box.destroy()
            self.check_update(asked=True)
        th.button(row, "Check for update", check, "soft").pack(side="left", padx=4)
        th.button(row, "Project page", lambda: webbrowser.open(GITHUB_URL), "soft").pack(side="left", padx=4)
        th.button(row, "Close", box.destroy, "soft").pack(side="left", padx=4)
        box.bind("<Escape>", lambda e: box.destroy())
        self._later(lambda: dl_tools.version_of(dl_tools.ytdlp_path() or "") or "not found", self._show_version)

    def _show_version(self, version) -> None:
        if self.tool_text.winfo_exists():
            self.tool_text.configure(text=f"yt-dlp {version}")

    # ---- a newer yt-dlp

    def tell(self, text: str, button: str = "", command=None) -> None:
        """The yellow bar under the choices."""
        self.notice_text.configure(text=text)
        if button:
            self.notice_button.configure(text=button, command=command)
            self.notice_button.grid(row=0, column=1, padx=6)
        else:
            self.notice_button.grid_forget()
        self.notice.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 10))

    def _later(self, work, then) -> None:
        """work() on a thread, then(result) here; an UpdateError is the result too."""
        def run():
            try:
                result = work()
            except dl_tools.UpdateError as error:
                result = error
            self._inbox.put(("call", (then, result)))
        threading.Thread(target=run, daemon=True).start()

    def check_update(self, asked: bool = False) -> None:
        """At most once a day by itself; then only a newer version is worth a word."""
        today = time.strftime("%Y-%m-%d")
        if not asked and settings.get("downloader_checked") == today:
            return

        def work():
            return dl_tools.update_available(dl_tools.version_of(dl_tools.ytdlp_path() or ""))

        def then(found):
            if isinstance(found, dl_tools.UpdateError):
                if asked:
                    self.tell(str(found))
                return
            settings.set("downloader_checked", today)
            if found:
                self.tell(f"A newer yt-dlp is there: {found}", "Update", lambda: self.update_ytdlp(found))
            elif asked:
                self.tell("yt-dlp is the newest already.")
        if asked:
            self.tell("Looking for a newer yt-dlp…")
        self._later(work, then)

    def update_ytdlp(self, version: str = "", then=lambda: None) -> None:
        """Running downloads go on with the old one. then() after it, also when there was nothing newer."""
        if self._updating:
            return
        self._updating = True
        self.tell("Updating yt-dlp…")

        def work():
            found = version or dl_tools.update_available(dl_tools.version_of(dl_tools.ytdlp_path() or ""))
            if found:
                dl_tools.install(found, lambda done, total: self._inbox.put(("percent", done / total if total else 0)))
            return found

        def end(found):
            self._updating = False
            if isinstance(found, dl_tools.UpdateError):
                self.tell(str(found))
                return
            self.tell(f"yt-dlp {found} is in use now." if found else "yt-dlp is the newest already.")
            then()
        self._later(work, end)

    def update_and_retry(self, row: dq.Row) -> None:
        self.update_ytdlp(then=lambda: self.queue.retry(row))

    # ---- adding

    def paste(self) -> None:
        try:
            text = self.clipboard_get()
        except tk.TclError:
            text = ""
        self.add(text)

    def _paste_key(self, event=None) -> None:
        if self.focus_get() is not self.entry._entry:       # that one has seen the key already
            self.paste()

    def _paste_in_entry(self, event=None):
        """Links go straight to the list; anything else is pasted as usual."""
        try:
            links = engine.links_in(self.clipboard_get())
        except tk.TclError:
            links = []
        if links:
            self.paste()
            return "break"
        return None

    def add_typed(self) -> None:
        text = self.entry.get().strip()
        if text and "://" not in text and "." in text and " " not in text:
            text = "https://" + text
        if self.add(text):
            self.entry.delete(0, "end")

    def add(self, text: str) -> list[dq.Row]:
        found = engine.links_in(text)
        rows = self.queue.add(text)
        if not rows:
            self.say("This link is in the list already." if found else "No link found. Copy a link that starts with https://")
        else:
            self.say("")
        self._sync()
        return rows

    def add_all(self, row: dq.Row) -> None:
        self.queue.choose(row, [entry.id for entry in row.info.entries])
        self._sync()

    def say(self, text: str) -> None:
        """A short word at the bottom instead of the count, until something changes."""
        self._said = text
        self._foot()

    # ---- choices

    def _kind_chosen(self, kind: str) -> None:
        self.choose_quality("audio" if kind == "Audio" else self._video_quality)

    def choose_quality(self, quality: str) -> None:
        """For all rows without a choice of their own."""
        if quality != "audio":
            self._video_quality = quality
        self.queue.quality = quality
        settings.set("downloader_quality", quality)
        self.show_quality()
        for view in self.views.values():
            view.refresh()

    def show_quality(self) -> None:
        audio = self.queue.quality == "audio"
        self.kind.set("Audio" if audio else "Video")
        self.quality.set(engine.QUALITIES[self._video_quality])
        if audio:
            self.quality.grid_remove()
        else:
            self.quality.grid()

    def set_quality(self, row: dq.Row, quality: str) -> None:
        row.quality = quality
        self._inbox.put(("row", row))

    def browse(self) -> None:
        folder = filedialog.askdirectory(initialdir=self.queue.folder, title="Save videos to", parent=self)
        if folder:
            self.queue.folder = os.path.normpath(folder)
            settings.set("downloader_dir", self.queue.folder)
            self._show_folder()

    # ---- rows

    def remove(self, row: dq.Row) -> None:
        self.queue.remove(row)
        self._sync()

    def play(self, row: dq.Row) -> None:
        """In mpv; without it in the player Windows has for the file."""
        if not os.path.isfile(row.path):
            self.say("The file is not there any more.")
            return
        try:
            if os.path.isfile(mpv_path()):
                play(row.path, window=True)
            else:
                os.startfile(row.path)
        except OSError as error:
            self.say(f"The player could not be started: {error.strerror or error}")

    def show(self, row: dq.Row) -> None:
        path = row.path or (row.seen or {}).get("path") or ""
        if os.path.isfile(path):
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        elif os.path.isdir(row.folder):
            os.startfile(row.folder)

    def turn(self, by: int) -> None:
        self.page += by
        self.list._parent_canvas.yview_moveto(0)
        self._sync()

    def _sync(self) -> None:
        """One view per row of this page, in the order of the queue; a few new ones at a time."""
        every = list(self.queue.rows)
        known = {row.id for row in every}
        for store in (self._pictures, self._told):
            for gone in [key for key in store if key not in known]:
                del store[gone]
        last = max(0, (len(every) - 1) // PAGE)
        self.page = min(max(self.page, 0), last)
        first = self.page * PAGE
        rows = every[first:first + PAGE]
        ids = {row.id for row in rows}
        for gone in [key for key in self.views if key not in ids]:
            self.views.pop(gone).destroy()
        if last:
            self.page_text.configure(text=f"{first + 1}-{first + len(rows)} of {len(every)}")
            self.back.configure(state="normal" if self.page else "disabled")
            self.on.configure(state="normal" if self.page < last else "disabled")
            self.pager.grid(row=4, column=0, pady=(8, 0))
        else:
            self.pager.grid_forget()
        missing = [row for row in rows if row.id not in self.views]
        for row in missing[:ROWS_AT_ONCE]:
            self.views[row.id] = RowView(self.list, self, row)
        for at, row in enumerate(rows):
            view = self.views.get(row.id)
            if view and view.grid_info().get("row") != at:
                view.grid(row=at, column=0, sticky="ew", pady=(0, 8), padx=(0, 4))
        if rows:
            self.empty.place_forget()
        else:
            self.empty.place(in_=self.list, relx=0.5, rely=0.45, anchor="center")
        self._more = len(missing) > ROWS_AT_ONCE
        self._foot()

    _said, _more, _updating, page = "", False, False, 0

    def _foot(self) -> None:
        rows = list(self.queue.rows)
        done, total = self.queue.counts()
        size, unknown = self.queue.to_fetch()
        to_come = f"{'more than' if unknown else 'about'} {size_text(size)} to fetch" if size else ""
        self.count.configure(text=self._said or (dots(f"{done} of {total} done", to_come) if total else ""))
        waits = any(r.state in (dq.READING, dq.WAITING, dq.STOPPED) and not r.wanted for r in rows)
        self.start_button.configure(state="normal" if waits else "disabled", fg_color=th.ACCENT if waits else th.RAISED)
        self.stop_button.configure(state="normal" if any(r.wanted or r.state == dq.DOWNLOADING for r in rows) else "disabled")

    # ---- news from the threads

    def _check_tools(self) -> None:
        dl_tools.remove_old()
        if not dl_tools.ytdlp_path():
            self._inbox.put(("warn", "yt-dlp is missing from the bin folder: nothing can be downloaded."))
        elif not dl_tools.deno_path():
            self._inbox.put(("warn", "Deno is missing from the bin folder: YouTube may fail or offer fewer qualities."))
        else:
            self._inbox.put(("call", (lambda _: self.check_update(), None)))

    def _pump(self) -> None:
        changed: dict[int, dq.Row] = {}                     # many reports on one row are drawn once
        while True:
            try:
                kind, what = self._inbox.get_nowait()
            except queue.Empty:
                break
            if kind == "row":
                changed[what.id] = what
            elif kind == "thumb":
                self._show_picture(*what)
            elif kind == "warn":
                self.tell(what)
            elif kind == "percent":
                self.notice_text.configure(text=f"Updating yt-dlp…  {what:.0%}")
            elif kind == "call":
                what[0](what[1])
        news = False
        for row in changed.values():
            if row.id in self.views:
                self.views[row.id].refresh()
            news |= self._tell(row)
        if news:
            self._said = ""
        rows = self.queue.rows
        page = rows[self.page * PAGE:(self.page + 1) * PAGE]
        if news and len(rows) > (self.page + 1) * PAGE and all(r.state == dq.DONE for r in page):
            self.turn(1)                                    # this page is finished: follow the downloads
        elif self._more:
            self._sync()
        elif changed:
            self._foot()
        self._job = self.after(60, self._pump)

    def _tell(self, row: dq.Row) -> bool:
        """The Details text, once per change of state."""
        if self._told.get(row.id) == row.state:
            return False
        self._told[row.id] = row.state
        if row.state == dq.DONE:
            self._log(f"Saved  {row.path}")
        elif row.state == dq.FAILED and row.failure:
            self._log(f"Failed  {row.title}\n    {row.failure.detail or row.failure.reason}")
        return True

    def _show_picture(self, key: int, picture: Image.Image) -> None:
        self._pictures[key] = image = ctk.CTkImage(picture, picture, THUMB)
        if key in self.views:
            self.views[key].thumb.configure(image=image)

    # ---- the end

    def close(self) -> None:
        busy = any(row.wanted or row.state == dq.DOWNLOADING for row in self.queue.rows)
        if busy and not messagebox.askyesno(NAME, "Downloads are running. Stop them and close?", parent=self):
            return
        self.after_cancel(self._job)
        self.withdraw()
        self.queue.close()
        self.destroy()


def main():
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    window = DownloaderWindow()
    if len(sys.argv) > 1:
        window.add(" ".join(sys.argv[1:]))
    window.mainloop()


if __name__ == "__main__":
    main()
