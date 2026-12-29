"""Pages of the Music track: all of it (Music), one song, several songs."""
import os

from core import music as mu
from core import musicedit as me
from core import voiceover as vo
from core.cut import parse_time
from editor import theme
from editor.inspector.base import WRAP, BlockPage, Page, Warnings

MODES = {"Music first": "main", "Background": "back"}
SHOWN = 12                # lines of the tracklist on the page; Copy takes all


def on_off(page: Page, name: str, key: str):
    pick = theme.choice(page.row(name), ["On", "Off"], lambda v: page.model.set_music(**{key: v == "On"}))
    pick.pack(side="right")
    return pick


class MusicPage(Page):
    """What counts for all songs."""
    TITLE = "Music"

    def build(self):
        def value(key):
            return lambda: self.model.spec["music"][key]

        def write(key):
            return lambda x: self.model.set_music(**{key: x})
        self.mode = theme.choice(self, list(MODES), self._set_mode)
        self.mode.pack(fill="x", pady=(0, 4))
        self.about = self.text()
        self.level = self.number("Level of all songs (dB)", value("level"), write("level"), mu.GAIN_MIN, mu.GAIN_MAX)
        self.crossfade = self.number("Crossfade (s)", value("crossfade"), write("crossfade"), 0, mu.CROSSFADE_MAX)
        self.fade_in = self.number("Fade in at the start (s)", value("fade_in"), write("fade_in"), 0, mu.FADE_MAX)
        self.fade_out = self.number("Fade out at the end (s)", value("fade_out"), write("fade_out"), 0, mu.FADE_MAX)
        self.duck = on_off(self, "Quieter under the voice", "duck")
        self.repeat = on_off(self, "Repeat until the end", "repeat")
        r = self.row("Tracklist")
        r.pack_configure(pady=(10, 2))
        theme.button(r, "Copy", self._copy, "soft", 52).pack(side="right")
        self.list = self.text(muted=False)
        self.notes = theme.label(self, "", wrap=WRAP, text_color=theme.WARN_TEXT)
        self.notes.pack(fill="x", pady=2)
        self.cut = theme.button(self, "Trim music to the video", self._trim, "soft")
        self.more = theme.button(self, "Add songs…", self.ws.add_audio, "soft")
        self.more.pack(fill="x", pady=(10, 2))
        self.warnings = Warnings(self, ("music", ""))

    def _set_mode(self, name: str):
        m, mode = self.model, MODES[name]
        if mode == m.spec["music"]["mode"]:
            return
        n = m.set_mode(mode)
        clips = f"{n} clip{'s' if n != 1 else ''}"
        self.ws.toast((f"The sound of {clips} is off now." if mode == "main" else f"The sound of {clips} is on again.") if n else "")

    def _trim(self):
        m, more = self.model, theme.clock(self.model.reach - self.model.total)
        if m.trim_music():
            self.ws.toast(f"{more} of music behind the video taken away. Ctrl+Z brings it back.")

    def _copy(self):
        text = mu.tracklist(self.model.playlist)[0]
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.ws.toast("The tracklist is copied.")

    def sync(self):
        super().sync()
        m, music = self.model, self.model.spec["music"]
        self.mode.set(next(k for k, v in MODES.items() if v == music["mode"]))
        self.about.configure(text="The music is the main sound, the clips are muted." if music["mode"] == "main" else
                             "The music is low, under the sound of the clips.")
        self.duck.set("On" if music["duck"] else "Off")
        self.repeat.set("On" if music["repeat"] else "Off")
        text, notes = mu.tracklist(m.playlist)
        lines = text.splitlines()
        self.list.configure(text="\n".join(lines[:SHOWN]) + (f"\n… and {len(lines) - SHOWN} more" if len(lines) > SHOWN else "") if lines else
                            "No songs yet.")
        late = [m.name("music", i) for i in m.unheard_songs]
        if notes and lines:
            notes = ["YouTube makes no chapters of this list:", *notes]
        if late and m.seq.items:
            notes = [*notes, f"Behind the end of the video, not heard: {', '.join(late[:3])}{f' and {len(late) - 3} more' if len(late) > 3 else ''}."]
        self.notes.configure(text="\n".join(notes) if lines or late else "")
        if m.reach > m.total:
            self.cut.pack(fill="x", pady=(10, 0), before=self.more)
        else:
            self.cut.pack_forget()
        self.warnings.sync()


