"""The edit that is open: spec + undo + selection + what follows from them (time map, warnings). No tkinter.

Every change goes through `change()`: it is saved (SpecSession, ~0.5 s later), becomes an undo step and `on_change` is
called; the window redraws from the model, never the other way round. Blocks are addressed as (track, id)."""
import copy
import os
import tempfile

from core import editspec as es
from core import voiceover as vo
from core.edit_render import Source
from core.sidecar import fingerprint
from core.timemap import TimeMap
from editor.undo import History

TRACKS = ("remove", "fast", "overlay", "voice")
NEW_LENGTH = 5.0          # s of a new block
MIN_SIZE = 16             # px: blur and image are never smaller
DEFAULTS = {"text": {"text": "Text", "size": 48, "color": "white", "bg": "black@0.6"}, "blur": {"strength": 20}, "image": {}}


def can_write(folder: str) -> bool:
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


class EditModel:
    def __init__(self, schedule, cancel, on_change=lambda: None, on_select=lambda: None):
        self.session = es.EditSession(schedule, cancel)
        self.on_change, self.on_select = on_change, on_select
        self.history = History()
        self.source: Source | None = None
        self.selected: tuple[str, str] | None = None
        self.writable = True
        self.tmap = TimeMap([], 30, 0.0)
        self.warnings: list[es.Warn] = []
        self.home = ""

    # ---- opening ----------------------------------------------------------------------------------------
    @property
    def video(self) -> str | None:
        return self.session.video

    @property
    def spec(self) -> dict:
        return self.session.spec

    @property
    def total(self) -> float:
        return self.source.duration if self.source else 0.0

    def open(self, src: Source) -> None:
        self.session.switch_video(None)          # also when it is the same file: read it from the disk again
        self.session.switch_video(src.path)
        self.source, self.home, self.selected = src, es.voice_home(src.path), None
        self.writable = can_write(os.path.dirname(os.path.abspath(src.path)))
        fp = fingerprint(src.path, src.duration, src.width, src.height)
        if fp:
            self.session.apply_probe(self.session.generation, fp)
        self.history.reset(self._state())
        self._derive()
        self.on_select()
        self.on_change()

    def close(self) -> None:
        self.session.switch_video(None)
        self.source, self.selected = None, None

    def _state(self) -> dict:
        return {k: self.spec[k] for k in es.EDITABLE}

    def _derive(self) -> None:
        self.tmap = es.time_map(self.spec, self.source.fps, self.total) if self.source else TimeMap([], 30, 0.0)
        self.warnings = es.warnings_of(self.spec, self.tmap, self.home, self.session.current) if self.source else []
        if self.selected and self.row(*self.selected) is None:
            self.selected = None
            self.on_select()

    # ---- changing ---------------------------------------------------------------------------------------
    def change(self, tag: str = "", **changes) -> None:
        """`tag`: changes with the same tag right after each other are one undo step (typing in one field)."""
        if self.source is None:
            return
        self.session.update(**changes)
        self.history.push(self._state(), tag)
        self._derive()
        self.on_change()

    def _travel(self, state: dict | None) -> bool:
        if state is None:
            return False
        self.session.update(**state)
        self._derive()
        self.on_change()
        return True

    def undo(self) -> bool:
        return self._travel(self.history.undo())

    def redo(self) -> bool:
        return self._travel(self.history.redo())

    def accept_source(self) -> None:
        self.session.accept_source()
        self._derive()
        self.on_change()

    def refresh(self) -> None:
        """Files changed on disk (a take, an image): warnings and lengths may be other ones."""
        self._derive()
        self.on_change()

    # ---- blocks -------------------------------------------------------------------------------------------
    def rows(self, track: str) -> list[dict]:
        return self.spec["voice"]["cues"] if track == "voice" else self.spec[track]

    def row(self, track: str, row_id: str) -> dict | None:
        return next((r for r in self.rows(track) if r["id"] == row_id), None)

    def name(self, track: str, row_id: str) -> str:
        return es.block_name(self.spec, track, row_id)

    def select(self, track: str | None, row_id: str = "") -> None:
        new = (track, row_id) if track and self.row(track, row_id) else None
        if new != self.selected:
            self.selected = new
            self.on_select()

    @property
    def current(self) -> dict | None:
        return self.row(*self.selected) if self.selected else None

    def _put(self, track: str, rows: list[dict], tag: str = "") -> None:
        if track == "voice":
            self.change(tag, voice=dict(self.spec["voice"], cues=rows))
        else:
            self.change(tag, **{track: rows})

    def update_row(self, track: str, row_id: str, tag: str = "", **fields) -> None:
        """A field set to None is taken out."""
        rows = []
        for r in self.rows(track):
            r = copy.deepcopy(r)
            if r["id"] == row_id:
                r.update(fields)
                r = {k: v for k, v in r.items() if v is not None or k == "clip"}
            rows.append(r)
        self._put(track, rows, f"{tag}:{row_id}" if tag else "")

    def set_voice(self, tag: str = "", **fields) -> None:
        self.change(tag, voice=dict(self.spec["voice"], **fields))

    def add(self, track: str, t: float, kind: str = "blur", **fields) -> str | None:
        """A new block at source time t, selected. None = no room there."""
        t = min(max(t, 0.0), self.total)
        if track == "voice":
            if t >= self.total:
                return None
            try:
                cues, cid = vo.add_cue_at(self.rows("voice"), t)
            except ValueError:
                return None
            self._put("voice", cues)
        else:
            end = min(t + NEW_LENGTH, self.total)
            if end - t < es.MIN_LENGTH:
                return None
            cid = es.next_id(self.rows(track), track)
            row = {"id": cid, "start": vo.fmt_time(t), "end": vo.fmt_time(end)}
            if track == "overlay":
                row = {"id": cid, "type": kind, **self._place(kind), **DEFAULTS[kind], **row, **fields}
            self._put(track, [*self.rows(track), row])
        self.select(track, cid)
        return cid

    def _place(self, kind: str) -> dict:
        w, h = self.source.width, self.source.height
        if kind == "blur":
            return {"x": w // 3 // 2 * 2, "y": h // 3 // 2 * 2, "w": max(w // 3 // 2 * 2, MIN_SIZE), "h": max(h // 4 // 2 * 2, MIN_SIZE)}
        return {"x": w // 10, "y": h // 10}

    def delete(self, track: str, row_id: str) -> None:
        """Files stay on disk (undo brings the block back with its takes)."""
        self._put(track, [r for r in self.rows(track) if r["id"] != row_id])

    def span(self, track: str, row_id: str) -> tuple[float, float] | None:
        row = self.row(track, row_id)
        return es.span_of(row, self.total) if row else None

    def set_span(self, track: str, row_id: str, start: float, end: float | None) -> None:
        if track == "voice":
            self.update_row(track, row_id, start=vo.fmt_time(min(max(start, 0.0), self.total)))
            return
        start = min(max(start, 0.0), max(self.total - es.MIN_LENGTH, 0.0))
        end = min(max(end, start + es.MIN_LENGTH), self.total)
        self.update_row(track, row_id, start=vo.fmt_time(start), end=vo.fmt_time(end))

    def mark(self, track: str, row_id: str, is_start: bool, t: float) -> bool:
        """Start / End at the playhead. False = refused: the block would end before it starts."""
        if track == "voice":
            if is_start and t < self.total:
                self.set_span(track, row_id, t, None)
                return True
            return False
        span = self.span(track, row_id) or (0.0, self.total)
        s, e = (t, span[1]) if is_start else (span[0], t)
        if e - s < es.MIN_LENGTH:
            return False
        self.set_span(track, row_id, s, e)
        return True

    # ---- warnings --------------------------------------------------------------------------------------------
    def warnings_for(self, track: str, row_id: str) -> list[es.Warn]:
        return [w for w in self.warnings if (w.track, w.id) == (track, row_id)]

    def fix(self, w: es.Warn) -> None:
        if w.kind == "cue_removed" and w.value is not None:
            self.set_span("voice", w.id, w.value, None)
        elif w.kind in ("file_changed", "resolution_changed"):
            self.accept_source()
