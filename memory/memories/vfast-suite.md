---
name: vfast-suite
description: Plan (not built) for shipping Editor, Recorder and Downloader as one folder with one shared bin/ and one installer; vfast.exe deprecated (user, 2026-12-29) with the list of its functions that have no replacement yet
metadata:
  type: project
  tier: T1
  created: 2026-12-29 09:41
  updated: 2026-12-29 15:41
---

# vfast suite

Status: **plan only.** A way of packaging, **not a launcher**: no extra window, each app is opened from its own shortcut.

## vfast.exe is deprecated (user, 2026-12-29)
Its functions move bit by bit to vfast Editor and the other apps. So: not in the suite, no new features, no move to a shared `bin/`.
Its source stays until the gaps below are closed. **`gui/core/` is shared with the Editor and the Recorder: never delete a core module only because a panel goes.**

| Old panel | Replacement |
|---|---|
| Trim, Cut, Merge, Speed (1-8x), Remove Audio, Overlay, Voiceover | vfast Editor |
| Add Audio | Editor's Music track (built, uncommitted); narration file as a cue: plan in [[vfast-editor-merge-split-audio]] |
| Effects | Editor phase D: one-click Styles - [[vfast-editor-music]]; 9:16 put off, 1:1 dropped |
| Speed below 1x | Editor phase D1: 0.5x button |
| Screen Record | vfast Recorder [[recorder-launcher]] |
| Download | vfast Downloader [[vfast-downloader]] |
| Denoise (sound of a video) | Editor phase D2: inside the Styles |
| **Extract Audio** | Editor phase AU1 (engine, built) / AU2 (window, open): audio formats at render - [[vfast-editor-audio]] |

The table goes by the panels and the Editor's modules and notes, not by a test of each option.

## Shape
```
vfast/
  vfast-editor.exe  vfast-recorder.exe  vfast-downloader.exe
  _internal/        Python and libraries, shared
  bin/              ffmpeg, ffprobe, mpv, yt-dlp, Deno, models/ : one copy
```
- `core/paths.py:get_bin_dir` already looks for `bin/` beside the exe first.
- Now: Editor about 555 MB, Recorder 222 MB, Downloader would add about 390 MB = about 1.17 GB. Shared: about 550 MB (estimate), both without yt-dlp and Deno.
- One installer, for this user only (no administrator), Start Menu folder "vfast", choice of Desktop shortcuts. An installed old vfast is left alone.
- The Editor's own zip can still be built for people who want only the Editor.
- Price: all apps closed for an update; shared libraries must be tested in all three.
- Later, optional: a *shared* ffmpeg build (ffmpeg.exe + ffprobe.exe on the same DLLs) saves about 190 MB more; render and recording must be tested again.
- Not chosen: tools in a common AppData folder (one app's update or uninstall can break the others); hard links (help only on this PC, gone after each build).

## Order
1. Downloader, with `bin/` beside the exe from the start.
2. Suite: one build for the three exes, installer.
3. Close the gaps of vfast.exe (Editor phases D1 and D2, "Audio only"), then retire it.

## Change log
- 2026-12-29 14:33: Extract Audio points to [[vfast-editor-audio]].
- 2026-12-29 10:01: Table follows the new phase D.
- 2026-12-29 09:41: Created (plan only).
