---
name: screen-record
description: Screen Record panel (gui/core/screen_record.py) — A/V sync + black-start fix, crash-safe MKV recording with MP4 remux and recovery; what is verified vs not
metadata:
  type: project
  tier: T1
  created: 2026-11-04 07:25
  updated: 2026-11-04 07:25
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

## Open
See [[todo-list]]: real-microphone test, kill-test (`taskkill /f /im ffmpeg.exe` then reopen the panel), orphan-ffmpeg check.

## Change log
- 2026-11-04 07:25: Created. Sync fix (user-confirmed) and MKV->MP4 crash safety + recovery (untested by user).
