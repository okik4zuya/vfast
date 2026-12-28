---
name: recorder-launcher
description: Standalone fast-launch Screen Recorder (gui/recorder.py, tkinter, PyInstaller onedir) + vfast-icon-with-red-dot shortcut — why, design, how to build, what is verified
metadata:
  type: project
  tier: T1
  created: 2026-11-27 23:49
  updated: 2026-12-29 04:29
---

# Screen Recorder launcher

User uses Screen Record constantly and vfast.exe (213 MB PyInstaller **onefile**, re-extracted to %TEMP% each launch, plus the full customtkinter App) starts slowly. So: a separate tiny app. Decided with the user: plain **tkinter/ttk** (not PowerShell GUI — would mean rewriting the proven ffmpeg args), **Start must be pressed** (no autostart), **full screen only** (no Region).

- `gui/recorder.py` — dark ttk window: mic, folder (Browse, persisted), filename, Start/Stop, REC timer (also in the title bar). Shares `core/screen_record.py` unchanged (sync fix, MKV→MP4, recovery). Prefs `recorder_dir`/`recorder_mic` via `core/settings.py` (%APPDATA%\vfast\settings.json). Worker threads hand UI work over a `queue` polled by `after(50)` (calling `after` from threads was unreliable under `update()`).
- `gui/recorder.spec` — **onedir** (deliberately; onefile is the slowness), bundles only ffmpeg + icon, excludes customtkinter/PIL/yt_dlp/numpy, upx off. Output `dist/vfast-recorder/` (~212 MB, ffmpeg is nearly all of it).
- Icon: `assets/icon/make_recorder_icon.py` = app-icon-1024 + white-ringed red dot bottom-right → `assets/icon/recorder-icon.ico` (hand-written multi-res ICO, see [[app-icon]]).
- `build-recorder.bat` (root): build + Desktop shortcut "vfast Screen Recorder"; args `noshortcut`, `shortcut` (shortcut only). Separate from `build.bat` ([[packaging]]); not in the NSIS installer.

## UI additions (2026-11-28, from user feedback)
- **Combobox colours:** ttk `clam` paints readonly/disabled fields light grey with grey text → fixed with explicit `style.map` (fieldbackground/foreground/background for readonly+disabled) and `option_add("*TCombobox*Listbox...")` for the dropdown list.
- **Title bug:** window title stayed "● REC hh:mm:ss" after Stop → reset in `_on_stopped`.
- **Console** (Text widget, bottom): recorder log lines + `[ScreenRecord] Saved <path>` / `Recovered <path>` with the path as a clickable link (`explorer /select,`). Replaced an earlier "Open containing folder" label the user did not want.
- **About** (small "About" link, bottom right → Toplevel): name, version (reads `VERSION`; bundled via recorder.spec datas), description, GitHub link https://github.com/okik4zuya/vfast.
- Screenshot-testing tip: grab the Toplevel by its `winfo_rootx/rooty` with `-topmost` set, otherwise PIL's ImageGrab captures the editor on top.

## Mic boost row (2026-12-03)
New row 3 "Mic boost": Off/+6/+12/+18/+24 dB combobox + "Normalize (experimental)" checkbox (default off since it failed live); other rows shifted down, window 460x465. Details, filter chain and measurements in [[screen-record]]. Smoke-tested headlessly (window builds, lock/unlock works).

## Gotchas
- Rebuild fails with `PermissionError ... python313.dll` while a recorder window is open (the DLL is locked): close the app first. Don't kill by process name (could hit a running vfast / a recording).
- Writing Python via a bash heredoc turns `
` inside string literals into real newlines (SyntaxError) — use the Edit tool for those lines.
- Adding a new shortcut on another machine: copy `distfast-recorder\` and create the shortcut by hand, or run `build-recorder.bat` from the repo; NSIS installer integration offered, not done.

## Verified (2026-11-27)
Dev run: window up in 0.55 s. Built exe: window visible after 1.11 s on first run (this includes Defender's first scan). Not measured against vfast.exe (a kill-by-name was denied while another vfast might be running). Shortcut created on the Desktop.
**Exe rebuilt 2026-12-29** (starts; has the interruption handling of [[screen-record]]). From Claude's shell the bat needs its full path: `cmd /c C:\vfast\build-recorder.bat noshortcut`.
**Not verified:** the 2026-11-28 UI changes in the built exe (the last rebuild with About failed on the locked DLL), clicking the console link / About link in the exe, an actual recording (no dshow microphone is listed on this machine — `list_microphones()` returns [] here), Stop/remux from the new UI, close-while-recording prompt.

## Change log
- 2026-11-27 23:49: Created. Built, shortcut made, startup timed; recording itself untested.
- 2026-11-28 00:08: Added combobox colour fix, title reset, console with clickable result path, About page; last rebuild (About) pending because the exe was open.
- 2026-12-03 09:19: Added Mic boost + Normalize row (see [[screen-record]]); exe rebuild pending.
- 2026-12-03 10:41: Normalize now default off, labelled experimental.
- 2026-12-29 04:29: Interrupted state in the UI, exe rebuilt.
