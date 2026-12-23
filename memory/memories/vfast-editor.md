---
name: vfast-editor
description: PLAN (nothing built yet) for vfast Editor, a separate one-window app in this repo that edits one video on one timeline (Remove, Speed-up, Overlay, Voice) - decisions, layout, data model, time mapping, two-step render, prototypes, phases, packaging as a zip
metadata:
  type: project
  tier: T1
  created: 2026-12-23 11:56
  updated: 2026-12-23 11:56
---

# vfast Editor - plan

Status: **plan only, no code**. Design discussed with the user on 2026-12-23; ask before starting each phase.

## Why
Cut, Overlay and Voiceover are separate panels working on separate files. Overlay and cue times refer to the video AFTER the cut, so
changing a cut shifts everything, and Cut -> file -> Overlay -> file encodes twice. The editor does it all in one place, on source time.

## Decisions
Confirmed by the user (2026-12-23):
- E1. A **separate app** with only the editor. The current vfast GUI stays as it is; its panels are NOT retired.
- E2. The mockup layout below (clean, minimal, one inspector).
- E3. **No project folder.** The video is the project.
- E4. Distribution: a **zip with one folder** (PyInstaller onedir). ffmpeg is not embedded by PyInstaller, it is a plain file in `bin/`.
- E5. Editing happens once; the render may run in steps.

Proposed by Claude, user did not object, never explicitly confirmed (mention when it comes up):
- E6. Name "vfast Editor", own version file starting at 0.1.0 (the user first said "0.2.0"; vfast itself is 0.1.2 and lives on beside it).
- E7. Same repo; shares `gui/core` and `gui/widgets`. Changes there are **additive only** (new parameter with the old default).
- E8. CustomTkinter stays (Qt would mean rewriting timeline, mpv embed and inspector).
- E9. Original sound during a cue: Mute (default) / Quiet / Keep. Outside cues it always plays. Differs from the Voiceover panel, which
  always drops it (D22 in [[voiceover-panel]]).
- E10. One video per project in 0.1.0; several videos on one timeline is a later question.

## Layout (from the mockup shown in chat)
```
+--------------------------------------------------------------------------+
| [icon] recording_12-22.mp4 v   Saved                    [undo]  [Render] |   Render = the only accent-coloured button
+---------------------------------------------------+----------------------+
|                                                   | Inspector:           |
|                 mpv preview                       | only the selected    |
|                                                   | block, else Project  |
+---------------------------------------------------+----------------------+
| Add  Remove  Speed-up  Overlay  Voice          Result view   -  +   Fit  |
|            0:00      0:40      1:20      2:00      2:40                   |
| Remove          [##]                          [###]                      |
| Speed-up             [ 3x      ]                                         |
| Overlay     [Text]                  [Blur  ]                             |
| Voice                 [Cue 1   ]           [Cue 2]                       |
+--------------------------------------------------------------------------+
```
- Inspector states: Project (nothing selected: length before -> after, original sound, voice source, microphone), Remove, Speed-up (2x/3x/4x..),
  Overlay (type, text, colour, size, image, position), Voice (text, takes, Record / Generate, fit), a warning with a fix button, Recording,
  Render (quality, output, Start / Draft 480p), Rendering (step 1 Picture, step 2 Voice, Stop), Done (Play, Open folder).
- No dialogs for rendering, no sidebar, no log console on screen (a log file + "Details" on failure).
- No Start/End flag on the playhead: `Start` / `End` buttons in the inspector take the playhead time; keys I / O / Delete stay.
- Block colour marks the kind; each track also has a name and an icon. A problem block has a dashed outline and "!".
- Start screen: "Open a video" + Recent. File name (top left) opens a menu: other videos of the same folder, Open.., Recent.
- Not drawn yet: ElevenLabs settings, the list of takes, overlay text style, image overlay, the "bin/ not found" screen. All go in the inspector.

## Files on disk
- `<video base>.edit.json` beside the video: the spec (like `.cut.json`, through `core/sidecar.py`).
- `<video base>.edit/` : `voice/` (clips and takes), `picture-<sig>.mkv` (cached step 1), `voice-<sig>.flac`.
- **Trap:** the Voiceover panel stores takes in `<base>.voiceover/` named by cue id (`c1`, `t1`). The editor must use its own folder, else both
  overwrite each other's takes. `core.voiceover.cache_dir(video)` has the folder hard-coded: needs an additive way to choose it.
