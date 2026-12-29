"""The music in the preview: a second mpv without a window plays the pieces of the Music track (core/music.py) and follows the picture on
final time. No tkinter.

Two threads, started by the first song. One makes the pieces that are missing, those at the playhead first. The other looks at both
players 30 times a second: the picture leads, always. What was heard before goes on until the pieces around the playhead are there;
places whose piece is not there yet are silent. Measured in phases A and C (memory `vfast-editor-music.md`)."""
import json
import os
import subprocess
import sys
import threading
import time

from core import music as mu
from core import music_render as mr
from core.edit_render import RenderError
from core.mpv_ipc import Connection
from core.paths import ffmpeg_path, mpv_path

_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_QUIETLY = _NOWIN | (subprocess.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 0)      # the picture comes first
_popen = subprocess.Popen

# Where a sped-up part ends the picture stands still for 0.2-0.7 s. True: the music waits with it. False: it goes on, and is put right
# afterwards when it is more than FAR away.
WAITS_WITH_PICTURE = True
SHORT_HALT = 0.8          # s: longest halt the music plays through when it does not wait

TICK = 0.03
AHEAD = 10.0              # s behind the playhead whose pieces must be there before a changed track is played
OFF, FAR = 0.15, 1.0      # s: seek before starting / while playing
SLOW, NEAR, TRIM = 0.06, 0.02, 0.01     # s off (middle of 25 looks) at which the speed is changed by TRIM, and until when
START_LEAD, SEEK_LEAD = 0.04, 0.06      # s: what starting and a seek while playing take
OPTIONS = ("--no-config", "--no-video", "--force-window=no", "--really-quiet", "--idle=yes", "--pause", "--keep-open=yes", "--audio-buffer=0.05",
           "--audio-pitch-correction=no", "--hr-seek=yes", "--volume-max=1000", "--volume=0")


class Track:
    """What is to be heard, as it was at one moment."""

    def __init__(self, row, video, folder, seq, points, gone=frozenset(), waiting=frozenset()):
        """gone: song files that are not there; waiting: those whose loudness is being measured."""
        self.row, self.video, self.folder, self.seq, self.points = row, video, folder, seq, points
        self.gone, self.waiting = gone, waiting
        self.ready: set[str] = set()              # names of the pieces that are there
        self.failed: set[str] = set()
        self.looked = False                       # `ready` was found out

    def path(self, p) -> str:
        return os.path.join(self.folder, p.name)

    def hopeless(self, p) -> bool:
        return p.name not in self.ready and (p.name in self.failed or any(x.file in self.gone for x in p.layers))

    def near(self, t: float) -> list:
        a, b = t * mu.RATE, (t + AHEAD) * mu.RATE
        return [p for p in self.row if p.start < b and p.start + p.n > a]

    def missing(self, t: float) -> list:
        """What can be made now, in the order in which it is needed."""
        todo = [p for p in self.row if p.layers and p.name not in self.ready and not self.hopeless(p) and not any(x.file in self.waiting for x in p.layers)]
        at = t * mu.RATE
        return [p for p in todo if p.start + p.n > at] + [p for p in todo if p.start + p.n <= at]

    def edl(self) -> str:
        return mu.edl_with_gaps(self.row, self.folder, self.ready)


