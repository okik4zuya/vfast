"""Notices when a file the edit uses goes away (deleted, renamed, its drive unplugged) or comes back while the video is open.
The looking is done in a thread: a drive that does not answer must not stop the window. No tkinter."""
import os
import threading

from core.clip_render import probe_media
from core.clipspec import stamp
from core.edit_render import RenderError

EVERY_MS = 2000


class Watch:
    """wanted() -> (paths of videos, paths of other files). on_change(gone, back): gone = paths; back = {path: Media, or None for
    a file that is no video}. Only a change is told: a file that was never there is the business of whoever opened the edit.
    on_look(stamp of `edit`): after every look, for the edit's own file."""

    def __init__(self, post, after, cancel, wanted, on_change, edit: str = "", on_look=lambda stamp: None):
        self._post, self._after, self._cancel, self._wanted, self._tell = post, after, cancel, wanted, on_change
        self._edit, self._on_look = edit, on_look
        self._there: dict[str, bool] = {}
        self._busy = self._closed = False
        self._job = after(EVERY_MS, self._tick)

    def _tick(self):
        self._job = self._after(EVERY_MS, self._tick)
        self.look()

    def look(self):
        if not self._busy and not self._closed:
            self._busy = True
            threading.Thread(target=self._look, args=self._wanted(), daemon=True).start()

    def _look(self, videos, others):
        there, back = {p: os.path.isfile(p) for p in {*videos, *others}}, {}
        for path, now in there.items():
            if now and self._there.get(path) is False:
                try:
                    back[path] = probe_media(path) if path in videos else None
                except RenderError:                          # still being copied, or no video: looked at again next time
                    there[path] = False
        now = stamp(self._edit) if self._edit else None
        self._post(lambda: self._seen(there, back, now))

    def _seen(self, there: dict[str, bool], back: dict, now: tuple | None = None):
        self._busy = False
        if self._closed:
            return
        gone = {p for p, now in there.items() if not now and self._there.get(p)}
        self._there = there
        if gone or back:
            self._tell(gone, back)
        self._on_look(now)

    def close(self):
        self._closed = True
        if self._job is not None:
            self._cancel(self._job)
            self._job = None
