---
name: vfast-editor-music
description: Plan and state (A, B, C done; looks and zip not) for long YouTube videos in vfast Editor - Music track with a playlist, crossfade, song levels, volume per clip, ducking under the voice, tracklist, then colour looks, fades and slow motion; decisions, spec, sound mix, preview trial, phases A-E
metadata:
  type: project
  tier: T1
  created: 2026-12-29 04:45
  updated: 2026-12-29 11:19
---

# vfast Editor - music, looks, slow motion

Status: **phases A (preview trial), B (engine) and C (window) done 2026-12-29, committed as bdda80a; click-test and listening of C not reported. Next: the user's click-test and listening, then phase D, see "Handoff to phase D".** Builds on [[vfast-editor-clips]]; replaces M6 of [[vfast-editor-merge-split-audio]].
The code facts below were read on 2026-12-29 (HEAD 71205fc); nothing was tried.

## Why
The user makes long YouTube videos from an original recording plus a playlist. Two kinds count equally: music as the main sound (original muted or low), and speech with music
in the background. Already there: mute per clip / all, speed 1-8x per clip. Missing: everything about music, volume per clip, colour looks, fades, speed below 1x.

## Decided by the user (2026-12-29, "use all proposed defaults")
- MU1. **One Music track.** Songs overlap only in a crossfade.
- MU2. **Songs stand close together**, like the video clips. Silence is something the user adds on purpose, never the result of a slip while dragging.
- MU3. **Two starting levels:** "Music first" (music full, original muted) and "Background" (music about 20 dB below the speech). Both can be changed; the user must hear the numbers first.
- MU4. **Crossfade 2 s** by default; can be changed or switched off.
- MU5. **Playlist shorter than the video:** the music ends with a fade out. It repeats only when that option is on.
- MU6. **Song files are not copied**, only referred to. One that is gone gives a warning and "Choose the file again", as for videos.
- MU7. Both kinds of video are targets, so volume per clip and ducking under voiceover cues belong to the music phases.
- MU8. Order: A preview trial, B engine, C window, D looks and speed, E packaging.

