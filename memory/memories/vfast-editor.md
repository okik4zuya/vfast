---
name: vfast-editor
description: vfast Editor (phases 1-3 built: engine, window, voice; from phase 4 on see vfast-editor-clips), a separate one-window app in this repo that edits one video on one timeline (Remove, Speed-up, Overlay, Voice) - decisions, layout, data model, time mapping, two-step render, live preview, autosave, 0.1.0 scope, phases, packaging as a zip
metadata:
  type: project
  tier: T1
  created: 2026-12-23 11:56
  updated: 2026-12-24 20:05
---

# vfast Editor - plan

Status: **phase 1 (engine, commit 19d3596), phase 2 (window, commit b0cc5c3) and phase 3 (voice, commit a448b8c) built; phases 4-5 not built.** Each phase is its own chat session.
**Since phase 6 the timeline is a row of clips on final time (no Remove / Speed-up / Result view): phases 4-9 are in [[vfast-editor-clips]], which wins where the two differ.** Phases 4 and 5 below are now its phases 8 and 9.
Read "Phase 3 as built" and "Rules of the run" first, then [[vfast-editor-clips]].
Run from source: `venv-gui\Scripts\python.exe gui\editor_main.py [video]`.

## Phase 1 as built
New, all without Tk (tests: `test_timemap`, `test_editspec`, `test_edit_render`):
- `core/timemap.py`: `TimeMap(plan, fps, total, factor)`; borders snapped to source frames, a fast part has ceil(frames / factor) frames.
- `core/editspec.py`: spec v1, `EditSession`, `time_map`, `cue_block`, `warnings_of` (-> `Warn`), `voice_home(video)` = `<base>.edit/voice`.
- `core/overlay_assets.py`: draws each text to a transparent PNG with Pillow, `effect_size` = the box to drag.
- `core/live_overlay.py`: `LiveOverlay().graph(effects, duration, rotate)` -> string for `MpvEmbed.set_filters`; `""` clears.
- `core/edit_render.py`: `probe(path)`, `Render(video, spec, output, quality="full"|"draft", on_progress)` with blocking `run()` and `stop()`.
Changed, additive: `core/overlay.py` `build_filter(input_label, output_label, prefix, movie_images)` and `_esc_path` escapes apostrophes;
`core/voiceover.py` `VoiceHome` (a video path with its own voice folder, used by `cache_dir`).

Differences from the plan (the code is right):
- The timeline work was already committed (b4c25b2) when the run started.
- Cached picture is `.mp4` with FLAC, not `.mkv` (mkv rounds timestamps to 1 ms). Draft has its own cache file and leaves the full one alone.
- `cut.build_filter` is not used for rendering: over 119 segments it gave 2278 frames where 2280 were computed. One `select` picks the frames.
- Text is a PNG, not `drawtext`: mpv's libav draws a stray box at line breaks, and `%` / `\` get expanded.
- With voice-only edits there is no step 1, the source picture is copied.

Checked: live overlay in the embedded mpv on the real 52 min recording: 0 dropped frames with no overlay / text + blur / + image, 20 swaps while
playing, swap while paused, after seeks. Drift test with 100+ pieces: every frame right. Cue starts within 5 ms in the voice track, within 30 ms in the
AAC file; original silent only under cues; changed narration does not re-encode the picture; Stop leaves nothing.
Tests 2026-12-23: 32 new OK; 446 old, 445 OK in the parallel run, the other (`test_mpv_ranges` badge status, timing) passed 3 of 3 alone.
Known cost: ffmpeg's `aac` encoder runs at about 16x real time, so step 2 takes minutes on a 52 min video (`aac_mf` not decided). Measure in phase 4.

