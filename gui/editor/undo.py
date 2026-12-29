"""Undo for the editor: whole snapshots of the edit (small dicts), one per finished gesture or typing pause. No tkinter."""
import copy
import time

LIMIT = 100
PAUSE = 1.5               # s: changes with the same tag closer together than this are one step


class History:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.reset({})

    def reset(self, state: dict):
        self._past, self._future = [], []
        self._now = copy.deepcopy(state)
        self._tag, self._at = None, 0.0

    def push(self, state: dict, tag: str = ""):
        """`state` is the edit after a change. The same non-empty tag soon after = the same step (typing)."""
        if state == self._now:
            return
        same = tag and tag == self._tag and self._clock() - self._at < PAUSE
        if not same:
            self._past = (self._past + [self._now])[-LIMIT:]
        self._future = []
        self._now = copy.deepcopy(state)
        self._tag, self._at = tag or None, self._clock()

    def amend(self, change) -> None:
        """change(state) on every state in place: something that became known about the edit, not a change of it."""
        for state in (*self._past, self._now, *self._future):
            change(state)

    @property
    def can_undo(self) -> bool:
        return bool(self._past)

    @property
    def can_redo(self) -> bool:
        return bool(self._future)

    def undo(self) -> dict | None:
        if not self._past:
            return None
        self._future.append(self._now)
        self._now, self._tag = self._past.pop(), None
        return copy.deepcopy(self._now)

    def redo(self) -> dict | None:
        if not self._future:
            return None
        self._past.append(self._now)
        self._now, self._tag = self._future.pop(), None
        return copy.deepcopy(self._now)
