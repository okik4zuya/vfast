"""Page of a selected clip: the piece of its file it shows, and its speed. And of several clips."""
import os

from core import music as mu
from core import voiceover as vo
from core.clipspec import MAIN, SPEED_MAX, SPEED_MIN
from core.cut import parse_time
from editor import theme
from editor.inspector.base import WRAP, BlockPage, Page
from editor.inspector.style import OwnStyle


def sound_row(page: Page, ids, name: str = "Sound"):
    """Sound  On | Mute, of the clips ids()."""
    pick = theme.choice(page.row(name), ["On", "Mute"], lambda v: page.model.set_mute(ids(), v == "Mute"))
    pick.pack(side="right")
    return pick


def sound_of(model, ids: list[str]) -> str:
    """"" = some this way, some that."""
    kinds = {model.seq[i].clip.mute for i in ids}
    return "" if len(kinds) != 1 else "Mute" if True in kinds else "On"


def gain_row(page: Page, ids):
    """Volume (dB) of the clips ids(), under Sound; only seen while one of them is heard."""
    def read():
        kinds = {page.model.seq[i].clip.gain for i in ids() if i in page.model.seq}
        return kinds.pop() if len(kinds) == 1 else None
    return page.number("Volume (dB)", read, lambda x: page.model.set_gain(ids(), x), mu.GAIN_MIN, mu.GAIN_MAX)


def show_gain(row, sound, on: bool):
    """`sound`: what sound_row() gave."""
    if on and not row.winfo_manager():
        row.pack(fill="x", pady=2, after=sound.master)
    elif not on:
        row.pack_forget()


SPEEDS = ["0.5x", "2x", "3x", "4x", "6x", "8x"]      # 1x: the chosen one once more, key 1, or typed in the field


class ClipPage(BlockPage):
    SPEEDS = SPEEDS

    @property
    def clip(self):
        return self.model.seq[self.row_id].clip

    def build(self):
        self.file = theme.label(self, muted=True, wrap=WRAP)
        self.file.pack(fill="x", pady=(0, 4))
        for name, edge in (("In", "in"), ("Out", "out")):
            r = self.row()
            theme.button(r, name, lambda e=edge: self.ws.mark(e == "in"), "soft", 52).pack(side="left")
            self.field(r, lambda e=edge: vo.fmt_time(self.data.get(e, 0.0)), lambda text, e=edge: self._set_time(e, text)).pack(side="right")
        self.length = self.value("Length")
        r = self.row("Speed")
        self.field(r, lambda: f"{self.data.get('speed', 1):g}", self._set_speed, 54).pack(side="right")
        self.speed = theme.choice(self, self.SPEEDS, lambda v: self._set_speed(v), lambda: self._set_speed("1"))
        self.speed.pack(fill="x", pady=(2, 0))
        self.slow = theme.label(self, muted=True, wrap=WRAP)
        self.mute = sound_row(self, lambda: [self.row_id])
        self.gain = gain_row(self, lambda: [self.row_id])
        self.quiet = theme.label(self, "Sound of all sped-up clips", muted=True)
        self.sound = theme.choice(self, ["Mute", "Keep"], lambda v: self.model.change(fast_audio=v.lower()))
        self.own = OwnStyle(self, lambda: [self.row_id], "Style of this clip")
        if not self.model.audio:
            self.own.pack(fill="x")
        self.start = theme.button(self, "Copy to start", self.ws.copy_to_start, "soft")
        self.start.pack(fill="x", pady=(14, 0))
        self.low = self.row()
        theme.button(self.low, "Split here", self.ws.split, "soft").pack(side="left")
        theme.button(self.low, "Delete clip", self.ws.delete_selected, "danger").pack(side="right")

    def squeeze(self):
        self.own.squeeze()

    def show(self, clip_id: str):
        self.commit()
        self.row_id, self.warnings.key = clip_id, (self.track, clip_id)
        self.sync()

    def _set_time(self, edge: str, text: str) -> str:
        """Seconds of the file. Outside of it, or beyond the other edge: as far as it goes."""
        try:
            t = parse_time(text)
        except ValueError:
            self.ws.toast("Not a time. Write it as 1:23.5 or 00:01:23.500.")
            return "bad"
        self.model.trim(self.row_id, edge, t)
        return ""

    def _set_speed(self, text: str) -> str:
        try:
            f = float(text.strip().rstrip("xX").replace(",", "."))
        except ValueError:
            f = 0.0
        if not SPEED_MIN <= f <= SPEED_MAX:
            self.ws.toast(f"Speed goes from {SPEED_MIN:g} to {SPEED_MAX:g}.")
            return "bad"
        if f != self.clip.speed:
            self.model.set_speed(self.row_id, f)
        return ""

    def sync(self):
        if not self.data:
            return
        super().sync()
        m, c, span = self.model, self.clip, self.model.span("clips", self.row_id)
        self.file.configure(text=os.path.basename(m.media[c.file].path) + ("" if c.file == MAIN else "  (other file)"))
        final = self.clock(span[1] - span[0])
        self.length.configure(text=final if c.speed == 1 else f"{self.clock(c.end - c.start)}  →  {final}")
        now = f"{c.speed:g}x"
        self.speed.set(now if now in self.SPEEDS else "")
        self.sound.set(m.spec["fast_audio"].capitalize())
        for w in (self.quiet, self.sound, self.slow):
            w.pack_forget()
        self.mute.set(sound_of(m, [self.row_id]))
        show_gain(self.gain, self.mute, not c.mute)
        if c.speed > 1 and not c.mute and m.source.has_video:
            self.quiet.pack(fill="x", pady=(10, 2), before=self.own)
            self.sound.pack(fill="x", before=self.own)
        elif c.speed < 1:
            fps = float(m.media[c.file].fps)
            self.slow.configure(text="Slow, with its sound." + (
                f" This file has {fps:.4g} pictures a second: movement can look jerky." if not m.audio and fps * c.speed < 0.9 * float(m.seq.fps) else ""))
            self.slow.pack(fill="x", pady=(4, 0), after=self.speed)
        if not m.audio:
            self.own.sync()
        self.low.pack_configure(pady=(6, 0))