## Phase 2 as built
Layout was shown to the user with sample data first and approved ("sudah sesuai"), then wired. In `gui/editor/`:
- `window.py` `EditorWindow`: start screen <-> workspace, `post(fn)` = the only way from a thread into Tk, keys, close. `start_screen.py`, `recent.py`.
- `layout.py` `Layout` = widgets, pages, menus, no engine; `workspace.py` `Workspace(Layout)` = player, live overlays, seek, add, move, undo, render.
- `model.py` `EditModel` = spec + undo + selection + warnings + autosave. All changes go through it; pages only show it (`sync()` / `commit()`).
- `inspector/`: `base.py` (Page, fields, Start / End), `blocks.py` (Remove, Speed-up, Cue), `overlay.py`, `project.py` (+ Shortcuts, About), `render.py`.
- `edit_timeline.py` (4 tracks), `stage.py` (mpv or still + dragged box), `still.py` (frame + overlays drawn with Pillow), `geometry.py`, `render_job.py`,
  `theme.py`, `version.py`.
Changed in shared code, additive: `MpvEmbed.load(options=())`, `MpvEmbed.set_video_filter(graph)` (ordered, newest wins; Effects keeps `set_filters`),
`get_time_pos_async` also ignores RuntimeError (window closed meanwhile); `TimelineView` colours as class attributes with the old defaults.
Phase 1 fix: `editspec.block_name` numbers each overlay kind for itself ("Blur 1", not "Blur 2").

Differences from the plan:
- Project page also lists all problems with "Show"; speed can be typed (1.25-8) besides 2x / 3x / 4x / 6x.
- Editing goes on during a render; the render uses a copy of the edit taken at Start.
- Render never offers Start in a read-only folder.

Tests (new): `test_editor_model` 21, `test_editor_window` 25 (mpv mocked), `test_editor_e2e` 1 = the real window, real mpv, real ffmpeg: all five block types
added, closed, reopened, rendered; every output frame number right (30.0 s from 40 s), sound within 60 ms, text / blur / image on exactly the
computed frames and pixels. All 478 older tests (446 + 32 of phase 1) pass too, 2026-12-23, three parallel groups, about 5 min. `VFAST_SHOTS=<folder>` makes it save a picture of each screen.
Also checked: clips rotated 90 / 180 / 270 look the same in mpv and in the still; a still of the 52 min recording takes 0.9-1.5 s.

Known gaps:
- Two editor windows on the same video overwrite each other's edit. A photo with an EXIF rotation is not turned. The last ruler label is cut off at the edge.
- At 760x520 the Text page has to be scrolled.
- Not tested: real mouse by the user, a really read-only folder (only simulated), a full render of the long recording (phase 4).
Traps: in CTk subclasses never name a method `_draw` or an attribute `size`; `tk_popup` blocks on Windows, so tests call `overlay_menu.invoke(n)`;
`get_time_pos_async` needs a real mainloop (the e2e test runs as a generator under `after`); a CTk frame gets its clicks on `_canvas`.

