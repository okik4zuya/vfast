---
name: vfast-editor-audio
description: Phases AU1 (engine) and AU2 (window) built, click-test open - audio projects in vfast Editor - open an MP3 / WAV / ..., split it on a tall waveform, save all or selected clips as audio files; also "Audio only" render of a video; decisions, code changes per file, traps measured, phases AU1 (engine) and AU2 (window), tests
metadata:
  type: project
  tier: T1
  created: 2026-12-29 14:33
  updated: 2026-12-29 23:38
---

# vfast Editor - audio projects and audio files as a result

Status: **AU1 and AU2 built and tested on 2026-12-29, uncommitted; the user's click-test is open.** Builds on [[vfast-editor-clips]] and
"a file per clip" of [[vfast-editor-merge-split-audio]]; closes the gap "Extract Audio" of [[vfast-suite]].

## Goal
Open `talk.mp3`, cut it on the timeline, get `talk_clips/talk_01.mp3`, `talk_02.mp3`, ... of all or of the selected clips. Same timeline and engine, no separate tool.

What the user does: open the file (dialog, or right-click in Explorer) -> find the place on the waveform (Space, click, `,` `.` = 10 ms) -> `S` at each border, `D` deletes what is not wanted, edges can
be dragged -> optional: Shift+click some clips -> Render: "Each clip as a file" and MP3 are chosen already, `All 8 | Selected: 3`, Start -> Open folder.

## Decided by the user (2026-12-29)
- AU-1. Same editor, same engine. The project is what was opened first: **video project** or **audio project**.
- AU-2. First format MP3 192k; also M4A, WAV, FLAC.
- AU-3. In an audio project, added audio files become clips of the main track. "Video…" and "Audio…" are replaced by one button **"Add audio…"**.
- AU-4. Files are numbered like the video ones (`_01`, `_02`), no names per clip.
- AU-5. An audio project with more than one clip starts on "Each clip as a file".
- AU-6. The waveform is the main thing: small area instead of the picture, tall clip track.
- AU-7. The track is called **Audio**, with a sound-wave icon. Overlay, Voice and Music are not shown there. A video project stays exactly as it is (Video, Overlay, Voice, Music).

Proposed by Claude, not objected to: cutting at silences by itself comes later (its threshold has to be tried on real recordings of the user).

## Small choices made while writing this plan (not discussed; tell the user, change freely)
- **What is an audio file is told by its extension** (`mp3 m4a aac wav flac ogg opus`), so a path alone is enough to know the names of its files. An `.mp4` without a picture is refused as today.
- An audio project takes audio files only. Several files opened together, mixed: the first video is the project; the audio files are named as not used, with a hint at "Audio…".
- No zen mode, Style, Draft, Script or cue keys in an audio project.
- The title tag, artist and cover of the source are not copied: every piece would have the title of the whole.
- "Audio only" of a video holds everything that is heard (original, voice, music, ducking, fade of the Style).
- The format is remembered per kind of project while the window is open, not in the spec: it is no part of the edit.

## Measured for this plan (2026-12-29, throw-away scripts, bundled ffmpeg and mpv)
| what | result | so |
|---|---|---|
| cut by `-ss` + `sound_filters` against a full decode: wav, 3 kinds of mp3, m4a, aac, flac, opus, ogg; 4 places each | 0.00 ms off in all 36 | `_original` stays as it is |
| mpv, EDL of 3 audio clips (vbr mp3, m4a, wav, opus), `--vo=null --ao=null` | ready in 0.08-0.19 s, seek within 0.02 ms, plays on | the preview needs no picture |
| `video-out-params` in that mpv | there, also without any picture | `ClipEmbed._put` does not wait in vain (with vo=null; not tried with a window) |
| **duration by ffprobe, really 120 s, half of it silence** | **mp3 without Xing header 196 s, `.aac` 1168 s**; vbr mp3, m4a 120.0, opus 120.007 | own duration for these two, see AU1 |
| mono -> stereo by `aformat` | each channel 3 dB lower (-21.1 -> -24.1), stays so after `-ac 1` | mono needs its own way, see AU1 |
| `libmp3lame -b:a 192k` | 22.05 and 24 kHz: becomes 160k by itself; 48 kHz fine; **96 kHz fails** | limit the rate for mp3 |
| muxers `mp3 ipod wav flac` into a `.part` name with `-f` | fine | |
| mp3 with a cover in an EDL | plays with `vid` auto and `no`; auto shows the cover | start with `--vid=no` |
| fingerprint with width and height 0 | survives `_source` | no change of the spec |

