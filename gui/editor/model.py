"""The edit that is open: spec + undo + selection + what follows from them (row of clips, warnings). No tkinter.

All times here are FINAL seconds (core/sequence.py), except where a name says file time.

Every change goes through `change()`: it is saved (SpecSession, ~0.5 s later), becomes an undo step and `on_change` is
called; the window redraws from the model, never the other way round. Blocks are addressed as (track, id)."""
import copy
import os
import shutil
import time
import uuid
from dataclasses import dataclass, replace

from core import clipedit as ce
from core import clipspec as cs
from core import editmerge
from core import editspec as v1
from core import music as mu
from core import musicedit as me
from core import style as st
from core import vo_record as vr
from core import voiceover as vo
from core.clip_render import EachRender, load_media, probe_media
from core.edit_render import RenderError, cue_spans
from core.sequence import Media, Sequence
from core.sidecar import fingerprint, read_file, sidecar_path, write_sidecar
from editor import geometry
from editor.undo import History

TRACKS = ("clips", "overlay", "voice", "music")      # EditModel.tracks: those that are shown
ROWS = ("clips", "music")                              # one after another without holes: moved, trimmed, split and copied the same way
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


def open_media(path: str) -> dict[str, Media]:
    """Reads the video or audio file and the other files its saved edit uses (slow: call it in a thread). RenderError = it cannot be used."""
    main, saved = probe_media(path), sidecar_path(path, cs.EDIT)
    spec = read_file(saved, cs.EDIT)[0] if os.path.isfile(saved) else None
    return load_media(path, spec, main) if spec else {cs.MAIN: main}


@dataclass(frozen=True)
class SongFile:
    """What editor/waves.py wants to know of a file."""
    path: str
    missing: bool = False
    has_audio: bool = True
    duration: float = 0.0


@dataclass(frozen=True)
class Strip:
    """A clip or a song as the timeline draws and trims it: `start`..`end` of its file at final seconds a..b (a song may go on behind
    the end of the video)."""
    id: str
    file: str
    start: float
    end: float
    a: float
    b: float
    speed: float = 1.0
    crossed: bool = False      # a song that begins while the one before it is still heard
    again: bool = False        # a song played once more (repeat): only shown


def _s(n: int, what: str) -> str:
    return f"{n} {what}{'s' if n != 1 else ''}"


