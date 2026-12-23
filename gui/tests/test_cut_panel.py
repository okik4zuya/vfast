"""Cut panel inside the real App: a real Tk window and real videos, mpv NOT started (see PanelBase in test_trim_panel).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_cut_panel"""
import json
import os
import tkinter as tk
import unittest
from unittest import mock

from tests.test_trim_panel import Mouse, PanelBase

from core.media import format_duration as fd

REMOVE, FAST = 0, 1       # timeline tracks


class CutBase(PanelBase):
    PANEL = ("cut", "CutPanel")
    SUFFIX = ".cut.json"

    def load(self, ranges=(), fast=(), factor="3", audio="mute"):
        """A video whose .cut.json already exists (written by an earlier version of the app)."""
        self.open_panel("merge", "MergePanel")
        with open(os.path.join(self.dir, "a.cut.json"), "w", encoding="utf-8") as f:
            json.dump({"version": 2, "ranges": [list(r) for r in ranges], "fast": [list(r) for r in fast],
                       "fast_factor": factor, "fast_audio": audio, "source": None}, f)
        self.reopen()
        self.pump(0.3)

    def fast(self):
        return self.p.fast_list.get_segments()

    def selection(self):
        return self.p.segment_list.selected_index, self.p.fast_list.selected_index

    def run_args(self):
        """What Run hands to the engine: (remove, fast, factor, audio, duration)."""
        with mock.patch("panels.cut.cut_speed_media", return_value=False) as run:
            self.p._run()
            self.pump(0.2)
        if not run.called:
            return None
        _, remove, fast, factor, audio, duration, _ = run.call_args[0]
        return remove, fast, factor, audio, round(duration)


class Existing(CutBase):
    """Behaviour that must survive the timeline change (passed on the old timeline first)."""
    R, F = ("00:00:02", "00:00:04"), ("00:00:08", "00:00:14")

    def test_spec_file_restores_and_keeps_its_format(self):
        self.load([self.R], [self.F], "4", "keep")
        self.assertEqual((self.rows(), self.fast()), ([self.R], [self.F]))
        self.assertEqual((self.p.factor_menu.get(), self.p.audio_var.get()), ("4x", "keep"))
        self.p.segment_list.set_row(0, "00:00:03", "00:00:04")
        self.p.segment_list._notify_change()
        got = self.saved()
        self.assertEqual({k: got[k] for k in got if k != "source"},
                         {"version": 2, "ranges": [["00:00:03", "00:00:04"]], "fast": [list(self.F)],
                          "fast_factor": "4", "fast_audio": "keep"})

    def test_untouched_video_saves_nothing(self):
        self.assertEqual(self.fast(), [])
        self.assertIsNone(self.saved())

    def test_rows_follow_the_video(self):
        self.load([self.R], [self.F])
        self.choose("b.mp4")
        self.assertNotIn(self.R, self.rows())
        self.assertEqual(self.fast(), [])
        self.choose("a.mp4")
        self.assertEqual((self.rows(), self.fast()), ([self.R], [self.F]))

    def test_one_selected_row_in_total(self):
        self.load([self.R], [self.F])
        self.p.segment_list.select(0)
        self.assertEqual(self.selection(), (0, None))
        self.p.fast_list.select(0)
        self.assertEqual(self.selection(), (None, 0))

    def test_capture_fills_either_list(self):
        self.load([self.R], [self.F])
        self.pos = 3.5
        self.p._apply_mpv_time("remove", 0, True)
        self.pos = 12.25
        self.p._apply_mpv_time("fast", 0, False)
        self.assertEqual(self.rows(), [(fd(3.5), self.R[1])])
        self.assertEqual(self.fast(), [(self.F[0], fd(12.25))])
        self.assertEqual((self.saved()["ranges"][0][0], self.saved()["fast"][0][1]), (fd(3.5), fd(12.25)))

    def test_new_row_starts_after_the_last_one(self):
        self.load([self.R], [self.F])
        self.p.segment_list.add_row()
        self.p.fast_list.add_row()
        self.assertEqual(self.rows()[1], (fd(4), fd(9)))
        self.assertEqual(self.fast()[1], (fd(14), fd(19)))

    def phases(self, preview, idx=0):
        with mock.patch("core.range_nav.RangePreview.start") as start:
            preview(idx)
        return start.call_args[0][0] if start.called else None

    def test_row_previews(self):
        self.load([self.R], [self.F], "4")
        self.p.actions.join_var.set(True)
        self.assertEqual(self.phases(self.p._preview_row), [(0, 2), (4, 6)])
        self.p.actions.join_var.set(False)
        self.assertEqual(self.phases(self.p._preview_row), [(2, 4)])
        self.assertEqual(self.phases(self.p._preview_fast_row), [(8, 14, 4)])

    def test_preview_suspends_simulate_until_it_ends(self):
        self.load([self.R], [self.F])
        self.p.sim_var.set(True)
        self.pump(0.3)
        self.assertTrue(self.pushed[-1][1])
        self.sims.clear()
        self.p._preview_fast_row(0)
        self.assertEqual(self.sims, [False])
        self.p._schedule_push(0)
        self.pump(0.1)
        self.assertFalse(self.pushed[-1][1])                  # an edit meanwhile does not switch it on
        self.assertEqual(self.speeds, [3])
        self.pump(2.0)                                        # the faked player stands still: the preview gives up
        self.assertEqual(self.sims, [False, True])
        self.assertEqual(self.speeds, [3, 1])

    def test_refused_preview_leaves_simulate_on(self):
        self.load([("00:00:04", "00:00:02")], [])
        self.p.sim_var.set(True)
        self.sims.clear()
        self.p._preview_row(0)
        self.assertEqual(self.sims, [False, True])

    def test_player_gets_the_plan_of_the_render(self):
        self.load([self.R], [self.F], "4", "keep")
        payload, sim = self.pushed[-1]
        self.assertEqual([s[:2] + [s[2]] for s in payload["segs"]],
                         [[0, 2, "keep"], [4, 8, "keep"], [8, 14, "fast"], [14, 20, "keep"]])
        self.assertEqual((payload["factor"], payload["audio"], sim), (4, "keep", False))

    def test_run_uses_both_lists(self):
        self.load([self.R], [self.F], "4", "keep")
        self.assertEqual(self.run_args(), ([self.R], [self.F], 4, "keep", 20))

    def test_run_with_speed_up_only_removes_nothing(self):
        self.load([], [self.F])
        self.assertEqual(self.run_args(), ([], [self.F], 3, "mute", 20))

    def test_focus_jumps_only_when_wanted(self):
        self.load([self.R], [self.F])
        self.p._on_goto(0, True, 2.0, False)
        self.assertEqual(self.seeks[-1], 2)
        self.p.actions.focus_var.set(False)
        self.p._on_goto(0, True, 7.0, False)
        self.assertEqual(self.seeks[-1], 2)
        self.p._on_goto(0, True, 7.0, True)
        self.assertEqual(self.seeks[-1], 7)

    def test_reset_drops_all_ranges(self):
        self.load([self.R], [self.F], "4", "keep")
        self.p._reset_spec()
        self.assertNotIn(self.R, self.rows())
        self.assertEqual((self.fast(), self.p.factor_menu.get(), self.p.audio_var.get()), ([], "3x", "mute"))


