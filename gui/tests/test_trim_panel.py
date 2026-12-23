"""Trim panel inside the real App: a real Tk window and real videos, mpv NOT started (load is stubbed, the player's
position is faked).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_trim_panel"""
import json
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.media import format_duration as fd  # noqa: E402
from tests.test_voiceover_panel import make_video  # noqa: E402
from widgets.range_timeline import TEXT_OFF  # noqa: E402


class PanelBase(unittest.TestCase):
    """The real App with one panel open (also used by test_cut_panel)."""
    PANEL = ("trim", "TrimPanel")
    SUFFIX = ".trim.json"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = cls.tmp.name
        make_video(os.path.join(cls.dir, "a.mp4"), 20)
        make_video(os.path.join(cls.dir, "b.mp4"), 12)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        for f in os.listdir(self.dir):
            if f.endswith(".json"):
                os.remove(os.path.join(self.dir, f))
        env = mock.patch.dict(os.environ, {"VFAST_SETTINGS": os.path.join(self.dir, "settings.json")})
        env.start()
        self.addCleanup(env.stop)
        self.pos = 0.0
        for name, fn in (("load", lambda *a, **k: None),
                         ("is_running", lambda *a: True),
                         ("get_time_pos_async", lambda s, cb: cb(self.pos)),
                         ("seek_to", lambda s, t, pause=True: self.went(t)),
                         ("seek_to_throttled", lambda s, t: self.went(t)),
                         ("pause", lambda s: None),
                         ("set_speed", lambda s, x: self.speeds.append(x)),
                         ("set_simulate", lambda s, on: self.sims.append(on)),
                         ("set_ranges", lambda s, payload, sim=None: self.pushed.append((payload, sim)))):
            p = mock.patch(f"widgets.mpv_embed.MpvEmbed.{name}", fn)
            p.start()
            self.addCleanup(p.stop)
        self.seeks, self.speeds, self.sims, self.pushed = [], [], [], []
        import app as appmod
        try:
            self.app = appmod.App()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        self.app.geometry("960x680+40+40")
        self.logs = []
        self.app.log = self.logs.append
        self.addCleanup(self._close)
        self.app.set_project_dir(self.dir)
        self.reopen()

    def reopen(self):
        self.p = self.open_panel()
        if hasattr(self.p.timeline, "set_fps"):
            self.p.timeline.set_fps(30)  # the probe answers through after() from a thread, which needs mainloop

    def went(self, t):
        self.pos = t
        self.seeks.append(round(t, 3))

    def _close(self):
        try:
            for job in self.app.tk.call("after", "info"):
                self.app.after_cancel(job)
            self.app.destroy()
        except tk.TclError:
            pass

    def pump(self, sec=0.05):
        end = time.time() + sec
        while time.time() < end:
            self.app.update()
            time.sleep(0.005)

    def open_panel(self, name=None, cls=None):
        if name is None:
            name, cls = self.PANEL
        self.app.show_panel(name)
        for _ in range(400):
            self.app.update()
            found = [w for w in self.app.panel_frame.winfo_children() if type(w).__name__ == cls]
            if found:
                self.pump(0.1)
                return found[0]
            time.sleep(0.01)
        self.fail("panel did not open")

    def choose(self, name):
        self.p.video_menu.set(name)
        self.p._on_video_change()
        self.pump()

    def rows(self):
        return self.p.segment_list.get_segments()

    def saved(self, video="a"):
        self.p.session.flush()
        path = os.path.join(self.dir, video + self.SUFFIX)
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)


class TrimBase(PanelBase):
    def set_keep(self, start, end):
        self.p._set_entry(self.p.start_entry, start)
        self.p._set_entry(self.p.end_entry, end)
        self.p._on_field_change()
        self.pump()

    def fields(self):
        return self.p.start_entry.get(), self.p.end_entry.get()


