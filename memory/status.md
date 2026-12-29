---
name: status
description: Living current-state narrative for vfast
metadata:
  type: project
  tier: T0
  created: 2026-09-11 10:48
  updated: 2026-12-29 12:15
---

# vfast — Status

## Current state

**2026-12-29 12:15. HEAD bdda80a, gui/VERSION 0.1.2, gui/EDITOR_VERSION 0.1.0.** No Editor exe or zip was built from the three items below.
- **Uncommitted, not click-tested:** Editor phase D1: Style for the video or a clip, Brighter, Strength, fade, 0.5x; preview equals render; all tests OK but the one that needs a real screen - [[vfast-editor-music]].
- **Committed (bdda80a), click-test not reported:** Copy to start takes the voice along - [[vfast-editor-clips]].
- **Committed (bdda80a), click-test and listening not reported:** music (phases B and C): Music track, "Audio…", Music and Song pages, volume per clip, tracklist, preview with a second player, tick box for "Each clip as a file"; 876 of 877 tests OK (the other one needs a real screen) - [[vfast-editor-music]].
- **Committed (71205fc), built into `dist/vfast-editor/` and the zip, not click-tested by the user:** no jump behind a sped-up clip any more; D deletes; 8x button (1x gone); name of the rendered file can be typed; speed keys 1-8 - [[vfast-editor-clips]].
- Committed, click-test not reported: zen mode [[vfast-editor-zen-mode]], script page [[vfast-editor-script-page]], changes from outside [[vfast-editor-outside-changes]], Trim / Cut on the new timeline [[timeline-migration]].
- Committed (71205fc): Screen Recorder goes on by itself after a UAC prompt / lock froze the picture; recorder exe rebuilt and confirmed by the user on a real recording, vfast.exe not rebuilt - [[screen-record]].
- **Next: the user's click-test (D1, music, Copy to start; list given in chat), then phase D2** - "Handoff to phase D2" in [[vfast-editor-music]].
- **vfast.exe is deprecated (user, 2026-12-29).** Plans: vfast Downloader [[vfast-downloader]], one package for the three apps [[vfast-suite]]. No code for the suite yet.
- **Uncommitted, tried by the user, all OK:** vfast Downloader phases 1-3 (engine, window, playlists, history, update).
- **Uncommitted, exe tested by Claude, not yet by the user:** vfast Downloader phase 4: Play in mpv, icon, `dist/vfast-downloader/` (664 MB, opens in 1-2 s), Desktop shortcut. Next: the user's try of the exe, commit, then the suite - [[vfast-downloader]], [[vfast-suite]].
- Put off, plan only: [[vfast-editor-voice-edit]].
- Waiting for the user: TTS route [[voiceover-engines]], speed-up phase 3 [[cut-speed-ranges]], listening [[denoise-voice-presets]].
- Open click-tests and rebuilds: `todo-list.md`.

## Archive

