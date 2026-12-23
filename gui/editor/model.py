"""The edit that is open: spec + undo + selection + what follows from them (time map, warnings). No tkinter.

Every change goes through `change()`: it is saved (SpecSession, ~0.5 s later), becomes an undo step and `on_change` is
called; the window redraws from the model, never the other way round. Blocks are addressed as (track, id)."""
import copy
import os
import uuid

from core import editspec as es
from core import vo_record as vr
from core import voiceover as vo
from core.edit_render import Source
from core.sidecar import fingerprint, sidecar_path
from core.timemap import TimeMap
from editor import geometry
from editor.undo import History

TRACKS = ("remove", "fast", "overlay", "voice")
NEW_LENGTH = 5.0          # s of a new block
DEFAULTS = {"text": {"text": "Text", "color": "white", "bg": "black@0.6"},
            "blur": {"strength": 20}, "image": {}}


def can_write(folder: str) -> bool:
    """Really tries it (os.access knows nothing about Windows permissions; tempfile retries for ages when refused)."""
    probe = os.path.join(folder, f".vfast-{uuid.uuid4().hex}.tmp")
    try:
        os.close(os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except OSError:
        return False
    try:
        os.remove(probe)
    except OSError:
        pass
    return True


class EditModel:
    def __init__(self, schedule, cancel, on_change=lambda: None, on_select=lambda: None, on_saved=lambda: None):
        def then_tell(ms, write):
            def run():
                write()
                self.on_saved()
            return schedule(ms, run)

        self.session = es.EditSession(then_tell, cancel)
        self.on_change, self.on_select, self.on_saved = on_change, on_select, on_saved
        self.notices: list[str] = []          # what went wrong while the saved edit was read
        self.history = History()
        self.source: Source | None = None
        self.selected: tuple[str, str] | None = None
        self.writable = True
        self.tmap = TimeMap([], 30, 0.0)
        self.warnings: list[es.Warn] = []
        self.home = ""
        self.rate = vo.DEFAULT_RATE           # words/s of the voice in use, learned from its recordings / clips
        self.leftovers: list[tuple[str, str, str]] = []     # (cue id, take id, raw file) of interrupted recordings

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
        saved = sidecar_path(src.path, es.EDIT)
        there = os.path.exists(saved)
        self.session.switch_video(src.path)
        self.notices = self._read_problems(saved, there)
        self.source, self.home, self.selected = src, es.voice_home(src.path), None
        self.writable = can_write(os.path.dirname(os.path.abspath(src.path)))
        fp = fingerprint(src.path, src.duration, src.width, src.height)
        if fp:
            self.session.apply_probe(self.session.generation, fp)
        self.history.reset(self._state())
        self.leftovers = vr.leftovers(self.home)
        self._derive()
        self.on_select()
        self.on_change()

    def _read_problems(self, saved: str, there: bool) -> list[str]:
        """The session's own messages are Indonesian and meant for the panels of vfast."""
        if there and not os.path.exists(saved):
            return [f"The saved edit could not be read, so this one starts empty. The old file was kept as {os.path.basename(saved)}.bak."]
        n = len(self.session.warnings)
        return [f"{n} part{'s' if n > 1 else ''} of the saved edit could not be used and "
                f"{'were' if n > 1 else 'was'} left out."] if n else []

    # ---- saving -------------------------------------------------------------------------------------------
    @property
    def save_state(self) -> str:
        """"saved" | "saving" | "error" """
        if self.session._timer is not None:
            return "saving"
        return "error" if self.session.save_error else "saved"

    def save_now(self) -> bool:
        """Write what is not on the disk yet, also after a failed attempt. False = it cannot be saved."""
        if self.session.save_error:
            self.session._dirty = True
        self.session.flush()
        self.on_saved()
        return not self.session.save_error

    def close(self) -> None:
        self.session.switch_video(None)
        self.source, self.selected = None, None

    def _state(self) -> dict:
        return {k: self.spec[k] for k in es.EDITABLE}

    def _derive(self) -> None:
        self.tmap = es.time_map(self.spec, self.source.fps, self.total) if self.source else TimeMap([], 30, 0.0)
        self.warnings = es.warnings_of(self.spec, self.tmap, self.home, self.session.current) if self.source else []
        self.warnings += [es.Warn("leftover", "voice", cid, f"A recording of {self.name('voice', cid)} was interrupted.",
                                  "Recover", (tid, raw)) for cid, tid, raw in self.leftovers if self.row("voice", cid)]
        self.rate = vo.get_rate(*vo.rate_key(self.spec["voice"]))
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
                size = {"size": max(self.source.height // 15 // 2 * 2, 12)} if kind == "text" else {}
                row = {"id": cid, "type": kind, **size, **DEFAULTS[kind], **row, **fields}
                row.update(geometry.first_place(row, self.source.width, self.source.height))
            self._put(track, [*self.rows(track), row])
        self.select(track, cid)
        return cid

    def place(self, row_id: str, tag: str = "", **box) -> None:
        """New x / y / w / h of an overlay (video pixels), kept inside the video."""
        fx = self.row("overlay", row_id)
        if fx is not None:
            self.update_row("overlay", row_id, tag, **geometry.keep_inside(fx, box, self.source.width, self.source.height))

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

    # ---- cues -----------------------------------------------------------------------------------------------------
    def add_take(self, cue_id: str, take: dict) -> bool:
        """The new take is the chosen one. False = the cue is gone or its list is full (the file stays)."""
        cue = self.row("voice", cue_id)
        if cue is None or not vo.can_add_take(cue):
            return False
        self._put("voice", vo.with_take(self.rows("voice"), cue_id, take))
        return True

    def choose_take(self, cue_id: str, take_id: str) -> None:
        self._put("voice", vo.choosing_take(self.rows("voice"), cue_id, take_id))

    def drop_take(self, cue_id: str, take_id: str) -> None:
        """Out of the list; its file stays on disk, so undo brings it back."""
        self._put("voice", vo.without_take(self.rows("voice"), cue_id, take_id)[0])

    def cue_state(self, cue_id: str) -> str:
        """none | ok | stale | missing (core.voiceover.clip_state)"""
        cue = self.row("voice", cue_id)
        return vo.clip_state(cue, self.spec["voice"], self.home) if cue else "none"

    def cue_budget(self, cue_id: str) -> vo.Budget | None:
        """How long it speaks and how long it may, both in the finished video."""
        i = vo.cue_index(self.rows("voice"), cue_id)
        if i is None or not self.tmap.pieces:
            return None
        length = self.tmap.output_length
        return vo.cue_budget(es.voice_out(self.spec, self.tmap), i, self.home, length, self.rate)

    def next_cue(self, cue_id: str) -> str | None:
        """The cue that ends this one's time: the first that starts later in the finished video."""
        def at(c):
            s = vo.time_or_none(c.get("start", ""))
            return None if s is None or s >= self.total else self.tmap.to_output(s)
        cue = self.row("voice", cue_id)
        start = at(cue) if cue else None
        later = [(t, c["id"]) for c in self.rows("voice") if start is not None and (t := at(c)) is not None and t > start]
        return min(later)[1] if later else None

    def silent_cues(self) -> list[str]:
        """Names of the cues that will not be heard because nothing was recorded / generated yet."""
        return [self.name("voice", c["id"]) for c in self.rows("voice") if self.cue_state(c["id"]) == "none"]

    def _text_warning(self, cue_id: str) -> list[es.Warn]:
        """An estimate, so it is only told on the cue's own page and never marks the block. Also for a voice that is longer than
        the room while the next cue is still silent (core/editspec.py only compares voices that exist)."""
        b = self.cue_budget(cue_id)
        if b is None or b.status != "over" or any(w.kind in ("cue_overlap", "cue_long") and w.id == cue_id for w in self.warnings):
            return []
        other, to = self.next_cue(cue_id), None
        if other:
            start = self.tmap.to_output(vo.time_or_none(self.row("voice", cue_id)["start"]))
            to = es.after_speech(self.spec, self.tmap, start + b.seconds)
        if b.measured:
            return [es.Warn("cue_text", "voice", cue_id, f"This voice is {b.seconds - b.slot:.1f} s longer than there is room for.",
                            f"Move {self.name('voice', other)} later" if to is not None else "", (other, to))]
        return [es.Warn("cue_text", "voice", cue_id,
                        f"This text needs about {b.seconds - b.slot:.1f} s more than there is: "
                        f"{b.over_words} word{'s' if b.over_words != 1 else ''} too many.",
                        f"Move {self.name('voice', other)} later" if to is not None else "", (other, to))]

    # ---- warnings --------------------------------------------------------------------------------------------
    def warnings_for(self, track: str, row_id: str) -> list[es.Warn]:
        own = [w for w in self.warnings if (w.track, w.id) == (track, row_id)]
        return own + (self._text_warning(row_id) if track == "voice" and self.row(track, row_id) else [])

    def fix_label(self, w: es.Warn) -> str:
        """Text of the button that solves it; "" = the user has to do it in the block itself."""
        if w.fix:
            return w.fix
        if w.kind == "overlay_removed":
            return "Move after it" if self._after(w) is not None else "Delete it"
        return "Delete it" if w.kind in ("fast_removed", "bad_time", "cue_removed") else ""

    def _after(self, w: es.Warn) -> float | None:
        """Where an overlay that lies in a removed part would be seen again."""
        span = self.span(w.track, w.id)
        t = self.tmap.next_kept(span[0]) if span and self.tmap.pieces else None
        return t if t is not None and self.total - t >= es.MIN_LENGTH else None

    def fix(self, w: es.Warn) -> None:
        if w.kind == "cue_removed" and w.value is not None:
            self.set_span("voice", w.id, w.value, None)
        elif w.kind in ("cue_overlap", "cue_long", "cue_text") and w.value[1] is not None:
            self.set_span("voice", *w.value, None)
        elif w.kind == "audio_missing" and self.spec["voice"]["engine"] == "recorded":
            self.drop_take(w.id, self.row("voice", w.id)["take"])
        elif w.kind in ("file_changed", "resolution_changed"):
            self.accept_source()
        elif w.kind == "overlay_removed" and (t := self._after(w)) is not None:
            s, e = self.span(w.track, w.id)
            self.set_span(w.track, w.id, t, t + e - s)
        elif w.kind in ("overlay_removed", "fast_removed", "bad_time", "cue_removed"):
            self.delete(w.track, w.id)

    def replace_image(self, row_id: str, path: str) -> None:
        fx = self.row("overlay", row_id)
        if fx is not None:
            box = geometry.keep_inside(dict(fx, path=path), {}, self.source.width, self.source.height)
            self.update_row("overlay", row_id, path=path, **box)
