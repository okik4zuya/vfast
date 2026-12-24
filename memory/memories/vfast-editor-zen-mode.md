---
name: vfast-editor-zen-mode
description: Zen mode of vfast Editor (built 2026-12-24, committed 69f3bc6) - video fullscreen (F11, button, menu), timeline floats at the bottom on pause or hover, panel follows the selection, H hides both; trial numbers, how it is built, differences from the plan, gaps
metadata:
  type: project
  tier: T1
  created: 2026-12-24 08:29
  updated: 2026-12-24 12:05
---

# vfast Editor - zen mode

Status: **built 2026-12-24, committed (69f3bc6), not click-tested by the user.** Read "As built" first; the plan below it stays as the reason why. Builds on [[vfast-editor-clips]].

## Trial (2026-12-24, 1366x768 at 100 %, real mpv; nothing of the plan had to change)
- Pointer: `winfo_pointerxy` is right over mpv too (15 us a call); `WindowFromPoint` + `GetAncestor` tells whether our window is what is seen there.
- mpv's bar: `script-message osc-visibility never|always no-osd` in the running player; `user-data/osc/visibility` reads it back.
- Tk frames over mpv: 0 of 193 screen grabs changed while the video played, 0 frames dropped, also when shown and hidden 10 times. A paused picture is whole again after hiding.
- Play / pause: `observe_property pause` on an open pipe tells it 2-11 ms after the key; at the end of the video it says pause by itself.
- Covered: timeline 175 px = 23 % of the picture, with a Text page (the tallest usual one) 35 %.

## As built
- `editor/zen.py`: `Rules` (pure: who is seen when; `GRACE` 1.5 s, `LEAVE` 1.0 s) and `Zen` (the same widgets, `place` instead of `grid`; a tick of 80 ms reads the pointer). Nothing is built anew or loaded.
- `Layout.set_zen / toggle_zen / zen`, `Workspace.playing` (from `ClipEmbed.on_playing`, sure; `EditTimeline.playing` is still the guess and unchanged), `ClipEmbed.set_bar`, `mpv_ipc.watch_property` (additive),
  `theme.Tip` and `theme.zen_icon`, `Stage.on_drag`.
- The row of buttons gets, only in zen mode: "! n" (problems, opens Project), undo, redo, ..., Render, Hide (H). The ... menu gets "Project" only in zen mode.

**Choices and differences from the plan**
- While an overlay is moved ("Move on the video") the timeline is away the whole time, not only during the drag, and the pointer does not call it: the text to be moved often stands at the bottom. The panel stays (Done moving) and goes during the drag.
- H also works while playing: shows both until H or the next Play. After H with the pointer on the timeline, it has to leave first.
- A block chosen on the timeline while the video plays brings the panel as long as the timeline is there.
- H hides a pinned panel too. A page that is asked for (F1, Render) ends H. The small recording box stays also after H: the microphone is on.
- Messages appear at the bottom centre while the timeline is away (else "Go to a moment inside a clip" would be lost).
- Another video opened in zen mode goes on in zen mode.
- Space twice while PLAYING (pause, play) shows the timeline once for 1.5 s: a pause has to bring it at once.

**Traps**
- Tk forgets the usual size of a maximised window when it goes to fullscreen from there: `Zen` makes it normal first and maximises again after.
- `unbind(seq, id)` of Python 3.11 removes all bindings of that event: bind once, never unbind.
- CTk's `place` refuses width / height: use `relwidth` / `relheight`.

