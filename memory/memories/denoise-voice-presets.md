---
name: denoise-voice-presets
description: Denoise panel Voice presets (core/voice_clean.py) - why RNNoise only drives a look-ahead gate, analysis card + consonant-band status, what the user rejected by ear, measurement traps
metadata:
  type: project
  tier: T1
  created: 2026-12-03 10:41
  updated: 2026-12-03 10:41
---

# Denoise: Voice presets + analysis card

Context: the user records screencasts with `Microphone (Web Camera)`; noise between words, quiet
speech. See [[screen-record]] for the mic diagnosis. Code: `gui/core/voice_clean.py`,
`gui/panels/denoise.py`, tests `gui/tests/test_voice_clean.py` (12). Uncommitted as of 2026-12-03.

## What the user judged BY EAR (the deciding facts - numbers alone misled me repeatedly)
- RNNoise (`arnndn`) on the voice at 70/85/100%, with or without gate: **"robotic / watery"**. Even
  my lookahead-gate versions were "messy" - the damage is RNNoise rewriting the voice, not the gate.
- Plain `agate` (5 ms attack, no look-ahead) chopped word onsets (2.5% of 5 ms speech frames cut).
- Gate driven by RNNoise but applied to the ORIGINAL voice, on clip 093011: still "messy" - that
  clip's consonants were buried (1-2 kHz only ~3 dB over noise), so no processing helped.
- Tuned `afftdn` (noise profile + gain_smooth + band split) on 093011: only -2..-2.7 dB on pause
  noise - its noise was bursty/non-stationary in 500-1000 Hz (the speech band). Not offered alone.
- Neither preset's output has been listened to by the user yet.

## Design (both presets)
- RNNoise output is only the **sidechain detector** for `sidechaingate` (plain `agate` has no
  sidechain input in this ffmpeg). Main audio delayed 40 ms (`adelay=delays=40:all=1`), detector
  not, then `atrim=start=0.04` -> 40 ms look-ahead, no A/V shift. Threshold 0.005 on the clean
  detector is independent of mic level (the fixed-threshold flaw that sank Normalize).
- `natural`: main = original voice, untouched. `clean`: main = `afftdn nr=12 gs=20` with a noise
  profile learned from a silent stretch that is **prepended** (2nd ffmpeg input with -ss/-t,
  `concat`, `asendcmd sn start/stop`, then trimmed off) so the whole file uses the profile.
- Gate depth (pause noise): light 0.3 (-10 dB) / medium 0.15 (-16) / deep 0.03 (-30); pref
  `denoise_gate`. Boost: Auto (speech energy-mean -> -16 dB, clamp 0..18) or fixed; `alimiter 0.95`.
- Prefs: `denoise_mode` (default natural), `denoise_boost` (Auto), `denoise_gate` (medium).

## Analysis card (auto on panel open / video change)
- One ffmpeg pass, 0.1 s windows: original level, RNNoise level, >1 kHz level (`highpass` x2).
  Long files: first 180 s only (full 33-min file took 106 s; 3 min ~6 s).
- Status from the **consonant band (>1 kHz) speech-vs-noise gap**, not the overall gap: overall
  was 21.8 (101137, OK) vs 19.6 dB (093011, muffled) - indistinguishable; consonant gap 12.2 vs 7.7.
  Good >= 11, Low < 9 (or overall < 12), else Fair. **Only 3 recordings behind these thresholds.**
- "No speech": RNNoise removes > 15 dB from the loudest half -> presets blocked (Run disabled).
  Real case: `recording_2026-11-25_150256.mp4` (wrong file sent): RNNoise removed 46-47 dB at any
  input gain; pitch median 378 Hz, nothing in 80-250 Hz -> music/speaker sound. Mix 70% there only
  made it ~10 dB quieter (30% dry).
- Cache is module-level (panels are destroyed on tab switch), keyed (path, mtime, size). Workers
  never call Tk: a 250 ms `_poll_analysis` redraws the card and finishes a Run (thread->`after`
  calls fail when no mainloop runs, e.g. in headless tests).

## Measurement traps (cost me wrong conclusions this session)
- `-ac 1` downmix in a filter_complex output vs a plain `-af` conversion differed by exactly 3 dB
  -> fake "-3 dB gate loss". Check with best-gain SNR before blaming a filter.
- Re-encoded AAC MP4s lag the source by 239 samples (~5 ms) -> fake "8% of frames cut" in 5 ms
  frame metrics. Align (cross-correlate) first.
- A "speech mask" from a 85%-mix output counts leftover noise as speech -> fake 7% cut.
- Always report pause-floor change, not just speech gain (see dynaudnorm in [[screen-record]]).

## Also this session
- Frozen exe had no RNNoise model: `gui/vfast.spec` never bundled `bin/models/rnnoise-general.rnnn`
  (dev worked) -> fixed, plus a clear log message in `core/audio.py` when the model is missing
  - see [[packaging]].
- Listening files left by the user's request in `D:\dosenberarti\arti-framework\record_261203\`
  (`*_boost*`, `*_gate*`, `*_rnn*`, `*_utuh_*`, `*_asli_gate*`, `*_fft_gate*`); two from the wrong
  file in `D:\dosenberarti\arti-framework\recording_2026-11-25_150256_rnn{100,70}_gate.mp4`
  (deletion offered, not confirmed).

## Open
Preview 10 s A/B (wireframe 3), batch mode (4), "clean voice after Stop" in the recorder (5) -
ASCII wireframes were agreed; 1+2 built. See `todo-list.md`.

## Change log
- 2026-12-03 10:41: Created. Presets natural/clean, analysis card, gate depth, ear-tested findings.
