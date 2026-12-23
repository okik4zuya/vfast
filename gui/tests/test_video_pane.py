"""The left pane in the real App: which panels have transport buttons, and that the preview never outgrows the pane.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_video_pane"""
from tests.test_trim_panel import PanelBase
from widgets.video_pane import VideoPane


class Controls(PanelBase):
    def pane(self, name, cls):
        w = self.open_panel(name, cls).mpv_embed
        while not isinstance(w, VideoPane):
            w = w.master
        return w

    def check_fits(self, pane):
        for size in ((1920, 1080), (1080, 1920)):
            pane.mpv_embed.set_aspect(*size)
            self.pump(0.3)
            bottom = pane.mpv_embed.winfo_rooty() + pane.mpv_embed.winfo_height()
            self.assertLessEqual(bottom, pane.winfo_rooty() + pane.winfo_height() + 1, size)

    def test_timeline_panels_have_none(self):
        for name, cls in (("cut", "CutPanel"), ("trim", "TrimPanel"), ("voiceover", "VoiceoverPanel")):
            with self.subTest(name):
                pane = self.pane(name, cls)
                self.assertIsNone(pane._transport)
                self.check_fits(pane)

    def test_overlay_and_effects_keep_them(self):
        for name, cls in (("overlay", "OverlayPanel"), ("effects", "EffectsPanel")):
            with self.subTest(name):
                pane = self.pane(name, cls)
                self.assertEqual(len(pane._transport.winfo_children()), 7)
                self.check_fits(pane)


del PanelBase  # imported base: do not collect it here
