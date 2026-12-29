"""Pages that belong to no block: Project, Keyboard shortcuts, About."""
import os

from core import music as mu
from editor import theme
from editor.inspector.base import Page, Warnings
from editor.inspector.clip import sound_of, sound_row
from editor.inspector.voice import SOURCES, VoiceSetup, source_name
from editor.version import VERSION


class ProjectPage(Page):
    TITLE = "Project"
    closable = False

    def build(self):
        self.length, self.picture = self.value("Length"), self.value("Video")
        self.all_sound = sound_row(self, lambda: self.model.all_clips, "Sound of all clips")
        self.setup = None
        self.hint = self.text("To take something out: Split (S) where it begins and where it ends, then Delete (D). Drag the edge of a clip "
                              "to bring something back, drag a clip to put it elsewhere. New things are added at the playhead.")
        self.more = theme.button(self, "Add videos at the end…", lambda: self.ws.add_video(end=True), "soft")
        self.more.pack(fill="x", pady=(10, 2))
        self.script = theme.button(self, "Script: the text of all cues", self.ws.show_script, "soft")
        self.music = theme.button(self, "Music: level, crossfade, tracklist", self.ws.show_music, "soft")
        self.warnings = Warnings(self, None)

    def sync(self):
        m = self.model
        src, before, after = m.source, theme.clock(m.source.duration), theme.clock(m.total)
        self.length.configure(text=before if before == after else f"{before}  →  {after}")
        self.all_sound.set(sound_of(m, m.all_clips))
        self.picture.configure(text=f"{src.width} × {src.height}, {float(src.fps):.4g} fps")
        cues, blocks = bool(m.rows("voice")), len(m.seq.items) > 1 or any(m.rows(t) for t in ("overlay", "voice"))
        if cues and self.setup is None:
            self.heading("Voice comes from")
            self.source = theme.choice(self, list(SOURCES), self._set_source)
            self.source.pack(fill="x")
            self.setup = VoiceSetup(self, self.ws)
            self.setup.pack(fill="x", pady=(8, 0))
            self.heading("Original sound under the voice")
            self.sound = theme.choice(self, ["Mute", "Keep"], lambda v: m.change(original=v.lower()))
            self.sound.pack(fill="x")
        if not mu.has_songs(m.spec["music"]):
            self.music.pack_forget()
        elif not self.music.winfo_manager():
            self.music.pack(fill="x", pady=2, after=self.more)
        if not cues:
            self.script.pack_forget()
        elif not self.script.winfo_manager():
            self.script.pack(fill="x", pady=2, after=self.more)
        if self.setup is not None:
            self.source.set(source_name(m))
            self.source.configure(state="disabled" if self.ws.rec.busy else "normal")
            self.setup.sync()
            self.sound.set(m.spec["original"].capitalize())
        if blocks:
            self.hint.pack_forget()
        else:
            self.hint.pack(fill="x", pady=2, before=self.more)
        self.warnings.sync()

    def _set_source(self, name: str):
        if SOURCES[name] != self.model.spec["voice"]["engine"]:
            self.model.set_voice(engine=SOURCES[name])

    def commit(self):
        if self.setup is not None:
            self.setup.commit()
        super().commit()


KEYS = (("Space", "Play / pause"), ("← / →", "5 s back / on"), ("Shift + ← / →", "1 s back / on"), (", / .", "One frame back / on"),
        ("Home / End", "First / last moment"), ("S", "Split at the playhead"), ("Alt + ← / →", "Move the clip or song"),
        ("1 … 8", "Speed of the clip, 8 = 8x"),
        ("Ctrl + C / V", "Copy clips, songs / paste"),
        ("I / O", "Start / End of the block"), ("D / Delete", "Delete the block"), ("R", "Record the cue / stop"), ("Ctrl + ↑ / ↓", "Previous / next cue"),
        ("Esc", "Select nothing"),
        ("Ctrl + Z / Y", "Undo / redo"), ("Ctrl + O", "Open video"), ("Ctrl + ,", "Settings"), ("F11", "Zen mode in / out"),
        ("H", "Zen mode: hide / show all"), ("F1", "This list"))
MOUSE = (("Double-click", "Add an overlay or a cue"), ("Wheel", "Zoom the timeline"), ("Shift + wheel", "Move the timeline"),
         ("Drag an edge", "Change Start or End, trim"), ("Drag a clip", "Put it elsewhere (Esc: not)"), ("Shift + click", "Select one more, or less"),
         ("Drag a box", "Select what it touches"), ("Shift + drag", "The same, also from a block"),
         ("Click “Music”", "Level, crossfade, tracklist"))


class ShortcutsPage(Page):
    TITLE = "Keyboard shortcuts"

    def build(self):
        for title, rows in (("Keys", KEYS), ("Mouse on the timeline", MOUSE)):
            self.heading(title)
            for key, what in rows:
                r = self.row()
                theme.label(r, key, width=92).pack(side="left")
                theme.label(r, what, muted=True).pack(side="left")


class AboutPage(Page):
    TITLE = "About"

    def build(self):
        self.text(f"vfast Editor {VERSION}", muted=False)
        self.text("Edits one video on one timeline. The edit is saved beside the video by itself:")
        base = os.path.splitext(os.path.basename(self.model.video or "video.mp4"))[0]
        self.text(f"{base}.edit.json\n{base}.edit", muted=False)
        self.text("To move the video to another folder, move these with it. The video itself is never changed.")
