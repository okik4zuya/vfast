"""Runs yt-dlp for vfast Downloader: reads what a link is, downloads one video, reports progress, stops it completely, and turns
yt-dlp's errors into short reasons. No window and no queue here (core/dl_queue.py)."""
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass, field

from core import dl_tools
from core.paths import ffmpeg_path

_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_SUSPENDED = 0x00000004

# ---- quality

QUALITIES = {"1080": "Up to 1080p, easy to edit", "720": "Up to 720p", "best": "Best, up to 4K", "audio": "Audio only"}
_VIDEO = "bv+ba[audio_channels<=?2]/bv*+ba/b"              # without the filter yt-dlp takes 5.1 sound where there is some


def format_args(quality: str, ids: str = "") -> list[str]:
    """ids: the exact formats (Choice.ids), taken when the video has them; the rest is for a video that was not read. `res` is the shorter side, so a 1080x1920 Short counts as 1080p. `lang` first: never a dubbed track because of its codec."""
    first = ids + "/" if ids else ""
    if quality == "audio":
        return ["-f", first + "ba[audio_channels<=?2]/ba/b", "-S", "lang,acodec:aac", "-x", "--audio-format", "m4a"]
    top = ceiling(quality)
    sort = f"lang,res:{top},fps,hdr:SDR,acodec:aac" if top > 1080 else f"lang,vcodec:h264,res:{top},fps,acodec:aac"
    return ["-f", first + _VIDEO, "-S", sort, "--merge-output-format", "mp4", "--remux-video", "mp4"]


def ceiling(quality: str) -> int:
    if quality == "best":
        return 2160
    if not quality.isdigit():
        raise ValueError(f"unknown quality: {quality}")
    return int(quality)


@dataclass
class Choice:
    """One quality a video really has. tier: 2160, 1080 ... as people call it; 0 = sound only."""
    tier: int
    ids: str                                                # yt-dlp's format ids, "299+140"
    size: int | None = None                                 # bytes, picture and sound
    easy: bool = False                                      # H.264: light to edit


TIERS = (4320, 2160, 1440, 1080, 720, 480, 360, 240, 144)


def tier_of(width: int | None, height: int | None) -> int:
    """1920x804 (a wide film) and 1080x1920 (a Short) are both called 1080p."""
    if not height:
        return 0
    long, short = max(width or 0, height), min(width or height, height)
    return next((t for t in TIERS if short >= t * 0.95 or long >= t * 16 / 9 * 0.97 and short >= t * 0.5), short)


def _size(f: dict, duration: float | None) -> int | None:
    size = f.get("filesize") or f.get("filesize_approx") or (f.get("tbr") or 0) * 125 * (duration or 0)
    return int(size) or None


def choices_in(data: dict) -> list[Choice]:
    """What the video offers, best first, the sound alone last. The same taste as format_args."""
    seconds = data.get("duration")
    usable = [f for f in data.get("formats") or [] if f.get("format_id") and not f.get("has_drm")]

    def has(f, kind):
        return f.get(kind) not in (None, "none")
    sounds = [f for f in usable if has(f, "acodec") and f.get("vcodec") == "none" and (f.get("audio_channels") or 2) <= 2]
    sound = max(sounds, default=None, key=lambda f: (
        f.get("language_preference") or -1, "-drc" not in f["format_id"], f["acodec"].startswith("mp4a"), bool(f.get("filesize")),
        f.get("abr") or f.get("tbr") or 0))
    pictures = [f for f in usable if has(f, "vcodec") and f.get("height")]
    alone = [f for f in pictures if f.get("acodec") == "none"]
    paired = bool(alone and sound)

    def taste(f):
        codec, tier = f["vcodec"], tier_of(f.get("width"), f.get("height"))
        order = ("avc", "h264") if tier <= 1080 else ("av01",)
        plain = f.get("dynamic_range") in (None, "SDR")
        return (f.get("language_preference") or -1, plain, codec.startswith(order), f.get("fps") or 0, bool(f.get("filesize")),
                codec.startswith("av01"), f.get("tbr") or 0)
    best: dict[int, dict] = {}
    for f in alone if paired else [f for f in pictures if has(f, "acodec")]:
        tier = tier_of(f.get("width"), f.get("height"))
        if tier not in best or taste(f) > taste(best[tier]):
            best[tier] = f
    found = []
    for tier in sorted(best, reverse=True):
        f = best[tier]
        parts = [f, sound] if paired else [f]
        sizes = [_size(p, seconds) for p in parts]
        found.append(Choice(tier, "+".join(p["format_id"] for p in parts), sum(sizes) if all(sizes) else None,
                            f["vcodec"].startswith(("avc", "h264"))))
    return found + ([Choice(0, sound["format_id"], _size(sound, seconds))] if sound else [])


