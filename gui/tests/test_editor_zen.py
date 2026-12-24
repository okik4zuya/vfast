"""Zen mode: when timeline and panel are seen (editor/zen.py, Rules). No window; the seconds are made up.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_editor_zen"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from editor.zen import GRACE, LEAVE, Rules  # noqa: E402


class Seen(unittest.TestCase):
    def setUp(self):
        self.r, self.now = Rules(False, 0.0), 100.0

    def look(self, wait=0.0, content=True, low=False, **kw):
        self.now += wait
        self.r.pointer(low, self.now)
        return self.r.look(self.now, content, **kw)

    def play(self, on):
        self.r.play(on, self.now)

    def test_pause_shows_and_playing_hides_after_a_moment(self):
        self.assertEqual(self.look(), (True, True))
        self.assertEqual(self.look(content=False), (True, False))              # nothing selected: no panel
        self.look()
        self.play(True)
        self.assertEqual(self.look(GRACE - 0.1), (True, True))
        self.assertEqual(self.look(0.2), (False, False))
        self.play(False)
        self.assertEqual(self.look(), (True, True))

    def test_space_twice_changes_nothing(self):
        for _ in range(5):
            self.play(True)
            for _ in range(5):
                self.assertEqual(self.look(0.05), (True, True))
            self.play(False)
            for _ in range(5):
                self.assertEqual(self.look(0.05), (True, True))
        self.play(True)                                                        # the time counts from the last Play
        self.assertEqual(self.look(GRACE - 0.1), (True, True))

    def test_pointer_at_the_bottom_while_playing(self):
        self.look()
        self.play(True)
        self.assertEqual(self.look(3), (False, False))
        self.assertEqual(self.look(low=True), (True, False))                   # the panel follows the selection, not the pointer
        self.assertEqual(self.look(60, low=True), (True, False))
        self.assertEqual(self.look(LEAVE - 0.1), (True, False))
        self.assertEqual(self.look(0.2), (False, False))
        self.look(low=True)
        self.r.pick()                                                          # a block chosen there
        self.assertEqual(self.look(1, low=True), (True, True))
        self.assertEqual(self.look(LEAVE + 0.1), (False, False))
        self.assertEqual(self.look(low=False, busy=True), (True, True))        # the mouse holds something, or a menu is open

    def test_h(self):
        self.look()
        self.r.toggle()
        self.assertEqual(self.look(), (False, False))
        self.play(True)
        self.assertEqual(self.look(0.1), (False, False))                       # nothing was there, so nothing stays for a moment
        self.play(False)
        self.assertEqual(self.look(), (False, False))                          # a pause does not bring them back
        self.r.toggle()
        self.assertEqual(self.look(), (True, True))
        self.r.toggle()
        self.assertEqual(self.look(low=True), (True, True))                    # the pointer does

    def test_h_with_the_pointer_on_the_timeline(self):
        self.look(low=True)
        self.r.toggle()
        self.assertEqual(self.look(1, low=True), (False, False))               # it has to leave first
        self.assertEqual(self.look(1), (False, False))
        self.assertEqual(self.look(low=True), (True, True))

    def test_h_while_playing(self):
        self.look()
        self.play(True)
        self.look(3)
        self.r.toggle()
        self.assertEqual(self.look(60), (True, True))                          # until H, or the next Play
        self.r.toggle()
        self.assertEqual(self.look(), (False, False))
        self.r.toggle()
        self.look()
        self.play(False)
        self.play(True)
        self.assertEqual(self.look(GRACE + 0.1), (False, False))

    def test_what_keeps_the_panel(self):
        self.look()
        self.play(True)
        self.look(5)
        self.assertEqual(self.look(opened=True), (False, True))
        self.assertEqual(self.look(typing=True), (False, True))
        self.r.pinned = True
        self.assertEqual(self.look(), (False, True))
        self.assertEqual(self.look(content=False), (False, False))
        self.look()
        self.r.toggle()
        self.assertEqual(self.look(), (False, False))                          # H is stronger than the pin
        self.r.opened()
        self.assertEqual(self.look(opened=True), (False, True))                # but a page that is asked for is shown

    def test_moving_an_overlay(self):
        self.assertEqual(self.look(moving=True), (False, True))
        self.assertEqual(self.look(moving=True, dragging=True), (False, False))
        self.assertEqual(self.look(), (True, True))


if __name__ == "__main__":
    unittest.main()
