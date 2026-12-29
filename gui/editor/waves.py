"""The sound of the clips as a picture: the loudest moment of every hundredth of a second of a file, worked out once in the
background and kept in `<base>.edit/waves/`. No tkinter.

A video that was only looked at leaves nothing on the disk: the files are written once there is an edit to keep them with."""
import array
import hashlib
import os
import subprocess
import sys
import threading
import time

from core.clipspec import work_dir
from core.paths import ffmpeg_path
from core.sequence import Media

RATE = 100                # values per second, 0..255
TELL_S = 0.3              # s between two signs of how far it is
SAMPLES = 8000            # Hz, more than enough for a picture
_FLAGS = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if sys.platform == "win32" else 0


def level(peak: int) -> int:
    """Quiet speech must be seen too, so not in proportion."""
    return min(round(255 * (peak / 32768) ** 0.6), 255)


def peaks(path: str, running=lambda proc: None, tell=lambda seconds: None) -> bytes:
    """One value per 1/RATE s from the file's start; b"" when there is no sound that can be read, or it was stopped.
    `running(proc)` gets the ffmpeg process, to stop it; `tell(seconds)` how much of the file is done."""
    try:
        proc = subprocess.Popen([ffmpeg_path(), "-v", "error", "-nostdin", "-threads", "1", "-i", path, "-map", "0:a:0", "-af",
                                 f"aresample={SAMPLES}:async=1:first_pts=0,aformat=sample_fmts=s16:channel_layouts=mono", "-f", "s16le", "-"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_FLAGS)
    except OSError:
        return b""
    running(proc)
    out, step = bytearray(), SAMPLES // RATE
    with proc.stdout:
        while data := proc.stdout.read(2 * SAMPLES):
            a = array.array("h", data[:len(data) // 2 * 2])
            for i in range(0, len(a), step):
                piece = a[i:i + step]
                out.append(level(max(max(piece), -min(piece))))
            tell(len(out) / RATE)
    return bytes(out) if proc.wait() == 0 else b""


def stretched(data: bytes) -> bytes:
    """For drawing: a quiet microphone fills the block too. The rare loudest moments (a click) do not count, and hardly anything
    is not made into something (at most 3 times)."""
    loud = sorted(data)[int(len(data) * 0.995)] if data else 0
    k = min(255 / max(loud, 1), 3.0)
    return data.translate(bytes(min(round(v * k), 255) for v in range(256)))


def file_name(path: str) -> str:
    st = os.stat(path)
    return hashlib.sha256(f"{os.path.normcase(os.path.abspath(path))}|{st.st_size}|{st.st_mtime}|{RATE}".encode()).hexdigest()[:20] + ".wave"


class Waves:
    """follow() says which files are wanted; get() gives what is there; `on_ready` is called through `post` for each new one,
    `on_progress` now and then while one is being made: making() says how far it is."""

    def __init__(self, post, on_ready, on_progress=lambda: None):
        self._post, self._ready, self._progress = post, on_ready, on_progress
        self._lengths: dict[str, float] = {}         # path -> seconds, of what was asked for
        self._done, self._told = 0.0, 0.0            # seconds of the first one asked for; when that was told
        self._data: dict[str, bytes] = {}            # path -> values
        self._shown: dict[str, bytes] = {}           # the same, stretched
        self._asked: list[str] = []
        self._kept: set[str] = set()                 # paths whose file is on the disk
        self._folder = ""
        self._lock = threading.Lock()
        self._busy = self._closed = False
        self._proc = None

    def get(self, m: Media | None) -> bytes:
        return self._shown.get(m.path, b"") if m else b""

    def making(self, m: Media | None) -> int | None:
        """Percent; None = it is there, or there is none to be made. What is quickly done never shows up here."""
        asked = self._asked[:]
        if m is None or m.path not in asked or not self._told:
            return None
        return min(int(100 * self._done / max(self._lengths[m.path], 0.01)), 99) if m.path == asked[0] else 0

    def follow(self, video: str, media: list[Media], keep: bool):
        """`keep`: there is an edit, so files may be written beside the video."""
        folder = os.path.join(work_dir(video), "waves")
        with self._lock:
            for m in media:
                if m.has_audio and not m.missing and m.path not in self._data and m.path not in self._asked:
                    self._lengths[m.path] = m.duration
                    self._asked.append(m.path)
            start = bool(self._asked) and not self._busy and not self._closed
            self._busy = self._busy or start
            self._folder, self._read_from = folder if keep else "", folder
        if start:
            threading.Thread(target=self._work, daemon=True).start()
        if keep:
            self._keep()

    def _keep(self):
        with self._lock:
            folder, todo = self._folder, {p: d for p, d in self._data.items() if d and p not in self._kept}
            if not folder:
                return
            for path, data in todo.items():
                to = folder
                try:
                    to = os.path.join(folder, file_name(path))
                    os.makedirs(folder, exist_ok=True)
                    with open(to + ".part", "wb") as f:
                        f.write(data)
                    os.replace(to + ".part", to)
                except OSError:                      # read-only, full: it is worked out again next time
                    try:
                        os.remove(to + ".part")
                    except OSError:
                        pass
                self._kept.add(path)

    def _work(self):
        while True:
            with self._lock:
                if self._closed or not self._asked:
                    self._busy = False
                    return
                path = self._asked[0]
                self._done, began = 0.0, time.monotonic()
            data = self._saved(path)
            if data:
                self._kept.add(path)
            else:
                last = [began]

                def tell(seconds):
                    self._done, now = seconds, time.monotonic()
                    if now - last[0] >= TELL_S:
                        last[0] = self._told = now
                        self._post(self._tell_progress)
                data = peaks(path, self._running, tell)
            shown = stretched(data)
            with self._lock:
                self._asked.pop(0)
                if self._closed:
                    self._busy = False
                    return
                self._data[path], self._shown[path] = data, shown
                self._done = 0.0
                if not self._asked:
                    self._told = 0.0
            self._keep()
            self._post(self._tell)

    def _saved(self, path: str) -> bytes:
        try:
            with open(os.path.join(self._read_from, file_name(path)), "rb") as f:
                return f.read()
        except OSError:
            return b""

    def _running(self, proc):
        self._proc = proc
        if self._closed:
            self._stop()

    def _tell(self):
        if not self._closed:
            self._ready()

    def _tell_progress(self):
        if not self._closed:
            self._progress()

    def _stop(self):
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass

    def close(self):
        self._closed = True
        self._stop()
