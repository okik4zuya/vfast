"""Song files for the Music track: reading several at once, and measuring their loudness in the background, one after another.
No tkinter."""
import os
import threading

from core import music_render as mr
from core.edit_render import RenderError
from editor import trouble


def read_songs(paths: list[str]) -> tuple[list[dict], list[str]]:
    """(what core.musicedit.add takes, "name: why not" of the others). Slow: in a thread."""
    good, bad = [], []
    for path in paths:
        try:
            good.append(mr.probe_song(path))
        except RenderError as exc:
            bad.append(f"{os.path.basename(path)} cannot be used: {trouble.explain(exc)}")
    return good, bad


class Loudness:
    """want() says which files are not measured yet; on_found({path, source, lufs, peak, seconds}) is called through `post` for each.
    A file is measured once: one that is silent, or cannot be read, is not tried again and again."""

    def __init__(self, post, on_found, on_step=lambda: None):
        """on_step(): one more file was looked at, also when nothing came of it."""
        self._post, self._found, self._step = post, on_found, on_step
        self._open: set[str] = set()
        self._asked: list[tuple[dict, str]] = []
        self._known: set[tuple] = set()
        self._lock = threading.Lock()
        self._busy = self._closed = False
        self._proc = None

    @property
    def busy(self) -> bool:
        return self._busy

    def waiting(self, path: str) -> bool:
        """Its loudness will be known soon."""
        return path in self._open

    def want(self, files: list[tuple[dict, str]]):
        """(row of the file in the edit, its real path)"""
        with self._lock:
            for row, path in files:
                key = path, repr(row["source"])
                if key not in self._known:
                    self._known.add(key)
                    self._open.add(path)
                    self._asked.append(({"path": row["path"], "source": row["source"]}, path))
            start = bool(self._asked) and not self._busy and not self._closed
            self._busy = self._busy or start
        if start:
            threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        while True:
            with self._lock:
                if self._closed or not self._asked:
                    self._busy = False
                    return
                row, path = self._asked.pop(0)
            try:
                lufs, peak, seconds = mr.measure(path, self._running)
                found = {**row, "lufs": lufs, "peak": peak, "seconds": round(seconds, 6)}
            except (RenderError, OSError):          # gone or damaged: it stays as loud as it is, the render says why it cannot
                found = None
            self._post(lambda f=found, p=path: self._done(f, p))

    def _done(self, found: dict | None, path: str):
        if not self._closed:
            self._open.discard(path)
            if found:
                self._found(found)
            self._step()

    def _running(self, proc):
        self._proc = proc
        if self._closed:
            self._stop()

    def _stop(self):
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass

    def close(self):
        self._closed = True
        self._stop()
