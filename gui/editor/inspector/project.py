"""Pages that belong to no block: Project, Keyboard shortcuts, About."""
import os

from editor import theme
from editor.inspector.base import Page, Warnings
from editor.version import VERSION


class ProjectPage(Page):
    TITLE = "Project"
    closable = False

    def build(self):
        self.length, self.picture = self.value("Length"), self.value("Video")
        self.sound_row = None
        self.hint = self.text("Go to a moment, then add a block with the buttons above the timeline.")
        self.warnings = Warnings(self, None)

    def sync(self):
        m = self.model
        src, before, after = m.source, theme.clock(m.total), theme.clock(m.tmap.output_length)
        self.length.configure(text=before if m.tmap.unchanged else f"{before}  →  {after}")
        self.picture.configure(text=f"{src.width} × {src.height}, {float(src.fps):.4g} fps")
        cues, blocks = bool(m.rows("voice")), any(m.rows(t) for t in ("remove", "fast", "overlay", "voice"))
        if cues and self.sound_row is None:
            self.sound_row = theme.label(self, "Original sound under the voice", muted=True)
            self.sound_row.pack(fill="x", pady=(10, 2))
            self.sound = theme.choice(self, ["Mute", "Keep"], lambda v: m.change(original=v.lower()))
            self.sound.pack(anchor="w")
        if cues:
            self.sound.set(m.spec["original"].capitalize())
        if blocks:
            self.hint.pack_forget()
        else:
            self.hint.pack(fill="x", pady=2)
        self.warnings.sync()


KEYS = (("Space", "Play / pause"), ("← / →", "5 s back / on"), ("Shift + ← / →", "1 s back / on"), ("Home / End", "First / last moment"),
        ("I / O", "Start / End of the block"), ("Delete", "Delete the block"), ("Esc", "Select nothing"),
        ("Ctrl + Z / Y", "Undo / redo"), ("Ctrl + O", "Open video"), ("F1", "This list"))
MOUSE = (("Double-click", "Add a block in that track"), ("Wheel", "Zoom the timeline"), ("Shift + wheel", "Move the timeline"),
         ("Drag an edge", "Change Start or End"))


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