**Known gaps:** no click test by the user (tests make the pointer up; the real one was moved by a script for hover and for the word on the button); a second monitor and Windows scaling other than 100 % not tested; volume can only be changed in the usual mode or with the
wheel over the picture (mpv's own binding, seen in its list, not tried); the text of a cue is not seen while it is recorded (the box shows time, bar, Stop); a new Text stands where the timeline covers it while paused: H or Move.

Tests: `test_editor_zen` (rules), `test_editor_zen_window` (no mpv), `test_editor_zen_e2e` (real window and mpv; `VFAST_SHOTS`). 717 tests in three parallel groups, 15 min: all OK but `test_voiceover_panel` `test_render_reports_skipped_then_writes_vo`
(60 s limit under load), OK alone. `test_editor_zen_e2e` and `test_editor_e2e` also pass with Python 3.11. Every state looked at in 1366x768 (= this screen), usual mode in 760x520.

**Open question (asked in the report, not answered):** should the text of the cue be readable while it is recorded, for a user who reads from it?

## Decided by the user
- Z1. Video fullscreen; the timeline floats at the bottom and appears when the pointer goes there.
- Z8. **Pause also brings up the timeline**, not only the pointer.
- Z11. **H hides timeline and right panel together, H again shows them** (not while typing). Not Tab. The pointer at the bottom also brings them back; a pause does not.
- Z13. **A button for zen mode besides F11** (user). Place proposed by Claude: at the right end of the button row of the timeline, beside Fit - that row is there in both modes, so the same
  button at the same place goes in and out; also "Zen mode  F11" in the ... menu. `test_editor_window.test_menu` lists the menu entries exactly: extend it.
- Z2. **The right panel follows the selection, not the pointer.**

## Proposed by Claude; the user allowed all of it as it is (2026-12-24), Z6 and Z10 confirmed
Right panel:

| situation | panel |
|---|---|
| nothing selected | hidden; Project does not come up by itself |
| click on a clip, overlay or cue | floats at the right, above the timeline, as high as its content |
| click on another block | stays, content changes |
| Esc, or click on an empty part of the timeline | selection gone, panel gone |
| video plays | panel and timeline go, both come back on pause |
| typing | never goes by itself |
| dragging an overlay on the video | gone during the drag |
| recording | shrinks to time, bar and Stop |
| Render, Settings or Project opened | stays until closed |

- Z3. A pin keeps it, also while playing. Warnings are a small mark on the timeline and do not open the panel.
- Z4. F11 in and out. Esc in steps: end typing, drop the selection, leave zen mode.
- Z5. While playing: the timeline goes about 1 s after the pointer has left, never during a drag; hovering does not pause. While paused it stays, wherever the pointer is.
- Z9. H (Z11) is for a free view of the paused frame, e.g. text at the bottom.
  Dragging an overlay hides both; a pause the editor makes by itself for that does not bring up the timeline.
- Z5b. No header: Undo and Render move into the button row of the timeline.
- Z10. Space twice quickly (the user's way to find a split point) must not make anything flicker: after Play, timeline and panel stay until the video has played 1.5 s without a stop
  (value to be tried); a pause before that changes nothing; pointer on the timeline = never hidden. Not yet confirmed.
- Z12. A small "Hide (H)" button in the button row of the timeline; H in the F1 list.
- Z6. Panels solid, not see-through, in the first version.
- Z7. Built after the merge / split / mute phase, before packaging: it has to hold those buttons too. Order in [[vfast-editor-merge-split-audio]].

## Try first (done, see "Trial")
1. Pointer over the video: mpv's own window gets the mouse (`mpv_embed.py`, EnableWindow), Tk sees no motion there. Idea: read the pointer position on a timer.
2. mpv's own controls (`--osc=yes`, always visible) are at the bottom, where the timeline comes: switch them off in zen mode.
3. Tk frames over the embedded mpv: drawn on top, no flicker? See-through would need a separate window, which may take the keyboard focus.
4. 1366x768: panel + timeline hide much of the picture.

Code: `editor/layout.py` is a grid of header / stage + panel / bottom (stage and panel side by side), so zen mode needs a second arrangement of the same widgets.

## Handoff (written 2026-12-24 09:43, after the small phase; done)
- Two steps: A. the throw-away trial above, in the scratchpad, no change in the repo; B. build. When the trial shows that something of Z1-Z12 cannot work as written, tell the user before building.
- mpv is started with `--osc=yes` and `osc-visibility=always` (`widgets/mpv_embed.py` `load`); that widget is shared with the old panels, so changes there are additive.
- Mouse on the picture today: a click plays / pauses; "Move" of an overlay works on a still frame (`editor/stage.py`, `Layout.moving`).
- `EditTimeline.playing` guesses from two small steps; Z8 and Z10 need a sure and quick play / pause state: check what the player's listener can give before building on the guess.
- New since the plan and also to be reachable in zen mode: `,` `.`, Sound On / Mute, "Add videos at the end...", "Each clip as a file". Project has no block, so zen mode needs a way to open it and the ... menu (open question).
- Tests: focus dependent window tests fail now and then when three groups run at once; rerun those alone.

## Change log
- 2026-12-24 12:05: Committed by the user (69f3bc6).
- 2026-12-24 10:36: Session end: open question added.
- 2026-12-24 10:14: Trial done, built, tests written; differences, gaps and files.
- 2026-12-24 09:45: Z13, a button.
- 2026-12-24 09:43: Handoff added.
- 2026-12-24 08:50: Key decided: H instead of Tab.
- 2026-12-24 08:48: Z10 (delay after Play), Z11 (key open).
- 2026-12-24 08:42: Pause shows the timeline (user); Tab for both; voice phase no longer before it.
- 2026-12-24 08:29: Created from the discussion after phase 8.
