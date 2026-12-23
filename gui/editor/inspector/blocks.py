"""Pages of a selected Remove, Speed-up or Voice block."""
from core.cut import FACTOR_MAX, FACTOR_MIN
from core import editspec as es
from editor import theme
from editor.inspector.base import WRAP, BlockPage


class RemovePage(BlockPage):
    pass


class FastPage(BlockPage):
    SPEEDS = ["2x", "3x", "4x", "6x"]

    def options(self):
        self.heading("All speed-up blocks")
        r = self.row("Speed")
        self.field(r, lambda: f"{es.factor_of(self.model.spec):g}", self._set_factor, 54).pack(side="right")
        self.speed = theme.choice(r, self.SPEEDS, lambda v: self.model.change(fast_factor=v[:-1]))
        self.speed.pack(side="right", padx=6)
        r = self.row("Sound")
        self.sound = theme.choice(r, ["Mute", "Keep"], lambda v: self.model.change(fast_audio=v.lower()))
        self.sound.pack(side="right")

    def _set_factor(self, text: str) -> str:
        try:
            f = float(text.strip().rstrip("xX").replace(",", "."))
        except ValueError:
            f = 0.0
        if not FACTOR_MIN <= f <= FACTOR_MAX:
            bad = f"Speed goes from {FACTOR_MIN:g} to {FACTOR_MAX:g}."
            self.ws.toast(bad)
            return bad
        self.model.change(fast_factor=f"{f:g}")
        return ""

    def sync(self):
        super().sync()
        now = f"{es.factor_of(self.model.spec):g}x"
        self.speed.set(now if now in self.SPEEDS else "")
        self.sound.set(self.model.spec["fast_audio"].capitalize())


class VoicePage(BlockPage):
    """Phase 2: only where the cue starts. Text, takes, Record and Generate come in phase 3."""

    def build(self):
        self.times(end=False)
        self.words = theme.label(self, "", wrap=WRAP)
        self.words.pack(fill="x", pady=(8, 0))
        theme.button(self, "Delete", lambda: self.model.delete(self.track, self.row_id), "danger").pack(anchor="w", pady=(14, 0))

    def sync(self):
        super().sync()
        self.words.configure(text=str(self.data.get("text") or ""))
