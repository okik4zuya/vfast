---
name: screen-record
description: Screen Record (gui/core/screen_record.py) — A/V sync fix, crash-safe MKV->MP4, quiet webcam-mic diagnosis, Mic boost + experimental Normalize (failed live, default off); what is verified vs not
metadata:
  type: project
  tier: T1
  created: 2026-11-04 07:25
  updated: 2026-12-03 10:41
---

# Screen Record: sync fix + crash safety

ffmpeg gdigrab (desktop) + dshow (mic) -> libx264/aac. Start/Stop wrapper `ScreenRecorder` in `gui/core/screen_record.py`; panel in `gui/panels/screen_record.py`.

## Sync / black start (user confirmed fixed, 2026-11-03)
Symptom: ~5 s black at the start, audio out of sync. Cause (inferred, never measured): two inputs opened one after the other with separate clocks (dshow mic takes seconds to init), no shared time base, small input queues, stderr thrown away. Fix: `-use_wallclock_as_timestamps 1 -thread_queue_size 1024` on both inputs, `-fps_mode cfr -r 30`, `-af aresample=async=1:first_pts=0`.
ffmpeg's stderr now goes to `<name>.ffmpeg.log` next to the recording — look there for "dropping frames" / "real-time buffer" if sync ever breaks again (then: lower fps, `-preset ultrafast`, or ddagrab + h264_nvenc).

## Crash safety (implemented, NOT tested by the user)
Why: a plain MP4 writes its index (`moov`) only at the end, so a power loss / BSOD / kill after 2 h leaves an unplayable file.
- Records to `<name>.rec.mkv` (playable up to the last written data), then `remux_to_mp4()` stream-copies to `<name>.mp4` (`-c copy -movflags +faststart`) on Stop; the MKV is deleted only if the remux succeeded.
- `recover_unfinished(folder, exclude=)` remuxes leftover `*.rec.mkv` (name collision -> `_recovered.mp4`); the panel runs it when opened and on Start, excluding the file being recorded.
- Stop waits up to 30 s (was 5) for ffmpeg to finish.
Not covered: the last few seconds before a power cut; GUI killed while ffmpeg keeps running (orphan ffmpeg, never checked); disk full / mic unplugged (ffmpeg exits, MKV recoverable).

## Quiet / "missing" audio diagnosis + mic boost (2026-12-03)
User reported parts of a 33-min recording with no sound. Measured (silencedetect, per-second RMS, ffmpeg log) on `recording_2026-12-03_081634.mp4`: **not a code bug** — no dshow warnings, A/V duration matched, almost no digital silence. Cause: mic `Microphone (Web Camera)` is very quiet (mean -41.6 dB, speech ~-30..-35 dB RMS, noise floor ~-60 dB) and its driver gates between words (~1 s gaps). Words cut by the driver gate cannot be recovered.
- `build_audio_filter(gain_db, normalize)` in `core/screen_record.py`; `start(..., gain_db=0, normalize=False)`. `GAIN_CHOICES_DB = [0,6,12,18,24]`. UI in both `gui/recorder.py` and `gui/panels/screen_record.py`: Mic boost menu (default Off) + "Normalize (experimental)" checkbox (default **off**), prefs `recorder_gain` / `recorder_normalize`, locked while recording. Boost alone = `volume` + `alimiter` (noise rises by exactly the boost).
- **Normalize chain** = `highpass=80, afftdn=nr=20:nf=-55:tn=1, agate=threshold=0.008:range=0.05:ratio=2, acompressor=...makeup=4, volume=14dB, alimiter=0.95` (+ `gain_db`). Offline on the 33-min file it looked great (speech +23.6 dB, floor +3.7 dB) — **but it failed live**: the user's next test clips had a floor of -46 dB (not -61), above the fixed gate threshold, so the gate stayed open and noise came out ~+26..30 dB ("noise very loud though boost was off"). Root design flaw: fixed thresholds tuned to one mic level; no tested chain was safe at both -61 and -46 dB floors. Hence default off + "experimental"; first release also had a hidden +14 dB makeup the user didn't expect (the old pref key `recorder_norm` was renamed so the stale "on" isn't inherited).
- **Do NOT use `dynaudnorm` for this**: (`dynaudnorm ... t=0.01`) raised the noise floor ~30 dB between words despite the threshold (silent -60.9 -> -31.3 dB). Found only by comparing silent seconds of original vs re-render — always check floor gain, not just speech gain.
- Fixed-gain-only (`volume=12dB`) lifts speech and floor equally (SNR gain 0).
- Re-rendered the user's file as `..._boost.mp4` (next to the original in `D:\dosenberarti\arti-framework\record_261203\`).
- My advice to raise Windows input volume / **Microphone Boost** likely made things worse: after it, the floor went -61 -> -46 dB and consonant-band SNR (1-2 kHz) fell 13.9 -> 3.2 dB. On a webcam mic, Microphone Boost raises preamp noise more than voice — advise Boost 0, input volume high, Audio Enhancements off, mic closer / headset.
- Post-recording clean-up moved to the Denoise panel presets — see [[denoise-voice-presets]] (the user found every voice-rewriting filter "robotic/watery" or "messy").
- **Unverified:** live recording with Normalize off + boost (not re-tested by the user); built recorder exe does not contain any of this.

## Open
See [[todo-list]]: real-microphone test, kill-test (`taskkill /f /im ffmpeg.exe` then reopen the panel), orphan-ffmpeg check.

## Change log
- 2026-12-03 10:41: Normalize failed live (floor -46 dB opened the fixed gate, noise +30 dB) -> default off, "experimental", pref key renamed; Mic Boost advice backfired; clean-up moved to [[denoise-voice-presets]].
- 2026-12-03 09:19: Added quiet-mic diagnosis, mic boost/Normalize chain (dynaudnorm rejected), re-render of the user's file.
- 2026-11-04 07:25: Created. Sync fix (user-confirmed) and MKV->MP4 crash safety + recovery (untested by user).
