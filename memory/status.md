---
name: status
description: Living current-state narrative for vfast
metadata:
  type: project
  tier: T0
  created: 2026-09-11 10:48
  updated: 2026-11-28 00:08
---

# vfast — Status

## Current state

**2026-11-04, uncommitted on top of v0.1.1 (HEAD fee0053); gui/VERSION = 0.1.2.** Work since v0.1.1, all headless-verified
(98 unit tests pass: cd gui, then venv-gui/Scripts/python -m unittest discover -s tests -t .), none click-tested by the user
except the first item:
- Screen Record: black start + A/V desync fixed (user confirmed); now records to .rec.mkv and remuxes to MP4 on Stop, leftovers
  auto-recovered - [[screen-record]].
- Cut/Trim jump-to-range: field click/Enter seeks, one ▶ per range row (left of Start), Trim single ▶, timeline scrub, "join"
  preview for Cut - [[range-navigation]]. Bulk Trim no longer skips rows silently (logs reasons, refuses half-filled rows);
  the user's original "only clip_2/clip_3" cause was never confirmed.
- build.bat at the repo root (args: exe, nopip) - [[packaging]]. dist/vfast.exe (0.1.2) rebuilt 2026-11-04; vfast-setup.exe not.
- Standalone Screen Recorder launcher (tkinter, onedir exe, red-dot icon Desktop shortcut) built 2026-11-27, window up ~1.1 s; 2026-11-28 added mic colour fix,
  console with clickable result path, About page (last exe rebuild pending: close the app first); recording itself untested - [[recorder-launcher]].

**Open:** real-mpv click-test of jump-to-range; real-mic + kill test of the new screen-record flow; rebuild the installer and test
the built exe; commit these changes (not committed). Everything else is in [[todo-list]].

## Archive

- 2026-09-11: Memory system freshly scaffolded, adapting only ARTi's `memory/` folder convention —
  this is a Windows video-processing tool repo, not an ARTi research/manuscript project, so no
  idea/writing/literature/submission folders or `arti-db` project registration were created.
- 2026-09-12 (sessions 1-5): Built the Cut panel's embedded mpv preview end-to-end (new
  `mpv_ipc.py`/`mpv_embed.py`, `CutPanel` restructure, aspect-matching, layout redesigns) and fixed
  several real bugs along the way (invisible preview from a `pack_propagate`/`grid_propagate`
  mismatch, layout overflow hiding controls, `SegmentRowList` not auto-selecting new rows). Also
  shipped Refresh button, task-completion log reporting, Cut timeline active-range highlighting,
  build-speed tiers, output-filename fields, closed 4/5 `inbox/ide.md` items (project folder, Open
  Folder button, mpv OSD clock, dshow mic detection), added arnndn denoise, and verified the
  Download panel end-to-end against real YouTube URLs. Full session-by-session detail archived in
  [[cut-panel-mpv-embed]] and [[gui-rewrite]] — not repeated here to keep this file from growing
  unbounded; see those files' own change logs for the history.
- 2026-09-12 (sessions 6-14): Cut panel transport buttons + keybindings, relative+exact seek fix,
  width-driven preview + draggable sash, scrollable left pane + Home/End; locked app icon wired into
  build; NSIS installer built; frozen-exe `panels` import fix (`sys.path.insert` before
  `collect_submodules`). Detail in [[cut-panel-mpv-embed]] and [[packaging]].
- 2026-10-14: Overlay engine prototype (`core/overlay.py`) + `vfast-overlay` skill; see [[overlay-engine]].
- 2026-10-14: Layout pass (collapsible sidebar, collapsed log console, fixed transport, capped preview) -
  [[ui-layout-pass]]; tab-switch speedup + loading overlay - [[panel-loading]]; Trim rebuilt on the Cut layout -
  [[trim-panel-redesign]]; Overlay panel - [[overlay-engine]]; blurry shortcut icon fixed (ICO had only 16px) and
  exe + `vfast-setup.exe` rebuilt - [[app-icon]], [[packaging]]. All headless/screenshot-verified, not click-tested.
- 2026-10-16: Effects panel + engine ([[effects-panel]]); selected video kept across panels; Cut/Trim/Overlay/Effects spec
  persistence on `core/sidecar.py` ([[cut-trim-spec]]); sidebar padding tightened so 13 buttons fit minsize 520.
- 2026-11-03/04: Screen Record sync fix + crash-safe MKV recording ([[screen-record]]); Cut/Trim jump-to-range and bulk_trim fix ([[range-navigation]]); build.bat ([[packaging]]).
