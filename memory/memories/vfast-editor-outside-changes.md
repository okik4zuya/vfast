---
name: vfast-editor-outside-changes
description: vfast Editor takes in changes that another program (Claude) writes to .edit.json while the video is open (built 2026-12-24, uncommitted) - merge rules, when it waits, the "follows" mark; core/cuetool.py (cues, set, look, anchor, check) and the skill vfast-voiceover on top of it; decisions, traps, tests, gaps
metadata:
  type: project
  tier: T1
  created: 2026-12-24 16:04
  updated: 2026-12-24 18:18
---

# Changes from outside, and the voiceover skill

Status: **built 2026-12-24, uncommitted, not click-tested by the user.** Belongs to the workflow in [[vfast-editor-script-page]].

## Decisions (with the user)
- `.edit.json` is the only source of the cues after the first draft; the plan is not read again. No export, no "Import plan" button, no new fields in the format.
- Claude changes texts directly in the edit, also while the editor is open; the editor reloads by itself.

## How the editor does it
- It always saved ~0.5 s after a change, but read the file only when opening: what others wrote was overwritten. Now `EditModel._disk` = (stamp, spec) of the file as last read or written here.
- `Watch` looks every 2 s; `Workspace._look_outside` calls `EditModel.take_outside()` when nothing is being done: not while recording, dragging, placing an overlay, saving, or typing (2 s).
- Before every save the same check runs, so a change that is still waiting is merged, not lost.
- `core/editmerge.py`: three-way. What one side changed is taken from it; both changed = the editor's stays and the message says so. Per cue: text, place, recordings apart. Clips + files + overlays as one thing.
- One step of undo. The Script page keeps what is in view where it is.
- A file that cannot be read, or not fully, is never half taken: after a second look it is copied to `.edit.json.bak` and the editor's edit stays.
- `editor/claim.py`: a window that follows also holds a "follows" object. `follows(video)`: None = not open, True, False = open in an editor from before this; then the tools refuse.

## `core/cuetool.py`
From `gui/`: `..\venv-gui\Scripts\python.exe -m core.cuetool cues|set|look|anchor|check <recording>` (head of the file). `set` skips a cue whose text is not `was` any more; `cueplan.edit_of` checks the
stamp again just before writing. `look` reads the original clip by clip, so no render is needed: 3 min of the paper-dcl video in 11 s. Anchors agree with the plan written by hand.

## Skill
`D:\coding\claude-skills\skills\vfast-voiceover` (junction in `~/.claude/skills`, uncommitted there): look -> plan -> revise -> learn style. `references/style.md` has only a starting point; rules come from the
user's finished cues, when they ask for it.

## Traps
- Comparing pictures in grey misses red against green of the same brightness: all three channels.
- The message beside "Voice" has room for about 55 letters at 760x520.

## Tests
`test_editor_outside` (20), `test_editor_outside_window` (4). Real window + `cuetool` as another program on a copy of the paper-dcl video: shown after about 1 s, a cue edited meanwhile stayed, undo OK.
All tests passed, 2026-12-24, in groups. Passed only when repeated alone (machine under load): `test_what_goes_with_a_clip_is_told`, `test_blur_stays_on_its_content`, `test_highlights_intro_recording`
(slow, 70-90 s alone: it was stopped, not proven to hang; the code before this work behaves the same).
**Fixed, older than this work:** after `test_cut_panel` in the same run all 18 tests of `test_editor_finish_window` failed (`image "pyimage1" doesn't exist`): the window left open there was still Tk's default
root. `WindowBase` now starts without one. That run also stood still in `test_editor_voice_e2e`: Tk's `mainloop` goes on until every window of the process is closed; `run_window` (`test_editor_e2e`) now quits when its own is. A subtest or a failing clean-up prints its own F: 36 F were 18 tests.
After both fixes everything that uses these helpers passed on the hidden desktop, except `test_editor_zen_e2e` `test_what_is_seen`: it takes pictures of the screen (passed on the visible one before the fixes).
Window tests run on a hidden desktop: `gui/tests/hidden_desktop.py`.

## Known gaps
No click test by the user. An editor that was started before this must be restarted once. The skill was not yet tried on a new video from start to end.

## Change log
- 2026-12-24 18:18: The test that seemed to stand still is only slow; order of tests fixed in `WindowBase`.
- 2026-12-24 16:04: Created.
