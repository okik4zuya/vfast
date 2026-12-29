"""The queue of vfast Downloader: one row per video, for 1 or 20 links. No window here.

A pasted link is read at once (title, length); nothing is downloaded before start(). At most `parallel` rows are
downloaded at a time; one more worker keeps new links from waiting for a long download. on_change(row) is called from worker threads: a window must hand it over to its own thread."""
import dataclasses
import itertools
import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field

from core import dl_engine as engine
from core.dl_store import Store

READING, WAITING, DOWNLOADING, DONE, FAILED, STOPPED, SKIPPED, CHOOSE, SEEN = (
    "reading", "waiting", "downloading", "done", "failed", "stopped", "skipped", "choose", "seen")
# seen: fetched before; waits for "Download again"
INFO_GOOD_FOR = 3600                                        # seconds; YouTube's links in it run out after some hours


@dataclass(eq=False)
class Row:
    id: int
    url: str
    quality: str | None = None                              # None: the one chosen for all
    state: str = READING
    info: engine.Info | None = None
    progress: engine.Progress = field(default_factory=engine.Progress)
    failure: engine.Failure | None = None
    path: str | None = None
    format: dict = field(default_factory=dict)              # width, height of what was fetched
    parts: set = field(default_factory=set, repr=False)     # unfinished files, deleted when the row is removed
    folder: str = ""
    read_at: float = 0
    wanted: bool = False                                    # start() was pressed for it
    whole_list: bool = False                                # a video link inside a playlist: the list was asked for
    again: bool = False                                     # fetched before, and wanted once more
    seen: dict | None = None                                # its entry in the history
    suffix: str = ""                                        # keeps the older file of the same video
    run: engine.Run | None = field(default=None, repr=False)

    @property
    def title(self) -> str:
        return self.info.title if self.info and self.info.title else self.url

    def choice(self, for_all: str) -> engine.Choice | None:
        """What will be fetched, as far as it is known."""
        return self.info.choose(self.quality or for_all) if self.info else None

    @property
    def in_a_list(self) -> bool:
        """A link to one video that also names a playlist (not an endless "mix")."""
        return not self.whole_list and re.search(r"[?&]v=", self.url) is not None and \
            re.search(r"[?&]list=(?!RD)", self.url) is not None


