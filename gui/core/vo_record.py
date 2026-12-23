"""Voiceover, engine "recorded": record one take per cue from a microphone, find the speech in it, trim and
(optionally) clean it. No tkinter. Plan and decisions: memory `voiceover-engines.md` (R1, Q1-Q6).

    raw   <video base>.voiceover/rec/<cue id>-<take id>.rec.mka   while recording (Matroska + FLAC: playable up to
                                                                  the last written data if vfast dies)
    take  <video base>.voiceover/rec/<cue id>-<take id>.flac      trimmed to the speech (+ LEAD / TAIL), mono 48 kHz

Placement: the take file is put at the cue start, so speech begins LEAD after it - the same rule as a TTS clip.
No sync between the mic and the video is needed (dshow start latency does not matter).
The countdown is recorded too: that second of room tone is the noise profile for the "clean" preset (a short take
has no other pause in it). Takes are never deleted here; the spec helpers in core/voiceover.py say which to delete.
"""
import math
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime

from core import voice_clean
from core import voiceover as vo
from core.paths import ffmpeg_path, mpv_path

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

RAW_SUFFIX = ".rec.mka"
SAMPLE_RATE = 48000
LEVEL_WIN = 0.02          # s per level window
LEAD, TAIL = 0.05, 0.15   # s kept before the first / after the last speech window
MIN_RUN = 0.12            # s above the threshold to count as speech: key clicks (R / Stop) are shorter
MERGE_GAP = 0.40          # s: pauses shorter than this stay inside one speech run
ABOVE_NOISE_DB = 10.0     # speech threshold: at least this far above the noise floor ...
BELOW_PEAK_DB = 40.0      # ... and no lower than this under the loudest window
TOO_QUIET_DB = -35.0      # speech level under this: advise moving closer / Gain
NOISY_GAP_DB = 20.0       # speech - noise under this: advise a quieter room / closer mic


class RecordError(Exception):
    pass


class NoSpeech(RecordError):
    """The recording is readable, but nobody speaks in it."""


# ---- commands -----------------------------------------------------------------------------------------------
def dshow_input(mic: str) -> list[str]:
    """ffmpeg input args for a Windows (DirectShow) microphone, as listed by screen_record.list_microphones."""
    return ["-f", "dshow", "-audio_buffer_size", "50", "-i", f"audio={mic}"]


