---
name: memory-index
description: Index of vfast project memory files — pointers only
metadata:
  type: project
  tier: T0
  created: 2026-09-11 10:48
  updated: 2026-12-29 23:38
---

# vfast — Memory Index

- [repo-overview.md](memories/repo-overview.md) — what vfast is, subproject layout, known issues
- [gui-rewrite.md](memories/gui-rewrite.md) — customtkinter GUI in gui/: architecture, verified vs. not, Download panel history, Denoise arnndn
- [cut-panel-mpv-embed.md](memories/cut-panel-mpv-embed.md) — Cut panel embedded mpv preview: architecture, IPC transport controls, mouse fix (WS_DISABLED window), open items
- [app-icon.md](memories/app-icon.md) — locked app icon SVG design + Pillow-based PNG/ICO generator (now wired in, see [[packaging]])
- [packaging.md](memories/packaging.md) — PyInstaller + NSIS build pipeline, verified end-to-end incl. yt-dlp frozen-mode fix
- [overlay-engine.md](memories/overlay-engine.md) — ffmpeg overlay/sensor engine (core/overlay.py): API, spec, tested results, plan for the GUI Overlay panel (step 2)
- [trim-panel-redesign.md](memories/trim-panel-redesign.md) — Trim rebuilt on the Cut layout (embedded mpv + ⏺ capture, shared VideoPane); plan + what was verified
- [panel-loading.md](memories/panel-loading.md) — why tab switches were slow (2 serial ffprobe/video, uncached, main thread) + cached probe, off-thread warm-up, loading overlay
- [effects-panel.md](memories/effects-panel.md) — Effects panel: one-render pipeline (presets/packs + Overlay + speed + audio), per-video spec persistence, live mpv preview, CLI, tests
- [cut-trim-spec.md](memories/cut-trim-spec.md) — per-video spec persistence for Cut/Trim/Overlay (+Effects): shared sidecar session, Spec ▾ save/load, banner
- [cut-speed-ranges.md](memories/cut-speed-ranges.md) — speed-up ranges in Cut: phases 1-2 done, Auto-mark + split-at planned, decisions
- [screen-record.md](memories/screen-record.md) — Screen Record: A/V sync fix, crash-safe MKV→MP4, frozen picture (UAC) → goes on in parts, quiet-mic diagnosis, Mic boost/Normalize
- [range-navigation.md](memories/range-navigation.md) — Cut/Trim jump-to-range (field click seeks, ▶ per row, scrub) + bulk_trim silent-skip fix; design decisions
- [ui-layout-pass.md](memories/ui-layout-pass.md) — collapsible sidebar (Ctrl+B), collapsed-by-default log console, fixed transport + capped mpv preview, settings.json prefs
- [recorder-launcher.md](memories/recorder-launcher.md) — standalone fast tkinter Screen Recorder (onedir exe, red-dot icon shortcut, console, About), build-recorder.bat
- [denoise-voice-presets.md](memories/denoise-voice-presets.md) — Denoise Voice presets, analysis card, what the user rejected by ear, measurement traps
- [voiceover-panel.md](memories/voiceover-panel.md) — ElevenLabs Voiceover panel: phases 1-4 done (Generate/Render, synced preview B, live API facts, as-built architecture); decisions + phases
- [voiceover-engines.md](memories/voiceover-engines.md) — voice sources compared (sourced 2026-12-17); ElevenLabs + Recorded + edge-tts; Recorded R1+R2 built, E1-E3 planned
- [timeline-migration.md](memories/timeline-migration.md) — Trim/Cut/Overlay onto the new timeline: plan, shared interactions, phases 1-3 (Trim, Cut) done; pending render-merge idea
- [vfast-editor.md](memories/vfast-editor.md) — vfast Editor, separate one-timeline app: phases 1-3 built (engine, window, voice), rules of the run, plan; later phases in vfast-editor-clips
- [vfast-editor-clips.md](memories/vfast-editor-clips.md) — vfast Editor on a clip timeline: phases 4-9 as built (EDL preview, clip engine, window, arranging, finish, packaging as a zip)
- [vfast-editor-voice-edit.md](memories/vfast-editor-voice-edit.md) — plan (not built): trim / split / speed / fit for a cue's voice, beside re-recording takes
- [vfast-editor-merge-split-audio.md](memories/vfast-editor-merge-split-audio.md) — built: merge several files, each clip as a file, mute, frame steps; add audio is a plan; order of the phases before packaging
- [vfast-editor-zen-mode.md](memories/vfast-editor-zen-mode.md) — zen mode (built, committed 69f3bc6): F11, floating timeline, H; trial numbers, rules, traps, gaps
- [vfast-editor-script-page.md](memories/vfast-editor-script-page.md) — voiceover workflow (plan, core/cueplan.py), growing cue box, Ctrl+↑/↓, Script page; typing delay, traps
- [vfast-editor-outside-changes.md](memories/vfast-editor-outside-changes.md) — editor reloads what Claude writes to .edit.json, core/cuetool.py, skill vfast-voiceover, tests on a hidden desktop
- [vfast-editor-music.md](memories/vfast-editor-music.md) — phases A-C and D1 built (music; one-click Styles, Brighter, 0.5x; not click-tested), D2 (sound of the Styles) next: Music track, playlist, volume per clip, ducking, tracklist; phases A-E
- [vfast-editor-audio.md](memories/vfast-editor-audio.md) — audio projects (open MP3, split, clips as audio files) and "Audio only" render: AU1 (engine) and AU2 (window) built, uncommitted; click-test open
- [vfast-downloader.md](memories/vfast-downloader.md) — standalone downloader: all 4 phases built (engine, window, playlists, updating, exe, shortcut), decisions, how to drive the exe in a test, measurements, yt-dlp facts of 2026.12.12
- [vfast-suite.md](memories/vfast-suite.md) — plan (not built): Editor + Recorder + Downloader in one folder with one bin/; vfast.exe deprecated, gaps left