# ---- links

def links_in(text: str) -> list[str]:
    """Every http(s) link in pasted text, in order, each once."""
    found = (link.rstrip(".,;)>]\"'") for link in re.findall(r"https?://[^\s<>\"]+", text))
    return list(dict.fromkeys(found))


# ---- errors

# (key, pattern, reason, a newer yt-dlp may help)
_REASONS = [
    ("no_space", r"No space left|Errno 28", "The disk is full.", False),
    ("live", r"live event will begin|Premieres in|is live|live stream recording is not available", "Live or not started yet.", False),
    ("age", r"confirm your age|age.restricted", "Age-restricted: needs a login.", False),
    ("login", r"not a bot|Sign in to|login required|requires? (?:a )?login|--cookies", "The site asks for a login.", False),
    ("limit", r"HTTP Error 429|Too Many Requests|rate.limited|try again later", "Too many downloads for now; try again later.", False),
    ("private", r"Private video|video is private", "Private video.", False),
    ("members", r"members.only|join this channel", "For channel members only.", False),
    ("region", r"not (?:made this video )?available in your country|geo.?restrict", "Not available in your country.", False),
    ("outdated", r"needs to be reloaded|Requested format is not available|Unable to extract|nsig|HTTP Error 403|"
                 r"please report this issue|challenge solving failed", "yt-dlp could not read the site; an update may help.", True),
    ("gone", r"Video (?:is )?unavailable|has been removed|no longer available|HTTP Error 404", "The video is not available.", False),
    ("network", r"getaddrinfo|timed out|Connection|Unable to download (?:webpage|API page)|SSL|IncompleteRead",
     "No connection to the site.", False),
    ("link", r"Unsupported URL|is not a valid URL", "This link is not supported.", False),
    ("write", r"Permission denied|unable to open for writing|Errno 13", "Cannot write to this folder.", False),
    ("ffmpeg", r"ffmpeg not found|ffprobe and ffmpeg not found|Postprocessing|Conversion failed", "Joining picture and sound failed.", False),
]


@dataclass
class Failure:
    key: str
    reason: str
    update_may_help: bool = False
    detail: str = ""


def explain(stderr: str) -> Failure:
    errors = [line for line in stderr.splitlines() if line.startswith("ERROR")]
    detail = (errors or stderr.strip().splitlines() or [""])[-1].strip()
    for key, pattern, reason, update in _REASONS:
        if re.search(pattern, detail, re.IGNORECASE):
            return Failure(key, reason, update, detail)
    return Failure("unknown", "The download failed.", True, detail)


class EngineError(Exception):
    def __init__(self, failure: Failure):
        super().__init__(failure.reason)
        self.failure = failure


class Stopped(Exception):
    pass


# ---- a process that can be ended with all its children

