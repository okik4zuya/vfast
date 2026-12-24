---
name: timeline-migration
description: Moving Trim, Cut and Overlay to the zoomable TimelineView - approved plan (4 phases), shared interactions, phases 1 (foundation), 2 (Trim) and 3 (Cut) results, pending render-merge idea
metadata:
  type: project
  tier: T1
  created: 2026-12-23 05:11
  updated: 2026-12-24 11:11
---

# Timeline migration (Trim -> Cut -> Overlay)

Replaces phase 7 of [[voiceover-panel]]. User approved the plan on 2026-12-23 ("Mulai fase 1").

## Decisions
- **No facade** over the old `widgets/timeline.py` API: it would hide the gains (playhead, click-to-seek, double-click
  add). Each panel gets a real integration, like `CueTimeline`.
- Timeline moves out of the narrow right column to a full-width row under the panes (like Voiceover).
- Tracks: Trim = Keep + Clips (bulk rows); Cut = Remove + Speed-up (badge / Simulate untouched); Overlay = one Effects
  track, whole-video effects as a thin line; its still-frame canvas stays.
- Same interactions everywhere: click empty or block = seek to that point (block also selected); drag edge / body;
  double-click empty = add in that track (not Keep); wheel zoom, Shift+wheel pan; `I` / `O` = Start / End of the
  selected block at the playhead; `Delete` = delete with the existing confirmation. Voiceover keeps "click = cue start".
- Spec formats and renders do not change. Undo (Ctrl+Z) later, for all panels at once, after phase 4 (ask first).

## Phases (user click-tests after each panel; ask before the next)
1. Foundation - DONE, see below.
2. Trim - DONE, see below; waits for the user's click-test.
3. Cut - DONE, see below; waits for the user's click-test.
4. Overlay (has no timeline, RangeNav or playhead yet) - ON HOLD, covered by [[vfast-editor]].

## Phase 1 result (2026-12-23 05:11)
- `core/timeline_geom.py`: `Item.track`, `track_rows` (rows per track, empty track keeps a row, capped depth),
  `hit_test(open_resize=)`.
- `widgets/timeline_view.py`: `set_tracks(names, max_lanes)` + gutter (own canvas, so x mapping is unchanged),
  `track_at(y)`, `on_add_track(track, t)`, `click="point"`, `open_resize=True` (edge of an end=None item can be dragged;
  dragged back to the open end = None again). Defaults = Voiceover's behaviour.
- One change also for Voiceover: dragged edges now snap to 0 and to the exact video end too.
- `core/timeline_player.py` `TimelinePlayer`: PlayheadPoller + RangeNav with one owner of polling (moved out of
  `panels/voiceover.py`, there `self.tl_player`; `poller` / `nav` are still attributes). `on_preview_end` hook = Cut's
  `_resume_sim`.
- Not in phase 1: I / O / Delete keys, block styles for keep / remove / speed-up, thin whole-video line.
- Tests: 15 new; all 384 pass, one (`test_add_at_playhead_and_keys`) only when run alone: it needs keyboard focus and
  failed while two other test groups with windows ran in parallel (3 of 3 OK alone). Running three groups in parallel
  takes ~4 min instead of ~6.5. Screenshot of 1- and 2-track views checked.
- NOT verified: by the user in the real app (Voiceover must feel the same).

## Phase 2 result (2026-12-23 05:34)
- `widgets/range_timeline.py`: `RangeTimeline` (blocks addressed as (track, row); rows that cannot be drawn are left off;
  keys I / O / Delete via bind_all, off while typing; rows arriving mid-drag wait until release; `load_video` probes fps
  off-thread) + `TimelineBar` (hint, Fit, Full). Written for Trim AND Cut.
- `panels/trim.py`: fields stay the data, `_refresh_timeline` draws them, `_on_timeline_change` writes them, the spec only
  on release. Selection = the selected bulk row, else Keep. Double-click in Clips = 5 s clip. Delete never touches Keep.
- `widgets/segment_row_list.py`: `select` / `request_delete` public; deleting an earlier row keeps the same row selected
  (it used to jump to the next one; Cut benefits too).
- Trap: a label whose wraplength follows its own width under the panes changes the height -> panes resize -> the layout
  never settles and the app hangs. The hint is one clipped `tk.Label(width=1)` + tooltip.