## Proposed by Claude in chat, not objected to
- MU9. Music lies on **final time**, not on clips: cutting or speeding up the video never changes a song.
- MU10. Several songs in one import, each edited like a clip: split, trim, delete, reorder, volume.
- MU11. Songs are brought to the same loudness by themselves. Fade in at the start, fade out at the end of the video.
- MU12. Copy tracklist (`00:00 Title`) for the YouTube description.
- MU13. **Not now:** ducking under speech in the original recording (way out: split the song, lower that part), speed of music, crossfade between video clips (breaks "one encode per clip, join with
  `-c copy`"), keyframes, snapping to beats.

## Small choices made while writing this plan (not discussed; say so in the handoff, change freely)
- The Music track shows only when there is music, so the timeline stays clean. `Audio...` stands beside `Video...`.
- Import puts the songs at the end of the playlist, sorted by name with numbers as numbers (`workspace.by_name`). mp3, m4a, aac, wav, flac, ogg, opus.
- A split alone is not heard: parts that follow on in the same file get no crossfade (same idea as `sound_runs`).
- A crossfade is at most half of the shorter neighbour.
- Cues duck the music by 12 dB in "Music first" and 6 dB in "Background"; 0.3 s down, 0.8 s up; gaps under 1.5 s between cues stay low. Starting numbers, to be judged by ear.
- "Each clip as a file": every file gets the music that lies under it, with short fades at both ends; a tick box leaves the music out.
- "Mute all clips" and mute per clip never mute the music.

## Layout (interactive mockup shown 2026-12-29; the user went on to phase A without objections)
- Track **Music** at the bottom, under Voice, blue: fill `#0c447c`, text `#b5d4f4`, wave `#378add`; gone when there are no songs. A crossfade is a light line (`#85b7eb`) at the start of the later song.
- Under a cue the wave is drawn lower where the music is ducked; the wave height follows level and volume.
- Toolbar: `Add  Video…  Audio…  Overlay ▾  Voice`.
- **Music page** (click on the track's name "Music", or Project > Music): Music first | Background; Level of all songs (dB); Crossfade (s); Quieter under the voice On | Off;
  Repeat until the video ends On | Off; Tracklist with Copy; Add songs….
- **Song page** (click on a song): file name, In, Out, Starts at, Volume (dB), Silence before (s), Split here, Delete song.
- **Clip page**: under Sound On | Mute a Volume (dB), only while On.
- "Music first" mutes all clips. "Background" switches on **only the clips that "Music first" had muted**, so the user's own mutes stay (proposed by Claude, not objected to).
- Not in the mockup, still to be built as in the plan: dragging and trimming songs, fades at start / end, typing numbers.

## Spec (additive, version stays 2)
```
"music": {"files": [{"id": "s1", "path": "..", "source": {fingerprint}, "title": "..", "seconds": 212.4, "lufs": -9.8}],
          "items": [{"id": "a1", "file": "s1", "in": 0.0, "out": 212.4, "gain": 0.0}, {"id": "a2", "gap": 3.0}],   list order = order on the track
          "mode": "main" | "back", "level": 0.0, "crossfade": 2.0, "fade_in": 0.0, "fade_out": 4.0, "repeat": false, "duck": true}
clips[]:  "gain": -10.0      dB of the clip's own sound, stored only when not 0; "mute" wins
```
- Own file list, not `files`: those are probed as video (`probe_media` wants a picture, frame rate, size).
- `mode` only chooses starting numbers; choosing "main" mutes all clips in the same undo step, and says so.
- **Why not version 3:** an older program would put the file away as `.bak` and start empty. With version 2 it only drops the unknown key, but then saves without the music: never open such an edit with an old exe.
- `EDITABLE` and `default_edit` get `music`: undo, autosave and "is it untouched" follow from there. `sanitize_edit` must clean it; `PREFIX` gets its ids.
- `core/cuetool.py` and reload of outside changes ([[vfast-editor-outside-changes]]) must keep `music` as it is.

## Engine
- `core/music.py` (pure): `Playlist(music, total)` -> placed parts (start, end, fades, gain) on final time, incl. crossfade, gaps, repeat, cut at the end of the video; `tracklist(..)`.
- Editing as pure functions returning a `Change`, like `clipedit`: add, split, delete, trim, move, set_gain, add_gap, relink; for clips `set_gain`.
- Probe: length and title tag with ffprobe, first sound stream only (an m4a / mp3 cover is a video stream). Loudness once with `ebur128`, in the background, kept with the file.
- **Music bed (phase A: pieces instead, see its results):** one FLAC for the whole video, `music-<sig>.flac` in `<base>.edit/`, made in a run of its own; old ones removed as `_keep_only` does for the voice. Many songs in one graph open many
  inputs: build it in chunks when it gets slow or big (see `CHUNK_SEGMENTS` in `voiceover.py`).
- **Mix** in `ClipRender._finish`: a third input for `sound_graph` (original, voice, music), ducking as an envelope like `duck_expr` but down to a level instead of 0; limiter at the end.
  `sound_graph` is also used by the old engine's tests: extend it with defaults, same output when there is no music.
- Without original sound and without cues, music alone must still give a sound track. `rate` then comes from the default, not from a muted clip.
- Volume per clip: `sound_filters` + `SoundRun.gain`; `sound_runs` must not join clips with different gain. No effect on `sig`, so no picture is encoded again.
- Tracklist: a song once, even when split; times rounded down to seconds; title from the tag, else the file name, can be edited. YouTube makes chapters only from a list that starts at 00:00, has at least 3
  entries, each 10 s or longer: add a note when the list does not fit, never change times silently.

## Preview: the main risk, therefore phase A
The embedded mpv plays clips at 1x and `vfast_clips.lua` changes its speed, so music in the same player would speed up too. Music needs a second mpv without a window (like the voice in
`cue_player.py`) that follows the first on final time.
Known trouble: where the speed goes down the Lua script seeks and halts 0.2-0.7 s, the music would run ahead; an edit reloads the row (0.3-0.8 s); `cue_player.py` already switches volume and `aid`; two
players may drift over an hour.
- **Plan P1:** second player plays the prepared music bed (without ducking); a watcher compares positions on final time and corrects by seek, or by a tiny speed change when the error is small. Ducking live through its volume.
- **Fallback P2:** one prepared file with ALL sound (original + voice + music) in the second player, the embedded one silent (`aid=no`). Only one source of sound, and it equals the render; cost: a wait
  after every edit of clips or sound.
- An edit of the music must not stop the picture: old bed goes on until the new one is ready.

## Phases (each its own session; "Rules of the run" in [[vfast-editor]] hold: no commit, backup first, additive in core / widgets)
**A. Preview trial - DONE** (throw-away scripts in the scratchpad, no editor code). Material: a copy of the 52 min recording, 10+ generated or free songs with audible marks, clips at 1x / 3x / 8x with a blur.
Measure, each with a number:
1. Offset music / picture on final time while playing: median, p90, max; over borders, into and out of 3x and 8x, after 20 seeks, after pause / play. Goal: under 0.1 s, back under it within 1 s after a jump.
2. Drift over an hour of final time (or several long pieces, extrapolated openly).
3. Can the correction be heard (gaps, clicks, pitch)? Count underruns and seeks; the user listens to a recorded sample.
4. Time and size of the bed for 1 h of songs with crossfades; time after a small change. FLAC may be several 100 MB; about 11 GB was free on C.
5. Memory with both players (8 GB PC, often only 1 GB free).
6. Playing a cue with music and ducking: three sources at once.
Ends with: P1 / P2, numbers, traps, corrected plan, handoff to B.

**B. Engine.** Spec, `core/music.py`, edits, bed, mix, ducking, clip gain, tracklist text, warnings (file gone, changed, no sound; playlist ends N s before the video).
Done when measured on real ffmpeg: song starts and crossfades within 5 ms in the bed; loudness of songs within 1 LU; ducking depth and times right; no clipping; music unchanged by cuts and speed;
a changed song, gain or cue encodes 0 pictures; an edit without music gives the same samples as before; repeat, gap, one song longer than the video, 60 songs.

**C. Window - DONE, see "Phase C as built".** Mockup or real screen with sample data first, shown to the user, then wired.
- Track "Music" under Voice: blocks with title, length, waveform (`waves.py` works per file already), crossfades visible. Same gestures as clips: click, Shift+click, drag body / edges, S, Delete / D, Alt+arrows,
  Ctrl+C / V, undo. Keys 1-8 on a song: a hint, nothing else.
- Song page: title, In / Out, volume, Split, Delete, Add silence before. Music settings (nothing selected, or Project): mode, level, crossfade, fades, repeat, ducking, Copy tracklist.
- Clip page: volume of the original sound, also for several clips.
- `TRACKS` is used in many places (model, timeline, selection, undo, zen mode): search all of them. Check 760x520, 1366x768 and zen mode ([[vfast-editor-zen-mode]]) with four tracks.
- Preview as decided in A, also while recording a take: **no music through the speakers then**, the microphone would pick it up.
Done when an e2e test with real mpv and ffmpeg goes through import, edit, close, reopen, render, and every screen was looked at. Then the user's click-test and listening.

**D. Style, 0.5x, fades, sound of a Style.** Independent of A-C. Rewritten 2026-12-29: `vfast.exe` is deprecated ([[vfast-suite]]), so D replaces its Effects, Speed and Denoise panels.
Goal (user): **fast editing, one or two clicks and done**, no effect edited one by one; that was the reason for the old presets. The user never used the old Effects panel, so nothing here rests on real use.

One button **Style**: pick one, it holds for the **whole video** and covers colour, sharpness, fade and sound.

| Style | For | Contains |
|---|---|---|
| Tutorial | screen recording + speech | voice cleaned, loudness evened; colours untouched so text stays clear |
| Vlog | camera | livelier colours, voice cleaned, fade |
| Cinematic | video with music | soft teal-orange, fade |
| Warm | warm mood | warm tone, fade |
| Fix dark | dark recording | brightened, less picture noise |
| B&W | special | black and white with contrast |
| **Brighter** (added by the user) | recordings that came out a bit dark | brightness only, **in several levels** |

- User agreed: the first six and the list of dropped things below; added Brighter with levels.
- Brighter, shape proposed by Claude: a row `Brighter: Off 1 2 3` under the Styles, works alone **or on top of any Style** (a tutorial can be dark too). By gamma, so dark parts rise and white does not burn out.
  Starting values 1.15 / 1.3 / 1.5: guesses, to be judged on a real dark recording. Open: with it, Fix dark is only "Brighter + less noise"; keep both or merge (ask after the user has seen them).
- Each Style is shown as a small picture made from a frame of the user's own video. One more setting only: strength Light / Normal / Strong (colours only).
- A clip can have its own Style (also several clips); optional, never needed.
- Fade of a Style = start and end of the **whole video**, 0.5 s, not at every cut; the original sound fades along.
- Order in the picture: fit, Brighter, Style, overlays. So text and images keep their colours (the old panel did it the other way round).
- Slow: one button **0.5x** beside 8x, nothing else to set. `SPEED_MIN` in `clipspec.py` is 1.0 now. **Slow clips keep their sound**; `fast_audio` (default mute, applies to every speed other than 1) must then count only above 1x.
  Check `Sequence` frame counts, `pick_filters`, `pieces`, the Lua script; `atempo_chain` handles 0.5. Frames are repeated, not invented: 60 fps material in a 30 fps project stays smooth, 30 fps material judders (say so in the page).

**Where it is (user chose A, 2026-12-29).** Clickable mockup: https://claude.ai/artifact/LJDfx6xkhaMSZPKKnAH8AT (private; its picture and colours are samples, not the real Styles).
- Header: a soft button left of Render, between it and `•••`; its text is the Style in use (`Style: Vlog`, only `Style` when none). It opens the page **Style** in the right-hand panel (268 px), from any state: two clicks.
- Page, top to bottom: Brighter `Off 1 2 3`; seven small pictures in **three columns** (None + six; two columns did not fit without scrolling); one line saying what the Style contains; Strength `Light Normal Strong`.
- Clip page: `0.5x` first in the row of speeds; `Style of this clip`: `Same as video | Own`, Own shows the same pictures. The timeline marks a clip with its own Style or speed.
- Render page: names the Style and says when all clips have to be rendered again.
- Not designed yet: zen mode ([[vfast-editor-zen-mode]]), 760x520, several clips selected, how a long Style name fits the header beside "Not saved…".

Measured 2026-12-29 (bundled ffmpeg, 1080p30 test picture, 4 cores, decoding included, plain decoding = 5.4x): eq 4.6x, hue 4.2x, curves 3.6x, noise 5.3x, hqdn3d 2.2x, colortemperature 1.1x, unsharp 1.05x,
vignette 0.68x, lut3d 0.48x, **colorbalance 0.28x**; the old cinematic chain 0.19x. So Cinematic and Warm are built anew with `curves` (colours to be judged again), no colorbalance, vignette or lut3d.
Sharpening is too slow to count on in the preview: leave it to the render or try another way. All colour filters above can be switched with `enable=` (ffmpeg's own list; not tried in mpv).

Dropped (user agreed): the 25 packs, grain, vignette, vintage, cool, slow zoom, sharpen / denoise picture as own choices, 1:1. Caption and watermark: the Editor's text and image overlays do that.
Put off: 9:16 (only if the user makes Shorts regularly), Extract Audio (one choice "Audio only" at render).

- **D1 - DONE, see "Phase D1 as built".** Picture part of the Styles, Brighter, fade, 0.5x button. Done when preview and render show the same frame (sharpening apart, if it stays out of the preview) and only changed clips are encoded again. A new Style for the whole video encodes every clip again: show that before the render.
- **D2.** Sound part of the Styles: voice cleaned (`core/voice_clean.py`) and loudness evened, on the original sound of the clips, not on music or cues. Replaces the Denoise panel. Until then Tutorial has nothing to show: leave it out of D1 or say "sound follows".

**E. Packaging.** Zip built again with the editor closed, tried from the extracted folder, README and `EDITOR_VERSION` 0.2.0 (proposed).

Afterwards, if wanted: [[vfast-editor-voice-edit]] (trim / split of a cue's voice shares the ideas of B and C).

## Phase A results (2026-12-29, throw-away scripts, no editor code changed)
**Decision: go with P1**, a second mpv for the music that follows the picture. P2 is not needed and was not tried. **Not yet judged by ear** (see "Not tested").
How: the real `ClipEmbed` (980x600) with a copy of the 52 min recording, music in `mpv --no-video`, on the hidden desktop, volume 0. Compared: picture = `time-pos` -> `from_player`; music = `audio-pts`.
So these are the players' own statements, not a measurement of the sound itself; the picture moves in steps of 33 ms (at 8x of 0.27 s of file time).

| trial | offset median / p90 / max | over 0.1 s | notes |
|---|---|---|---|
| 20 clips at 1x | 31 / 47 / 58 ms | 0 % | no correction needed at any border |
| 1x, 3x, 8x under a blur, 72 s | 48 / 119 / 317 ms | 18 % | the picture falls behind at 8x; music halted 4 times, with the picture |
| 20 seeks while playing | 76 / 106 / 134 ms | 18 % | together again after 0.07-0.52 s; start lead was too long, see below |
| 6 x pause / play | 41 / 80 / 105 ms | 0.2 % | together after 0.07 s |
| 8 edits (row loaded again) while playing | 79 / 139 / 180 ms | 29 % | together after 0.3-0.6 s, twice 1.9 and 3.0 s |
| 3 cues with the real `CuePlayer` + ducking | 35 / 106 / 140 ms | 13 % | together 0.8-1.3 s after the click (both players start) |

- **Drift:** none that can be told from noise: +0.9 and -0.8 ms in 79 s without correction (sound track on / `aid=no`), i.e. at most about 40 ms an hour, extrapolated.
- 0 underruns, 0 dropped frames in every run. Memory at the peak: picture 208-289 MB, music 42-46 MB.
- The goal "under 0.1 s" holds at 1x; not in and right after sped-up clips. Music is not lip sync, so accepted.
- **Halts:** where the speed goes down the picture stands still 0.2-0.7 s (`vfast_clips.lua`). Stopping the music with it keeps them together. Letting it run ("loose") has no gap, but each halt adds up to 0.5 s
  (median 0.43, max 1.0 s). Chosen: stop with the picture. The user may prefer the other by ear.

**The follower that worked** (one thread, every 30 ms)
- One LASTING pipe connection per player with `request_id`: a round of 4-6 questions takes 2-4 ms (max 71). `mpv_ipc.send_command` opens the pipe for every question: not for this.
- Picture not playing (`pause`, `seeking`, `embed.loading`, end) -> music paused and sent to the right place. Picture plays -> music goes on at once; sent there first when it is more than 0.15 s off.
- Small error: judge the MEDIAN of the last 25 samples (single ones jump with the frames; without that 458 speed changes in 72 s, with it 9). Over 60 ms: speed 0.99 or 1.01 until under 20 ms. Over 1 s: seek.
- Player options: `--no-config --no-video --keep-open=yes --audio-buffer=0.05 --audio-pitch-correction=no --hr-seek=yes`. The 1 % is then a change of pitch by 17 cents, no stretching artefacts.
- Aim 0.04 s ahead when starting, 0.06 when correcting while playing (0.1 was too much: +60 ms). The last runs used this only in the cue and "loose" trials.
- Ducking live through `volume`: mpv's volume is cubic, so -12 dB = factor `10 ** (-12 / 60)`. More than +6.8 dB needs `--volume-max`.

**Music bed** (17 songs, mp3 / m4a, 59 min, dense test sound)
- Loudness (`ebur128`) of all songs 11.6 s. Whole bed in one graph 21 s, 47 MB memory; FLAC 230 MB, WAV 620 MB. One file per song: 0.74 s each, 12.6 s together.
- **Change of plan: no single bed for the preview, but pieces.** The music player plays an EDL of FLAC pieces: the body of each song and each crossfade, with loudness and gain in them. A change makes only the
  pieces it touches (under 1 s, estimated from the 0.74 s per song). Checked: 20 pieces of 1.5-9 s against one file, every piece identical to the sample; mpv drops about 1 sample per join, which cannot be heard.
- Loading a changed row while playing: the music is away for 0.24-0.31 s (10 of 10, 60 pieces).
- The render can join the same pieces (still to be tried; the mix must stay exact to the sample).

**Traps**
- mpv crashed (access violation) with a hand-written overlay graph as `vf`; the graph of `LiveOverlay` was fine. Not looked into: take the editor's own graphs.
- mpv also crashed once right after it could not open its music file: check that the file is there first.
- `proc` can be alive while the player is still loading: `audio-pts` is None then.

**Not tested:** listening (halts, 1 % speed, ducking steps every 30 ms, seeks), sound of the speakers itself, an hour in one go, "Keep" sound of sped-up clips together with music, a slow or busy PC, Bluetooth sound.
Listening demo as long as the scratchpad exists: `trial.py demo gentle 60 [song]`, or `loose` in place of `gentle`.

## Handoff to phase B (engine)
- **First, as a small step of its own:** Copy to start takes the voice along, see "Plan: Copy to start takes the voice along" in [[vfast-editor-clips]]. Finish and test it before the music engine.
- Build the section "Engine" and "Spec", with the pieces above in place of `music-<sig>.flac`: `core/music.py` gives the placed songs AND the list of pieces (signature from file, in, out, loudness, gain, fades);
  a second module makes them in `<base>.edit/music/`, one ffmpeg at a time, and removes unused ones after a successful render.
- Gains go into the pieces, but `level`, `mode` and ducking do not: those are the volume in the preview and an envelope in the render. So they change without making pieces.
- A gain above 0 can clip: limiter in the piece, and one at the end of the mix. In the preview there is no common limiter.
- A split alone must not make a join with fades; equal gain on both sides = one piece.
- Silence before a song and the end of the playlist: a piece of silence, so the row is as long as the video.
- `core/music_player.py` or `editor/music_player.py` (the follower) belongs to phase C; B only delivers the row (`edl` text) and the ducking curve as a function of final time, used by preview and render alike.
- Before C: write "Phase B as built" and "Handoff to phase C" here.

## Phase B as built (2026-12-29, uncommitted, no UI)
**Modules** (pure ones read no files): `core/music.py` (spec, `Playlist`, `pieces`, `edl`, `envelope`, `tracklist`, `warnings_of`), `core/musicedit.py` (editing, returns `Change` like `clipedit`),
`core/music_render.py` (`probe_song`, `measure`, `make`, `complete`, `tidy`, `Bed`). Extended: `clipspec`, `clipedit.set_gain`, `sequence.Clip.gain`, `edit_render.sound_graph(music="")`, `clip_render`, `editor/rendered.py`.
- **A render makes the pieces** in `<base>.edit/music/`, joins them with ffmpeg's concat list and mixes them as a third input; `level` and ducking are an envelope there. Songs not measured yet are measured first. A missing
  song stops the render before anything is encoded.
- A piece is as long as a song's body or a crossfade; gain steps cut too. Everything is counted in samples at 44100. A song is always decoded from its beginning (a seek in mp3 / m4a is not exact).
- **Pieces that could pass 0.97** get a limiter which also hears 0.5 s before and 0.05 s after the piece, cut off again, so nothing shows at a join.
- With music the sound of the render is 44100 Hz when there is no original sound, else at least 44100.
- `EachRender(..., music=True)`: every clip's file gets the music under it, 0.5 s fades at both ends.

**Measured** (`tests/test_music_render.py`, real ffmpeg, compared with a sum worked out in Python)
| what | result |
|---|---|
| every sample of the joined pieces; mp3, m4a, ogg, opus, wav, flac, 22-96 kHz, mono too; cuts, split, gains, gap, repeat | at most 1.2 of 32768 off, so start and crossfade are exact to the sample (clicks: within 0.1 ms) |
| pieces with limiter against one run over everything | identical |
| loudness: -6.2, -22.7, -23.5 (mono), -13.8 LUFS | -14.0, -14.0, -13.9, -14.0; a faint one of -36.7 comes to -24.7 (`MAX_BOOST` 12 dB) |
| ducking, "Music first" | -12.0 dB under the cue, half way 0.15 s before it and 0.4 s after it, 0 dB after 0.8 s; a gap of 1 s stays low |
| hot song +12 dB, level +12, clip +12, voice | loudest sample of the mix 0.9700 |
| cuts, reordering, 8x with the same length of video | sound identical, no piece made again |
| other song gain, level, cue, song trim, clip gain | 0 pictures encoded each time |
| edit without music, code before / after phase B, 4 kinds of sound | sound and picture identical, same file size |
| 60 songs of 1 min, 1 h of video | measuring 25 s, 119 pieces 26 s, 267 MB; one other gain: 3 pieces, 4.5 s with the joining |

**Different from the plan / own choices** (nobody was asked; change freely)
- `files[]` also stores `peak` (dBFS): without it nobody knows which piece needs the limiter.
- Target -14 LUFS (what YouTube plays at); at most +12 dB for quiet files. Crossfade with equal power (sine).
- A song cut in the middle without a crossfade fades over 5 ms, a gain changes over 10 ms: a hard edge clicks.
- "Music first" writes `hush` on the clips it mutes; "Background" un-mutes only those.
- Order of `tidy`: unused pieces are deleted only after a successful render, and only those older than its start.
- Warnings have no block and no button yet (no Music track to show); "Show" on them does nothing, tried in the window.

**Fault found by the tests and fixed:** the 10 ms from one gain to the next were lost when a piece began exactly at the split.

**Tests:** all 841 in 56 modules on the hidden desktop, 840 OK. The one that did not pass is `test_editor_zen_e2e` `test_what_is_seen`: it takes pictures of the screen, which cannot work there (same before).
New: `test_music` (18), `test_music_render` (14), `test_editor_music_window` (1). The new ones, clips, model and five of the six e2e files also passed with Python 3.11. One old test was changed for a fault of its own, not for the music:
`test_editor_e2e` clicked a row of "Recent" before it was on the screen (it waits for it now).

**Not tested:** listening (levels, ducking times, crossfade, limiter on real hot music), real songs instead of noise and tones, an hour of real music, a song file that changes during a render.

## Handoff to phase C (window)
- The follower is described in phase A. The row for its player: `music.edl(pieces(Playlist(spec["music"], seq.length)), music_render.folder_of(video))`; call `music_render.make` in the background first, always, because a render's `tidy`
  may have deleted old pieces. Ducking: `level_at(envelope(music, spans), t)`, spans from `edit_render.cue_spans`.
- `make` takes `run` (to be able to stop ffmpeg) and `progress`. A render and the preview may want the same piece at the same time and write the same `.part`: one of them has to wait.
- Import: `probe_song` (fast, title and length), `musicedit.add`, then `measure` in the background and `musicedit.measured`; until then the gain is 0 dB. The measuring must not be an undo step of its own.
- All edits return a `Change`: use `model._take`. `model.TRACKS`, `rows`, `span`, `select` do not know "music" yet.
- Warnings: give `song_missing` ("Choose the file again" -> `musicedit.relink`) and `song_changed` ("Keep the edit") a track, an id and a button; `Warn.value` is the file's id. The render page lists what is left out by kind: a missing
  song is an error there, `file_missing` is the pattern.
- `editor/watch.py` does not watch song files.
- Volume of a clip in the preview: `vfast_clips.lua` does not know `gain` yet.
- Tick box "with music" for "Each clip as a file": `EachRender(music=False)` exists.
- `tracklist()` gives the text and the notes why YouTube would make no chapters.
- No tkinter, no player in the three music modules; keep it that way.

## Phase C as built (2026-12-29, uncommitted, not click-tested, not listened to)
**New files:** `editor/songs.py` (reading several files, `Loudness` in the background), `editor/music_player.py` (the preview), `editor/inspector/music.py` (`MusicPage`, `SongPage`, `SongsPage`).
**Model:** `TRACKS` has "music" as its fourth; `model.tracks` leaves it out while there are no songs. `ROWS = ("clips", "music")` are the tracks whose blocks lie in a row: selection of several, drag, Alt+arrows, copy
and paste are one code for both. `strips(track)` gives what is drawn; a repeated round is paler and only a click on it works. `undo.History.amend` puts a measured loudness into every state, so it is no step.
- **Import** ("Audio…", also "Add songs…" on the Music page): in the order of the names. The first songs come in as Background, unless all clips are muted already: an import never switches off a sound. Then the Music page opens.
- **Silence belongs to the song behind it** (moves, is copied and deleted with it). Paste goes to the nearest border of the song at the playhead and never cuts one; S, then Ctrl+V, puts it exactly there.
- Songs behind the end of the video are not on the timeline: the Music page names them and has a button to delete them.
- The Music page is reached by a click on the name of the track, or from the Project page.
- S acts on the Music track while a song is selected, else on the clips.
- **Clip volume in the preview** is mpv's `volume-gain`, which nobody else uses: the cue player (`volume`), the script (`mute`) and the user's own volume stay as they were. `user-data/vfast/muting` tells the music whether a mute is
  the script's or the user's; the user's volume and mute count for the music too.
- **Pieces of the preview:** those at the playhead first, ffmpeg below normal priority, ended when nobody wants the piece any more. The old music goes on until the pieces of the next 10 s are there; what is not made yet is silent and
  comes in when the playhead gets near it, or at a pause. Songs being measured wait. In a read-only folder the pieces go to the temporary folder. Leaving the video deletes pieces that are not in the track any more.
- **Preview and render:** `music_render._alone` lets one of them write a piece and the other one wait and use it. A used piece gets a new time stamp, so that `tidy` of a render that is running leaves it alone.
- No music while a take is recorded (count, rec, finish). No songs: no second player and no thread.
- **Halt at the end of a sped-up part:** `WAITS_WITH_PICTURE = True` in `editor/music_player.py`; `False` lets the music go on (tested too).
- **Render page:** tick box "With the music under each clip" (only with songs). A song that is heard and gone stops the render like a missing video, and the page says what to do; one that nobody would hear does not. Files made
  without the music do not get "older" by an edit of the music.

**Sync** (`ClipEmbed` + `MusicPlayer`, the same recording, clips and numbers as in phase A; 31 pieces of 17 real song files or 1 piece; the players' own statements, volume 0)
| trial | offset median / p90 / max | over 0.1 s | phase A |
|---|---|---|---|
| 20 clips at 1x | 21 / 38 / 82 ms | 0 % | 31 / 47 / 58, 0 % |
| 1x, 3x, 8x under a blur | 43 / 93 / 135 ms | 7 % | 48 / 119 / 317, 18 % |
| 20 seeks while playing | 23 / 56 / 83 ms, together after 0.06-0.37 s | 0 % | 76 / 106 / 134, 18 %, 0.07-0.52 s |
| 6 x pause / play | 50 / 79 / 99 ms, together after 0.05-0.08 s | 0 % | 41 / 80 / 105, 0.2 %, 0.07 s |
| 8 edits of the clips while playing | 33 / 136 / 183 ms, together after 0.4-1.0 s, once 2.9 s | 11 % | 79 / 139 / 180, 29 %, 0.3-0.6 s, twice 1.9 and 3.0 s |
| 8 edits of the music while playing | 25 / 56 / 78 ms, 0.4 s without music each time | 0 % | not measured; loading 0.24-0.31 s |
| 3 cues with ducking | two runs: 57 / 121 / 149 and 49 / 86 / 113 ms | 22 % and 1.6 % | 35 / 106 / 140, 13 % |

The rows for clips, seeks, pause and edits of the clips were measured before two last changes of the follower (a row is loaded as far ahead as the last loading took; more than 0.15 s off for a second at 1x: seek instead of 1 % speed);
3x / 8x and edits of the music after them. Seeks and edits of the clips ran at the same time, the others alone or beside a light one. 0 dropped frames.
- In a sped-up clip the music can be 0.3 s off: the picture stops that long when it speeds up. Left alone there, nobody can tell.
- `--ao=null` says 0.15 s too little after a seek: tests of the position use the real sound device at volume 0.

**Different from the plan:** partial rows with silence instead of waiting for all pieces (a changed crossfade makes all pieces new: about a minute for 30 songs); the first import is Background; keys 1-8 say "Songs always play at 1x".

**Tests:** 877 in 58 modules on the hidden desktop, Python 3.13, 876 OK; the other one is `test_what_is_seen` again (no screen there). 20 min in three groups on a busy PC. With Python 3.11: 200 tests, everything about the music
plus window, zen window, model, arranging, files and one old e2e file, all OK.
New: `test_editor_music_player` (17), `test_editor_music_e2e` (1: import, edit, play, close, reopen, render, each clip with and without music, measured by the tones of the songs), `test_editor_music_window` (now 19).
Old tests changed: `test_editor_window` `test_speed_of_one_clip` (the speed field was "the last one" of the page, Volume stands behind it now); `test_editor_music_window` of phase B (it pressed "Show" on song warnings that had no
button; they have one now, so its test asks for the dialog and the page).
All screens were looked at in 760x520, 1366x768 and zen mode with four tracks (video black, sample waves).

**Not tested:** listening of any kind; the real mouse; a real recording with the microphone while there is music (the player's silence is tested, the recording with a fake); an hour of real music in the window; two editors open on one video.

## Handoff to phase D (Style, fades, 0.5x) - used, see "Phase D1 as built"
- Plan rewritten 2026-12-29, read "D." above first: one Style for the whole video, a clip's own Style is optional.
- Rows of a clip page: `Page.number(name, read, write, lo, hi)` in `inspector/base.py` (None = several values); `gain_row` / `show_gain` in `inspector/clip.py` are the pattern for one and for several clips.
- What the player needs per clip goes through `preview.speeds()` as one more element of a segment (5 = mute, 6 = gain); without it the element is left out, tests check that an edit without news sends 4.
- Slow motion: the music follows `seq.from_player`, so it needs no change; look at `_Following.stays_off` (it asks for speed 1). `seq.at(t)[0].speed` below 1 has to be thought about there and in `silent()` of the Lua script.
- A black fade at a clip's end does not touch the music, which lies on final time.
- `render_job`, `rendered.signature`: a new field of a clip counts as an edit by itself.

## Phase D1 as built (2026-12-29, uncommitted, not click-tested, colours not judged by the user)
**Trial (before any window; throw-away scripts).** 1080p30, 4 cores. ffmpeg: plain 4.7x, looks 4.6-6.5x, Fix dark 2.8x. mpv embedded: 0 dropped frames at 1x for every look, also with Blur.
At 4x: plain 0, Cinematic 30, Fix dark reaches only 2.8x, so the preview leaves out the noise filter on clips faster than 1x. Click to seen: 0.15-0.6 s paused (Fix dark up to 0.9), no halt while playing.
Preview against a lossless render: largest difference 0 for 6 looks x 3 kinds of colour data; 2 at the edge of text. 0.5x: sound on, picture within 0.09 s of the clock, 0 drops.

**Engine.** `core/style.py` (pure) holds all numbers. Filters are `lutyuv` (Brighter gamma, contrast and saturation in one table), `colorcorrect` (tint), `hqdn3d` (Fix dark): YUV only, **not `curves`** as planned (RGB, slower, other result per player).
- Spec: `style {name, strength, brighter}`, clip `style` only when it is its own; version stays 2. An older editor drops both when it saves.
- Order: fit, noise, Brighter + Style, overlays, fade. Brighter holds for every clip, also one with its own Style. Strength changes colours only.
- Fade 0.5 s at the start and end of the whole video for Vlog, Cinematic, Warm, B&W; first and last frame are black; the original sound fades along, voice and music do not. "Each clip as a file" fades every file at both ends.
- `SPEED_MIN` 0.5; `fast_audio` and the silent flag of the Lua script count only above 1x.
- `rendered.py` notes the Style of a render, so the page Render can say that all clips are rendered again.

**Window.** `inspector/style.py` (`Looks`, `OwnStyle`, `StylePage`), `editor/looks.py` (small pictures by ffmpeg in a thread).
- Button left of Render opens and closes the page. When the header is narrow its text falls back to `Style` first, then the file name is shortened. Zen: same button beside Render in the tools; name only from 1150 px.
- 760x520: smaller pictures, words beside the rows, whole page without scrolling. Pictures always in three columns (four cut off "Cinematic").
- Several clips: `Same as video | Own` for all of them, plus a row of speeds that was not there before. 0.5x has no key; pressing the chosen speed again = 1x.
- Tutorial: dimmed tile with "Soon", cannot be chosen, the line under the pictures says why. Proposal for the time until D2; the other way is leaving it out.
- Choosing a Style with a fade while the playhead stands in it moves the playhead out, with a toast; else the choice would show black.

**Tests.** New: `test_style` 15, `test_editor_style_window` 13, `test_editor_style_e2e` 1. All old modules run: only `test_what_is_seen` fails, as before (needs a real screen). `test_speed_of_one_clip` had its list of speeds and its message raised to 0.5x.
Run `test_clip_render` and `test_music_render` by class: as a whole they take longer than 560 s beside two other groups.

**Traps.** `mpv --vf=` with an empty graph fails. A clip that starts at file time 0 has no quarter-frame offset, so the fade takes its times from `player_fade`. `CTkFrame` has its own `_draw`, `Page` its own `box`. A `CTkButton` is about 16 px wider than its picture. `ask("time-pos") or -9` in the e2e helper never matches 0.

**Open.** Values of the looks and of Brighter are guesses, never seen on a really dark recording of the user (only on a darkened copy). Keep both Fix dark and Brighter, or merge?

## Handoff to phase D2 (sound of the Styles)
- In `STYLES` set Tutorial `ready=True` and rewrite its `says`; `soon()` in `looks.py` then goes away.
- Sound goes on the original sound of the clips (`edit_render.sound_graph`, beside `fade=`), not on music or cues. The preview has only `volume-gain` in the Lua script: cleaning needs a filter there or a prepared file; try that first.
- `style.same_picture` must stay blind to sound, so a new sound encodes no picture.

## Handoff to phase E (zip)
- New modules are ordinary imports; no new data file; `assets/mpv/vfast_clips.lua` changed. mpv needs `volume-gain` (there in the bundled 0.41).
- Try in the extracted program: Audio…, playing with music, closing (no `mpv.exe` or `ffmpeg.exe` may stay behind).
- README: Music track, volume per clip, tick box, Style, Brighter, 0.5x; `EDITOR_VERSION` 0.2.0.

## Open points
- The user listens to the demo of phase A (halts of the music with the picture: OK, or let it run on?).
- The user still has to try D, 8x, speed keys and render name; best before B, so old and new faults are not mixed.
- Rights to the songs are the user's matter: a playlist in a long video easily gets a Content ID claim.
- Levels (MU3, ducking) are guesses until the user has listened.

## Change log
- 2026-12-29 11:19: Phase D1 (Styles, Brighter, fade, 0.5x) built and measured; handoff to D2.
- 2026-12-29 10:19: Phase D: place of the Style button and page decided (mockup A).
- 2026-12-29 10:01: Phase D rewritten (plan only): one-click Styles, Brighter with levels, 0.5x, D1 / D2; filter speeds measured.
- 2026-12-29 08:06: Phase C (window, preview, render page) built and measured; handoff to D and E.
- 2026-12-29 06:37: Phase B (engine) built and measured; handoff to C.
- 2026-12-29 05:50: Copy to start with voice put before phase B.
- 2026-12-29 05:19: Phase A done: P1, numbers, pieces instead of one bed, handoff to B. Layout of the mockup written down.
- 2026-12-29 04:45: Created from the discussion; six defaults accepted by the user.
