"""One open video at work: the layout plus player, live overlays, moving an overlay, saving and rendering.

`self.t` and every time here are final seconds (the finished video); the player counts the clips at 1x (core/sequence.py)."""
import os
import re
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from core import clipedit as ce
from core import clipspec as cs
from core import music_render as mr
from core import style as st
from core.clip_render import _full_range, probe_media
from core.edit_render import RenderError, name_problem, named_output
from core.live_overlay import LiveOverlay
from core.media import SOUND_EXTS, is_audio
from core.overlay_assets import effect_size, image_size
from core.play import play
from core.sidecar import sidecar_path
from core.timeline_player import TimelinePlayer
from core.voiceover import clip_path
from editor import preview, recent, theme, trouble
from editor.cue_player import CuePlayer
from editor.edit_timeline import focus_is_text
from editor.eleven import Eleven
from editor.inspector.script import ScriptPage
from editor.layout import Layout
from editor.looks import Pictures, dress
from editor.music_player import MusicPlayer, used_folder
from editor.recording import Mics, Recording
from editor.render_job import RenderJob
from editor.songs import Loudness, read_songs
from editor.still import Still, active, grab_final
from editor.watch import Watch
from editor.waves import Waves

VIDEOS = [("Videos", "*.mp4 *.mkv *.mov *.m4v *.webm *.avi"), ("All files", "*.*")]
SONGS = [("Music", " ".join(f"*{x}" for x in SOUND_EXTS)), ("All files", "*.*")]
AUDIO = [("Audio", SONGS[0][1]), SONGS[1]]
IMAGES = [("Images", "*.png *.jpg *.jpeg *.webp *.bmp"), ("All files", "*.*")]
PUSH_MS = 120             # the preview follows a change this fast
TYPING_S = 2.0            # s without a change before a change from outside is shown to someone who is typing
STEPS_S = 0.6             # s: frame steps this close together are counted here, the player is still on its way


def by_name(paths) -> list[str]:
    """What a dialog for several files gave, "part 2" before "part 10": Windows returns them in no useful order."""
    def key(path):
        return [(0, int(x), "") if x.isdecimal() else (1, 0, x) for x in re.split(r"(\d+)", os.path.basename(path).lower()) if x]
    return sorted((os.path.normpath(p) for p in paths or ()), key=key)


def read_files(paths: list[str], audio: bool = False) -> tuple[list, list[str]]:
    """(what can be used as clips, "name: why not" of the others). Slow: in a thread. `audio`: for an audio project; it takes only audio
    files, a video project only videos."""
    good, bad = [], []
    for path in paths:
        name = os.path.basename(path)
        if is_audio(path) != audio:
            bad.append(f"{name} was not added: it is no audio file." if audio else f"{name} is an audio file: “Audio…” puts it under the video.")
            continue
        try:
            good.append(probe_media(path))
        except RenderError as exc:
            bad.append(f"{name} cannot be used: {trouble.explain(exc)}")
    return good, bad


def went_along(res: ce.Change) -> str:
    """What a copy took with it and what it left, for the user."""
    said = [f"{res.overlays} overlay{'s' if res.overlays > 1 else ''} came along"] if res.overlays else []
    said += [f"{res.cues} cue{'s' if res.cues > 1 else ''} did not (voice is not copied)"] if res.cues else []
    said += [f"{res.left} overlay{'s' if res.left > 1 else ''} left out: there are too many"] if res.left else []
    return (", ".join(said) + ".") if said else ""


def went_to_start(res: ce.Change, begun: int = 0) -> str:
    """The same for Copy to start, which takes the cues too. `begun`: cues heard in the clips that start before them."""
    def many(n, what):
        return f"{n} {what}{'s' if n > 1 else ''}"
    came = " and ".join(many(n, what) for n, what in ((res.overlays, "overlay"), (len(res.voice), "cue")) if n)
    left = " and ".join(many(n, what) for n, what in ((res.left, "overlay"), (res.cues, "cue")) if n)
    said = ([f"{came} came along"] if came else []) + ([f"{left} left out: there are too many"] if left else []) + \
        ([f"{many(begun, 'cue')} did not: {'they start' if begun > 1 else 'it starts'} in an earlier clip"] if begun else [])
    return (", ".join(said) + ".") if said else ""