class Existing(TrimBase):
    """Behaviour that must survive the timeline change (passed on the old timeline first)."""

    def test_opens_on_whole_video_and_saves_nothing(self):
        self.assertEqual(self.fields(), (fd(0), fd(20)))
        self.assertIsNone(self.saved())

    def test_fields_are_saved_and_follow_the_video(self):
        self.set_keep("00:00:02", "00:00:09")
        self.p.segment_list.add_row("00:00:01", "00:00:04")
        self.assertEqual([self.saved()[k] for k in ("start", "end", "bulk")],
                         ["00:00:02", "00:00:09", [["00:00:01", "00:00:04"]]])
        self.choose("b.mp4")
        self.assertEqual(self.fields(), (fd(0), fd(12)))
        self.assertEqual(self.rows(), [])
        self.choose("a.mp4")
        self.assertEqual(self.fields(), ("00:00:02", "00:00:09"))
        self.assertEqual(self.rows(), [("00:00:01", "00:00:04")])

    def test_capture_fills_fields_and_rows(self):
        self.pos = 3.5
        self.p._capture_single(True)
        self.pos = 7.25
        self.p._capture_single(False)
        self.assertEqual(self.fields(), (fd(3.5), fd(7.25)))
        self.p.segment_list.add_row("", "")
        self.p._capture_row(0, True)
        self.assertEqual(self.rows()[0][0], fd(7.25))
        self.assertEqual(self.saved()["bulk"][0][0], fd(7.25))

    def test_reset_returns_to_whole_video(self):
        self.set_keep("00:00:02", "00:00:09")
        self.p.segment_list.add_row("00:00:01", "00:00:04")
        self.p._reset_spec()
        self.assertEqual(self.fields(), (fd(0), fd(20)))
        self.assertEqual(self.rows(), [])

    def test_run_uses_the_fields(self):
        self.set_keep("00:00:02", "00:00:09")
        with mock.patch("panels.trim.trim_video", return_value=False) as run:
            self.p._run_single()
            self.pump(0.2)
        self.assertEqual(run.call_args[0][1:3], ("00:00:02", "00:00:09"))


