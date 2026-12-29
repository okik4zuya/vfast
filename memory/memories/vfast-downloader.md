---
name: vfast-downloader
description: Plan (not built) for vfast Downloader, a small standalone app like the Screen Recorder - one queue for one or many videos, yt-dlp.exe + Deno as updatable tools; layout, modules, phases, yt-dlp facts of 2026.12.12 measured on this PC
metadata:
  type: project
  tier: T1
  created: 2026-12-29 09:41
  updated: 2026-12-29 09:41
---

# vfast Downloader

Status: **plan only, no code.** Same idea as the recorder ([[recorder-launcher]]): one job, own exe, own shortcut, opens fast.
Ships in the suite ([[vfast-suite]]). Takes over from the Download panel of the deprecated `vfast.exe`; that panel stays as it is and does not get the new engine.

## Decisions
User: one or many videos in the same app; modern layout; `vfast.exe` is deprecated (2026-12-29).
Proposed by Claude, no objection yet, not explicitly confirmed:
- D1. YouTube is tested and supported; other sites may be tried, no promise.
- D2. Downloads start with the Download button, not on paste.
- D3. One queue for 1 or 20 links. Quality on top is for all, can be changed per row. A failed row does not stop the others; short reason + Retry.
- D4. Default H.264, up to 1080p, stereo, mp4 (light to edit). 4K can be chosen.
- D5. customtkinter, not ttk; startup time is measured in phase 1.
- D6. yt-dlp is a separate program (official `yt-dlp.exe`, has yt-dlp-ejs inside), not a bundled Python package: updated with a button, no rebuild.
- D7. The app never changes `bin/`. An updated yt-dlp goes to `%LOCALAPPDATA%/vfast/tools` and is used when it is newer than the one in `bin/`.

## Layout
```
+ vfast Downloader ------------------------------ Settings  About +
| [ Paste one or more links...                      ] [ + Paste ] |
| [ Video | Audio ]  Quality [1080p v]  Format [H.264 v]          |
| Save to  D:/Videos                                    Browse    |
|-----------------------------------------------------------------|
| thumb  Title                                              x     |
|        Channel . 12:40 . 1080p . 182 MB                         |
|        ##########-----  68%   4.2 MB/s   0:21                   |
| thumb  Title                                   [720p v]   x     |
|        Channel . 5:03 . Waiting                                 |
| thumb  Title                                                    |
|        Done    Play   Show in folder   Edit in vfast Editor     |
|-----------------------------------------------------------------|
| 1 of 3 done          Details ^              [Stop] [Download]   |
+-----------------------------------------------------------------+
```
"Edit in vfast Editor" only when `vfast-editor.exe` is beside this exe.

## Modules
- `gui/downloader.py` - window only.
- `core/dl_queue.py` - rows, states, at most 2 at a time, saved so it can go on after a restart.
- `core/dl_engine.py` - runs yt-dlp, reads progress, stops it, turns errors into short reasons.
- `core/dl_tools.py` - finds and updates yt-dlp and Deno.
- `gui/downloader.spec` (onedir), `build-downloader.bat`; `bin/` beside the exe through `core/paths.py:get_bin_dir`.
- Needs in `bin/`: ffmpeg, **ffprobe** (yt-dlp `-x` requires it), yt-dlp, Deno.

## Version 1
Queue; Video / Audio; quality; playlist (tick list; a video link inside a playlist asks: this one or all); history of downloads
(`--download-archive`); retries and pauses between videos; live / upcoming videos are marked and skipped; name = title cut to a safe length + `[id]`.

## Version 2 (behind "More options")
Part of a video (`--download-sections`; exact cuts need `--force-keyframes-at-cuts`, slow), subtitles as SRT, one file per chapter,
SponsorBlock, metadata + thumbnail in the file. Not planned: plugins (code is not checked by yt-dlp), proxy. Cookies / login put off: account can be banned.

## Phases
1. Engine. First try out: Stop also ends the child processes (`yt-dlp.exe` is a onefile exe: ending only the parent may leave the child and ffmpeg running),
   a large playlist listed fast (`--flat-playlist`), update from inside the app, Deno on 8 GB RAM. Then queue, progress, tests.
2. Window: the layout above for one and many videos.
3. Playlist, audio only, history, going on after a restart, update button.
4. Icon, build, shortcut. Then the suite.

## yt-dlp facts (docs of 2026.12.12 read and tried 2026-12-29, one test video)
- YouTube needs a JS runtime + yt-dlp-ejs. Only Deno is on by default; Node 22+ with `--js-runtimes node`. pip: `yt-dlp[default]`, else no ejs. Python 3.11+.
- Without a runtime it is deprecated but still downloaded here (`visionos` client only, warning).
- With a runtime `ba[ext=m4a]` picked **5.1 audio** (format 258): filter `[audio_channels<=2]`.
- The old selector `bestvideo[ext=mp4]+...` picks **AV1 4K**; `-t mp4` picked H.264 1080p. Without `--ffmpeg-location` the same preset fell back to 360p.
- Do not parse normal output: `-J`, `--print`, `--progress-template`; final name = `--print after_move:filepath`.
- Guest limit about 300 videos an hour; `-t sleep` for many. PO Token not needed with the default clients.
- Docs recommend the `nightly` channel for normal users; `stable` is often behind the sites.
- State of this repo: `venv-gui` and `venv` have 2026.8.19 without ejs; `yt2s/venv` has 2025.1.26 and **fails** ("The page needs to be reloaded");
  `gui/requirements.txt` and `yt2s/requirements.txt` still pin 2025.01.26; `yt2s/core/download.py` calls `yt-dlp` from PATH without an ffmpeg location. Not fixed.

## Change log
- 2026-12-29 09:41: Created (plan only).
