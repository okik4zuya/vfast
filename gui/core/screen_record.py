import ctypes
import os
import re
import subprocess
import sys
import threading
import time

from core.paths import ffmpeg_path

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def list_microphones() -> list[str]:
    """Enumerate dshow audio devices by parsing ffmpeg -list_devices stderr."""
    proc = subprocess.run(
        [ffmpeg_path(), "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_CREATE_NO_WINDOW,
    )
    devices = []
    for line in proc.stderr.splitlines():
        match = re.search(r'"(.+)"\s+\(audio\)\s*$', line.strip())
        if match:
            devices.append(match.group(1))
    return devices


_REC_SUFFIX = ".rec.mkv"
# <name>.rec.mkv, then <name>.part2.rec.mkv, .part3 ... when a recording had to be restarted.
_REC_NAME = re.compile(r"^(?P<base>.+?)(?:\.part(?P<n>\d+))?\.rec\.mkv$", re.IGNORECASE)

GAIN_CHOICES_DB = [0, 6, 12, 18, 24]


def build_audio_filter(gain_db: float = 0, normalize: bool = False) -> str:
    """ffmpeg -af chain for the mic: sync resample, optional normalization, optional gain.

    Normalization = high-pass + adaptive denoise + noise gate + compressor + fixed makeup gain.
    NOT dynaudnorm: tested on a real quiet-mic recording, it lifted the noise floor ~30 dB
    between words (its `t` threshold did not prevent that). This chain raised speech ~24 dB
    while the floor stayed at its original level (-60 dB). `gain_db` is added on top.
    A limiter closes the chain so boosted peaks never clip.
    """
    chain = ["aresample=async=1:first_pts=0"]
    makeup = 0
    if normalize:
        chain += [
            "highpass=f=80",
            "afftdn=nr=20:nf=-55:tn=1",
            "agate=threshold=0.008:range=0.05:ratio=2:attack=10:release=300",
            "acompressor=threshold=0.02:ratio=4:attack=20:release=300:makeup=4",
        ]
        makeup = 14
    total = makeup + gain_db
    if total:
        chain.append(f"volume={total:g}dB")
    if total or normalize:
        chain.append("alimiter=limit=0.95")
    return ",".join(chain)


def remux_to_mp4(src: str, dst: str, log=print) -> bool:
    """Stream-copy a recording into MP4. Deletes src only if the remux succeeded."""
    proc = subprocess.run(
        [ffmpeg_path(), "-y", "-i", src, "-c", "copy", "-movflags", "+faststart", dst],
        capture_output=True,
        creationflags=_CREATE_NO_WINDOW,
    )
    if proc.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
        os.remove(src)
        return True
    log(f"[ScreenRecord] Remux failed; raw recording kept at {src}")
    return False


def _probe(path: str) -> tuple[tuple[int, int] | None, float | None]:
    """((width, height), seconds) of a recording; None for what ffmpeg cannot tell. No ffprobe: the recorder exe has none."""
    proc = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-i", path],
        capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_CREATE_NO_WINDOW,
    )
    size = re.search(r"Video: .*?\b(\d{2,5})x(\d{2,5})\b", proc.stderr)
    dur = re.search(r"Duration: (\d+):(\d+):([\d.]+)", proc.stderr)
    return (
        (int(size[1]), int(size[2])) if size else None,
        int(dur[1]) * 3600 + int(dur[2]) * 60 + float(dur[3]) if dur else None,
    )


def _concat_to_mp4(parts: list[str], dst: str, seconds: float, log=print) -> bool:
    """Join parts without re-encoding. Deletes them only if the result is as long as they are together."""
    list_path = os.path.splitext(dst)[0] + ".parts.txt"
    try:
        with open(list_path, "w", encoding="utf-8") as f:
            for part in parts:
                quoted = os.path.abspath(part).replace("\\", "/").replace("'", "'\\''")
                f.write(f"file '{quoted}'\n")
        proc = subprocess.run(
            [ffmpeg_path(), "-y", "-f", "concat", "-safe", "0", "-i", list_path,
             "-map", "0", "-c", "copy", "-movflags", "+faststart", dst],
            capture_output=True, creationflags=_CREATE_NO_WINDOW,
        )
    finally:
        if os.path.exists(list_path):
            os.remove(list_path)
    if proc.returncode == 0 and os.path.exists(dst):
        joined = _probe(dst)[1] or 0
        if joined >= seconds - 1 - 0.5 * len(parts):
            for part in parts:
                os.remove(part)
            return True
    log(f"[ScreenRecord] Joining failed; the {len(parts)} raw parts are kept next to {dst}")
    return False