class SongPage(BlockPage):
    """One song on the track. A file that was split is several of them, with one title."""

    def __init__(self, parent, ws, track: str, row_id: str):
        super().__init__(parent, ws, track, row_id)

    @property
    def file(self) -> dict:
        return next((f for f in self.model.spec["music"]["files"] if f["id"] == self.data.get("file")), {})

    def build(self):
        self.path = theme.label(self, muted=True, wrap=WRAP)
        self.path.pack(fill="x", pady=(0, 4))
        theme.label(self, "Title in the tracklist", muted=True).pack(fill="x", pady=(0, 2))
        name = self.field(self, lambda: self.file.get("title", ""), self._set_title, WRAP)
        name.pack(fill="x", pady=(0, 4))
        name.entry.pack_configure(fill="x")
        for text, edge in (("In", "in"), ("Out", "out")):
            r = self.row()
            theme.button(r, text, lambda e=edge: self.ws.mark(e == "in"), "soft", 52).pack(side="left")
            self.field(r, lambda e=edge: vo.fmt_time(self.data.get(e, 0.0)), lambda t, e=edge: self._set_time(e, t)).pack(side="right")
        self.length, self.start = self.value("Length"), self.value("Starts at")
        self.gain = self.number("Volume (dB)", lambda: self.data.get("gain", 0.0), lambda x: self.model.set_song(self.row_id, gain=x),
                                mu.GAIN_MIN, mu.GAIN_MAX)
        self.silence = self.number("Silence before (s)", self._silence, lambda x: self.model.set_song(self.row_id, silence=x), 0, mu.GAP_MAX)
        r = self.row()
        r.pack_configure(pady=(14, 0))
        theme.button(r, "Split here", self.ws.split, "soft").pack(side="left")
        theme.button(r, "Delete song", self.ws.delete_selected, "danger").pack(side="right")

    def _silence(self) -> float:
        return me.silence_before(self.model.spec["music"], self.row_id) if self.data else 0.0

    def show(self, song_id: str):
        self.commit()
        self.row_id, self.warnings.key = song_id, (self.track, song_id)
        self.sync()

    def _set_title(self, text: str) -> str:
        if self.file:
            self.model.set_title(self.file["id"], text)
        return ""

    def _set_time(self, edge: str, text: str) -> str:
        """Seconds of the song. Outside of it, or beyond the other edge: as far as it goes."""
        try:
            t = parse_time(text)
        except ValueError:
            self.ws.toast("Not a time. Write it as 1:23.5 or 00:01:23.500.")
            return "bad"
        self.model.trim_song(self.row_id, edge, t)
        return ""

    def sync(self):
        if not self.data:
            return
        super().sync()
        span = self.model.span("music", self.row_id)
        self.path.configure(text=os.path.basename(self.file["path"]))
        self.length.configure(text=theme.clock(self.data["out"] - self.data["in"]))
        self.start.configure(text=(theme.clock(span[0]) + (", after the video" if span[0] >= self.model.total else "")) if span else "")


class SongsPage(Page):
    """Several songs (Shift+click)."""

    def build(self):
        self.length = self.value("Length together")
        self.gain = self.number("Volume (dB)", self._gain, lambda x: self.model.set_song(self.model.selected_songs, gain=x), mu.GAIN_MIN, mu.GAIN_MAX)
        self.text("Drag one of them to move them all. Shift+click adds a song or takes it out.")
        theme.button(self, "Delete songs", self.ws.delete_selected, "danger").pack(anchor="w", pady=(6, 0))

    def _rows(self) -> list[dict]:
        ids = set(self.model.selected_songs)
        return [r for r in self.model.rows("music") if r["id"] in ids]

    def _gain(self) -> float | None:
        gains = {r["gain"] for r in self._rows()}
        return gains.pop() if len(gains) == 1 else None

    def sync(self):
        super().sync()
        rows = self._rows()
        self.title.configure(text=f"{len(rows)} songs")
        self.length.configure(text=theme.clock(sum(r["out"] - r["in"] for r in rows)))