- Test trap: `after()` from a thread needs a running mainloop, so tests set fps themselves.
- Verified: `tests/test_trim_panel.py` (19: 5 ran on the old timeline first), full suite, and the real App with real mpv
  (fps, seek, I key, playhead during a preview); screenshots 1100x720 and 760x520 (video there only 289x126 px).
- NOT verified: the user's real mouse; keys right after clicking the video while a field still has the focus.

## Phase 3 result (2026-12-23 06:07)
- **Decision (user, 2026-12-23): Cut starts EMPTY**, no default 0-5 s Remove row. Every row is a chosen range: 0-5 s is now saved
  and rendered also next to speed-up rows; `_effective_rows` is gone. Run without ranges only logs a message.
- `panels/cut.py`: `RangeTimeline` with Remove + Speed-up, full width below the panes; rows stay the data (`_refresh_timeline`,
  `_on_timeline_change`); block styles `remove` / `speedup`; labels "1 · 3x · 6.0 s". Nothing is selected after loading a
  video or after Delete (a held Delete key must not empty the list).
- Badge during a drag: `_schedule_push` is a throttle (max one per 150 ms), no longer a debounce that waits for a pause.
- `widgets/timeline.py` deleted.
- Bugs found and fixed on the way: Trim never started the playhead poller (line stood still in normal playback); a slow
  drag moved in 6 px steps in every timeline (it snapped to the playhead it was moving itself; now it snaps to where the
  playhead was at the press); deleting a row in one Cut list took the selection from the other; Tk error 150 ms after leaving Cut.
- Tests: `tests/test_cut_panel.py` (14 `Existing` passed on the OLD timeline first, 12 `OnTimeline`), +1 Trim, +2 view;
  shared `PanelBase` / `Mouse` live in `test_trim_panel.py`. 432 in total: 431 OK in the grouped run,
  `test_mpv_ranges...test_simulate_skips_removed_and_speeds_up` failed once under load (it reads position and mute in
  separate questions, which can straddle a boundary) and passed 3 of 3 alone.
- Verified in the real App with real mpv (generated mouse events): seek, badge while dragging, I key, Simulate playing and
  paused, row previews, join compared with the HEAD version, render 40 s -> 31.0 s; screenshots 1100x720 and 760x520.
- Player keys on the timeline (user report after phase 3): `MpvEmbed.bind_keys(widget)` gives the timeline canvas the same Space / arrows /
  Home / End as the video surface, in Cut, Trim and Voiceover; Overlay needs the same call in phase 4. Real mpv checked; +2 tests (434).
- NOT verified: the user's real mouse; frozen exe. At 760x520 the End fields are cut off in the right pane (drag the sash).

## Start / End flag on the playhead (approved flow, BUILT 2026-12-23 08:05 in `RangeTimeline`, for Cut and Trim)
- Flag in its own strip above the ruler (`TimelineView.TOP`, 0 for Voiceover), all drawn on the canvas. Nothing selected:
  `[+ Remove] time [+ Speed-up]`; block selected: `Speed-up 1 [Start] time [End] [+]` (Trim: `Keep` / `Clip 1`, `[+ Clip]`); range
  being made: `[End Remove] time [x]` + dashed block (`draft`, view only, dropped on a video change; I moves its start, O ends, Esc cancels).
- The user picks the kind on the button, never "last clicked track". `[+]` drops the selection (`on_deselect`): a click on empty track
  seeks but keeps the block selected. A button that would make a backwards range is greyed; the keys I / O are not limited.
- Buttons only while the picture stands still (`playing` = two small steps shortly after each other, because the player does not
  report it); time always shown. This was proposed, never explicitly confirmed.
- The line can be dragged, also over a block: a block's edge wins over the line, the line over the body. So right after a click on a
  block, dragging from that same spot moves the line, except a quick second press (double-click speed), which moves the block.
- Not built: `+R` / `+S` short labels (the full flag fits at 760 px).
- Verified: 8 new tests, real mpv in both panels (new range, Start, drag, play / pause), screenshots 1100x720 and 760x520.
  NOT verified: the user's real mouse.