## Change log

- 2026-12-29 23:38: [[vfast-editor-audio]] line: AU2 built.
- 2026-12-29 14:33: Added [[vfast-editor-audio]] (plan only).
- 2026-12-29 12:15: [[vfast-downloader]] line: phase 4 done.
- 2026-12-29 11:19: [[vfast-editor-music]] line: phase D1 done.
- 2026-12-29 10:01: [[vfast-editor-music]] line: phase D planned anew.
- 2026-12-29 09:41: Added [[vfast-downloader]] and [[vfast-suite]] (plans only).
- 2026-12-29 08:06: [[vfast-editor-music]] line: phase C done.
- 2026-12-29 06:58: [[vfast-editor-music]] line: phase B done.
- 2026-12-29 04:46: Added [[vfast-editor-music]] (plan only).
- 2026-12-29 04:29: [[screen-record]] line: frozen picture.
- 2026-12-24 19:43: [[vfast-editor-clips]] line: phase 9 done.
- 2026-12-24 17:10: Added [[vfast-editor-outside-changes]].
- 2026-12-24 13:10: Added [[vfast-editor-script-page]].
- 2026-12-24 10:36: [[vfast-editor-zen-mode]] line: built.
- 2026-12-24 08:29: Added [[vfast-editor-merge-split-audio]] and [[vfast-editor-zen-mode]] (plans only).
- 2026-12-24 08:19: Added [[vfast-editor-voice-edit]] (plan only).
- 2026-12-24 06:30: [[vfast-editor-clips]] line: phase 8 done.
- 2026-12-23 22:41: [[vfast-editor-clips]] line: phase 7 done.
- 2026-12-23 21:11: [[vfast-editor-clips]] line: phase 6 done.
- 2026-12-23 19:30: [[vfast-editor-clips]] line: phase 4 done.
- 2026-12-23 14:47: Added [[vfast-editor-clips]].
- 2026-12-23 14:21: [[vfast-editor]] line: phase 3 built.
- 2026-12-23 13:12: [[vfast-editor]] line: phase 2 built.
- 2026-12-23 12:34: [[vfast-editor]] line: phase 1 built; long lines shortened.
- 2026-12-23 11:56: Added [[vfast-editor]] (plan only).
- 2026-12-23 05:34: [[timeline-migration]] line: phase 2 done.
- 2026-12-23 05:11: Added [[timeline-migration]].
- 2026-12-17 12:18: [[cut-panel-mpv-embed]] line mentions the mouse fix.
- 2026-12-17 11:51: [[voiceover-engines]] line: Recorded built.
- 2026-12-17 10:57: Added [[voiceover-engines]].
- 2026-09-12 to 2026-12-17: older index changes folded; detail is in each file's own log.

Per-session detail lives in each memory file's own change log (see files above and `status.md`'s
Archive), not here — this index only tracks when it was last reorganized.
