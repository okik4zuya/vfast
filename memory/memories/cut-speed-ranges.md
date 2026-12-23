---
name: cut-speed-ranges
description: Speed-up ranges in the Cut panel — PHASES 1-2 DONE (engine, spec v2, UI, on-video badge + Simulate via mpv Lua; verified with real mpv, not click-tested); phases 3-4 still plan: add "speed-up ranges" to the Cut panel (one render pass) + on-video status badge and final-result simulation (mpv Lua) + auto-mark of silent dark-screen stretches + split at source time
metadata:
  type: project
  tier: T1
  created: 2026-12-09 12:12
  updated: 2026-12-23 06:07
---

# Cut panel: speed-up ranges, auto-mark, split-at

## Status (2026-12-09 12:39)
- **Phase 1 DONE** (uncommitted): engine, spec v2, widgets, Cut panel UI. 143 tests pass (33 new); headless Tk + screenshots OK.
  NOT click-tested with real mpv/mouse by the user; Run on the real 54:57 file not done yet.
- Phase 2 (badge + Simulate Lua): DONE, see the Phase 2 section. Phases 3 (Auto-mark), 4 (split-at): NOT started. Waiting for the user before each.
- What Phase 1 added: `core/cut.py` (`plan_segments`, `build_filter`, `atempo_chain`, `cut_speed_media`, `parse_ranges/merge_ranges/subtract_ranges`,
  `Seg`), `core/media.py` `audio_params`, `core/segspec.py` v2, `SegmentRowList(add_label, noun, clear_selection)`, `Timeline` fast layer
  (`set_fast_ranges`, `set_active(i, layer)`, `on_change_layer`), `core/range_nav.py` speed phases + `RangeNav.preview(speed=)`,
  `panels/cut.py` ("Cut & Speed": 2nd list, Speed menu 2x-8x, Audio Mute/Keep), tests `test_cut_speed.py`, additions to `test_segspec.py`, `test_range_nav.py`.
- **Corrections to this plan found in the real code** (the code wins):
  1. `core.media.video_fps()` already existed -> only `audio_params()` (rate + mono/stereo) was added.
  2. `CUT` and `TRIM` shared one `SPEC_VERSION`; now `CUT_VERSION = 2` and Trim stays 1 (an old app must refuse a Cut v2 file; Trim files unaffected).
  3. Overlay does NOT use `SegmentRowList`/`Timeline`; only Trim does (Timeline single mode + bulk list). Regression scope = Trim.
  4. The Remove list always has one default row (0 -> 5 s) that `_run` used to treat as a real range.
- **Decisions made with the user in session 2026-12-09:** (A) the Speed-up list starts EMPTY (no default row; "+ Add speed-up" then starts after the
  last speed row). (B) On Run, if there are usable speed-up rows and the Remove list is only the untouched default row, that row is ignored
  (`panels/cut.py _run`); without speed rows the old behaviour (default row passed to cut_media) is unchanged.
- Other facts: `cut_speed_media` delegates to `cut_media` when no fast row survives clipping (golden test compares the Popen command);
  factor must be 1.25-8 (checked in `validate_cut` as `bad_factor` only when fast rows exist, and in the engine); fast-row ▶ previews at the
  chosen speed, audio NOT muted in the preview (hint says so); all filter graph goes on the command line (500 rows x ~200 chars could hit the
  Windows 32k limit - use `-filter_complex_script` if a real job ever has 100+ segments).
- Real-ffmpeg test (testsrc2+sine 60 s, remove [10,20], fast [30,50] 3x): duration 60-10-20+20/3 within 0.2 s, A/V within 0.1 s, 25 fps kept,
  44100 Hz kept, muted part < -60 dB, Keep part audible.
- Not verified yet: real mpv playback of a ▶ speed preview (only fakes), spec Save/Load dialogs, a render of the real 54:57 file.

