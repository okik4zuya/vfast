---
name: memory-index
description: Index of vfast project memory files — pointers only
metadata:
  type: project
  tier: T0
  created: 2026-09-11 10:48
  updated: 2026-12-23 11:56
---

# vfast — Memory Index

- [repo-overview.md](memories/repo-overview.md) — what vfast is, subproject layout, known issues
- [gui-rewrite.md](memories/gui-rewrite.md) — customtkinter GUI in gui/: architecture, verified vs. not, Download panel history, Denoise arnndn
- [cut-panel-mpv-embed.md](memories/cut-panel-mpv-embed.md) — Cut panel embedded mpv preview: architecture, IPC transport controls, mouse fix (WS_DISABLED window), open items — own change log has full session history
- [app-icon.md](memories/app-icon.md) — locked app icon SVG design + Pillow-based PNG/ICO generator (now wired in, see [[packaging]])
- [packaging.md](memories/packaging.md) — PyInstaller + NSIS build pipeline, verified end-to-end incl. yt-dlp frozen-mode fix
- [overlay-engine.md](memories/overlay-engine.md) — ffmpeg overlay/sensor engine (core/overlay.py): API, spec, tested results, plan for the GUI Overlay panel (step 2)
- [trim-panel-redesign.md](memories/trim-panel-redesign.md) — Trim rebuilt on the Cut layout (embedded mpv + ⏺ capture, shared VideoPane); plan + what was verified
- [panel-loading.md](memories/panel-loading.md) — why tab switches were slow (2 serial ffprobe/video, uncached, main thread) + cached probe, off-thread warm-up, loading overlay
- [effects-panel.md](memories/effects-panel.md) — Effects panel: one-render pipeline (presets/packs + Overlay + speed + audio), per-video spec persistence, live mpv preview, CLI, tests
- [cut-trim-spec.md](memories/cut-trim-spec.md) — per-video spec persistence for Cut/Trim/Overlay (+Effects): shared sidecar session, Spec ▾ save/load, banner
- [cut-speed-ranges.md](memories/cut-speed-ranges.md) — speed-up ranges in Cut: phases 1-2 done, Auto-mark + split-at planned, decisions
- [screen-record.md](memories/screen-record.md) — Screen Record: A/V sync fix, crash-safe MKV→MP4, quiet-mic diagnosis, Mic boost/Normalize
- [range-navigation.md](memories/range-navigation.md) — Cut/Trim jump-to-range (field click seeks, ▶ per row, scrub) + bulk_trim silent-skip fix; design decisions
- [ui-layout-pass.md](memories/ui-layout-pass.md) — collapsible sidebar (Ctrl+B), collapsed-by-default log console, fixed transport + capped mpv preview, settings.json prefs
- [recorder-launcher.md](memories/recorder-launcher.md) — standalone fast tkinter Screen Recorder (onedir exe, red-dot icon shortcut, console, About), build-recorder.bat
- [denoise-voice-presets.md](memories/denoise-voice-presets.md) — Denoise Voice presets, analysis card, what the user rejected by ear, measurement traps
- [voiceover-panel.md](memories/voiceover-panel.md) — ElevenLabs Voiceover panel: phases 1-4 done (Generate/Render, synced preview B, live API facts, as-built architecture); decisions + phases
- [voiceover-engines.md](memories/voiceover-engines.md) — voice sources compared (sourced 2026-12-17); ElevenLabs + Recorded + edge-tts; Recorded R1+R2 built, E1-E3 planned
- [timeline-migration.md](memories/timeline-migration.md) — Trim/Cut/Overlay onto the new timeline: plan, shared interactions, phases 1-3 (Trim, Cut) done, Start / End flag on the playhead; pending render-merge idea
- [vfast-editor.md](memories/vfast-editor.md) — PLAN for vfast Editor: separate one-timeline app (Remove, Speed-up, Overlay, Voice), source-time spec, two-step render, phases, zip packaging

## Change log

- 2026-12-23 11:56: Added [[vfast-editor]] (plan only).
- 2026-12-23 05:34: [[timeline-migration]] line: phase 2 done.
- 2026-12-23 05:11: Added [[timeline-migration]].
- 2026-12-17 12:18: [[cut-panel-mpv-embed]] line mentions the mouse fix.
- 2026-12-17 11:51: [[voiceover-engines]] line: Recorded built.
- 2026-12-17 10:57: Added [[voiceover-engines]].
- 2026-12-17 10:05: [[voiceover-panel]] line mentions the as-built architecture.
- 2026-12-17 09:51: [[voiceover-panel]] render limit fixed (no index line change).
- 2026-12-17 09:22: [[voiceover-panel]] line: synced preview B built.
- 2026-12-17 08:55: [[voiceover-panel]] line: phase 4b done.
- 2026-12-17 08:24: [[voiceover-panel]] line: phase 4a done.
- 2026-12-17 07:48: [[voiceover-panel]] line: phases 1-3 done.
- 2026-12-17 07:32: [[voiceover-panel]] line: phases 1-2 done.
- 2026-12-17 07:23: [[voiceover-panel]] line: phase 1 done.
- 2026-12-17 05:15: Added [[voiceover-panel]] (plan only).
- 2026-12-14 13:07: Shortened long index lines.
- 2026-12-09 12:56: Updated [[cut-speed-ranges]] line (phase 2 done).
- 2026-12-09 12:39: Updated [[cut-speed-ranges]] line (phase 1 done); [[cut-trim-spec]] has schema v2.
- 2026-12-03 10:41: Added [[denoise-voice-presets]]; updated [[screen-record]] line.
- 2026-12-03 09:19: Updated [[screen-record]] line (mic boost / Normalize).
- 2026-09-12 to 2026-11-28: Added pointers as topic files were created; compacted this log.

Per-session detail lives in each memory file's own change log (see files above and [[status]]'s
Archive), not here — this index only tracks when it was last reorganized.