class OnTimeline(Mouse, CutBase):
    """The zoomable timeline: tracks Remove + Speed-up."""
    R, F = ("00:00:02", "00:00:04"), ("00:00:08", "00:00:14")

    def test_starts_empty_and_run_asks_for_a_range(self):
        self.assertEqual((self.rows(), self.blocks()), ([], []))
        self.assertIsNone(self.run_args())
        self.assertIn("Add at least one range", self.logs[-1])

    def test_a_chosen_first_five_seconds_counts(self):
        """The old default row (0-5 s) was not saved, and was ignored next to a speed-up row."""
        self.p.segment_list.add_row()
        self.p._on_timeline_add(FAST, 8)
        self.assertEqual(self.rows(), [(fd(0), fd(5))])
        self.assertEqual(self.saved()["ranges"], [[fd(0), fd(5)]])
        self.assertEqual(self.run_args()[:2], ([(fd(0), fd(5))], [(fd(8), fd(13))]))

    def test_full_width_below_and_shows_both_lists(self):
        self.load([self.R, ("", "")], [self.F])
        self.assertGreater(self.p.timeline.winfo_width(), self.p.winfo_width() * 0.9)
        self.assertEqual(self.blocks(), [((REMOVE, 0), 2, 4), ((FAST, 0), 8, 14)])
        self.assertEqual([it.label for it in self.p.timeline.items], ["1 · 2.0 s", "1 · 3x · 6.0 s"])
        self.assertIsNone(self.p.timeline.selected_key)
        self.p.factor_menu.set("6x")
        self.p._on_fast_option()
        self.assertEqual(self.p.timeline.items[1].label, "1 · 6x · 6.0 s")
        self.choose("b.mp4")
        self.assertEqual(self.blocks(), [])

    def test_click_selects_one_block_and_jumps_there(self):
        self.load([self.R], [self.F])
        before = self.saved()
        for t, track, sel in ((3, REMOVE, (0, None)), (11, FAST, (None, 0))):
            self.click(t, track)
            self.assertAlmostEqual(self.seeks[-1], t, delta=0.05)
            self.assertEqual(self.selection(), sel)
            self.assertEqual(self.p.timeline.selected_key, (track, 0))
        self.assertEqual(self.saved(), before)

    def test_drag_edge_and_body(self):
        self.load([self.R], [self.F])
        self.click(3, REMOVE)
        self.p.timeline.set_playhead(6)                       # an edge snaps to it
        self.drag(4, 6, REMOVE)
        self.assertEqual(self.rows(), [(fd(2), fd(6))])
        self.p.timeline.set_playhead(10)
        self.drag(11, 13, FAST)
        self.assertEqual(self.fast(), [(fd(10), fd(16))])
        self.assertEqual(self.selection(), (None, 0))
        got = self.saved()
        self.assertEqual((got["ranges"], got["fast"]), ([[fd(2), fd(6)]], [[fd(10), fd(16)]]))

    def test_spec_on_release_but_player_tag_follows(self):
        self.load([self.R], [self.F])
        self.p.timeline.set_playhead(1)
        self.pushed.clear()
        with mock.patch.object(self.p, "_persist", wraps=self.p._persist) as persist:
            self.ev("<ButtonPress-1>", self.x(3), REMOVE)
            for i in range(1, 11):                            # never still for as long as the push delay
                self.ev("<B1-Motion>", self.x(3 + i * 0.1), REMOVE, state=0x100)
                self.pump(0.05)
            persist.assert_not_called()
            self.assertGreaterEqual(len(self.pushed), 2)
            self.assertGreater(self.pushed[-1][0]["segs"][0][1], 2.3)
            self.ev("<ButtonRelease-1>", self.x(4), REMOVE)
            persist.assert_called_once()
        self.pump(0.3)
        start = self.p.timeline.items[0].start
        self.assertAlmostEqual(start, 3, delta=0.05)
        self.assertAlmostEqual(self.pushed[-1][0]["segs"][0][1], start, delta=0.001)
        self.assertEqual(self.saved()["ranges"][0][0], fd(start))

    def test_double_click_adds_in_that_track(self):
        for track, lst in ((REMOVE, self.rows), (FAST, self.fast)):
            self.double_click(10, track)
            (s, e), = [b[1:] for b in self.blocks() if b[0] == (track, 0)]
            self.assertAlmostEqual(s, 10, delta=0.05)
            self.assertAlmostEqual(e - s, 5, delta=0.01)
            self.assertEqual(len(lst()), 1)
            self.assertEqual(self.p.timeline.selected_key, (track, 0))
        self.p._on_timeline_add(REMOVE, 20.0)
        self.assertEqual(self.rows()[1], (fd(19.9), fd(20)))

    def test_keys_mark_and_delete(self):
        self.load([self.R, ("00:00:05", "00:00:06")], [self.F])
        self.pos = 9.0
        for name in ("i", "o", "Delete"):                     # nothing selected: nothing happens
            self.key(name)
        self.assertEqual((len(self.rows()), self.fast()), (2, [self.F]))
        self.click(11, FAST)
        self.pos = 9.0
        self.key("i")
        self.pos = 12.0
        self.key("o")
        self.assertEqual(self.fast(), [(fd(9), fd(12))])
        with mock.patch("widgets.segment_row_list.confirm_delete", return_value=False) as ask:
            self.key("Delete")
            ask.assert_called_once()
            self.assertEqual(len(self.fast()), 1)
            ask.return_value = True
            self.key("Delete")
        self.assertEqual(self.fast(), [])
        self.click(3, REMOVE)
        self.key("Delete")
        self.key("Delete")                                    # key repeat: the next range must survive
        self.assertEqual(self.rows(), [("00:00:05", "00:00:06")])
        self.assertEqual(self.saved()["ranges"], [["00:00:05", "00:00:06"]])
        self.assertIsNone(self.p.timeline.selected_key)

    def test_deleting_a_row_does_not_take_the_other_lists_selection(self):
        self.load([self.R, ("00:00:05", "00:00:06")], [self.F])
        self.p.fast_list.select(0)
        self.p.segment_list.request_delete(0)
        self.assertEqual(self.selection(), (None, 0))
        self.assertEqual(self.p.timeline.selected_key, (FAST, 0))

    def test_scrubbing_during_a_preview_gives_simulate_back(self):
        self.load([self.R], [self.F])
        self.p.sim_var.set(True)
        self.sims.clear()
        self.p._preview_row(0)
        self.assertTrue(self.p.tl_player.poller.suspended)
        self.click(17, REMOVE)
        self.assertEqual(self.sims, [False, True])
        self.assertFalse(self.p.tl_player.poller.suspended)

    def test_flag_without_a_selection_offers_both_kinds(self):
        self.head(6)
        self.assertEqual(self.flag(), ["+ Remove", "0:06.0", "+ Speed-up"])
        self.push("+ Speed-up")
        self.assertEqual(self.flag(), ["(End Speed-up)", "0:06.0", "✕"])
        self.head(4)                                          # before its start: cannot end there
        self.assertEqual(self.flag()[0], "(End Speed-up)")
        self.push("End Speed-up")
        self.assertEqual(self.fast(), [])
        self.head(9)
        self.assertTrue(self.p.timeline.canvas.find_withtag("draft"))
        self.assertIsNone(self.saved())                       # unfinished: only in the view
        self.push("End Speed-up")
        self.assertEqual((self.rows(), self.fast()), ([], [(fd(6), fd(9))]))
        self.assertEqual(self.saved()["fast"], [[fd(6), fd(9)]])
        self.assertFalse(self.p.timeline.canvas.find_withtag("draft"))
        self.assertEqual(self.flag(), ["Speed-up 1", "(Start)", "0:09.0", "End", "+"])

    def test_flag_changes_only_the_named_block(self):
        self.load([("00:00:02", "00:00:12")], [self.F])       # they overlap
        self.p.fast_list.select(0)
        self.head(10)
        self.push("Start")
        self.assertEqual((self.rows(), self.fast()), ([("00:00:02", "00:00:12")], [(fd(10), self.F[1])]))
        self.head(16)
        self.assertEqual(self.flag(), ["Speed-up 1", "(Start)", "0:16.0", "End", "+"])
        self.push("Start")                                    # disabled
        self.assertEqual(self.fast()[0][0], fd(10))
        self.push("+")
        self.assertEqual(self.selection(), (None, None))
        self.assertEqual(self.flag(), ["+ Remove", "0:16.0", "+ Speed-up"])

    def test_draft_keys_and_cancel(self):
        self.head(3)
        self.push("+ Remove")
        self.key("Escape")
        self.assertIsNone(self.p.timeline.draft)
        self.push("+ Remove")
        self.head(5)
        self.key("i")                                         # start again from here
        self.head(8)
        self.key("o")
        self.assertEqual(self.rows(), [(fd(5), fd(8))])
        self.push("+")
        self.push("+ Remove")
        self.choose("b.mp4")
        self.assertIsNone(self.p.timeline.draft)

    def test_playhead_can_be_dragged_over_a_block(self):
        self.load([self.R], [self.F])
        before = self.saved()
        self.p.fast_list.select(0)
        self.head(11)
        self.drag(11, 13, FAST)
        self.assertAlmostEqual(self.seeks[-1], 13, delta=0.05)
        self.assertEqual(self.saved(), before)
        self.head(14)                                         # exactly on an edge: the edge wins
        self.drag(14, 16, FAST)
        self.assertAlmostEqual(self.p.timeline.items[1].end, 16, delta=0.05)
        self.p.segment_list.select(0)
        self.head(11)
        self.click(11, FAST)                                  # no movement: selects the block under the line
        self.assertEqual(self.selection(), (None, 0))

    def test_quick_second_press_on_a_block_drags_the_block(self):
        self.load([], [self.F])
        self.ev("<ButtonPress-1>", self.x(11), FAST)
        self.ev("<ButtonRelease-1>", self.x(11), FAST)
        self.drag(11, 13, FAST)
        self.assertAlmostEqual(self.p.timeline.items[0].start, 10, delta=0.05)

    def test_buttons_disappear_while_playing(self):
        self.head(3)
        for i in range(1, 9):
            self.p._on_playhead(3 + i * 0.15)
            self.pump(0.1)
        self.assertEqual(len(self.flag()), 1)
        self.p.tl_player.stop()
        self.pump(0.6)
        self.assertEqual(len(self.flag()), 3)

    def test_flag_stays_inside_the_canvas(self):
        c = self.p.timeline.canvas
        for t in (0, 20):
            self.head(t)
            x1, _, x2, _ = c.bbox("flag")
            self.assertGreaterEqual(x1, -2)
            self.assertLessEqual(x2, c.winfo_width() + 2)
        self.assertEqual(self.flag()[0], "(+ Remove)")        # nothing can start at the very end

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

    def test_leaving_the_panel_leaves_no_timer(self):
        self.load([self.R], [self.F])
        errors = []
        self.app.report_callback_exception = lambda *a: errors.append(a[1])
        self.open_panel("merge", "MergePanel")
        self.pump(0.4)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