## Phase 2 (done 2026-12-09 12:56)
- **Files:** `assets/mpv/vfast_ranges.lua` (new), `core/paths.mpv_script_path()`, `core/cut.ranges_payload()`, `widgets/mpv_embed.py` (`--script`, `set_ranges`,
  `set_simulate`, `log`), `core/range_nav.py` (`on_end` / `RangeNav(on_preview_end=)` / `.previewing`), `panels/cut.py` (Simulate checkbox, push,
  suspend/resume), `vfast.spec` (datas), `core/mpv_ipc.py` (skips mpv's broadcast event lines when waiting for a reply - was a latent bug: the first
  line read could be `{"event":"seek"}` instead of the answer), tests `tests/test_mpv_ranges.py` (11, REAL bin/mpv.exe, --vo=null, ~40 s) + payload/on_end tests.
- **Deviations from the plan (the code wins):**
  1. ONE message `vfast-state` (segs + total + factor + audio + sim + rev), not `vfast-ranges` + `vfast-sim`: ranges and the sim flag cannot disagree.
  2. The payload is the render's plan itself (`segs` = keep/fast from `plan_segments`); Lua treats everything NOT covered by a segment as REMOVED, so it never
     recomputes ranges (a < 1-frame segment dropped by the plan is a gap in both render and badge).
  3. Acknowledgement: Lua publishes `user-data/vfast/rev`; `MpvEmbed._push_state` re-sends every 0.3 s (max ~7 s) until it reads its rev back (the script may not be
     loaded yet when the IPC pipe opens). Status is published as `user-data/vfast/status`. If never acked: one log line "[mpv] range script did not respond".
  4. `installer.nsi` needs NO change: the installer ships the onefile `dist\vfast.exe`; the Lua is bundled by `vfast.spec` datas (assets/mpv -> assets/mpv). NOT verified in a
     frozen build (no rebuild done).
  5. Tags sit bottom-right (badge) / bottom-left (FINAL PREVIEW), above the OSC bar, sized from the real OSD size (`mp.get_osd_size`, re-rendered on osd-width/height):
     the top-left belongs to mpv's own clock (`--osd-level=3`), which collided with the first design; a fixed 1280x720 overlay space stretched text on vertical video.
  6. Lua file: ASS tags are written with `@` in place of a backslash and converted at runtime (backslashes got mangled by the editing tools); newline = `string.char(10)`.
- **Behaviour:** badge only on Remove (red `REMOVED`) / Speed-up (green `SPEED-UP x3[, MUTED]`), nothing when Normal. Simulate (checkbox "Simulate result (skip removed, speed up)",
  setting `cut_simulate`, default off): natural playback entering a removed gap -> immediate `seek` to the gap end; arrival by a seek -> 0.15 s debounce, never while paused
  (paused scrub stays, jumps on resume); fast -> `speed=factor` (+ `mute` unless audio=keep), the user's own speed/mute restored; user's own mute=yes left alone.
  ▶ row preview turns simulate off for its duration (`_suspend_sim/_resume_sim`, via `RangePreview.on_end`).
- **Decision to flag:** the badge/simulation use the same `_effective_rows` as Run, so on a fresh video whose Remove list is still the untouched default row (0-5 s) and
  no speed rows exist, 0-5 s IS flagged REMOVED (that is what Run Cut would remove: old behaviour kept). Making the default row not count at all would change Run - ask the user.
- **Verified (real mpv):** 11 tests: no removed frame sampled in sim, speed 3 / mute only inside fast and restored, keep-audio, own mute preserved, paused seek stays then jumps on
  resume, sim off restores but keeps the badge, factor change re-applies, status removed/fast/normal without sim (playback untouched), head/tail removed, 500-segment state accepted,
  retry-until-ack. Panel run (real embedded mpv, scratchpad script): state acked through `MpvEmbed`, status at 10/40/70 s, sim via the real checkbox var, ▶ preview suspends/resumes
  sim, Reset spec, vertical video, video switch re-sends; screenshots of every badge state incl. 9:16 capped preview. Missing script -> mpv still starts, one log line.
