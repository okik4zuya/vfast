---
name: vfast-downloader
description: vfast Downloader (all 4 phases built 2026-12-29, uncommitted), a small standalone app like the Screen Recorder - one queue for one or many videos, yt-dlp.exe + Deno as updatable tools; layout, modules, phases, yt-dlp facts of 2026.12.12 measured on this PC
metadata:
  type: project
  tier: T1
  created: 2026-12-29 09:41
  updated: 2026-12-29 12:15
---

# vfast Downloader

Status: **decisions confirmed by the user 2026-12-29, phases 1 (engine, queue, updating) and 2 (window) tried by the user (2026-12-29, all OK); phase 3 tried by the user too (all OK); phase 4 (exe, icon, shortcut) built and tested by Claude, not yet by the user; all uncommitted. Next: the suite.** Build: `build-downloader.bat`; from source: `venv-gui/Scripts/python gui/downloader.py`. Same idea as the recorder ([[recorder-launcher]]): one job, own exe, own shortcut, opens fast.
Ships in the suite ([[vfast-suite]]). Takes over from the Download panel of the deprecated `vfast.exe`; that panel stays as it is and does not get the new engine.

## Decisions
User: one or many videos in the same app; modern layout; `vfast.exe` is deprecated (2026-12-29).
Proposed by Claude, confirmed by the user 2026-12-29 (with D8-D12):
- D1. YouTube is tested and supported; other sites may be tried, no promise.
- D2. Downloads start with the Download button, not on paste.
- D3. One queue for 1 or 20 links. Quality on top is for all, can be changed per row. A failed row does not stop the others; short reason + Retry.
- D4. One quality choice, no Format dropdown (H.264 on YouTube generally ends at 1080p, so "4K + H.264" cannot be met): `1080p, easy to edit` (H.264, default), `720p` (H.264), `Best, up to 4K` (VP9/AV1, heavier to edit). Stereo.
- D5. customtkinter, not ttk; startup time is measured in phase 1.
- D6. yt-dlp is a separate program (official `yt-dlp.exe`, has yt-dlp-ejs inside), not a bundled Python package: updated with a button, no rebuild.
- D7. The app never changes `bin/`. An updated yt-dlp goes to `%LOCALAPPDATA%/vfast/tools` and is used when it is newer than the one in `bin/`.
- D8. Binary, not the Python library. `yt-dlp.exe` (onefile) or the folder build `yt-dlp_win.zip` (no self-update: the app downloads it and checks the checksum): measured at the start of phase 1, folder build if the difference is felt.
- D9. Updates: `nightly` channel; look at most once a day, show "Update available", never install silently; a row that failed because yt-dlp is old gets "Update and retry".
- D10. History never skips silently: the row says "Already downloaded" with a "Download again" button.
- D11. JS runtime: Deno by default; QuickJS-NG (1.9 MB against 96.5 MB) replaces it only if it passes on several videos and is only a few seconds slower. No Node, no Bun (deprecated in yt-dlp, supported only up to 1.3.14). Runtime missing or broken: still try, with a warning.
- D12. Two downloads at a time.
- D13 (user, 2026-12-29). The choice on top is a ceiling for all ("Up to 1080p"). The choice in a row lists what that video really has, **each with its size** (picture + sound) and "easy to edit" where it is H.264; below 480p hidden unless it is the highest. The button in the row shows what will be fetched. The app picks the exact formats from the JSON it has read and asks yt-dlp for those, so size and label are what comes. A playlist's videos are read just before their download; until then their row shows the choice on top.

