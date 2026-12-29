---
name: vfast-editor-clips
description: vfast Editor on a CapCut-like clip timeline (engine, window, arranging, finish, packaging built, phases 4-9 done) - one Video track of clips on final time, split / delete / trim / reorder / copy / speed per clip / other files, copy to start for highlights; spec v2, sequence map, mpv EDL preview, render per clip with cache; phases 4-9, phase 9 (zip) as built
metadata:
  type: project
  tier: T1
  created: 2026-12-23 14:47
  updated: 2026-12-29 06:03
---

# vfast Editor on clips - plan

Status: **phases 4 (trial), 5 (engine, a448b8c), 6 (window, 6a36ddc), 7 (arranging, 8b397ad), 8 (finish, 7ff9bf3) and 9 (packaging, 78e2b42) done.** Read "Phase 8 as built" and "Phase 9 as built". Replaces the Remove / Speed-up tracks and the source-time axis of [[vfast-editor]]. That file stays valid for
the window, style, settings, voice, files on disk, packaging and "Rules of the run". Where the two differ, this one wins.

## Why
The user wanted a timeline that shows the final result, inserted videos (intro, outro), and highlights from anywhere placed before the intro. All three
need the same thing: the edited video is a row of clips, not one source with holes in it.

## Decisions
Confirmed by the user in chat (2026-12-23), after an interactive mockup:
- C1. One Video track of clips, always on final time. No Raw / Final switch, no gaps: clips close up by themselves.
- C2. Split (S), Delete, drag an edge to trim or bring back, drag the body to reorder, speed per clip, insert another file.
- C3. Ctrl+C / Ctrl+V at the playhead, and "Copy to start" (after earlier highlights, playhead stays). A copy is independent.
- C4. A copied clip takes its overlays along (a Blur must not get lost), not its cues; a message says so. **Changed by the user 2026-12-29: Copy to start takes the cues along too, paste does not** (built 2026-12-29, below).
- C5. Highlights with Split first. Marking a range with I / O comes later.
- C6. No Start / End flag on the playhead (stays clean).

Proposed by Claude, not objected to, not explicitly confirmed:
- C7. A cue stays when its clip is deleted: dashed, with "Move to playhead". Overlays of a deleted clip go with it (undo brings them back).
- C8. Clips show name, length and a waveform; thumbnails later. A thin mark shows where material was cut out.
- C9. Shift+click selects several clips; Alt+Left / Right swaps with the neighbour; the timeline scrolls while dragging at its edge.
- C10. Bring forward / Send backward for overlays; the rows on the track follow that order.
- C11. The opened video is still the project (E3): it sets frame size and rate; other files are fitted into it with bars.
- C12. Out of scope: video over video, transitions, keyframes, audio track, waveform editing, snapping to beats.

## Spec v2 (`<base>.edit.json`)
As planned; what was built differs in the points listed in "Phase 5 as built" (head of `core/clipspec.py` = the exact form).
```
{"version": 2,
 "files":   [{"id": "m1", "path": "..", "source": {fingerprint}}],              m1 = the opened video
 "clips":   [{"id": "v1", "file": "m1", "in": 12.0, "out": 40.5, "speed": 1}],  list order = order on the track
 "overlay": [{"id": "o1", "type": "blur", ..look.., "parts": [{"clip": "v1", "from": 14.0, "to": 20.0}]}],   list order = stacking
 "voice":   {.., "cues": [{.., "clip": "v1", "at": 16.0}]},
 "fast_audio": "mute" | "keep", "original": "mute" | "keep"}
```
- Times inside a clip are times of its file. A cue has one anchor; its length is final time. `clip: null` + file + at = its clip was deleted.
- An overlay has **one part per clip it covers**. So a Blur follows the content through every cut and move, and text, colour and position are still
  edited once. Parts that touch on the timeline are drawn as one block. Dragging an end over the next clip adds a part there.
- Split: each half keeps every part it shows, uncut (changed in phase 5), a cue goes to the half that holds it. Trim only hides what lies outside, so pulling the edge back shows it again.
- Copy: new clip id, one new overlay per copied overlay (changed in phase 7), no cues.
- An edge may be pulled out over material another clip also uses (that is what a copy is); it snaps to the neighbour's edge.
- v1 is converted on opening (kept parts -> clips, speed-ups -> clips with speed, overlays and cues re-anchored); the old file is kept as `.edit.v1.json`.
- Other files: path relative to the video when possible; one that is gone keeps its clips, with a warning and "Choose the file again".

## Three clocks (`core/sequence.py`, pure, replaces `timemap.py`)
| clock | what | used by |
|---|---|---|
| file time | seconds in one file | clips, anchors, recordings of highlights |
| player time | clips one after another at 1x | mpv (EDL), live overlays |
| final time | with speeds, whole frames of the project rate | timeline, cues, render |

`Sequence(clips, fps)`: `at(final) -> (clip, file time)`, `final(clip, file time) -> seconds or None`, `to_player`, `from_player`, `length`, `borders`.
File time -> final is no longer a function of the file alone (a moment can be there twice): every caller must say which clip.

## Render: one small encode per clip
1. **Picture**: each clip with its overlays becomes its own file in `<base>.edit/clips/<sig>.mp4`, same encoder settings, project size and rate, exact number of
   frames. Then joined without encoding (concat, `-c copy`).
   - `sig` = file fingerprint, in, out, speed, overlay parts, quality, pipeline version; not the position. So reordering and an unchanged copy encode nothing,
     and changing one clip encodes only that one.
   - The one-clip, nothing-changed case still copies the source video.
2. **Sound**: original sound cut per clip to exact samples, cues at final time, original silent under the cues unless Keep, AAC once (as now).
- Files without sound get silence; other rates are resampled. Clips no longer used are deleted after a successful render.
- ~~Fallback: one ffmpeg graph with an input per clip.~~ Dropped in phase 4: same time, but 3.2 GB of memory for 54 clips. Joins are right.
- Clip files need exact timescales and the sound a 5 ms fade per clip end, see "Phase 4 results".

## Preview (was the largest risk; settled in phase 4)
- mpv plays the clips as one video through an EDL (`file,start,length` per clip). An edit reloads it at the same place through IPC.
- Speed: a new script `vfast_clips.lua` with a factor per clip on player time. `vfast_ranges.lua` stays as it is for the old panels.
- Overlays: one graph on player time; first the picture is fitted to the project size.
- Known mpv limits: prepared sound delays a speed change (about 0.15 s off per speed-up with `--audio-buffer=0.05`); never seek right after setting `aid`.
- The player needs the options of "Phase 4 results"; with mpv's defaults borders freeze up to 0.2 s and changes of sound format 0.4 s.
- Not needed: fallback A (small copies with many keyframes) and B (play the file and jump).

## Phases (each its own session; numbering goes on after phase 3)
**4. Preview trial - DONE, see "Phase 4 results"** (throw-away scripts, no editor code). Decides the preview and the way of joining. Material: a copy of the 52 min recording + a file of another
size and rate; 50+ clips in mixed order, some used twice, some at 3x.
   Measure: stutter and dropped frames at clip borders; position error after a seek (goal: at most 1 frame); time and flicker of a reload after an edit (goal: under
   0.3 s, never at another place); overlays at the right moment; speed change; sound at borders; memory. Join 50+ encoded clips: every frame number right, no gap in the
   sound, plays in mpv and Windows' own player. Result: go / fallback / back to the old plan, written here.