def finalize_parts(parts: list[str], dst: str, log=print) -> list[str]:
    """Turn the raw parts of one recording into MP4; returns the files made (one, unless the screen size changed)."""
    parts = [p for p in parts if os.path.exists(p) and os.path.getsize(p) > 0]
    if len(parts) > 1:
        probed = [(p, *_probe(p)) for p in parts]
        for p, size, _ in probed:
            if size is None:
                log(f"[ScreenRecord] Unreadable part left as it is: {p}")
        probed = [x for x in probed if x[1] is not None]
        parts = [x[0] for x in probed]
        if len(parts) > 1 and len({x[1] for x in probed}) == 1:
            log(f"[ScreenRecord] Joining {len(parts)} parts...")
            return [dst] if _concat_to_mp4(parts, dst, sum(x[2] or 0 for x in probed), log) else []
        if len(parts) > 1:
            log("[ScreenRecord] The screen size changed while recording: each part is saved as its own file.")
    made = []
    for i, part in enumerate(parts):
        out = dst if i == 0 else f"{os.path.splitext(dst)[0]}_part{i + 1}.mp4"
        if remux_to_mp4(part, out, log):
            made.append(out)
    return made


def _base_of(raw: str) -> str:
    match = _REC_NAME.match(os.path.basename(raw))
    return os.path.normcase(os.path.join(os.path.dirname(raw), match["base"])) if match else os.path.normcase(raw)


def find_unfinished(folder: str) -> list[str]:
    """Raw .rec.mkv files left behind by a crash / power loss."""
    if not folder or not os.path.isdir(folder):
        return []
    return [os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(_REC_SUFFIX)]


def recover_unfinished(folder: str, log=print, exclude: str | None = None) -> list[str]:
    """Remux leftover raw recordings to MP4; returns the MP4 paths produced.

    `exclude` is the raw file of a recording in progress, which must be left alone.
    """
    sessions: dict[str, list[tuple[int, str]]] = {}
    for src in find_unfinished(folder):
        match = _REC_NAME.match(os.path.basename(src))
        if not match or (exclude and _base_of(src) == _base_of(exclude)):
            continue
        sessions.setdefault(match["base"], []).append((int(match["n"] or 1), src))
    recovered = []
    for base, found in sessions.items():
        dst = os.path.join(folder, base + ".mp4")
        if os.path.exists(dst):
            dst = os.path.join(folder, base + "_recovered.mp4")
        log(f"[ScreenRecord] Recovering unfinished recording: {base}")
        recovered += finalize_parts([src for _, src in sorted(found)], dst, log)
    return recovered


def can_capture_screen() -> bool:
    """False while Windows shows a desktop we may not capture: a UAC prompt, the sign-in screen, Ctrl+Alt+Del."""
    if sys.platform != "win32":
        return True
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    user32.GetThreadDesktop.restype = ctypes.c_void_p
    user32.CloseDesktop.argtypes = [ctypes.c_void_p]
    user32.GetUserObjectInformationW.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]

    def name(handle):
        buf = ctypes.create_unicode_buffer(256)
        ok = user32.GetUserObjectInformationW(handle, 2, buf, ctypes.sizeof(buf), None)  # 2 = UOI_NAME
        return buf.value if ok else None

    shown = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS; refused for the secure desktop
    if not shown:
        return False
    try:
        ours = user32.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
        return name(shown) is not None and name(shown) == name(ours)
    finally:
        user32.CloseDesktop(shown)


RECORDING = "recording"
INTERRUPTED = "interrupted"  # nothing is being recorded; the recorder is trying to go on by itself
FAILED = "failed"            # gave up; stop() still saves what there is

_CAPTURE_LOST = re.compile(rb"Failed to capture image|\[in#0/gdigrab[^\]]*\] Error during demuxing")
_MAX_QUICK_EXITS = 5