- **Not verified:** frozen exe (script bundling), a real user click-through, exact-seek stutter on a long-GOP real recording (plan's known limit), the real 54:57 file.

(Original plan below; Phase 1 sections 1a-1f were implemented as written except the points above.)

Written from a planning session in another project (ARTi Courses) after reading `gui/panels/cut.py`,
`core/cut.py`, `core/segspec.py`, `core/sidecar.py`, `core/range_nav.py`, `widgets/segment_row_list.py`,
`widgets/timeline.py`, [[cut-trim-spec]], [[effects-panel]]. Implement in a vfast session; read those first.

## Why
Course screen recordings contain long VS Code stretches (dark UI, Claude working, user silent). The user wants
them played at ~3x, the talking parts untouched, and the unwanted bits removed — **in the same pass as Cut**,
no intermediate files. First real job: `D:\dosenberarti\arti-framework\record_261209\recording_2026-12-09_095347_cut.mp4`
(54:57, 1366x768, 30 fps, AAC 44.1k stereo), lesson boundary at source time **33:25.333**; two outputs wanted.

## Decisions (all confirmed by the user in chat except where marked)
- Lives in the **Cut panel** (new "Speed-up ranges" list under "Remove ranges"), not a new panel.
- **Refinement of the chat idea "per-row mode":** two separate `SegmentRowList` instances (Remove / Speed-up) with
  ONE global factor + ONE audio choice, not a per-row type dropdown. Reason: `SegmentRowList` is shared by Trim bulk
  and Overlay, and a per-row type/factor would force changes there and a triple format in the spec. Per-row factor
  can be a later step. (Flag this to the user when implementing; ask only if they object.)
- All times refer to the **source timeline** (as today). Remove and Speed-up never shift each other's coordinates.
- Overlap rule: **Remove wins** over Speed-up; overlapping Speed-up rows are merged; both reported in the banner,
  never silently "fixed" (same philosophy as `segspec`).
- Audio in sped-up parts: **mute by default** (option "Keep" = `atempo` chain, pitch unchanged). Narration is not
  expected inside speed-up parts.
- Auto-mark produces **editable suggestions** (fills the Speed-up rows), never a final decision.
- **On-video status badge** (user request, confirmed): text drawn INSIDE the mpv video (not a Tk widget — a Tk widget cannot sit on top of the embedded mpv HWND), all text in **English**. Shown only while the playhead is inside a Remove or Speed-up range; **Normal shows nothing**.
- **Both playback modes** (user request, confirmed; the user had planned the simulation before): (1) *Normal* playback = plain mpv, badge only; (2) *Simulate result* = a toggle that skips Remove ranges and plays Speed-up ranges at the chosen factor, i.e. what the render will produce.
- Order of phases: 1 engine/spec/UI -> 2 badge + simulate (mpv Lua) -> 3 Auto-mark -> 4 split-at. They are independent enough to swap if the user prefers.
- Open (default if unanswered): none.

## Phase 1 — engine + spec + UI (the core)

### 1a. `core/cut.py` (or new `core/cutspeed.py` imported by it) — keep `cut_media` behaviour byte-identical when no speed ranges
- `parse_time` stays the single parser.
- Pure `plan_segments(remove, fast, total) -> list[Seg(start, end, kind)]`, kind in `keep|fast`, sorted, no overlap:
  parse rows (drop empty/bad as `cut_media` does), clip to `[0, total]`, merge overlapping fast rows, subtract remove rows
  from fast rows, subtract remove rows from the timeline, drop segments < 1 frame (1/fps, use 0.04 s).
- `build_filter(plan, has_audio, factor, audio_mode, fps) -> str`: one `filter_complex`, same style as today:
  - keep: `[0:v]trim=s:e,setpts=PTS-STARTPTS` / `[0:a]atrim=s:e,asetpts=PTS-STARTPTS`
  - fast video: `trim,setpts=(PTS-STARTPTS)/F,fps=<src fps>` — **the `fps=` is required**, otherwise `setpts/F` leaves
    F-times-denser frames and the concat output fps/timestamps go wrong. Apply the same `fps=` to keep segments too so
    `concat` inputs are uniform.
  - fast audio, mute: `atrim,asetpts,atempo-chain,volume=0` (NOT `anullsrc`: keeps length exactly consistent and avoids
    sample-format mismatch in concat). keep: `atempo-chain` only.
  - `atempo` chain: split F into factors <= 2.0 (3 -> `atempo=2.0,atempo=1.5`); do not depend on the ffmpeg build's limit.
  - audio of every segment ends with `aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo` (use the source's
    rate/layout from probe) so concat is happy.
  - then `concat=n=N:v=1:a=1`.
- `cut_speed_media(input, remove, fast, factor, audio_mode, total, output, log, preset, crf, splits=())` -> bool.
  Same Popen/log/CREATE_NO_WINDOW pattern as `cut_media`. When `fast` is empty and no splits, delegate to `cut_media`.
- Need source fps and sample rate: extend `core/media.py` probe (it already runs ffprobe; check what `MediaFile` has) —
  add `fps` (parsed from `r_frame_rate` rational) and `audio_rate` if missing. Default fps 30 if unreadable.
- Many segments (50+) in one filter graph: known to work for trim+concat from one input, but watch memory/time on a long
  file. Fallback if it misbehaves: render each plan segment to a temp file and join (re-encode anyway because of speed).
  Do not build the fallback unless a real run needs it.

### 1b. `core/segspec.py` — spec v2, backwards compatible
- `CUT` schema: `version` 1 -> 2. New keys: `fast` (list of [start,end]), `fast_factor` (str/number, default "3"),
  `fast_audio` ("mute"|"keep", default "mute"). (Phase 4 adds `splits`: list of time strings.)
- `sanitize_cut` accepts version 1 files (missing keys -> defaults) and 2; unknown newer version still refused by
  `sidecar.read_file` ("lebih baru dari aplikasi") — that is the point of the bump: an OLD app must refuse a v2 file
  instead of re-saving it without `fast`.
- `editable` adds the new keys; `is_default_cut` must also check `fast`/`splits` or the sidecar is deleted by mistake.
- `validate_cut` additions (new `Issue.kind`s, Indonesian messages like the existing ones): `bad_time`/`bad_range`/
  `range_out_of_range` for fast rows (reuse `_check_row` with label "Percepat"), `fast_overlap` (two fast rows overlap ->
  merged), `fast_inside_remove` (fast row fully removed -> has no effect), `bad_factor` (outside 1.25-8).
- `write_file` runs `schema.sanitize` first — make sure the new keys survive it (test!).
- `MAX_ROWS` applies per list.

### 1c. `widgets/segment_row_list.py` — minimal, defaults keep Trim/Overlay unchanged
- Optional ctor args `add_label="+ Add range"`, `noun="range"` (used in the add button and the delete-confirm text).
- `clear_selection()` (drop `selected_index`, remove the blue border on all rows) so only one of the two lists shows a
  selected row.

### 1d. `widgets/timeline.py`
- Second, independent layer: `set_fast_ranges(ranges, active_index)`; colours: `FAST = "#16a34a"`, active fast `"#4ade80"`.
  Only the active list's active row has draggable handles (`_on_press/_on_drag` need to know which layer is active:
  add `active_layer: "remove"|"fast"`, `set_active(index, layer=None)`; `on_change(idx, s, e)` gains the layer —
  keep the existing signature working for Trim/Overlay by adding a separate optional `on_change_layer`, or add the layer
  as a trailing optional arg; do not break `mode="single"`).
