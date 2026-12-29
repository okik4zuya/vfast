---
name: todo-list
description: Checklist of open tasks for vfast — no narrative
metadata:
  type: project
  tier: T0
  created: 2026-09-11 10:48
  updated: 2026-12-29 23:38
---

# vfast — To-Do

- [x] Design app icon (assets/icon/app-icon.svg) and generate all PNG/ICO sizes (assets/icon/make_icon.py) — see [[app-icon]]
- [x] Wire assets/icon/app-icon.ico into gui/vfast.spec (PyInstaller `icon=`) and set the customtkinter window icon in gui/app.py — see [[packaging]]
- [x] gui/: fix default project folder (`~/Videos`), add Open Folder button, mpv OSD millisecond
      clock, and dshow mic detection (inbox/ide.md items 1-4)
- [x] gui/: add arnndn (RNNoise) as a third Denoise method, bundling `bin/models/rnnoise-general.rnnn`
- [ ] Decide whether `legacy/vfast_v0.1.bat` .. `v0.7.bat` should be deleted or kept for reference
- [ ] Fix `yt2s` known bug: `generate_transcript.py` writes `shorts_transcription.json` to CWD instead of workspace (see yt2s/CLAUDE.md)
- [ ] Wire up `yt2s/core/clips.py` (`create_clips`) into the menu, or remove if abandoned
- [ ] Implement or remove `yt2s/core/execute.py` stub (`execute_flow` imported but never called)
- [x] gui/: Refresh button, task-completion log reporting (clickable path), Cut timeline active-range
      highlighting, Fast/Balanced/High-Quality build-speed tiers for Cut/Trim
- [x] gui/: Output filename field for Cut and Trim single-clip mode
- [x] gui/: fix Cut panel overflow past 5 remove-ranges hiding the Run Cut button (CutPanel is now
      a CTkScrollableFrame) — verified with a real screenshot
- [ ] gui/: manual GUI interaction pass (timeline drag handles, segment row list, Play in mpv,
      new Refresh/build-speed/output-filename controls, result-path Explorer click)
- [x] gui/: implement Cut panel embedded mpv preview (plan `in-gui-cut-panel-ancient-lerdorf.md`) —
      video confirmed rendering after fixing pack_propagate bug, see [[cut-panel-mpv-embed]]
