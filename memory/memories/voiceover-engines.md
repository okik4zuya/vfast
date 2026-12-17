---
name: voiceover-engines
description: Voice sources for the Voiceover panel - comparison of ElevenLabs / Azure / Google / OpenAI / edge-tts / offline TTS / manual recording (official sources checked 2026-12-17), the user's choice (ElevenLabs + Recorded + edge-tts, Recorded built first), decisions D23-D27 and the phase plan R1-R3 / E1-E3 (NOT started)
metadata:
  type: project
  tier: T1
  created: 2026-12-17 10:57
  updated: 2026-12-17 11:51
---

# Voiceover engines (R1 + R2 done 2026-12-17 11:35; R3 = the user's real-mic test)

Discussion session 2026-12-17 (prompt `C:\vfast\voiceover-options-prompt.md`). Builds on [[voiceover-panel]]
("Architecture (as built)" names the ElevenLabs seam). Recording parts reuse [[screen-record]] (dshow mic) and
[[denoise-voice-presets]] (`core/voice_clean.py`). **The code wins** over this file where they differ.

## Findings (official sources, checked 2026-12-17; "?" = not verified)

Per-video assumption (a guess, not measured): 5000 words ≈ 32,500 chars + ~30 % regenerated ≈ 42,500 chars.
- **ElevenLabs** (elevenlabs.io/pricing, /pricing/api, /terms-of-use): Free $0 / 10k credits, **non-commercial only**
  (Terms 1(c)), and **Voice Library voices cannot be used via the API on Free** (so Rangga `l1Fj...` fails on Free;
  the 4b test used premade George). Starter $6 / 30k (commercial licence), Creator $22 / 121k, Pro $99 / 600k.
  API: v2 / v3 / v4 1 credit per char, Flash/Turbo 0.5. Per video ≈ $7.7 on Creator (v2), ≈ $3.9 Flash.
  Attribution rule for Free: not found.
- **Azure Speech** (learn.microsoft.com): id-ID Ardi / Gadis Neural + HD (Ardi, Gadis, Larasati DragonHD, MAI-Voice);
  F0 free 0.5 M chars/month; paid prices unreadable on the page (?). Word boundary only via SDK, REST returns audio.
  Code of Conduct: must disclose synthetic voices. The SAME voices edge-tts uses (?) - a legal fallback for edge-tts.
- **Google Cloud TTS**: Chirp 3 HD $30/M (1 M free/month), WaveNet/Standard $4/M (4 M free); id-ID Chirp3-HD
  names (?); timepoints only via SSML `<mark>`, which Chirp 3 HD does not support; auth = ADC/service account.
- **OpenAI TTS**: tts-1 $15/M, gpt-4o-mini-tts token-priced; voices "optimised for English"; no timestamps; must
  disclose AI voice; **all /v1/audio/speech models shut down 2027-01-06** -> out.
- **edge-tts** (github rany2/edge-tts, PyPI 7.4.2 2026-11-30): **online** (Edge Read Aloud WebSocket with a
  `Sec-MS-GEC` token), not local. Deps aiohttp, certifi, tabulate, typing-extensions; licence LGPL-3.0 (+MIT srt.py).
  WordBoundary / SentenceBoundary (default Sentence); `rate` / `volume` / `pitch`; no custom SSML. README says
  nothing about ToS or commercial use; the code retries on 403 (breakage is expected).
- **Offline**: only Piper `id_ID-news_tts` medium (~63 MB folder; voice licence unclear, not in Piper's
  COMMERCIAL_USE list; piper1 GPL-3.0). No Indonesian in XTTS-v2, Kokoro, Chatterbox (has Malay), F5, Fish;
  MMS-TTS `ind` is CC-BY-NC. The machine is an i5-6300U without GPU -> out.
- **YouTube** (support.google.com 1311392, 14328491): TTS not banned; the test is educational value, the risk is
  templated content or reading others' material. Disclosure checkbox is for realistic content; a generic narrator
  is not on the required list (not explicitly excluded either).
