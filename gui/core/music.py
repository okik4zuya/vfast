"""The Music track of an edit (plan and decisions: memory `vfast-editor-music.md`). Pure: no files are read, no ffmpeg, no tkinter.

    "music": {"files": [{"id": "s1", "path": "..", "source": {fingerprint}, "title": "..", "seconds": 212.4, "lufs": -9.8, "peak": -0.3}],
              "items": [{"id": "a1", "file": "s1", "in": 0.0, "out": 212.4, "gain": 0.0}, {"id": "a2", "gap": 3.0}],
              "mode": "main" | "back", "level": 0.0, "crossfade": 2.0, "fade_in": 0.0, "fade_out": 4.0, "repeat": false, "duck": true}

The order of the items is the order on the track; they follow one another on FINAL time from 0, whatever happens to the clips.
`lufs` / `peak` (dBFS) are null until the song was measured (core/music_render.py).

    Playlist(music, total)    where every item stands; everything is counted in samples (RATE), so nothing drifts
    pieces(playlist)          the same as a row of pieces of sound without holes, exactly as long as the video: what the preview
                              plays (`edl`) and the render joins. A change touches only the pieces it is heard in
    envelope(music, spans)    level and ducking over final time in dB, for preview and render alike. Not in the pieces
    tracklist(playlist)       "00:00 Title" lines for YouTube

A piece holds: the songs brought to the same loudness (TARGET), the gain of the items, crossfades, fade in and fade out.
"""
import bisect
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field, replace

from core.editspec import Warn
from core.segspec import _source
from core.sequence import _entry

RATE = 44100
TARGET = -14.0                # LUFS every song is brought to
MAX_BOOST = 12.0              # dB: a very quiet file is not blown up further than this
LIMIT = 0.97                  # of full scale
MODES = ("main", "back")
LEVEL = {"main": 0.0, "back": -20.0}          # dB, what choosing a mode sets
DUCK = {"main": -12.0, "back": -6.0}          # dB under a cue
DUCK_DOWN, DUCK_UP, DUCK_HOLD = 0.3, 0.8, 1.5  # s: before a cue, after it, and the gap between two cues that stays low
GAIN_MIN, GAIN_MAX = -60.0, 12.0
CROSSFADE_MAX, FADE_MAX, GAP_MAX = 20.0, 60.0, 3600.0
MIN_SONG, MIN_GAP = 0.5, 0.1  # s: the shortest part of a song / silence an edit leaves
MAX_FILES, MAX_ITEMS, MAX_PLACED = 1000, 2000, 5000
SOFT = 220                    # samples (5 ms): fade where a song is cut without a crossfade; a hard cut clicks
STEP = 441                    # samples (10 ms) from one gain to the next inside a song
PRE, POST = RATE // 2, RATE // 20             # what a limited piece hears of its neighbours, so that the limiter goes on as before
LEAST = RATE // 10            # samples: no shorter pieces, a player may stumble over them
SILENCE = 600 * RATE          # samples: longest piece of silence
PIECE_VERSION = 1
TOL = 1e-5
FILE_ID, ITEM_ID = "s", "a"


# ---- spec ----------------------------------------------------------------------------------------------------------
def default_music() -> dict:
    return {"files": [], "items": [], "mode": "main", "level": LEVEL["main"], "crossfade": 2.0, "fade_in": 0.0, "fade_out": 4.0,
            "repeat": False, "duck": True}


def new_id(rows: list[dict], prefix: str) -> str:
    used = [int(m[1]) for r in rows if (m := re.fullmatch(prefix + r"(\d+)", str(r.get("id", ""))))]
    return f"{prefix}{max(used, default=0) + 1}"


def _number(x, lo: float = -math.inf, hi: float = math.inf) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        return None
    return min(max(round(float(x), 6), lo), hi)


def clean_title(text, path: str = "") -> str:
    """One line; without a title the name of the file."""
    text = " ".join(text.split()) if isinstance(text, str) else ""
    return text[:200] or os.path.splitext(os.path.basename(path.replace("\\", "/")))[0]


def _id(raw, prefix: str, rows: list[dict]) -> str:
    return raw["id"] if re.fullmatch(prefix + r"\d+", str(raw.get("id", ""))) and raw["id"] not in {r["id"] for r in rows} else ""