class Queue:
    def __init__(self, folder: str, quality: str = "1080", parallel: int = 2, pause: float = 3, on_change=lambda row: None,
                 store: Store | None = None):
        self.store = store
        self.folder, self.quality, self.on_change = folder, quality, on_change
        self.rows: list[Row] = []
        self._parallel = parallel
        self._pause = pause                                 # seconds between two downloads, kinder to the site
        self._next_start = 0.0
        self._ids = itertools.count(1)
        self._lock = threading.Condition()
        self._closing = False
        self._temp = tempfile.mkdtemp(prefix="vfast-dl-")
        self._restore()
        self._workers = [threading.Thread(target=self._work, daemon=True) for _ in range(parallel + 1)]
        for worker in self._workers:
            worker.start()

    # ---- what the window calls

    def add(self, text: str, quality: str | None = None) -> list[Row]:
        """Rows for every new link in the text; a link that is already in the queue is left out."""
        with self._lock:
            known = {row.url for row in self.rows}
            new = [Row(next(self._ids), url, quality) for url in engine.links_in(text) if url not in known]
            self.rows += new
            self._lock.notify_all()
        self._save()
        self._tell(*new)
        return new

    def choose(self, row: Row, ids: list[str]) -> list[Row]:
        """The ticked videos of a playlist take the place of its row."""
        with self._lock:
            if row not in self.rows or row.state != CHOOSE:
                return []
            known = {other.url for other in self.rows}
            new = [Row(next(self._ids), entry.url, row.quality, self._after_reading(entry), entry)
                   for entry in row.info.entries if entry.id in ids and entry.url not in known]
            for one in new:
                one.seen = self.store.seen(one.info.key) if one.state == SEEN else None
            at = self.rows.index(row)
            self.rows[at:at + 1] = new
            self._lock.notify_all()
        self._save()
        self._tell(*new)
        return new

    def read_list(self, row: Row) -> None:
        """The whole playlist instead of the one video its link points to."""
        with self._lock:
            if row not in self.rows or row.state not in (WAITING, SEEN) or row.run:
                return
            row.whole_list, row.wanted, row.info, row.state = True, False, None, READING
            self._lock.notify_all()
        self._tell(row)

    def again(self, row: Row) -> None:
        """Fetch a video of the history once more; an older file that is still there is kept."""
        with self._lock:
            if row not in self.rows or row.state != SEEN:
                return
            old = (self.store.seen(row.info.key) or {}).get("path") or ""
            if os.path.isfile(old):
                stem, n = re.sub(r" \(\d+\)$", "", os.path.splitext(old)[0]), 2
                while any(os.path.isfile(f"{stem} ({n}){end}") for end in (".mp4", ".m4a")):
                    n += 1
                row.suffix = f" ({n})"
            row.again, row.state = True, WAITING
        self._want([row])

    def start(self) -> None:
        """Download everything that waits; rows still being read follow by themselves."""
        self._want([row for row in self.rows if row.state in (READING, WAITING, STOPPED)])

    def retry(self, row: Row) -> None:
        self._want([row])

    def stop(self, row: Row | None = None) -> None:
        """Stop one row, or all. What was fetched so far stays, and a new start goes on from there."""
        with self._lock:
            hit = [r for r in ([row] if row else self.rows) if r.wanted or r.state == DOWNLOADING]
            runs = []
            for r in hit:
                r.wanted = False
                if r.state == DOWNLOADING and r.run:
                    runs.append(r.run)
        for run in runs:
            run.stop()
        self._tell(*hit)

    def remove(self, row: Row) -> None:
        with self._lock:
            if row not in self.rows:
                return
            self.rows.remove(row)
            row.wanted, run = False, row.run
        self._save()
        if run:
            run.stop()                                      # the worker cleans up when yt-dlp has ended
        else:
            self._clean(row)

    def close(self) -> None:
        with self._lock:
            self._closing = True
            runs = [row.run for row in self.rows if row.run]
            self._lock.notify_all()
        for run in runs:
            run.stop()
        for worker in self._workers:
            worker.join(10)
        self._save()
        if self.store:
            self.store.close()
        shutil.rmtree(self._temp, ignore_errors=True)

    def counts(self) -> tuple[int, int]:
        """(done, all that can be downloaded)"""
        with self._lock:
            return sum(r.state == DONE for r in self.rows), sum(r.state not in (SKIPPED, CHOOSE, SEEN) for r in self.rows)

    def to_fetch(self) -> tuple[int, int]:
        """(bytes still to come, rows whose size is not known), of the rows that are not finished."""
        with self._lock:
            rows = [r for r in self.rows if r.state in (WAITING, STOPPED, DOWNLOADING)]
        total = unknown = 0
        for row in rows:
            choice = row.choice(self.quality)
            size = choice.size if choice else None
            if row.state == DOWNLOADING and row.progress.total:     # it keeps the quality it was started with
                size = row.progress.total
            if size:
                total += round(size * (1 - (row.progress.fraction or 0)))
            else:
                unknown += 1
        return total, unknown

    # ---- kept between two starts

    def _save(self) -> None:
        if not self.store:
            return
        with self._lock:
            rows = [self._to_dict(row) for row in self.rows if row.state != DONE]
        self.store.save_queue(rows)

    @staticmethod
    def _to_dict(row: Row) -> dict:
        state, info = row.state, row.info
        if state in (CHOOSE, SKIPPED):                      # read anew: the list or the live video may have changed
            state, info = READING, None
        elif state == DOWNLOADING:
            state = STOPPED
        return {"url": row.url, "quality": row.quality, "state": state, "whole_list": row.whole_list, "again": row.again,
                "suffix": row.suffix, "fraction": row.progress.fraction, "parts": sorted(row.parts),
                "info": dataclasses.asdict(dataclasses.replace(info, raw="", entries=[])) if info else None,
                "failure": dataclasses.asdict(row.failure) if row.failure else None}

    def _restore(self) -> None:
        for kept in self.store.load_queue() if self.store else []:
            try:
                row = Row(next(self._ids), kept["url"], kept["quality"], kept["state"], whole_list=kept["whole_list"],
                          again=kept["again"], suffix=kept["suffix"], parts=set(kept["parts"]))
                row.progress.fraction = kept["fraction"]
                if kept["info"]:
                    row.info = engine.Info(**kept["info"])
                    row.info.choices = [engine.Choice(**c) for c in row.info.choices]
                    row.seen = self.store.seen(row.info.key)
                if kept["failure"]:
                    row.failure = engine.Failure(**kept["failure"])
                if row.state not in (READING, FAILED) and not (row.state in (WAITING, STOPPED, SEEN) and row.info):
                    row.state = READING
            except (KeyError, TypeError):                   # written by another version
                row = Row(next(self._ids), kept["url"])
            self.rows.append(row)

    # ---- inside

    def _want(self, rows: list[Row]) -> None:
        with self._lock:
            hit = [r for r in rows if r in self.rows and r.state in (READING, WAITING, STOPPED, FAILED)]
            for row in hit:
                if row.state in (STOPPED, FAILED):
                    row.state = WAITING if row.info else READING
                row.wanted, row.failure = True, None
            self._lock.notify_all()
        self._tell(*hit)

    def _tell(self, *rows: Row) -> None:
        for row in rows:
            self.on_change(row)

    def _after_reading(self, info: engine.Info, again: bool = False) -> str:
        if info.is_playlist:
            return CHOOSE
        if info.live:
            return SKIPPED
        return SEEN if self.store and not again and self.store.seen(info.key) else WAITING

    def _take(self) -> Row | None:
        """The next job. Reading goes first: it is short, and the user is looking at it."""
        with self._lock:
            while not self._closing:
                idle = [row for row in self.rows if row.run is None]
                row = next((r for r in idle if r.state == READING), None)
                wait = None
                if row is None and sum(r.state == DOWNLOADING for r in self.rows) < self._parallel:
                    row = next((r for r in idle if r.state == WAITING and r.wanted), None)
                    wait = self._next_start - time.monotonic() if row else None
                    if row and wait <= 0:
                        row.state, row.progress, row.folder = DOWNLOADING, engine.Progress(fraction=row.progress.fraction), self.folder
                        self._next_start = time.monotonic() + self._pause
                    elif row:
                        row = None
                if row:
                    row.run = engine.Run()
                    return row
                self._lock.wait(wait)
        return None

    def _work(self) -> None:
        while row := self._take():
            self._tell(row)
            try:
                (self._read if row.state == READING else self._download)(row)
            except engine.Stopped:
                self._end(row, STOPPED if row.state == DOWNLOADING else row.state)
            except engine.EngineError as error:
                self._end(row, FAILED, error.failure)
            except Exception as error:                      # one bad row must not end the worker
                self._end(row, FAILED, engine.Failure("unknown", "The download failed.", False, repr(error)))

    def _end(self, row: Row, state: str, failure: engine.Failure | None = None) -> None:
        with self._lock:
            row.state, row.failure, row.run = state, failure, None
            if state == SEEN:
                row.seen = self.store.seen(row.info.key)
            if state not in (WAITING, READING):
                row.wanted = False
            self._lock.notify_all()
            removed = row not in self.rows
        if removed:
            self._clean(row)
        self._save()
        self._tell(row)

    @staticmethod
    def _clean(row: Row) -> None:
        """Only .part files this row was writing itself; never a finished file."""
        if row.state == DONE:
            return
        for part in row.parts:
            if part.endswith(".part"):
                try:
                    os.remove(part)
                except OSError:
                    pass

    def _read(self, row: Row) -> None:
        self._load(row)
        self._end(row, self._after_reading(row.info, row.again))

    def _load(self, row: Row) -> None:
        info = engine.read_info(row.url, row.whole_list, run=row.run)
        if info.raw:
            with open(self._info_file(row), "w", encoding="utf-8") as out:
                out.write(info.raw)
            info.raw = ""                                   # up to a megabyte per video
        row.info, row.read_at = info, time.monotonic()

    def _info_file(self, row: Row) -> str:
        return os.path.join(self._temp, f"{row.id}.json")

    def _download(self, row: Row) -> None:
        def report(progress):
            row.progress = progress
            if progress.part:
                row.parts.add(progress.part)
            self.on_change(row)

        fresh = row.read_at and time.monotonic() - row.read_at < INFO_GOOD_FOR and os.path.isfile(self._info_file(row))
        if not fresh:                                       # from a playlist or an earlier start: now its qualities are read
            self._load(row)
            if row.info.live or row.info.is_playlist:
                return self._end(row, self._after_reading(row.info))
        quality = row.quality or self.quality
        choice = row.info.choose(quality)
        result = engine.download(row.url, row.folder, quality, report, row.run,
                                 self._info_file(row) if os.path.isfile(self._info_file(row)) else None,
                                 choice.ids if choice else "", row.suffix)
        if self.store:
            self.store.fetched(row.info.key, result.path)
        row.path, row.format = result.path, result.format
        self._end(row, DONE)
