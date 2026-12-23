"""Overlays shown live in the embedded mpv (vfast Editor): the render's own filter graph (core/overlay.py), on SOURCE
time, as a graph with one unlabelled input and output, given to `MpvEmbed.set_filters`. No tkinter.

mpv builds the graph again after every seek, so the pictures it reads (core/overlay_assets.py) must stay on disk while
it plays. They have a folder per player and names that follow from their content: a new graph never changes a file the
playing one uses. The folder is removed by close().
"""
import shutil
import tempfile

from core.overlay import build_filter
from core.overlay_assets import picture_effect


class LiveOverlay:
    def __init__(self, folder: str | None = None):
        self.folder = folder or tempfile.mkdtemp(prefix="vfast-editor-live-")

    def graph(self, effects: list[dict], duration: float, rotate: str = "") -> str:
        """The mpv graph for these effects; "" = nothing to draw (clears the filter). Unfinished effects are left out.
        rotate: filters that turn the picture upright first (mpv's own rotation comes after the filters)."""
        ready = [fx for fx in (picture_effect(e, self.folder) for e in effects if e.get("type") != "mute") if fx]
        if not ready:
            return rotate
        graph, _, _, _ = build_filter(ready, False, duration=max(duration, 0.0) or 1e9,
                                      input_label="rot" if rotate else "", output_label="", movie_images=True)
        return f"{rotate}[rot];{graph}" if rotate else graph

    def close(self):
        shutil.rmtree(self.folder, ignore_errors=True)