- Legend line under the track ("red = removed, green = speed-up") only in multi mode when fast layer is used.

### 1e. `panels/cut.py`
- Title "Cut & Speed". Under Remove list: label "Speed-up ranges:", second `SegmentRowList(add_label="+ Add speed-up", noun="speed-up range", ...)`
  wired to the same capture/goto/preview handlers but with its own callbacks carrying the list identity.
- Controls: "Speed" option menu (2x, 3x, 4x, 6x, 8x; default 3x), "Audio in speed-up" radio (Mute / Keep).
- `_persist` / `_sync_widgets` / `_reset_spec` / spec save-load: extend to the new keys. Keep the rule "a lone row still
  showing the default range is not worth saving" for BOTH lists. `_range_after` default row for the fast list starts after
  the last fast row.
- `_run`: allow Run when remove OR fast rows exist (today it refuses with no remove rows); output default
  `<base>_cut<ext>` (keep). Call `cut_speed_media`.
- Preview of a speed-up row (▶): see 1f.
- Right pane is only ~345 px wide and already scrollable: new widgets must not need more width.

### 1f. `core/range_nav.py` + `widgets/mpv_embed.py` — preview at speed
- `RangePreview.start(phases)` phases become `(from, until[, speed])`; set mpv `speed` for the phase (MpvEmbed already
  has `set_speed`), restore 1.0 on finish/cancel/stop. The landing/stall detection polls `time-pos`, which advances
  faster at speed — thresholds `_LAND_AFTER`, `_STALL_POLLS` need a check at 3x. Mute during a muted-fast preview if
  `set_filters`/`af` allows; otherwise accept audible chipmunk preview and say so in the hint.
