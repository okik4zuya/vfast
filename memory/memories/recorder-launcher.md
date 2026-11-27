---
name: recorder-launcher
description: Standalone fast-launch Screen Recorder (gui/recorder.py, tkinter, PyInstaller onedir) + vfast-icon-with-red-dot shortcut — why, design, how to build, what is verified
metadata:
  type: project
  tier: T1
  created: 2026-11-27 23:49
  updated: 2026-11-27 23:49
---

# Screen Recorder launcher

User uses Screen Record constantly and vfast.exe (213 MB PyInstaller **onefile**, re-extracted to %TEMP% each launch, plus the full customtkinter App) starts slowly. So: a separate tiny app. Decided with the user: plain **tkinter/ttk** (not PowerShell GUI — would mean rewriting the proven ffmpeg args), **Start must be pressed** (no autostart), **full screen only** (no Region).

- `gui/recorder.py` — dark ttk window: mic, folder (Browse, persisted), filename, Start/Stop, REC timer (also in the title bar). Shares `core/screen_record.py` unchanged (sync fix, MKV→MP4, recovery). Prefs `recorder_dir`/`recorder_mic` via `core/settings.py` (%APPDATA%\vfast\settings.json). Worker threads hand UI work over a `queue` polled by `after(50)` (calling `after` from threads was unreliable under `update()`).
- `gui/recorder.spec` — **onedir** (deliberately; onefile is the slowness), bundles only ffmpeg + icon, excludes customtkinter/PIL/yt_dlp/numpy, upx off. Output `dist/vfast-recorder/` (~212 MB, ffmpeg is nearly all of it).
- Icon: `assets/icon/make_recorder_icon.py` = app-icon-1024 + white-ringed red dot bottom-right → `assets/icon/recorder-icon.ico` (hand-written multi-res ICO, see [[app-icon]]).
- `build-recorder.bat` (root): build + Desktop shortcut "vfast Screen Recorder"; args `noshortcut`, `shortcut` (shortcut only). Separate from `build.bat` ([[packaging]]); not in the NSIS installer.

## Verified (2026-11-27)
Dev run: window up in 0.55 s. Built exe: window visible after 1.11 s on first run (this includes Defender's first scan). Not measured against vfast.exe (a kill-by-name was denied while another vfast might be running). Shortcut created on the Desktop.
**Not verified:** an actual recording (no dshow microphone is listed on this machine — `list_microphones()` returns [] here), Stop/remux from the new UI, close-while-recording prompt.

## Change log
- 2026-11-27 23:49: Created. Built, shortcut made, startup timed; recording itself untested.