class _Job:
    """A Windows job object: closing it, or this app dying, ends yt-dlp, Deno and ffmpeg together.
    Ending only yt-dlp leaves its children running (seen with a JS runtime that went on for a minute)."""

    def __init__(self):
        self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k.CreateJobObjectW.restype = ctypes.c_void_p
        self._h = ctypes.c_void_p(self._k.CreateJobObjectW(None, None))
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; only LimitFlags (offset 16 on 32 and 64 bit) is set
        info = (ctypes.c_byte * (144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112))()
        ctypes.c_uint32.from_buffer(info, 16).value = 0x2000             # KILL_ON_JOB_CLOSE
        if not self._h or not self._k.SetInformationJobObject(self._h, 9, info, len(info)):
            raise ctypes.WinError(ctypes.get_last_error())

    def add(self, handle: int) -> None:
        if not self._k.AssignProcessToJobObject(self._h, ctypes.c_void_p(handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        if self._h:
            self._k.TerminateJobObject(self._h, 1)
            self._k.CloseHandle(self._h)
            self._h = None


class Run:
    """One yt-dlp call. stop() may be called from any thread, also before the process exists."""

    def __init__(self):
        self._lock = threading.Lock()
        self._job = None
        self.stopped = False

    def stop(self) -> None:
        with self._lock:
            self.stopped = True
            if self._job:
                self._job.close()

    def lines(self, command: list[str], on_line) -> tuple[int, str]:
        """Run to the end; on_line gets each line of stdout. Returns (exit code, stderr). Raises Stopped."""
        with self._lock:
            if self.stopped:
                raise Stopped
            job = _Job()
            try:
                # started frozen, so that no child can be born before the process is in the job
                proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        creationflags=_NOWIN | _SUSPENDED)
            except OSError:
                job.close()
                raise
            try:
                job.add(int(proc._handle))
                ctypes.WinDLL("ntdll").NtResumeProcess(ctypes.c_void_p(int(proc._handle)))
            except OSError:
                proc.kill()
                job.close()
                raise
            self._job = job
        errors: list[bytes] = []
        reader = threading.Thread(target=lambda: errors.extend(proc.stderr), daemon=True)
        reader.start()
        try:
            for raw in proc.stdout:
                on_line(raw.decode("utf-8", "replace").rstrip("\r\n"))
            code = proc.wait()
        finally:
            with self._lock:
                job.close()
                self._job = None
            proc.wait()
            reader.join(5)
            proc.stdout.close()
            proc.stderr.close()
        if self.stopped:
            raise Stopped
        return code, b"".join(errors).decode("utf-8", "replace")


# ---- yt-dlp

def _base() -> list[str]:
    exe = dl_tools.ytdlp_path()
    if not exe:
        raise EngineError(Failure("no_ytdlp", "yt-dlp is missing.", True))
    command = [exe, "--ignore-config", "--no-colors", "--encoding", "utf-8", "--ffmpeg-location", ffmpeg_path()]
    deno = dl_tools.deno_path()
    return command + (["--js-runtimes", f"deno:{deno}"] if deno else [])


@dataclass
class Info:
    url: str
    id: str = ""
    title: str = ""
    channel: str = ""
    duration: float | None = None
    thumbnail: str = ""
    key: str = ""                                           # site and id, for the history
    choices: list = field(default_factory=list)             # Choice, best first
    live: str = ""                                          # "is_live", "is_upcoming" ... "" = an ordinary video
    entries: list = field(default_factory=list)             # a playlist: one Info per video
    is_playlist: bool = False
    raw: str = ""                                           # yt-dlp's own JSON, so the download need not ask the site again

    def offered(self) -> list[Choice]:
        """For the menu of a row: nothing below 480p, unless there is nothing better."""
        pictures = [c for c in self.choices if c.tier]
        return [c for c in pictures if c.tier >= 480 or c is pictures[0]] + [c for c in self.choices if not c.tier]

    def choose(self, quality: str) -> Choice | None:
        """The highest up to this quality, else the lowest there is. None: not known (not read, or the site does not say)."""
        if quality == "audio":
            return next((c for c in self.choices if not c.tier), None)
        pictures = [c for c in self.choices if c.tier]
        return next((c for c in pictures if c.tier <= ceiling(quality)), pictures[-1] if pictures else None)


def _thumbnail(data: dict) -> str:
    if data.get("thumbnail"):
        return data["thumbnail"]
    known = [t for t in data.get("thumbnails") or [] if t.get("url")]
    return known[-1]["url"] if known else ""


def to_info(data: dict, url: str = "") -> Info:
    live = data.get("live_status") or ""
    info = Info(url=url or data.get("webpage_url") or data.get("url") or "", id=str(data.get("id") or ""),
                title=data.get("title") or "", channel=data.get("channel") or data.get("uploader") or "",
                duration=data.get("duration"), thumbnail=_thumbnail(data),
                live=live if live in ("is_live", "is_upcoming", "post_live") else "",
                key=f"{data.get('extractor_key') or data.get('ie_key') or ''} {data.get('id') or ''}".strip(), choices=choices_in(data))
    if data.get("_type") in ("playlist", "multi_video"):
        info.is_playlist = True
        info.entries = [to_info(entry) for entry in data.get("entries") or [] if entry]
    return info


def read_info(url: str, playlist: bool = False, run: Run | None = None) -> Info:
    """What this link is. playlist: for a video link inside a playlist, take the list instead of the video."""
    out: list[str] = []
    code, errors = (run or Run()).lines(
        _base() + ["-J", "--flat-playlist", "--yes-playlist" if playlist else "--no-playlist", "--", url], out.append)
    try:
        data = json.loads(out[-1]) if out else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise EngineError(explain(errors))
    info = to_info(data, url)
    if not info.is_playlist:
        info.raw = out[-1]
    return info


@dataclass
class Progress:
    stage: str = "starting"                                 # starting, downloading, finishing
    fraction: float | None = None                           # over picture and sound together
    speed: float | None = None                              # bytes per second
    eta: float | None = None
    total: float | None = None
    part: str = ""                                          # the unfinished file being written


_TAG = "@vfast@"


def download_args(folder: str, quality: str, ids: str = "", suffix: str = "") -> list[str]:
    """Own lines only, as JSON: ASCII, so no file name is damaged on the way."""
    return [*format_args(quality, ids), "--no-playlist", "--no-simulate", "--no-quiet", "--progress", "--newline",
            "--progress-template", f"download:{_TAG}p %(progress)j",
            "--progress-template", f"postprocess:{_TAG}f %(progress.status)j",
            "--print", f"before_dl:{_TAG}i %(.{{filesize_approx,format_id,width,height,vcodec}})j",
            "--print", f"after_move:{_TAG}d %(filepath)j",
            "-P", folder, "-o", "%(title).120B [%(id)s]" + suffix + ".%(ext)s"]


class ProgressReader:
    """Turns the tagged lines into Progress. Picture and sound arrive one after the other; finished parts are added up."""

    def __init__(self, report):
        self._report, self._total, self._before, self._part, self._last = report, None, 0, None, 0
        self.path, self.format = None, {}

    def line(self, text: str) -> None:
        if not text.startswith(_TAG):
            return
        kind, body = text[len(_TAG)], text[len(_TAG) + 2:]
        try:
            data = json.loads(body)
        except ValueError:
            return
        if kind == "d":
            self.path = data
        elif kind == "i" and isinstance(data, dict):
            self.format, self._total = data, data.get("filesize_approx")
        elif kind == "f":
            self._report(Progress("finishing", 1.0, total=self._total))
        elif kind == "p" and isinstance(data, dict):
            self._progress(data)

    def _progress(self, data: dict) -> None:
        part, done = data.get("filename"), data.get("downloaded_bytes") or 0
        if part != self._part:
            self._before += self._last
            self._part, self._last = part, 0
        self._last = max(self._last, done)
        total = max(self._total or 0, self._before + (data.get("total_bytes") or data.get("total_bytes_estimate") or 0)) or None
        fraction = min(1.0, (self._before + done) / total) if total else None
        speed = data.get("speed")
        eta = (total - self._before - done) / speed if total and speed else data.get("eta")
        self._report(Progress("downloading", fraction, speed, max(0, eta) if eta is not None else None, total,
                              data.get("tmpfilename") or ""))


@dataclass
class Result:
    path: str
    format: dict


def download(url: str, folder: str, quality: str = "1080", report=lambda p: None, run: Run | None = None,
             info_file: str | None = None, ids: str = "", suffix: str = "") -> Result:
    """Download one video and return where it is. With info_file (Info.raw in a file) the site is not asked a second time;
    should its links have run out, the video is asked for anew.
    suffix: added to the name, to keep an older file of the same video. Stopped leaves the .part files, so a new try goes on from there."""
    run = run or Run()
    os.makedirs(folder, exist_ok=True)
    sources = ([["--load-info-json", info_file]] if info_file else []) + [["--", url]]
    for source in sources:
        reader, errors = ProgressReader(report), ""
        report(Progress())
        code, errors = run.lines(_base() + download_args(folder, quality, ids, suffix) + source, reader.line)
        if code == 0 and reader.path and os.path.isfile(reader.path):
            return Result(reader.path, reader.format)
    raise EngineError(explain(errors))