The cut test used material of nearly even loudness. **Repeat it for `.aac` and headerless mp3 with the half-silent file**: where the duration is guessed wrong, a seek may be too.

## AU1 as built (2026-12-29, uncommitted)
New: `core/formats.py`, `tests/test_audio_project.py` (10 tests), `tests/test_audio_render.py` (14). Changed: `core/` clip_render, clipspec, edit_render, editspec, media, sequence, sidecar;
`editor/` preview, edit_timeline, inspector/clip, inspector/project, model, workspace. Spec stays version 2.

**API:** `media.is_audio` / `SOUND_EXTS`; `sidecar.stem`; `Media.has_video`; `clip_render.probe_audio` (through `probe_media`), `probe_beside(path, main)`; `clipspec.fast_sound(spec, main)`;
`fmt="mp3"` for `ClipRender`, `EachRender`, `each_outputs`, `default_output`, `named_output`. `name_problem` needs no `fmt`: it takes off any known extension.

**Measured**
- Cuts, half-silent `.aac` and mp3 without Xing header: exact in ffmpeg and in mpv's EDL, 120 s and 1 h (6 places each; a 7th fell into silence and says nothing), although ffprobe says 2215 s and
  2618 s for the 3600 s. **So no FLAC copy is needed.** mpv needs `begin` of the file added (mp3 with LAME header: 25 ms); `sequence.edl` does that.
- Length from the packets, 1 h: `ffmpeg -c copy -f null` 0.8-1.0 s, ffprobe 1.9-2.4 s, decoding 11-14 s. The first is used. Every render reads it again.
- 1 h mp3 (25 MB): 20 clips of 3 min to mp3 in 53 s, one file in 42 s.
- 36 places in 12 files (all 7 kinds): at most 1 sample off. 10 clips as WAV = the source sample for sample but for the fades, stereo 44.1 and mono 48 kHz.
- MP4: 12 edits (voice, music, ducking, blur, speeds, draft, clips as files, Style with fade, ...) with old and new code: 23 files byte for byte the same, 111 ffmpeg commands and their graphs the same.

**Different from the plan**
- Duration of mp3 / aac by `ffmpeg -c copy`, not ffprobe. An mp3 whose header tells the encoder's delay keeps the header's length: it is exact, the packets have the padding too.
- Mono end: `pan=mono|c0=c0` in the graph, **not `-ac 1`**: that is right for WAV but +2.7 dB before mp3 (float samples).
- "Mono level within 0.1 dB" holds for wav, flac, m4a (tone). **LAME itself turns everything down by 0.26 dB**, also in a direct conversion; the test compares with that. Not corrected: it is LAME's guard against clipping.
- FLAC with `-sample_fmt s16`, else ffmpeg writes 24 bit for the same 16.
- A clip without any sound among "a file per clip": refused before the first file, with its name ("there is no sound in Clip 2: ..."). Sped-up muted clips of a video count as silent there.
- The output may not be a song of the Music track either (an mp3 result could have overwritten it).
- `_remove_part`: after Stop Windows held the `.part` a moment longer and it stayed behind; now tried for up to 1 s. For MP4 too.
- **The window still refuses audio** ("no video in this file"), by a check in `model.open_media` and `workspace.read_videos`; a video refuses audio files as clips (`probe_beside`, `model._know_files`).

**Traps**
- `sound_graph` with music alone comes out 2 ms short (limiter). Audio formats are cut to the exact sample after it; MP4 is left as it was.
- Without an original, input 0 of the graph must be something: a 1 s `anullsrc` that is never read.
- AAC decoders fill bands with random noise (PNS): two decodings differ though the place is right. Tests encode with `-aac_pns 0`.
- `test_editor_model` patches `editor.model.probe_media`: call that name there, not a wrapper.

**Tests:** one full run in three groups, 66 modules, 997 tests, 5 not OK:
| test | what it was |
|---|---|
| `test_editor_model.test_another_file_of_another_size` | caused by AU1, fixed, module OK |
| `test_editor_e2e` (one of its two tests, 15 s wait) | failed twice while about 800 MB of memory were free, then 3 of 3 OK; old code 3 of 3 OK. Taken as load, not proven |
| `test_editor_voice_window...test_record_with_the_key_and_look_elsewhere` | unsteady before AU1 too: old code 1 of 3 failed, new 3 of 3 OK alone |
| `test_playhead_mpv...test_follows_playback_then_slows_when_paused` | OK when repeated |
| `test_editor_zen_e2e.test_what_is_seen` | needs a real screen, as before |

