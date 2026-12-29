"""The editor's player: the embedded mpv with the row of clips as ONE video (an EDL, core/sequence.py). All seconds here are
player time.

An edit loads the new row at the same place in the running player. Until it is there the old one still answers, so
`loading` tells the owner not to believe positions, and seeks wait for it. The newest wish wins."""
import json
import threading
import time

from core.mpv_ipc import query_property, send_command, watch_property
from core.paths import mpv_clips_script_path
from widgets.mpv_embed import MpvEmbed

# decoding ahead over the clip borders (measured: memory `vfast-editor-clips.md`, phase 4)
OPTIONS = ("--vd-queue-enable=yes", "--vd-queue-max-secs=2", "--vd-queue-max-samples=60", "--vd-queue-max-bytes=200MiB",
           "--demuxer-readahead-secs=5", "--gapless-audio=yes", "--audio-buffer=0.05",
           "--osd-level=0", "--force-window=yes", "--script-opts-append=osc-idlescreen=no", "--pause")
WAIT = 8.0                # s: longest wait for a row to be there


class ClipEmbed(MpvEmbed):
    def __init__(self, parent):
        super().__init__(parent)
        self._clip_lock = threading.Lock()
        self._wish = None                 # (edl, audio track, video graph, start, state) not sent yet
        self._after = None                # the seek to make when it is there: (seconds, pause or None)
        self.loading = False
        self.on_playing = lambda on: None  # called in a thread, at every change
        self.bar = True                   # mpv's own controls
        self.picture = True               # False: an audio project; mpv only plays, and nothing of it is seen

    def script_path(self) -> str:
        return mpv_clips_script_path()

    def bind_keys(self, widget):
        """None: the keys of the window count here too (they know the final time, the player does not)."""

    def start(self, options: tuple = ()):
        """An empty player; show_clips() gives it something. OSError = it cannot be started."""
        unseen = () if self.picture else ("--vid=no", "--vo=null", "--force-window=no", "--osc=no")      # vid: a cover is not a picture either
        self.load("--idle=yes", options=(*OPTIONS, *options, *unseen))
        if not self.pipe_name:
            return
        if not self.bar:
            self.set_bar(False)
        threading.Thread(target=watch_property, args=(self.pipe_name, "pause", self._paused), daemon=True).start()

    def _paused(self, value):
        self.on_playing(value is False)

    def set_bar(self, on: bool):
        """mpv's own controls at the bottom of the picture, also while it is still starting. The newest wish wins."""
        self.bar = on
        if not self.is_running() or not self.pipe_name:
            return
        pipe, proc, want = self.pipe_name, self.proc, "always" if on else "never"

        def worker():
            end = time.monotonic() + WAIT
            while self.proc is proc and self.bar == on and time.monotonic() < end:
                send_command(pipe, ["script-message", "osc-visibility", want, "no-osd"])
                time.sleep(0.05)
                if query_property(pipe, "user-data/osc/visibility") == want:
                    return
                time.sleep(0.2)
        threading.Thread(target=worker, daemon=True).start()

    def show_clips(self, edl: str, aid: int, graph: str, start: float, state: dict):
        """`edl` "" = nothing to see. `state`: for assets/mpv/vfast_clips.lua."""
        if not self.is_running() or not self.pipe_name:
            return
        self._payload = state
        self._vf_want = None                                   # an older graph must not arrive after this one
        with self._clip_lock:
            self._rev += 1
            self._wish, self._after = (edl, aid, graph, start, dict(state, rev=self._rev)), None
            if self.loading:
                return
            self.loading = True
        threading.Thread(target=self._show_worker, args=(self.pipe_name, self.proc), daemon=True).start()

    def _show_worker(self, pipe: str, proc):
        while True:
            with self._clip_lock:
                wish, self._wish = self._wish, None
            if wish is not None:
                for _ in range(2):                             # once in about 130 times mpv showed nothing (phase 4)
                    if self.proc is not proc or self._put(pipe, proc, *wish) or self._wish is not None:
                        break
            with self._clip_lock:
                if self._wish is not None and self.proc is proc:
                    continue
                after, self._after = self._after, None
                if after is None or self.proc is not proc:
                    self.loading = False
                    return
            self._seek_now(pipe, *after)

    def _put(self, pipe, proc, edl, aid, graph, start, state) -> bool:
        def stale():
            return self.proc is not proc or self._wish is not None
        end = time.monotonic() + WAIT
        message = ["script-message", "vfast-state", json.dumps(state, separators=(",", ":"))]
        while not stale() and time.monotonic() < end:          # mpv may still be starting
            send_command(pipe, message)
            if (query_property(pipe, "user-data/vfast/rev", timeout=1.0) or 0) >= state["rev"]:
                break
            time.sleep(0.05)
        if stale():
            return True
        if not edl:
            send_command(pipe, ["stop"])
            return True
        options = {"start": f"{start:.6f}", "aid": str(aid), "vf": self._lavfi_option(graph) if graph else ""}
        send_command(pipe, ["loadfile", edl, "replace", -1, options])
        while not stale() and time.monotonic() < end:
            time.sleep(0.03)
            if (query_property(pipe, "path") == edl and query_property(pipe, "time-pos") is not None
                    and query_property(pipe, "seeking") is False and (not self.picture or query_property(pipe, "video-out-params"))):
                return True
        return stale()

    @staticmethod
    def _seek_now(pipe, seconds, pause):
        send_command(pipe, ["seek", seconds, "absolute+exact"])
        if pause is not None:
            send_command(pipe, ["set_property", "pause", pause])
        end = time.monotonic() + 2.0
        time.sleep(0.03)
        while query_property(pipe, "seeking") and time.monotonic() < end:
            time.sleep(0.03)

    def _later(self, seconds: float, pause) -> bool:
        """True = there is nothing to seek in yet: it is done when the row is there."""
        with self._clip_lock:
            if self.loading:
                self._after = (max(float(seconds), 0.0), pause)
            return self.loading

    def seek_to(self, seconds: float, pause: bool = True):
        if not self._later(seconds, pause):
            super().seek_to(seconds, pause)

    def seek_to_throttled(self, seconds: float):
        if not self._later(seconds, True):
            super().seek_to_throttled(seconds)

    def seek_on(self, seconds: float):
        """A jump that goes on playing when it plays."""
        if not self._later(seconds, None):
            self.send_command_async(["seek", max(0.0, float(seconds)), "absolute+exact"])
