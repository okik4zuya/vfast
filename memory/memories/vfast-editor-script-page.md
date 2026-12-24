---
name: vfast-editor-script-page
description: Voiceover for silent screen recordings in vfast Editor (built 2026-12-24, uncommitted) - the workflow (Claude writes a cue plan, core/cueplan.py puts it in the edit, the user rewrites and records), the cue text box that grows, Ctrl+Up / Down from cue to cue, and the Script page with all cues; how it is built, measured typing delay, traps, gaps
metadata:
  type: project
  tier: T1
  created: 2026-12-24 13:10
  updated: 2026-12-24 17:10
---

# vfast Editor - writing the script of the cues

Status: **built 2026-12-24, uncommitted, not click-tested by the user.** Builds on [[vfast-editor-clips]] and [[vfast-editor-zen-mode]].

## Workflow (the user records the screen without speaking)
1. Cut and speed up in vfast Editor until the picture is final.
2. Claude looks at frames of the render and writes a plan in Markdown, `<base>_edit.vo-plan.md`.
3. `core/cueplan.py` puts its cues into `<base>.edit.json`.
4. The user rewrites the text of nearly every cue (Claude's text is not their style), records each cue, renders.

First real case: `D:\dosenberarti\paper-dcl\recording_2026-12-23_150807.mp4`, 18:07 after the edit, 17 clips, 29 cues, engine `recorded`. **Never open or write those originals from tests or
scripts: the user's text is in them.** Work on a copy.

## `core/cueplan.py`
From `gui/`: `..\venv-gui\Scripts\python.exe -m core.cueplan <video> [plan.md] [--dry-run]`. One cue = `### C01 ...`, a line with ``jangkar `v2` @ 7.3``, the text in `>` lines (head of the file).
Only adds; a cue at the same place is left alone; works while the video is open, except in an editor from before [[vfast-editor-outside-changes]]; keeps `<base>.edit.before-cues.json`. Tests: `test_cueplan` (5).

## 1. Cue page (`editor/inspector/voice.py`)
- The box is as high as its text: at least `BOX_H`, at most what the rest of the page leaves free in the panel, then a scrollbar. `_fit()`, called when idle after a key, another cue, another height of
  the panel (`Page.room_changed`) or of the page. In zen mode the panel is as high as the page, so there the box has its own limit: `ZEN_PART` = 40 % of the screen.
- ‹ › beside "Cue 8" and Ctrl+Up / Down: `Workspace.step_cue`, order `EditModel.cue_order` / `cue_beside`. Playhead to the start of the cue (stays when it has no place), focus stays in the box while
  typing, nothing while recording. Without a chosen cue they count from the playhead. In the text of an overlay the keys keep Tk's meaning.
- Cue after cue reuses the page (`CuePage.show`), as ClipPage does. Letters 13 instead of 12.

## 2. Script page (`editor/inspector/script.py`)
- Every cue: number, start (click = playhead there), "27 of 38 s" (", too long" in colour), state in words, "Open ›" (its own page, to record), box as high as the text. "Not heard: ..." for a cue without a place.
- Ways in: "Script" on the cue page, a button on Project (when there are cues), the ... menu. Out: ✕, Esc (first out of the box), or choosing a clip / overlay.
- `Page.FILLS`: the page takes the place of the scrolling panel and scrolls itself. Width 460, down to 300 so that the video keeps 380 (`Layout.page_width`); zen gives it the whole height.
- Canvas with one window item per cue; widgets are made only near the view. Heights come from one hidden "ruler" box.

**Choices**
- A cue chosen on the timeline, or a click on an empty track, does not close the page: it scrolls to the cue / only moves the playhead (`ScriptPage.leaving` tells a real close).
- Entering a box chooses its cue (so R and Delete mean that one, outside the box) but does not move the playhead; the time button and Ctrl+Up / Down do.
- Undo scrolls to the cue it changed.
- Plain `tk.Text`, not `theme.Textbox`: no scrollbar needed, and no endless timer per box.

## Measured (i5-6300U, window without mpv, one key down + up until drawn, median / p90)
| cues | cue page before | cue page now | Script |
|---|---|---|---|
| 29 | 52 / 54 ms | 65 / 75 ms | 50 / 53 ms |
| 200 | 120 / 137 ms | 136 / 152 ms | 136 / 149 ms |

At 200 cues the Script page itself takes 31 ms of that (`page.sync`); the rest is saving, warnings and the timeline, as before. Opening it: 0.6 s (29) and 0.8 s (200), about 1 s with the real video and mpv.

## Traps
- **Bug fixed, older than this work (in 69f3bc6 too):** `EditModel.update_row` threw away every field that was None, so typing in a cue whose clip was deleted lost its `"on": null` and the window failed with
  KeyError. Now only fields given as None are taken out.
- A Tk window ends at 32767 px, so one long frame inside CTkScrollableFrame cannot hold 200 cues.
- A Text that is not on the screen does not know its width: its display lines are wrong. Hence the ruler.
- `Text.count` returns other types in Python 3.11 and 3.13: called through `tk.call`.
- A test that sends `<KeyRelease>` needs the focus in the box first, else nothing happens.

## Tests
New: `test_editor_script_window` (19, also OK with Python 3.11). All 743 in three parallel groups, 16.5 min: 742 OK; `test_editor_zen_e2e` `test_what_is_seen` failed there (screen grabs) and passed alone.
In one lone run `test_recording_and_moving` found no "Move on the video"; then OK 4 of 4 (3 of 3 on the old code). Probably the test: it waits for the panel to be seen, which it is already, not for the overlay's page.
Both pages looked at in 760x520, 1280x700, 1366x768 and zen, with a copy of the real video.

## Known gaps
No click test by the user; only 100 % Windows scaling; at 760x520 the cue page box is only 44 px high (no room), the Script page is the better place there; typing with 200 cues is slower (above).

## Change log
- 2026-12-24 17:10: The importer works with an open editor: [[vfast-editor-outside-changes]].
- 2026-12-24 13:13: Session end: status, todo (flaky zen test) updated.
- 2026-12-24 13:10: Created; both parts built and tested.