class ClipsPage(Page):
    """Several clips (Shift+click)."""

    def build(self):
        self.length = self.value("Length together")
        self.row("Speed")
        self.speed = theme.choice(self, SPEEDS, lambda v: self._set_speed(float(v[:-1])), lambda: self._set_speed(1.0))
        self.speed.pack(fill="x", pady=(2, 4))
        self.mute = sound_row(self, lambda: self.model.selected_clips)
        self.gain = gain_row(self, lambda: self.model.selected_clips)
        self.own = OwnStyle(self, lambda: self.model.selected_clips, "Style of these clips")
        if not self.model.audio:
            self.own.pack(fill="x")
        self.text("Drag one of them to move them all. Shift+click adds a clip or takes it out.")
        theme.button(self, "Copy to start", self.ws.copy_to_start, "soft").pack(fill="x", pady=(10, 0))
        theme.button(self, "Delete clips", self.ws.delete_selected, "danger").pack(anchor="w", pady=(6, 0))

    def _set_speed(self, speed: float):
        self.model.set_speed(self.model.selected_clips, speed)

    def squeeze(self):
        self.own.squeeze()

    def sync(self):
        super().sync()
        m, ids = self.model, self.model.selected_clips
        speeds = {m.seq[i].clip.speed for i in ids}
        now = f"{speeds.pop():g}x" if len(speeds) == 1 else ""
        self.speed.set(now if now in SPEEDS else "")
        if not m.audio:
            self.own.sync()
        self.title.configure(text=f"{len(ids)} clips")
        self.mute.set(sound_of(m, ids))
        show_gain(self.gain, self.mute, sound_of(m, ids) != "Mute")
        self.length.configure(text=self.clock(sum(b - a for i in ids for a, b in m.spans("clips", i))))