- `RangeNav.preview(..., speed=None)`; Remove rows keep the `join` behaviour.

## Phase 2 — On-video status badge + "Simulate result" (one mpv Lua script does both)

### Why Lua, not Python polling
The IPC in `core/mpv_ipc.py` is one-shot (open pipe, one command, read one reply, close) and there is no event stream.
Polling `time-pos` from Python every 50-100 ms would (a) overshoot every boundary by up to a poll interval — removed
frames would flash and the speed change would come late — and (b) open a pipe 10-20x per second. An mpv Lua script runs
*inside* mpv and observes `time-pos` per displayed frame, so a jump or speed change happens within a frame, with zero IPC
traffic. Verified facts: bundled `bin/mpv.exe` is v0.41.0 (Lua is built in — `osc.lua` already runs; the `osd-overlay`
command and `mp.create_osd_overlay` exist); `MpvEmbed.load` already passes `--osd-level=3` and `--script-opts`.

### The script: new `assets/mpv/vfast_ranges.lua` (name free to change)
- Loaded with `--script=<path>` in `MpvEmbed.load` (VideoPane is shared by Cut, Trim, Overlay). With no ranges sent it
  does nothing, so Trim/Overlay are unaffected.
- State arrives via `script-message` from Python (JSON in ONE string argument; send with `send_commands_async`, ordered):
  - `vfast-ranges '{"remove":[[s,e],...],"fast":[[s,e],...],"factor":3,"audio":"mute"}'` (seconds, source timeline, already
    parsed, sorted, merged, "remove wins" applied by `core/cut.plan_segments` — the SAME function the render uses, so the
    badge/simulation cannot disagree with the output)
  - `vfast-sim on|off`
- Re-send ranges after `load()` (the pipe is not ready at once; `send_command` already retries opening for up to 1.5 s),
  after every row edit / timeline drag (debounce ~150 ms), after spec load/reset, and after a video switch (empty first).
- **Badge** (active as soon as ranges exist, independent of the simulate toggle): `mp.create_osd_overlay("ass-events")`,
  updated from `observe_property("time-pos")` and on seek/pause events (so it is right while paused or scrubbing too).
  Text top-right, bold, outlined, colours matching the Timeline (ASS colours are BGR):
  - inside a Remove range: `REMOVED` (red)
  - inside a Speed-up range: `SPEED-UP x3` (green; factor from the message; append `, MUTED` when audio is muted)
  - Normal: overlay removed (`osd-overlay` with format `none`) — nothing drawn
  - simulate on: small extra tag top-left `FINAL PREVIEW`
  Fixed `PlayResX/Y` and relative font size so the text stays readable in a small embedded preview and in a capped
  (vertical-video) preview.
