---
name: range-navigation
description: Cut/Trim jump-to-range feature (field click seeks, ▶ per range row, Trim single ▶, timeline scrub) and the bulk_trim fix — design decisions, files, what is verified
metadata:
  type: project
  tier: T1
  created: 2026-11-04 07:25
  updated: 2026-11-04 07:25
---

# Jump to / preview a range (Cut + Trim) and the bulk-trim fix

## Why this design
User wanted one click to see the start/end of a range instead of Left/Right-arrow hunting. Rejected: per-row ⏮/⏭ buttons (row too dense in the ~345 px right pane) and a Start/Preview/End bar (Start/End duplicated "focus the field"). Final, user-chosen:
- **Field focus / Enter seeks** the player (paused) to that field's time. Only when the text is a valid time. Enter always seeks; focus-seek can be turned off by the "Jump when a time field is clicked" checkbox (`settings.json` key `seek_on_focus`, default on).
- **▶ per range row**, between the row number and Start (`SegmentRowList(on_preview=)`). Plays Start -> End then parks exactly on End. Cut has the option "▶ plays 2 s before and after the cut (join)" (`cut_preview_join`): lead-in to Start, jump to End, 2 s after.
- **Trim single**: one tall ▶ right of the Start/End fields. Bulk list shares the jump checkbox with it.
- **Timeline scrub**: dragging a handle shows that frame (`Timeline(on_scrub=)`), throttled ~80 ms, latest target wins.

## Code
`core/range_nav.py` (`RangePreview` phase player polling `time-pos` every 100 ms, `RangeNav`; no tkinter, injected player/timer), `widgets/preview_options.py`, `widgets/segment_row_list.py` (`on_goto`, `on_preview`), `widgets/timeline.py` (`on_scrub`), `widgets/mpv_embed.py` (`send_commands_async` = ordered commands on ONE thread, `seek_to`, `pause`, `seek_to_throttled`), panels `cut.py` / `trim.py`. Gotcha: `send_command_async` spawns a thread per command, so seek+pause could arrive swapped — use `send_commands_async` when order matters. SegmentRowList is used by Cut and Trim only (not Overlay).
Tests: `tests/test_range_nav.py` (12, fake player + manual timer, incl. stale-position-after-seek), `tests/test_bulk_trim.py` (6). Headless smoke of both panels without mpv passed (buttons log "mpv preview is not running" instead of crashing). Full suite 98 tests OK.

## bulk_trim fix
User report: 3 bulk segments -> only clip_2 and clip_3. Code cause: rows with an empty Start/End were skipped silently, and files are numbered by row. (Whether row 1 was empty or ffmpeg failed was never confirmed — no log.) Now `core/trim.py`: `row_problem` / `incomplete_rows` / `BulkResult`; every skip is logged with its reason, `clip_<row>` naming kept, summary line per run; Run Bulk Trim refuses half-filled/invalid rows (fully empty rows are skipped but logged). Decisions defaulted by me (user did not answer): keep row-number naming, refuse whole run on half-filled rows.

## Not verified
Real mpv + real video: seek ordering over IPC, ▶ stopping exactly on End, join sequence, scrub smoothness, row (~325 px) fitting a narrow pane. See `todo-list.md`. Related: [[cut-panel-mpv-embed]], [[trim-panel-redesign]].

## Change log
- 2026-11-04 07:25: Created. Implemented; ▶ moved from right of ✕ to the left of Start on the user's request.
