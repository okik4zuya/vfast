"""Page of several blocks that are not all clips or all songs: what they are, and Delete."""
from editor import theme
from editor.inspector.base import Page

WORDS = (("clips", "clip"), ("overlay", "overlay"), ("voice", "cue"), ("music", "song"))


class BunchPage(Page):
    def build(self):
        self.what = self.text(muted=False)
        self.text("Shift+click adds a block or takes it out. Delete takes them all away in one step.")
        theme.button(self, "Delete blocks", self.ws.delete_selected, "danger").pack(anchor="w", pady=(6, 0))

    def sync(self):
        super().sync()
        tracks = [t for t, _ in self.model.bunch]
        self.title.configure(text=f"{len(tracks)} blocks")
        self.what.configure(text=", ".join(f"{n} {word}{'s' if n > 1 else ''}" for track, word in WORDS if (n := tracks.count(track))))