- **Simulate** (only when `vfast-sim on`):
  - entering a Remove range during *playback* -> `seek <end> absolute+exact` (nothing else; the removed part never shows)
  - entering a Speed-up range -> `set speed <factor>`; leaving it -> restore the user's own speed (store it before)
  - `audio=mute`: `mute=yes` inside Speed-up, restore the previous mute state outside — undo only what the script did
  - `audio=keep`: mpv's default pitch-corrected audio at speed
  - **Manual seek into a Remove range while paused** (user scrubbing / clicking a row): do NOT jump out; stay, badge shows
    `REMOVED`; jump to its end only when playback resumes (observe `pause`). Otherwise the user could never inspect a
    removed range with simulate on. Distinguish scrub vs playback with the `seek`/`playback-restart` events + `pause`.
  - `vfast-sim off` (also on `load()` / panel destroy): restore speed and mute, drop the `FINAL PREVIEW` tag.
  - End of file: leave as is (`--keep-open=yes` already).
- Known limit: an exact seek out of a Remove range decodes from the previous keyframe; recordings made by vfast's recorder
  may have a long GOP, so the jump can stutter for a fraction of a second. Acceptable for a preview; do not "fix" with
  `keyframes` seeks (would land off the boundary). Mention it in the panel hint if it is noticeable in real use.

### Python side
- `widgets/mpv_embed.py`: `load()` adds `--script=<path>`; new `set_ranges(remove, fast, factor, audio)` and
  `set_simulate(on)` (both through `send_commands_async` so order is kept); `stop()`/`load()` forget the sim state.
  Script path via `core/paths.py` (new `mpv_script_path()`), dev = repo `assets/mpv/`, frozen = bundled data.
- `panels/cut.py`: after every change of either list / factor / audio -> compute `plan_segments` ONCE (same code as the
  render) -> `mpv_embed.set_ranges(...)`. A "Simulate result" switch with the other player options (`PreviewOptions` row
  or under the transport; stay within the 345 px right pane / 400 px left pane). Persist in `settings.json`
  (`cut_simulate`), default off. Simulate is mutually exclusive with `RangePreview` (▶ per row): starting a row preview
  turns simulate off for its duration (a removed-range preview must play the removed frames), then restores the toggle.
- `core/range_nav.py`: `RangePreview` untouched except the speed phases from 1f.
- Packaging: `gui/vfast.spec` `datas` + `installer.nsi` must include the Lua file (like `bin/models/rnnoise-general.rnnn`,
  see [[packaging]]); a frozen build that misses it must degrade silently (no badge) and log once, never crash `load()`.
- Trim/Overlay: no change now; the same script could later show their ranges (note it, do not build it).

## Phase 3 — "Auto-mark" (the part that saves the user the most time)
New `core/autodetect.py`, **stdlib only** (`requirements.txt` has no numpy; do not add it), ffmpeg via `core.paths.ffmpeg_path()`.
- Signals (both measured on the real video, 54:57):
  - luma: `-vf fps=2,scale=160:-1,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=<tmp>` — **138 s** for 55 min
    on this machine (decode-bound), so run off the Tk thread with a progress/cancel and say so in the dialog.
  - audio level per 0.5 s: `-vn -af aresample=16000,asetnsamples=8000,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=<tmp>` — 11 s.
  - Parse the `file=` outputs (`-inf` -> -100). Use temp files in `tempfile`, delete after.
- Real numbers to calibrate against: luma is bimodal — dark UI median ~39 (p5 33, p25 36), light screens 180-221;
  threshold **90** separates them cleanly. Audio noise floor of this mic ≈ **-60 dBFS** (p5 -60.6, p25 -59.5), speech
  windows reach -45..-35. Fixed -48 dB worked, but compute it adaptively: `floor = p10(RMS)`, `speech > floor + 12 dB`.
- Rule: a window is "fast candidate" when dark AND not speech. Bridge speech/noise gaps <= 2 s (keystrokes, clicks) inside
  a candidate; keep only runs >= `min_len` (default 8 s); shrink each run by `margin` (default 0.5 s per side) so a
  sentence tail is never sped up. Round to 0.1 s.
- Known false-positive/negative classes (why it is only a suggestion): dark non-VS-Code screens (Windows dark file
  explorer at ~40:00 and ~42:30-43:30 of the test video; grey screen ~41:00) — only flagged if also silent; user speaking
  while a dark screen is up (28:00-34:00 of the test video, ~50% speech) — correctly NOT flagged; reading a light slide in
  silence — not flagged (not dark).