- Full suite after it: 444 of 444 OK (2026-12-23), including the mpv test that failed once under load in phase 3.

## Transport buttons and hints removed (user's request, 2026-12-23 11:32)
- Cut, Trim, Voiceover: no transport buttons and no key hint under the video (`VideoPane(controls=False)`); `TimelineBar` (Cut, Trim)
  has only Fit / Full. Player keys, mpv's own bar and the playhead flag do the job. Overlay and Effects keep both (no timeline
  there); Overlay follows in phase 4.
- The I / O / Delete / double-click / wheel help is now nowhere in the UI (About lists only the player keys).
- Verified: `tests/test_video_pane.py` (2); full suite 445 of 446, `test_mpv_input...test_click_bindings_installed` failed once
  in the full run and passed 3 of 3 alone; real App + real mpv: arrow keys on the timeline in all three, screenshots 1100x720.
- Seen, not changed: an empty range list in Cut / Trim keeps ~200 px of blank room above its Add button (default CTkFrame height).

## Running the tests (from gui/, `rtk proxy ../venv-gui/Scripts/python.exe -m unittest ...`)
- Whole suite serially ~6.5 min (444 tests). In parallel groups ~3.5 min: `test_voiceover_panel` (split by class; do not
  forget the `GenBase` subclasses), the other voiceover / vo_record / voice_clean files, the rest. Compare the total.
- Tests that need keyboard focus fail when another group's window takes it: run `test_trim_panel` and `test_cut_panel.OnTimeline` alone, and re-run
  `test_voiceover_panel.Editing.test_add_at_playhead_and_keys` alone.
- A layout loop hangs a test forever: `faulthandler.dump_traceback_later(90, exit=True)` shows where.

## Pending: fewer renders (user 2026-12-23: "pending rencana penggabungan")
Voiceover copies the video stream, so merging Overlay into Voiceover saves a file, not an encode, and every voice
change would re-encode. Overlay inside the **Cut** render saves a real encode (overlay on source pixels / times, then
trim + speed in one graph). Proposal: merge the renders, keep the Overlay panel as the editor; "Include overlay" option
in Cut, maybe also in Voiceover for texts tied to narration. Open question: mostly blur or mostly text?

## Paging while playing (fixed 2026-12-24, all panels and the editor)
- Zoomed in, the playhead jumped back to the left at the end of the window while ruler, blocks and minimap box stayed: `TimelineView.set_playhead` moved the
  viewport but redrew only the playhead; clicks were then read against the new window. In the code since the Voiceover timeline (ce7bc77); the old test checked only the numbers.
- Now a page = one full redraw; paging kept (no smooth scrolling). On the last page `follow()` returns the same window but for rounding, hence the 1e-6.
- Tried by the user: works. 228 timeline, panel and editor window tests OK, one process per module; e2e tests and the other modules not run.
- **Running tests:** panel and editor window modules in ONE `unittest` process gave 111 failures of 228 (`TclError: image "pyimageN" doesn't exist`, "did not open"); each module in its own process: all OK.

## Change log
- 2026-12-24 11:11: Paging fix confirmed by the user; note on running test modules in separate processes.
- 2026-12-24 10:52: Paging redraws the whole timeline, 2 tests.
- 2026-12-23 11:56: Phase 4 and the render-merge idea on hold, covered by [[vfast-editor]].
- 2026-12-23 11:32: Transport buttons and hints removed in Cut, Trim, Voiceover.
- 2026-12-23 08:05: Playhead flag built.
- 2026-12-23 07:54: Playhead Start / End flow approved, to be built later.
- 2026-12-23 07:21: Resize cursor <-> over block edges (`TimelineView._on_hover`, all panels, +2 tests); Start / End proposal revised: on the playhead.
- 2026-12-23 07:07: Proposal for Start / End times on the timeline, under discussion.
- 2026-12-23 07:00: Player keys work while the timeline has the focus.
- 2026-12-23 06:07: Phase 3 (Cut) done, notes replaced by the result.
- 2026-12-23 05:37: Phase 3 notes for a new session, test-running notes; old timeline.py goes at the end of phase 3.
- 2026-12-23 05:34: Phase 2 (Trim) done.
- 2026-12-23 05:11: Created; plan approved, phase 1 done.