- 2026-12-29 12:15: vfast Downloader phase 4 (mpv, icon, exe, shortcut) built and tested, uncommitted - [[vfast-downloader]].
- 2026-12-29 11:39: vfast Downloader phase 3 built and tested, uncommitted - [[vfast-downloader]].
- 2026-12-29 11:28: vfast Downloader phases 1 and 2 built, tested and tried by the user, uncommitted - [[vfast-downloader]].
- 2026-12-29 11:19: Editor phase D1 (Styles, Brighter, fade, 0.5x) built and tested, uncommitted - [[vfast-editor-music]].
- 2026-12-29 08:06: music window (phase C) built, preview sync measured, uncommitted - [[vfast-editor-music]].
- 2026-12-29 06:58: Copy to start with voice, then the music engine (phase B) built and tested, uncommitted - [[vfast-editor-clips]], [[vfast-editor-music]].
- 2026-12-29 05:19: phase A of the music plan: sync of a second player measured, go; music as pieces; handoff to B - [[vfast-editor-music]].
- 2026-12-29 04:46: plan for music, volume per clip, ducking, tracklist, looks and slow motion written after a discussion; no code - [[vfast-editor-music]].
- 2026-12-29 04:29: frozen picture in screen recordings diagnosed and fixed (parts, joined at Stop), uncommitted - [[screen-record]].
- 2026-12-28 16:15: session end - speed keys 1-8 (one or several clips), exe and zip built again, uncommitted; click-test list given to the user - [[vfast-editor-clips]].
- 2026-12-28 12:56: session end - preview jump behind sped-up clips, D key, 8x button, render name; editor and zip built twice, uncommitted - [[vfast-editor-clips]].
- 2026-12-24 20:05: session end - the scripts of the zip merged into `register.bat` / `unregister.bat`, zip built again; where data is kept written down - [[vfast-editor-clips]], [[vfast-editor]].
- 2026-12-24 19:43: vfast Editor phase 9 (packaging as a zip) built and tested, uncommitted - [[vfast-editor-clips]].
- 2026-12-24 17:10: reload of outside changes, cue tool and skill vfast-voiceover built and tested; window tests now run on a hidden desktop - [[vfast-editor-outside-changes]].
- 2026-12-24 13:13: session end - script writing in vfast Editor (growing cue box, Ctrl+↑/↓, Script page) built and tested, uncommitted; click-test list given to the user - [[vfast-editor-script-page]].
- 2026-12-24 10:36: session end - vfast Editor zen mode built and tested, uncommitted; right-click entry added to the packaging plan - [[vfast-editor-zen-mode]], [[vfast-editor-clips]].
- 2026-12-24 09:43: vfast Editor phase 8 (7ff9bf3) and the small phase (cd6e324) committed - [[vfast-editor-clips]], [[vfast-editor-merge-split-audio]].
- 2026-12-23 22:41: vfast Editor phase 7 (arranging) done, later committed as 8b397ad - [[vfast-editor-clips]].
- 2026-12-23 21:11: vfast Editor phase 6 (window on the clip engine) done, later committed as 6a36ddc - [[vfast-editor-clips]].
- 2026-12-23 20:08: vfast Editor phases 3 (Voice, click-tested by the user) and 5 (clip engine) done, later committed as a448b8c - [[vfast-editor-clips]].
- 2026-12-23 13:12: vfast Editor phase 2 (window) done, later committed as b0cc5c3 - [[vfast-editor]].
- 2026-12-23 08:21: session end - phase 3 (Cut), then player keys, resize cursor and playhead flag; click-tests open - [[timeline-migration]].
- 2026-12-23 06:09: Cut moved onto the shared timeline, old widget deleted, Trim playhead and slow-drag bugs fixed - [[timeline-migration]].
- 2026-12-23 05:37: session end - Voiceover timeline made shared (tracks, TimelinePlayer) and Trim moved onto it; render merge pending - [[timeline-migration]].
- 2026-12-17 12:18: session end - embedded mpv mouse input fixed (WS_DISABLED window enabled, click-to-pause, OSC clickable, focus via IPC) - [[cut-panel-mpv-embed]].
- 2026-12-17 11:51: session end - voice sources decided (D23-D27), Recorded engine R1+R2 built, first real take OK, ElevenLabs Free/library-voice limit confirmed - [[voiceover-engines]].
- 2026-12-17 11:35: Recorded engine R2 (panel) built and tested - [[voiceover-engines]].
- 2026-12-17 11:23: Recorded engine R1 (core only) built and tested - [[voiceover-engines]].
- 2026-12-17 10:57: voice sources compared from official pages; user chose ElevenLabs + Recorded + edge-tts, Recorded first; plan in [[voiceover-engines]].
- 2026-12-17: Voiceover plan created (05:15), phases 0-3 built and tested (07:51), phase 4a panel (08:24), phase 4b Generate/Render + first live call + preview prototype (08:55) - [[voiceover-panel]].
- 2026-12-09: speed-up ranges Phases 1-2 (143 tests, headless + screenshots) - [[cut-speed-ranges]], [[cut-trim-spec]].
- 2026-12-03 (state block before the speed-ranges session, condensed): **2026-12-03 10:41, on top of HEAD bbb1ef5; gui/VERSION = 0.1.2; everything below is UNCOMMITTED (user: don't commit yet).** Latest session (audio): "silent parts" in a recording = quiet webcam mic + driver gate, not code. Recorder got Mic boost + "Normalize (experimental)", which failed live (noise +30 dB on a -46 dB floor) -> default off - [[screen-record]]. Frozen exe lacked the RNNoise model -> vfast.spec fixed - [[packaging]]. Denoise panel got Voice - Natural / Voice - Clean presets (RNNoise only as a look-ahead gate detector, because the user heard every RNNoise-processed voice as robotic/watery), an auto analysis card (consonant-band status) and pause-noise depth - [[denoise-voice-presets]]. 110 tests pass; headless screenshots only. User is rebuilding with `build.bat`; next: they LISTEN to preset output (never judged by ear yet). Recorder exe needs `build-recorder.bat` separatel ...
- 2026-09-11: Memory system freshly scaffolded, adapting only ARTi's `memory/` folder convention —
  this is a Windows video-processing tool repo, not an ARTi research/manuscript project, so no
  idea/writing/literature/submission folders or `arti-db` project registration were created.
- 2026-09-12 (sessions 1-5): Built the Cut panel's embedded mpv preview end-to-end (new
  `mpv_ipc.py`/`mpv_embed.py`, `CutPanel` restructure, aspect-matching, layout redesigns) and fixed
  several real bugs along the way (invisible preview from a `pack_propagate`/`grid_propagate`
  mismatch, layout overflow hiding controls, `SegmentRowList` not auto-selecting new rows). Also
  shipped Refresh button, task-completion log reporting, Cut timeline active-range highlighting,
  build-speed tiers, output-filename fields, closed 4/5 inbox ide-notes items (project folder, Open
  Folder button, mpv OSD clock, dshow mic detection), added arnndn denoise, and verified the
  Download panel end-to-end against real YouTube URLs. Full session-by-session detail archived in
  [[cut-panel-mpv-embed]] and [[gui-rewrite]] — not repeated here to keep this file from growing
  unbounded; see those files' own change logs for the history.