- Local keys (booleans only): ELEVENLABS true, OPENAI true, Azure / Google none.

## Decisions (user, 2026-12-17 10:57: "tambah fitur rekam manual dan edge-tts ... implementasi rekam manual saja dulu")

| # | Decision | Reason |
|---|---|---|
| D23 | Three voice sources: **ElevenLabs** (built), **Recorded** (own voice, per cue), **edge-tts** | user choice |
| D24 | **Recorded is built first**; edge-tts after it | user choice; Recorded needs no API, no new dependency |
| D25 | edge-tts is accepted **with its risk stated**: unofficial endpoint, no commercial grant, may break; ElevenLabs stays available per video; if it breaks, Azure F0 serves the same voices officially | the user chose it after the comparison |
| D26 | Not now: Azure, Google, OpenAI (shuts down 2027-01-06), offline TTS | not chosen; facts kept above |
| D27 | Recordings live apart from TTS clips (`takes` per cue) so switching engine never loses a take; an Engine protocol is introduced only when the 2nd TTS engine (edge-tts) arrives | Recorded synthesises nothing; D12: no abstraction for one consumer |

**Answered 2026-12-17 11:03:** Q1-Q5 accepted as proposed (per video; "script changed" keeps the take; clean Off by
default; picture plays muted while recording; no auto-stop). Q6: no fixed mic - the panel offers a **Mic ▾ of the
dshow devices found** (`list_microphones`, ↻ to rescan), the user picks later; the choice is stored per machine in
settings.json (`voiceover_mic`), not in the spec (device names differ per PC); a saved mic that is gone shows
"<name> (not found)" and Rec explains it. Original proposals were: Q1 engine scope per video (like D21) - proposed yes; Q2 text edited
after recording -> take still used, marked "script changed" (not stale) - proposed yes; Q3 cleaning default Off until
the user has listened to Voice - Natural / Clean (never judged by ear) - proposed Off; Q4 picture plays (muted) while
recording - proposed on; Q5 no auto-stop at the slot end, only a live "x s of y s" readout - proposed; Q6 which mic
(the webcam mic was quiet, see [[screen-record]]).

## Plan - Recorded (R1-R3)

**R1 core** (`gui/core/vo_record.py` new, `core/voiceover.py` changes; stdlib + ffmpeg only)
- Spec v2 (`VO_VERSION` 2, v1 migrates: `engine` = "elevenlabs"): `engine` ("elevenlabs"|"recorded"|"edge"),
  `recording {clean ("off"|"natural"|"clean"), gain_db}` (mic in settings.json, Q6); per cue `takes [{id, file, duration, onset, speech_end,
  text_hash, created}]` (max ~10) + `take` (chosen id). `_sanitize_take` like `_sanitize_clip` (bare names only).