def sanitize(raw) -> tuple[dict, list[str]]:
    """Anything -> a music part that can be used. No music at all is no reason for a warning."""
    out, warnings = default_music(), []
    if not isinstance(raw, dict):
        return out, [] if raw is None else ["the music is not an object, left out"]

    def rows(key):
        return raw[key] if isinstance(raw.get(key), list) else []
    for r in rows("files")[:MAX_FILES]:
        seconds = _number(r.get("seconds")) if isinstance(r, dict) else None
        if not seconds or seconds <= 0 or not isinstance(r.get("path"), str) or not r["path"] or not _id(r, FILE_ID, out["files"]):
            warnings.append("a song file left out: it has no usable name or length")
            continue
        out["files"].append({"id": r["id"], "path": r["path"], "source": _source(r), "title": clean_title(r.get("title"), r["path"]),
                             "seconds": seconds, "lufs": _number(r.get("lufs")), "peak": _number(r.get("peak"))})
    known, items = {f["id"] for f in out["files"]}, out["items"]
    for k, r in enumerate(rows("items")):
        if len(items) >= MAX_ITEMS:
            warnings.append(f"only the first {MAX_ITEMS} songs are used")
            break
        r = r if isinstance(r, dict) else {}
        a, b, gap = _number(r.get("in")), _number(r.get("out")), _number(r.get("gap"), 0.0, GAP_MAX)
        if "file" not in r and gap:
            items.append({"id": _id(r, ITEM_ID, items), "gap": gap})
        elif isinstance(r.get("file"), str) and r["file"] in known and a is not None and b is not None and 0 <= a < b - TOL:
            items.append({"id": _id(r, ITEM_ID, items), "file": r["file"], "in": a, "out": b, "gain": _number(r.get("gain"), GAIN_MIN, GAIN_MAX) or 0.0})
        else:
            warnings.append(f"song {k + 1} left out: it cannot be used")
    for r in items:
        r["id"] = r["id"] or new_id(items, ITEM_ID)
    if raw.get("mode") in MODES:
        out["mode"] = raw["mode"]
    for key, lo, hi in (("level", GAIN_MIN, GAIN_MAX), ("crossfade", 0.0, CROSSFADE_MAX), ("fade_in", 0.0, FADE_MAX), ("fade_out", 0.0, FADE_MAX)):
        x = _number(raw.get(key), lo, hi)
        if x is not None:
            out[key] = x
    for key in ("repeat", "duck"):
        if isinstance(raw.get(key), bool):
            out[key] = raw[key]
    return out, warnings


def has_songs(music: dict | None) -> bool:
    return bool(music) and any("file" in r for r in music["items"])


# ---- where everything stands --------------------------------------------------------------------------------------------
def _n(seconds: float) -> int:
    return round(seconds * RATE)


@dataclass(frozen=True)
class Part:
    """One item on the track; samples of final time. A song that is played again (repeat) has the same id in another round."""
    id: str
    file: str                    # "" = silence
    start: int
    end: int                     # its own end, also when the video is over before
    at: int                      # sample of the file at `start`
    gain: float = 0.0
    round: int = 0

    @property
    def seconds(self) -> tuple[float, float]:
        return self.start / RATE, self.end / RATE


@dataclass(frozen=True)
class Run:
    """Parts that follow on in the same file: a split alone must not be heard."""
    file: str
    start: int
    end: int
    at: int
    gains: tuple                 # ((sample of final time, dB), ..): the first one from the start on
    fade_in: int = 0             # samples of crossfade with the run before (SOFT: cut there, 0: the file begins)
    fade_out: int = 0


