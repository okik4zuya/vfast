"""Player <-> timeline glue shared by every panel with a TimelineView (no tkinter: player and timer are injected).

One object owns both the PlayheadPoller (where is the player?) and the RangeNav (go there / play this range), and
keeps the rule that only ONE of them asks mpv for its position: while a range preview runs the poller is suspended
and the positions the preview reads are drawn as the playhead instead.

`show(seconds | None)` draws the playhead (TimelineView.set_playhead); it may be called late, after a preview or a
seek, so the panel's function must tolerate a destroyed widget. `on_preview_end()` is the panel's own hook (Cut
switches its simulation back on there).
"""
from core.playhead import PlayheadPoller
from core.range_nav import RangeNav


class _PlayerTap:
    """The player as RangeNav sees it, but every position it asks for is also shown as the playhead."""

    def __init__(self, player, on_pos):
        self._player, self._on_pos = player, on_pos

    def __getattr__(self, name):
        return getattr(self._player, name)

    def get_time_pos_async(self, callback):
        def seen(pos):
            if pos is not None:
                self._on_pos(pos)
            callback(pos)
        self._player.get_time_pos_async(seen)


class TimelinePlayer:
    def __init__(self, player, schedule, cancel, show, log=print, tag: str = "Range", on_preview_end=None):
        self._on_preview_end = on_preview_end
        self.poller = PlayheadPoller(player, schedule, cancel, show)
        self.nav = RangeNav(_PlayerTap(player, show), schedule, cancel, log=log, tag=tag,
                            on_preview_end=self._preview_ended)

    def start(self):
        self.poller.start()

    def stop(self):
        """Panel is going away: no more timers or questions."""
        self.nav.stop()
        self.poller.stop()

    def seek(self, seconds: float, final: bool = True):
        """TimelineView.on_seek: scrub while dragging, exact paused jump on release."""
        self.poller.jumped(seconds)
        if final:
            self.nav.goto(seconds)
        else:
            self.nav.scrub(seconds)

    def goto(self, seconds: float):
        self.seek(seconds, True)

    def preview(self, start_text: str, end_text: str, **kw):
        """RangeNav.preview with the poller out of the way (also when it refuses to start)."""
        self.poller.suspend()
        self.nav.preview(start_text, end_text, **kw)
        if not self.nav.previewing:
            self.poller.resume()

    def stop_preview(self):
        self.nav.stop()
        self.poller.resume()

    def _preview_ended(self):
        self.poller.resume()
        if self._on_preview_end:
            self._on_preview_end()