class Mouse:
    """Mouse and keys on a RangeTimeline (mixin for PanelBase)."""

    def x(self, t):
        return int(round(self.p.timeline.vp.x_of(t)))

    def y(self, track):
        v = self.p.timeline
        return v._lane_y0() + v._first_row[track] * v.LANE_H + v.LANE_H // 2

    def ev(self, seq, x, track, **kw):
        self.p.timeline.canvas.event_generate(seq, x=x, y=self.y(track), **kw)

    def drag(self, t0, t1, track, hold=False):
        self.ev("<ButtonPress-1>", self.x(t0), track)
        self.ev("<B1-Motion>", (self.x(t0) + self.x(t1)) // 2, track, state=0x100)
        self.ev("<B1-Motion>", self.x(t1), track, state=0x100)
        if not hold:
            self.ev("<ButtonRelease-1>", self.x(t1), track)
            self.pump()

    def click(self, t, track):
        self.ev("<ButtonPress-1>", self.x(t), track)
        self.ev("<ButtonRelease-1>", self.x(t), track)
        self.pump()

    def key(self, name):
        self.p.timeline.canvas.focus_force()
        self.app.update()
        self.p.timeline.canvas.event_generate(f"<KeyPress-{name}>")
        self.pump()

    def double_click(self, t, track):
        for _ in range(2):                                    # back to back: a pause would make it two clicks
            self.ev("<ButtonPress-1>", self.x(t), track)
            self.ev("<ButtonRelease-1>", self.x(t), track)
        self.pump()
        time.sleep(0.6)                                       # the next click must not count as a third

    def flag(self):
        """Texts on the playhead flag, left to right; a disabled button in brackets."""
        c = self.p.timeline.canvas
        return [f"({c.itemcget(i, 'text')})" if c.itemcget(i, "fill") == TEXT_OFF else c.itemcget(i, "text")
                for i in c.find_withtag("flag") if c.type(i) == "text"]

    def push(self, text):
        """Click the flag button with this text."""
        c = self.p.timeline.canvas
        x, y = next(c.coords(i) for i in c.find_withtag("flag") if c.type(i) == "text" and c.itemcget(i, "text") == text)
        for seq in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            c.event_generate(seq, x=int(x), y=int(y))
        self.pump()
        time.sleep(0.55)                                      # the next one must not count as a double-click

    def head(self, t):
        """Player and playhead stand at t."""
        self.p.tl_player.goto(t)
        self.pump()

    def blocks(self):
        return [(it.key, round(it.start, 2), round(it.end, 2)) for it in self.p.timeline.items]


class OnTimeline(Mouse, TrimBase):
    """The zoomable timeline: tracks Keep + Clips."""

    def clip(self, start, end):
        self.p.segment_list.add_row(start, end)
        self.pump()

    def test_full_width_below_and_shows_fields_and_rows(self):
        self.assertGreater(self.p.timeline.winfo_width(), self.p.winfo_width() * 0.9)
        self.set_keep("00:00:02", "00:00:09")
        self.clip("00:00:01", "00:00:04")
        self.clip("", "")                                     # unfinished row: only in the list
        self.clip("00:00:10", "00:00:12")
        self.assertEqual(self.blocks(), [((0, 0), 2, 9), ((1, 0), 1, 4), ((1, 2), 10, 12)])
        self.assertEqual([it.label for it in self.p.timeline.items], ["Keep · 7.0 s", "1 · 3.0 s", "3 · 2.0 s"])
        self.choose("b.mp4")
        self.assertEqual(self.blocks(), [((0, 0), 0, 12)])

    def test_restored_when_the_panel_opens_again(self):
        self.set_keep("00:00:02", "00:00:09")
        self.clip("00:00:01", "00:00:04")
        self.open_panel("merge", "MergePanel")
        self.reopen()
        self.assertEqual(self.blocks(), [((0, 0), 2, 9), ((1, 0), 1, 4)])

    def test_click_inside_keep_jumps_there_without_changing_it(self):
        self.click(7, 0)
        self.assertAlmostEqual(self.seeks[-1], 7, delta=0.05)
        self.assertAlmostEqual(self.p.timeline.playhead, 7, delta=0.05)
        self.assertIsNone(self.saved())

    def test_drag_keep_edges(self):
        self.drag(0, 3, 0)
        self.assertEqual(self.p.timeline.items[0].start, 3)
        self.drag(20, 15, 0)
        self.assertEqual(self.fields(), (fd(3), fd(15)))
        self.assertEqual((self.saved()["start"], self.saved()["end"]), (fd(3), fd(15)))
        self.drag(15, 25, 0)                                  # past the end: whole video again, stored as ""
        self.assertEqual(self.saved()["end"], "")

    def test_spec_written_only_on_release(self):
        with mock.patch.object(self.p, "_persist", wraps=self.p._persist) as persist:
            self.drag(0, 3, 0, hold=True)
            self.assertEqual(self.p.start_entry.get(), fd(3))
            persist.assert_not_called()
            self.ev("<ButtonRelease-1>", self.x(3), 0)
            persist.assert_called_once()

    def test_drag_clip_selects_and_edits_its_row(self):
        self.clip("00:00:01", "00:00:04")
        self.clip("00:00:08", "00:00:10")
        self.drag(9, 13, 1)
        self.assertEqual(self.rows(), [("00:00:01", "00:00:04"), (fd(12), fd(14))])
        self.assertEqual(self.p.segment_list.selected_index, 1)
        self.assertEqual(self.p.timeline.selected_key, (1, 1))
        self.assertEqual(self.saved()["bulk"][1], [fd(12), fd(14)])
        self.click(17, 0)
        self.assertIsNone(self.p.segment_list.selected_index)
        self.assertEqual(self.p.timeline.selected_key, (0, 0))

    def test_double_click_adds_clip_only_in_clips(self):
        self.set_keep("00:00:01", "00:00:03")
        for track in (0, 1):
            self.double_click(10, track)
        self.assertEqual(len(self.rows()), 1)
        (_, s, e), = [b for b in self.blocks() if b[0] == (1, 0)]
        self.assertAlmostEqual(s, 10, delta=0.05)
        self.assertAlmostEqual(e - s, 5, delta=0.01)
        self.assertEqual(self.p.timeline.selected_key, (1, 0))

    def test_double_click_near_the_end_stays_inside(self):
        self.p._on_timeline_add(1, 20.0)
        self.assertEqual(self.rows(), [(fd(19.9), fd(20))])

    def test_keys_mark_and_delete(self):
        self.pos = 4.0
        self.key("i")
        self.pos = 9.0
        self.key("o")
        self.assertEqual(self.fields(), (fd(4), fd(9)))
        self.key("Delete")                                    # Keep cannot be deleted
        self.assertEqual(self.fields(), (fd(4), fd(9)))
        self.clip("00:00:01", "00:00:12")
        self.click(11, 1)
        self.pos = 2.0
        self.key("i")
        self.assertEqual(self.rows(), [(fd(2), "00:00:12")])
        self.assertEqual(self.fields(), (fd(4), fd(9)))
        with mock.patch("widgets.segment_row_list.confirm_delete", return_value=False) as ask:
            self.key("Delete")
            ask.assert_called_once()
            self.assertEqual(len(self.rows()), 1)
            ask.return_value = True
            self.key("Delete")
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.blocks(), [((0, 0), 4, 9)])
        self.assertEqual(self.p.timeline.selected_key, (0, 0))

    def test_keys_ignored_while_typing_and_gone_after_leaving(self):
        self.pos = 4.0
        self.p.start_entry._entry.focus_force()
        self.app.update()
        self.p.start_entry._entry.event_generate("<KeyPress-o>")
        self.pump()
        self.assertEqual(self.p.end_entry.get(), fd(20))
        self.open_panel("merge", "MergePanel")
        for seq in ("<KeyPress-i>", "<KeyPress-Delete>"):
            self.assertFalse(tk.Misc.bind_all(self.app, seq))

    def test_deleting_an_earlier_row_keeps_the_same_clip_selected(self):
        for a, b in (("00:00:01", "00:00:02"), ("00:00:05", "00:00:06"), ("00:00:09", "00:00:10")):
            self.clip(a, b)
        self.p.segment_list.select(1)
        self.p.segment_list.request_delete(0)
        self.assertEqual(self.p.segment_list.selected_index, 0)
        it = self.p.timeline.items[self.p.timeline.selected]
        self.assertEqual((it.key, it.start), ((1, 0), 5))

    def test_backwards_range_is_not_drawn_but_reported(self):
        self.set_keep("00:00:09", "00:00:02")
        self.assertEqual(self.blocks(), [])
        self.assertTrue(self.p.banner.winfo_ismapped())
        self.set_keep("00:00:01", "00:00:02")
        self.assertEqual(self.blocks(), [((0, 0), 1, 2)])

    def test_uncommitted_field_does_not_break_a_drag(self):
        """Typing in a field, then dragging at once: the field's FocusOut arrives after the press."""
        self.clip("00:00:08", "00:00:10")
        self.p.start_entry._entry.focus_force()
        self.app.update()
        self.p._set_entry(self.p.start_entry, "00:00:01")
        self.ev("<ButtonPress-1>", self.x(9), 1)
        self.app.update()                                     # FocusOut is delivered here
        self.ev("<B1-Motion>", self.x(12), 1, state=0x100)
        self.ev("<ButtonRelease-1>", self.x(12), 1)
        self.pump()
        self.assertEqual(self.rows(), [(fd(11), fd(13))])
        self.assertEqual(self.blocks(), [((0, 0), 1, 20), ((1, 0), 11, 13)])

    def test_flag_sets_keep_and_makes_a_clip(self):
        self.head(4)
        self.assertEqual(self.flag(), ["Keep", "Start", "0:04.0", "End", "+ Clip"])
        self.push("Start")
        self.head(9)
        self.push("End")
        self.assertEqual(self.fields(), (fd(4), fd(9)))
        self.head(5)
        self.push("+ Clip")
        self.head(7)
        self.assertEqual(self.flag(), ["End Clip", "0:07.0", "✕"])
        self.push("End Clip")
        self.assertEqual(self.rows(), [(fd(5), fd(7))])
        self.assertEqual(self.flag()[0], "Clip 1")
        self.assertEqual(self.fields(), (fd(4), fd(9)))

    def test_player_keys_work_on_the_timeline(self):
        sent = []
        with mock.patch("widgets.mpv_embed.MpvEmbed.send_command_async", lambda s, c: sent.append(c)):
            self.click(3, 0)
            for name in ("space", "Left", "Right"):
                self.key(name)
            self.assertEqual(sent, [["cycle", "pause"], ["seek", -5, "relative+exact"], ["seek", 5, "relative+exact"]])
            self.p.output_entry._entry.focus_force()          # typing a space in a field must not play
            self.app.update()
            self.p.output_entry._entry.event_generate("<KeyPress-space>")
            self.pump()
            self.assertEqual(len(sent), 3)

    def test_playhead_follows_playback(self):
        self.pos = 6.5
        self.pump(0.8)
        self.assertAlmostEqual(self.p.timeline.playhead, 6.5)

    def test_preview_moves_the_playhead_and_poller_resumes(self):
        self.p.tl_player.preview("00:00:05", "00:00:06")
        self.assertTrue(self.p.tl_player.poller.suspended)
        self.pump(0.3)
        self.assertAlmostEqual(self.p.timeline.playhead, 5, delta=0.05)
        self.click(8, 0)
        self.assertFalse(self.p.tl_player.poller.suspended)


if __name__ == "__main__":
    unittest.main()