class ScreenRecorder:
    """Start/stop wrapper around an ffmpeg gdigrab+dshow capture process.

    Records to a Matroska file, which stays playable up to the last written data
    if the machine dies mid-recording (MP4 would lose its index and be unplayable),
    then remuxes to the requested MP4 on a clean stop.

    gdigrab gives up for good the first time it may not read the screen (error 5: UAC prompt, lock screen,
    Ctrl+Alt+Del) while ffmpeg keeps recording the microphone. A watcher thread reads ffmpeg's log for that, ends the
    part, waits until the screen can be captured again and records on into a new part; stop() joins the parts.
    `state` and `interruptions` are for the UI to poll.
    """

    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._log_file = None
        self._log_path: str | None = None
        self._log_pos = 0
        self._output_path: str | None = None
        self._parts: list[str] = []
        self._mic: tuple = ()
        self._watcher: threading.Thread | None = None
        self._stopping = threading.Event()
        self._active = False
        self.state = RECORDING
        self.interruptions = 0
        self.beep = True

    @property
    def running(self) -> bool:
        """From start() to stop(), also while interrupted."""
        return self._active

    def start(self, mic_name: str, output_path: str, log=print,
              gain_db: float = 0, normalize: bool = False):
        if self.running:
            return
        log("[ScreenRecord] Starting recording...")
        if gain_db or normalize:
            log(f"[ScreenRecord] Mic boost: {gain_db:+g} dB, normalize {'on' if normalize else 'off'}")
        self._output_path = output_path
        self._mic = (mic_name, gain_db, normalize)
        self._parts = []
        self._stopping.clear()
        self.state = RECORDING
        self.interruptions = 0
        # ffmpeg's stderr goes to a log next to the output so dropped frames /
        # buffer warnings can be diagnosed after the fact. All parts share it.
        self._log_path = os.path.splitext(output_path)[0] + ".ffmpeg.log"
        self._log_file = open(self._log_path, "wb")
        log(f"[ScreenRecord] ffmpeg log: {self._log_path}")
        try:
            self._start_part()
        except OSError:
            self._log_file.close()
            self._log_file = None
            raise
        self._active = True
        self._watcher = threading.Thread(target=self._watch, args=(log,), daemon=True)
        self._watcher.start()

    def _command(self, raw_path: str) -> list[str]:
        mic_name, gain_db, normalize = self._mic
        # Wallclock timestamps give video and audio a shared time base, so a slow
        # dshow init no longer shifts one stream relative to the other.
        return [
            ffmpeg_path(), "-y",
            "-use_wallclock_as_timestamps", "1", "-thread_queue_size", "1024",
            "-f", "gdigrab", "-framerate", "30", "-i", "desktop",
            "-use_wallclock_as_timestamps", "1", "-thread_queue_size", "1024",
            "-f", "dshow", "-i", f"audio={mic_name}",
            "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-fps_mode", "cfr", "-r", "30",
            "-c:a", "aac", "-b:a", "192k",
            "-af", build_audio_filter(gain_db, normalize),
            "-pix_fmt", "yuv420p",
            raw_path,
        ]

    def _start_part(self):
        stem = os.path.splitext(self._output_path)[0]
        n = len(self._parts) + 1
        raw = stem + ("" if n == 1 else f".part{n}") + _REC_SUFFIX
        self._log_pos = os.path.getsize(self._log_path)  # not tell(): ffmpeg writes through the same handle
        self._proc = subprocess.Popen(
            self._command(raw),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=self._log_file,
            creationflags=_CREATE_NO_WINDOW,
        )
        self._parts.append(raw)

    def _end_part(self):
        """Let ffmpeg finish its file; only force it when it does not answer."""
        if self._proc is None:
            return
        try:
            self._proc.communicate(input=b"q", timeout=30)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
        self._proc = None
        # A part that never got going leaves no file or an empty one: its number can be used again.
        if self._parts and not (os.path.exists(self._parts[-1]) and os.path.getsize(self._parts[-1])):
            empty = self._parts.pop()
            if os.path.exists(empty):
                os.remove(empty)

    def _set_state(self, state: str):
        if state == self.state:
            return
        self.state = state
        if self.beep and sys.platform == "win32":
            import winsound
            winsound.MessageBeep(winsound.MB_OK if state == RECORDING else winsound.MB_ICONHAND)

    def _wait_for_trouble(self) -> str | None:
        """Follow ffmpeg's log until "capture" (the screen was lost) or "exit" (ffmpeg ended); None = stop() was called."""
        tail = b""
        with open(self._log_path, "rb") as f:
            f.seek(self._log_pos)
            while True:
                exited = self._proc.poll() is not None  # before reading, so its last lines are read too
                tail = tail[-300:] + f.read()
                if _CAPTURE_LOST.search(tail):
                    return "capture"
                if exited:
                    return "exit"
                if b"frame=" in tail:
                    self._set_state(RECORDING)
                if self._stopping.wait(0.25):
                    return None

    def _watch(self, log):
        tries = quick_exits = 0
        while True:
            began = time.monotonic()
            trouble = self._wait_for_trouble()
            if trouble is None or self._stopping.is_set():
                return
            lasted = time.monotonic() - began
            if self.state == RECORDING:
                self.interruptions += 1
                tries = 0
                log("[ScreenRecord] WARNING: " + (
                    "Windows blocked the screen capture (UAC prompt or lock screen?). "
                    if trouble == "capture" else "ffmpeg ended by itself (see the ffmpeg log). ")
                    + "Recording goes on by itself as soon as possible...")
                self._set_state(INTERRUPTED)
            self._end_part()
            quick_exits = quick_exits + 1 if trouble == "exit" and lasted < 10 else 0
            if quick_exits >= _MAX_QUICK_EXITS:
                log("[ScreenRecord] ERROR: recording cannot go on. Press Stop to save what was recorded.")
                self._set_state(FAILED)
                return
            tries += 1
            if self._stopping.wait(min(0.5 * tries, 5)):
                return
            while not can_capture_screen():
                if self._stopping.wait(0.5):
                    return
            try:
                self._start_part()
            except OSError as e:
                log(f"[ScreenRecord] ERROR: cannot start ffmpeg again: {e}. Press Stop to save what was recorded.")
                self._set_state(FAILED)
                return
            log(f"[ScreenRecord] Recording again (part {len(self._parts)}).")

    def stop(self, log=print) -> list[str]:
        """End the recording and make the MP4; returns the files made."""
        if not self.running:
            return []
        log("[ScreenRecord] Stopping...")
        self._stopping.set()
        self._watcher.join()
        self._end_part()
        self._log_file.close()
        self._log_file = None
        log("[ScreenRecord] Stopped. Finalizing MP4...")
        try:
            return finalize_parts(self._parts, self._output_path, log)
        finally:
            self._active = False