- 2026-09-12 (sessions 6-14): Cut panel transport buttons + keybindings, relative+exact seek fix,
  width-driven preview + draggable sash, scrollable left pane + Home/End; locked app icon wired into
  build; NSIS installer built; frozen-exe `panels` import fix (`sys.path.insert` before
  `collect_submodules`). Detail in [[cut-panel-mpv-embed]] and [[packaging]].
- 2026-10-14: Overlay engine prototype (`gui/core/overlay.py`) + `vfast-overlay` skill; see [[overlay-engine]].
- 2026-10-14: Layout pass (collapsible sidebar, collapsed log console, fixed transport, capped preview) -
  [[ui-layout-pass]]; tab-switch speedup + loading overlay - [[panel-loading]]; Trim rebuilt on the Cut layout -
  [[trim-panel-redesign]]; Overlay panel - [[overlay-engine]]; blurry shortcut icon fixed (ICO had only 16px) and
  exe + `vfast-setup.exe` rebuilt - [[app-icon]], [[packaging]]. All headless/screenshot-verified, not click-tested.
- 2026-10-16: Effects panel + engine ([[effects-panel]]); selected video kept across panels; Cut/Trim/Overlay/Effects spec
  persistence on `gui/core/sidecar.py` ([[cut-trim-spec]]); sidebar padding tightened so 13 buttons fit minsize 520.
- 2026-11-03/04: Screen Record sync fix + crash-safe MKV recording ([[screen-record]]); Cut/Trim jump-to-range and bulk_trim fix ([[range-navigation]]); build.bat ([[packaging]]).