- UI: button "Auto-mark…" next to the Speed-up list -> small dialog (dark threshold, min length, margin, Replace/Append) ->
  runs in a thread -> fills rows via the same path as spec load (`session.applying()` + `_sync_widgets`) -> Banner says
  "N ranges, X min -> Y min at 3x". Cache the two measured series per video (sidecar-adjacent `.autodetect.json`, keyed by
  the source fingerprint) so changing a threshold re-runs instantly instead of 2.5 min.
- Expected result on the test video (hand-read from a 10 s speech/dark map, to be confirmed by running the tool):
  ~07:00-15:10, ~29:20-31:00, ~37:30-39:00, ~44:40-45:10, ~46:40-47:20, ~50:40-53:20 -> about 15 min of silence;
  at 3x that becomes ~5 min, total saved ~10 min.

## Phase 4 — split at source time (two lessons from one render)
- Spec key `splits`: list of time strings (source timeline). UI: small "Split at:" entry list (⏺ capture), same row widget
  or a plain entry — keep it light.
- Engine: after `plan_segments`, cut the plan at each split (a segment that straddles a split is divided there), build one
  filter graph per part, run N ffmpeg passes (or one pass with N outputs: one `filter_complex`, `-map` per part — prefer N
  sequential passes, simpler to log/cancel). Output names `<base>_part1<ext>`, `_part2`.
- Why not "just trim after": after speed-up/removal the source time 33:25.333 no longer exists on the output timeline, so
  the split must be applied to the source coordinates during render.
- The user's boundary 33:25.333 lies inside a dark VS Code stretch (new Claude chat appears ~33:30; ARTi-idea diagram at 34:00).

## Tests (follow the repo pattern: `python -m unittest discover -s tests -t .` from `gui/`, interpreter = `venv-gui`)
- `tests/test_cut_speed.py` (new):
  - `plan_segments`: no overlap; remove beats fast; overlapping fast merged; clipping to duration; tiny segments dropped;
    empty/bad rows ignored; splits divide a straddling segment (phase 4).
  - `build_filter`: atempo chain for 1.5/2/3/4/8; mute path has `volume=0`; `fps=` present on fast and keep branches;
    segment count matches `concat n=`; no-audio input path.
  - Golden: no fast rows -> `cut_speed_media` produces the same command as the existing `cut_media` (regression).
  - Integration with a synthetic lavfi source (as `test_effects_render.py` does): `testsrc2` + `sine`, e.g. 60 s with
    remove [10,20], fast [30,50] at 3x -> expected duration `60-10-20+20/3` within 0.2 s; video and audio durations differ
    < 0.1 s; output fps == source fps; mute part measured silent with `volumedetect`; Keep part not silent.
- `tests/test_segspec.py`: v1 file loads (new keys default), v2 round-trips, an OLD-style reader refusing v2 is simulated by
  version check, `is_default_cut` with only `fast`, validate cases, `write_file` keeps `fast`.
- `tests/test_autodetect.py` (new): pure detection function on synthetic luma/RMS arrays (gap bridging, min length, margin,
  adaptive threshold); parser on a canned `signalstats`/`astats` text; end-to-end on a lavfi clip made of
  dark+silence / light+tone / dark+tone blocks.
- `tests/test_range_nav.py`: phases with speed set and restored (fake player).
- `tests/test_mpv_ranges.py` (new, real bundled mpv, like the existing live-graph mpv test): launch
  `bin/mpv.exe --vo=null --ao=null --idle --input-ipc-server=<pipe> --script=<lua>` on a 20 s lavfi-made file; send
  `vfast-ranges` (remove [5,8], fast [10,14] x3) and `vfast-sim on`; sample `time-pos`, `speed`, `mute` every ~50 ms through
  `core.mpv_ipc` while it plays. Assert: `time-pos` never rests inside (5.2, 8) while playing; `speed == 3` inside the fast
  range (after the first frame) and `1` outside; `mute` restored to its prior value afterwards; sim off restores everything;
  a paused seek into the removed range stays there and jumps out only on unpause. The Lua publishes its status via
  `mp.set_property("user-data/vfast/status", "removed|fast|normal")` so the badge state is assertable without a screenshot
  (`user-data` is supported by mpv 0.41). The ASS text is covered by a unit test of the string builder if it is split out,
  otherwise by the real-panel screenshot.