**5. Engine - DONE, see "Phase 5 as built"** (no window; the present editor keeps working beside it). `sequence.py`, spec v2 + conversion, split / delete / trim / move / copy / insert as pure
functions, warnings, render per clip with cache. Tests on real ffmpeg: drift with 100+ clips, a clip used twice, other size / rate / no sound, Blur on the right
content after split + move + copy, cue starts, reorder encodes nothing, one changed clip encodes one.
**6. Clip timeline - DONE, see "Phase 6 as built"** (the switch). Tracks Video / Overlay / Voice on final time; Split, Delete, trim, speed; Clip page in the panel (file, in - out, length, speed); preview;
overlays, cues, recording, playing a cue, undo, autosave, warnings and Render on the new engine. Everything phases 2 and 3 could do works again. Remove and
Speed-up buttons, Result view and the old engine files go. Largest phase.
**7. Arranging - DONE, see "Phase 7 as built".** Reorder by dragging and Alt+arrows, several clips, copy / paste, Copy to start, Video... (other files), waveform (computed once in the background, kept in
`<base>.edit/`), stacking order of overlays, scrolling while dragging. End-to-end: highlights + intro + recording, closed, reopened, rendered, measured.
**8. Finish - DONE, see "Phase 8 as built"** = old phase 4 in [[vfast-editor]]: Draft 480p, keyboard, 760x520 and 1366x768, error screens, long recording.
**9. Packaging - DONE, see "Phase 9 as built"** = old phase 5 there: zip.

Each phase: backup first, new and all old tests pass, screenshots looked at, this file + todo + status updated, prompt for the next phase. Before phase 5: phase 3 should
be click-tested and committed by the user, because phase 6 rebuilds the window it lives in.

## Phase 4 results (2026-12-23, throw-away scripts, no code changed)
**Decision: go. Preview = mpv EDL. Render = one encode per clip, joined with `-c copy`.** Fallbacks A and B are not needed and were not tested.
How it was measured: real `MpvEmbed` in a Tk window (1000x562, speed tests 576x324); every frame carried its number, read off the SCREEN about 60 times a second. i5-6300U,
8 GB, screen 1366x768. File A = 6 min of the recording encoded again (1366x768, 30 fps, keyframe every 250, starts at 0.023), file B = 1280x960, 25 fps, 48 kHz mono, with
`, ; '` and an accent in its name. 54 clips of 1 s in mixed order, 4 of B, 10 repeats.

**Player options that make it work** (all through `MpvEmbed.load(options=...)`):
`--vd-queue-enable=yes --vd-queue-max-secs=2 --vd-queue-max-samples=60 --vd-queue-max-bytes=200MiB --demuxer-readahead-secs=5 --gapless-audio=yes --audio-buffer=0.05`

| 1. borders (53) | longest freeze per border: median / p90 / max | over 100 ms | frames not seen of 1600 | mpv drops |
|---|---|---|---|---|
| mpv defaults, cuts off keyframes | 69-84 / 134-150 / 185-217 ms | 17-19 | 114-120 | 10-12 |
| mpv defaults, cuts on keyframes | 35 / 165 / 217 ms | 7 | 111 | 8 |
| options above (without audio-buffer), off keyframes | 35 / 50 / 56 ms | 0 | 2 | 0 |
| same, on keyframes | 36 / 50 / 54 ms | 0 | 3 | 0 |
(One frame lasts 33 or 40 ms; playing without any border also misses 3 of 300, so 2-3 is the limit of the method.) So the keyframe distance does not matter once the decoder
works ahead. The defaults also froze about 0.4 s wherever the sound format changed (A <-> B): `--gapless-audio=yes` ends that.
Real 52 min file, 36 clips from everywhere, audio-buffer 0.05: longest gap 67 ms, 0 drops.

2. **Seek:** 30 of 30 right (10 first frames, 8 last frames of a clip, 12 others); 210 ms median, 330 max. Aim at the START of the frame, never its middle (then 0 of 30: one too far).
3. **Reload after an edit** (`loadfile <edl> replace -1 {"start": ".."}`, the 52 min file also in the list):
   - paused, shown picture unchanged: it stays on screen, no flash (20 of 20); player ready again after 0.23-0.41 s.
   - paused, the shown clip deleted: next clip's first frame after 0.30-0.77 s, median about 0.4 (**goal of 0.3 missed**), nothing wrong in between.
   - playing: the picture holds 0.30-0.60 s, then goes on with the next frame (19 of 20; once one frame back). No black.
   - A black window once in about 130 paused reloads, and once a seek had not shown its frame after 0.6 s. Not explained, not seen again; the user was working on the PC, another
     window may have covered it.
4. **Speed:** the script works, but the change is heard and seen late while sound is on. Error against the final clock per speed-up: 0.35 s (default buffer), about 0.15 s with
   `--audio-buffer=0.05`, none with `aid=no` (within 0.08 s over 20 s). Leaving a fast clip is the bad side: the next clip starts at 3x for a moment. A lead time in the script did not
   cure it. With buffer 0.05 mpv reported 2 sound underruns in 20 s of extreme test (a speed change every 0.3-2 s); not listened to.
   **Overlays** (box, text, blur in one graph on player time, after the fit to the project size): 0 wrong in about 330-400 samples per run, 10 runs, also across borders.
5. **Render**, 54 clips = 96.0 s, 14 with overlays, 9 at 3x, 5 repeats, balanced settings:

| | per clip | one ffmpeg |
|---|---|---|
| picture | 41.4 s (49 encodes, about 0.85 s each) + join 1.4 s | 42.2 s |
| peak memory | **307 MB** | **3.2 GB** (54 inputs open) |
| frames | 2880 of 2880 | 2880 of 2880 |
   Every frame number right (B: the last frame at or before the moment, as 25 fps in 30 must be), overlays on the exact frames, all time stamps 512 / 15360 apart, dts rising, no
   decoder message, plays in mpv without a gap. The same clip file may be listed twice. Sound (5.2 s, 201 MB): 4,608,000 samples as computed; every clip within 3 samples, no drift.
   Hard cuts jump up to 7.7x the usual sample step = a click; a 5 ms fade at both ends of each clip removes it (0.1x).
6. **Memory of mpv:** 305-330 MB peak with the options, about 120 with the defaults.

**Traps found**
- **Quarter-frame rule:** give mpv and `ffmpeg -ss` the frame's time stamp MINUS a quarter frame (not for frame 0). With exact times rounding showed one frame past the end of a clip and
  swallowed the first of the next (6 of 10 runs after a trim); with the rule 0. File times include the start of the stream (0.023 s).
- A clip of a file **without sound** between others makes mpv run too fast (7.4 s instead of 10). Cure: a second list, `edl://<clips>;!new_stream;<same clips, silence.flac for the silent
  files>` and `--aid=2`: 10.3 of 10 s. In 30 clips it had 6 gaps of 83-200 ms, so use it only when such a file is there. An hour of silence is 0.6 MB of FLAC.
- `-movie_timescale 15360` (with `-video_track_timescale 15360`) on every clip file, else its length is rounded to 1 ms and the joined time stamps slip.
- Speed in the render: number the frames, then `settb=AVTB,setpts=max(0,N-0.25)/(rate*speed)/TB,fps=<project>:round=up`; `setpts=PTS/3` picks wrong frames by rounding.
- `--osd-level=3` of `MpvEmbed` prints a clock over the picture; `loadfile` keeps the filters and options.