class Workspace(Layout):
    def __init__(self, parent, model, post, on_open, formats=None):
        """post(fn): run fn on the Tk thread; on_open(): the user wants another video. `formats`: see `fmt`."""
        self.post, self.open_other = post, on_open
        self.t = 0.0                          # where the playhead is
        self._still_wish = 0                  # number of the newest wish for a still frame
        self._push_job = self._load_job = self._voice_job = None
        self._row = self._graph = self._speeds = None     # what the player has
        self._seq = model.seq                 # the clips `t` belongs to
        self._reading = 0                     # number of the newest look into other files
        self._stepped = 0.0                   # when the last frame step was made
        self.playing = False                  # what the player says
        self.each, self.only = model.audio, False     # Render page: a file per clip; only of the selected ones
        self._formats = {False: "mp4", True: "mp3"} if formats is None else formats      # the window's: it stays for the next file
        self.each_music = True                # and with the music that lies under it
        self.render_name = ""                 # what was typed there; "" = the usual name
        self.pictures = Pictures(post, lambda seq, t: grab_final(seq, t))
        super().__init__(parent, model, RenderJob(post, self._render_changed))
        self.live = LiveOverlay()
        self.embed = self.stage.embed
        self.embed.picture = not model.audio
        self.embed.on_playing = lambda on: post(lambda: self._playing(on))
        self.stage.on_drag = self._look
        self.player = TimelinePlayer(self.embed, self.after, self.after_cancel, self._player_at,
                                     log=lambda text: None, tag="Editor")
        self.mics = Mics(post, self._voice_changed)
        self.eleven = Eleven(model, post, self._voice_changed, self._ask_generate)
        self.cue_player = CuePlayer(self.embed, post, self._voice_changed)
        self.rec = Recording(model, post, self.after, self.after_cancel, self.cue_player, self._voice_changed)
        self.rec.on_lost = lambda: self.mics.want(again=True)
        self.waves = Waves(post, self.timeline.wave_ready, self.timeline.wave_progress)
        self.timeline.wave, self.timeline.making = self.waves.get, self.waves.making
        self.loudness = Loudness(post, model.measured, self._push_soon)
        self.music = MusicPlayer(self.embed, post, lambda text: self.toast(self.explain(text)), lambda: self.rec.busy,
                                 lambda: self.cue_player.holds_volume)
        src = model.source
        self.stage.set_video_size(src.width, src.height)
        self.timeline.set_fps(float(src.fps))
        model.on_change, model.on_select, model.on_saved = self._changed, self._selected, self.refresh_header
        model.on_outside = self._came_from_outside
        self.timeline.refresh()
        self._follow_waves()
        self.show_selected()
        self.t = self._on_frame(min(recent.position(src.path), max(model.total - 0.5, 0.0)))
        self.timeline.set_playhead(self.t)
        self._load_job = self.after(60, self._load_player)
        self.watch = Watch(post, self.after, self.after_cancel, self._files, self._files_changed,
                           sidecar_path(src.path, cs.EDIT), self._look_outside)

    @property
    def fmt(self) -> str:
        """What is written (core/formats.py), remembered for audio projects and for videos."""
        return self._formats[self.model.audio]

    @fmt.setter
    def fmt(self, name: str):
        self._formats[self.model.audio] = name

    # ---- player ----------------------------------------------------------------------------------------------
    def _load_player(self):
        self._load_job = None
        try:
            self.embed.start(("--video-rotate=no",))          # editor/preview.fit does it, per clip
        except OSError as exc:
            self.model.notices.append(f"The player could not be started. {self.explain(exc)}")      # stays until it is read
            self.page.sync()
            return
        self._push()
        self.player.start()
        (self.winfo_toplevel() if self.sound else self.embed.surface).focus_set()

    def _playing(self, on: bool):
        self.playing = on and bool(self.model.seq.items)
        if self.zen:
            self.zen.playing(self.playing)
        if self.sound:
            self.sound.playing(self.playing)

    def _look(self):
        if self.zen:
            self.zen.update()

    def _on_frame(self, t: float) -> float:
        fps = float(self.model.seq.fps)
        return max(round(t * fps), 0) / fps

    def _final(self, position: float) -> float:
        """What the player says -> final time, on a frame."""
        return self._on_frame(self.model.seq.from_player(position))

    def _seek_time(self, t: float) -> float:
        """Final time -> where the player goes; the end shows the last frame."""
        return self.model.seq.player_seek(min(t, max(self.model.total - self.model.frame, 0.0)))

    def _player_at(self, position):
        if position is None or self.moving or self.embed.loading or not self.model.seq.items:
            return
        self.t = self._final(position)
        self.timeline.set_playhead(self.t)

    def seek(self, t: float, final: bool = True):
        self.end_move()
        self._stepped = 0.0
        if self.cue_player.cue:
            self.cue_player.stop(back=False)
        self.t = self._on_frame(min(t, self.model.total))
        self.player.seek(self._seek_time(self.t), final)

    def with_playhead(self, do):
        """do(seconds): exact also while the video plays."""
        if self.timeline.playing and not self.moving and not self.embed.loading:
            self.embed.get_time_pos_async(lambda p: do(self.t if p is None or self.embed.loading else self._final(p)))
        else:
            do(self.t)

    def _make_graph(self) -> str:
        m = self.model
        if not m.seq.items or m.audio:
            return ""
        under = preview.under(m.spec, m.seq)
        try:
            graph = self.live.graph(cs.player_overlays(m.spec, m.seq), m.seq.player_length, under)
        except OSError as exc:                            # the pictures of the texts are written to the disk
            self.toast(f"The overlays cannot be shown: {self.explain(exc)}")
            graph = under
        return ",".join(x for x in (graph, st.player_fade(m.spec["style"], m.seq)) if x)

    def explain(self, error) -> str:
        return trouble.explain(error, os.path.dirname(self.model.video or ""))

    def _make_row(self) -> tuple[str, int]:
        try:
            return preview.row(self.model.seq, self.live.folder)
        except (RenderError, OSError) as exc:
            self.toast(f"The clips cannot be shown: {self.explain(exc)}")
            return "", 1

    def _push_soon(self):
        if self._push_job is None:
            self._push_job = self.after(PUSH_MS, self._push)

    def _push(self):
        """Gives the player what is new. Other clips are loaded together with their overlays and speeds."""
        if self._push_job is not None:
            self.after_cancel(self._push_job)
            self._push_job = None
        row, graph, speeds = self._make_row(), self._make_graph(), preview.speeds(self.model.spec, self.model.seq)
        now, (self._row, self._graph, self._speeds) = (self._row, self._graph, self._speeds), (row, graph, speeds)
        self._push_music()
        if row != now[0] or (self.embed.loading and (row, graph, speeds) != now):
            if self.cue_player.cue:
                self.cue_player.stop(back=False)          # its picture is not there any more
            at = self._seek_time(self.t)
            self.embed.show_clips(*row, graph, at, speeds)
            self.player.poller.jumped(at)                 # an answer that is on its way is about the old clips
            return
        if graph != now[1]:
            self.embed.set_video_filter(graph)
        if speeds != now[2]:
            self.embed.set_ranges(speeds)

    def _push_music(self):
        m = self.model
        files = {f["id"]: cs.real_path(m.video, f) for f in m.spec["music"]["files"]} if m.playlist.runs else {}
        self.music.update(m.video, used_folder(m, self.live.folder), m.playlist, m.seq, m.envelope, self.t,
                          [i for i in files if m.song_state.get(i) == "missing"], [i for i, p in files.items() if self.loudness.waiting(p)])

    def _follow(self):
        """After an edit the playhead stays on the picture it was on; when that is gone, where it was cut out."""
        old, new = self._seq, self.model.seq
        self._seq, here = new, old.at(self.t)
        if here is None or not new.items:
            self.t = 0.0 if not new.items else min(self.t, new.length)
        elif self.t < old.length:
            clip, at = here
            t = new.final(clip.id, at) if clip.id in new else None
            if t is None:                                # split or joined: the same picture in another clip
                t = next((x for p in new.items if p.clip.file == clip.file and (x := new.final(p.clip.id, at)) is not None
                          and abs(x - self.t) < 0.05), None)
            if t is None and clip.id in new:             # trimmed away: the edge
                t = new.seconds(new[clip.id])[0 if at < new[clip.id].clip.start else 1]
            elif t is None:                              # deleted
                t = old.seconds(old[clip.id])[0]
            self.t = t
        self.t = self._on_frame(min(self.t, new.length))
        self.timeline.set_playhead(self.t)

    # ---- Style --------------------------------------------------------------------------------------------------
    def pick_style(self, **values):
        """name, strength or brighter of the whole video. A new fade makes the picture black where the playhead may stand (it stands
        at the start after opening): then it moves out of there, so what was chosen is seen."""
        m = self.model
        before = st.fade_frames(m.spec["style"], m.seq.frames, m.seq.fps)
        if not m.set_style(**values) or before or self.playing:
            return
        n = st.fade_frames(m.spec["style"], m.seq.frames, m.seq.fps)
        at, last = round(self.t / m.frame), m.seq.frames - 1 - n
        if n and not n <= at <= last:
            self.seek((n if at < n else last) * m.frame)
            self.toast("It fades here, so the playhead moved a little.")

    def moment_of(self, clip_id: str = "") -> float:
        """Where the small pictures of the Styles come from: the playhead, or the middle of the clip when it is not in it."""
        m = self.model
        a, b = m.seq.seconds(m.seq[clip_id]) if clip_id in m.seq else (0.0, m.total)
        return self.t if a <= self.t < b else (a + b) / 2

    def want_pictures(self, t: float, strength: str, brighter: int, show):
        seq = self.model.seq
        here = seq.at(t)
        if here is not None:
            main = seq.media[cs.MAIN]
            self.pictures.want((seq.media[here[0].file].path, round(here[1], 3)), seq, t, strength, brighter, _full_range(main), show)

    # ---- the model changed -------------------------------------------------------------------------------------
    def _changed(self):
        self.timeline.refresh()
        if self.model.seq is not self._seq:
            self._follow()
        self._follow_waves()
        self.page.sync()
        self.refresh_header()
        if self._row is not None and self._make_row() != self._row:
            self._push()                                  # at once: until then the player's positions mean something else
        else:
            self._push_soon()
        self._sync_still()

    def _follow_waves(self):
        m = self.model
        self.waves.follow(m.video, [*(m.media[p.clip.file] for p in m.seq.items), *m.song_files], m.writable and not cs.is_default_edit(m.spec))
        self.loudness.want([(f, cs.real_path(m.video, f)) for f in m.unmeasured])

    def _files(self) -> tuple[set[str], set[str]]:
        m = self.model
        cues = {clip_path(c, m.spec["voice"], m.home) for c in m.rows("voice")}
        images = {os.path.abspath(fx["path"]) for fx in m.rows("overlay") if fx.get("path")}
        return {x.path for x in m.media.values()}, {p for p in cues | images | {s.path for s in m.song_files} if p}

    def _files_changed(self, gone: set[str], back: dict):
        self.model.files_changed(gone, back)
        names = sorted(os.path.basename(p) for p in gone)
        if names:
            self.toast(f"{names[0]}{f' and {len(names) - 1} more' if len(names) > 1 else ''} is gone: "
                       f"see {'the ! button beside Undo' if self.zen else 'the Project page (Esc)'}.")

    def _look_outside(self, stamp):
        """Another program (Claude) changed the edit's file. It waits for a moment in which nothing is being done; saving here
        takes it in too, so nothing is lost by waiting."""
        m = self.model
        if stamp is None or stamp == m._disk[0] or self.rec.busy or self.timeline.dragging or self.moving or m.save_state == "saving":
            return
        if focus_is_text(self) and time.monotonic() - m.changed_at < TYPING_S:
            return
        m.take_outside()

    def _came_from_outside(self, merged):
        """Short: in the smallest window there is room for about 55 letters."""
        if merged is None:
            self.toast("The changed edit file is unusable. Yours stays.")      # the other one is kept as .bak
            return
        n, kept = len(merged.cues), len(merged.kept)
        what = f"{n} cue{'s' if n != 1 else ''}{' and more' if merged.other else ''}" if n else "The edit was" if merged.other else ""
        said = [f"{what} updated from the file."] if what else []
        if kept or merged.kept_other:
            said.append(f"{kept} of yours kept." if kept else "Your changes were kept.")
        elif what:
            said.append("Ctrl+Z undoes it.")
        self.toast(" ".join(said))

    def _selected(self):
        self._sync_still()
        self.timeline.show_selection()
        self.show_selected()
        if self.zen and self.model.chosen:
            self.zen.picked()

    def add_here(self, track: str):
        self.with_playhead(lambda t: self.add_at(track, t))

    def add_at(self, track: str, t: float):
        if track == "overlay":
            self.popup_overlay(t)
        else:
            self._added(self.model.add(track, t))

    def add_overlay(self, kind: str):
        at, self._add_time = self._add_time, None
        fields = {}
        if kind == "image":
            path = self.ask_image()
            if not path:
                return
            fields["path"] = path

        def add(t):
            self._added(self.model.add("overlay", t, kind, **fields))
        self.with_playhead(add) if at is None else add(at)

    def _added(self, row_id):
        if row_id is None:
            self.toast("There is no room for a block at the end of the video.")

    def ask_image(self) -> str:
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="Image", filetypes=IMAGES)
        if path and image_size(path) is None:
            self.toast(f"{os.path.basename(path)} is not a picture that can be used.")
            return ""
        return path

    def mark(self, is_start: bool):
        key = self.model.selected
        if key is None:
            self._only_one_kind()
            return

        def do(t):
            if len(self.model.selected_on(key[0])) > 1:
                self.toast(f"Select only one {'clip' if key[0] == 'clips' else 'song'} for that.")
            elif self.model.selected == key and not self.model.mark(*key, is_start, t):
                self.toast({"voice": "A cue has only a Start.", "clips": "Go to a moment inside this clip first.",
                            "music": "Go to a moment inside this song first."}.get(
                    key[0], "Start must be before End."))
        self.with_playhead(do)

    def split(self):
        def do(t):
            if song:
                if not self.model.split_song(t):
                    self.toast("Go to a moment inside a song first.")
            elif not self.model.split(t):
                self.toast("Go to a moment inside a clip first." if self.model.seq.items else "There is no clip to split.")
        song = bool(self.model.selected_songs)        # S means the track something is selected on
        self.end_move()
        self.with_playhead(do)

    def delete_selected(self):
        if ("voice", self.rec.cue) in self.model.chosen and self.rec.busy:
            self.toast("Stop the recording first.")
        elif self.model.bunch:
            self.toast(self.model.delete_bunch())
        elif self.model.selected_clips:
            self.toast(self.model.delete_clips(self.model.selected_clips))
        elif self.model.selected_songs:
            self.model.delete_songs(self.model.selected_songs)
        elif self.model.selected:
            self.toast(self.model.delete(*self.model.selected))

    # ---- arranging clips --------------------------------------------------------------------------------------------
    def _only_one_kind(self) -> bool:
        if self.model.bunch:
            self.toast("That does not work for blocks of several kinds.")
        return not self.model.bunch

    def _have_clips(self) -> bool:
        if not self._only_one_kind():
            return False
        if not self.model.selected_clips:
            self.toast("Select a clip first.")
        return bool(self.model.selected_clips)

    def speed_clips(self, speed: float):
        if self.model.selected_songs:
            self.toast("Songs always play at 1x. Select a clip to change its speed.")
        elif self._have_clips():
            self.model.set_speed(self.model.selected_clips, speed)

    def nudge(self, step: int):
        what = "song" if self.model.selected_songs else "clip"
        if (what == "song" or self._have_clips()) and not self.model.nudge(step):
            self.toast(f"There is no {what} {'before' if step < 0 else 'after'} it.")

    def copy_clips(self):
        what = "songs" if self.model.selected_songs else "clips"
        if what == "songs" or self._have_clips():
            n = self.model.copy_clips()
            self.toast(f"{n} {what} copied. Ctrl+V puts them at the playhead." if n > 1 else "Copied. Ctrl+V puts it at the playhead.")

    def paste_clips(self):
        """The playhead goes behind them, so pasting again goes on from there."""
        if not self.model.can_paste:
            self.toast("Nothing is copied yet: select a clip and press Ctrl+C.")
            return

        def do(t):
            res = self.model.paste(t)
            if res.changed and self.model.selected_songs:
                span = self.model.span("music", res.ids[-1])
                there = span and span[0] < self.model.total
                if there:
                    self.seek(span[1])
                self.toast("" if there else "It lies behind the end of the video.")
            elif res.changed:
                self.seek(self.model.span("clips", res.ids[-1])[1])
                self.toast(went_along(res))
            else:
                self.toast("There are too many clips.")
        self.end_move()
        self.with_playhead(do)

    def copy_to_start(self):
        if not self._have_clips():
            return
        begun = self.model.speech_into(self.model.selected_clips)
        res = self.model.copy_to_start()
        if not res.changed:
            self.toast("There are too many clips.")
            return
        too_long = [w.message for w in self.model.warnings if w.track == "voice" and w.id in res.voice and w.kind in ("cue_over", "cue_overlap", "cue_long")]
        self.toast(" ".join(["Copied to the start.", *filter(None, [went_to_start(res, begun)]), *too_long[:1]]))

    def add_video(self, end: bool = False):
        """The whole of other files at the playhead (or behind everything), in the order of their names; they are trimmed there
        like every clip."""
        audio = self.model.audio
        if self._still_reading():
            return
        paths = by_name(filedialog.askopenfilenames(parent=self.winfo_toplevel(), title="Add audio" if audio else "Add videos",
                                                    filetypes=AUDIO if audio else VIDEOS))
        if paths:
            self._read(paths, lambda some: read_files(some, audio), lambda good, bad: self._insert(good, bad, end))

    def _insert(self, ms, bad, end: bool):
        def do(t):
            res = self.model.insert(ms, t)
            if res.changed:
                self.seek(self.model.span("clips", res.ids[0])[0])
                added = f"{theme.short_name(ms[0].path)} added" if len(ms) == 1 else f"{len(ms)} {'audio files' if self.model.audio else 'videos'} added"
                quiet = [os.path.basename(m.path) for m in ms if not m.has_audio]
                self.toast(" ".join([*bad[:1], f"{added} at {theme.clock(self.model.span('clips', res.ids[0])[0])}.", *([f"{quiet[0]} has no sound."] if len(quiet) == 1 else
                                                 [f"{len(quiet)} of them have no sound."] if quiet else [])]))
            else:
                self.toast("There are too many clips.")
        if not ms:
            self.toast(bad[0])
            return
        self.end_move()
        do(self.model.total) if end else self.with_playhead(do)

    # ---- songs ------------------------------------------------------------------------------------------------------
    def add_audio(self):
        """Songs behind the others, in the order of their names."""
        if self._still_reading():
            return
        if not self.model.seq.items:
            self.toast("There is no clip to put music under.")
            return
        paths = by_name(filedialog.askopenfilenames(parent=self.winfo_toplevel(), title="Add songs", filetypes=SONGS))
        if paths:
            self._read(paths, read_songs, self._songs_read)

    def _songs_read(self, songs: list[dict], bad: list[str]):
        m = self.model
        first = not m.rows("music")
        if not songs or not m.add_songs(songs).changed:
            self.toast(bad[0] if bad else "There are too many songs.")
            return
        late, n = len(m.unheard_songs), len(songs)
        said = bad[:1] or [f"{n} song{'s' if n > 1 else ''} added" + (
            f", {late} behind the end of the video." if late else " as background music." if first and m.spec["music"]["mode"] == "back" else ".")]
        if len(bad) > 1:
            said.append(f"{len(bad) - 1} more cannot be used.")
        if first:
            self.show_music()                         # there the first choice is made: music first, or background
        self.toast(" ".join(said))

    def _choose_song(self, file_id: str):
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="Choose the file again", filetypes=SONGS)
        if path:
            self._read_song(file_id, os.path.normpath(path))

    def _read_song(self, file_id: str, path: str):
        """Another file for a song, or the same one that changed."""
        if not self._still_reading():
            self._read([path], read_songs, lambda good, bad: self.model.relink_song(file_id, good[0]) if good else self.toast(bad[0]))

    def join(self, ms, bad):
        """Files opened together with this one stand behind it, unless it has an edit already: opening it again must not add
        them twice."""
        m, n = self.model, len(ms) + len(bad)
        if not cs.is_default_edit(m.spec):
            m.notices.append(f"{os.path.basename(m.video)} was edited before, so the other {'file was' if n == 1 else f'{n} files were'} not "
                             f"added. “Add {'audio' if m.audio else 'videos'} at the end…” does that.")
        else:
            m.notices += bad
            if ms and m.insert(ms, m.total).changed:
                m.select(None)
                self.toast(f"{len(ms) + 1} audio files, one after another." if m.audio else f"{len(ms) + 1} videos, one after another. Size and frame rate are those of {os.path.basename(m.video)}.")
        self.page.sync()

    def undo(self):
        self.page.commit()
        self.model.undo()

    def redo(self):
        self.page.commit()
        self.model.redo()

    def drop_notices(self):
        self.model.notices = []
        self.page.sync()

    # ---- voice --------------------------------------------------------------------------------------------------------
    def _voice_changed(self):
        """Later, once: it may be called while a page is being built or from one of its buttons."""
        if self._voice_job is None:
            self._voice_job = self.after_idle(self._show_voice)

    def _show_voice(self):
        self._voice_job = None
        if self.page is not None:                  # else one is being built, and shows the newest state by itself
            self.page.sync()
        self.show_recording()

    def show_recording(self):
        """In the header, because the user may look at another page meanwhile."""
        if self.rec.busy:
            text = {"count": f"● {self.rec.count}", "rec": f"■ Stop  {self.rec.seconds:.0f} s", "finish": "Finishing…"}[self.rec.state]
            self.rec_button.configure(text=text, state="normal" if self.rec.active else "disabled", text_color=theme.REC)
            if not self.rec_button.winfo_manager():
                self.rec_button.pack(side="left", padx=8)
        elif self.rec_button.winfo_manager():
            self.rec_button.pack_forget()

    def stop_recording(self):
        self.rec.stop()

    @property
    def cue_id(self) -> str:
        return self.model.selected[1] if self.model.selected and self.model.selected[0] == "voice" else ""

    def _cue_start(self, cue_id: str) -> float | None:
        return cs.cue_start(self.model.row("voice", cue_id), self.model.seq)

    def step_cue(self, n: int):
        """Ctrl+Up / Down and the buttons beside "Cue 8": the cue before / after, and the playhead at its start."""
        if self.rec.busy:
            self.toast("Stop the recording first.")
            return
        typing, cid = focus_is_text(self), self.model.cue_beside(self.cue_id, n, self.t)
        if cid is None:
            self.toast(("There is no cue before it." if n < 0 else "There is no cue after it.") if self.model.rows("voice") else
                       "There are no cues yet.")
            return
        self.show_block("voice", cid)
        self.go_cue(cid)
        if typing or isinstance(self.page, ScriptPage):
            self.page.edit(cid)

    def go_cue(self, cue_id: str):
        """The playhead at its start; one without a place leaves it where it is."""
        start = self._cue_start(cue_id)
        if start is not None:
            self.seek(start)

    def record(self):
        cid = self.cue_id
        if not cid or self.rec.busy:
            return
        self.end_move()
        self.cue_player.stop()
        self.page.commit()
        if self.mics.names and self.mics.wanted and not self.mics.ready:
            self.toast(f"“{self.mics.wanted}” was not found. Plug it in and try again, or choose another microphone.")
            self.mics.want(again=True)               # it may be back
            return
        start = self._cue_start(cid)
        why = self.rec.start(cid, self.mics.ready, self._seek_time(self.t if start is None else start))
        if why:
            self.toast(why)

    def record_key(self):
        if self.rec.busy:
            self.rec.stop()
        elif self.cue_id and self.model.spec["voice"]["engine"] == "recorded":
            self.record()

    def toggle_cue(self):
        """The selected cue, heard with its picture."""
        cid, m = self.cue_id, self.model
        if self.cue_player.cue:
            self.cue_player.stop()
        elif cid and not self.rec.busy:
            self.end_move()
            start, path = self._cue_start(cid), clip_path(m.row("voice", cid), m.spec["voice"], m.home)
            if start is None:
                self.toast("This cue has no place in the video. Move it to the playhead first.")
            elif path and os.path.isfile(path):
                self.cue_player.play(cid, path, self._seek_time(start), m.spec["original"] != "keep")

    def generate(self, cue_id: str = ""):
        self.page.commit()
        self.eleven.generate(cue_id or self.cue_id)

    def _ask_generate(self, text: str) -> bool:
        return messagebox.askyesno("Generate", text, parent=self.winfo_toplevel())

    def fix(self, w):
        """The button of a warning. What takes time or credits is done here, the rest by the model."""
        if w.kind == "leftover":
            self.rec.recover(w.id)
        elif w.fix == "Generate again":
            self.show_block(w.track, w.id)               # its progress and its problems are shown there
            self.generate(w.id)
        elif w.kind == "file_missing":
            self._choose_file(w.value)
        elif w.kind == "song_missing":
            self._choose_song(w.value)
        elif w.kind == "song_changed":
            row = next(f for f in self.model.spec["music"]["files"] if f["id"] == w.value)
            self._read_song(w.value, cs.real_path(self.model.video, row))
        else:
            self.with_playhead(lambda t: self.model.fix(w, t))

    def _choose_file(self, file_id: str):
        """Another place or name for a file of the edit that is gone."""
        def found(m):
            if any(f["id"] == file_id for f in self.model.spec["files"]):
                self.model.relink(file_id, m)
        self._ask_video("Choose the file again", found)

    def _ask_video(self, title: str, use):
        """use(media) when the file can be read; that is found out in a thread."""
        audio = self.model.audio
        if self._still_reading():
            return
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), title=title, filetypes=AUDIO if audio else VIDEOS)
        if path:
            self._read([os.path.normpath(path)], lambda some: read_files(some, audio),
                       lambda good, bad: use(good[0]) if good else self.toast(bad[0]))

    def _still_reading(self) -> bool:
        if "add" in self._waits:
            self.toast("One moment: the files chosen before are still being read.")
        return "add" in self._waits

    def _read(self, paths: list[str], look, use):
        """use(good, bad) with what look([path]) gives for all of them: look in a thread, use here, if the same video is still open.
        Meanwhile it is shown which file is being read."""
        self._reading += 1
        n = self._reading

        def show(i):
            if n == self._reading:
                self.wait_for("add", f"Reading {theme.short_name(paths[i])}…" + (f"  ({i + 1} of {len(paths)})" if len(paths) > 1 else ""))

        def done(good, bad):
            if n == self._reading:
                self.wait_for("add")
                use(good, bad)

        def work():
            good, bad = [], []
            for i, path in enumerate(paths):
                if i:
                    self.post(lambda i=i: show(i))
                try:
                    some, not_these = look([path])
                except Exception as exc:                     # noqa: BLE001 - never stay on "Reading"
                    some, not_these = [], [f"{os.path.basename(path)} cannot be used: {str(exc) or type(exc).__name__}"]
                good, bad = good + some, bad + not_these
            self.post(lambda: done(good, bad))
        show(0)
        self.update_idletasks()                              # seen at once, also when the dialog has just closed
        threading.Thread(target=work, daemon=True).start()

    def discard(self, w):
        self.rec.discard(w.id)

    # ---- moving an overlay -----------------------------------------------------------------------------------------
    def toggle_move(self):
        if self.moving:
            self.end_move()
            return
        key, seq = self.model.selected, self.model.seq
        fx = self.model.current
        if not key or key[0] != "overlay" or effect_size(fx) is None:
            self.toast("This overlay is not complete yet.")
            return
        span = self.model.span(*key)
        if span is None:
            self.toast("This overlay lies in a part that is trimmed away.")
            return
        t = self._on_frame(self.t if active(fx, self.t, seq) else span[0])
        self.player.goto(self._seek_time(t))      # pauses it too
        self.t = t
        self.timeline.set_playhead(t)
        self._still_wish += 1
        wish = self._still_wish
        look, full = st.clip_colors(self.model.spec["style"], seq.at(t)[0].style, _full_range(seq.media[cs.MAIN])), _full_range(seq.media[cs.MAIN])
        self.toast("Loading the picture…")

        def work():
            try:
                img = grab_final(seq, t)
                if img is not None and look:
                    img = dress(img, [look], full)[0]
            except (OSError, ValueError):
                img = None
            self.post(lambda: self._show_still(wish, img, t, seq))
        threading.Thread(target=work, daemon=True).start()

    def _show_still(self, wish: int, img, t: float, seq):
        if wish != self._still_wish or not (self.model.selected and self.model.selected[0] == "overlay"):
            return
        if seq is not self.model.seq and seq.items != self.model.seq.items:
            return                                    # other clips meanwhile
        if img is None:
            self.toast("This frame of the video could not be read.")
            return
        self.toast("")
        self.moving = True
        m = self.model
        self.stage.show_still(Still(img, t, m.source.width, m.seq), m.spec["overlay"], m.selected[1])
        self.page.sync()
        self._look()

    def _sync_still(self):
        if not self.moving:
            return
        m = self.model
        still, same = self.stage.still, self.stage.still.seq.items == m.seq.items
        still.seq = m.seq
        if same and m.selected and m.selected[0] == "overlay" and active(m.current, still.seconds, m.seq):
            self.stage.update_still(m.spec["overlay"], m.selected[1])
        else:
            self.end_move()

    def end_move(self):
        self._still_wish += 1
        if self.moving:
            self.moving = False
            self.stage.hide_still()
            self._push()
            self.page.sync()
            self._look()

    def placed(self, box: dict):
        if self.model.selected and self.model.selected[0] == "overlay":
            self.model.place(self.model.selected[1], **box)

    def picked(self, x: float, y: float):
        """A click beside the box: the topmost other overlay there."""
        m = self.model
        for fx in reversed(m.spec["overlay"]):
            size = effect_size(fx) if active(fx, self.stage.still.seconds, m.seq) else None
            if size and 0 <= x - int(fx["x"]) <= size[0] and 0 <= y - int(fx["y"]) <= size[1]:
                m.select("overlay", fx["id"])
                return

    # ---- keys (window.py calls these) ----------------------------------------------------------------------------------
    def play_pause(self):
        self.end_move()
        self._stepped = 0.0
        if self.cue_player.cue:
            self.cue_player.stop()
            return
        self.embed.toggle_pause()

    def step(self, seconds: float):
        self.end_move()
        self._stepped = 0.0
        if self.cue_player.cue:
            self.cue_player.stop(back=False)

        def go(t):
            self.t = self._on_frame(min(max(t + seconds, 0.0), max(self.model.total - self.model.frame, 0.0)))
            self.player.poller.jumped(self._seek_time(self.t))
            self.embed.seek_on(self._seek_time(self.t))
        self.with_playhead(go)

    def step_frame(self, n: int):
        """, and . : one frame of the finished video back / on, paused. Held down, the player shows as many as it can."""
        self.end_move()
        if self.cue_player.cue:
            self.cue_player.stop(back=False)

        def go(t):
            self.t = self._on_frame(min(max(t + n * self.model.frame, 0.0), max(self.model.total - self.model.frame, 0.0)))
            self._stepped = time.monotonic()
            self.player.seek(self._seek_time(self.t), False)
        if time.monotonic() - self._stepped < STEPS_S:       # the player may still be at an earlier step
            go(self.t)
        else:
            self.with_playhead(go)

    def go_start(self):
        self.seek(0.0)

    def go_end(self):
        self.seek(max(self.model.total - self.model.frame, 0.0))

    def escape(self):
        if self.timeline.cancel_drag():
            return
        if self.moving:
            self.end_move()
        elif isinstance(self.page, ScriptPage):
            self.page.close()
        elif self.zen and not self.model.chosen and not self.zen.opened:
            self.set_zen(False)
        else:
            self.model.select(None)
            self.show_selected()

    # ---- render -----------------------------------------------------------------------------------------------------------
    def render_output(self, quality: str = "full") -> str:
        return named_output(self.model.video, self.render_name, quality, self.fmt)

    def render_name_problem(self) -> str:
        """Why the typed name cannot be used. A file of this edit is never written over."""
        def key(path):
            return os.path.normcase(os.path.abspath(path))
        used = {key(p) for p in (self.model.video, *(x.path for x in self.model.media.values()))}
        return name_problem(self.render_name) or (
            f"This is the name of {'an audio file' if self.model.audio else 'a video'} that is used in the edit. Choose another one."
            if {key(self.render_output(q)) for q in ("full", "draft")} & used else "")

    def start_render(self, quality: str = "full", clips: list[str] | None = None):
        if self.rec.busy:
            self.toast("Stop the recording first.")
            return
        self.page.commit()
        problem = self.render_name_problem() if clips is None else ""
        if problem:
            self.toast(problem)
            return
        self.model.save_now()
        self.job.start(self.model.video, self.model.spec, quality, clips, self.render_output(quality) if self.render_name else "",
                       self.each_music, self.fmt)

    def _render_changed(self):
        self.page.sync() if self.showing_render else None
        self.refresh_header()
        if not self.showing_render and self.job.state in ("done", "failed"):
            self.toast(f"The {'render' if self.job.quality == 'full' else 'draft'} " + ("is finished." if self.job.state == "done" else "failed."))

    def play_result(self):
        try:
            play(self.job.result.output)
        except OSError as exc:
            self.toast(f"The player could not be started: {exc}")

    def open_result_folder(self):
        res = self.job.result
        show_in_folder(res.outputs[0] if res.outputs else res.output)

    # ---- file ---------------------------------------------------------------------------------------------------------------
    def open_location(self):
        show_in_folder(self.model.video)

    def save_again(self):
        self.model.save_now()

    def can_leave(self) -> bool:
        """Everything saved and no render left behind; False = the user wants to stay."""
        top = self.winfo_toplevel()
        self.page.commit()
        if self.rec.active and not messagebox.askyesno("Recording", "A cue is being recorded. Stop and keep what was said so far?",
                                                       parent=top):
            return False
        self.rec.settle()
        if self.job.running:
            if not messagebox.askyesno("Rendering", f"The {self.model.thing} is still being rendered. Stop it?", parent=top):
                return False
            self.job.stop_and_wait()
        if not self.model.save_now():
            return messagebox.askyesno("Not saved", f"The last changes could not be saved beside the {self.model.thing}. Leave anyway "
                                                    "and lose them?", icon="warning", parent=top)
        return True

    def leave(self):
        """After can_leave()."""
        if self.zen:                               # the window stays as it is: the next video goes on in zen mode
            self.zen.close()
        self.zen_tip.hide()
        self._still_wish += 1
        self._reading += 1
        for job in (self._push_job, self._load_job, self._toast_job, self._voice_job):
            if job is not None:
                self.after_cancel(job)
        self.job.on_change = lambda: None
        self.eleven.closed = True
        self.cue_player.close()
        self.waves.close()
        self.pictures.close()
        self.loudness.close()
        self.watch.close()
        self.player.stop()
        self.music.close()
        if self.music.track is not None and self.model.writable:       # pieces that nothing plays any more
            mr.tidy(self.model.video, self.music.names, time.time())
        recent.remember(self.model.video, self.t)
        self.model.on_change = self.model.on_select = self.model.on_saved = lambda: None
        self.model.close()
        self.embed.stop()
        self.live.close()
        self.destroy()


def show_in_folder(path: str):
    try:
        if os.path.exists(path):
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        else:
            os.startfile(os.path.dirname(path))
    except (OSError, tk.TclError):
        pass
