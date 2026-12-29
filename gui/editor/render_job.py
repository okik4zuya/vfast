"""One render at a time, in a thread; the page and the header read `state`. No tkinter: `post(fn)` brings a call to the Tk
thread."""
import copy
import threading

from core.clip_render import ClipRender, EachRender
from core.edit_render import Result
from core.formats import FORMATS
from editor import rendered


class RenderJob:
    """state: idle | running | done | failed | stopped"""

    def __init__(self, post, on_change=lambda: None, render=ClipRender, each=EachRender):
        self._post, self.on_change, self._render, self._each = post, on_change, render, each
        self.state = "idle"
        self.quality = "full"                 # of the render that runs or ran last
        self.clips: list[str] | None = None   # its clips, each a file of its own; None = one video
        self.fmt = "mp4"                      # of core/formats.py
        self.music = True                     # they have the Music track; one video always has it
        self.result: Result | None = None
        self.step, self.fractions = "picture", {"picture": 0.0, "voice": 0.0}
        self.stopping = False
        self._run = None
        self._thread = None
        self._shown = -1

    @property
    def running(self) -> bool:
        return self.state == "running"

    @property
    def percent(self) -> int:
        """Of the whole; the picture takes most of the time, when there is one."""
        if not FORMATS[self.fmt].picture:
            return int(100 * self.fractions["voice"])
        return int(100 * (0.8 * self.fractions["picture"] + 0.2 * self.fractions["voice"]))

    def start(self, video: str, spec: dict, quality: str = "full", clips: list[str] | None = None, output: str = "",
              music: bool = True, fmt: str = "mp4") -> bool:
        """quality "draft": small and quick, into a file of its own; the full result and its clips are left alone.
        clips: each of these as a file; None = all of the edit as one video, in `output` ("" = the usual name).
        music False: files of clips without the Music track. fmt: all but "mp4" are the sound alone."""
        if self.running:
            return False
        self.quality, self.clips, self.fmt, spec = quality, clips, fmt, copy.deepcopy(spec)
        self.state, self.result, self.stopping, self._shown = "running", None, False, -1
        self.music = music or clips is None
        self.step, self.fractions = "picture", {"picture": 0.0, "voice": 0.0}
        more = {} if quality == "full" else {"quality": quality}
        if fmt != "mp4":
            more["fmt"] = fmt
        if output and clips is None:
            more["output"] = output
        if not self.music:
            more["music"] = False
        self._run = self._render(video, spec, on_progress=self._progress, **more) if clips is None else \
            self._each(video, spec, clips=clips, on_progress=self._progress, **more)
        shows = copy.deepcopy(spec if self.music else rendered.without_music(spec))
        self._thread = threading.Thread(target=self._work, args=(self._run, video, shows), daemon=True)
        self._thread.start()
        self.on_change()
        return True

    def stop(self):
        if self.running:
            self.stopping = True
            self._run.stop()
            self.on_change()

    def stop_and_wait(self, seconds: float = 10.0):
        """For closing the window: the half-written files are gone when this returns."""
        if self.running:
            self._run.stop()
            self._thread.join(seconds)

    def reset(self):
        """Seen: back to the start page."""
        if not self.running:
            self.state = "idle"

    def _work(self, run, video, spec):
        try:
            res = run.run()
            for path in res.outputs or ([res.output] if res.ok else []):
                rendered.note(video, spec, path)
        except Exception as exc:                       # never leave the page on "Rendering"
            res = Result(error=f"{type(exc).__name__}: {exc}")
        self._post(lambda: self._finished(res))

    def _progress(self, step: str, fraction: float):
        self.step, self.fractions[step] = step, fraction
        whole = int(fraction * 100) + (1000 if step == "voice" else 0)
        if whole != self._shown:                       # ffmpeg reports far more often than a page can show
            self._shown = whole
            self._post(self.on_change)

    def _finished(self, res: Result):
        self.result = res
        self.state = "done" if res.ok else "stopped" if res.stopped else "failed"
        self.on_change()