- Recent list and last folder: own settings keys (`editor_*`) in `core/settings.py`.
- Moved / renamed video: Recent offers "Locate..", and to bring the `.edit.json` + `.edit/` along from the old place.
- Read-only folder: tell the user when the video is OPENED, not when saving fails.
- Import on first open: offer to take over an existing `<base>.cut.json` (same source time). `.overlay.json` / `.voiceover.json` belong to the
  cut result, on another clock: not imported in 0.1.0.

## Spec (`core/editspec.py`, version 1)
```
{"version": 1,
 "remove":  [{"id": "r1", "start": "00:00:28.000", "end": "00:00:40.000"}],
 "fast":    [{"id": "f1", "start": "..", "end": "..", "factor": 3}],
 "fast_audio": "mute" | "keep",
 "overlay": [{"id": "o1", "type": "text", "start": "..", "end": "..", ...keys of core/overlay.py}],
 "voice":   {...the voiceover spec keys: engine, voice_id, model_id, recording, cues...},
 "original": "mute" | "quiet" | "keep",
 "source":  {...fingerprint}}
```
- **All times are SOURCE time.** A cue has a source start; its length is in OUTPUT time (speech is never sped up).
- Reuse the sanitizers: `overlayspec.clean_effect`, `voiceover.sanitize_spec` for the `voice` part, `segspec` for ranges.
- Factor per speed-up block (the mockup shows it in the block). `cut.plan_segments` / `build_filter` / `ranges_payload` + the Lua script have ONE global
  factor today: either extend them additively, or start with one global factor. Decide in phase 1; recommended: extend.
- Undo = snapshots of the spec (max ~100), one per finished gesture / typing pause. Undo never deletes or restores audio files; recordings are
  never deleted automatically.