def record_command(input_args: list[str], raw_path: str) -> list[str]:
    return [ffmpeg_path(), "-hide_banner", "-nostats", "-y", *input_args,
            "-map", "0:a", "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "flac", raw_path]


def play_command(path: str) -> list[str]:
    """Hear one take alone (ffplay is not bundled; mpv is)."""
    return [mpv_path(), "--no-video", "--force-window=no", "--no-config", "--really-quiet",
            "--keep-open=no", path]


def raw_path(video: str, cue_id: str, take_id: str) -> str:
    return os.path.join(vo.rec_dir(video), f"{cue_id}-{take_id}{RAW_SUFFIX}")


def take_path(video: str, file: str) -> str:
    return os.path.join(vo.rec_dir(video), file)


_LEFTOVER = re.compile(r"(c\d+)-(t\d+)" + re.escape(RAW_SUFFIX) + r"$")


def leftovers(video: str) -> list[tuple[str, str, str]]:
    """(cue id, take id, raw path) of raw recordings left behind (vfast closed or crashed while recording)."""
    folder = vo.rec_dir(video)
    if not os.path.isdir(folder):
        return []
    out = []
    for name in sorted(os.listdir(folder)):
        m = _LEFTOVER.fullmatch(name)
        if m:
            out.append((m.group(1), m.group(2), os.path.join(folder, name)))
    return out


_job = None


def tied_popen(cmd: list[str], **kw) -> subprocess.Popen:
    """For TakeRecorder(popen=...): the capture ends when this program ends, also when it crashes (ffmpeg alone would go on
    listening to the microphone), and what was said is on the disk within about half a second."""
    global _job
    proc = subprocess.Popen([*cmd[:-1], "-cluster_time_limit", "400", "-flush_packets", "1", cmd[-1]], **kw)
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        if _job is None:
            _job = k.CreateJobObjectW(None, None)
            info = (ctypes.c_uint32 * (36 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28))()   # ..EXTENDED_LIMIT_INFORMATION
            info[4] = 0x2000                             # LimitFlags: kill the processes when the last handle is closed
            k.SetInformationJobObject(_job, 9, info, ctypes.sizeof(info))
        k.AssignProcessToJobObject(_job, int(proc._handle))
    return proc


# ---- recorder -----------------------------------------------------------------------------------------------
class TakeRecorder:
    """One ffmpeg capture at a time. start() returns at once (call it from a worker or the Tk thread: it only
    spawns the process); stop() sends 'q' and waits (call it from a worker). `failure()` tells when ffmpeg ended
    on its own (mic busy / unplugged / wrong name)."""

    def __init__(self, popen=subprocess.Popen, clock=time.monotonic):
        self._popen, self._clock = popen, clock
        self._proc = None
        self._log = None
        self._raw: str | None = None
        self._t0 = 0.0

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def raw(self) -> str | None:
        return self._raw

    def elapsed(self) -> float:
        return self._clock() - self._t0 if self._proc is not None else 0.0

    def start(self, input_args: list[str], raw: str, log=print) -> None:
        if self._proc is not None:
            raise RecordError("a take is already being recorded")
        os.makedirs(os.path.dirname(raw), exist_ok=True)
        self._raw = raw
        self._log = open(raw + ".log", "wb")
        try:
            self._proc = self._popen(record_command(input_args, raw), stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=self._log, creationflags=_CREATE_NO_WINDOW)
        except OSError as exc:
            self._close_log()
            self._proc = None
            raise RecordError(f"cannot start ffmpeg ({exc})") from exc
        self._t0 = self._clock()
        log(f"[Voiceover] Recording {os.path.basename(raw)}...")

    def failure(self) -> str | None:
        """ffmpeg's last words when it has stopped by itself, else None."""
        if self._proc is None or self._proc.poll() is None:
            return None
        return self._error_text() or f"ffmpeg stopped (exit {self._proc.returncode})"

    def _error_text(self) -> str:
        try:
            with open(self._raw + ".log", encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
        except OSError:
            return ""
        return " / ".join(lines[-3:])[-400:]

    def _close_log(self) -> None:
        if self._log is not None:
            self._log.close()
            self._log = None

    def stop(self, timeout: float = 10.0) -> str | None:
        """Finish the capture. Returns the raw file, or None when nothing usable was written (then
        RecordError carries ffmpeg's message)."""
        proc, raw = self._proc, self._raw
        if proc is None:
            return None
        try:
            if proc.poll() is None:
                try:
                    proc.communicate(input=b"q", timeout=timeout)
                except (subprocess.TimeoutExpired, OSError, ValueError):
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
        finally:
            if proc.stdin is not None and not proc.stdin.closed:
                try:
                    proc.stdin.close()            # ffmpeg ended by itself: communicate() never closed it
                except OSError:
                    pass
            self._close_log()
            self._proc = None
        if raw and os.path.isfile(raw) and os.path.getsize(raw) > 0:
            try:
                os.remove(raw + ".log")
            except OSError:
                pass
            return raw
        msg = self._error_text() or "no audio was written"
        raise RecordError(f"recording failed: {msg}")


# ---- finding the speech ---------------------------------------------------------------------------------------
@dataclass
class TakeLevels:
    duration: float
    onset: float | None        # first speech, seconds into the raw file
    end: float | None          # last speech
    speech_db: float | None
    noise_db: float | None

    @property
    def found(self) -> bool:
        return self.onset is not None and self.end is not None and self.end > self.onset


def _energy_mean(levels: list[float]) -> float:
    return 10 * math.log10(sum(10 ** (v / 10) for v in levels) / len(levels))


def find_speech(levels: list[float], win: float = LEVEL_WIN) -> TakeLevels:
    """Speech = windows above max(noise + ABOVE_NOISE_DB, peak - BELOW_PEAK_DB), joined over pauses shorter than
    MERGE_GAP; runs shorter than MIN_RUN (clicks) are dropped. Noise = the 10th percentile of the levels."""
    dur = len(levels) * win
    real = sorted(v for v in levels if v > -119)
    if not real:
        return TakeLevels(dur, None, None, None, None)
    noise = real[len(real) // 10]
    peak = real[-1]
    thr = max(noise + ABOVE_NOISE_DB, peak - BELOW_PEAK_DB)
    if peak < thr:
        return TakeLevels(dur, None, None, None, noise)
    runs, i, n = [], 0, len(levels)
    while i < n:
        if levels[i] >= thr:
            j = i
            while j < n and levels[j] >= thr:
                j += 1
            runs.append([i, j])
            i = j
        else:
            i += 1
    merged = []
    for a, b in runs:
        if merged and (a - merged[-1][1]) * win < MERGE_GAP:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    kept = [(a, b) for a, b in merged if (b - a) * win >= MIN_RUN]
    if not kept:
        return TakeLevels(dur, None, None, None, noise)
    loud = [levels[k] for a, b in kept for k in range(a, b) if levels[k] >= thr]
    return TakeLevels(dur, round(kept[0][0] * win, 3), round(kept[-1][1] * win, 3), _energy_mean(loud), noise)


def level_advice(t: TakeLevels) -> str:
    """One line for the panel after a take ('' = fine). Rules of thumb, not measured on this mic yet."""
    if not t.found:
        return "No speech found in this take - check the mic (Mic menu) and its Windows input level."
    if t.speech_db is not None and t.speech_db < TOO_QUIET_DB:
        return f"Too quiet (speech {t.speech_db:.0f} dB): move closer to the mic or raise Gain."
    if t.speech_db is not None and t.noise_db is not None and t.speech_db - t.noise_db < NOISY_GAP_DB:
        return (f"Noisy (speech only {t.speech_db - t.noise_db:.0f} dB above the room): a quieter room or a closer "
                "mic helps more than cleaning.")
    return ""


def analyze_take(path: str) -> TakeLevels:
    """Per-LEVEL_WIN RMS levels of the raw take (one ffmpeg pass), then find_speech."""
    levels_file = path + ".levels.txt"
    graph = (f"aresample={SAMPLE_RATE},aformat=channel_layouts=mono,"
             f"asetnsamples=n={int(SAMPLE_RATE * LEVEL_WIN)}:p=0,astats=metadata=1:reset=1,"
             f"ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file='{os.path.basename(levels_file)}'")   # by name, from its folder: a folder
    # like "it's a test" cannot be quoted in a filter
    try:
        proc = subprocess.run([ffmpeg_path(), "-hide_banner", "-nostats", "-v", "error", "-y", "-i", os.path.abspath(path),
                               "-af", graph, "-f", "null", "-"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              cwd=os.path.dirname(os.path.abspath(path)), creationflags=_CREATE_NO_WINDOW)
        if proc.returncode != 0:
            raise RecordError(proc.stderr.strip()[-400:] or "ffmpeg analysis failed")
        with open(levels_file, encoding="utf-8") as f:
            levels = voice_clean.parse_levels(f.read())
    except OSError as exc:
        raise RecordError(f"cannot analyse the take ({exc})") from exc
    finally:
        try:
            os.remove(levels_file)
        except OSError:
            pass
    return find_speech(levels)


# ---- trim + clean -----------------------------------------------------------------------------------------------
def trim_window(t: TakeLevels) -> tuple[float, float]:
    """(start, end) in the raw file that the take keeps."""
    end = min(t.duration, t.end + TAIL) if t.duration else t.end + TAIL
    return max(0.0, t.onset - LEAD), end


def finish_command(raw: str, out: str, start: float, end: float, clean: str = "off", gain_db: float = 0.0,
                   analysis: "voice_clean.VoiceAnalysis | None" = None) -> list[str]:
    """ffmpeg command: (cleaned) raw -> trimmed mono FLAC. Cleaning runs over the WHOLE raw file (the countdown's
    room tone teaches the noise profile), the trim is an output option."""
    cmd = [ffmpeg_path(), "-hide_banner", "-nostats", "-v", "error", "-y", "-i", raw]
    if clean in ("natural", "clean") and analysis is not None:
        if clean == "clean" and analysis.quiet:
            q0, q1 = analysis.quiet
            cmd += ["-ss", f"{q0:.2f}", "-t", f"{q1 - q0:.2f}", "-i", raw]
        cmd += ["-filter_complex", voice_clean.build_graph(clean, gain_db, analysis), "-map", "[out]"]
    else:
        chain = [f"aresample={SAMPLE_RATE}"]
        if gain_db:
            chain += [f"volume={gain_db:g}dB", "alimiter=limit=0.95"]
        cmd += ["-af", ",".join(chain), "-map", "0:a"]
    cmd += ["-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-ac", "1", "-ar", str(SAMPLE_RATE),
            "-c:a", "flac", "-f", "flac", out]
    return cmd


def make_take(raw: str, video: str, cue_id: str, take_id: str, text: str, recording: dict | None = None,
              log=print, probe=vo.audio_duration) -> tuple[dict, TakeLevels]:
    """Raw recording -> finished take file + the take dict for the spec (not yet added to it). The raw file is
    removed only after the take was written; on any error it stays (a leftover the panel can offer again)."""
    rec = recording or vo.DEFAULT_RECORDING
    levels = analyze_take(raw)
    if not levels.found:
        raise NoSpeech(level_advice(levels))
    start, end = trim_window(levels)
    clean, gain = rec.get("clean", "off"), float(rec.get("gain_db", 0.0) or 0.0)
    analysis = None
    if clean in ("natural", "clean"):
        try:
            analysis = voice_clean.analyze(raw, log, max_seconds=None)
        except Exception as exc:  # noqa: BLE001 - cleaning is optional: fall back to the raw voice
            log(f"[Voiceover] Clean skipped (analysis failed: {exc}).")
        if analysis is not None and not analysis.speech_recognised:
            log("[Voiceover] Clean skipped: RNNoise does not hear speech in this take.")
            analysis = None
    name = vo.take_file_name(cue_id, take_id)
    out = take_path(video, name)
    part = out + ".part"
    proc = subprocess.run(finish_command(raw, part, start, end, clean if analysis else "off", gain, analysis),
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=_CREATE_NO_WINDOW)
    if proc.returncode != 0 or not os.path.isfile(part):
        try:
            os.remove(part)
        except OSError:
            pass
        raise RecordError(f"cannot write the take: {proc.stderr.strip()[-300:]}")
    os.replace(part, out)
    try:
        os.remove(raw)
    except OSError:
        pass
    dur = probe(out) or (end - start)
    take = {"id": take_id, "file": name, "duration": dur, "onset": round(levels.onset - start, 3),
            "speech_end": round(min(dur, levels.end - start), 3), "text_hash": vo.text_hash(text),
            "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    log(f"[Voiceover] Take {take_id} for cue {cue_id}: {take['speech_end']:.1f} s of speech"
        f"{', cleaned (' + clean + ')' if analysis else ''}.")
    return take, levels