**After that run only `editor/model.py` changed (`_know_files`). The second full run is put off until AU2 is done (user, 2026-12-29).**

**Not tested:** listened to by nobody; real recordings; other players; files over 4 GB; the EDL of `core.sequence` for an audio project in mpv (measured with own scripts only; it starts 2.5 ms early by the quarter frame).

## Handoff to AU2
- Start with the section "AU2 - window" below; the points under "AU1 as built" win over it.
- Take out the two checks "until the window knows audio projects (phase AU2)" and change `test_the_window_and_a_video_still_refuse_audio` with them: a video must go on refusing audio clips.
- Already done there: `fast_audio` choice hidden without a picture, `preview.speeds`, wave of sped-up clips, names on the About page, `SONGS` from `SOUND_EXTS`.
- `RenderJob.start` has no `fmt` yet. With an audio format "picture" jumps to 1.0 and `ClipResult.picture` is "".
- The Render page should say beforehand which clips have no sound: the engine refuses the whole job otherwise.
- Tell the user on the page or in the README: MP3 / M4A are encoded again, 16 bit, 5 ms fades, LAME -0.26 dB.
- **At the end run ALL tests** (put off from AU1), three workers on the hidden desktop, about 45 min; close Chrome first, memory was short. Compare an MP4 render with e5101cf again.
- The user wants to hear a cut of a real song; offered: three pieces of an mp3 of theirs through the engine.

## AU1 - engine (no window)
Rules: "Rules of the run" in [[vfast-editor]] (no commit, backup first, additive, tests in parallel groups). An edit of a video must give the same files as before.

**1. Kind and names - `core/sidecar.py`, `core/editspec.py`, `core/media.py`**
- `media.is_audio(path)` from one list of extensions; `workspace.SONGS`, the new dialogs and `register.bat` use the same seven.
- `sidecar.stem(path)`: a video -> path without extension (as now); audio -> **the full name**. `sidecar_path` and `editspec.work_dir` use it: `talk.mp3.edit.json`, `talk.mp3.edit/`.
  Why: `talk.mp4` and `talk.mp3` side by side is the normal case after an extraction, and both would write `talk.edit.json`: one edit would overwrite the other.
- The old panels share `sidecar_path`, but only ever pass videos: nothing changes for them.
- `inspector/project.py:105` builds these names by itself: let it ask `sidecar_path` / `work_dir`.
- Results keep the short name: `talk_edit.mp3`, `talk_clips/talk_01.mp3`. If video and audio of one name are both rendered to MP3 clips they share the folder: the page says that the files exist.

**2. Reading - `core/clip_render.py`, `core/sequence.py`**
- `Media.has_video: bool = True` (last field, default, so all callers stay).
- `probe_media(path)`: an audio path goes to `probe_audio`: first sound stream, `width = height = 0`, `fps = Fraction(100)`, `first = begin = 0` unless the file says otherwise, `has_video=False`; covers are ignored.
  100 per second = 10 ms grid: 441 samples at 44.1 kHz, 480 at 48 kHz, so borders are whole samples there.
- Duration of `.aac` and `.mp3`: from the packets (ffprobe, no decoding), not from the header. Measure how long this takes for a file of 1 h; it runs in the opening thread. When packets do not do it: decode once (`music_render.measure` does).
- If the repeated cut test fails for `.aac` / headerless mp3: make a FLAC copy in `<name>.edit/` once and use it for preview and render. Only then.
- `cs.missing_media`: `has_video` from the extension.
- `Sequence`, `clipspec`, `clipedit` need nothing else: the spec stays version 2, unchanged.

**3. Sped-up clips must be heard - `core/clipspec.py`**
- `fast_audio` is "mute" by default, so 2x in an audio project would be **silent**. One function `fast_sound(spec, main) -> "mute" | "keep"`: always "keep" without a picture.
  Used in the four places that read the key: `clip_render._original`, `preview.speeds`, `edit_timeline._draw_wave`, `inspector/clip.py` (there the choice "Sound of all sped-up clips" goes away).

**4. Writing audio - `core/clip_render.py`, `core/edit_render.py`**
- A small table in a new pure module `core/formats.py`: `mp4 mp3 m4a wav flac` -> extension, muxer, encoder arguments, highest rate.
  mp3 `libmp3lame 192k`, at most 48 kHz; m4a `aac 192k`, `-f ipod`; wav `pcm_s16le` with `-rf64 auto`; flac.