## Time mapping (`core/timemap.py`, pure)
- `TimeMap(plan)`: `to_output(t)`, `to_source(t)`, `output_length`, `is_removed(t)`. Built from `cut.plan_segments`, the single source of truth.
- Monotone, so one overlay interval maps to one output interval; an interval wholly inside a removed part has length 0 -> dropped + warning.
- A cue's block on the timeline ends at `to_source(to_output(start) + clip length)`: 10 s of speech inside a 3x part covers 30 s of source.
- A cue that starts in a removed part is a warning with "Move after it"; never moved silently (vfast rule: report, don't fix).
- **Risk: drift.** Each segment goes through `fps=`, so its real length is a whole number of frames, and concat pads the shorter stream. With many segments
  the real output can differ from the computed time by up to about a frame per segment. Snap segment borders to source frames, count output frames
  the same way, and TEST with 50+ segments: marker positions measured in the rendered file vs `to_output`.

## Render: two steps, one video encode
1. **Picture** (`picture-<sig>.mkv`): cut + speed-up, then overlays, in one ffmpeg graph. Audio: the original sound after cut / speed as FLAC, so
   AAC is encoded only once, in step 2.
   - Overlays go AFTER the concat, with times mapped by `to_output`. Cutting does not scale, so pixel coordinates stay valid. Then no `split` per
     segment is needed (a filter output can be used only once, unlike `[0:v]`), and removed frames cost no overlay work.
   - Needs: `overlay.build_filter(input_label=...)` (today it reads `0:v` / `0:a` and ends in `[outv]`, which clashes with cut's `[outv]`; its `v1..`
     labels also clash with cut's `v1..`: add a prefix).
   - Graph through a file (`-/filter_complex`), not the command line (Windows 32k limit).
   - `<sig>` = hash of remove + fast + overlay + quality + source fingerprint + a pipeline version. Unchanged -> step 1 is skipped. Keep only the newest file
     (about as large as the result). Write to `.part`, rename when complete, so Stop never leaves a file that looks valid.
2. **Voice + mux**: `voiceover.build_timeline_audio` with starts from `to_output` -> FLAC; then the original sound (muted / lowered in the cue spans) +
   voice -> AAC, video `-c:v copy`. No `-shortest`. `build_mix_command` cannot be used as is (it drops the original sound).
   - Without cues: step 2 is only the AAC encode + copy.
- Narration changed only -> only step 2 runs. This answers the objection in [[timeline-migration]] ("every voice change would re-encode").
- Overlay type `mute` acts on the original sound: handle it in step 2 with the same mute spans, not in the overlay graph.
- Draft = the same pipeline at 480p, fastest preset, own signature. It is also the exact preview if the live one falls short.
- Output `<base>_edit.mp4` beside the video; never the source itself.

## Preview
- Remove / Speed-up: exists (`vfast_ranges.lua`, Simulate) -> "Result view".
- Overlays: **prototype P1.** Live in mpv with `set_filters` (single-input graph, source time; images via `movie=`). Dragging: mpv owns the mouse over the video,
  so either a Lua mouse binding that reports positions, or fall back to the still-frame canvas of the Overlay panel.
- Voice with Result view: **prototype P2.** Today's preview is one external track in the same mpv; in Result view it would be skipped, sped up
  and muted together with the picture. Idea: a second, audio-only mpv plays the voice FLAC on OUTPUT time and is re-synced on seek, pause and at every
  segment border. Measure the offset; target < 100 ms. Fallback for 0.1.0: Draft render, and cue-by-cue playback.

## Code layout
```
gui/editor_main.py          entry point (window, start screen)
gui/editor/                 window.py, inspector/ (one file per state), edit_timeline.py, undo.py, recent.py
gui/core/editspec.py, timemap.py, edit_render.py      pure / no Tk, tested first
gui/EDITOR_VERSION          0.1.0
editor.spec, build-editor.bat
```
- Reuse: `MpvEmbed`, `TimelineView`, `TimelinePlayer`, `SpecSession`, `vo_record.TakeRecorder`, the ElevenLabs client.
- `EditTimeline` subclasses `TimelineView` with 4 tracks (items addressed by id); do not bend `RangeTimeline`, whose playhead flag is not wanted here.
  New block styles are added to `STYLES`, existing ones untouched.
- Keep files small: no second 1700-line panel.

## Phases (stop and ask after each)
0. **Before starting:** user click-tests Cut and Trim, then the uncommitted timeline work is committed (only when the user asks for the commit).
   The editor builds on that timeline.
1. **Prototypes + engine.** P1 and P2 as throw-away scripts in the scratchpad; report what works. Then `timemap`, `editspec`, `edit_render` with
   tests on real ffmpeg: drift test, overlay position and time after a cut, voice onset after cuts and 3x, sound muted only under cues, cache reuse
   (second render with changed text does not touch the picture), Stop leaves nothing half-done.
2. **Window**: start screen, Recent, video, timeline, inspector for Project / Remove / Speed-up / Overlay, undo, warnings, Render.
3. **Voice**: cue text + budget, Record with takes, ElevenLabs Generate, fit, sync per P2.
4. **Finish**: Draft, keyboard pass, 760x520 and 1366x768 checks, error screens, long real recording (~55 min).
5. **Packaging**, see below.
Each phase: old test suite must stay green (446 tests on 2026-12-23), new tests, screenshots, then a click-test by the user.

## Packaging
```
vfast-editor/  vfast-editor.exe, _internal/, bin/ (ffmpeg, ffprobe, mpv, models), assets/
```
- Onedir like `gui/recorder.spec`, but `bin/` and `assets/` are copied by `build-editor.bat`, not listed in the spec. Zip: `vfast-editor-<version>.zip`.
- `core/paths.py` `get_bin_dir()` / `mpv_script_path()` look only in `sys._MEIPASS` when frozen. Add: first `bin/` beside the exe if it exists, then the old
  way, so `vfast.exe` (onefile) and the recorder keep working.
- Sizes: ffmpeg 187 + ffprobe 187 + mpv 112 MB = about 485 MB unpacked; leave out `ffplay.exe` (188 MB). Zip size unknown until built.
- Started from inside the zip there is no `bin/`: show "Extract the zip first" instead of failing. SmartScreen may warn (unsigned).
- A small script to create the Desktop shortcut.

## Effect on older plans
- [[timeline-migration]] phase 4 (Overlay panel onto the timeline) and the pending "overlay inside the Cut render": on hold, the editor covers both.
- [[voiceover-panel]] phase 5 (cutmap suggestions): not needed inside the editor; on hold for the old panel.
- [[cut-speed-ranges]] Auto-mark (phase 3) would fit the editor too: consider it after 0.1.0.

## Open questions
- Voice source: the TTS route is still undecided ([[voiceover-engines]]). The editor can start with Recorded only.
- Volume of "Quiet" (proposal: -18 dB).

## Change log
- 2026-12-23 11:56: Created; design agreed in chat, nothing built.
