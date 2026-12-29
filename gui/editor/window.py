"""The window: start screen or one open video, and the keys."""
import gc
import os
import queue
import sys
import threading
import time
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.clipspec import MAIN
from core.media import is_audio
from core.paths import ffmpeg_path, ffprobe_path, mpv_path
from editor import recent, theme, trouble
from editor.claim import Claim
from editor.edit_timeline import focus_is_text
from editor.inspector.project import ShortcutsPage
from editor.inspector.script import ScriptPage
from editor.inspector.settings import SettingsPage
from editor.inspector.voice import CuePage
from editor.model import EditModel, open_media
from editor.start_screen import StartScreen
from editor.workspace import SONGS, VIDEOS, Workspace, by_name, read_files

TITLE = "vfast Editor"
FILES = [("Videos and audio", f"{VIDEOS[0][1]} {SONGS[0][1]}"), VIDEOS[0], ("Audio", SONGS[0][1]), VIDEOS[1]]
MIN_W, MIN_H = 760, 520


def _icon() -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "assets", "icon", "app-icon.ico")


class EditorWindow(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=theme.BG)
        self.title(TITLE)
        k = self._get_window_scaling()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = max(min(1240, int(sw / k) - 60), MIN_W), max(min(820, int(sh / k) - 110), MIN_H)      # title and task bar stay visible
        self.geometry(f"{w}x{h}+{max((sw - int(w * k)) // 2, 0)}+{max((sh - int(h * k)) // 2 - 40, 0)}")
        self.minsize(MIN_W, MIN_H)
        try:
            self.iconbitmap(_icon())
        except Exception:
            pass
        self._calls: queue.Queue = queue.Queue()
        self.start: StartScreen | None = None
        self.ws: Workspace | None = None
        self._opening = 0
        self._f11 = 0.0
        self._claim: Claim | None = None      # the open video, for other windows
        self._formats = {False: "mp4", True: "mp3"}      # audio project? -> what was chosen last on the Render page
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._bind_keys()
        self._poll_job = self.after(30, self._run_calls)
        gc.disable()                      # see _tidy
        self._tidied = 0
        self.after(1000, self._tidy)
        self.show_start()

    def _tidy(self):
        """Python's cycle collector runs in whatever thread happens to be active. There it deletes the fonts of closed pages,
        which asks this thread for Tk; when this thread is just waiting for that one to start, the window hangs for good (seen in
        phase 3). So it only runs here."""
        self._tidied += 1
        gc.collect(2 if self._tidied % 20 == 0 else 1)
        self.after(1000, self._tidy)

    def destroy(self):
        super().destroy()
        gc.enable()

    # ---- calls from other threads -----------------------------------------------------------------------------
    def post(self, fn):
        self._calls.put(fn)

    def _run_calls(self):
        try:
            while True:
                self._calls.get_nowait()()
        except queue.Empty:
            pass
        finally:
            self._poll_job = self.after(30, self._run_calls)

    # ---- screens --------------------------------------------------------------------------------------------------
    def show_start(self, problem: str = ""):
        missing = self._missing()
        if missing:
            problem = trouble.tools_text(missing)
        self.start = StartScreen(self, self.browse, self.open_video, problem, can_open=not missing, on_retry=self._look_again)
        self.start.pack(fill="both", expand=True)

    @staticmethod
    def _missing() -> list[str]:
        return trouble.missing_tools((ffmpeg_path(), ffprobe_path(), mpv_path()))

    def _look_again(self):
        self.start.destroy()
        self.show_start()

    def browse(self):
        """Several files: the first (by name) is opened, the others stand behind it. With videos among them the first video is it."""
        paths = by_name(filedialog.askopenfilenames(parent=self, title="Open a video or audio file, or several to join them", initialdir=recent.folder(),
                                                    filetypes=FILES))
        if paths:
            first = next((p for p in paths if not is_audio(p)), paths[0])
            self.open_video(first, [p for p in paths if p != first])

    def _say(self, text: str, busy: bool = False):
        """`busy`: a file is being opened; the text stays, with a moving bar, until the next one."""
        if self.ws is not None:
            self.ws.wait_for("open", text if busy else "")
            if not busy:
                self.ws.toast(text)
        elif self.start is not None:
            self.start.say(text, busy)

    def open_video(self, path: str, more: list[str] = ()):
        """Reads the file first (in a thread); the open video stays until the new one is known to work."""
        self._opening += 1
        n = self._opening
        missing = self._missing()
        if missing:                           # also a video given on the command line
            self._say(trouble.tools_text(missing))
            return
        self._say(f"Opening {theme.short_name(path)}…", busy=True)
        self.update_idletasks()               # seen at once, also when the dialog has just closed

        def work():
            src, error, others = None, "", None
            try:
                src = open_media(path) if os.path.isfile(path) else None
                error = "" if src else "it is not there any more"
                others = read_files(more, is_audio(path)) if src and more else None
            except Exception as exc:                     # noqa: BLE001 - never stay on "Opening"
                error = str(exc) or type(exc).__name__
            self.post(lambda: self._probed(n, path, src, error, others))
        threading.Thread(target=work, daemon=True).start()

    def _probed(self, n: int, path: str, src, error: str, others=None):
        if n != self._opening:
            return
        if src is None:
            self._say(f"{os.path.basename(path)} cannot be opened: {error.splitlines()[-1] if error else 'unknown reason'}")
            return
        claim = self._claim if self._claim and self._claim.of(path) else Claim(path, following=True)
        if claim is not self._claim and claim.shared and not messagebox.askyesno(
                "Open in another window", f"{os.path.basename(path)} is already open in another vfast Editor window. Two windows overwrite each "
                "other's changes: the one that saves last wins.\n\nOpen it here too?", icon="warning", default="no", parent=self):
            claim.release()
            self._say("")
            return
        zen = self.ws is not None and self.ws.zen is not None
        if self.ws is not None:
            if not self.ws.can_leave():
                if claim is not self._claim:
                    claim.release()
                self._say("")
                return
            if zen and not src[MAIN].has_video:          # there is no zen mode without a picture
                self.ws.set_zen(False)
            self.ws.leave()
            self.ws = None
        if self.start is not None:
            self.start.destroy()
            self.start = None
        if claim is not self._claim:
            self._let_go()
            self._claim = claim
        model = EditModel(self.after, self.after_cancel)
        model.open(src)
        if claim.shared:
            model.notices.append(f"This {model.thing} was open in another window too when it was opened here. The window that saves last wins: "
                                 "close the other one.")
        recent.opened(path)
        self.title(f"{os.path.basename(path)} - {TITLE}")
        self.ws = Workspace(self, model, self.post, self.browse, self._formats)
        self.ws.pack(fill="both", expand=True)
        if zen:
            self.ws.set_zen(True)
        if others:
            self.ws.join(*others)

    def _let_go(self):
        if self._claim is not None:
            self._claim.release()
            self._claim = None

    def on_close(self):
        if self.ws is not None:
            if not self.ws.can_leave():
                return
            self.ws.leave()
            self.ws = None
        self._let_go()
        for job in self.tk.call("after", "info"):            # timers of widgets that are going away
            try:
                self.after_cancel(job)
            except ValueError:
                pass
        self.destroy()

    # ---- keys --------------------------------------------------------------------------------------------------------
    def _bind_keys(self):
        self.bind("<Button-1>", self._leave_field, add="+")
        plain = {"<space>": "play_pause", "<Home>": "go_start", "<End>": "go_end", "<Delete>": "delete_selected", "<Escape>": "escape",
                 "<KeyPress-s>": "split", "<KeyPress-S>": "split",
                 "<KeyPress-d>": "delete_selected", "<KeyPress-D>": "delete_selected",
                 "<KeyPress-h>": "toggle_panels", "<KeyPress-H>": "toggle_panels"}
        for seq, name in plain.items():
            self.bind(seq, lambda e, n=name: self._key(e, lambda ws: getattr(ws, n)()))
        for seq, s in (("<Left>", -5), ("<Right>", 5), ("<Shift-Left>", -1), ("<Shift-Right>", 1)):
            self.bind(seq, lambda e, s=s: self._key(e, lambda ws: ws.step(s)))
        for key, n in (("comma", -1), ("period", 1)):
            self.bind(f"<KeyPress-{key}>", lambda e, n=n: self._key(e, lambda ws: ws.step_frame(n)))
        for key, is_start in (("i", True), ("I", True), ("o", False), ("O", False)):
            self.bind(f"<KeyPress-{key}>", lambda e, s=is_start: self._key(e, lambda ws: ws.mark(s)))
        for key in ("r", "R"):
            self.bind(f"<KeyPress-{key}>", lambda e: self._key(e, lambda ws: ws.record_key()))
        for n in range(1, 9):                                       # up to SPEED_MAX; "<1>" would be a mouse button
            self.bind(f"<KeyPress-{n}>", lambda e, n=n: self._key(e, lambda ws: ws.speed_clips(n)))
        for key, step in (("Left", -1), ("Right", 1)):
            self.bind(f"<Alt-{key}>", lambda e, s=step: self._clip_key(lambda ws: ws.nudge(s)))
        for key, step in (("Up", -1), ("Down", 1)):
            self.bind(f"<Control-{key}>", lambda e, s=step: self._cue_key(e, s))
        for keys, name in (("cC", "copy_clips"), ("vV", "paste_clips")):
            for key in keys:
                self.bind(f"<Control-{key}>", lambda e, n=name: self._clip_key(lambda ws: getattr(ws, n)()))
        self.bind("<Control-comma>", lambda e: self._command(lambda ws: None if ws.model.audio else ws.show_page(SettingsPage)))
        for key in ("z", "Z"):                                      # Caps Lock gives Z too: the Shift bit tells
            self.bind(f"<Control-{key}>", lambda e: self._command(lambda ws: ws.redo() if e.state & 1 else ws.undo()))
        for key in ("y", "Y"):
            self.bind(f"<Control-{key}>", lambda e: self._command(lambda ws: ws.redo()))
        for key in ("o", "O"):
            self.bind(f"<Control-{key}>", lambda e: self._browse_key())
            self.bind_class("Text", f"<Control-{key}>", lambda e: None)      # Tk's own: a new line in the text, before the dialog
        self.bind("<F11>", self._zen_key)
        self.bind("<F1>", lambda e: self._command(lambda ws: ws.show_page(ShortcutsPage)))

    def _key(self, event, do):
        """A key that is also text: not while typing, not with Ctrl / Alt."""
        if self.ws is None or event.state & 0x20004:
            return None
        if focus_is_text(self):
            if event.keysym == "Escape":
                self.focus_set()                                    # Esc leaves the field first
            return None
        if self.ws.timeline.dragging and event.keysym != "Escape":
            return "break"
        do(self.ws)
        return "break"

    def _clip_key(self, do):
        """A key with Ctrl / Alt that means the clips, but in a text field the text."""
        if self.ws is None or focus_is_text(self):
            return None
        if not self.ws.timeline.dragging:
            do(self.ws)
        return "break"

    def _cue_key(self, event, step: int):
        """Also from a field of a cue's page; its text box has this key itself. In other fields Tk's own meaning stays."""
        if self.ws is None or self.ws.model.audio or event.state & 1 or focus_is_text(self) and not isinstance(self.ws.page, (CuePage, ScriptPage)):
            return None
        return self._command(lambda ws: ws.step_cue(step))

    def _command(self, do):
        if self.ws is not None and not self.ws.timeline.dragging:
            do(self.ws)
        return "break"

    def _zen_key(self, event):
        last, self._f11 = self._f11, time.monotonic()
        return self._command(lambda ws: ws.toggle_zen()) if self._f11 - last > 0.15 else "break"       # held down: not in and out

    def _browse_key(self):
        if self.start is None or self.start.open_button.cget("state") == "normal":
            self.browse()
        return "break"

    def _leave_field(self, event):
        """A click anywhere else ends typing (CTk's buttons do not take the focus), so I / O / Delete work again."""
        if event.widget is not self and not isinstance(event.widget, str) and event.widget.winfo_class() in ("Entry", "Text"):
            return
        if focus_is_text(self):
            self.focus_set()