class MusicPlayer:
    def __init__(self, embed, post, on_problem=lambda text: None, silent=lambda: False, held=lambda: False):
        """silent(): no music now (a take is being recorded); held(): the volume of the picture's player is not the user's now
        (editor/cue_player.py). Both are asked from a thread."""
        self.embed, self._post, self._problem, self._silent, self._held = embed, post, on_problem, silent, held
        self.track: Track | None = None
        self.trace = None                         # a list: (clock, final second, seconds off, both play) of every look, for tests
        self._row_of = None                       # (playlist, its row)
        self._at = 0.0
        self._closed = False
        self._more, self._go = threading.Event(), threading.Event()
        self._threads: list[threading.Thread] = []
        self._making, self._maker = "", None      # the piece ffmpeg works on
        self._told: set[str] = set()
        self.proc = None
        self.playing = False                      # the music is running

    # ---- Tk thread -------------------------------------------------------------------------------------------------------
    def update(self, video: str, folder: str, playlist, seq, points, at: float, gone=(), waiting=()):
        """After every change of the edit. The newest one wins."""
        if self._row_of is None or self._row_of[0] is not playlist:
            self._row_of = playlist, mu.pieces(playlist) if playlist.runs else []
        row, old = self._row_of[1], self.track
        if not row and old is None:
            return
        new = Track(row, video, folder, seq, points, frozenset(gone), frozenset(waiting))
        if old is not None and old.row is row and old.folder == folder and (old.gone, old.waiting) == (new.gone, new.waiting):
            new.ready, new.failed, new.looked = old.ready, old.failed, old.looked           # only the clips, the ducking or a speed
        self.track, self._at = new, at
        making, proc = self._making, self._maker
        if making and proc is not None and making not in {p.name for p in row}:
            _end(proc)
        self._more.set()
        self._go.set()
        if row and not self._threads:
            self._threads = [threading.Thread(target=f, daemon=True) for f in (self._make, self._follow)]
            for t in self._threads:
                t.start()

    @property
    def names(self) -> list:
        return self.track.row if self.track else []

    def close(self):
        self._closed = True
        self._more.set()
        self._go.set()
        _end(self._maker)
        for t in self._threads:
            t.join(2.0)
        _end(self.proc)

    # ---- thread 1: the pieces ----------------------------------------------------------------------------------------------
    def _make(self):
        while not self._closed:
            self._more.clear()
            track = self.track
            if not track.looked:
                # the time of a used piece is set to now, so that a render that is running does not clear it away (music_render.tidy)
                for p in {p.name: p for p in track.row}.values():
                    try:
                        os.utime(track.path(p))
                        track.ready.add(p.name)
                    except OSError:
                        pass
                try:
                    self._piece(track, mu.GAP)
                except (RenderError, OSError) as exc:
                    self._tell(str(exc))
                track.looked = True
            todo = track.missing(self._at)
            if not todo or track is not self.track:
                if track is self.track:
                    self._more.wait()
                continue
            p = todo[0]
            try:
                self._piece(track, p)
                track.ready.add(p.name)
            except (RenderError, OSError) as exc:
                if not self._closed and p.name in {x.name for x in self.track.row}:         # else it was ended because nobody wants it now
                    track.failed.add(p.name)
                    self._tell(str(exc))

    def _piece(self, track: Track, p):
        self._making = p.name
        try:
            mr.make([p], track.video, self._ffmpeg, folder=track.folder)
        finally:
            self._making = ""

    def _ffmpeg(self, args: list[str]):
        if self._closed:
            raise RenderError("closed")
        proc = self._maker = _popen([ffmpeg_path(), "-v", "error", "-nostdin", "-y", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=_QUIETLY)
        if self._closed:
            _end(proc)
        said = proc.communicate()[1]
        self._maker = None
        if proc.returncode:
            raise RenderError(f"the music cannot be made: {said.strip()[-300:]}")

    def _tell(self, text: str):
        if text not in self._told:
            self._told.add(text)
            self._post(lambda: None if self._closed else self._problem(text))

    # ---- thread 2: following ---------------------------------------------------------------------------------------------------
    def _follow(self):
        tries = 0
        while not self._closed and tries < 4:                  # a player that ended by itself is started again, but not for ever
            if not self.track.row:
                self._go.clear()
                if not self.track.row and not self._closed:
                    self._go.wait()
                continue
            tries += 1
            picture = music = None
            try:
                if not self._wait_for(lambda: self.embed.pipe_name and self.embed.is_running()):
                    continue
                name = rf"\\.\pipe\vfast-music-{os.getpid()}-{id(self)}-{time.monotonic_ns()}"
                self.proc = _popen([mpv_path(), *OPTIONS, f"--input-ipc-server={name}"], creationflags=_NOWIN, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                picture, music = Connection(self.embed.pipe_name), Connection(name)
                for c in (picture, music):
                    c.ask("disable_event", "all")
                _Following(self, picture, music).run()
            except (OSError, ValueError):
                time.sleep(0.2)
            finally:
                self.playing = False
                for c in (picture, music):
                    if c is not None:
                        c.close()
                _end(self.proc)
                self.proc = None

    def _wait_for(self, what, seconds: float = 10.0) -> bool:
        end = time.monotonic() + seconds
        while not self._closed and time.monotonic() < end:
            if what():
                return True
            time.sleep(0.05)
        return False


class _Following:
    """One run of the music's mpv."""

    def __init__(self, owner: MusicPlayer, picture, music):
        self.o, self.picture, self.music = owner, picture, music
        self.speed, self.volume, self.recent = 1.0, 0.0, []
        self.last_seek = self.last_run = -9.0
        self.waits = None                         # where it was sent to wait
        self.took = 0.3                           # s: loading a row, the last time; it starts that far ahead of a picture that plays
        self.track, self.text, self.had = None, "", frozenset()           # what is loaded: from which track, and with which pieces
        self.user, self.user_at = None, -9.0                               # the volume the user set, and when it was asked for

    def run(self):
        o = self.o
        while not o._closed and o.track.row:
            began = time.perf_counter()
            self.look(began, o.track)
            time.sleep(max(TICK - (time.perf_counter() - began), 0.002))

    def halt(self):
        if self.o.playing:
            self.music.set("pause", True)
            self.o.playing = False

    def look(self, now: float, track: Track):
        o, pic = self.o, self.picture
        pos = None if o.embed.loading else pic.get("time-pos")
        t1 = time.perf_counter()
        if pos is None:
            self.halt()
            self.load_if_due(track, o._at, False)
            return
        paused, seeking = pic.get("pause") is not False, pic.get("seeking") is not False
        run = not paused and not seeking and not pic.get("eof-reached") and not o._silent()
        want = o._at = track.seq.from_player(pos)
        if self.load_if_due(track, want, run) or not self.text:
            return
        at = self.music.get("audio-pts")
        at = self.music.get("time-pos") if at is None else at
        if at is None:
            return
        off = at - (time.perf_counter() - t1 if o.playing else 0.0) - want
        if o.trace is not None:
            o.trace.append((t1, want, off, run and o.playing))
        self.set_volume(track, want, now)
        if run:
            self.last_run = now
        if not run:
            if not WAITS_WITH_PICTURE and not paused and not o._silent() and now - self.last_run < SHORT_HALT:
                return
            self.halt()
            if abs(off) > NEAR and not seeking and want != self.waits:         # it waits at the right place; asked once for each
                self.waits = want
                self.music.ask("seek", want, "absolute+exact")
                time.sleep(0.08)
        elif not o.playing:
            self.waits = None
            if abs(off) > OFF:
                self.music.ask("seek", want + START_LEAD, "absolute+exact")
            self.set_speed(1.0)
            self.music.set("pause", False)
            o.playing, self.recent = True, []
        elif abs(off) > FAR or (abs(off) > OFF and self.stays_off(track, want)):
            if now - self.last_seek > 0.6:
                self.music.ask("seek", want + SEEK_LEAD, "absolute+exact")
                self.last_seek, self.recent = now, []
        else:
            self.recent = (self.recent + [off])[-25:]                          # the picture moves in steps: the middle of about 1 s
            if len(self.recent) == 25:
                mid = sorted(self.recent)[12]
                self.set_speed(1.0 if abs(mid) < (SLOW if self.speed == 1 else NEAR) else 1 - TRIM if mid > 0 else 1 + TRIM)

    def stays_off(self, track: Track, t: float) -> bool:
        """More than OFF for about a second, where the clips run at 1x: 1 % of speed would need half a minute for that. In a sped-up clip
        nobody can tell, and the picture comes and goes there: it is left alone."""
        if len(self.recent) < 25 or abs(sorted(self.recent)[12]) < OFF:
            return False
        here = track.seq.at(t)
        return here is None or here[0].speed == 1

    def set_speed(self, x: float):
        if x != self.speed:
            self.music.set("speed", x)
            self.speed = x

    # ---- volume ---------------------------------------------------------------------------------------------------------
    def set_volume(self, track: Track, t: float, now: float):
        """The ducking, and what the user chose in the player (mpv's volume is cubic: 60 dB for a factor of 10)."""
        if now - self.user_at > 0.15 and not self.o._held():
            self.user_at = now
            pic = self.picture
            ours = pic.get("user-data/vfast/muting")                           # vfast_clips.lua mutes sped-up clips: that is not the user
            muted, level = pic.get("mute"), pic.get("volume")
            ours = ours or pic.get("user-data/vfast/muting")
            if level is not None and not self.o._held():
                self.user = 0.0 if muted and not ours else level
        v = (self.user or 0.0) * 10 ** (mu.level_at(track.points, t) / 60)
        if abs(v - self.volume) > 0.1:
            self.music.set("volume", v)
            self.volume = v

    # ---- another row ------------------------------------------------------------------------------------------------------
    def load_if_due(self, track: Track, t: float, run: bool) -> bool:
        """True = a new row was loaded."""
        if not track.looked:
            return False
        ready = frozenset(track.ready)
        same = self.track is not None and self.track.row is track.row and self.track.folder == track.folder
        if same and ready == self.had:
            return False
        near = [p for p in track.near(t) if p.layers]
        if same:
            whole = all(p.name in ready or track.hopeless(p) for p in track.row if p.layers)
            if not any(p.name in ready and p.name not in self.had for p in near) and (run or not whole):
                return False                                       # nobody would hear a difference, only the gap
        elif not all(p.name in ready or track.hopeless(p) for p in near):
            return False
        text = track.edl()
        self.track, self.had = track, ready
        if text == self.text or not text:
            return False
        self.halt()
        if not all(os.path.isfile(track.path(p)) for p in track.row if p.name in ready) or not os.path.isfile(track.path(mu.GAP)):
            track.ready.clear()                                    # somebody cleared the folder: they are made again
            track.looked = False
            self.track, self.text = None, ""
            self.o._more.set()
            return False
        self.text, self.waits = text, None
        self.set_speed(1.0)
        self.music.ask("loadfile", text, "replace", -1, {"start": f"{t + (self.took if run else 0.0):.6f}"})
        began = time.monotonic()
        end = began + 3.0
        while time.monotonic() < end and not self.o._closed:
            time.sleep(0.01)
            if self.music.get("path") == text and self.music.get("time-pos") is not None and self.music.get("seeking") is False:
                self.took = min(time.monotonic() - began + TICK, 1.0)
                break
        return True


def _end(proc):
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(1.5)
        except (OSError, subprocess.TimeoutExpired):
            pass


def used_folder(model, spare: str) -> str:
    """Where the pieces are kept: beside the video, or in `spare` when nothing can be written there."""
    return mr.folder_of(model.video) if model.writable else os.path.join(spare, "music")