- `ClipRender(..., fmt="mp4")`, `EachRender(..., fmt="mp4")`. A parameter, no subclass: one file and a file per clip are two classes already, a subclass would be needed twice.
- `_make`: with an audio format no clip files, no `untouched`, progress of the picture straight to 1.0, returns None (so `_tidy` leaves the picture cache of a video alone).
- `_finish` is cut in two: **`_sound(..)`** (rate, voice, bed, `sound_graph`, inputs) and **writing** (mp4: as now, the same command line; audio: `-map [out]`, encoder, `-map_metadata -1`).
- No sound at all (`graph` is None): RenderError "there is no sound in this edit" before anything is written. An audio project with `fmt="mp4"`: RenderError.
- Mono: when all that is heard is mono files, no voice, no music: `pan=stereo|c0=c0|c1=c0` in place of the upmix and `-ac 1` at the end, so the level is exactly that of the source. mp4 keeps its way.
- Names: `default_output`, `named_output`, `_base`, `name_problem`, `each_outputs` get `fmt="mp4"`; `_base` takes off any of the known extensions.
- `_usable` protects the sources already (an output with the name of a file in the edit stops the render).

**Limits to tell the user:** MP3 / M4A results are encoded again; the engine works in 16 bit, so a 24-bit WAV comes out in 16; 5 ms fades at both ends of a clip (no click).

**Tests of AU1** (`test_audio_project`, `test_audio_render`, real ffmpeg, short material, under a minute each)
- Names: `x.mp3` and `x.mp4` in one folder keep two edits; video names as before.
- Each of the 7 kinds + mono, 22.05, 96 kHz, mp3 with cover, headerless mp3 and `.aac` half silent: duration within 30 ms, cuts within 1 ms.
- WAV: 10 clips one after another = the source sample for sample, except the 5 ms fades; the sum of their lengths is exact. Split alone in one file: identical samples.
- mp3 / m4a / flac: right codec, length within 50 ms, a tone per clip lands in the right file; mono level within 0.1 dB.
- Speed 2x and 0.5x: length right, heard, still 440 Hz. Mute, gain, order, only selected clips (their numbers are those of the timeline).
- Several files with other rates in one project. Stop leaves only whole files. A missing file is named.
- Video with voice, music and ducking as MP3 = the sound of its MP4 (same samples before encoding). A silent video: the error.
- **An MP4 render before and after the change: same command lines, identical picture and sound.** All old tests.

## AU2 as built (2026-12-29, uncommitted)
Points here win over the plan "AU2 - window" below.
- **Display:** `model.audio`, `model.thing` (word for sentences), `editor/sound_panel.py` (clock, Play), Audio track whose lane grows with the window (56-180 px), clip name above its waveform, fewer buttons
  and menu entries (no Settings either: only the ElevenLabs key is there), format row on the Render page, `RenderJob.start(fmt=)`. Screen approved by the user.
- **Wiring:** `workspace.read_files(paths, audio)`; the first video among mixed files is the project; zen is left before an audio project; format kept per kind of project while the window is open;
  `ClipEmbed.picture = False` starts mpv without video and does not wait for `video-out-params`; silence for a missing audio file; clips without sound are named before Start; `register.bat` has the 7 extensions (with the next zip).
- **Waiting is shown (the user: "seolah hang"):** it was no hang but 1-3 s of reading without a sign, then 9-22 s without a waveform (files of 40-60 min).
  `Layout.wait_for(what, text)`: text and moving bar above the buttons until called with ""; "add" also disables both add buttons. `Workspace._read(paths, look, use)` reads one file after the other, names it, and
  ends on any error. After adding: "x.mp3 added at 1:40.0.". Clips say "Waveform 47%" (`Waves.making`, first after 0.3 s). Opening shows the same bar, also on the start screen (`theme.Moving`).
- **Measured:** a freeze of 0.6-0.9 s (once 1.9 s) when a clip goes in is the clip page being built (about 90 CustomTkinter widgets), not the file. Not changed; every first click on a clip has it.
- **MP4 as before:** 13 files (10 edits, 3 clips) byte for byte those of e5101cf. Compared before the waiting signs, which did not touch `core/`.
- **Tests:** all 69 modules, 1023 tests, 3 workers, 23 min: only `test_editor_zen_e2e.test_what_is_seen` not OK (needs a real screen, as before). New: `test_editor_audio_window` (16), `test_editor_audio_e2e` (1),
  `test_editor_waiting_window` (8).
- **Not tested:** listened to by nobody; no real recording; exe and zip not built again.

## AU2 - window
First a real screen with sample data, shown to the user, then wired. Behaviour hangs on one property: `model.audio` (= `not source.has_video`).