class EditModel:
    def __init__(self, schedule, cancel, on_change=lambda: None, on_select=lambda: None, on_saved=lambda: None):
        def then_tell(ms, write):
            def run():
                if not self.take_outside(now=True):  # else what came of it is saved in a moment
                    write()
                self.on_saved()
            return schedule(ms, run)

        def write_edit(video, spec):
            write_sidecar(video, spec, cs.EDIT)
            self._disk = cs.stamp(sidecar_path(video, cs.EDIT)), copy.deepcopy(spec)

        self.session = cs.EditSession(then_tell, cancel, lambda: self.media[cs.MAIN], writer=write_edit)
        self.on_outside = lambda merged: None    # after take_outside(): the window tells the user (None: it could not be read)
        self._disk: tuple[tuple | None, dict] = (None, cs.default_edit())     # the file as last read or written here
        self.taking = False                      # while take_outside() changes the edit
        self._bad: tuple | None = None           # a state of the file that could not be read
        self.on_change, self.on_select, self.on_saved = on_change, on_select, on_saved
        self.notices: list[str] = []          # what went wrong while the saved edit was read
        self.history = History()
        self.media: dict[str, Media] = {}     # file id -> what is known of it; ids of files no longer used stay (undo)
        self._stamps: dict[str, dict] = {}    # file id -> fingerprint of the file as it is now
        self.source: Media | None = None      # the opened video
        self.selected: tuple[str, str] | None = None
        self._more: set[str] = set()          # Shift+click: clips (or songs) that are selected besides that one
        self.bunch: tuple[tuple[str, str], ...] = ()      # several blocks that are not all clips or all songs; `selected` is None then
        self._clipping: tuple[ce.Clipping, dict[str, Media]] | me.Clipping | None = None      # Ctrl+C
        self.writable = True
        self.seq = Sequence([], 30)
        self.playlist = mu.Playlist(mu.default_music(), 0)
        self.envelope: list[tuple[float, float]] = [(0.0, 0.0)]      # dB of the music over final time (core/music.py)
        self.song_state: dict[str, str] = {}  # song file id -> "missing" | "changed"
        self.warnings: list[v1.Warn] = []
        self._names: dict[tuple[str, str], str] = {}
        self.home = ""
        self.changed_at = 0.0                 # time.monotonic() of the last change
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
    def audio(self) -> bool:
        """An audio project: an audio file was opened, there is no picture."""
        return self.source is not None and not self.source.has_video

    @property
    def thing(self) -> str:
        """What the user has open, for sentences."""
        return "audio file" if self.audio else "video"

    @property
    def total(self) -> float:
        """Length of the finished video."""
        return self.seq.length

    @property
    def reach(self) -> float:
        """Where the timeline ends: with the video, or with the last song when that is later."""
        over = self.playlist.over
        return self.total + (over if over > 0.05 else 0.0)

    @property
    def frame(self) -> float:
        return 1 / float(self.seq.fps)

    def open(self, media: dict[str, Media]) -> None:
        """`media`: from open_media()."""
        src = media[cs.MAIN]
        self.session.switch_video(None)          # also when it is the same file: read it from the disk again
        self.media, self._stamps = dict(media), {}
        saved = sidecar_path(src.path, cs.EDIT)
        there = os.path.exists(saved)
        self.session.switch_video(src.path)
        self._disk, self._bad = (cs.stamp(saved), copy.deepcopy(self.spec)), None
        self.notices = self._read_problems(saved, there)
        self.source, self.home, self.selected, self._more = src, cs.voice_home(src.path), None, set()
        self.bunch = ()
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
        out, n = [], 0
        for text in self.session.warnings:
            if text.endswith(".") and text[0].isupper():       # from converting an old edit: written for the user
                out.append(text)
            else:
                n += 1
        return out + ([f"{_s(n, 'part')} of the saved edit could not be used and {'were' if n > 1 else 'was'} left out."] if n else [])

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
        self._flush()
        self.on_saved()
        return not self.session.save_error

    def _flush(self) -> None:
        if self.session._dirty:
            self.take_outside(now=True)
        self.session.flush()

    def close(self) -> None:
        self._flush()
        self.session.switch_video(None)
        self.source, self.selected, self._more, self.bunch = None, None, set(), ()

    # ---- the file changed under us --------------------------------------------------------------------------
    @property
    def outside(self) -> bool:
        """Another program wrote the edit since it was last read or written here."""
        if self.source is None:
            return False
        now = cs.stamp(sidecar_path(self.video, cs.EDIT))
        return now is not None and now != self._disk[0]

    def take_outside(self, now: bool = False) -> bool:
        """Brings such a change into the open edit, as one undo step (core/editmerge.py). True = the edit is another one now.
        A file that cannot be read may still be being written: it gets a second chance, unless `now` (we are about to write)."""
        if not self.outside:
            return False
        path = sidecar_path(self.video, cs.EDIT)
        stamp, theirs = cs.stamp(path), cs.read_outside(path)
        if theirs is None:
            if not now and stamp != self._bad:
                self._bad = stamp
                return False
            try:
                shutil.copyfile(path, path + ".bak")
            except OSError:
                pass
            self._disk = stamp, self._disk[1]
            self.on_outside(None)
            return False
        base, mine = (cs.sanitize_edit(s)[0] for s in (self._disk[1], self.spec))
        merged = editmerge.merge(base, mine, theirs)
        self._disk = stamp, theirs
        changed = any(merged.spec[k] != mine[k] for k in cs.EDITABLE)
        if changed:
            self.taking = True
            try:
                self.change(**merged.spec)
            finally:
                self.taking = False
        if changed or merged.kept or merged.kept_other:
            self.on_outside(merged)
        return changed

    def _state(self) -> dict:
        return {k: self.spec[k] for k in cs.EDITABLE}

    def _know_files(self) -> None:
        """The table of files after a change of `files` (undo can bring one back, or give its id to another file)."""
        for row in self.spec["files"]:
            path, m = cs.real_path(self.video, row), self.media.get(row["id"])
            if m is None or os.path.normcase(os.path.abspath(m.path)) != os.path.normcase(path):
                try:
                    m = probe_media(path)
                    if self.source.has_video and not m.has_video:      # as in core.clip_render.probe_beside
                        raise RenderError("no video in this file")
                except RenderError:
                    m = cs.missing_media(path, row["source"], self.source.fps)
                self.media[row["id"]] = m
                self._stamps.pop(row["id"], None)
            if row["id"] != cs.MAIN and row["id"] not in self._stamps and not m.missing:
                self._stamps[row["id"]] = fingerprint(m.path, m.duration, m.width, m.height)

    def _derive(self) -> None:
        if self.source is None:
            self.seq, self.warnings, self._names = Sequence([], 30), [], {}
            self._place_music()
        else:
            self._know_files()
            self.seq = cs.sequence_of(self.spec, self.media)
            self._names = cs.names(self.spec, self.seq)
            self._place_music()
            now = {k: v for k, v in {**self._stamps, cs.MAIN: self.session.current}.items() if v}
            self.warnings = cs.warnings_of(self.spec, self.seq, self.home, now)
        self.warnings += [v1.Warn("leftover", "voice", cid, f"A recording of {self.name('voice', cid)} was interrupted.",
                                  "Recover", (tid, raw)) for cid, tid, raw in self.leftovers if self.row("voice", cid)]
        self.rate = vo.get_rate(*vo.rate_key(self.spec["voice"]))
        if any(self.row(*key) is None for key in self.bunch):
            self.pick(self.bunch)
        track = self.selected[0] if self.selected else "clips"
        left = [i for i in self.ids(track) if i in self._more] if track in ROWS else []
        gone = self.selected and self.row(*self.selected) is None
        if gone or set(left) != self._more:
            self._more = set(left)
            if gone:
                self.selected = (track, left[0]) if left else None
            self.on_select()

    def _place_music(self) -> None:
        """Where the songs stand and how loud they are. An edit without music costs nothing here."""
        music = self.spec["music"] if self.source else None
        there = mu.has_songs(music) and self.seq.items
        self.playlist = mu.Playlist(music if there else mu.default_music(), self.seq.length)
        self.envelope, self.song_state = [(0.0, 0.0)], {}
        if there:
            plan = vo.mix_plan(cs.voice_out(self.spec, self.seq), self.home, self.seq.length)
            self.envelope = mu.envelope(music, cue_spans(plan.placements, self.seq.length))
            self.song_state = cs.song_state(self.video, music)
            for r in me.songs(music):
                self._names["music", r["id"]] = self.playlist.files[r["file"]]["title"]

    # ---- changing ---------------------------------------------------------------------------------------
    def change(self, tag: str = "", **changes) -> None:
        """`tag`: changes with the same tag right after each other are one undo step (typing in one field)."""
        if self.source is None:
            return
        self.changed_at = time.monotonic()
        self.session.update(**changes)
        self.history.push(self._state(), tag)
        self._derive()
        self.on_change()

    def _take(self, res: ce.Change, tag: str = "") -> bool:
        """The spec of a clipedit function becomes the edit. False = it changed nothing."""
        if res.changed:
            self.change(tag, **{k: res.spec[k] for k in cs.EDITABLE})
        return res.changed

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

    def files_changed(self, gone: set[str], back: dict[str, Media | None]) -> None:
        """While the video is open (editor/watch.py): clips of a file that is gone are black until it is there again."""
        for k, m in list(self.media.items()):
            if m.path in gone:
                self.media[k] = replace(m, missing=True)
            elif back.get(m.path) is not None:
                self._know(k, back[m.path])
        if cs.MAIN in self.media and back.get(self.source.path) is not None:
            m = self.source = back[self.source.path]
            self.session.current = fingerprint(m.path, m.duration, m.width, m.height) or self.session.current
        self.refresh()

    # ---- blocks -------------------------------------------------------------------------------------------
    def rows(self, track: str) -> list[dict]:
        if track == "clips":
            return cs.clip_rows(self.spec, self.source) if self.source else []
        if track == "music":                      # silence is not a block: it belongs to the song behind it
            return me.songs(self.spec["music"])
        return self.spec["voice"]["cues"] if track == "voice" else self.spec[track]

    def row(self, track: str, row_id: str) -> dict | None:
        return next((r for r in self.rows(track) if r["id"] == row_id), None)

    def name(self, track: str, row_id: str) -> str:
        return self._names.get((track, row_id), "")

    def select(self, track: str | None, row_id: str = "") -> None:
        new = (track, row_id) if track and self.row(track, row_id) else None
        if new != self.selected or self._more or self.bunch:
            self.selected, self._more, self.bunch = new, set(), ()
            self.on_select()

    @property
    def tracks(self) -> tuple[str, ...]:
        """Music only while there is some. Of an audio project the others too: an edit changed from outside must not hide anything."""
        if self.audio:
            return tuple(t for t in TRACKS if t == "clips" or self.rows(t))
        return TRACKS if mu.has_songs(self.spec["music"]) else TRACKS[:-1]

    def ids(self, track: str) -> list[str]:
        """In the order of the track."""
        return self.all_clips if track == "clips" else [r["id"] for r in self.rows(track)]

    def selected_on(self, track: str) -> list[str]:
        """All that is selected on a track, in its order."""
        if not self.selected or self.selected[0] != track:
            return []
        chosen = {self.selected[1], *self._more}
        return [i for i in self.ids(track) if i in chosen]

    @property
    def selected_clips(self) -> list[str]:
        return self.selected_on("clips")

    @property
    def selected_songs(self) -> list[str]:
        return self.selected_on("music")

    def select_all(self, track: str, ids: list[str]) -> None:
        """Several blocks of one track; the first is the one whose page would be shown."""
        there = set(self.ids(track))
        ids = [i for i in ids if i in there]
        new, more = (track, ids[0]) if ids else None, set(ids[1:])
        if (new, more, ()) != (self.selected, self._more, self.bunch):
            self.selected, self._more, self.bunch = new, more, ()
            self.on_select()

    def select_clips(self, ids: list[str]) -> None:
        self.select_all("clips", ids)

    def toggle(self, track: str, row_id: str) -> None:
        """Shift+click: one more, or one less."""
        key, keys = (track, row_id), self.chosen
        self.pick([k for k in keys if k != key] if key in keys else [*keys, key])

    @property
    def chosen(self) -> list[tuple[str, str]]:
        """All that is selected, on whatever track."""
        return list(self.bunch) or ([(self.selected[0], i) for i in self.selected_on(self.selected[0])] if self.selected else [])

    def pick(self, keys) -> None:
        """Selects these blocks, of any tracks. One block, several clips and several songs are selected as always."""
        keys = [k for k in dict.fromkeys(keys) if self.row(*k) is not None]
        tracks = {t for t, _ in keys}
        if len(keys) < 2:
            self.select(*(keys[0] if keys else (None,)))
        elif len(tracks) == 1 and tracks <= set(ROWS):
            self.select_all(keys[0][0], [i for _, i in keys])
        else:
            keys = tuple((t, i) for t in TRACKS for i in self.ids(t) if (t, i) in set(keys))
            if keys != self.bunch:
                self.selected, self._more, self.bunch = None, set(), keys
                self.on_select()

    def toggle_clip(self, clip_id: str) -> None:
        self.toggle("clips", clip_id)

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
                r = {k: v for k, v in r.items() if v is not None or k == "clip" or k not in fields}     # "on" is None without a clip
            rows.append(r)
        self._put(track, rows, f"{tag}:{row_id}" if tag else "")

    def set_voice(self, tag: str = "", **fields) -> None:
        self.change(tag, voice=dict(self.spec["voice"], **fields))

    def add(self, track: str, t: float, kind: str = "blur", **fields) -> str | None:
        """A new overlay or cue at t, selected. None = no room there."""
        t = min(max(t, 0.0), self.total)
        if track == "voice":
            res, new = ce.add_cue(self.spec, self.seq, t)
        else:
            end = min(t + NEW_LENGTH, self.total)
            if end - t < v1.MIN_LENGTH:
                return None
            size = {"size": max(self.source.height // 15 // 2 * 2, 12)} if kind == "text" else {}
            look = {"type": kind, **size, **DEFAULTS[kind], **fields}
            look.update(geometry.first_place(look, self.source.width, self.source.height))
            res, new = ce.add_overlay(self.spec, self.seq, look, t, end)
        if not self._take(res):
            return None
        self.select(track, new)
        return new

    def place(self, row_id: str, tag: str = "", **box) -> None:
        """New x / y / w / h of an overlay (video pixels), kept inside the video."""
        fx = self.row("overlay", row_id)
        if fx is not None:
            self.update_row("overlay", row_id, tag, **geometry.keep_inside(fx, box, self.source.width, self.source.height))

    def delete(self, track: str, row_id: str) -> str:
        """Files stay on disk (undo brings the block back with its takes). -> what else happened, to be told."""
        if track == "music":
            self.delete_songs([row_id])
            return ""
        if track != "clips":
            self._put(track, [r for r in self.rows(track) if r["id"] != row_id])
            return ""
        return self.delete_clips([row_id])

    def delete_clips(self, ids: list[str]) -> str:
        res = ce.delete(self.spec, self.seq, ids)
        self._take(res)
        return self._went(res, ids)

    def delete_bunch(self) -> str:
        """All that is selected, in one step. What a deleted clip takes along is counted without the blocks that were chosen themselves."""
        of = {t: [i for track, i in self.bunch if track == t] for t in TRACKS}
        spec = copy.deepcopy(self.spec)
        spec["overlay"] = [r for r in spec["overlay"] if r["id"] not in of["overlay"]]
        spec["voice"]["cues"] = [r for r in spec["voice"]["cues"] if r["id"] not in of["voice"]]
        if of["music"]:
            spec = me.delete(spec, me.with_silence(spec["music"], of["music"])).spec
        res = ce.delete(spec, self.seq, of["clips"])
        n = len(self.bunch)
        self._take(ce.Change(res.spec, changed=n > 0))
        return self._went(res, of["clips"]) if res.changed and (res.cues or res.overlays) else f"{n} blocks deleted. Ctrl+Z brings them back."

    @staticmethod
    def _went(res: ce.Change, ids: list[str]) -> str:
        said = ([f"{_s(res.overlays, 'overlay')} went with the clip{'s' if len(ids) > 1 else ''}"] if res.overlays else []) + \
            ([f"{_s(res.cues, 'cue')} lost {'its' if res.cues == 1 else 'their'} place"] if res.cues else [])
        return ", ".join(said) + ". Ctrl+Z brings it back." if said else ""

    def spans(self, track: str, row_id: str) -> list[tuple[float, float]]:
        """Where a block is seen. An overlay can have a gap (a clip under it was pulled longer)."""
        if track == "clips":
            return [self.seq.seconds(self.seq[row_id])] if row_id in self.seq else []
        if track == "music":                      # the first time it is played, also behind the end of the video
            return [p.seconds for p in self.playlist.laid if p.id == row_id][:1]
        if track == "voice":
            cue = self.row(track, row_id)
            if cue is None:
                return []
            t = cs.cue_place(cue, self.seq)
            return [(t, t + v1.cue_seconds(cue, self.spec["voice"], self.home, self.rate)[0])]
        fx = self.row(track, row_id)
        return [(a * self.frame, b * self.frame) for a, b in cs.visible(fx, self.seq)] if fx else []

    def span(self, track: str, row_id: str) -> tuple[float, float] | None:
        """First moment and end."""
        spans = self.spans(track, row_id)
        return (spans[0][0], spans[-1][1]) if spans else None

    def set_span(self, track: str, row_id: str, start: float, end: float | None = None) -> bool:
        """Moves a cue, or gives an overlay a new start and end."""
        if track == "voice":
            return self._take(ce.place_cue(self.spec, self.seq, row_id, min(max(start, 0.0), self.total - self.frame)))
        start = min(max(start, 0.0), max(self.total - v1.MIN_LENGTH, 0.0))
        end = min(max(end, start + v1.MIN_LENGTH), self.total)
        return self._take(ce.set_overlay_span(self.spec, self.seq, row_id, start, end))

    def mark(self, track: str, row_id: str, is_start: bool, t: float) -> bool:
        """Start / End at the playhead (a clip: trimmed there). False = refused."""
        if track == "clips":
            a, b = self.seq.seconds(self.seq[row_id])
            clip = self.seq[row_id].clip
            if not a + 1e-6 < t < b - 1e-6:
                return False
            return self.trim(row_id, "in" if is_start else "out", clip.start + (t - a) * clip.speed)
        if track == "music":
            part = self.playlist.part(row_id)
            if part is None or not part.start < t * mu.RATE < part.end:
                return False
            return self.trim_song(row_id, "in" if is_start else "out", part.at / mu.RATE + t - part.seconds[0]) or True
        if track == "voice":
            return is_start and t < self.total and (self.set_span(track, row_id, t) or True)
        span = self.span(track, row_id) or (0.0, self.total)
        s, e = (t, span[1]) if is_start else (span[0], t)
        if e - s < v1.MIN_LENGTH:
            return False
        self.set_span(track, row_id, s, e)
        return True

    # ---- clips ----------------------------------------------------------------------------------------------------
    def split(self, t: float) -> bool:
        """The part before t is selected, so Split at both ends of something and Delete takes it out. False = there is a border
        already."""
        res = ce.split(self.spec, self.seq, t)
        if self._take(res):
            self.select("clips", self.seq.items[self.seq.index(res.ids[0]) - 1].clip.id)
        return res.changed

    def trimmed(self, clip_id: str, edge: str, file_t: float) -> tuple[float, float]:
        """(in, out) in file time that trim() would give."""
        row = next(r for r in cs.clip_rows(ce.trim(self.spec, self.seq, clip_id, edge, file_t).spec, self.source) if r["id"] == clip_id)
        return row["in"], row["out"]

    def trim(self, clip_id: str, edge: str, file_t: float) -> bool:
        """edge "in" | "out" to file time."""
        return self._take(ce.trim(self.spec, self.seq, clip_id, edge, file_t))

    def set_speed(self, ids: str | list[str], speed: float) -> bool:
        """Of one clip or several, as one undo step."""
        return self._take(ce.set_speed(self.spec, self.seq, ids, speed), f"speed:{ids}")

    def set_mute(self, ids: list[str], mute: bool) -> bool:
        """The own sound of these clips off or on."""
        return self._take(ce.set_mute(self.spec, self.seq, ids, mute))

    def set_style(self, **values) -> bool:
        """name, strength, brighter: for the whole video (core/style.py)."""
        new = dict(self.spec["style"], **values)
        if new != self.spec["style"]:
            self.change(style=new)
            return True
        return False

    def set_clip_style(self, ids: list[str], name: str) -> bool:
        """A Style of their own for these clips; "" = that of the video."""
        return self._take(ce.set_style(self.spec, self.seq, ids, name))

    @property
    def own_styles(self) -> int:
        """How many clips have a Style of their own."""
        return sum(bool(p.clip.style) for p in self.seq.items)

    @property
    def style_text(self) -> str:
        """For the button: "Style: Vlog"."""
        now = self.spec["style"]
        what = st.STYLES[now["name"]].label if now["name"] != st.NONE else st.title(now)
        return f"Style: {what}" if what else "Style"

    @property
    def all_clips(self) -> list[str]:
        return [p.clip.id for p in self.seq.items]

    def move_clips(self, ids: list[str], index: int) -> bool:
        """Before the clip that is at `index` now; they keep their order. False = they stand there already."""
        return self._take(ce.move(self.spec, self.seq, ids, index))

    def nudge(self, step: int) -> bool:
        """The selected clips (or songs) change places with their neighbour (Alt+Left / Right). False = there is none."""
        track = "music" if self.selected_songs else "clips"
        row, ids = self.ids(track), self.selected_on(track)
        at = [row.index(i) for i in ids]
        if not at or (step < 0 and at[0] == 0) or (step > 0 and at[-1] == len(row) - 1):
            return False
        return self.move(track, ids, at[0] - 1 if step < 0 else at[-1] + 2)

    def copy_clips(self) -> int:
        """Ctrl+C: kept as they are now, clips or songs. -> how many"""
        if self.selected_songs:
            self._clipping = me.take(self.spec, self.selected_songs)
            return len(self.selected_songs)
        ids = self.selected_clips
        if ids:
            what = ce.take(self.spec, self.seq, ids)
            self._clipping = what, {f["id"]: self.media[f["id"]] for f in what.files}
        return len(ids)

    @property
    def can_paste(self) -> bool:
        return self._clipping is not None

    def paste(self, t: float) -> ce.Change:
        """Ctrl+V at final second t; the new clips are selected. Songs: at the border nearest to t inside the song that is there (a song is
        not cut by it; Split first does that)."""
        if isinstance(self._clipping, me.Clipping):
            res = me.paste(self.spec, self._clipping, self._song_border(t))
            if self._take(res):
                self.select_all("music", res.ids)
            return res
        res = self._paste(*self._clipping, t)
        if res.changed:
            self.select_clips(res.ids)
        return res

    def speech_into(self, ids: list[str]) -> int:
        """How many cues are heard in these clips but start in an earlier one: they do not belong to them."""
        spans = [self.seq.seconds(self.seq[i]) for i in ids if i in self.seq]
        n = 0
        for c in self.rows("voice"):
            t = cs.cue_start(c, self.seq)
            if t is not None and c["on"] not in ids and self.cue_state(c["id"]) == "ok":
                end = self.span("voice", c["id"])[1]
                n += any(t < a and end > a + 0.05 for a, _ in spans)
        return n

    def copy_to_start(self) -> ce.Change:
        """With their overlays and cues. The selection stays: the next highlight is looked for where this one was."""
        what = ce.take(self.spec, self.seq, self.selected_clips)
        return self._paste(what, self.media, None)

    def _paste(self, what: ce.Clipping, media: dict[str, Media], t: float | None) -> ce.Change:
        res = ce.paste(self.spec, self.seq, what, t)
        if res.changed:
            for new, old in res.files.items():
                self._know(new, media[old])
        self._take(res)
        return res

    def insert(self, ms: list[Media], t: float) -> ce.Change:
        """The whole of other files, one after another, at final second t, selected; one undo step. `ms`: probed before, in a
        thread."""
        res = ce.insert(self.spec, self.seq, ms, t)
        for file_id, k in res.files.items():
            self._know(file_id, ms[k])
        if self._take(res):
            self.select_clips(res.ids)
        return res

    def _know(self, file_id: str, m: Media) -> None:
        self.media[file_id] = m
        self._stamps.pop(file_id, None)

    # ---- songs ------------------------------------------------------------------------------------------------------
    def strips(self, track: str) -> list[Strip]:
        """The clips, or the songs, one after another, also those behind the end of the video. A song ends here where the next one begins,
        though it is still heard during the crossfade."""
        if track == "clips":
            out = []
            for p in self.seq.items:
                out.append(Strip(p.clip.id, p.clip.file, p.clip.start, p.clip.end, *self.seq.seconds(p), p.clip.speed))
            return out
        out, parts, r = [], self.playlist.laid, mu.RATE
        for k, p in enumerate(parts):
            if p.file:
                after = parts[k + 1].start if k + 1 < len(parts) else p.end
                end = min(p.end, self.playlist.total) if p.round else p.end
                out.append(Strip(p.id, p.file, p.at / r, (p.at + end - p.start) / r, p.start / r, min(end, max(after, p.start + 1)) / r,
                                 crossed=k > 0 and bool(parts[k - 1].file) and parts[k - 1].end > p.start, again=p.round > 0))
        return out

    @property
    def unheard_songs(self) -> list[str]:
        """Ids of the songs that would start behind the end of the video."""
        there = {p.id for p in self.playlist.parts}
        return [i for i in self.ids("music") if i not in there]

    def song_file(self, file_id: str) -> SongFile | None:
        row = self.playlist.files.get(file_id)
        return SongFile(cs.real_path(self.video, row), self.song_state.get(file_id) == "missing",
                        duration=row["seconds"]) if row else None

    @property
    def song_files(self) -> list[SongFile]:
        used = {r["file"] for r in self.rows("music")} if self.source else set()
        return [self.song_file(i) for i in self.playlist.files if i in used]

    def add_songs(self, songs: list[dict]) -> ce.Change:
        """Behind the others: as many as were read by core.music_render.probe_song. The first ones come in low, under the sound of the
        clips, unless there is none: nothing the user has is switched off by an import."""
        first = not mu.has_songs(self.spec["music"])
        res = me.add(self.spec, self.video, songs)
        if res.changed and first and not all(p.clip.mute for p in self.seq.items):
            res = replace(res, spec=me.set_mode(res.spec, self.seq, "back").spec)
        if self._take(res):
            self.select(None) if first else self.select_all("music", res.ids)
        return res

    def split_song(self, t: float) -> bool:
        """Like split(): the part before t is selected."""
        res = me.split_at(self.spec, self.total, t)
        if self._take(res):
            row = self.ids("music")
            self.select("music", row[row.index(res.ids[0]) - 1])
        return res.changed

    def trimmed_song(self, song_id: str, edge: str, file_t: float) -> tuple[float, float]:
        row = next(r for r in me.songs(me.trim(self.spec, song_id, edge, file_t).spec["music"]) if r["id"] == song_id)
        return row["in"], row["out"]

    def trim_song(self, song_id: str, edge: str, file_t: float) -> bool:
        return self._take(me.trim(self.spec, song_id, edge, file_t))

    def trim_music(self) -> bool:
        """What lies behind the end of the video goes."""
        return self._take(me.trim_to_video(self.spec, self.total))

    def delete_songs(self, ids: list[str]) -> bool:
        return self._take(me.delete(self.spec, me.with_silence(self.spec["music"], ids)))

    def move(self, track: str, ids: list[str], index: int) -> bool:
        """Before the clip or song number `index` of its track. A song takes the silence before it along."""
        if track == "clips":
            return self.move_clips(ids, index)
        music = self.spec["music"]
        return self._take(me.move(self.spec, me.with_silence(music, ids), me.place_of(music, index)))

    def place_songs(self, ids: list[str], index: int, start: float | None, pull: float = 0.0) -> bool:
        """Dragged with the mouse (core.musicedit.place)."""
        return self._take(me.place(self.spec, self.total, ids, index, start, pull))

    def songs_placed(self, ids: list[str], index: int, start: float | None, pull: float = 0.0) -> list[tuple[float, float]]:
        """Where they would be then."""
        laid = mu.Playlist(me.place(self.spec, self.total, ids, index, start, pull).spec["music"], self.total).laid
        return [p.seconds for p in laid if p.id in ids and p.round == 0]

    @property
    def silences(self) -> list[tuple[str, float, float]]:
        """(id, start, end) of the silence between songs."""
        return [(p.id, *p.seconds) for p in self.playlist.laid if not p.file and p.start / mu.RATE < self.reach]

    def close_silence(self, t: float) -> bool:
        """The one at final second t goes, the songs behind it move up."""
        ids = [i for i, a, b in self.silences if a <= t < b]
        return bool(ids) and self._take(me.delete(self.spec, ids[:1]))

    def _song_border(self, t: float) -> int:
        """Index among the items of the music at which something new for final second t goes."""
        music, part = self.spec["music"], self.playlist.at(t)
        if part is None:
            return me.place_of(music, len(self.rows("music")) if t * mu.RATE >= self.playlist.end else 0)
        if not part.file:                         # in a silence: before it, so it stays with its song
            return next(k for k, r in enumerate(music["items"]) if r["id"] == part.id)
        k = self.ids("music").index(part.id)
        return me.place_of(music, k + (t * mu.RATE > (part.start + part.end) / 2))

    def set_song(self, song_id: str | list[str], **how) -> bool:
        """gain (also of several), or silence before one."""
        if "gain" in how:
            return self._take(me.set_gain(self.spec, song_id, how["gain"]), f"songgain:{song_id}")
        return self._take(me.set_silence(self.spec, song_id, how["silence"]), f"silence:{song_id}")

    def set_title(self, file_id: str, title: str) -> bool:
        return self._take(me.set_title(self.spec, file_id, title), f"title:{file_id}")

    def set_music(self, **values) -> bool:
        """Level, crossfade, fades, repeat, ducking."""
        return self._take(me.settle(self.spec, **values), f"music:{','.join(values)}")

    def set_mode(self, mode: str) -> int:
        """"main" | "back". -> how many clips it muted, or let be heard again"""
        res = me.set_mode(self.spec, self.seq, mode)
        self._take(res)
        return len(res.ids) if res.changed else 0

    def set_gain(self, ids: list[str], gain: float) -> bool:
        """The volume of the own sound of these clips."""
        return self._take(ce.set_gain(self.spec, self.seq, ids, gain), f"gain:{ids}")

    @property
    def unmeasured(self) -> list[dict]:
        """Files of songs whose loudness is not known yet (a silent one looks the same)."""
        used = {r["file"] for r in self.rows("music")}
        return [f for f in self.spec["music"]["files"] if f["id"] in used and f["lufs"] is None and f["peak"] is None
                and self.song_state.get(f["id"]) != "missing"]

    def measured(self, found: dict) -> bool:
        """The loudness of a song file became known (core.musicedit.note_measured). Saved, but nothing for undo to stop at."""
        music = copy.deepcopy(self.spec["music"])
        if self.source is None:
            return False
        self.history.amend(lambda state: me.note_measured(state["music"], found) if "music" in state else None)
        if not me.note_measured(music, found):
            return False
        self.session.update(music=music)
        self._derive()
        self.on_change()
        return True

    def relink_song(self, file_id: str, song: dict) -> bool:
        """"Choose the file again", and "Keep the edit" for a song that changed."""
        if file_id not in {f["id"] for f in self.spec["music"]["files"]}:
            return False
        return self._take(me.relink(self.spec, self.video, file_id, song))

    # ---- stacking order of overlays --------------------------------------------------------------------------------
    def can_restack(self, row_id: str, step: int) -> bool:
        return ce.restack(self.spec, self.seq, row_id, step).changed

    def restack(self, row_id: str, step: int) -> bool:
        """1 = in front of the next one that is on at the same time, -1 = behind it."""
        return self._take(ce.restack(self.spec, self.seq, row_id, step))

    def relink(self, file_id: str, m: Media) -> None:
        """"Choose the file again", and "Keep the edit" for a file that changed."""
        self._know(file_id, m)
        self._take(ce.relink(self.spec, self.seq, file_id, m))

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
        """How long it speaks and how long it may."""
        voice = cs.voice_out(self.spec, self.seq)
        i = vo.cue_index(voice["cues"], cue_id)
        return None if i is None or not self.seq.items else vo.cue_budget(voice, i, self.home, self.total, self.rate)

    def cue_budgets(self) -> dict[str, vo.Budget]:
        """cue_budget() of every cue, from one voice_out()."""
        if not self.seq.items:
            return {}
        voice = cs.voice_out(self.spec, self.seq)
        return {c["id"]: vo.cue_budget(voice, i, self.home, self.total, self.rate) for i, c in enumerate(voice["cues"])}

    def next_cue(self, cue_id: str) -> str | None:
        """The cue that ends this one's time: the first that starts later."""
        cue = self.row("voice", cue_id)
        start = cs.cue_start(cue, self.seq) if cue else None
        later = [(t, c["id"]) for c in self.rows("voice")
                 if start is not None and (t := cs.cue_start(c, self.seq)) is not None and t > start]
        return min(later)[1] if later else None

    @property
    def cue_order(self) -> list[str]:
        """Ids in the order of the timeline."""
        return [c["id"] for c in cs.ordered_cues(self.spec, self.seq)]

    def cue_beside(self, cue_id: str, step: int, t: float = 0.0) -> str | None:
        """The cue before (-1) or after (1) this one in the order of the timeline; without one, before or after final second t."""
        ids = self.cue_order
        if cue_id in ids:
            i = ids.index(cue_id) + step
            return ids[i] if 0 <= i < len(ids) else None
        at = {c["id"]: cs.cue_place(c, self.seq) for c in self.rows("voice")}
        found = [i for i in ids if (at[i] >= t - 1e-6 if step > 0 else at[i] < t - 1e-6)]
        return found[0 if step > 0 else -1] if found else None

    def soundless(self, clips: list[str], music: bool = True) -> list[str]:
        """Names of the clips in which nothing at all would be heard: they cannot become an audio file (core.clip_render.EachRender)."""
        out = []
        for i in clips:
            p = self.seq[i]
            own = self.media[p.clip.file].has_audio and not p.clip.mute and (p.clip.speed <= 1 or cs.fast_sound(self.spec, self.source) == "keep")
            a, b = self.seq.seconds(p)
            if own or music and any(x.file and x.seconds[0] < b and x.seconds[1] > a for x in self.playlist.parts):
                continue
            spec = EachRender._alone(self.spec, self.seq, p)
            alone = cs.sequence_of(spec, self.media)
            if not vo.mix_plan(cs.voice_out(spec, alone), self.home, alone.length).placements:
                out.append(self.name("clips", i))
        return out

    def silent_cues(self) -> list[str]:
        """Names of the cues that will not be heard because nothing was recorded / generated yet."""
        return [self.name("voice", c["id"]) for c in self.rows("voice") if self.cue_state(c["id"]) == "none" and cs.cue_start(c, self.seq) is not None]

    def _text_warning(self, cue_id: str) -> list[v1.Warn]:
        """An estimate, so it is only told on the cue's own page and never marks the block. Also for a voice that is longer than
        the room while the next cue is still silent (core/clipspec.py only compares voices that exist)."""
        b = self.cue_budget(cue_id)
        if b is None or b.status != "over" or any(w.kind in ("cue_overlap", "cue_long") and w.id == cue_id for w in self.warnings):
            return []
        other, to = self.next_cue(cue_id), None
        if other:
            to = cs.after_speech(self.spec, self.seq, cs.cue_start(self.row("voice", cue_id), self.seq) + b.seconds)
        if b.measured:
            return [v1.Warn("cue_text", "voice", cue_id, f"This voice is {b.seconds - b.slot:.1f} s longer than there is room for.",
                            f"Move {self.name('voice', other)} later" if to is not None else "", (other, to))]
        return [v1.Warn("cue_text", "voice", cue_id,
                        f"This text needs about {b.seconds - b.slot:.1f} s more than there is: "
                        f"{b.over_words} word{'s' if b.over_words != 1 else ''} too many.",
                        f"Move {self.name('voice', other)} later" if to is not None else "", (other, to))]

    # ---- warnings --------------------------------------------------------------------------------------------
    def warnings_for(self, track: str, row_id: str) -> list[v1.Warn]:
        own = [w for w in self.warnings if (w.track, w.id) == (track, row_id)]
        if track == "music":                      # "" = all of it; a file that is gone concerns every part of that song
            file = (self.row(track, row_id) or {}).get("file")
            own = [w for w in self.warnings if w.track == track and (not row_id or w.id == row_id or
                                                                     w.kind in ("song_missing", "song_changed") and w.value == file)]
        return own + (self._text_warning(row_id) if track == "voice" and self.row(track, row_id) else [])

    def fix_label(self, w: v1.Warn) -> str:
        """Text of the button that solves it; "" = the user has to do it in the block itself."""
        return w.fix

    def fix(self, w: v1.Warn, t: float = 0.0) -> None:
        """`t`: the playhead. Choosing a file, recording and generating are done by the window."""
        if w.kind in ("cue_lost", "cue_hidden"):
            self.set_span("voice", w.id, t)
        elif w.kind in ("cue_overlap", "cue_long", "cue_text") and w.value[1] is not None:
            self.set_span("voice", *w.value)
        elif w.kind == "audio_missing" and self.spec["voice"]["engine"] == "recorded":
            self.drop_take(w.id, self.row("voice", w.id)["take"])
        elif w.kind in ("file_changed", "resolution_changed"):
            self.accept_source() if w.value == cs.MAIN else self.relink(w.value, self.media[w.value])
        elif w.kind == "past_end":
            self.trim(w.id, "out", w.value)
        elif w.kind == "music_short":
            self.set_music(repeat=True)
        elif w.kind in ("overlay_hidden", "song_past_end"):
            self.delete(w.track, w.id)

    def replace_image(self, row_id: str, path: str) -> None:
        fx = self.row("overlay", row_id)
        if fx is not None:
            box = geometry.keep_inside(dict(fx, path=path), {}, self.source.width, self.source.height)
            self.update_row("overlay", row_id, path=path, **box)
