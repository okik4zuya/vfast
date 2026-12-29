"""Hear one cue with its picture. The voice plays in a second mpv without a window, because speech always runs at normal
speed while the embedded player plays some clips faster. Also the silent picture while a take is being recorded. Seconds here are
player time (core/sequence.py).

The original sound is silenced with `volume`, not `mute`: assets/mpv/vfast_clips.lua uses mute for the sped-up clips and
would switch the sound on again when it leaves one. Its track is switched off as well: sound that is already prepared (0.2 s)
delays every change of speed, which put the picture 0.5 s ahead after a speed-up."""
import os
import subprocess
import sys
import threading
import time

from core.mpv_ipc import query_property, send_command
from core.vo_record import play_command

_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_popen = subprocess.Popen
READY = 4.0               # s: longest wait for the players to be ready


class CuePlayer:
    def __init__(self, embed, post, on_change):
        """on_change(): `cue` / `active` changed."""
        self.embed, self._post, self._changed = embed, post, on_change
        self.cue = ""                    # the cue being heard
        self.active = False              # this object drives the embedded player
        self._run = 0
        self._thread = None
        self._voice = None
        self._go = threading.Event()
        self._back = True                # to the start of the cue when it ends

    @property
    def holds_volume(self) -> bool:
        """The player's volume may be the 0 set here, also for a moment after the end."""
        return self.active or (self._thread is not None and self._thread.is_alive())

    # ---- Tk thread ------------------------------------------------------------------------------------------------
    def play(self, cue_id: str, path: str, start: float, silent: bool):
        """start: player seconds; silent: the original sound is off."""
        self._begin(cue_id, path, start, silent)
        self._go.set()

    def hush(self, start: float):
        """The picture waits at `start`, silent, until roll()."""
        self._begin("", None, start, True)

    def roll(self):
        self._go.set()

    def _begin(self, cue_id, path, start, silent):
        self._run += 1
        self._back = True
        self.cue, self.active, self._go = cue_id, True, threading.Event()
        self._changed()
        self._thread = threading.Thread(target=self._work, daemon=True,
                                        args=(self._run, self._thread, self._go, path, start, silent))
        self._thread.start()

    def stop(self, back: bool = True):
        """back: the picture returns to where it started."""
        if self.active:
            self._back = back
            self._run += 1
            self._go.set()
            self._over()

    def close(self):
        self._run += 1
        self._go.set()
        self._changed = lambda: None
        self._end_voice(self._voice)
        if self._thread is not None:
            self._thread.join(2.0)

    def _over(self):
        self.cue, self.active = "", False
        self._changed()

    # ---- worker ------------------------------------------------------------------------------------------------------
    def _work(self, run, before, go, path, start, silent):
        if before is not None:
            before.join()                            # it puts the volume back first
        pipe, player = self.embed.pipe_name, self.embed.proc

        def alive():
            return run == self._run

        def there():
            return pipe is not None and self.embed.proc is player and self.embed.is_running()

        def tell(*command):
            return there() and send_command(pipe, list(command))
        volume, track, voice = None, None, None
        try:
            while alive() and there() and self.embed.loading:        # an edit just before: its clips first
                time.sleep(0.03)
            tell("set_property", "pause", True)
            if silent and there():
                volume = query_property(pipe, "volume")
                tell("set_property", "volume", 0)
                track = query_property(pipe, "aid")
                tell("set_property", "aid", "no")
            tell("seek", start, "absolute+exact")
            name = rf"\\.\pipe\vfast-voice-{os.getpid()}-{id(self)}-{run}"
            if path is not None and alive():
                voice = self._voice = _popen(
                    [*play_command(path), "--pause", f"--input-ipc-server={name}"], creationflags=_NOWIN,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            end = time.monotonic() + READY
            while alive() and time.monotonic() < end and not (
                    (voice is None or query_property(name, "audio-params") is not None)
                    and (not there() or (query_property(pipe, "seeking") is False
                                         and (query_property(pipe, "user-data/vfast/rev") or 0) >= self.embed._rev))):
                time.sleep(0.03)
            go.wait()
            if alive():
                if voice is not None:
                    send_command(name, ["set_property", "pause", False])
                tell("set_property", "pause", False)
            began = time.monotonic()
            while alive() and (voice is None or voice.poll() is None):
                time.sleep(0.05)
                if voice is not None and there() and time.monotonic() - began > 0.5:
                    if query_property(pipe, "pause") is True and not query_property(pipe, "eof-reached"):
                        break                        # paused with a click on the video
        except OSError:
            pass
        finally:
            self._end_voice(voice)
            tell("set_property", "pause", True)
            if self._back:
                tell("seek", start, "absolute+exact")
            if track:
                # after the seek (or the one of a click on the timeline) has landed: a seek right behind this one ends at a
                # wrong place (measured: 6 s off)
                end = time.monotonic() + 2.0
                time.sleep(0.1)
                while there() and query_property(pipe, "seeking") and time.monotonic() < end:
                    time.sleep(0.03)
                tell("set_property", "aid", track)
            if volume is not None:
                tell("set_property", "volume", volume)
            self._post(lambda: self._over() if run == self._run and self.active else None)

    @staticmethod
    def _end_voice(voice):
        if voice is not None and voice.poll() is None:
            try:
                voice.terminate()
            except OSError:
                pass