**Not tested:** listening (crackle, clicks), Windows' own player, 100+ clips, other codecs (HEVC, VP9), variable frame rate, rotated files, 4K, `hwdec`, a full 52 min render, a project of another size.

## Phase 5 as built (2026-12-23, committed as a448b8c)
Four new files in `gui/core`, no existing file changed, nothing in the window uses them yet:
- `sequence.py` (pure): `Media` (facts of a file, `snap`, `frame_at`, `end`), `Clip`, `Sequence` (`at`, `final`, `span`, `to_player`, `from_player`, `player_seek`, `start_of`, `seconds`,
  `borders`, `length`), `edl(seq, silence) -> (text, audio track)`, `silence_needed(seq)`.
- `clipspec.py`: spec v2 (`EDIT`, `EditSession(schedule, cancel, media)`), `convert` / `read_edit` (v1 -> v2), `sequence_of(spec, media)`, `visible`, `clip_overlays`, `player_overlays`,
  `voice_out`, `cue_start`, `cue_place`, `names`, `warnings_of`, `after_speech`, `store_path` / `real_path`.
- `clipedit.py` (pure): `split`, `delete`, `trim`, `set_speed`, `move`, `copy` (t = None: Copy to start), `insert`, `relink`, `add_overlay`, `set_overlay_span`, `add_cue`, `place_cue`.
  Each takes `(spec, seq, ..)` and returns a `Change` with a new spec, the ids to select and counts for the message.
- `clip_render.py`: `probe_media`, `load_media(video, spec)`, `ClipRender` (same use as `edit_render.Render`; result has `encoded` / `reused`), `silence_file`.

**Different from the plan (the code is right)**
- A cue's anchor is `"on": clip id, "at"`, not `"clip"`: a cue already has a `clip` (its ElevenLabs audio). Without a clip: `on: null` + `file` + `at` + `lost` (final second where it was).
- `"clips": null` = untouched, the whole video. An empty list = everything deleted.
- `m1` has no path and no fingerprint of its own: it is the video beside the file, stamped in `source` by `SpecSession` as before. So a renamed or moved pair still opens.
- `"lead": true` on copies made by Copy to start, so the next one goes after them.
- Paths are relative only for files in the video's folder or below; others are stored in full.
- **Split does not divide an overlay part**; both halves keep its full reach and their edges hide the rest. With divided parts, pulling an edge out after a split showed material without its Blur.
- A cue on a trimmed-away moment, or without a clip, is not heard, and a warning says so (v1 played it at the cut; conversion keeps that by moving the cue to the cut).
- Frames are picked by time stamp, not by number (phase 4): ffmpeg starts at a key frame at least 0.5 s earlier (`-noaccurate_seek`), then `setpts=(PTS - in - slack)/speed, fps=round=up`. Needed for
  variable frame rates and missing frames. The slack is 0.2033 frame, not a quarter: a quarter falls exactly on a frame at 1.25x. Players still start a quarter frame early.
- A clip is `ceil(.. - slack)` frames, so a remainder shorter than a fifth of a frame is dropped. With odd factors (1.6x) a converted edit can be one frame shorter per fast clip than in v1.
- One last ffmpeg run joins, mixes and encodes the sound; the original sound goes in through a pipe (no 550 MB temporary file). Clips that follow on (a split alone) are read as one piece: no fades there.
- Joining through the concat demuxer rounds times to 1 us; a `setts` filter puts them back on the frames.
- Clip files must have identical headers. Colour tags of the project are written into all of them, `stitchable=1`; the render checks it and stops with an error instead of making a broken file.

**Measured** (`test_clip_render`, real ffmpeg)
- 133 clips from 7 kinds of file (30 fps starting at 0.023; 640x480 25 fps 48 kHz; 60 fps without sound; rotated; variable rate with a 3 s hole; HEVC 10 bit open GOP; 29.97), speeds 1 / 1.25 / 2 / 3,
  10 used twice: every frame right to the end, all time stamps 512 / 15360 apart, 123 encodes.
- 40 clips each in a 29.97 fps 321x181 project and a 60 fps one: every frame right, exact time stamps.
- Sound: 120 clips within 3 samples, no drift; a split alone gives the identical samples. 2x and 8x with Keep: exact length, still 440 Hz.
- Cue starts within 5 ms in the voice track, 30 ms in the AAC file; original silent only under them, also after split + move.
- Other order, copy, narration: 0 encodes, files untouched. One trimmed or sped-up clip: 1. Damaged clip file: made again. Stop: finished clips are used by the next render.
- Blur after split + move + copy + 3x + pulled-out edge: on exactly the frames that show the blurred content. Converted v1 edit: same frames as the old engine.
- mpv plays the EDL of 24 clips (a file without sound, one starting at 5 s, name with `, ; '`) into a file: every frame right.
- Copy of the 52 min recording: 30 clips = 49.4 s of film: 37 s, 297 MB peak; other order 5 s; the sound of all 52 min is read in 8 s.
Tests: `test_clipedit` 25 and `test_clip_render` 14 are new; with the 561 older ones 600, three parallel groups, 11 min: 597 OK. The other three (`test_add_at_playhead_and_keys`, `test_record_with_the_key_and_look_elsewhere`, `test_editor_voice_e2e`: focus and timing under load) passed alone.

**Known gaps:** not listened to; not played in Windows' own player; no full 52 min render (phase 8); HDR is not converted to SDR (dull colours); VP9, 4K and non-square pixels are not tested; a `.ts`
clip does not show up in mpv's EDL (vfast does not offer `.ts`); an mkv whose times start late has a too long duration (the last picture stands still); in a file with variable frame rate the preview may
show the first frame of a clip early.
A change inside one long uncut clip encodes all of it again (as v1): splitting long clips into cached pieces is an idea for phase 8.

