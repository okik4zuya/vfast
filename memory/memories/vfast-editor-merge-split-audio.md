---
name: vfast-editor-merge-split-audio
description: vfast Editor small phase (built 2026-12-24, committed as cd6e324) - several files at once, each clip as its own file, mute per clip or all, frame steps with , and .; how it works, choices made; adding an audio file is still only a plan; order of the phases before packaging
metadata:
  type: project
  tier: T1
  created: 2026-12-24 08:29
  updated: 2026-12-29 14:33
---

# vfast Editor - merge, split into files, mute, add audio

Status: **M2, M3, M4, M8 built 2026-12-24, tried and committed by the user (cd6e324). M5 and M6 are plan only.** Builds on [[vfast-editor-clips]].

## Decided
- M1. All of it goes into the normal flow of the editor, no separate tools. The panels of the old vfast (Merge, Add Audio, Remove Audio) stay as they are and are not reused:
  a simpler engine, and Add Audio cuts the video when the audio is shorter (`-shortest`).
- M2. **Merge:** the dialogs of Open and Video... take several files; also a way to add at the end. The order is changed on the timeline.
- M3. **Split into files:** Render page gets "One video / Each clip as a file" -> `name_01.mp4`, `name_02.mp4`; with clips selected, only those.
- M4. **Remove audio:** Sound On / Mute on the clip page, "Mute all clips" on Project. The voice is still heard.
- M5. **Add audio (later, with the voice phase):** button "Audio..." beside "Video...". A narration file becomes a take of a cue, built together with [[vfast-editor-voice-edit]] (so it gets trim, split, speed).
- M6. **Background music** (own track, volume, fade, quieter under the voice) comes after 0.1.0, unless the user says it is a main need (asked, not answered). **2026-12-29: it is a main need; plan in [[vfast-editor-music]].**
- M8. **One frame back / on with `,` and `.`** (user, 2026-12-24), can be held down, not while typing; also outside zen mode, so built in the small phase. Why: the user finds a split point by
  pressing Space twice quickly; the smallest step now is 1 s. A step is one frame of the project on final time, also across clip borders. Add to the F1 list.

## Order (M7)
Decided by the user (2026-12-24): 1. Small phase: M2, M3, M4, M8. 2. Zen mode (built, uncommitted) - [[vfast-editor-zen-mode]]. 3. Packaging ("Handoff to phase 9" in [[vfast-editor-clips]]).
**Not now, plan only:** editing the voice and with it the narration file (M5) - [[vfast-editor-voice-edit]].
Phase numbers are not given yet.

## How it was built
- **Several files:** `workspace.by_name` sorts by name, numbers as numbers (Windows gives no useful order). `clipedit.insert` takes a list, one undo step. Video... = at the playhead; "Add videos at the end..."
  is on the Project page (a menu under Video... was the other idea: one more click for the usual case). Open with several: the first by name is the project (size, rate), the others behind it; when it
  already has an edit nothing is added, so opening the same files again does not double them. Unreadable files are named, the rest is used.
- **Mute:** clip key `"mute": true`, stored only when on, so old signatures stay. It wins over `fast_audio` "keep". Everything muted and no cue = no audio track, the picture copied when untouched.
  The clip files have no sound, so muting never encodes a picture again. Lua: 5th element of a seg, only when muted.
- **A file per clip:** `clip_render.EachRender`, output `<base>_clips/<base>_01.mp4` (draft: `<base>_clips_draft/`). Own folder: beside the video there may be recordings with such names. Numbered by place on
  the timeline, also when only the selected clips are rendered. Shares the clip files with the whole video; cleans up only when all clips were rendered. Stop or an error keeps the finished files.
  A cue belongs to the clip it starts on; what goes on after that clip is cut off, told before Start. Files of an earlier render with more clips are told, never deleted.
- **Frame steps:** `Workspace.step_frame` counts from its own position when steps come within 0.6 s, so a player that lags behind loses none.
- Trap in tests: `test_clip_render.Base` makes a source that begins 0.023 s late, so file second 6.0 shows frame 179; compare with the whole render, not with counted numbers.
- Tests: `test_editor_files` (real ffmpeg), `_window`, `_e2e` (real mpv).

## What the engine had and lacked before (read on 2026-12-24)
- Merge: other sizes, rates and rotation already work (`clip_render.fit_filters`). `Workspace.add_video` takes one file and puts it at the playhead (splitting the clip there).
- Files per clip: `ClipRender` always writes one output. A run per clip with a cut-down spec would use the same clip files (`sig` does not know the position), BUT `_tidy` and `_keep_only`
  delete the clip and voice files a run does not use: clean up only after the last one. `rendered.json`, progress, Stop, the Done page and existing files of the same name are made for one output.
- A cue that goes on beyond its clip is cut at the end of the file: warn before Start.
- Mute: `original` only acts under cues, `fast_audio` only on clips with speed. Needs a key per clip in the spec, `ClipRender._original` (silence for that run; `sound_runs` must not join a muted and
  an unmuted clip) and the preview (`vfast_clips.lua` mutes sped-up clips already). Everything muted and no cue: decide between no audio track and a silent one.

## Change log
- 2026-12-29 14:33: Audio files as projects and as results have their own plan, [[vfast-editor-audio]].
- 2026-12-29 04:46: M6 now has its own plan, [[vfast-editor-music]].
- 2026-12-24 10:36: Zen mode in the order marked as built.
- 2026-12-24 09:43: Tried and committed by the user (cd6e324).
- 2026-12-24 09:27: Small phase built: M2, M3, M4, M8.
- 2026-12-24 08:48: M8, frame steps.
- 2026-12-24 08:42: Order decided by the user; voice phase and narration file put off.
- 2026-12-24 08:29: Created from the discussion after phase 8.
