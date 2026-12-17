"""Where is the player now? A poller for the timeline's playhead line (no tkinter: player and timer are
injected, like core/range_nav.py).

mpv's IPC in this app is one-shot (core/mpv_ipc.py: open pipe, one command, one answer), so the position
is asked for, never pushed. Rules (plan: memory `voiceover-panel.md`, core/playhead.py):
- never a second question before the previous answer is back (no backlog on a busy mpv);
- fast interval while the position moves, slow one once it has stood still for a few answers (paused) -
  MpvEmbed cannot tell us 'paused' cheaply, a standing position says the same;
- a known jump (seek / click / scrub / ▶ preview start) is shown at once (`jumped`) and drops any answer
  that was already on its way (generation counter, like RangePreview._gen);
- single owner of polling: `suspend()` while a RangePreview runs (it polls every 100 ms itself), `resume()`
  after; positions seen elsewhere can be fed in with `jumped`.

`player` needs: is_running(), get_time_pos_async(callback(float|None)).
`schedule(ms, fn) -> handle` / `cancel(handle)` are tk's after / after_cancel.
`on_time(seconds | None)`: called on change only; None once when the player went away.
"""

FAST_MS = 150
SLOW_MS = 500
STILL_POLLS = 4          # answers without movement before slowing down
EPS = 1e-3


class PlayheadPoller:
    def __init__(self, player, schedule, cancel, on_time, fast_ms: int = FAST_MS, slow_ms: int = SLOW_MS):
        self.player, self._schedule, self._cancel = player, schedule, cancel
        self.on_time = on_time
        self.fast_ms, self.slow_ms = fast_ms, slow_ms
        self.position: float | None = None
        self.running = False
        self.suspended = False
        self._gen = 0
        self._job = None
        self._in_flight = False
        self._still = 0
        self.queries = 0           # how many IPC questions were sent (for tests / load measurements)

    # ---- control ----------------------------------------------------------------------------
    def start(self):
        if self.running:
            return
        self.running = True
        self._still = 0
        self._next(0)

    def stop(self):
        self.running = False
        self._gen += 1
        self._drop_job()
        self._in_flight = False

    def suspend(self):
        """Someone else (RangePreview) is polling now: stop asking, forget answers in flight."""
        self.suspended = True
        self._gen += 1
        self._drop_job()
        self._in_flight = False

    def resume(self):
        if not self.suspended:
            return
        self.suspended = False
        self._still = 0
        if self.running:
            self._next(0)

    def jumped(self, seconds: float):
        """The owner knows the new position (seek, click on the timeline, scrub, preview start): show it now
        and make the next answers count as movement."""
        self._gen += 1
        self._in_flight = False
        self._drop_job()
        self._still = 0
        self._report(max(0.0, float(seconds)))
        if self.running and not self.suspended:
            self._next(self.fast_ms)

    # ---- loop -------------------------------------------------------------------------------
    def _drop_job(self):
        if self._job is not None:
            try:
                self._cancel(self._job)
            except Exception:
                pass
            self._job = None

    def _next(self, ms: int):
        self._drop_job()
        gen = self._gen
        self._job = self._schedule(ms, lambda: self._ask(gen))

    def _ask(self, gen: int):
        self._job = None
        if gen != self._gen or not self.running or self.suspended or self._in_flight:
            return
        if not self.player.is_running():
            self._report(None)
            self._next(self.slow_ms)          # the panel may load a video again
            return
        self._in_flight = True
        self.queries += 1
        self.player.get_time_pos_async(lambda pos: self._answer(gen, pos))

    def _answer(self, gen: int, pos):
        if gen != self._gen:
            return                            # asked before a jump / suspend: stale
        self._in_flight = False
        if not self.running or self.suspended:
            return
        if pos is None:
            self._report(None)
            self._next(self.slow_ms)
            return
        moved = self.position is None or abs(pos - self.position) > EPS
        self._still = 0 if moved else self._still + 1
        self._report(float(pos))
        self._next(self.fast_ms if self._still < STILL_POLLS else self.slow_ms)

    def _report(self, pos):
        if pos is None:
            if self.position is not None:
                self.position = None
                self.on_time(None)
            return
        if self.position is None or abs(pos - self.position) > EPS:
            self.position = pos
            self.on_time(pos)
