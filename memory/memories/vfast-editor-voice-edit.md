---
name: vfast-editor-voice-edit
description: Plan (not built) for editing recorded or generated voice inside vfast Editor - trim, split, speed, fit to available time, waveform, volume per cue, next to re-recording takes; rules per take, what the code needs, open points
metadata:
  type: project
  tier: T1
  created: 2026-12-24 08:18
  updated: 2026-12-24 08:42
---

# vfast Editor - editing the voice (plan)

Status: **plan only, from a discussion on 2026-12-24. The user: save it to the plan, do NOT implement it yet (said twice); it comes after packaging unless the user says otherwise.** Builds on [[vfast-editor-clips]].

## Why
A cue can be recorded, played, moved, and its takes chosen or removed. It cannot be cut, sped up or made louder. When the words are right but the timing does not
fit the video, the user has to record again or change the video clip. Editing a take file in another program is no way out: the spec keeps the old length, and the
render plays exactly that length.

## Decided by the user
- V1. Recording a new take stays, beside the editing.
- V2. Saved as a plan now, implemented later.

## Proposed by Claude, not objected to, not explicitly confirmed
Tools, on the voice block in the timeline, like a video clip:
- V3. **Trim:** drag an edge, can be pulled back.
- V4. **Split (S)** at the playhead. A slip in the middle = split twice, delete the middle, move the rest.
- V5. **Speed per cue** 0.8x-1.5x, pitch kept; a warning above about 1.25x.
- V6. **Fit to available time:** works out the speed that ends the voice at the next cue. Over 1.5x: suggest trim or a new take.
- V7. **Waveform** in the voice block. Volume per cue may come along (small).
- V8. Not in the first version: crossfade, manual noise removal, editing by text.

Rules:
- V9. The audio file is never changed; all of this is data in the spec.
- V10. Trim and speed belong to the **take**, not the cue: choosing another take brings back its own edit.
- V11. A new take starts clean (no trim, 1x).
- V12. After a split both cues use the same file; recording or removing a take in one leaves the other alone. So one wrong sentence = split around it, record only that part.
- V13. The list of takes shows the edit (`Take 2 · 6.4 s · 1.1x · trimmed`) with a Reset.
- V14. Other cues do not move when a voice gets shorter: a cue stays on its moment of the video.
- V15. The same tools for ElevenLabs clips, without using credits. Generating again resets the trim.
- V16. ~~Its own phase before packaging.~~ Put off by the user; order in [[vfast-editor-merge-split-audio]] (M7).

## Open
- Text at a split: Claude's last proposal is a copy of the whole text in both cues, the user deletes what does not belong. Asked, not answered.

## What the code needs (read on 2026-12-24, nothing tried)
- Reverses the rule "speech is never sped up" (spec section of [[vfast-editor]], head of `editor/cue_player.py`, `voiceover.spec_speed`).
- `core/voiceover.py`: `_sanitize_take` / `_sanitize_clip` drop unknown keys, so in / out / speed must be added there; `Placement` has only path, start, duration;
  `timeline_graph` reads each file from its beginning (`amovie`, `atrim=end_sample`): needs a start, `atempo`, a short fade at cut edges. The old Voiceover panel uses the
  same functions: additive only.
- Length of a cue: `editspec.cue_seconds`, `voiceover.measured_seconds`, `cue_budget`; learned words per second must come from the unedited take.
- A take's file is named after cue and take (`take_file_name`); after a split two cues point to one file, so a new take must not get a name already in use
  (`Recording.start` already skips existing files).
- Text of a split cue no longer matches `text_hash` ("another text" on the take): decide what the page says.
- `editor/cue_player.py`: start, end and speed for the voice player. `edit_timeline.py`: cue edges are not draggable now (`track != "voice"`), S works on clips only: with a
  cue selected it must split the cue.
- Picture files are not affected, only the sound is made anew.

## Change log
- 2026-12-24 08:42: Put off by the user, not part of the phases before packaging.
- 2026-12-24 08:29: Order of the phases linked.
- 2026-12-24 08:18: Created from the discussion after phase 8.