class Playlist:
    """`total`: length of the finished video in seconds."""

    def __init__(self, music: dict, total: float):
        self.music, self.total = music, _n(total)
        self.files = {f["id"]: f for f in music["files"]}
        self.runs: list[Run] = []
        self.parts: list[Part] = []
        self.laid: list[Part] = []      # `parts` and what lies behind the end of the video (without repeating): only shown
        self.end = 0             # sample at which the last song is over, not later than the video
        self._place()

    def _rows(self):
        """(item, file, first sample, end sample, round) as often as needed; a song never goes on behind the end of its file."""
        rows = []
        for r in self.music["items"]:
            if "file" not in r:
                rows.append((r, "", 0, _n(r["gap"])))
            elif min(r["out"], self.files[r["file"]]["seconds"]) - r["in"] > TOL:
                rows.append((r, r["file"], _n(r["in"]), max(_n(min(r["out"], self.files[r["file"]]["seconds"])), _n(r["in"]) + 1)))
        k = 0
        while rows and any(f for _, f, _, _ in rows):
            for r, f, a, b in rows:
                yield r, f, a, b, k
            k += 1
            if not self.music["repeat"]:
                return

    def _place(self):
        groups: list[list] = []                                       # runs as lists of rows; a gap is one of its own
        length, count = 0, 0
        # crossfades take away at most half of what is there, so twice the video is always enough
        for row in self._rows():
            _, f, a, b, k = row
            last = groups[-1] if groups else None
            if f and last and last[-1][1] == f and last[-1][3] == a:
                last.append(row)
            else:
                if k and length >= 2 * self.total + self.total // 10:
                    break
                groups.append([row])
            length, count = length + b - a, count + 1
            if count >= MAX_PLACED:
                break
        long = [g[-1][3] - g[0][2] if g[0][1] else g[0][3] for g in groups]
        want = _n(self.music["crossfade"])
        pos, cross, placed = 0, 0, []
        for k, g in enumerate(groups):
            f, after = g[0][1], groups[k + 1][0][1] if k + 1 < len(groups) else ""
            start, before = pos - cross, cross
            cross = min(want, long[k] // 2, long[k + 1] // 2) if f and after else 0
            cross = cross if cross > SOFT else 0
            t, gains = start, []
            for r, _, a, b, turn in g:
                n = b - a if f else b
                part = Part(r["id"], f, t, t + n, a, r.get("gain", 0.0), turn)
                placed.append(part)
                if f and (not gains or gains[-1][1] != part.gain):
                    gains.append((t, part.gain))
                t += n
            if f:
                whole = _n(self.files[f]["seconds"])
                self.runs.append(Run(f, start, t, g[0][2], tuple(gains), before or (SOFT if g[0][2] > 0 else 0),
                                     cross or (SOFT if g[-1][3] < whole else 0)))
            pos = t
        self.parts = [p for p in placed if p.start < self.total]
        self.laid = [p for p in placed if p.round == 0 or p.start < self.total]
        self.runs = [r for r in self.runs if r.start < self.total]
        self.end = min(max((r.end for r in self.runs), default=0), self.total)

    # ---- asked by the window ---------------------------------------------------------------------------------------
    def part(self, item_id: str) -> Part | None:
        """The first time it is played."""
        return next((p for p in self.parts if p.id == item_id), None)

    @property
    def over(self) -> float:
        """Seconds of songs behind the end of the video."""
        return max(max((p.end for p in self.laid if p.file and p.round == 0), default=0) - self.total, 0) / RATE

    def at(self, t: float) -> Part | None:
        """What is played at final second t; in a crossfade the later song."""
        return next((p for p in reversed(self.parts) if p.start <= t * RATE < p.end), None)

    @property
    def begin(self) -> int:
        return self.runs[0].start if self.runs else 0

    @property
    def short(self) -> float:
        """Seconds of the video without music at its end."""
        return (self.total - self.end) / RATE if self.runs else 0.0


def loudness_gain(f: dict) -> float:
    """dB that bring a file to TARGET; 0 while it is not measured, or when it is (nearly) silent."""
    if f.get("lufs") is None or f["lufs"] < -60:
        return 0.0
    return min(TARGET - f["lufs"], MAX_BOOST)


# ---- pieces ----------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Layer:
    """One song in one piece; samples counted from the start of the piece's `window`."""
    file: str
    at: int                      # first sample of the file
    first: int
    end: int
    volume: float                # dB at the start
    steps: tuple = ()            # ((sample of the LAYER, dB from there on), ..)
    fade_in: int = 0
    fade_out: int = 0
    crossed: tuple = (False, False)      # the fade is a crossfade


@dataclass(frozen=True)
class Piece:
    start: int                   # final time
    n: int
    layers: tuple = ()           # () = silence
    before: int = 0              # samples of the window before the piece, cut off again
    window: int = 0
    fades: tuple = ()            # of the whole music: (("in" | "out", sample of the window, samples), ..)
    limited: bool = False
    songs: dict = field(default_factory=dict, compare=False, hash=False)     # file id -> its row

    @property
    def name(self) -> str:
        """The file it is in. The same sound has the same name, wherever it stands."""
        if not self.layers:
            return f"silence-{self.n}.flac"
        key = [PIECE_VERSION, RATE, self.n, self.before, self.window, self.fades, self.limited,
               [[self._print(x.file), x.at, x.first, x.end, round(x.volume, 4), x.steps, x.fade_in, x.fade_out, x.crossed] for x in self.layers]]
        return hashlib.sha256(json.dumps(key).encode("utf-8")).hexdigest()[:20] + ".flac"

    def _print(self, file_id: str):
        """Which file it is: its place and what is known of it. A renamed or changed file makes new pieces."""
        f = self.songs[file_id]
        s = f["source"] or {}
        return [f["path"], s.get("size"), s.get("mtime")]


def _limited(pl: Playlist, runs: list[Run], a: int, b: int) -> bool:
    """Could it get louder than the limit between a and b? Unknown peak: it is taken for full scale."""
    here = [r for r in runs if r.start < b and r.end > a]
    power = []
    for r in here:
        f = pl.files[r.file]
        gains = [g for k, (t, g) in enumerate(r.gains) if t < b and (k + 1 == len(r.gains) or r.gains[k + 1][0] + STEP > a)]
        power.append(10 ** ((loudness_gain(f) + max(gains) + (0.0 if f["peak"] is None else f["peak"])) / 10))
    return math.sqrt(sum(power)) > LIMIT


def pieces(pl: Playlist) -> list[Piece]:
    if pl.total <= 0:
        return []
    fades = []
    if pl.runs:
        a, b = _n(pl.music["fade_in"]), _n(pl.music["fade_out"])
        out = min(b, pl.end - pl.begin)
        fades = ([("in", pl.begin, min(a, pl.end - pl.begin))] if a else []) + ([("out", pl.end - out, out)] if out else [])
    # cut where a song or a crossfade starts and ends, and where the gain changes
    cuts = {pl.end}
    for r in pl.runs:
        cuts |= {r.start, r.end, *(t for t, _ in r.gains)}
        cuts |= {r.start + r.fade_in} if r.fade_in > SOFT else set()
        cuts |= {r.end - r.fade_out} if r.fade_out > SOFT else set()
    edges = [0]
    for c in sorted(c for c in cuts if 0 < c < pl.total):
        if c - edges[-1] >= LEAST and pl.total - c >= LEAST:
            edges.append(c)
    edges.append(pl.total)
    # nothing may start before the window in which it is still going on: every fade is worked out from its own beginning
    going = [(t, t + n) for _, t, n in fades]
    for r in pl.runs:
        going += [(r.start, r.start + r.fade_in), (r.end - r.fade_out, r.end), *((t, t + STEP) for t, _ in r.gains[1:])]
    going = sorted(x for x in going if x[1] > x[0])
    starts, longest = [a for a, _ in going], max((b - a for a, b in going), default=0)
    run_starts = [r.start for r in pl.runs]

    def window_start(w: int) -> int:
        while True:
            lo, hi = bisect.bisect_left(starts, w - longest), bisect.bisect_left(starts, w)
            new = min((s for s, e in going[lo:hi] if s < w < e), default=w)
            if new == w:
                return max(w, 0)
            w = new

    out: list[Piece] = []
    for a, b in zip(edges, edges[1:]):
        near = pl.runs[max(bisect.bisect_right(run_starts, a) - 3, 0):bisect.bisect_left(run_starts, b + POST) + 1]
        if not any(r.start < b and r.end > a for r in near):
            for k in range(a, b, SILENCE):
                out.append(Piece(k, min(SILENCE, b - k)))
            continue
        limited = _limited(pl, near, a, b)
        w = window_start(a - PRE if limited else a)
        end = min(b + (POST if limited else 0), pl.total)
        layers = []
        for r in pl.runs[max(bisect.bisect_right(run_starts, w) - 3, 0):bisect.bisect_left(run_starts, end) + 1]:
            first, last = max(r.start, w), min(r.end, end)
            if last <= first:
                continue
            base = loudness_gain(pl.files[r.file])
            # a step exactly at the start of the layer is still to come: its 10 ms are heard from there on
            now = next(g for t, g in reversed(r.gains) if t < first or t == r.start)
            steps = tuple((t - first, round(base + g, 6)) for t, g in r.gains[1:] if first <= t < last)
            begins, ends = r.start >= w and r.fade_in > 0, r.end - r.fade_out < end and r.fade_out > 0
            layers.append(Layer(r.file, r.at + first - r.start, first - w, last - w, round(base + now, 6), steps,
                                r.fade_in if begins else 0, r.fade_out if ends else 0, (begins and r.fade_in > SOFT, ends and r.fade_out > SOFT)))
            if ends and r.end > end:                                 # the fade goes on behind the window: the layer needs its real end
                layers[-1] = replace(layers[-1], end=r.end - w)
        mine = tuple((kind, t - w, n) for kind, t, n in fades if t < end and t + n > w)
        out.append(Piece(a, b - a, tuple(layers), a - w, end - w, mine, limited, pl.files))
    return out


def edl(row: list[Piece], folder: str) -> str:
    """The row for mpv's `loadfile`. Every piece must be there (core/music_render.make)."""
    return "edl://" + ";".join(_entry(os.path.join(folder, p.name), 0.0, p.n / RATE) for p in row)


GAP = Piece(0, SILENCE)             # stands in the preview for pieces that are not made yet


def edl_with_gaps(row: list[Piece], folder: str, ready) -> str:
    """edl() with silence of the same length for every piece whose name is not in `ready`. "" = there is nothing to hear."""
    if not any(p.layers and p.name in ready for p in row):
        return ""
    out = []
    for p in row:
        if p.name in ready:
            out.append(_entry(os.path.join(folder, p.name), 0.0, p.n / RATE))
        else:
            out += [_entry(os.path.join(folder, GAP.name), 0.0, min(SILENCE, p.n - k) / RATE) for k in range(0, p.n, SILENCE)]
    return "edl://" + ";".join(out)


# ---- ducking ------------------------------------------------------------------------------------------------------------
def envelope(music: dict, spans) -> list[tuple[float, float]]:
    """[(final second, dB), ..]: the volume of the music, straight lines between the points, level included. `spans`: seconds in
    which a cue is heard (core.edit_render.cue_spans)."""
    level = music["level"]
    low = level + DUCK[music["mode"]]
    if not music["duck"]:
        return [(0.0, level)]
    held: list[list[float]] = []
    for a, b in sorted(spans):
        if held and a - held[-1][1] < DUCK_HOLD:
            held[-1][1] = max(held[-1][1], b)
        else:
            held.append([a, b])
    points = [(0.0, low if held and held[0][0] <= 0 else level)]
    for a, b in held:
        if a > 0:
            down = max(a - DUCK_DOWN, 0.0)
            if down > points[-1][0]:
                points.append((down, level))
            points.append((a, low))
        points += [(b, low), (b + DUCK_UP, level)]
    return points


def level_at(points: list[tuple[float, float]], t: float) -> float:
    """dB at final second t."""
    k = bisect.bisect_right(points, (t, math.inf))
    if k == 0 or k == len(points):
        return points[0 if k == 0 else -1][1]
    (t0, a), (t1, b) = points[k - 1], points[k]
    return a + (b - a) * (t - t0) / (t1 - t0)


# ---- tracklist -------------------------------------------------------------------------------------------------------------
def clock(seconds: float) -> str:
    s = int(seconds + 1e-6)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def tracklist(pl: Playlist) -> tuple[str, list[str]]:
    """(text, why YouTube would make no chapters of it). A song stands there once, at its first moment; times are rounded down."""
    rows, seen = [], set()
    for r in pl.runs:
        if r.file not in seen:
            seen.add(r.file)
            rows.append((int(r.start / RATE + 1e-6), pl.files[r.file]["title"]))
    notes = []
    if rows:
        if rows[0][0] > 0:
            notes.append("The first song does not start at 00:00.")
        if len(rows) < 3:
            notes.append("There are fewer than 3 songs.")
        times = [t for t, _ in rows] + [pl.total / RATE]
        near = [title for (_, title), a, b in zip(rows, times, times[1:]) if b - a < 10]
        if near:
            notes.append(f"Shorter than 10 seconds: {', '.join(near[:3])}{' ...' if len(near) > 3 else ''}.")
    return "\n".join(f"{clock(t)} {title}" for t, title in rows), notes


# ---- warnings -----------------------------------------------------------------------------------------------------------------
def warnings_of(music: dict, total: float, state: dict[str, str]) -> list[Warn]:
    """`state`: file id -> "missing" | "changed" (else it is fine). Warn.value = the file's id, for "Choose the file again" and "Keep
    the edit". Track "music"; the id is the first song it is about, "" = the music as a whole."""
    if not has_songs(music):
        return []
    out, used, pl = [], {}, Playlist(music, total)
    for r in music["items"]:
        if "file" in r:
            used.setdefault(r["file"], r["id"])
    for f in music["files"]:
        name = os.path.basename(f["path"].replace("\\", "/"))
        if f["id"] in used and state.get(f["id"]) == "missing":
            out.append(Warn("song_missing", "music", used[f["id"]], f"The song {name} is gone.", "Choose the file again", f["id"]))
        elif f["id"] in used and state.get(f["id"]) == "changed":
            out.append(Warn("song_changed", "music", used[f["id"]], f"The song {name} changed since this edit was saved: its times may be off.",
                            "Keep the edit", f["id"]))
    for r in music["items"]:
        if "file" in r and r["in"] >= pl.files[r["file"]]["seconds"] - TOL:
            out.append(Warn("song_past_end", "music", r["id"], f"A part of {pl.files[r['file']]['title']} lies behind the end of its file: it is not heard.",
                            "Delete it", r["file"]))
    if pl.short > 0.5:
        out.append(Warn("music_short", "music", "", f"The music ends {pl.short:.0f} s before the video.", "Repeat it", pl.short))
    return out
