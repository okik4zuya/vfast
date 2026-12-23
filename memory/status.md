---
name: status
description: Living current-state narrative for vfast
metadata:
  type: project
  tier: T0
  created: 2026-09-11 10:48
  updated: 2026-12-23 11:56
---

# vfast — Status

## Current state

**2026-12-23 11:56. HEAD 003fce5, gui/VERSION 0.1.2. Uncommitted: timeline migration phases 1-3 and the additions below.**
- Timeline migration: phases 1 (foundation), 2 (Trim) and 3 (Cut) of 4 done; Cut starts empty. Added on the user's request: player
  keys on the timeline, <-> cursor over block edges, Start / End flag on the red playhead (Cut + Trim).
- Transport buttons and hint texts removed in Cut, Trim, Voiceover on the user's request; 446 tests, one failed once in the full run (OK alone).
- **vfast Editor: detailed plan written, nothing built** (separate app, current GUI stays) - [[vfast-editor]].
- **Next: the user click-tests Cut and Trim (list in [[todo-list]]), then commit, then editor phase 1 after their yes.**
- On hold, covered by the editor: timeline phase 4 (Overlay), overlay inside the Cut render - [[timeline-migration]].
- Voiceover: phases 0-4 of 7 + Recorded R1/R2 done; user picks the TTS route; R3 click-tests - [[voiceover-engines]].
- Cut speed-up ranges: Phases 1-2 of 4 done, not click-tested; Phase 3 waits for the user - [[cut-speed-ranges]].
- Denoise presets: user still has to listen - [[denoise-voice-presets]].
- Open: click-tests, installer rebuild - [[todo-list]].

## Archive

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
