"""Voiceover's timeline: turns the voiceover spec's cues into TimelineView items and the view's edits back into
cue start/end strings. Owns no data: the panel (phase 4) calls `set_cues` after every spec change and writes
the spec in its callbacks (`final=True` only, so autosave is not flooded).

Block length: a generated, current clip -> its measured speech length; otherwise the ESTIMATE from the live
budget (style 'estimate'); a cue with an explicit End (Fill span) -> start..end and its right edge can be
dragged. Labels say the status in words (D19): "3", "3 · over", "3 · stale", "3 · suggested".
"""
from typing import Callable, Optional

from core import timeline_geom as tg
from core import voiceover as vo
from core.media import format_duration
from widgets.timeline_view import TimelineView

MIN_BLOCK = 0.5          # a cue without text still gets a visible block


def cue_items(spec: dict, video: Optional[str], total: float, rate: float) -> tuple[list[tg.Item], list[int]]:
    """(items, cue index per item). Cues whose start is not a valid time are left off the timeline (the cue
    list still shows them, with the validation banner)."""
    cues = spec.get("cues") or []
    speed = vo.spec_speed(spec)
    breath = spec.get("breath", vo.DEFAULT_BREATH)
    items, index = [], []
    for i, c in enumerate(cues):
        slot = vo.cue_slot(cues, i, total, breath)
        if slot is None:
            continue
        start = slot[0]
        state = vo.clip_state(c, spec, video) if video else "none"
        measured = vo.measured_seconds(c, spec, video)
        budget = vo.text_budget(c.get("text", ""), slot[1] - slot[0], rate, speed, measured)
        explicit = vo.time_or_none(c.get("end", "")) if c.get("end") else None
        if explicit is not None and explicit > start:
            end, resizable = explicit, True
        else:
            end, resizable = start + max(budget.seconds, MIN_BLOCK), False
        styles, words = [], []
        if c.get("origin") == "suggested" and not c.get("edited"):
            styles.append("suggested")
            words.append("suggested")
        elif state == "ok":
            styles.append("generated")
        elif state in ("stale", "missing"):
            styles.append("stale")
            words.append(state)
        else:
            styles.append("estimate")
        if budget.status in ("over", "tight"):
            styles.append(budget.status)
            words.append(budget.status)
        label = " · ".join([str(i + 1)] + words)
        items.append(tg.Item(start, end, label, "+".join(styles), True, resizable, c.get("id")))
        index.append(i)
    return items, index


def fmt(seconds: float) -> str:
    """The same format as the entry fields (00:01:02.500); never empty for 0."""
    return format_duration(seconds) if seconds > 0 else "00:00:00.000"


class CueTimeline(TimelineView):
    def __init__(self, parent, duration: float = 0.0,
                 on_select: Optional[Callable[[int], None]] = None,
                 on_seek: Optional[Callable[[float, bool], None]] = None,
                 on_cue_change: Optional[Callable[[int, str, str, bool], None]] = None,
                 on_add_at: Optional[Callable[[float], None]] = None):
        """Callbacks get CUE indices (positions in spec['cues']), not item indices.
        on_cue_change(cue_index, start_text, end_text, final): end_text "" for cues without an End."""
        self._cue_of: list[int] = []
        self._on_select_cue, self._on_cue_change = on_select, on_cue_change
        super().__init__(parent, duration, on_select=self._select_item, on_seek=on_seek,
                         on_edit=self._edit_item, on_add_at=on_add_at)

    def set_cues(self, spec: dict, video: Optional[str], total: float, rate: float = vo.DEFAULT_RATE,
                 selected_cue: Optional[int] = None):
        if abs(total - self.vp.duration) > 1e-6 and total > 0:
            self.vp = self.vp.with_duration(total)
        items, self._cue_of = cue_items(spec, video, total, rate)
        sel = self._cue_of.index(selected_cue) if selected_cue in self._cue_of else None
        self.set_items(items, sel, open_end=total)

    def select_cue(self, cue_index: Optional[int], reveal: bool = True):
        self.select(self._cue_of.index(cue_index) if cue_index in self._cue_of else None, reveal)

    def fit_cue(self, cue_index: int):
        if cue_index in self._cue_of:
            self.fit_item(self._cue_of.index(cue_index))

    def _select_item(self, item_index: int):
        if self._on_select_cue:
            self._on_select_cue(self._cue_of[item_index])

    def _edit_item(self, item_index: int, start: float, end, final: bool):
        if self._on_cue_change:
            it = self.items[item_index]
            self._on_cue_change(self._cue_of[item_index], fmt(start),
                                fmt(end) if (it.resizable and end is not None) else "", final)
