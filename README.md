# vfast

A Windows video-processing toolkit: a simple desktop front-end for **ffmpeg** and **mpv**. Pick a
project folder, choose a tool from the sidebar, run. No command line needed.

## Features

| Tool | What it does |
|---|---|
| Merge | Join several videos into one |
| Speed | Speed up or slow down a video |
| Add / Remove / Extract Audio | Replace, strip or pull out the audio track |
| Denoise | Reduce background noise (RNNoise) |
| Trim | Keep a time range, with a live mpv preview; single range and bulk clips |
| Cut | Remove one or more segments, with a live mpv preview and timeline |
| Overlay | Censor (box, blur, pixelate), add text or a logo, or mute, for a time range |
| Effects | One-click looks and packs (YouTube, Shorts, TikTok, cinematic, fixes) with live mpv preview; combines effects, saved Overlay effects, speed and audio cleanup in a single render |
| Screen Record | Capture the screen and microphone |
| Download | Fetch videos with yt-dlp |

Cut, Trim, Overlay and Effects remember their settings per video in a small file next to it
(`clip.cut.json`, `clip.trim.json`, `clip.overlay.json`, `clip.effects.json`), so they survive switching
panels or closing the app. Cut and Trim also have a **Spec ▾** menu to save or load a spec under any name.

Everything runs locally. The network is only used by the Download panel.

## Install

Download `vfast-setup.exe` and run it, or run from source (below). Windows 10/11, 64-bit.

## Run from source

Requirements: Python 3.11+ and the ffmpeg/mpv binaries (see below).

```
python -m venv venv-gui
venv-gui\Scripts\pip install -r gui\requirements.txt
venv-gui\Scripts\python gui\main.py [project-folder]
```

### Bundled binaries (not in this repo)

`ffmpeg.exe`, `ffprobe.exe`, `ffplay.exe` and `mpv.exe` are too large for git. Download them and
place them in `bin/`:

- ffmpeg / ffprobe / ffplay: https://www.gyan.dev/ffmpeg/builds/ (full build)
- mpv: https://mpv.io/installation/
- only for vfast Downloader: `yt-dlp_win.zip` from https://github.com/yt-dlp/yt-dlp/releases, unpacked to `bin/yt-dlp/`
  (`yt-dlp.exe` and `_internal` side by side), and `deno.exe` from https://github.com/denoland/deno/releases

The RNNoise denoise model is already included at `bin/models/rnnoise-general.rnnn`.

## Build the installer

From the repo root:

```
venv-gui\Scripts\pip install -r gui\requirements-build.txt
venv-gui\Scripts\pyinstaller gui\vfast.spec --noconfirm --clean --distpath dist --workpath build
makensis gui\installer.nsi
```

This produces `dist\vfast.exe` and `vfast-setup.exe` (needs [NSIS](https://nsis.sourceforge.io/)).
The app version lives in one place, `gui/VERSION`; the About tab, the installer and the exe all
read it.

## vfast Downloader

`build-downloader.bat` builds `dist\vfast-downloader\` (with its own `bin\`) and a Desktop shortcut; version in
`gui/DOWNLOADER_VERSION`. From source: `venv-gui\Scripts\python gui\downloader.py`.

## vfast Editor

A separate program: one video on one timeline (split, reorder, speed, text / blur / image, voiceover), rendered once.

```
venv-gui\Scripts\python gui\editor_main.py [video]      run from source
build-editor.bat [nopip] [nozip]                         dist\vfast-editor\ and dist\vfast-editor-<version>.zip
```

The zip holds one folder that runs from anywhere after extracting; its `README.txt`, `register.bat` (Desktop shortcut and Explorer's
right-click menu) and `unregister.bat` come from `gui/editor-zip/`. The version is in `gui/EDITOR_VERSION`.

## Layout

| Path | Holds |
|---|---|
| `gui/` | The app (customtkinter): `app.py`, `panels/`, `widgets/`, `core/` (ffmpeg/mpv logic), `tests/` |
| `presets/` | Command-line front end for the Effects engine (`vfx.ps1` / `vfx.py`) |
| `bin/` | ffmpeg, mpv and the denoise model (binaries are git-ignored) |
| `assets/icon/` | App icon (SVG source, ICO, generator script) |
| `modules/` | Small Python helpers for transcription |
| `legacy/` | The original batch-script versions (`vfast.bat` to `vfast_v0.8.bat`), kept for history |

## Credits

[FFmpeg](https://ffmpeg.org), [mpv](https://mpv.io), [yt-dlp](https://github.com/yt-dlp/yt-dlp),
[RNNoise](https://github.com/xiph/rnnoise), [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter).
Bundled third-party tools keep their own licenses.