## Layout
```
+ vfast Downloader ------------------------------ Settings  About +
| [ Paste one or more links...                      ] [ + Paste ] |
| [ Video | Audio ]  Quality [1080p, easy to edit v]              |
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

## Phase 1: what was built and measured (2026-12-29)
Code: `gui/core/dl_tools.py`, `dl_engine.py`, `dl_queue.py`, `gui/tests/test_downloader.py` (no network). No existing file changed.
- **Folder build chosen** (D8): start 1.1-1.4 s once warm, onefile 3.8-4.6 s. Expected at `bin/yt-dlp/yt-dlp.exe` + `_internal`, Deno at `bin/deno.exe`; both there since phase 2, stable 2026.12.12 and 2.9.10, ignored by git. Updates go to `tools/yt-dlp-<version>/`, each its own folder.
- **QuickJS-NG 0.19.0 is out** (D11): not finished after 40 s and 100 s on two videos (little RAM was free); Deno 11 and 19 s for the same two. Deno's peak: about 300 MB, for a moment.
- **Stop** needs a Windows job object (yt-dlp is started suspended, put in the job, resumed): 0.1 s, no process left. Ending only yt-dlp did leave the JS runtime running. A new start goes on from the `.part` file.
- Playlist: 300 of 1781 entries in 7 s. Reading one video took 11-26 s with under 1 GB RAM free, so the window must show "reading" per row.
- The JSON of the first read is used for the download (`--load-info-json`, up to 1 hour old), so the site is asked once per video.
- Formats on a 4K60 video: 1080 = 299+140 (H.264), 720 = 298+140, best = 401+140 (AV1 2160p, 712 MB for 10.5 min), audio = 140; all stereo.
- Update tried for real: nightly 2026.12.22.232701 found through GitHub's "latest" link, checksum, start test, 30 s; it reads YouTube.
- Through the queue to the end, two at once: a 1080x1920 Short (joined, H.264 + stereo AAC) and an audio-only m4a, both right by ffprobe.
- Not tried: a long 1080p or 4K file to the end, other sites, two large downloads at once, the frozen exe.

## Phase 2: the window (2026-12-29)
`gui/downloader.py` (customtkinter, look and helpers from `editor/theme.py`), `gui/tests/test_downloader_window.py` (faked site; run it with `tests/hidden_desktop.py`).
- Links by Ctrl+V anywhere, Paste, or typing + Enter. Folder and quality are kept as `downloader_dir`, `downloader_quality` in settings.json.
- Quality per row is a light button with a menu: a CTk dropdown in every row was too slow (60 rows 18 s). Lists are shown in pages of 20 (2.9 s) and the page follows the downloads.
- The queue has one worker more than downloads: with only two, a new link was not read until a download had ended.
- Removing an unfinished row deletes only the `.part` files it wrote itself.
- A playlist has only "Add all"; the tick list is phase 3. Settings (update button) also phase 3; no "Settings" in the window yet.
- Measured: window up in 1.7-1.8 s from source, 3.1 s the first time. Two real videos fetched through the real window.
- Not tried: the start time of a frozen exe, a real playlist through the window.

## Phase 3 (2026-12-29)
- **Quality and size per video (D13):** `dl_engine.choices_in` / `Info.offered` / `Info.choose`. On two videos our picks had the same formats and, for pictures, the same size to the byte as yt-dlp's. A video's tier goes by both sides (1920x804 = 1080p, a Short 1080x1920 = 1080p). The foot shows what is still to fetch. The sort string alone picked 616 (VP9) for "best" on a Short, so the ids go first in `-f`.
- **Playlist:** "Choose…" (one ttk table; 1781 real entries: read in 18 s, shown in 3 s), "Add all", and "Whole playlist" on a video link with `list=` (not for `RD` mixes).
- **History and queue:** `gui/core/dl_store.py`, files `downloader-history.json`, `downloader-queue.json`, `downloader.lock` beside settings.json. Own history, not `--download-archive`. "Download again" keeps an older file (name gets " (2)"). After a restart the unfinished rows are back, nothing starts by itself; finished rows are not kept. A second window does not touch the saved queue.
- **Update:** looks once a day (`downloader_checked`), yellow bar with Update; About has "Check for update"; "Update and retry" on rows that failed because of an old yt-dlp. bin/ has stable 2026.12.12, so the first start offers the nightly.
- Tests: 28 (`test_downloader`), 17 (`test_downloader_window`).
- Not tried: the Update button with the real download in the window (the install itself was, in phase 1), the quality menu by eye (a native menu cannot be pictured on the hidden desktop), other sites.

## Phase 4: exe (2026-12-29)
- **Play:** `core/play.py:play(path, start, window=False)`; `window=True` adds `--force-window=yes`, only the Downloader uses it, the Editor's command is as before (tested). No mpv.exe: player of Windows. A playing mpv stays when the app is closed.
- **Icon:** `assets/icon/make_downloader_icon.py` (green badge, white arrow; place, size and ICO writer of the recorder's) -> `downloader-icon.ico`.
- **Build:** `gui/DOWNLOADER_VERSION`, `gui/downloader.spec`, `build-downloader.bat` (`noshortcut`, `shortcut`; from Claude's shell with its full path). `dist/vfast-downloader/` = 664 MB, nearly all of it `bin/`. Shortcut "vfast Downloader" on the Desktop.
- **Exe tested** in a folder with spaces, saving to a folder with spaces: window up in 1.1-2.0 s through the shortcut; Me at the zoo as mp4 and m4a; Big Buck Bunny 1080p60 (279 MB) stopped at 4 % (no process left 1 s later), Continue, to the end, H.264 + stereo AAC by ffprobe; Play for both kinds; update to nightly 2026.12.22.232701 during a download; the queue back after a restart.
- **Found and fixed:** a sound file said "240p"; "to fetch" of a running download followed a change of the choice on top.
- **Seen, not changed:** the text of the empty list sits right under the choices, not in the middle.
- Tests: 28 (`test_downloader`), 21 (`test_downloader_window`).
- **Driving the exe on the hidden desktop:** posted mouse clicks do not reach Tk there (it asks for the real cursor). What worked: in a *copy* of the build, a small loop added to `_internal/_tk_data/tk.tcl` that runs Tcl from a file (`event generate` on `winfo containing x y`); pictures by PrintWindow.
- Not tried: 4K to the end, two large downloads at once, other sites, another PC, the quality menu by eye, Play without mpv.exe in the exe (only as a test).

## Phases
1. Engine. First try out: Stop also ends the child processes (`yt-dlp.exe` is a onefile exe: ending only the parent may leave the child and ffmpeg running),
   a large playlist listed fast (`--flat-playlist`), update from inside the app, Deno on 8 GB RAM. Then queue, progress, tests.
2. Window: the layout above for one and many videos.
3. Playlist, audio only, history, going on after a restart, update button.
4. (done) a. **Play opens in mpv** (user, 2026-12-29) instead of the Windows default player: `core/play.py`, with a window for sound-only files too; without mpv.exe the default player.
   b. Icon: app icon + a download arrow, made like the recorder's (`make_recorder_icon.py`); window, exe and shortcut.
   c. `gui/DOWNLOADER_VERSION` (0.1.0), `gui/downloader.spec` (onedir), `build-downloader.bat`; `bin/` beside the exe: ffmpeg, ffprobe, mpv, yt-dlp, Deno (measured: 664 MB in all).
   d. Test the built exe: start time, a real download, Stop, Play, update, a path with spaces.
   e. Desktop shortcut "vfast Downloader". A zip is not planned (proposed: wait for the suite).
   Then the suite.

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
- 2026-12-29 12:15: Phase 4 built, exe tested, shortcut made; two display faults fixed.
- 2026-12-29 11:45: Phase 3 tried by the user, all OK; phase 4 written out, Play in mpv.
- 2026-12-29 11:39: Phase 3 built and tested.
- 2026-12-29 11:31: D13 added (quality and size per video); phase 3 started.
- 2026-12-29 11:28: User tried the app, all OK.
- 2026-12-29 11:12: Phase 2 (window) built and tested; yt-dlp and Deno put in bin/.
- 2026-12-29 10:50: Phase 1 built and tested; folder build chosen, QuickJS dropped.
- 2026-12-29 10:41: D1-D7 confirmed, D4 changed, D8-D12 added; phase 1 started.
- 2026-12-29 09:41: Created (plan only).
