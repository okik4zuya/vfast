"""What vfast Downloader keeps between two starts, beside settings.json: the videos fetched so far, and the unfinished queue."""
import json
import os
import threading
import time

from core import settings

MAX_HISTORY = 5000


class Store:
    def __init__(self, folder: str | None = None):
        self.folder = folder or os.path.dirname(settings._path())
        self._lock = threading.Lock()
        raw = self._read("downloader-history.json")
        self._history = {k: v for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}
        self._claim = self._claimed()

    def _claimed(self):
        """Only the first window keeps the queue: a second one would fetch the same videos again and overwrite the list."""
        import msvcrt
        try:
            os.makedirs(self.folder, exist_ok=True)
            lock = open(os.path.join(self.folder, "downloader.lock"), "a+")
        except OSError:
            return None
        try:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            return lock
        except OSError:
            lock.close()
            return None

    def close(self) -> None:
        if self._claim:
            self._claim.close()
            self._claim = None

    def _read(self, name: str):
        try:
            with open(os.path.join(self.folder, name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _write(self, name: str, data) -> None:
        path = os.path.join(self.folder, name)
        try:
            os.makedirs(self.folder, exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(path + ".tmp", path)
        except OSError:
            pass                                            # a full disk shows itself in the download

    # ---- history

    def seen(self, key: str) -> dict | None:
        """{"path", "when" (seconds since 1970)} of a video that was fetched before."""
        return self._history.get(key) if key else None

    def fetched(self, key: str, path: str) -> None:
        if not key:
            return
        with self._lock:
            self._history.pop(key, None)
            self._history[key] = {"path": path, "when": int(time.time())}
            for old in list(self._history)[:-MAX_HISTORY]:
                del self._history[old]
            self._write("downloader-history.json", self._history)

    # ---- the unfinished queue

    def load_queue(self) -> list[dict]:
        raw = self._read("downloader-queue.json") if self._claim else None
        return [r for r in raw if isinstance(r, dict) and isinstance(r.get("url"), str)] if isinstance(raw, list) else []

    def save_queue(self, rows: list[dict]) -> None:
        with self._lock:
            if self._claim:
                self._write("downloader-queue.json", rows)