- [x] gui/: Cut panel mpv-embed — fixed Set Start/End always overwriting the first remove range
      (SegmentRowList wasn't auto-selecting newly added rows) — see [[cut-panel-mpv-embed]] session 5
- [x] gui/: Cut panel mpv-embed — fix preview letterboxing by matching aspect ratio to the real
      video's dimensions (ffprobe) instead of a hardcoded 9:16 — needs user confirmation
- [x] gui/: Cut panel mpv-embed — move Timeline below the preview, Set End beside Set Start
- [x] gui/: Cut panel mpv-embed — layout confirmed OK by user (50:50 two-column split)
- [ ] gui/: Cut panel mpv-embed — added explicit transport buttons (play/pause, ±1s, ±5s) driven
      over the mpv IPC pipe instead of Win32 focus-forwarding; UNCONFIRMED by user click-test yet
      — see [[cut-panel-mpv-embed]] session 6
- [ ] gui/: Cut panel mpv-embed — decide whether to add Start<End validation (observed Start=17.3s/
      End=11.0s with no guard during manual testing; unconfirmed if this is the reported bug)
- [ ] gui/: Cut panel mpv-embed — run remaining plan verification steps (Shift+Right/Left seek,
      video-switch process cleanup, panel-switch cleanup, app-close cleanup, no orphaned mpv.exe)
- [ ] gui/: Cut panel mpv-embed — enabled native mpv OSC seekbar (always-visible, click-drag
      scrubbing); rendering verified via screenshot, drag-to-seek UNCONFIRMED by user click-test
      — see [[cut-panel-mpv-embed]] session 12
- [x] gui/: screen record — fix ~5 s black start + A/V desync (wallclock timestamps, cfr, aresample, ffmpeg log) — user confirmed — see [[screen-record]]
- [x] gui/: screen record — record to .rec.mkv, remux to MP4 on Stop, auto-recover leftovers on panel open/Start — see [[screen-record]]
- [ ] gui/: test screen recording Start/Stop against a real microphone, incl. the MKV→MP4 remux and a kill test (`taskkill /f /im ffmpeg.exe`, reopen the panel → MP4 recovered); also check whether closing the GUI mid-recording leaves an orphan ffmpeg
- [x] gui/: run `pyinstaller gui/vfast.spec`, verify bundled bin/ resolves under frozen exe — see [[packaging]]
- [x] gui/: run `makensis gui/installer.nsi` — compiles clean; NOT yet click-tested install/uninstall on a clean machine
- [ ] gui/: fixed a packaging bug where Download panel's yt-dlp call would break in the shipped exe (frozen re-entry point added) — see [[packaging]]; retest Download panel inside an actually-installed copy, not just dist/vfast.exe
- [x] gui/: test Download panel against a real YouTube URL
- [x] gui/core/download.py: pass `--ffmpeg-location` (was silently skipping merges, unlike every other core/*.py module)
- [x] Upgrade stale yt-dlp in `venv/` (2026.2.4 → 2026.8.19) — this is the copy that actually runs (see [[gui-rewrite]] PATH note)
- [x] gui/core/download.py: stop relying on ambient PATH for `"yt-dlp"` — now uses `sys.executable -m yt_dlp`
- [x] gui/: Download panel — bulk URLs, quality/filesize selection, Stop button
- [ ] gui/: live-test the Download panel's Stop button against an in-flight download (terminate() path untested for real, only by pattern match to ScreenRecorder.stop())
- [ ] Consider adding a yt-dlp version/update check to the Download panel or a startup check, since YouTube extraction breaks on stale versions regularly and this repo has no pinning/update mechanism
- [x] gui/: fix frozen exe crashing with `ModuleNotFoundError: No module named 'panels'` (sys.path
      timing bug in `collect_submodules('panels')`) — see [[packaging]]
- [x] Rebuild `vfast-setup.exe` via `makensis gui/installer.nsi` — it still bundles the broken
      pre-panels-fix `dist/vfast.exe` from session 13
- [x] gui/core/overlay.py: ffmpeg overlay/sensor engine prototype (box/blur/pixelate/text/image/mute) tested on a real 57-min recording — see [[overlay-engine]]
- [ ] Overlay: test the `image` effect, fade in/out, and a full-length render (time + A/V sync on VFR input) — see [[overlay-engine]]
- [x] gui/: build the Overlay panel (step 2) — gui/panels/overlay.py, headless-verified — see [[overlay-engine]]
- [ ] gui/: click-test the Overlay panel for real (Grab frame needs live mpv position, Set Start/End, 10s test, drag on canvas, sidebar fit with 11 buttons at minsize 520) — UNCONFIRMED
- [x] Rebuild exe + `vfast-setup.exe` so the Overlay panel ships (pyinstaller --clean, then makensis)
- [ ] gui/: Cut panel — Set Start/End buttons replaced by ⏺ beside each Start/End field (`SegmentRowList(on_capture=...)`, row selected by focus, no Select button; Trim unchanged); headless-verified, UNCONFIRMED by user — see [[cut-panel-mpv-embed]]
- [ ] gui/: click-test the new ghost ✕ + delete confirmation in Cut, Trim and Overlay (real dialog; Trim's rows now also use ✕ instead of the Delete text button) — see [[cut-panel-mpv-embed]]
- [x] gui/: rebuild the Trim panel on the Cut layout (embedded mpv, ⏺ time capture, shared `gui/widgets/video_pane.py`) — see [[trim-panel-redesign]]
- [ ] gui/: click-test Trim (real mpv ⏺ capture for single + bulk, Run Trim, Run Bulk Trim) and re-check Cut/Overlay after the VideoPane refactor — UNCONFIRMED
- [x] gui/: speed up tab switching + loading overlay (single cached ffprobe, off-thread warm-up, `App._show_panel` overlay) — see [[panel-loading]]
- [ ] gui/: click-test the loading overlay/spinner on a real folder with many videos; consider lazy widget build / deferred `mpv.load` for the remaining ~1 s in Cut/Trim/Overlay — see [[panel-loading]]
- [x] gui/: collapsible sidebar + collapsed-by-default log console + fixed transport/capped preview — see [[ui-layout-pass]]
- [ ] gui/: click-test the new sidebar (☰, Ctrl+B, icon tooltips), console auto-expand and vertical-video preview; fix the clipped "High Quality" radio in the Cut right pane — see [[ui-layout-pass]]
- [x] Fix blurry desktop-shortcut icon (ICO had only 16px) and rebuild exe + installer — see [[app-icon]]
- [ ] Verify the new icon in a real install (re-run `vfast-setup.exe`, re-create the desktop shortcut); installer also bundles the loading overlay + layout pass, not click-tested
- [x] gui/: Effects panel (21 presets, 25 packs, one-render pipeline with Overlay + speed + audio, per-video spec, live mpv preview, `presets/vfx.py` CLI, 45 tests) - see [[effects-panel]]
- [ ] gui/: click-test the Effects panel for real (checkbox/pack clicks, live preview in mpv, Test 10s, Render, switching videos, leaving and returning) and tune preset strengths on real footage - UNCONFIRMED, see [[effects-panel]]
- [ ] Rebuild `vfast-setup.exe` (`.\build.bat`): `dist\vfast.exe` 0.1.2 was rebuilt on 2026-11-04 with `build.bat nopip exe` (includes jump-to-range + screen-record changes) but the installer was not; then open Cut/Trim/Effects/Screen Record in the built exe and publish the release
- [ ] gui/: move the duplicated `_SPEED_TIERS` in panels/trim.py, cut.py, overlay.py onto `core.render.SPEED_TIERS`
- [x] gui/: persist Cut and Trim specs per video with Save/Load by file name — see [[cut-trim-spec]]
- [ ] gui/: click-test Cut/Trim spec persistence with real mouse + real Save/Load dialogs — see [[cut-trim-spec]]
- [x] gui/: Overlay autosave/restore per video on the shared spec session (decided with the user) — see [[cut-trim-spec]]
- [x] gui/core/trim.py `bulk_trim`: every row accounted for (skip reasons logged, `clip_<row>` naming, per-row summary); Run Bulk Trim refuses half-filled/invalid rows; 6 tests in tests/test_bulk_trim.py. Original cause (row 1 skipped vs ffmpeg failure) never confirmed from the user's log
- [x] gui/: Cut/Trim jump-to-range: field click/Enter seeks the player, one ▶ per range row (Trim single: one ▶ beside the fields) + `PreviewOptions` checkboxes (jump on click; Cut 'join'), timeline handle scrub — core/range_nav.py, widgets/preview_options.py, MpvEmbed.seek_to/seek_to_throttled; 12 tests in tests/test_range_nav.py + headless widget/panel smoke
- [ ] gui/: click-test jump-to-range ([[range-navigation]]) with a real video in real mpv (field focus seek, ▶ stops on End, 'with join' sequence, scrub smoothness, ▶ per row fits the 345 px right pane (row needs ~325 px), Trim bulk + single) — UNCONFIRMED; seek ordering/IPC only tested against fakes
- [x] Add `build.bat` at the repo root for the GUI (exe + installer; args `exe`, `nopip`) — see [[packaging]]
- [x] Standalone Screen Recorder launcher (gui/recorder.py, onedir exe, red-dot icon, Desktop shortcut, build-recorder.bat) — see [[recorder-launcher]]
- [ ] Recorder launcher: real recording test with a microphone (Start → Stop → MP4, kill-test recovery, close-while-recording prompt) and compare launch time with vfast.exe — see [[recorder-launcher]]
- [x] Rebuild the recorder exe (`build-recorder.bat noshortcut`, close the app first) so the console + About + mic colours + Mic boost/Normalize ship in the Desktop shortcut's exe - see [[recorder-launcher]]
- [x] Diagnose "silent parts" in recording_2026-12-03_081634.mp4 (quiet webcam mic + driver gate, not code); add Mic boost + Normalize (recorder + panel); re-render the file as `_boost.mp4` - see [[screen-record]]
- [x] Recorder: 3-clip live test done by the user - Normalize lifted noise ~30 dB on a -46 dB floor -> made default off + "experimental" - see [[screen-record]]
- [ ] Optional: add a unit test for `build_audio_filter` (chains for off / gain only / normalize / both)
- [ ] Recorder: decide Normalize's fate - remove it, or make it level-adaptive (measure the noise floor in the first ~2 s, or process after Stop) - see [[screen-record]]
- [x] Fix frozen-exe arnndn: bundle `bin/models/rnnoise-general.rnnn` in vfast.spec + clear "model missing" log in core/audio.py - see [[packaging]]
- [x] Denoise panel: Voice - Natural / Voice - Clean presets (core/voice_clean.py, RNNoise as look-ahead gate detector only), Auto boost, Manual mode kept - see [[denoise-voice-presets]]
- [x] Denoise panel: analysis card (speech/noise bars, consonant-band status Good/Fair/Low/No speech, auto on video select, first 3 min of long files, module cache) + Pause-noise depth Light/Medium/Silent; 12 tests, headless screenshots
- [ ] Denoise presets: user to LISTEN to Voice - Natural / Clean output from the rebuilt exe (no preset output has been judged by ear yet); retune the consonant thresholds (Good >= 11, Low < 9 dB, from only 3 files) on more recordings - see [[denoise-voice-presets]]
- [ ] Denoise: Preview 10 s A/B (wireframe 3), batch mode (wireframe 4), "clean voice after Stop" in the recorder (wireframe 5) - see [[denoise-voice-presets]]
- [ ] Delete the two outputs made from the wrong file (`D:\dosenberarti\arti-framework\recording_2026-11-25_150256_rnn{100,70}_gate.mp4`) once the user confirms
- [x] Commit the 2026-12-03 work (screen_record boost/normalize, recorder.py, vfast.spec model, core/audio.py, core/voice_clean.py, panels/denoise.py, tests) - tree was clean at HEAD ce7bc77 on 2026-12-17
- [ ] Recorder launcher: optionally add it to the NSIS installer (copy files + Desktop/Start Menu shortcut) for new machines - see [[recorder-launcher]]
- [x] Cut panel speed-up ranges PHASE 1: engine (`plan_segments`/`cut_speed_media`), spec v2, 2nd list + Speed/Audio controls, timeline fast layer, ▶ at speed - 143 tests, headless + screenshots - see [[cut-speed-ranges]]
- [ ] Cut speed-up Phase 1: click-test with the real mouse + real mpv (add/drag/⏺ on the green list, ▶ at 3x, Spec Save/Load, switch video, Run Cut with remove + speed rows) and play the rendered file - UNCONFIRMED - see [[cut-speed-ranges]]
- [x] Cut speed-up Phase 2: on-video status badge + Simulate result (mpv Lua `assets/mpv/vfast_ranges.lua`, one `vfast-state` message, 11 real-mpv tests, panel run + screenshots) - see [[cut-speed-ranges]]
- [ ] Cut speed-up Phase 2: click-test badge + Simulate by hand (checkbox, scrub into a removed range while paused, play across removed/fast, ▶ row preview with Simulate on, vertical video); check seek stutter on a real long-GOP recording - UNCONFIRMED
- [ ] Cut speed-up Phase 2: build the exe once and confirm the bundled Lua loads (`assets/mpv/vfast_ranges.lua` in vfast.spec datas; installer unchanged) - UNCONFIRMED
- [x] Cut speed-up: untouched default Remove row (0-5 s) - decided 2026-12-23: Cut starts empty - see [[timeline-migration]]
- [ ] Cut speed-up Phase 3: Auto-mark (core/autodetect.py, stdlib only) - see [[cut-speed-ranges]]
- [ ] Cut speed-up Phase 4: split at source time (two lesson files from one render) - see [[cut-speed-ranges]]
- [ ] Cut speed-up acceptance: run on D:\dosenberarti\arti-framework\record_261209\recording_2026-12-09_095347_cut.mp4 after phases 1-3 (boundary 33:25.333)
- [ ] Cut speed-up: add a README feature row + VERSION bump when the feature ships (not done in phase 1)
- [x] Voiceover phase 0: ask the user the plan's open questions (voice/model, API key set?, original audio, migration order, English labels) + read current ElevenLabs docs - see [[voiceover-panel]]
- [x] Voiceover phase 1: core/voiceover.py (spec, slot, live budget + calibration, client with fake HTTP, cache, exact-duration mixer) + tests - see [[voiceover-panel]]
- [x] Voiceover: first live ElevenLabs call (TTS-only key; /with-timestamps shape, request-id + character-cost, bad-key 400 / missing-permission 401 texts) - see [[voiceover-panel]]
- [x] Voiceover phase 2: core/timeline_geom.py (viewport, ticks, hit-test, snap, lanes) + core/playhead.py poller + tests - see [[voiceover-panel]]
- [x] Voiceover phase 3: widgets/timeline_view.py + CueTimeline (draw, playhead, select/seek, drag, zoom/pan, minimap); headless Tk tests + screenshots incl. 760x520 - see [[voiceover-panel]]
- [x] Voiceover phase 4a: panels/voiceover.py (layout, editor + live budget, Treeview list, CueTimeline, capture, voice/model/speed, voices client `/v2/voices`, registry + 14-button sidebar) - see [[voiceover-panel]]
- [x] Voiceover phase 4b: Generate changed (confirm, by cue id, calibration, Stop), Generate cue, Render, voice ID entry, preview prototype A vs B measured - see [[voiceover-panel]]
- [x] Voiceover: synced preview option B (one concat-built FLAC track in mpv, swapped over IPC, Hear original = track switch) - see [[voiceover-panel]]
- [x] Voiceover: Render command-line limit (~150 clips) fixed with a chunked voice-track builder shared with the preview - see [[voiceover-panel]]
- [ ] Voiceover (deferred by the user 2026-12-17, noted only): Render encoder `aac` vs Windows `aac_mf` (~4x faster, 55-min render ~100 s -> ~25 s; not on Windows N; judge the sound first) - see [[voiceover-panel]]
- [x] Voiceover: discuss voice sources (ElevenLabs / other TTS API / edge-tts / manual recording) - decided D23-D27, see [[voiceover-engines]]
- [x] Voiceover engines: user answered Q1-Q6 (Q1-Q5 as proposed, Q6 = Mic ▾ of found devices) - see [[voiceover-engines]]
- [x] Voiceover Recorded R1: core/vo_record.py + spec v2 (engine, takes) + engine-aware state/mix, 28 tests, suite 356 OK - see [[voiceover-engines]]
- [x] Voiceover panel tests: "Exception in Tkinter callback" after teardown - `_on_tree_select` now catches TclError
- [x] Voiceover Recorded R2: panel Source ▾, Mic/Clean/Gain, ⏺ Rec per cue, takes, Record next, R key, leftovers - see [[voiceover-engines]]
- [ ] Voiceover: user decides the TTS route - ElevenLabs Free + premade voice (non-commercial) / paid plan (check library-voice API access first) / edge-tts E1-E3 / recording only - see [[voiceover-engines]]
- [ ] Voiceover Recorded R3 (first test OK 2026-12-17: one real take recorded): remaining - USER test with the real mic (pick Mic, ⏺ Rec / R, countdown, picture, takes ◁ ▷ ▶ ✕, Record next, Render) and listen; tune `find_speech` / advice thresholds on real takes - see [[voiceover-engines]]
- [ ] Voiceover edge-tts E1-E3 (Engine protocol, edge engine + packaging check, panel) after R3 - see [[voiceover-engines]]
- [ ] Voiceover: ElevenLabs Free is non-commercial and cannot use library voices (Rangga) via API - choose a paid plan or another engine before a monetised video - see [[voiceover-engines]]
- [ ] Voiceover: click-test Generate / Stop / Render / Enter voice ID with the real mouse and the real API (Rangga voice); LISTEN to the synced preview (▶ cue, play, seek) and the `_vo` result - see [[voiceover-panel]]
- [ ] Voiceover (optional): give the ElevenLabs key Voices: Read + Models: Read so ↻ can list voices/models and the confirm shows the real cost multiplier
- [ ] Voiceover: click-test the panel with the real mouse/keyboard (timeline drag/wheel next to real mpv, M, Ctrl+↑/↓, list clicks, ⏺, ▶ cue, Spec Save/Load) - latency and 500-cue drag cost already measured - see [[voiceover-panel]]
- [ ] Voiceover phase 5: Cut render writes `<output>.cutmap.json` + `source_to_output` + cue suggestions + speed/cut lanes - see [[voiceover-panel]]
- [ ] Voiceover phase 6: End at / Fill span anchors, fit chips, holds with ripple + re-encode - see [[voiceover-panel]]
- [x] Timeline migration phase 1: foundation (tracks, click-to-point, open end, shared TimelinePlayer) - see [[timeline-migration]]
- [ ] Timeline migration phase 1: user checks that the Voiceover timeline still feels the same in the real app - see [[timeline-migration]]
- [x] Timeline migration phase 2: Trim (Keep + Clips tracks, I/O/Delete keys, 19 tests) - see [[timeline-migration]]
- [ ] Timeline migration phase 2: user click-test of Trim in the real app - see [[timeline-migration]]
- [x] Timeline migration phase 3: Cut (Remove + Speed-up tracks, starts empty, 26 tests), widgets/timeline.py deleted - see [[timeline-migration]]
- [ ] Timeline migration phase 3: user click-test of Cut in the real app (then ask before phase 4) - see [[timeline-migration]]
- [x] Timeline: Start / End flag on the red playhead, + Remove / + Speed-up / + Clip (Cut + Trim) - see [[timeline-migration]]
- [ ] Timeline: user click-test of the playhead flag (buttons only while paused OK? line vs block grabbing OK?) - see [[timeline-migration]]
- [x] Cut, Trim, Voiceover: transport buttons and hint texts removed (user's request) - see [[timeline-migration]]
- [ ] ON HOLD (covered by vfast Editor): timeline migration phase 4, Overlay - see [[timeline-migration]], [[vfast-editor]]
- [ ] ON HOLD (covered by vfast Editor): overlay inside the Cut render - see [[timeline-migration]], [[vfast-editor]]
- [ ] vfast Editor: user click-test after the last phase - see [[vfast-editor]]
- [x] vfast Editor phase 1: check live overlays in the embedded mpv (swap while playing, images, long recording), then timemap, editspec, edit_render + tests - see [[vfast-editor]]
- [x] vfast Editor phase 2: window, start screen, timeline, inspector, live overlays, undo, Render, 47 tests - see [[vfast-editor]]
- [x] vfast Editor phases 2-3: user click-test from source (`gui/editor_main.py`) with the real microphone and key, then commit phase 3 if OK - see [[vfast-editor]]
- [x] vfast Editor phase 3: Voice (text, Record, play a cue, ElevenLabs key in Settings, Generate) - see [[vfast-editor]]
- [ ] Old Voiceover panel: ffmpeg keeps the microphone open when vfast crashes during a take; use `vo_record.tied_popen` - see [[vfast-editor]]
- [x] vfast Editor phase 4: preview trial (go: mpv EDL + render per clip) - see [[vfast-editor-clips]]
- [x] vfast Editor phase 5: clip engine (sequence, spec v2, conversion, render per clip) - see [[vfast-editor-clips]]
- [x] vfast Editor phase 5: user commits it (after phase 3), before phase 6 starts - see [[vfast-editor-clips]]
- [x] vfast Editor phase 6: clip timeline in the window, everything of phases 2-3 on it - see [[vfast-editor-clips]]
- [x] vfast Editor phase 6: user commits it before phase 7 starts (6a36ddc) - see [[vfast-editor-clips]]
- [x] vfast Editor phase 7: arranging (reorder, copy, Copy to start, other files, waveform) - see [[vfast-editor-clips]]
- [x] vfast Editor phase 7: user commits it before phase 8 starts (8b397ad) - see [[vfast-editor-clips]]
- [x] vfast Editor phase 8: Draft, old-result marks, keyboard, small windows, error screens, two windows, long recording, cached pieces - see [[vfast-editor-clips]]
- [x] vfast Editor phase 8: user commits it (7ff9bf3) - see [[vfast-editor-clips]]
- [ ] vfast Editor phase 8: user click-test (real mouse and microphone, listen to draft and full) - see [[vfast-editor-clips]]
- [ ] ON HOLD (user: plan only, not now) vfast Editor: edit the voice (trim, split, speed, fit, waveform), with it a narration file as a take - see [[vfast-editor-voice-edit]]
- [x] vfast Editor small phase: merge several files at once, each clip as a file, mute per clip / all, one frame back / on with , and . - see [[vfast-editor-merge-split-audio]]
- [x] vfast Editor small phase: user tried it and committed (cd6e324) - see [[vfast-editor-merge-split-audio]]
- [x] vfast Editor: zen mode, trial and build - see [[vfast-editor-zen-mode]]
- [x] vfast Editor zen mode: committed by the user (69f3bc6) - see [[vfast-editor-zen-mode]]
- [ ] vfast Editor zen mode: user click-test (not reported) - see [[vfast-editor-zen-mode]]
- [x] Timeline: when zoomed in, the whole timeline moves on with the playhead (was: only the playhead) - see [[timeline-migration]]
- [x] Timeline paging fix: user tries it in the editor - see [[timeline-migration]]
- [x] Timeline paging fix: committed by the user with zen mode (69f3bc6) - see [[timeline-migration]]
- [x] vfast Editor: cue text box that grows, Ctrl+↑/↓, Script page - see [[vfast-editor-script-page]]
- [ ] vfast Editor script writing: user click-test, then commit (with core/cueplan.py) - see [[vfast-editor-script-page]]
- [x] vfast Editor: take in changes of .edit.json from outside, core/cuetool.py, skill vfast-voiceover - see [[vfast-editor-outside-changes]]
- [ ] vfast Editor changes from outside: restart the editor, user click-test with a real revision by Claude, then commit (vfast and claude-skills) - see [[vfast-editor-outside-changes]]
- [ ] Skill vfast-voiceover: learn the style from the finished paper-dcl cues, when the user asks - see [[vfast-editor-outside-changes]]
- [ ] `test_editor_zen_e2e` `test_recording_and_moving`: failed once in 5 lone runs; let it wait for the overlay's page before "Move on the video" - see [[vfast-editor-script-page]]
- [x] vfast Editor phase 9: right-click a video in Explorer -> "Edit with vfast Editor", script to add and one to remove it - see [[vfast-editor-clips]]
- [x] vfast Editor phase 9: onedir build + zip, bin/ beside the exe, vfast_clips.lua inside - see [[vfast-editor-clips]], [[vfast-editor]]
- [ ] vfast Editor zip: user click-test of the extracted program (real microphone, `register.bat`, right-click entry, `unregister.bat`), then commit - see [[vfast-editor-clips]]
- [ ] vfast Editor: decide whether the embedded mpv should ignore the user's own mpv.conf / input.conf (`--no-config`) - see [[vfast-editor]]
- [x] gui/: embedded mpv mouse input — mpv's --wid window was WS_DISABLED; now enabled, click video = play/pause, OSC buttons/seekbar clickable, Tk keeps keyboard focus; real-click + 3 real-mpv tests - see [[cut-panel-mpv-embed]]
- [x] Commit the embedded-mpv mouse fix (mpv_embed.py, mpv_ipc.py, tests/test_mpv_input.py) after the user tries it
- [ ] gui/: user to try click-to-pause + OSC buttons in the real app (restart vfast first) on Cut/Trim/Overlay/Effects/Voiceover - see [[cut-panel-mpv-embed]]
- [ ] Add Audio: `-shortest` truncates the video when the new audio is shorter - raise with the user (separate small fix) - see [[voiceover-panel]]
- [ ] vfast Editor: click-test the preview behind a sped-up clip (zip already rebuilt) - see [[vfast-editor-clips]]
- [ ] vfast Editor: click-test D key, 8x, render name (zip already rebuilt) - see [[vfast-editor-clips]]
- [x] vfast Editor: build exe and zip again with speed keys 1-8 - see [[vfast-editor-clips]]
- [ ] vfast Editor: click-test speed keys 1-8 (zip already rebuilt) - see [[vfast-editor-clips]]
- [x] Recorder: go on by itself after the screen was lost (UAC, lock), join at Stop, warn; exe rebuilt - see [[screen-record]]
- [x] Recorder: user test with a real UAC prompt and Win+L during a recording - see [[screen-record]]
- [ ] Rebuild vfast.exe / installer so the Screen Record panel has the fix too - see [[screen-record]]
- [x] vfast Editor music: UI mockup shown to the user, layout written down - see [[vfast-editor-music]]
- [x] vfast Editor music: phase A, preview trial (second player, sync, drift) - see [[vfast-editor-music]]
- [ ] vfast Editor music: user listens to the phase A demo (gentle / loose) - see [[vfast-editor-music]]
- [x] vfast Editor: Copy to start takes the cues along (small step before music phase B) - see [[vfast-editor-clips]]
- [x] vfast Editor music: phase B, engine (uncommitted) - see [[vfast-editor-music]]
- [ ] vfast Editor: click-test Copy to start with voice - see [[vfast-editor-clips]]
- [x] vfast Editor music: phase C, window (uncommitted) - see [[vfast-editor-music]]
- [ ] vfast Editor music: user click-test and listening of phase C (import, gestures, levels, ducking, halt behind sped-up clips, no music while recording) - see [[vfast-editor-music]]
- [x] vfast Editor phase D1: Styles (picture), Brighter with levels, fade, 0.5x button (uncommitted) - see [[vfast-editor-music]]
- [ ] vfast Editor phase D1: user click-test; judge the colours and Brighter 1-3 on an own dark recording; decide Fix dark beside Brighter, and the "Soon" tile - see [[vfast-editor-music]]
- [ ] vfast Editor phase D2: sound of the Styles (voice cleaned, loudness), replaces Denoise - see [[vfast-editor-music]]
- [ ] vfast Editor music: phase E, zip - see [[vfast-editor-music]]
- [x] vfast Downloader phase 1 (engine; first the four tries: Stop with children, large playlist, update, Deno on 8 GB) - see [[vfast-downloader]]
- [x] vfast Downloader phase 2 (window), tried by the user - see [[vfast-downloader]]
- [x] vfast Downloader: quality choices per video (what it really has, with sizes) - see [[vfast-downloader]]
- [x] vfast Downloader phase 3 (playlist tick list, history, going on after a restart, update button) - see [[vfast-downloader]]
- [x] vfast Downloader phase 3: user click-test - see [[vfast-downloader]]
- [x] vfast Downloader phase 4 (Play in mpv, icon, build, test of the exe, shortcut) - see [[vfast-downloader]]
- [ ] vfast Downloader: user tries the exe from the shortcut, then commit (phases 1-4) - see [[vfast-downloader]]
- [ ] vfast Downloader: put the text of the empty list in the middle - see [[vfast-downloader]]
- [ ] vfast suite: one build and one installer for Editor, Recorder, Downloader, after the Downloader - see [[vfast-suite]]
- [x] vfast Editor phase AU1: engine for audio projects and audio formats ("Audio only", replaces Extract Audio) - see [[vfast-editor-audio]]
- [x] vfast Editor phase AU2: window for audio projects, signs while files are read - see [[vfast-editor-audio]]
- [ ] User click-test of audio projects with a real recording (cut, listen, render MP3), then rebuild the editor zip - see [[vfast-editor-audio]]
- [ ] yt2s: its venv's yt-dlp (2025.1.26) fails on YouTube; raise the pins in yt2s/ and gui/ requirements - see [[vfast-downloader]]