## Phase 3 as built
New in `gui/editor/` (Tk only in `inspector/`):
- `recording.py`: `Mics` (asked once, in a thread; setting `editor_mic`, first proposal = the Voiceover panel's), `Recording` (idle, count, rec, finish; recover, discard, settle).
- `cue_player.py` `CuePlayer`: the voice in a second mpv without a window, the picture in the embedded one with Result view on. Also the silent picture during a take.
- `eleven.py` `Eleven` (save / check / remove key, voices, generate), `key_store.py` (HKCU Environment + `os.environ` + WM_SETTINGCHANGE; tests replace `registry`).
- `inspector/voice.py` (`CuePage`, `KeyForm`, `MicRow`, `VoiceRow`), `inspector/settings.py` (Ctrl+,). `model.py`: takes, `cue_state`, `cue_budget`, fixes; `workspace.py` joins it all.
Changed in core, additive: `editspec.after_speech` and fix texts on the voice warnings; `vo_record.NoSpeech`, `vo_record.tied_popen`.
How it behaves (small choices made during the run):
- One voice source per video (Project page); recordings and generated clips are both kept when it is switched. The voice rows on Project appear with the first cue.
- R or the button records; the countdown (3 x 0.6 s) is recorded as room tone. Cancel during it leaves nothing; a Stop button in the header lets the user look at other pages.
- Leaving the video while recording finishes the take. Nobody heard, or Discard: the raw file stays as `*.rec.mka.dropped`. Removing a take keeps its file, undo works.
- The key is saved only after the free check; a wrong key never replaces a working one. Over 500 characters Generate asks first. It is off when the clip is up to date.
- The length of a text is an estimate, told only on the cue's page. No Clean / Gain controls. Words per second are shared with vfast (`voiceover_rates`).

Bugs found and fixed on the way:
- `vo_record.analyze_take` failed for a folder with an apostrophe ("it's a..."): also fixes the old Voiceover panel.
- The window could hang for good: Python's cycle collector deleted Tk fonts in a worker thread while the Tk thread waited for that thread to start. The editor
  now collects only in the Tk thread (`EditorWindow._tidy`). The old vfast window has the same risk, not changed.
- ffmpeg went on listening to the microphone after a crash of the program: `tied_popen` ties it to the editor. **The old Voiceover panel still has this.**
- The picture ran 0.5 s ahead of the voice after a speed-up (mpv prepares 0.2 s of sound at the old speed): the original track is off (`aid=no`) while a cue plays.
  With Keep it stays on, so there the offset remains when a cue crosses the border of a speed-up. The render is not affected.
- A destroyed `CTkTextbox` leaves a timer that can call another function: use `theme.Textbox`.

Tests: `test_editor_voice` 21, `test_editor_voice_window` 14, `test_editor_voice_e2e` 1 are new; with the 525 older ones 561 OK on 2026-12-23, about 10 min in parallel groups on a busy PC. `test_editor_window` test_saved_reopened_and_position failed once under load ("Saving" had already become "Saved"), OK alone.
Measured by `test_editor_voice_e2e` (real window, mpv, ffmpeg; 40 s video, Remove 10-14, 3x 20-29): cue starts computed / measured 12.064 / 12.064 s and 18.383 / 18.383 s,
generated (fake MP3) 25 ms later, the start-up silence of MP3 (allowed 35 ms); original sound absent under the cues, present outside; picture and voice at most 0.12 s apart while a cue plays;
after changing the narration the picture file is reused (same file, same time stamp).
Screens looked at: all states of the cue page, Project, Settings, Render, 760x520.

Known gaps:
- Not tested: a real microphone, the real key and API, a real mouse, listening. Two editor windows on one video still overwrite each other.
- After a finished render, Render first shows "Done" of the old one, also after an edit; "Render again" leads to Start.
- At 760x520 the cue page has to be scrolled to reach Record.
Traps: `mpv`: never seek right after setting `aid` (lands up to 6 s off), seek first. RTK breaks `grep` patterns with `\(` in Bash: use the Grep tool.

## Handoff to Finish (was phase 4, now phase 8)
- Draft 480p: `Render(..., quality="draft")` exists and has its own cache; missing are the button on `inspector/render.py`, `RenderJob.start(quality)` and an own
  output name (it must not replace `<base>_edit.mp4`). It is the way to hear all cues with the cuts.
- Render page after an edit: see the known gap above (`test_render_pages` expects "Done" to be shown when a render ends while editing; keep that).
- Keyboard pass with R, Ctrl+, and typing in the text box; 760x520 and 1366x768; error screens (missing bin/, unplugged microphone, full disk).
- Long real recording (E15, a copy): time of both steps, `aac` at about 16x or `aac_mf`, the still, memory while recording.
- Tests that open the window need the fakes of `test_editor_window.WindowBase` or `test_editor_e2e.WholeJob.setUp` (registry, network, microphones).

## Rules of the run (from the user, still valid for phases 4-9)
- No commit, branch or push. The current vfast looks and behaves as before. Changes in `gui/core` and `gui/widgets` are additive only.
- Do not stop to ask; take the simplest option that fits the plan and note why. Stuck: note what was tried, go on, report. A denied action is not worked around.
- Before each phase copy `gui/` and `memory/` to the scratchpad. After each phase: new and all old tests pass, then update this file, todo-list, status.
- Tests in 2-3 parallel groups; focus-dependent ones again alone when they fail (list in [[timeline-migration]]). Never skip or loosen a test.
- 8 GB RAM: one render at a time. About 11 GB free on C: delete own test output after use, by full path. Throw-away checks take about a minute.
- No ElevenLabs call that uses credits (fake transport); never change or show the real key (fake registry); never open `.env`; no real microphone; install and
  download nothing; change nothing outside the repo and scratchpad; no Desktop shortcut, only the script; screenshots only of the app window, then delete.
- Done when, from the extracted zip: open, add Remove / Speed-up / Text / Blur / Image / cue, close, reopen with all edits, render; measured right
  (length, overlay place and time, cue start, original silent only under cues); narration change does not re-encode; all tests pass; every screen looked at.
- Final report in Indonesian, short: built / different / unfinished, tested with numbers / untested, zip place and size and how to run, one click-test list.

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
- E11. The ElevenLabs key can be added and checked inside the app. **No Windows Credential Manager** (user, 2026-12-23).
- E12. The 0.1.0 scope below (simplifications), with overlays shown live in the video.
- E13. Autosave only, no Save button; rendering has nothing to do with saving.
- E6. Name "vfast Editor", version 0.1.0, own version file (vfast 0.1.2 lives on beside it).
- E14. **Autonomous run of phases 1-5**, no stop between phases. **No commits, no branch, no push**: everything stays uncommitted on `main`, together
  with the older timeline work. So changes to existing files stay small, and a snapshot is kept outside git before each phase.
- E15. Long-video test: a COPY of `D:\dosenberarti\arti-framework\record_261213\recording_2026-12-13_113820.mp4` (51:57; the 54:57 file first agreed on no longer exists) in the scratchpad; the original
  is only read, nothing is written beside it.

Proposed by Claude, user did not object, never explicitly confirmed (mention when it comes up):
- E7. Same repo; shares `gui/core` and `gui/widgets`. Changes there are **additive only** (new parameter with the old default).
- E8. CustomTkinter stays (Qt would mean rewriting timeline, mpv embed and inspector).
- E9. Original sound during a cue: a switch, Mute (default) or Keep. Outside cues it always plays. Differs from the Voiceover panel, which
  always drops it (D22 in [[voiceover-panel]]).
- E10. One video per project in 0.1.0; several videos on one timeline is a later question.

## Scope of 0.1.0 (confirmed 2026-12-23; this wins over the mockup)
- **One speed factor for all speed-up blocks**, as in Cut today: `plan_segments`, `build_filter`, `ranges_payload` and the Lua script are used unchanged.
- **Overlay types: Text, Blur, Image.** Not offered: Box, Pixelate, Mute.
- **Moving an overlay:** the video pauses and gives way to a still frame on which the box is dragged (canvas code of the Overlay panel). No dragging on mpv.
- **Voice preview: per cue.** All cues together with the cuts: Draft render. Synced playback in Result view is the first addition after 0.1.0
  if Draft turns out too slow for checking (idea: a second, audio-only mpv on output time, re-synced on seek, pause and segment borders).
- **Render:** one standard quality (Balanced) + Draft 480p. No quality choice.
- **ElevenLabs:** key, choose a voice, Generate. Later: advanced voice settings, quota.
- **Files:** Open and Recent only. No menu of videos in the same folder, no import of `.cut.json`, no "Locate": a Recent entry that is gone says so and can
  be removed.
- **Timeline:** wheel zoom, Shift+wheel pan, Fit. No - / + buttons.
- **Not cut on purpose:** undo, autosave, the cached picture, the warning for a cue in a removed part, the drift test.
- Later: Save a copy (two versions of one edit); a "shared" ffmpeg build to shrink the zip (the user would download it; test first).

## Layout (from the mockup shown in chat)
```
+--------------------------------------------------------------------------+
| [icon] recording_12-22.mp4     Saved               [undo] [...] [Render] |   Render = the only accent-coloured button
+---------------------------------------------------+----------------------+
|                                                   | Inspector:           |
|                 mpv preview                       | only the selected    |
|                                                   | block, else Project  |
+---------------------------------------------------+----------------------+
| Add  Remove  Speed-up  Overlay  Voice          Result view         Fit  |
|            0:00      0:40      1:20      2:00      2:40                   |
| Remove          [##]                          [###]                      |
| Speed-up             [ 3x      ]                                         |
| Overlay     [Text]                  [Blur  ]                             |
| Voice                 [Cue 1   ]           [Cue 2]                       |
+--------------------------------------------------------------------------+
```
- Inspector states: Project (nothing selected: length before -> after, original sound, voice source, microphone), Remove, Speed-up (one factor for all blocks),
  Overlay (Text / Blur / Image, colour, size, position), Voice (text, takes, Record / Generate, fit), a warning with a fix button, Recording,
  Render (output, Start / Draft 480p), Rendering (step 1 Picture, step 2 Voice, Stop), Done (Play, Open folder).
- No dialogs for rendering, no sidebar, no log console on screen (a log file + "Details" on failure).
- No Start/End flag on the playhead: `Start` / `End` buttons in the inspector take the playhead time; keys I / O / Delete stay.
- Block colour marks the kind; each track also has a name and an icon. A problem block has a dashed outline and "!".
- Start screen: "Open a video" + Recent. The Open dialog starts in the last folder.
- Not drawn yet: ElevenLabs settings, the list of takes, overlay text style, image overlay, the "bin/ not found" screen. All go in the inspector.

### Style (taken from the interactive mockup `vfast_editor_app_full_mockup`, 2026-12-23; code: `gui/editor/theme.py`)
- Background `#18191b`, video area `#111214`, lines `#25272a`, raised / chosen `#34363a`, hover `#2b2d31`, text `#ececec`, muted `#a5a7ab`.
- Accent `#378add` with text `#042c53` (hover `#85b7eb`), only for the main action. Delete = text `#f09595`. Warning box `#633806` / `#fac775`.
- Blocks (fill / text): Remove `#791f1f` / `#f7c1c1`, Speed-up `#085041` / `#9fe1cb`, Overlay `#3c3489` / `#cecbf6`, Voice `#633806` / `#fac775`.
  Selected = white outline, problem = dashed `#fac775` + "!". Playhead `#ed93b1`. Buttons flat, 28 px, radius 6, 12 px text.
- Click on an empty track = seek AND nothing selected (Project); click on the ruler = seek only, the selection stays.

## Menu and Settings
- **No menu bar.** One `...` button beside Render: Open video (Ctrl+O), Open file location, Settings (Ctrl+,), Keyboard
  shortcuts (F1; the only place that explains I / O / Delete / wheel), About.
- **Settings > ElevenLabs:** key (masked, last 4 characters), Change, Remove, Check, status.
  - Stored where it already is today: the User environment variable `ELEVENLABS_API_KEY` (`HKCU` Environment), so the Voiceover panel uses the
    same key. Never in the spec, `settings.json` or logs (D16 stays). It is plain text for programs running as this user, as it is now.
  - `voiceover.api_key()` reads the process environment first, then the registry: after Change / Remove also update `os.environ`, else the old key stays
    in use until a restart. Broadcast `WM_SETTINGCHANGE`; an already running vfast may still need a restart.
  - Check makes only free read calls (account, voices, models) and tells apart: wrong key, missing permission, quota used up, no internet. A
    restricted key can be valid without those read permissions (the user's key lacks Voices: Read and Models: Read); permission to generate is only proven by
    the first Generate.
  - Generate without a key shows the key field in the inspector.
- **No Tools page:** a missing ffmpeg / ffprobe / mpv shows a clear error screen, nothing otherwise. Settings comes in phase 3.

## Files on disk
- `<video base>.edit.json` beside the video: the spec (like `.cut.json`, through `core/sidecar.py`).
- `<video base>.edit/` : `voice/` (clips and takes), `picture-<sig>.mkv` (cached step 1), `voice-<sig>.flac`.
- **Trap:** the Voiceover panel stores takes in `<base>.voiceover/` named by cue id (`c1`, `t1`). The editor must use its own folder, else both
  overwrite each other's takes. `core.voiceover.cache_dir(video)` has the folder hard-coded: needs an additive way to choose it.
- Recent list and last folder: own settings keys (`editor_*`) in `core/settings.py`.
- Moved video: move the `.edit.json` and `.edit/` with it, then open it again.
- Read-only folder: tell the user when the video is OPENED, not when saving fails.
- Specs of the old panels are not imported.

### Outside the video's folder (checked in code and on disk, 2026-12-24)
- `%APPDATA%\vfast\settings.json` (20 KB, more than half of it the lists of ElevenLabs voices and models), shared with vfast and the recorder: `editor_recent` (8), `editor_last_dir`,
  `editor_positions` (50). Same file for the zip and for running from source; nothing is kept in the program's folder.
- `%TEMP%\vfast-editor-live-*`, `vfast-editor-render-*`: removed when done; a program or test that was ended by force leaves them (11 found, practically empty).
- `%LOCALAPPDATA%\mpv\cache`: mpv's own shader cache.
- Registry: `HKCU\Environment` (the ElevenLabs key); `HKCU\Software\Classes\SystemFileAssociations` only after `register.bat`.
- `unregister.bat` leaves `settings.json` and the key.
- **The embedded mpv is started without `--no-config`, so it reads the user's `%APPDATA%\mpv\mpv.conf` and `input.conf` (both exist on this PC):** the preview can differ on another PC. Seen in the code, effect not tested.

### Saving
- `SpecSession` as in the other panels: written ~0.5 s after the last change, atomically (temp file, then replace), and flushed when switching video or closing.
  A crash loses at most that last change. An unreadable file is moved to `.bak`.
- Takes are their own files from the moment they are recorded; an interrupted recording can be recovered (`vo_record.leftovers`).
- Header: "Saved", or a warning when saving fails (`save_error`).
- Remember the last playhead position per video (settings, not the spec). Undo history ends when the app closes.

## Spec (`core/editspec.py`, version 1)
```
{"version": 1,
 "remove":  [{"id": "r1", "start": "00:00:28.000", "end": "00:00:40.000"}],
 "fast":    [{"id": "f1", "start": "..", "end": ".."}],
 "fast_factor": "3",
 "fast_audio": "mute" | "keep",
 "overlay": [{"id": "o1", "type": "text", "start": "..", "end": "..", ...keys of core/overlay.py}],
 "voice":   {...the voiceover spec keys: engine, voice_id, model_id, recording, cues...},
 "original": "mute" | "keep",
 "source":  {...fingerprint}}
```
- **All times are SOURCE time.** A cue has a source start; its length is in OUTPUT time (speech is never sped up).
- Reuse the sanitizers: `overlayspec.clean_effect`, `voiceover.sanitize_spec` for the `voice` part, `segspec` for ranges.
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
2. **Voice + mux**: `voiceover.build_timeline_audio` with starts from `to_output` -> FLAC; then the original sound (muted in the cue spans unless Keep) +
   voice -> AAC, video `-c:v copy`. No `-shortest`. `build_mix_command` cannot be used as is (it drops the original sound).
   - Without cues: step 2 is only the AAC encode + copy.
- Narration changed only -> only step 2 runs. This answers the objection in [[timeline-migration]] ("every voice change would re-encode").
- Draft = the same pipeline at 480p, fastest preset, own signature. In 0.1.0 it is the way to check all voices with the cuts. Scale AFTER the
  overlays (their coordinates are source pixels).
- Output `<base>_edit.mp4` beside the video; never the source itself.

## Preview
- Remove / Speed-up: exists (`vfast_ranges.lua`, Simulate) -> "Result view".
- **Overlays: live in mpv**, source time. Tested 2026-12-23 12:06 with bin/mpv.exe on a generated video: the graph of `overlay.build_filter`, without its `[0:v]`
  and `[outv]` labels, given as `--vf=lavfi=graph=...`: text, box and blur appeared and disappeared correctly at 5 / 12 / 17 / 30 / 45 s,
  each reached with `--start` (so filter time = source time after a seek).
  NOT tested: swapping the graph while playing (`MpvEmbed.set_filters`, as Effects does), images (mpv needs a single-input graph: `movie=`),
  smoothness on a long real recording, the embedded window.
- Text files of `drawtext` must stay on disk while the preview uses them (the render uses a temp folder that is deleted).
- Voice: play one cue (its clip, over the picture from the cue's start).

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

## Phases (one autonomous run, E14)
0. Skipped by the user's choice: the timeline work the editor builds on is neither click-tested by the user nor committed. Expect and report timeline bugs.
1. **Live-overlay check + engine.** First the untested overlay points under Preview, with a throw-away script. Then `timemap`, `editspec`, `edit_render` with
   tests on real ffmpeg: drift test, overlay position and time after a cut, voice onset after cuts and 3x, sound muted only under cues, cache reuse
   (second render with changed text does not touch the picture), Stop leaves nothing half-done.
2. **Window**: start screen, Recent, video, timeline, inspector for Project / Remove / Speed-up / Overlay, live overlays + still frame for moving, undo, warnings, Render.
3. **Voice**: cue text + budget, Record with takes, play a cue, Settings with the ElevenLabs key, Generate, fit.
4. **Finish**: Draft, keyboard pass, 760x520 and 1366x768 checks, error screens, long real recording (~55 min).
5. **Packaging**, see below.
Each phase: old test suite must stay green (446 tests on 2026-12-23), new tests, screenshots. The user click-tests once, at the end.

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

## Change log
- 2026-12-24 20:05: "Files on disk": what is kept outside the video's folder, mpv reads the user's own config.
- 2026-12-23 21:11: Status: the window runs on clips now, see [[vfast-editor-clips]].
- 2026-12-23 14:47: Points to [[vfast-editor-clips]] for everything after phase 3.
- 2026-12-23 14:21: Phase 3 built and tested (cues, recording, playing, ElevenLabs, Settings); handoff to phase 4.
- 2026-12-23 13:12: Phase 2 built and tested (window, timeline, inspector, live overlays, moving, undo, autosave, render); handoff to phase 3.
- 2026-12-23 12:58: Phase 2 started; style section added; layout built with sample data (no player, saving or render wired yet), user asked to check the layout first.
- 2026-12-23 12:44: Phase 1 closed: test results, commit 19d3596.
- 2026-12-23 12:34: Phase 1 built (engine + tests), differences and handoff written; run stopped here by the user, phase 2 in a new session.
- 2026-12-23 12:13: Name / version confirmed; autonomous run without commits; real recording (copy) for the long test.
- 2026-12-23 12:10: Scope of 0.1.0 reduced (one speed factor, 3 overlay types, no synced voice preview); live overlays tested in mpv; autosave section.
- 2026-12-23 12:02: No menu bar, `...` menu, Settings with the ElevenLabs key (environment variable, no Credential Manager).
- 2026-12-23 11:56: Created; design agreed in chat, nothing built.