**Opening** - `window.py`, `start_screen.py`, `workspace.py`
- Dialog "Videos and audio" (then Videos, Audio, All files); button "Open a video or audio"; `read_videos` becomes `read_files(paths, audio)` and names files of the other kind.
- From zen mode into an audio project: leave zen first (`_probed` passes it on today).
- `register.bat` / `unregister.bat`: the seven audio extensions too. This comes with the next zip.

**Timeline** - `model.py`, `edit_timeline.py`, `theme.py`
- `model.tracks`: `("clips",)` for audio, plus any other track that has rows (an edit changed from outside must not lose or hide anything; same rule as Music today).
- `_rows` asks for `index("overlay")`: must work without it. `NAMES` through a function: Audio instead of Video; icon of a few upright strokes.
- `LANE_H` per instance: 96, in a low window 56 (`Layout._sized` tells it). Everything already goes through `self.LANE_H`; look at label, wave, hit test and carried blocks at that height.
- Zoom goes to 0.5 s across the width, enough for the 10 ms grid.

**Instead of the picture** - `stage.py`, `clip_embed.py`, `preview.py`
- mpv runs unseen (`--vid=no --vo=null`, no OSC); above it a Tk area: file name, big clock `0:12.34 / 4:05.10`, **Play / Pause button** (mpv's own controls are gone, and Space alone is hard to find), clip under the playhead.
- The panel stands in the same grid row as the picture, so that row cannot get lower than the panel needs: the tall track takes the room, the area is centred in what is left.
- `preview.row`: a missing file is `silence_file`, not `black_file` (that has a picture and no sound). `_make_graph` returns "".
- Check: `on_playing`, `TimelinePlayer`, `CuePlayer` and `MusicPlayer` with an unseen player; focus on opening.

**Hidden or other words** - `layout.py`, `inspector/*`, `workspace.py`, `window.py`
- Buttons: Split, Delete | Add audio… | Fit. No Style, zen (F11, H, menu), Script, Overlay, Voice.
- Project: "Sound" (`44.1 kHz, stereo`) for "Video"; "Add audio at the end…"; hint without overlays. Clip page: without Style, `fast_audio` and the note on pictures per second.
- Keys that do nothing here say nothing; F1 lists only what works.
- Texts with "video" (`warnings_of`: "The video itself is gone", "last picture stands still"; toasts; closing while rendering): one word from the model, not two copies of the sentences.

**Render page** - `inspector/render.py`, `render_job.py`, `rendered.py`
- `ws.each = True` at the start of an audio project; with one clip the page shows one file by itself (`RenderPage.clips`).
- Format row: audio project `MP3 M4A WAV FLAC`; video project `MP4 MP3 M4A WAV FLAC`, MP4 first. Check that five fit in 268 px, else a menu.
- With an audio format: no Draft, no note on the Style, one progress bar "Sound"; `RenderJob.percent` counts the sound as the whole.
- `.mp4` is written out in `_name_text`, `_rename`, the label beside the field and the pattern of `_left_over`: all from the format.
- Notes in `rendered.json` go by file name, so each format has its own state.

**Tests of AU2**: `test_editor_audio_window` (tracks, buttons, texts, default of the Render page, 760x520 and 1366x768, x.mp3 beside x.mp4, mixed opening, coming from zen) and `test_editor_audio_e2e` (real mpv and ffmpeg:
open mp3, three splits, delete one, close, reopen, render all and selected, tones in the right files). All old tests; screens looked at.
Then the user's click-test, with a real recording: is 10 ms fine enough, is the track high enough, can the place be found quickly?

## Order
AU1, then AU2, each its own session with handoff written here. Independent of phase D2 in [[vfast-editor-music]]; both come before its phase E (zip, README, `EDITOR_VERSION`).

## Later, if wanted
Cut at silences by itself; names per clip; cutting MP3 without encoding again (only on borders of about 26 ms); Voice in audio projects; bitrate choice.

## Open
- The user's click-test with a real recording: is 10 ms fine enough, is the track high enough, is the place found quickly? Listen to a cut.

## Change log
- 2026-12-29 23:38: AU2 wired, waiting signs added, all tests run; "AU2 as built" replaces "AU2 so far".
- 2026-12-29 22:43: AU2 begun: screen with sample data built, "AU2 so far" added.
- 2026-12-29 15:41: AU2 put off by the user.
- 2026-12-29 15:40: AU1 built; "AU1 as built" and "Handoff to AU2" added; second full test run put off to AU2 by the user.
- 2026-12-29 14:33: Created from the discussion; three UX changes and the track name approved by the user.