- Files: `<video base>.voiceover/rec/<cue id>-<take id>.flac` (raw `.rec.mka` while recording; leftovers recovered
  or removed on panel open, like screen_record's MKV recovery).
- `record_command(mic, out)` = `ffmpeg -f dshow -audio_buffer_size 50 -i audio=<mic> -ac 1 -ar 48000 -c:a flac
  <out>.rec.mka`; input spec injectable so tests use `-f lavfi` instead of a real mic.
- `TakeRecorder` start/stop ('q' on stdin, terminate fallback - ScreenRecorder pattern), `elapsed()`.
- `analyze_take(path)` -> onset / speech end / speech dB / noise dB from 50 ms levels (reuse `voice_clean.parse_levels`
  style); `finish_take(raw, out, onset, end, clean, gain)` -> trimmed (lead 0.05 s, tail 0.15 s), mono 48 k FLAC.
  The countdown pre-roll (~1 s of room tone) is the noise profile for "clean" (short takes have no pause otherwise).
  Needs an audio-only variant of `voice_clean.clean_voice` (today it writes AAC into a video) -> `build_graph` reused.
- Placement: speech onset sits at the cue start (same as TTS) - no dshow latency sync problem.
- Engine-aware: `clip_state` (recorded: none / ok / missing; "script changed" flag if Q2), `mix_plan` (take path;
  recorded cues may have empty text), `cue_rows` / `summary`, `generation_plan` (recorded cues never sent),
  calibration key `recorded|me` (takes teach the budget the user's own words/s), `preview_signature` unchanged.
- Tests: schema v1->v2 migration + round trip; take sanitize; state / mix_plan per engine; REAL ffmpeg: lavfi "voice"
  (noise + tone bursts) recorded through `TakeRecorder` with a lavfi input, stop via 'q', onset/end found +-50 ms,
  trimmed file length, clean graph runs; command shape for dshow; crash leftover recovery.

**R1 result (user: "Mulai R1", done 11:23; uncommitted; the code is the reference)**
- `core/voiceover.py` (1577 lines): `VO_VERSION` 2; `engine`, `recording {clean, gain_db}` (invalid values fall back to
  the default, like every number in the schema), cue `takes` (max `MAX_TAKES` 20, bare names, ids `tN`) + `take`. A v1
  file reads as engine "elevenlabs" with no warning. New helpers: `rate_key` (recorded -> `("recorded", "me")`),
  `spec_speed` (recorded = 1.0), `text_hash`, `rec_dir`, `chosen_take`, `script_changed`, `active_clip`, `clip_path`,
  `measured_seconds`, `REC_STATE_WORDS`, take helpers `next_take_id`, `take_file_name`, `can_add_take`, `with_take`
  (chooses the new take; full list -> ValueError, never deletes), `choosing_take`, `without_take` (-> file name to
  delete; the newest remaining take becomes chosen), `next_unrecorded` (wraps). Engine-aware: `clip_state` (recorded:
  none / ok / missing, never stale), `generation_plan` + `pending_chars` (recorded: nothing), `cue_budget` / `cue_row`
  (statuses "recorded [· script changed]" / "not recorded" / "take missing"; pending = still to record), `summary`
  ("N to record"), `validate` overlap, `mix_plan` (take paths in `rec/`; a take without text is still used).
- `widgets/cue_timeline.py` uses `spec_speed` + `measured_seconds`; `panels/voiceover.py` `_rate` uses `rate_key`
  (the only panel change in R1).
- `core/vo_record.py` (341 lines, new): `dshow_input`, `record_command` (mono 48 k FLAC in `.rec.mka`), `play_command`
  (**mpv `--no-video`, not ffplay: ffplay is not in vfast.spec** - deviation), `raw_path`, `take_path`, `leftovers`,
  `TakeRecorder` (start / `failure()` / `elapsed()` / stop with 'q'; stderr in `<raw>.log`, removed on success; closes
  stdin when ffmpeg ended by itself), `find_speech` (20 ms windows, threshold max(noise+10, peak-40) dB, gaps < 0.4 s
  merged, runs < 0.12 s dropped = key clicks), `level_advice` (no speech / too quiet < -35 dB / noisy gap < 20 dB -
  thresholds are guesses), `analyze_take`, `trim_window` (LEAD 0.05 / TAIL 0.15 s), `finish_command` (clean over the
  whole raw so the countdown room tone is the profile; trim as output option), `make_take` (clean falls back to Off
  with a log line when RNNoise hears no speech; raw removed only after the take exists).
- Tests `tests/test_vo_record.py` (28): spec v2 + migration + newer refused, takes sanitize, states / rows / summary /
  mix / overlap per engine, take helpers, find_speech + advice, command shapes, leftovers; REAL ffmpeg: a lavfi "mic"
  (-re) recorded through `TakeRecorder`, stopped with 'q' after 4.8 s, onset 1.0 / end 4.0 found within 60 ms, take
  3.2 s, rendered onto a 12 s video with speech at 5.05 s; bad input -> `failure()` + RecordError; silent take refused
  with the raw kept. **Full suite 356 OK** (300 s).
- Seen during the suite (panel tests, also when run alone): "Exception in Tkinter callback" - `_on_tree_select` ->
  `_load_editor` on an already destroyed entry (a Treeview select event after the panel is destroyed). Tests still OK.
  Looks unrelated to R1 (no changed code in that path), NOT verified against the pre-R1 code.
- NOT verified: a real microphone (dshow), real speech through `find_speech` thresholds, Clean on a real voice take.

**R2 panel** (`panels/voiceover.py`)
- "Voice for this video": Source ▾ ElevenLabs / Recorded (my voice) (edge-tts added in E3). Recorded shows Mic ▾
  (`list_microphones`, off-thread, cached) + Clean ▾ + Gain ▾ instead of voice / model / speed.
- Editor: the cue's Generate button becomes **⏺ Rec** (-> ■ Stop); countdown 3-2-1 (recording already running),
  live "4.2 s of 6.8 s" readout (colour + words, D19), optional picture playback from the cue start (muted).
  Takes row: "Take 2 of 3" ◀ ▶, ▶ play take alone (bundled `ffplay -nodisp -autoexit`), ✕ delete take.
  After a take: speech / noise level line with `voice_clean.assess` wording ("too quiet" etc.).
- Bottom bar for Recorded: "Record next" (next cue without a take) instead of Generate changed; Render unchanged.
- Keys: R = record / stop (ignored while typing), Ctrl+Up/Down as now. Recording = `session.running` (video switch
  blocked); leaving the panel stops and keeps the take. Worker threads -> `self._jobs` as today.
- Tests: panel with a fake recorder (lavfi), states, take switching, preview rebuild with takes, render with takes.

**R2 result (user: "Mulai R2", done 11:35; uncommitted; the code is the reference)**
- `panels/voiceover.py` (1789 lines): "Voice for this video:" now = Source ▾ (ElevenLabs / Recorded (my voice)) +
  Hear original on one row; below it either the ElevenLabs block (voice ↻ / model / speed) or the Recorded block:
  Mic ▾ + ↻ (`list_microphones` off-thread; choice in settings `voiceover_mic`, a missing one shows "(not found)" and
  Rec refuses with a log line; the first mic found is saved when none was), Clean ▾ Off / Voice - Natural / Voice -
  Clean, Gain ▾ +0..24 dB (both in the spec's `recording`), "Play the picture while recording (muted)" (settings
  `voiceover_rec_picture`, default on). The cue button is "⏺ Rec" / "■ Stop"; the bottom button "Record next"
  (`next_unrecorded`). Key **R** = record / stop (not while typing).
- Rec: recorder starts at once, countdown 3-2-1 (600 ms each, recorded = room tone), mpv muted, then the slot of the
  RECORDED cue plays via RangeNav (Q4) and a live "● REC x s of y s" line (red "over the slot"); Stop -> worker:
  `recorder.stop()` + `make_take` -> job `("take", gen, cue, take, levels, err)` -> `with_take` by id, words/s
  calibrated on `("recorded","me")`, `level_advice` shown in amber. `failure()` polled each 100 ms tick -> "Recording
  failed" + unlocked. Busy kind "record" locks video / source / mic / clean / gain / take buttons / Render / Spec.
  Take ids skip any existing file name (a deleted cue's old files are never overwritten).
- Takes row (Recorded only): "Take n of m · x s [· file missing | · script changed]", ◁ ▷ choose, ▶ / ■ plays the take
  alone in a separate mpv `--no-video` process, ✕ deletes (confirm, file removed, newest remaining chosen).
- Leaving the panel while recording: ffmpeg stopped in a thread, the raw stays; opening that video again finishes
  every leftover of an existing cue into a take (`_recover_leftovers`, busy until the last one), others are logged.
- Fixed in passing: `_on_tree_select` catches TclError (the teardown "Exception in Tkinter callback").
- Tests `tests/test_voiceover_rec_panel.py` (10, real App, dshow replaced by the lavfi "mic", real ffmpeg capture):
  source swap + labels + saved engine, mic listed / remembered / not-found blocks Rec, clean + gain in spec, full record
  via the R key (busy states, countdown, REC line, take t1 attached, calibration, mix plan, preview signature), failing
  mic unlocks, takes choose / play (mocked Popen) / delete, script changed, Record next, leftover recovery on reopen.
- **Full suite 366 OK** (388 s), no "Exception in Tkinter callback" any more; the REC-line layout fix came after it,
  the 38 recorded tests were re-run on the final code (OK).
- Screenshots 960x680 (editor, recording state, settings scrolled) and 760x520 checked (scratchpad `shot_rec.py`).
- NOT verified: real microphone, real mouse/keys, hearing a take, picture playback during a real recording, Clean on a
  real voice, closing vfast mid-recording.

**R3 first user test (2026-12-17 11:50)**: user: "rekaman berhasil" - a real take exists
(`D:\dosenberarti\arti-framework\record_261211\recording_2026-12-11_093059_cut.voiceover\rec\c1-t1.flac`, engine
recorded). ElevenLabs "cannot run" for the user: that spec's voice is **Rangga `l1Fj...` (a Voice Library voice)**,
which the Free plan cannot use via the API (pricing/api FAQ, see Findings); the premade George call in phase 4b DID
work on Free. The exact error text was not seen (vfast keeps no log file). Free is non-commercial anyway.

**R3 verification**: headless + screenshots 960x680 / 760x520; then the USER: real mic, real clicks, listening to
takes, cleaned vs raw, render. Known risk: the synced preview rebuild is ~15 s on a 55-min lesson, so it lags behind
each new take (▶ take via ffplay is instant); a per-chunk rebuild is a later optimisation.

## Plan - edge-tts (E1-E3, after R3)
- E1: Engine protocol (`synthesize -> Synthesis`, `voices`, `cache_fields`, caps: alignment / stitching / speed range /
  max chars / key); ElevenLabs moved behind it (`core/voiceover.py` re-exports, existing tests stay green);
  `cue_hash` and calibration keys gain `engine`.
- E2: `edge_tts` engine: dependency in `requirements.txt`, WordBoundary -> `speech_end`, `rate` from the speed menu,
  id-ID voices (list needs network, cached), asyncio run inside the worker thread; frozen-exe build check (aiohttp
  C extensions, LGPL notice) - see [[packaging]]; a 403 / closed-connection error explains the risk (D25).
- E3: Source ▾ gains edge-tts; one live call only with the user's OK.

Phases 5-7 of [[voiceover-panel]] are engine-neutral and unchanged; their order relative to R/E is to be confirmed.

## Change log
- 2026-12-17 11:51: Session end; no new facts beyond the R3 first-test note.
- 2026-12-17 11:50: R3 first user test: recording works; ElevenLabs fails with Rangga on Free (library voice), decision pending.
- 2026-12-17 11:35: R2 done (panel Source/Mic/Clean/Gain, ⏺ Rec + countdown + picture, takes row, Record next, R key, leftover recovery, 10 panel tests); tree-select TclError fixed.
- 2026-12-17 11:23: R1 done (spec v2 + takes, engine-aware core, core/vo_record.py, 28 tests, suite 356 OK); mpv instead of ffplay for ▶ take; Tk callback error noted.
- 2026-12-17 11:03: Q1-Q6 answered (Q6 = Mic ▾ of found devices, stored per machine); storage layout confirmed as per-video folder beside the video.
- 2026-12-17 10:57: Created: source comparison (official pages, 2026-12-17), user choice D23-D27, plan R1-R3 / E1-E3, open questions Q1-Q6.