- Unit test (pure Python) for the JSON payload builder: its kinds must equal `plan_segments`' kinds.
- Real-panel check: screenshot of the embedded preview with each badge state (the OSD is drawn by mpv inside the embedded
  window: confirm it shows at capped/vertical-video sizes and hides in Normal).
- Real-panel headless check + screenshot like earlier sessions (Tk app + panel with mocked mpv): both lists, timeline
  colours, switching video does not leak either list (the hard requirement from [[effects-panel]] / [[cut-trim-spec]]).
- Mark as UNCONFIRMED in todo-list until the user has clicked through it with a real video.

## Acceptance (real job)
Run on the 54:57 file: Auto-mark -> review -> render with split at 33:25.333 -> two files; check in mpv that talking parts
are normal speed and no sentence start/end is clipped, and that A/V stay in sync at the seams and at the end of each part.

## Risks
- A/V drift at `concat` seams (fps/timebase mismatch) — mitigated by `fps=` + `aresample` on every segment; verify by test.
- Detection quality depends on this user's mic floor and dark theme; thresholds are exposed, results editable.
- 138 s luma pass for an hour of video — acceptable with progress; cache avoids repeats. (Possible later speed-up: only
  sample every 2nd second, or `-hwaccel d3d11va`; do not optimise before it is needed.)
- Timeline layer work touches a widget used by Trim/Overlay — their regression tests and a screenshot must still pass.
- `ffmpeg` is `C:\vfast\bin\ffmpeg.exe`; it is NOT on PATH. Always go through `core.paths.ffmpeg_path()`.
- Lua inside the static mpv: if `--script=` were ever refused, `load()` must still succeed (badge/simulate just absent).
- Simulate vs. `RangePreview` vs. manual seeks all touch seeking/speed: the rules above (sim off during a row preview, no
  jump-out while paused) are what keep them from fighting; the real-mpv test must cover them.
- Badge/simulate use the same `plan_segments` as the render on purpose; never recompute ranges separately in Lua.

## Files touched (expected)
`core/cut.py` (+ maybe `core/cutspeed.py`), `core/media.py` (fps/audio rate), `core/segspec.py`, `core/range_nav.py`,
`core/autodetect.py` (new), `core/paths.py` (`mpv_script_path`), `assets/mpv/vfast_ranges.lua` (new), `gui/vfast.spec` + `gui/installer.nsi` (bundle it),
`widgets/segment_row_list.py`, `widgets/timeline.py`, `widgets/mpv_embed.py` (`--script`, `set_ranges`, `set_simulate`), `panels/cut.py`, `tests/*` as above, README feature row, `VERSION` bump, memory: this file,
[[cut-trim-spec]] (schema v2), [[cut-panel-mpv-embed]] (UI), `status.md`, `todo-list.md`.

## Change log
- 2026-12-09 12:12: Created (plan only) from the ARTi Courses planning session; nothing in `C:\vfast\gui` was changed.
- 2026-12-09 12:18: Revised at the user's request — added Phase 2 (on-video English status badge + Normal/Simulate playback modes, as an mpv Lua script because IPC is one-shot and polling would overshoot boundaries); Auto-mark -> Phase 3, split-at -> Phase 4; tests/risks/files updated.
- 2026-12-09 12:39: Phase 1 implemented + verified headless (143 tests, screenshots); plan corrections and decisions A/B recorded in Status.
- 2026-12-09 12:56: Phase 2 implemented (Lua badge + Simulate, one `vfast-state` message with ack), real-mpv tests, mpv_ipc event-line fix, screenshots; deviations recorded in the Phase 2 section.
- 2026-12-23 06:07: Superseded: no default Remove row any more (decision B and the untouched-default-row notes no longer apply), `_effective_rows` removed, timeline moved to `RangeTimeline`, `widgets/timeline.py` deleted - [[timeline-migration]].