## Phase 6 as built (2026-12-23, committed as 6a36ddc)
The window runs on the clip engine. Layout as before, without a left panel (user's choice): header, picture, page on the right, timeline below. Buttons `Split  Delete   Add  Overlay  Voice .. Fit`;
tracks Video / Overlay / Voice on final time.

**New files**
- `editor/clip_embed.py` `ClipEmbed(MpvEmbed)`: starts an empty mpv, then every row of clips goes in through IPC (`show_clips(edl, aid, graph, start, state)`), one worker, newest wish wins. `loading` = do not
  believe positions; a seek meanwhile is made when the row is there. Tries once more when no picture comes (the black window of phase 4).
- `editor/preview.py` (no Tk): `row` (EDL + audio track; a missing file is black and silent), `fit` (rotation, other sizes), `speeds` (for the Lua script).
- `assets/mpv/vfast_clips.lua`: speed and mute per clip on player time, clock of the finished video top left, "3x, no sound" top right.
- `editor/inspector/clip.py`: In / Out (file time, buttons take the playhead), Length, Speed 1-8, sound of sped-up clips, Split here, Delete clip. The page is reused from clip to clip.
- `sequence.joined`: neighbours that follow on are one piece, speed ignored. So **Split and speed load nothing**; only trim / delete / undo of them do.

**Behaviour**
- Split selects the part BEFORE the playhead, so S, S, Delete takes out what lies between. Delete says what went with it ("1 overlay went with the clip, 1 cue lost its place. Ctrl+Z brings it back.").
- After an edit the playhead stays on its picture; when that is gone, on the cut. After a trim: the new edge (Out: the last frame).
- Trimming with the mouse: snaps to the playhead and to in / out of other clips of the same file; the others close up on release. At a border the edge on the mouse's side is meant, the selected clip's edge wins.

**Different from the plan (the code is right)**
- `timemap.py` stays: the conversion counts its frames with it and the tests use it as the independent reference for v1 edits. From `editspec.py` went the session, warnings and output side; from
  `edit_render.py` step 1 and the old sound step. `inspector/blocks.py` is gone. Old `picture-*.mp4` / `draft-*.mp4` are deleted after the next successful render.
- `mpv_embed.py` got one additive hook, `script_path()`; the old panels run `vfast_ranges.lua` as before.
- The time in mpv's own bar counts clips at 1x, so after a sped-up clip it is ahead of the clock above. mpv has no option for it; the bar stays for play and volume.
- **The user starts the editor with `python` = Python 3.11.9** (`C:\Program Files\Python311`), `venv-gui` is 3.13: no syntax newer than 3.11 (a backslash inside an f-string expression stopped it once).
  Before handoff compile every file and run `test_editor_e2e` with 3.11 too.
- `vfast.spec` is not touched: `vfast_clips.lua` must go into the package of phase 9.

**Measured**
- `test_editor_e2e` (real window, mpv, ffmpeg): split, delete, 3x, trim by mouse, Text / Blur / Image, close, reopen, render: all 870 frames right, overlays on the exact frames, 29.0 s. The number in the
  player's picture is the expected frame at every place looked at. In the 3x clip: speed 3 and mute, final time runs like the clock (within 20 %), both restored after it.
- A v1 edit opens with 4 clips, overlays and cue at the right moments, `.edit.v1.json` = the old file byte for byte in content.
- Voice: recorded cues computed / measured 12.050 / 12.050 and 18.383 / 18.383 s; generated ones 25 ms late (AAC / mp3); picture ahead of the voice at most 0.14 s, most in the 3x clip.
- 3 min of the real recording (copy): open 1.7 s; delete: window 0.13 s, picture there after 0.33 s; 17 s played over two borders and a 3x clip: 0 frames dropped, longest standstill 0.12 s (sampled every 0.1 s).
- Split with the page rebuilt took about 0.5 s; with the page reused only the first one does.
- Tests: 612. Full run in three parallel groups (11 min): 609 of 611 OK; one failed on timing under load, one still called `open` the old way (fixed). After the last two fixes all 99 editor tests ran again: OK.
- Every screen looked at, default size, 760x520, and 1366 wide.

**Known gaps:** the real microphone and ElevenLabs key not tried on the new window; not listened to; full 52 min recording not opened in the window; missing file and other sizes tested with a fake player only (inserting is phase 7);
mpv's bar time (above).

## Phase 7 as built (2026-12-23, committed as 8b397ad)
**Behaviour**
- **Order:** drag the body of a clip (a small picture follows the mouse, a white mark shows where it goes; nothing moves until release; Esc cancels) or Alt+Left / Right. Shift+click adds or takes away one
  clip, the playhead stays. With several clips the page shows "N clips", their length, Copy to start, Delete clips. A plain click on one of them selects only that one.
- **The timeline scrolls** while a clip, overlay, cue, edge or the playhead is dragged at or beyond its end; faster the further out.
- **Ctrl+C / Ctrl+V:** pastes at the playhead; inside a clip that clip is split. Playhead goes behind the pasted clips. In a text field the keys mean the text. A message says what came along
  (overlays) and what did not (cues).
- **Copy to start** (clip page, also for several): after earlier highlights; selection and playhead stay on the original.
- **Add > Video...:** inserts the file at the playhead, playhead at its start. Other size, rate or rotation is fitted with bars; without sound = silent, with a message.
- **Waveform** in each clip, follows trimming. **Cut mark:** thin red line where material is missing between two neighbours of the same file.
- **Order row** (Send backward / Bring forward) on the overlay page; the rows of the Overlay track follow the stacking.

**Files** (new: `editor/waves.py`, `tests/test_editor_arrange.py`, `test_editor_arrange_window.py`, `test_editor_arrange_e2e.py`)
- `core/clipedit.py`: `take` -> `Clipping`, `paste`, `restack`; `copy` = paste of take. `Change` also has `left` (overlays that did not fit) and `files` (new file id -> id in the clipping).
- `editor/model.py`: `selected_clips` beside `selection`; `toggle_clip`, `move_clips`, `nudge`, `copy_clips`, `paste`, `copy_to_start`, `insert`, `restack`, `delete_clips`.
- `editor/geometry.py` `stack_rows`, `cuts`; `editor/edit_timeline.py` drag kind "clips", `_scroll_at`, `_draw_wave`; `widgets/timeline_view.py` one additive hook `_rows()`.
- `editor/waves.py`: ffmpeg at 8 kHz mono, below-normal priority, 100 values/s, one byte each, in `<base>.edit/waves/<sig>.wave`; one background thread. A quiet recording is stretched (at most 3x) or its wave cannot be seen.

**Different from the plan (the code is right)**
- **Rotation:** mpv turns the picture AFTER the filters, so its own rotation is now always off (`--video-rotate=no`) and `preview.fit` turns it. With files of different rotation the graph is split, one fitted copy
  per rotation, switched on by player time. Costs one more fit per rotation, only when mixed.
- Ctrl+C keeps a snapshot: the original may be changed or deleted before Ctrl+V. A file that left the edit is added again.
- An overlay with several copied parts becomes one new overlay, not one per part.
- On the last frame, paste and insert go BEHIND the video instead of splitting off one frame.
- Shift+click switches one clip on or off, it is not a range. Order buttons are hidden when no other overlay is on at the same time; a step passes the next one that is.
- Waves are written only once there is an edit: a video that was only opened leaves nothing on the disk. Sped-up clips that are muted show no wave.
- Not built (not in the plan): Ctrl+X. (One speed for several clips: keys 1-8, 2026-12-28.)

**Measured**
- `test_editor_arrange_e2e` (real window, mpv, ffmpeg): 2 highlights copied to start + intro (480x360, 25 fps, no sound) + a rotated file + a pasted clip + the recording; closed, reopened, rendered: 57 s,
  1710 of 1710 frames right, Blur on exactly its frames on the original and the copy, the right tone per clip, intro silent, sound after it at 9.011 s (computed 9.000). 5 s played over intro and
  recording: 0 frames dropped. Waves reused after reopening.
- Real recording: waveform of all 52 min in 7.1 s (312 KB). 3 min copy: 2.7-3.5 ms per mouse move while carrying a clip; after the drop window 0.02 s, picture 0.14-0.16 s. 500 clips: 22 ms per redraw.
- Tests: 642 (30 new), three parallel groups, about 12 min: all OK. All files compile with Python 3.11.9; `test_editor_arrange_e2e`, `test_editor_e2e` and `test_editor_arrange` also pass with it.
- Every screen looked at: default size, 760x520, 1366 wide (the Text page scrolls at 760x520).

**Known gaps:** not listened to; no real mouse; the 52 min recording not opened as a whole in the window; 3 or more rotations in one edit only tested with ffmpeg; at a moment between two frames of a slower
file (25 in 30 fps) the preview can show the next frame, at most one frame of that file off (the render is right); two windows on the same video overwrite each other's edit.

## Phase 8 as built (2026-12-24, uncommitted)
**Behaviour**
- **Draft 480p** beside Start on the Render page: `<base>_edit_draft.mp4`, own clip files (`draft-*`) and own voice file (`draft-voice-*`; it uses the full one when that fits, never replaces it).
  A failed draft is tried again as a draft. The AAC of a draft uses `-aac_coder fast`.
- **Older than the last edit:** a warning box on Render and on Done, "Render again" becomes the main button; Undo back to the rendered edit clears it. Also right after closing and reopening
  (`<base>.edit/rendered.json` keeps a hash of the edit per result). A result without a note is compared by file time with the edit file.
- **Keys:** no letter, arrow, Delete, Space, Alt+arrow or Ctrl+C / V edits the video while typing. Enter takes a value and ends typing (a refused value stays in the box), Esc ends typing first.
  Ctrl+O no longer puts a line break into the text. While a block is dragged every key except Esc is ignored.
- **Low windows** (under 620 px): less air, text boxes 44 px high, so Record, Start / Draft and the position fields are in reach at 760x520 without scrolling (Text page and a 3x clip still scroll).
  A time cut in half at the right end of the ruler is not drawn. Render shows one length when nothing was shortened.
- **Messages:** tools missing in bin/ (start screen with Look again, command line, while a video is open); disk full (header, render, take, ElevenLabs clip, overlays, waves clean up after themselves);
  microphone that cannot be opened, stops, or gives nothing new for 4 s (the take up to there is kept, the list is read again), chosen one not plugged in; a file that goes away while open
  (looked at every 2 s in a thread: clips black, warning on Project, no Start; all of it undone when the file is back), also the opened video itself.
- **Two windows:** a question before opening (default No) and a note on Project. Known through a named Windows mutex, so nothing is left behind after a crash.
- **Long clips are encoded in pieces of a minute** (`clip_render.pieces`, only for the clip files; edit, sound and timeline know nothing of it). Clips up to 90 s stay whole. Cuts stand at whole minutes of the
  file, on its own frames, so trimming the start keeps all other pieces. Small change, so built instead of only proposed.

**Files** (new: `editor/rendered.py`, `trouble.py`, `claim.py`, `watch.py`; tests `test_editor_finish.py`, `_window.py`, `_e2e.py`)
- `trouble.explain(error, folder)` is the one place that turns an error into words. Shared with the old vfast: only `core/settings.py` (writes `.tmp`, then replaces, so a full disk does not empty the settings).

**Different from the plan (the code is right)**
- "Done" stays when a render ends while editing (as `test_render_pages` wants), with the warning under it.
- The keyboard pass found two real faults: Ctrl+O in a text box (line break) and keys during a drag (Delete removed the clip under the mouse).
- ffmpeg does not say "unplugged", only "I/O error", so the message asks whether it is plugged in. A disk that is nearly full (under 20 MB) counts as full, because programs often do not say why they failed.
- Windows lets an inserted file be renamed while mpv has it open: the case is real and tested that way.
- `aac_mf` not used: see the numbers; it is also missing on Windows N.

**Measured** (52 min recording, copy, 1366x768, one text on it, through the window)
| step | before (one encode) | now |
|---|---|---|
| open / player ready / waveform | - | 0.5 s / 2.2 s / 8.5 s |
| draft, first | 660 s (picture 513, sound 147) | 317 s (262 + 54) |
| draft after another text | the same 660 s | 61 s (1 of 52 pieces) |
| draft after trimming the start | the same 660 s | 61 s (1 of 52 pieces) |
| full, first | 1127 s (1016 + 111) | 986 s (870 + 116) |
| full after another text | the same 1127 s | 134 s (18 + 116) |
| untouched video (picture copied) | 165 s | not measured again |
The first-render times "before" were taken while tests ran beside them; alone, pieces cost 2-4 % more time and 9-11 % more cache (5 min clip: 84.8 against 82-84 s full, 34.0 against 32.5 s draft).
- Memory: ffmpeg 113 MB (draft) / 318 MB (full), mpv 217 MB, window 60-113 MB; ffmpeg + mpv together at most 524 MB. Longest stall of the window while rendering 0.54 s. Jump anywhere 0.11-0.17 s.
- Result: 93,361 frames in both files, 3112.03 s; 13,800 frames over piece borders compared with the recording: worst 38.9 dB, none shifted.
- Sound, 15 min at 192k: `aac` 30.6 s (29x, SDR 33 dB), `aac -aac_coder fast` 13.9 s (65x, 41 dB), `aac_mf` 9.6 s (94x, 32 dB). SDR is not what an ear hears, so the full render keeps `aac`; after listening it could
  take `fast` too and save about 1 min per 52 min.
- Draft and full from the same edit (`test_editor_finish_e2e`): every frame and the Blur on its 90 frames in both, full files untouched by the draft, after reopening "shows this edit already".
- Tests: 676 (34 new), three parallel groups, 17 min: all OK. All files compile with Python 3.11.9; the four end-to-end files, `test_editor_finish` and `_window` also pass with it. Every page looked at in 760x520 and 1366 wide.

**Known gaps:** not listened to; no real mouse, no real microphone pulled out, no disk really full (all simulated). Screen grabs show the player black (mpv with `--d3d11-flip=no` cannot be grabbed here, also outside
the editor); what it shows was read from mpv itself. Sound is made anew in every render: now the largest part after a small change (54 s draft, 116 s full for 52 min).

## Phase 9 as built (packaging, 2026-12-24, uncommitted)
`build-editor.bat [nopip] [nozip]` -> `dist/vfast-editor/` and `dist/vfast-editor-0.1.0.zip` (208 MB, 526 MB extracted, `_internal` 37 MB; about 95 s). Contains the then uncommitted script page and outside changes.
- `gui/editor.spec` (onedir), `gui/editor-zip/` = the files beside the exe: README.txt, `register.bat` (Desktop shortcut + right-click entry, one script: user) and `unregister.bat` (both away again) (CRLF; "quiet" = no pause).
- `core/paths.py` `get_bin_dir()` frozen: beside the exe when ffmpeg, ffprobe or mpv is there, else `_MEIPASS/bin`, else beside the exe. A strange `bin/` beside `vfast.exe` changes nothing.
- `trouble.tools_text`: no `bin/` at all in the frozen program = "extract the whole zip first".
Differences from the plan:
- `assets/` is only inside `_internal` (small, read from there anyway), not beside the exe; so `mpv_script_path()` is unchanged.
- **Started from inside the zip, Explorer takes out only the exe: PyInstaller's own "Failed to load Python DLL" comes before any code of ours.** Cannot be changed from Python; README.txt explains it. Our message shows only when `_internal` is there and `bin/` is not.
Tested from the extracted zip, in a folder named `Bu Zoë's editor & co (1)`, on a hidden desktop:
- the real exe by clicks and keys (window messages): start screen after 3 s, video on the command line (name with ' [ ] é , %), split, delete, close, reopen, draft and full: 241 of 241 frames, the right ones on both sides of the cut; no program left behind.
- the end-to-end tests inside a frozen test program that uses the zip's `_internal` and `bin/` (same spec, other entry): 10 of 10 OK (edit, version 1, voice with a pretended microphone + cleaning, draft / full, arranging, files, outside changes).
- without `_internal`, without `bin/`, without `mpv.exe`: the messages above.
- `test_editor_package` (6): paths, message, and what the scripts give to `reg.exe` (replaced, nothing written), folder with space ' & % ! ë; the shortcut for real, made and removed in a test folder.
- old tests: 774 from source in three parallel groups on the hidden desktop, 771 OK. `test_stop_leaves_nothing_half_done` and `test_built_after_generate_and_rebuilt_when_a_cue_moves` ran out of time under the load, alone 3 of 3 OK. Not run: `test_editor_zen_e2e` `test_what_is_seen` (takes pictures of the screen, cannot work on a hidden desktop).
Not tested: the right-click entry in Explorer itself (Claude does not write to the registry), another PC, SmartScreen, a real microphone, a real ElevenLabs call from the exe, Windows 11.
Trap: `cmd /c build-editor.bat` from Claude's shell is "not recognized" (current folder is not searched): give the full path.

## Jump behind a sped-up clip (2026-12-28, fixed)
Reported: after a sped-up clip the preview jumps 3-5 s. Cause: mpv prepares sound ahead at the fast speed and the picture follows the sound. When the picture cannot keep up at 8x, the sound runs away
from it: 10-15 s under the user's blur, 0.7-0.8 s without overlays. Back at 1x the sound went on from there and the picture was rushed after it. Muted sound does this too (mute does not stop the track).
Fix in `vfast_clips.lua`: where the speed goes down during playback, seek to the start of the next clip (to the shown picture when the speed of the playing clip is edited). Costs a halt of 0.2-0.7 s.
Not taken: `aid=no` in silent fast clips (no halt), it gets in the way of `cue_player.py`, which switches the same track. Tests: `test_clips_script.py`.
Left: with "keep" the sound of a fast clip can still run ahead of a slow picture until the clip ends.

## Small wishes (2026-12-28)
- D deletes like Delete. Speed buttons 2x 3x 4x 6x 8x (8x is the user's usual one); back to 1x: key 1, or type 1 in the field.
- Keys 1-8 (numpad too) give the selected clip, or all selected clips as one undo step, that speed (`Workspace.speed_clips`). Not while typing or dragging; nothing selected = a hint. 9 and 0 do nothing (SPEED_MAX 8).
- Render page: the file name can be typed ("One video" only; the draft gets `<name>_draft`). Empty = the usual name. Kept while the video is open, not in the spec. Videos used in the edit are refused,
  a file no render of this edit made gives a warning (`rendered.ours`). Trap: a page method called `_name` breaks tkinter.
- Tests of the day: every editor test file passed on the hidden desktop. Not run again after these wishes: `test_editor_voice`, `test_editor_voice_e2e`, `test_editor_zen_e2e` (its `test_what_is_seen` needs the visible desktop).
  With the user's programs open only 0.7-1.5 GB is free: at most two groups at a time, else "paging file is too small". `test_record_with_the_key_and_look_elsewhere` fails under load, alone it passes.
- After the speed keys: 216 tests passed (finish / window / arrange / files / zen windows, clipedit, model, clip_render, voice); no e2e file was run. The new exe was only started for 10 s on the hidden desktop, the keys were not tried in it.
- Build again only with the editor closed (PyInstaller replaces `dist/vfast-editor/`). `register.bat` is needed again only when the folder is another one.

## Plan: Copy to start takes the voice along (decided and built 2026-12-29)
**Decided by the user:** Copy to start also copies the cues of the clip. Why: the hook of a highlight is often the narration, and today the highlight has only the original sound.
Proposed by Claude in the same message, accepted with it:
- A copied cue is a new cue that uses the same sound file: nothing is recorded again, no ElevenLabs credits. Independent afterwards, like a copied overlay.
- Ctrl+C / Ctrl+V stays as it is (overlays yes, cues no), so narration is not doubled by accident.
- When the narration is longer than the highlight it goes on over the next clip; the editor warns (a cue's voice cannot be trimmed yet, [[vfast-editor-voice-edit]]).

What the code needs (read 2026-12-29, nothing tried):
- `clipedit.take` only counts the cues (`Clipping.cues`): it must keep the cue rows; `paste` adds them when `t is None`, with new ids and `on` = the copied clip (`twin`), `at` unchanged. Same rule as the count now:
  cues that are heard in the clip.
- A cue belongs to the clip in which it STARTS: a highlight cut out of the middle of a sentence gets no voice. Say so in the message.
- Files are named after cue and take (`take_file_name`); the copy keeps the old names in its takes. `Recording` already skips names that exist. Check that removing a take or a cue never deletes a file the
  other one uses, and that a new take in one leaves the other alone.
- The message "voice is not copied" (`workspace.py`) becomes "1 cue came along" for Copy to start. Undo takes back clip, overlays and cues in one step.
- Text appears twice on the Script page, and in what `cueplan` / `cuetool` hand to Claude: check that both stay right.
- Existing tests expect no cues in a copy (`test_clipedit`): keep them for paste, change them only for Copy to start.
Done when tests cover: one and several clips, a sped-up clip, a cue without a take, a second Copy to start, undo, reopening, and a real render in which the narration is heard at both places.

**As built (2026-12-29, uncommitted).** All of "Done when" is covered by `tests/test_editor_copy_voice.py` (13 tests) and one window test.
- `clipedit`: `Clipping.voice` keeps the cue rows beside the count `cues`; `paste` adds them only when `t is None`; `Change.voice` = ids of the new cues, `Change.cues` = those that did not come along
  (paste: all; Copy to start: only when there are more than `MAX_CUES`).
- Message: "Copied to the start. 1 overlay and 1 cue came along." plus "1 cue did not: it starts in an earlier clip" (`EditModel.speech_into`, only cues with sound) plus the first warning about a copied cue.
- New warning `cue_over` ("Cue 1 goes on for 2.0 s after its highlight, over the next clip."), only for cues on a copy made by Copy to start. `clipspec.highlight_end`: copies that follow one another in the video itself
  too count as one highlight. It has no button: a cue's voice cannot be trimmed yet. Where the next cue is hit, the older "is still speaking when" warning comes instead.
- The sound file is shared by name (`c1-t1.flac` in both). Nothing in the editor deletes such files; a new take in the copy is `c5-t2.flac`.
- `cueplan` / `cuetool` unchanged: both cues are listed, each by its own id; a plan read again stays on the original. **Claude sees the text twice**, so a revision must change both ids.
- Real render: two highlights (1x with 2 s, 3x with 1.5 s of voice) heard at both places within 30 ms, original silent under both, 0 pictures encoded for the copies.
- Old tests changed, only where they expected no cues: `test_clipedit.test_copy_to_start_goes_after_earlier_ones`, `test_editor_arrange.test_highlights`,
  `test_editor_arrange_e2e.test_highlights_intro_recording` (the message).
- Not tested: listening, real mouse.

## Handoff to phase 9 (packaging, done)
Phase 8 is committed (7ff9bf3). Zen mode and the timeline fix are committed too (69f3bc6). Rules: "Rules of the run"; plan: "Packaging", both in [[vfast-editor]].
- Onedir + zip, own spec (like `gui/recorder.spec`), entry `gui/editor_main.py`, icon, `gui/EDITOR_VERSION`, customtkinter data. `vfast.spec` and `recorder.spec` stay as they are.
- `assets/mpv/vfast_clips.lua` must go in (and `vfast_ranges.lua` as long as `mpv_embed` names it). Without it the player never gets ready: seen when `gui/` ran without the folder beside it.
- `core/paths.py` `get_bin_dir()` / `mpv_script_path()`: when frozen, first `bin/` and `assets/` beside the exe, then `sys._MEIPASS` as today, so `vfast.exe` and the recorder keep working.
- In onedir `sys._MEIPASS` is `_internal/`, not the exe's folder. The window icon (`editor/window.py`) and `EDITOR_VERSION` (`editor/version.py`) are read from there: both go into the spec's `datas`, also when `assets/` is copied beside the exe.
- `trouble.tools_text` names the folder of `get_bin_dir()`. Started inside the zip there is no `bin/`: say "Extract the zip first" there (exe in a temp folder, no `bin/` beside it).
- `bin/` needs ffmpeg, ffprobe, mpv; no ffplay (188 MB), and `bin/models/rnnoise-general.rnnn`: every recorded take is cleaned with it (`core/voice_clean.py`).
- Check in the frozen program: tests cannot run in it, so go through open, edit, record with lavfi only if possible, draft, full, reopen, and "Missing in the bin folder" by renaming the bin/ of the EXTRACTED copy.
- `editor_main.py` takes a path on the command line ("Open with").
- **Right-click a video in Explorer -> "Edit with vfast Editor"** (user, 2026-12-24). Proposed by Claude, not confirmed: a small script in the zip adds it and another removes it (there is no installer), for this user only, no admin:
  `HKCU\Software\Classes\SystemFileAssociations\<.ext>\shell\vfastEditor` (text, `Icon` = the exe) + `\command` = `"<folder>\vfast-editor.exe" "%1"`, for the types of the Open dialog (mp4, mkv, mov, m4v, webm, avi).
  The default player stays as it is. The exe's folder is written in it: after moving the folder run the script again. Windows 11 shows it under "Show more options". Several files selected = one window each (Explorer starts
  the program once per file); joining them stays with Open. Test on names with spaces, apostrophes and accents; Claude does not write to the registry, the user runs the script.
- About 11-12 GB free on C: build and unpack one at a time, delete afterwards.

## Handoff to phase 8 (Finish, done)
Commit phase 7 first (the user), after the click-test. Rules: "Rules of the run" in [[vfast-editor]].
- **Draft 480p**: the engine has it: `ClipRender(..., quality="draft")`, clip files `draft-<sig>.mp4`, and the clean-up only touches files of its own quality. The output name exists too
  (`<base>_edit_draft.mp4`, `edit_render.py`). Missing: the button on `inspector/render.py` and the choice in `RenderJob.start`.
- **Render page after an edit**: it still says "Done" for a result that is older than the edit; `test_render_pages` expects "Done" when a render ends while editing, keep that.
- **Keyboard pass**: all of S, Delete, R, Alt+arrows, Ctrl+C / V / Z / comma, Esc, Shift+click, and the same keys while typing in a text field.
- **Small windows** 760x520 and 1366x768: `VFAST_SHOTS=<folder>` with `test_editor_arrange_e2e` saves its screens in three sizes; delete them afterwards.
- **Error screens**: `bin/` missing, microphone unplugged, disk full (also while a wave or clip file is written), an inserted file gone while the editor is open.
- **Long recording** (E15, a copy): all 52 min in the window and rendered: time per step, memory, `aac` (about 16x) against `aac_mf`. A change inside one long uncut clip encodes all of it again: measure, then
  decide on cached pieces.
- **Tests that open a window** need the fakes of `test_editor_window.WindowBase` (now also `waves.peaks`) or `WholeJob.setUp`. Import those modules, not the classes, or their tests run twice.
- Two windows on one video: at least a warning.
- For phase 9: `vfast_clips.lua` must go into the package.

## Handoff to phase 7 (arranging, done)
Commit phase 6 first (the user), after the click-test. Rules: "Rules of the run" in [[vfast-editor]].
- Engine functions exist and are tested: `ce.move`, `ce.copy` (t = None: Copy to start), `ce.insert`, all return a `Change`; use `model._take(change)`, then select `change.ids`.
- Insert: `probe_media` in a thread, then `model.media[change.file] = m` BEFORE `_take` (else `_know_files` probes again in the window thread). Same for copy / paste after an undo: `_know_files` already covers it.
- Selection is one `(track, id)`; several clips need `model.selected_clips` or a list, `ClipPage` for "3 clips", and `delete` / `move` / `copy` with all ids (they take lists).
- Dragging the body: `_on_press` in `edit_timeline.py` turns it into a click today; `_on_motion` handles only edges. Nothing else has to go.
- Real player with other files: test the EDL with a file without sound (audio track 2), another size and rate, and mixed rotation (`preview.fit` turns everything like the main video: `--video-rotate=no` is
  set only when the main video is rotated, so a rotated second file needs its own answer, e.g. warn or bake it).
- Waveform (C8): compute in the background into `<base>.edit/`; draw in `_block`; thin mark where material was cut out.
- Stacking order: order of `spec["overlay"]` is the drawing order; the timeline sorts rows by id for a stable place.
- Also open from C9 / C10: Shift+click, Alt+Left / Right, scrolling while dragging, Bring forward / Send backward.

## Handoff to phase 6 (clip timeline, the switch; done)
Commit phases 3 and 5 first (the user), because this phase rebuilds the window. Rules: "Rules of the run" in [[vfast-editor]].
- **Until the switch the old editor must not meet a v2 file:** it would move it to `.bak` and start empty. Nothing writes v2 today; from the first run of the new window on, `.edit.v1.json` is the way back.
- `model.py`: keep a table `media` (file id -> Media): `probe_media` when opening, `load_media` for the others in a thread, `media[change.file] = m` after insert. After every change:
  `seq = sequence_of(spec, media)`, `warnings_of(spec, seq, home, fingerprints)`. Undo stores the `clipspec.EDITABLE` keys. Old media ids stay in the table (undo can bring a file back; ids of files that were
  deleted can be given again, so set the entry on every insert and load again after an undo that changes `files`).
- `EditSession` needs the Media before `switch_video`: `EditSession(schedule, cancel, media=lambda: m)`. Its messages of the conversion are for the user (English), those of `sidecar` are not.
- Everything on the timeline, warnings and cues is in FINAL seconds: `cue_place` (also for cues that are not heard), `visible` / fps for overlay blocks, `seconds(p)` for clips. Text times of the spec are gone.
- Preview: `text, aid = edl(seq, silence_file(work_dir, silence_needed(seq)) if silence_needed(seq) else "")`, `loadfile` with `start=player_seek(t)` and the options of "Phase 4 results"; position:
  `from_player(time-pos)`. mpv's picture must first be fitted: `fit_box(media, main)` gives size and place, then `LiveOverlay.graph(player_overlays(spec, seq), ..)`. Seek with `player_seek`, never the exact time.
  Media that are `missing` cannot be in an EDL: leave their clips out or show black.
- Still picture (`still.py`): `seq.at(t)` gives clip and file time; `Media.frame_at` the frame.
- Speed: write `vfast_clips.lua` (factor per clip on player time).
- Fixes: `cue_overlap` / `cue_long` carry (cue id, final second) for `place_cue`; `cue_lost` / `cue_hidden` = Move to playhead; `past_end` = trim "out" to the value; `file_missing` / `file_changed` = `relink`
  (for m1 `accept_source`); `overlay_hidden` = delete the overlay.
- Render: `RenderJob(render=ClipRender)`; `result.picture` as before. After the switch delete `timemap.py`, `editspec.EditSession`, `edit_render.Render`'s step 1 and the old `picture-*.mp4`; `convert`, `probe`,
  `sound_graph`, `cue_spans` and the voice part of `editspec` are still used by the new files.

## Handoff to phase 5 (engine, done)
Build what "Phases" lists under 5, with these numbers settled:
- `sequence.py` gives, next to the three clocks, the clip borders in whole project frames and the quarter-frame start of each clip. The EDL text (escaping `%n%name`, silent files) is a pure
  function beside it, tested here; phase 6 only loads it.
- Render per clip as measured: `-ss` / `-t` on the input, numbered frames, fit + overlays, exact frame count, both timescales; concat list; then one sound step with exact samples and 5 ms fades.
  Overlay times in a clip file are relative to that clip. No "one graph" fallback: 3.2 GB is too much for this PC. A cached clip is checked by its frame count.
- One encode at a time. A Stop leaves finished clip files usable.
- Still to be tested in 5 on real ffmpeg: 100+ clips, a file without sound, rotated, variable frame rate, HEVC, long clips, Keep sound at 2x-8x (atempo), and joined with cues.
- Old picture cache (`picture-<sig>.mp4`) is not read by the new engine; do not delete it in phase 5, the present editor still uses it.
- For phase 6: options above; reload = `loadfile` with `start`; overlay graph after the fit; `aid=no` while a cue plays stays; watch for the black window once (reload again if the picture is missing).

## Handoff to phase 4 (preview trial, done)
Rules: "Rules of the run" in [[vfast-editor]] hold (no commit, additive only, nothing installed, scratchpad only, no real microphone or key). Phase 3 may still be uncommitted:
leave it alone. All trial scripts and files go to the scratchpad; the only file changed in the repo is memory.

Material: E15 recording `D:\dosenberarti\arti-framework\record_261213\recording_2026-12-13_113820.mp4` (51:57, 194 MB, 1366x768, 30 fps, h264, aac 44.1 kHz stereo), only read;
copy it to the scratchpad. About 11 GB free on C, 9 GB on D. Known positions: also make a synthetic video whose frames carry their number (`make_source` in
`gui/tests/test_editor_e2e.py`), with the same keyframe distance and another size / rate for the second file.
Facts that matter:
- **The recording has a keyframe only every 8.33 s (250 frames).** At each border mpv may have to decode up to 250 frames first: the likely cause of a stutter (true with the defaults, gone with the decoder queue). Compare with
  borders on keyframes, and with a preview copy with short keyframe distance (fallback A: note its size and the time to make it).
- Its first frame is at 0.023 s, not 0: check for a one-frame shift in EDL `start` and in `ffmpeg -ss`.
- mpv is v0.41.0-173, ffmpeg 2025-09-15 (`C:\vfast\bin`). The embedded player: `gui/widgets/mpv_embed.py` (`load`, `set_video_filter`, IPC by `core/mpv_ipc.py`). Test in the
  embedded window, not only in a loose mpv.
- EDL file names need length quoting (`%n%name`) for commas, semicolons, apostrophes and non-ASCII; include such a name.

Questions, each with a number as the answer:
1. EDL, 50+ clips in mixed order, some twice: pause at a border (ms), `frame-drop-count`, `decoder-frame-drop-count`; two clips of the other file in between.
2. Seek to 30 known positions: shown frame against expected frame.
3. Reload after an edit while paused and while playing: time until the right frame shows, is there a black flash or a wrong frame in between.
4. `vfast_clips.lua` prototype: factor per clip, 0.2 s sound delay at the change (see phase 3), overlays on player time over borders.
5. Join: encode 50+ clips one by one (balanced settings of `core/render.py`), with an overlay in some, join with the concat demuxer and `-c copy`: every frame number, total length,
   time stamps, plays in mpv; time against one graph; does joining the same clip twice work. Sound cut per clip to exact samples: no click, no drift at the last clip.
6. Peak memory of mpv and ffmpeg (8 GB machine).
Decide from the numbers: go / fallback A / fallback B for the preview, per-clip / one graph for the render. Write "Phase 4 results" here with the numbers and the traps,
correct the plan where it was wrong, then a "Handoff to phase 5". The user starts phase 5 in a new session.

## What stays, what goes
- Stays: recording, takes, ElevenLabs, key, settings, theme, start screen, undo, autosave, drawing of overlays (`overlay_assets`, `still`, `stage`), sound mix, `probe`.
- Adapted: `model.py`, `workspace.py`, `cue_player.py`, `edit_timeline.py`, the pages, `live_overlay`, the window tests.
- Replaced: `editspec.py` and `timemap.py` (kept, only for v1 edits), step 1 of `edit_render.py`, `vfast_ranges.lua` in the editor. Old vfast panels do not use these and are
  not touched (`cut.py` and the Lua script stay for them).

## Change log
- 2026-12-29 06:03: Copy to start with voice built and tested.
- 2026-12-29 05:50: C4 changed by the user: Copy to start takes the cues along; plan written, not built.
- 2026-12-28 16:15: What was and was not tested after the speed keys.
- 2026-12-28 16:13: exe and zip built again with the speed keys.
- 2026-12-28 15:51: Keys 1-8 for the speed; 216 tests passed, exe and zip not built again yet (the editor was open).
- 2026-12-28 12:56: Test and build notes; phase 9 is committed.
- 2026-12-28 12:30: D key, 8x button, name of the rendered file.
- 2026-12-28 11:01: Jump behind a sped-up clip: cause, fix.
- 2026-12-24 19:55: The three scripts of the zip became `register.bat` and `unregister.bat` (user); zip built again.
- 2026-12-24 19:43: Phase 9 done: zip, scripts beside the exe, tests in the packaged program.
- 2026-12-24 12:05: Handoff to phase 9 checked against the code: commit state, what is read from `_MEIPASS`.
- 2026-12-24 10:07: Packaging plan: right-click a video opens it in the editor (user).
- 2026-12-24 06:30: Phase 8 done: draft, old-result marks, keys, low windows, messages, two windows, cached pieces of long clips; numbers, handoff to phase 9.
- 2026-12-23 22:41: Phase 7 done: arranging built and tested, differences, numbers, handoff to phase 8.
- 2026-12-23 22:05: Python 3.11 syntax error in `clipspec.next_id` fixed; rule added.
- 2026-12-23 21:11: Phase 6 done: window on clips, old engine removed, differences and numbers, handoff to phase 7. No left panel (user).
- 2026-12-23 20:08: Phase 5 done: engine built and tested, differences, handoff to phase 6; split no longer divides overlay parts.
- 2026-12-23 19:30: Phase 4 done: results, traps, handoff to phase 5; render fallback dropped, preview fallbacks not needed.
- 2026-12-23 14:50: Handoff to phase 4 (material, facts, questions).
- 2026-12-23 14:47: Created from the discussion after phase 3; replaces the idea of a "phase 3.5" with a Raw / Final switch.
