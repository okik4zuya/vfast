---
name: voiceover-panel
description: Voiceover panel (phases 1-4 of 7 DONE: core/voiceover.py, timeline geometry, playhead poller, TimelineView + CueTimeline, panels/voiceover.py with Generate/Stop/Render + synced preview (option B, one FLAC track in mpv); first live ElevenLabs call done) - ElevenLabs TTS per cue placed on a cut video, live text budget, anchor modes + hold/fit suggestions, a new generic zoomable timeline (later shared by Trim/Cut/Overlay), and default cue suggestions from a Cut "cutmap" manifest; full discussion, decisions and reasons
metadata:
  type: project
  tier: T1
  created: 2026-12-17 05:15
  updated: 2026-12-23 05:11
---

# Voiceover panel (plan)

**Status 2026-12-17 11:51: phases 0-4 DONE + Recorded engine (see [[voiceover-engines]])** (4a + 4b + synced preview B + chunked render; uncommitted). Generate changed /
Generate cue / Stop / Render / synced preview work (fake transport in tests, one real API call made). Next: phase 5
(cutmap) - ask first.

Designed in a chat session in the
"YT Dosen Berarti" project (channel planning), after reading vfast code: `widgets/timeline.py`,
`widgets/video_pane.py`, `widgets/mpv_embed.py`, `core/range_nav.py`, `core/cut.py`
(`Seg`, `plan_segments`, `ranges_payload`), `core/segspec.py`, `core/audio.py`, `panels/add_audio.py`,
`app.py` panel registry, and the memory files [[cut-speed-ranges]], [[effects-panel]],
[[cut-trim-spec]]. Re-read those before coding; **the code wins** over this file where they differ.
The user will implement this in a vfast session. Before starting phase 1, ask the user the
open questions in "Open questions" (they were asked in chat but never answered).

## Phase 0 findings (2026-12-17 05:21, vfast session; open questions still UNANSWERED)

**Plan vs code** (code read: core/cut.py, range_nav.py, sidecar.py, segspec.py, audio.py, media.py,
settings.py, paths.py, widgets/timeline.py, video_pane.py, mpv_embed.py, app.py, sidebar.py). The plan
holds; differences and gaps:
1. `ELEVENLABS_API_KEY` is NOT set (checked: neither User env nor process env). vfast has no other API
   key anywhere ("like the YouTube key" in D16 refers to another project). A key set after vfast starts
   is not in `os.environ` -> phase 1 also reads `HKCU\Environment` (winreg), so NO restart is needed.
2. No HTTP library in `venv-gui` (`requirements.txt` = customtkinter + yt-dlp; `requests`/`httpx`
   absent) -> client on stdlib `urllib.request` (no new dependency); HTTP injected for tests as planned.
3. Bundled ffmpeg (gyan 2025-09-15 full) has `amix normalize` -> `normalize=0` usable (plan said "check").
4. Add Audio truncation confirmed in BOTH modes: Replace uses `-shortest`, Mix uses
   `amix=duration=shortest` + `-shortest`.
5. Sidebar (`sidebar.py STEPS`) is padded so exactly 13 buttons fit minsize 520; a 14th (Voiceover)
   may not fit - phase 4 must check/adjust. Also add `"voiceover"` to `app._HEAVY_PANELS` (embedded
   mpv -> loading overlay). Neither was in the plan.
6. Sidecar machinery messages (`sidecar.py`, `segspec.py`) are Indonesian while panel labels are
   English (D20) - existing mixed convention; follow it (UI labels English, spec warnings Indonesian)
   unless the user says otherwise.
7. Confirmed as planned: `Timeline` API for the phase-7 facade (`set_ranges`, `set_fast_ranges`,
   `set_active(i, layer)`, `on_change`, `on_change_layer`, `on_scrub`); `MpvEmbed.get_time_pos_async`,
   `seek_to_throttled`, `set_speed`, `send_commands_async`; `RangePreview` polls every 100 ms with a
   `_gen` counter; `plan_segments`/`Seg`/`ranges_payload`; `parse_time`; `core.settings.get/set` for the
   words/s calibration; `sidecar.SOURCE_KEYS` fingerprint; Overlay output `<base>_overlay<ext>`.
   MpvEmbed has no audio-add / external-audio method yet (per-cue preview stays a phase-4 prototype).

**ElevenLabs docs (read 2026-12-17)** - what the plan must use / change:
- `POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}`, header `xi-api-key`, JSON body
  `text, model_id (default eleven_multilingual_v2), language_code, voice_settings, seed,
  previous_text, next_text, previous_request_ids, next_request_ids (max 3 each),
  apply_text_normalization auto|on|off, pronunciation_dictionary_locators (max 3)`; query
  `output_format` (default `mp3_44100_128`; `pcm/wav_44100` need Pro, `mp3_44100_192` Creator).
- `.../with-timestamps` returns JSON `audio_base64` + `alignment` (per-character start/end) -> gives the
  exact speech end without ffprobe and trims trailing silence; candidate for the client.
- Response headers `request-id` and `character-cost` (from the docs' SDK examples) -> store
  `request_id` per cue (for stitching) and show real cost.
- If both `previous_text` and `previous_request_ids` are sent, the text is ignored. Stitching needs
  logging on (`enable_logging=false` disables it). Docs say "best with the same model"; no model is
  documented as NOT supporting it -> don't assume, test on the chosen model.
- Models now: `eleven_v4` (90+ langs incl. id, 100k chars), `eleven_v4_turbo`, `eleven_v3` (5k chars),
  `eleven_multilingual_v2` (29 langs incl. id, 10k chars, "most stable long-form"; does NOT accept
  `language_code`), `eleven_flash_v2_5` (id, 40k chars, 50 % cheaper per char). `eleven_turbo_v2_5`
  is DEPRECATED. `GET /v1/models` gives `maximum_text_length_per_request` and
  `model_rates.character_cost_multiplier` -> read limits/cost at runtime, don't hard-code.
- `voice_settings.speed` default 1; range NOT documented on the pages read (older docs: 0.7-1.2, not
  re-verified) -> the D4 cap ~1.1 is inside either way; clamp from config, handle a 422.
- NOT documented: quota / invalid-key error codes (only 422 `detail[{loc,msg,type}]` and IP-allowlist
  403) -> client reports status + body text as-is; whether `previous_text/next_text` are billed;
  rate/concurrency limits -> generate cues sequentially in v1.
- Cache key (D2) must also include `output_format`, `language_code`, `seed`, `apply_text_normalization`.

## Why (the user's goal)

The user makes ARTi course lessons for the YouTube channel "Dosen BerARTi" as **screen recordings**.
The voice will NOT be the user's own: the recorded audio is dropped and replaced by a **voiceover
generated with the ElevenLabs API**. Before the voice is added, the user cuts the recording and
speeds parts up (vfast Cut & Speed). The question was how to make a generated voice fit the
picture, given that it can never fit exactly. The user asked to build it **inside vfast** as a
panel: "pick the point where it starts and give the text".

Real material: `D:\dosenberarti\arti-framework\record_*\*_cut.mp4` (e.g. 54:57, 1366x768, 30 fps).
Heavy media for this channel lives in `D:\dosenberarti\...`, never in the Google Drive project folder.

## How the discussion went (chronological, with the decisions it produced)

1. **General strategy** -> *picture lock first, voice second.* Cuts and speed-ups change durations,
   so voice is generated after the edit is final, and **per beat (cue)**, not as one long file:
   each cue can be regenerated alone, timed alone, and cached.
2. **Fit to vfast** (memory checked) -> found: Cut & Speed renders in one pass, speed-up audio is
   muted by default, **Add Audio "Replace" already exists** (`core/audio.py add_audio`, `-map 0:v
   -map 1:a -c:v copy -c:a aac -shortest`). Gotcha found: **`-shortest` cuts the VIDEO** when the
   narration WAV is shorter than the video. Any voiceover output must be exactly the video's length
   (pad with silence). vfast had no TTS / ElevenLabs / cue sheet.
3. **User: "what about a TTS ElevenLabs feature in vfast? I pick the start point and give the
   text."** -> panel design: capture start from the mpv playhead (same capture idea as Trim/Cut),
   text per cue, Generate, per-cue preview, Render to `_vo.mp4`. End time = start + audio length.
4. **User: "it can never fit exactly - e.g. pause the picture so the voice ends at a beat, or the
   other way round?"** -> *bend the picture, not the voice* (ears are more sensitive than eyes).
   Fit ladder, cheapest/least audible first:
   1. narration shorter than slot -> leave silence (1-3 s of silent picture is normal);
   2. longer -> **shorten the text** (always the first fix);
   3. ElevenLabs `speed` about +-5-10 % (above that it sounds rushed);
   4. **hold (freeze) the picture** 0.5-2 s, at a still moment (before an action starts or after its
      result appears), never mid cursor movement; > ~2 s looks like a frozen video;
   5. slow the picture 0.8-0.9x only where there is little motion.
   Narration should **lead** the action by ~0.2-0.5 s (lagging is more jarring than leading).
   These numbers are rules of thumb, not measured.
   -> **three anchor modes per cue**: *Start at* (default), *End at* (start computed backwards
   after generation), *Fill span* (both set; panel computes the gap and **offers** fixes).
   -> **show, don't silently fix** (same philosophy as `segspec`): suggestions are chips the user
   clicks. Recommendation given: mark only the important beats tightly, keep the rest loose, so
   ~80 % of cues are plain "Start at" with silence after them.
5. **User: "a feature that computes a text budget from start and end, updating live as I type."**
   -> live budget (see "Text budget"). No API call while typing.
6. **User: "propose features and layout for comfortable editing, as an editor would, with UI/UX
   best practice."** -> layout + feature list below. The mockup was an inline chat widget (not
   saved anywhere); its layout is described in "Layout" here.
7. **User pointed at the timeline in the mockup: "strategy for the timeline on the current vfast
   architecture?"** -> existing `Timeline` cannot do it (below); build a **new widget**, pure core +
   thin view + panel owns the data; zoom is mandatory.
8. **User: (a) can the new timeline be used in Cut, Overlay, Trim too, for visual/functional
   consistency? (b) can the Cut result produce default cues as suggestions?** -> yes to both:
   design the timeline engine **generic** from the start, migrate other panels later through a
   facade; suggestions come from a **cutmap manifest written by the Cut render**, not from the live
   Cut spec. Proposed order Voiceover -> Trim -> Cut -> Overlay (the user was asked to confirm the
   order and instead asked for this written plan: **treat the order as proposed, confirm it**).

## Decisions (with reasons)

| # | Decision | Reason |
|---|---|---|
| D1 | Voice generated after picture lock | durations change with cut/speed |
| D2 | One TTS request per cue, cached by hash(text, voice, model, settings) | regenerate one cue only; no credit waste on unchanged text |
| D3 | A vfast panel `Voiceover`, not a separate script | user request; reuses VideoPane/mpv, sidecar specs, ffmpeg |
| D4 | Fit ladder: silence -> shorten text -> speed <= ~1.1 -> hold <= ~2 s -> slow picture | bend picture, not voice |
| D5 | Panel shows problems and offers fixes; never auto-applies | vfast spec philosophy (`segspec` reports, never "fixes") |
| D6 | Anchor modes Start at (default) / End at / Fill span | user's "end at a beat" idea; most cues need only Start at |
| D7 | Live text budget, words primary, characters secondary | words are what you write; ElevenLabs bills characters |
| D8 | Typing never calls the API; Generate = changed cues only; confirm before a bulk generate | cost control, predictability |
| D9 | Mixer pads/trims narration to the exact video duration, no `-shortest` | `-shortest` truncates the video (Add Audio today) |
| D10 | Video copied (`-c:v copy`) unless holds exist; holds force a re-encode, and the panel says so before Render | cost of holds is visible |
| D11 | New timeline widget, `widgets/timeline.py` untouched at first | existing one has no playhead, no click-to-seek, no zoom; it is shared by Cut+Trim whose work is uncommitted and not click-tested |
| D12 | Timeline engine generic (items with style), but only called "generic" once a 2nd consumer (Trim) uses it | an abstraction built for one consumer is usually wrong |
| D13 | Zoom/pan + minimap are required | 54:57 recording: a 12 s cue is ~3 px wide at full view |
| D14 | Suggestions come from the plan **as rendered** (cutmap manifest), never from the current Cut spec | the spec can change after the render; then suggestions would be wrong for the existing file |
| D15 | Suggested cues have no text, are dashed/"suggested", never sent to the API; edited ones become manual and are never overwritten by a refresh | user checks, writes, adjusts |
| D16 | API key from the User environment variable `ELEVENLABS_API_KEY`; never in spec, settings.json or logs | like the YouTube key; secrets out of files |
| D17 | Audio clips cached beside the video (`<video base>.voiceover/`), spec `<video base>.voiceover.json` | heavy files stay with the media (D:\dosenberarti for this channel); naming like `.cut.json`/`.overlay.json` |
| D18 | One primary button (Render); Generate secondary | UI restraint |
| D19 | Status never by colour alone: label + % + dashed/thick outline | accessibility |
| D20 | UI labels in English (confirmed 2026-12-17) | all other vfast panels are English |
| D22 | Original audio always dropped in the voiceover render (confirmed 2026-12-17) | the voice replaces the user; speed-up parts are muted anyway |
| D23-D27 | Voice sources: ElevenLabs + **Recorded** (own voice, built first) + edge-tts (risk accepted) - see [[voiceover-engines]] | user, 2026-12-17 10:57, after a sourced comparison |
| D21 | **Model is switchable** (user, 2026-12-17 05:25: "pastikan bisa ganti-ganti"): no model hard-coded; list from `GET /v1/models` (TTS-capable, supports `id`), cached in settings.json with a static fallback list; per-model behaviour (char limit, cost multiplier, `language_code` accepted or not) read from that data, not from code branches | models change often (v4 appeared, turbo deprecated); the user wants to compare them |

Consequences of D21 for the design: model is part of the cache key (already in D2) so switching
back reuses old clips; words/s calibration is per (voice, model) (already planned); `request-id`
stitching only between clips of the SAME model - a cue whose neighbour was made with another model
falls back to `previous_text`/`next_text`; the cue list shows which model made each clip and marks
clips made with a model other than the current one as "stale" (regenerate offered, never forced).
Switch scope: **per video** (user, 05:27) - one model for all cues of a video; no per-cue override.

**Answers 2026-12-17 05:27 (phase 0 closed):** model switchable per video (D21); original audio
**always dropped** (D22, no keep-quiet option); migration order Voiceover -> Trim -> Cut -> Overlay
**confirmed**; **English labels confirmed** (D20). Still unknown, not blocking phase 1: voice ID
(proposal: pick from `GET /v1/voices` in the panel, phase 4), default model (proposal:
`eleven_multilingual_v2`, the API default), and the key (user sets `ELEVENLABS_API_KEY` before the
first live call; phase 1 tests use a fake transport only).

## Phase 1 result (approved 05:27 as "Approve phase 1", done 07:23)
Built as the breakdown below, verified by 37 tests (fake HTTP, fake settings store, REAL ffmpeg render:
20 s video, 3 sine clips at 2 / 10 / 18.5 s -> video and audio 20 s +-0.05, video packets identical
(stream copy), onsets within 60 ms, silence < -80 dB outside clips, the original 1 kHz audio gone,
clip 3 cut at the video end). Deviations from the breakdown (the code is the reference):
1. Mixer uses `apad=whole_dur=T,atrim=end=T` inside the graph instead of output `-t` (so nothing can
   touch the copied video stream); mix rate 44100 stereo, AAC 192k, `+faststart` for mp4/mov/m4v.
2. Render places only `ok` clips; `none`/`stale`/`missing`/bad start/after video end are skipped and
   logged (`mix_plan().skipped`) - a stale clip would speak words that are no longer in the editor.
3. API key: env var first, then `HKCU\Environment` (no restart needed); message `MISSING_KEY` (English).
4. `language_code` is sent (and hashed) only for models not in `NO_LANGUAGE_CODE`
   (`eleven_multilingual_v2`): the model list has no field for it, so this one rule is code.
5. Output formats limited to `mp3_*` / `wav_*` (pcm is raw, the mixer could not read it unparametrised).
6. `list_voices` NOT built (endpoint not verified in phase 0) -> phase 4 with the voice picker.
7. Request ids: only contiguous neighbours whose clip is current AND same model (max 3); otherwise
   previous/next text only. `generate_clip` reuses a cached file for the same hash even without a
   client (model switched and back = no API call, no credits).
8. Names: `validate` (not `validate_voiceover`), `render` (not `render_voiceover`), `generate_clip`,
   `pending_chars` (chars + cues that Generate would send, cache hits excluded), `VoiceoverSession`.
9. Rule-of-thumb constants now in code, all guesses to calibrate: 2.5 words/s, pause 0.35 s per
   sentence / 0.15 s per comma, breath 0.3 s, speed clamp 0.7-1.2, budget ok <= 90 % / tight <= 100 %.
NOT verified: a real ElevenLabs call (response shape of `/with-timestamps`, `request-id` /
`character-cost` headers, error bodies for quota / bad key) - first live call when the key is set.

## Phase 2 result (started on "Start phase 2", done 07:32)
Files: `gui/core/timeline_geom.py`, `gui/core/playhead.py`, `gui/tests/test_timeline_geom.py` (31 tests, fakes),
`gui/tests/test_playhead_mpv.py` (2 tests, REAL bundled mpv `--vo=null`, ~12 s).
- `Viewport` is **immutable** (frozen dataclass; `zoom_at`, `pan`, `pan_px`, `fit`, `center_on`, `follow`,
  `resized`, `with_duration` return new ones); `MIN_SPAN` 0.5 s; `PAD` 10 px like the old Timeline.
  `follow(t)` pages so the playhead reappears near the left edge (only when it leaves the window).
- `ruler_ticks` -> `Tick(t, x, label)` (label "" = minor, 5 minors per major), steps 0.04 s .. 1 h, labels
  >= 70 px apart; full 54:57 view = 5-min steps, < 100 ticks at 1920 px.
- `Item(start, end|None, label, style, editable, resizable, key)`, `item_end(open_end)`, `assign_lanes`
  (greedy, overlaps stack), `hit_test` -> `Hit(body|left|right|empty, index)` (tiny blocks widened to
  3 px; edges only when the block is >= 3 x edge_px wide; no right edge on open-ended items; topmost
  wins), `snap` (nearby target within tol wins, else nearest frame), `parse_fps`, `drag` (body/left/
  right with clamping, min length 0.1 s), `minimap_box` / `minimap_jump`.
- `PlayheadPoller` deviation from the plan: mpv's pause state is not queried; the poller polls every
  150 ms while the position moves and drops to 500 ms after 4 answers without movement (a paused
  player). `jumped(t)` shows a known position at once and invalidates answers in flight; `suspend()`
  / `resume()` for RangePreview; reports `None` once when mpv is gone and retries every 500 ms;
  `queries` counter.
- **Measured on real mpv** (was UNVERIFIED in the plan): IPC `time-pos` round trip median ~2 ms, p95
  ~4-5 ms, max ~13 ms; ~26 questions in 4 s of playback, 6 in 3 s paused; the line moves at playback
  speed (slope 1 +-0.15), a stale answer after a seek never moves it back. Measured with `--vo=null`;
  an embedded mpv rendering video may answer a little slower - recheck in phase 3/4.

## Phase 3 result (started on "Start phase 3", done 07:48)
Files: `gui/widgets/timeline_view.py` (generic `TimelineView` + the ONE palette `STYLES`, `style_of`),
`gui/widgets/cue_timeline.py` (`CueTimeline(TimelineView)`, pure `cue_items`, `fmt`), `gui/tests/test_timeline_view.py`
(21 tests: real Tk window + generated events; 3 of them pure `cue_items`). `widgets/timeline.py` untouched
(mtime still 2026-12-09).
- One canvas, bands top->bottom: ruler 20 px, background strip 8 px (`set_background([(s, e, style, label)])`,
  e.g. Cut's "x3"), 1-4 item lanes of 30 px (overlaps stack; canvas height grows; >4 share the last),
  minimap 12 px (item ticks, playhead mark, viewport box when zoomed).
- API: `set_duration`, `set_fps` (snap to frames), `set_items(items, selected, open_end)`, `select(i, reveal)`,
  `set_playhead(t, follow)`, `zoom(factor, t)`, `zoom_full`, `fit_item`; callbacks `on_select(i)`,
  `on_seek(t, final)`, `on_edit(i, start, end, final)`, `on_add_at(t)`. CueTimeline maps them to CUE
  indices and strings: `on_cue_change(cue_index, start_text, end_text, final)`, `set_cues(spec, video,
  total, rate, selected_cue)`, `select_cue`, `fit_cue`.
- Mouse: click block = select, release without move = seek to its start; drag body = move; drag left
  edge = start, right edge = end (only cues with an End); a block without an editable end (estimated
  length) moves whole when its left edge is dragged; click / drag on empty track = seek / scrub;
  double-click empty = add; wheel = zoom at cursor; Shift+wheel = pan 15 %; middle-drag = pan; minimap
  click/drag = move window. While dragging a block the frame under the grabbed edge is sent as
  `on_seek(t, False)`; snapping to other block edges and the playhead within 6 px, else frames.
  Wheel handlers return "break". Follows the playhead (paging) except within 2.5 s of a manual zoom/pan.
- Bug found by the tests and fixed: Tk delivers a fast second click ONLY to `<Double-Button-1>`, so
  "select a block, then drag it at once" lost the drag -> `_on_double` also runs the press handler.
- Cue blocks: generated + current clip = measured speech length (style `generated`); otherwise the
  budget ESTIMATE (`estimate`, darker); `stale`/`missing` grey; unedited suggestions dashed with no
  fill; `over` thick red / `tight` amber outline; labels "N", "N · over", "N · stale", "N · suggested"
  (number only when the words do not fit); a selected over/tight cue keeps a red/amber inner frame
  under the yellow selection. Cues with an invalid start are left off the timeline.
- Screenshots (scratchpad `shot_timeline.py`, 54:57 demo with 20 cues + 3 speed-up spans) at canvas
  ~1072 px and ~572 px (the app at minsize 760 with the sidebar expanded): readable; full view shows
  5-min (1072) / 10-min (572) steps, zoomed view shows the overlapping cues stacked in 3 lanes.
- NOT verified: real mouse by the user; wheel inside a CTkScrollableFrame (the "break" path); the view
  next to a real embedded mpv; redraw cost with ~500 cues while dragging (full redraw per motion).

## Phase 4 (approved 2026-12-17 as "Approve, split 4a/4b")
**Plan vs code findings (08:00):** (1) key still not set; (2) voices = `GET /v2/voices` (docs read 2026-12-17:
`page_size` max 100, `next_page_token`, `has_more`, `include_total_count` default true and costly; per voice
`voice_id, name, category, labels, preview_url, verified_languages[{language, model_id, ...}]`; the auth header is
not named on that page and `/v1/voices` no longer appears, the get-all URL serves the v2 page; only 422 documented);
(3) the planned "editor drops below the preview when narrow" is impossible: mpv cannot sit in a scroll frame and
520 px leaves ~400 px of panel; (4) End already works as a slot limit in `cue_slot`/`CueTimeline`, so it is shown
in 4a, anchor picker + fit chips stay in phase 6; (5) `generate_clip` does not calibrate: the panel must call
`update_rate` for fresh clips only (4b); (6) `ModelInfo.max_chars` existed but nothing checked it; (7) Generate
results must be written by cue id; (8) sidebar: 14 buttons need 479 px of the 456 available at 520; (9) heavy panel
+ registry; (10) cue list as `ttk.Treeview` (500 CTk rows would be slow).

### Phase 4a result (done 08:24)
Files: `core/voiceover.py` (+ `VoiceInfo`, `parse_voices`, `ElevenLabsClient.list_voices` [page_size 100,
include_total_count=false, follows next_page_token, max 20 pages, de-duplicates], `cached_voices/store_voices`
(settings `elevenlabs_voices`, no offline fallback), `voice_label`; panel helpers `fmt_time`, `short_time`,
`cue_index`, `add_cue_at`, `with_cue` (touching a suggestion sets edited, D15), `without_cue`, `cue_budget`,
`CueRow`/`cue_row`/`cue_rows` (one pass: budget text, status in words, `pending`, `chars`), `summary(rows=)`),
`widgets/mpv_embed.py` (+ `load(mute=)`, `set_mute`), `widgets/timeline_view.py` (`_redraw_item`: a drag redraws
only the dragged block; every canvas item of a block tagged `item{i}`), `panels/voiceover.py`, `app.py`
(registry + `_HEAVY_PANELS`), `sidebar.py` (button height 26, pady 2), tests `tests/test_voiceover.py` (+11),
`tests/test_voiceover_panel.py` (25, real App + real ffmpeg videos, mpv load stubbed). `widgets/timeline.py` untouched.
- Layout: PanedWindow [VideoPane | scrollable right: header + Spec ▾, banner, cue editor, "Cues:" Treeview,
  "Voice for this video:" voice ▾ ↻ / model ▾ / speed ▾ / Hear original, key hint]; timeline full width OUTSIDE
  any scroll frame; bottom bar summary + Fit cue / Full + Generate changed / Render (disabled until 4b). Voice
  settings sit BELOW the list so that at 760x520 the text box + budget bar + words line are above the fold.
- Editor: "Cue N of M", + Add (tooltip "New cue at the playhead (M)"), ghost ✕ delete (asks only when the cue has
  text), Start/End with ⏺ capture, ▶ plays the slot (RangeNav, poller suspended, playhead fed by a `_PlayerTap`),
  End ✕ clears; text box 80 px; budget bar + "30 / 64 words · fits|tight|N over" + "≈ x s of y s · estimate|measured
  · N chars [· over this model's limit]" + slot readout. Original audio muted (mpv `--mute`), "Hear original"
  checkbox (settings `voiceover_hear_original`).
- Typing: 150 ms debounce -> spec written + that cue's row + budget at once; timeline, summary and validation after
  600 ms without typing (`_refresh_one` / `_full_refresh`). Editor commits only into the cue it was loaded from
  (`_editor_id` guard). Times commit on Enter (also seeks) / FocusOut. Cues addressed by id everywhere.
- Keys via `tk.Misc.bind_all` (CTk widgets refuse bind_all): M = add at playhead (ignored while an Entry/Text has
  focus), Ctrl+Up/Down = previous/next cue (also inside the text box); unbound in destroy (tested).
- Wheel over the Treeview / text box scrolls only that widget ("break"); wheel over the timeline zooms (tested
  with generated events).
- Voice menu: label "Name · category", duplicates get an id suffix; a saved voice not in the list stays shown as
  "<name> (saved)". Model menu: cached/fetched list, the spec's model always listed (by name via FALLBACK_MODELS).
  ↻ fetches voices + models in a thread (MISSING_KEY logged when no key). Speed menu 0.90-1.10 (per video).
- Bug found and fixed: cues closer than `breath` (0.3 s) have a zero slot -> `cue_rows` crashed on `ratio None`.
- **Measured** (real App, real embedded mpv showing 1280x720 video, demo in the scratchpad): time-pos round trip
  while PLAYING median 1.5 ms, p95 2.4 ms, max 3.9 ms (n 346) -> the phase-2 worry is gone. 500 cues: drag motion
  was ~125 ms (full redraw ~1500 canvas items) -> ~11-15 ms after `_redraw_item`; text commit ~200 ms -> ~40 ms;
  the deferred full refresh ~200 ms once per pause; first load of 500 cues ~0.5 s; full-view redraw ~18 ms.
- Sidebar at 520: 14 buttons end at 422 px (labels) / 450 px (icons, emoji font makes them 28 px) of 456 - fits.
- Screenshots (scratchpad, 960x680 + 760x520, sidebar labels + icons, 500 cues full + zoomed) checked.
- NOT verified: real mouse/keyboard by the user (drag, wheel, M, Ctrl+arrows, Treeview clicks, real file dialogs);
  ↻ against the real API; VideoPane transport labels clip at 760 with the sidebar expanded (pre-existing, same in
  Cut); full suite last run before the final small change (Add button text + `_editor_id` guard; panel + timeline
  tests re-run after it: 45 OK).

### Phase 4b result (approved "Approve 4b", done 08:55)
**First live call (2026-12-17, free plan, ~7000 credits left before it):** key set by the user in User env + HKCU
(length 51). It is a **restricted key: TTS only** - `/v2/voices`, `/v1/voices`, `/v1/models`, `/v1/user[/subscription]`
all answer 401 `detail{type authentication_error, code unauthorized, status missing_permissions, message "The API key
you used is missing the permission voices_read|models_read|user_read ..."}`. Wrong key (51 chars) -> **400** (not 401)
`detail{code invalid_api_key, status invalid_api_key, message "API key is invalid."}`; wrong length -> 400
`invalid_api_key_length`. One TTS call (premade George `JBFqnCBsd6RMkjVDRZzb`, eleven_multilingual_v2, 39-char
sentence): 200, body keys `alignment, audio_base64, normalized_alignment, quality_check`; alignment
`characters / character_start_times_seconds / character_end_times_seconds` (normalized has a leading/trailing space);
last end 2.554 s = ffprobe duration 2.554 (alignment end includes the tail, no silence to trim). Headers
`request-id`, **`character-cost: 31` for 39 characters** (ElevenLabs counts less than len(text): the confirm text says
"ElevenLabs counts the cost itself"), `history-item-id`, `tts-latency-ms` 4101, `current-concurrent-requests`,
`maximum-concurrent-requests`. The client parsed everything correctly (no code change needed). Total spent: 31
credits. The user's voice: **Rangga = `l1FjJwf8jTSP0CPaY9tW`**, saved in `%APPDATA%\vfast\settings.json`
(`elevenlabs_voices`, category "saved").
**Built** (code is the reference): `core/voiceover.py` `produce_clip -> (clip, fresh)` (generate_clip wraps it),
`cached_file`, `GenPlan` / `generation_plan` (send / reuse = cached file, free / too_long vs `max_chars`; cue order;
`needs_confirm` = > 1 cue sent or > 500 chars), `confirm_text` (chars x multiplier or "unknown"), `GenResult` /
`run_generation` (sequential on a copy, each clip put into the copy so later cues stitch with request ids, emit by cue
id, stop between cues, stop at the FIRST error), `CueRow.cached` + status "cached" + summary "N cached",
`skipped_lines`, `render(plan=)`, `valid_voice_id`, `needs_permission`, `PERMISSION_HINT`. Panel: worker -> `self._jobs`
queue drained by `_poll_jobs` (50 ms) on the Tk thread (no `after` from threads); `_set_busy` (session.running +
video/voice/model/speed/↻/Spec/Render/Generate-cue disabled, Generate changed -> Stop -> "Stopping..."); refused video
switch puts the dropdown back; results attached BY ID (text changed meanwhile -> attached, shows stale); `update_rate`
only for fresh clips; MISSING_KEY logged with the button enabled (cached clips still attached without a key); no voice
-> "Choose a voice first"; "Generate" button on the budget row (cue only); Render: skipped cues logged + one confirm
(skipped list, existing `_vo` replaced), worker calls `app.log_result` directly; leaving the panel = Stop (finished
clips stay in the cache -> "cached", attached free by the next Generate). Voice menu: "Enter voice ID..." (+ optional
name, stored as category "saved", kept when ↻ later succeeds); ↻ fetches voices and models separately and adds
PERMISSION_HINT on missing_permissions.
**Verified:** tests `test_voiceover.py` (+10 GenerateRun), `test_voiceover_panel.py` (+15 Generating/Rendering:
real mp3 via fake transport, real ffmpeg render 20 s); real App in mainloop with real mpv + fake API (Rangga): generate
1 cue (no question), then 2 (confirm text printed), busy screenshot, render with 1 skipped cue -> `_vo.mp4` +
log_result. Screenshots 960x680 (busy) and 760x520 (labels + icons) checked.
**NOT verified:** real mouse clicks / real dialogs (askokcancel, CTkInputDialog); Generate with the real API beyond the
single call; stitching (`previous_request_ids`) against the real API; free-plan limits on library voices (Rangga) via
API; Stop during a real slow request.
**Preview prototype (measured, real mpv `--vo=null --ao=pcm`, 1 kHz clips at 2.0 / 6.0 s on a 10 s video):**
- B (one preview file as one external track): onsets 2.0001 / 6.0001; `--start=1.5` -> 0.5 / 4.5; start mid-clip 2.5
  -> 0.0 / 3.5 (exact). Runtime `audio-add <file> select` 17 ms, `audio-remove` + `audio-add` 23 ms, seek + play after
  it on time. Build cost with `build_mix_command`'s amix graph: 0.12 s (10 s), **39.6 s for 55 min / 100 clips** (amix of
  100 full-length padded inputs) -> **concat variant** (silence gaps `anullsrc,atrim` + clips trimmed at the next start,
  mono, FLAC): **2.97 s, 1.8 MB, onsets 2.000023 / 6.000023**.
- A (clip track + `audio-delay`): mpv plays ONE audio track at a time -> needs aid switching per cue, no overlap; ao=pcm
  writes no silence for the delay, so its sync could not be measured this way. A2 (`--lavfi-complex` adelay+amix of clip
  tracks): onsets shifted (0.0 / 4.0 instead of 2.0 / 6.0) and SILENT after any `--start` seek -> unusable.
- Recommendation: B with the concat build. **User chose "Build option B" (2026-12-17) -> built, see below.**

### Synced preview, option B (built 2026-12-17 09:20)
- `core/voiceover.py`: `Placement.duration` (mix_plan fills it from the clip), `preview_segments` (absolute SAMPLE
  positions at 44100, no drift; a clip is cut where the next starts and at the video end; unknown length runs to the
  next), `preview_graph` (concat; clips read with `amovie=<bare name>` because ffmpeg runs with cwd = cache folder and
  the graph comes from a file via `-/filter_complex` -> short command line for any number of clips, no path escaping;
  `asetpts=PTS-STARTPTS` BEFORE trimming - an mp3 starts at ~0.025 s (encoder delay) and the file came out 25 ms short
  without it), `preview_signature` (basename + start + duration ms + total), `preview_file` =
  `<cache>/preview-<sig>.flac` (new name per change: Windows cannot overwrite a file mpv has open), `build_preview`
  (reuses an existing file; `.part` + graph file removed), `clean_previews(keep=)`, `apply_player_audio(send, query,
  path, hear_original)` (pure over IPC: removes our older tracks by title `vfast voiceover`, `audio-add <path> auto
  <title>`, then aid + mute: Hear original -> the video's own track; else our track; nothing generated -> muted).
- `widgets/mpv_embed.py` `set_voiceover_audio(path, hear_original)`: one worker at a time (lock), newest wish wins (rev),
  retries ~7 s while mpv starts; `load()` forgets the wish.
- Panel: `_refresh_views` -> `_schedule_preview` (mix_plan placements -> signature; unchanged = nothing; existing file
  = at once; else build 800 ms later in a thread -> `("preview", gen, sig, path, err)` on the job queue -> applied
  only if the same video generation AND still the wanted signature); after `mpv.load` `_apply_audio()`; "Hear original"
  now switches the track (aid), not mute. Same rule as the render: only CURRENT clips (edited text -> that clip leaves
  the preview).
- Verified: `tests/test_voiceover_preview.py` (11: pure, REAL ffmpeg build exact 20.000 s mono FLAC + onsets, REAL mpv:
  track added + swapped on a running player, one ours, aid + unmuted, seek 1.5 -> tone at 0.5 +-0.03 s in the pcm),
  panel `SyncedPreview` (3: built after Generate, rebuilt when a cue moves + old file cleaned, Hear original, stale clip
  -> silence, video switch). Real App + real embedded mpv: track 2 "vfast voiceover" selected, mute false; Hear
  original -> aid 1; OSC shows audio 2/2. Cost: mix_plan + signature ~43 ms per full refresh at 500 cues.
- Found while testing: panel tests shared `settings.json` across tests (Hear original leaked) -> setUp now removes it.
- NOT verified: hearing it (only sample analysis); rebuild time on a real 55-min lesson in the panel (prototype 3 s).
- Render command-line limit (found here): FIXED the same day, see "Render + preview: one chunked voice-track builder".

### Render + preview: one chunked voice-track builder (user: "Fix it now", 2026-12-17)
- Problem: Render passed one `-i <full path>` per clip -> Windows' 32767-char command line overflowed at ~150 clips
  with D:\dosenberarti paths; and the old amix graph (every clip padded to full length) took ~100 s+ for 500 clips.
- Now (code is the reference): `timeline_segments(placements, total, rate)` -> `Segment(first, end, clips)` on absolute
  samples; clips that OVERLAP form one island mixed with amix (no longer cut - preview and render now sound the same);
  `timeline_graph` (amovie bare names, `asetpts=PTS-STARTPTS` first, concat); `build_timeline_audio` runs ffmpeg per
  chunk of `CHUNK_SEGMENTS` = 60 segments (cwd = cache folder, graph from a file via `-/filter_complex`) -> mono s16
  FLAC parts -> joined by the concat demuxer **re-encoded** (`-c copy` kept only 8 s of 70 - tested) -> one FLAC.
  `build_mix_command(video, audio, output)` = 2 inputs only (video copy + AAC 192k stereo). `render` logs "Voice track
  part k of n", removes its temp files. `build_preview` uses the same builder. `preview_segments/preview_graph` gone.
- Why chunks: one graph with hundreds of sources slows down more than linearly (100 clips 3 s, 500 clips 39 s).
- Measured 55 min / 500 clips: voice track ~14 s (chunk 60 or 30 the same), preview 15.7 s, render 109 s of which the
  AAC encode of 55 min is ~100 s (native `aac`: 600 s audio in 25.7 s stereo / 14.8 s mono 128k; Windows `aac_mf`
  5.9 s - NOT switched: quality/availability is the user's call). Last clips at 54 min still exact (6.500 s after
  the seek point); outputs exactly 3300.000 s.
- Tests: `RealRenderMany` (300 clips in a long folder: old command would exceed 32767; render 70.000 s, beeps on time
  at 0.2 / 30.0 / 59.8 s across chunks, overlapping 300 Hz + 3 kHz both audible, temp files cleaned), command shape,
  chunking, islands; preview tests moved to the shared builder.
## Phase 1 breakdown (as approved)
`gui/core/voiceover.py` (stdlib only) + `gui/tests/test_voiceover.py`. Nothing in panels/widgets.
1. Schema `.voiceover.json` v1 on `core/sidecar.Schema`: voice_id, model_id, voice_settings,
   language_code, output_format (`mp3_44100_128`), breath (0.3), cues `[{id, start, end, anchor,
   text, origin, edited, clip}]` (clip = {hash, file, duration, speech_end, request_id, model_id,
   chars}); sanitize / is_default / normalize (cues sorted by start) / `validate_voiceover` Issues.
2. Slot + budget: `cue_slot`, `estimate_duration`, `text_budget`, `update_rate` (settings.json key
   per voice|model, running average; start 2.5 words/s).
3. `cue_hash` (text, voice, model, settings, language_code, output_format, normalization, seed).
4. Client: `ElevenLabsClient(key, transport)`; transport = urllib (injectable); `synthesize` via
   `/with-timestamps` -> audio bytes + alignment end + `request-id` + `character-cost`; previous/next
   text, request ids only for same-model neighbours; `list_models` (+ settings cache + static
   fallback); errors -> `VoiceoverError(status, body)`; missing key -> clear message (restart vfast
   after setting it).
5. Cache dir `<video base>.voiceover/<hash>.mp3`, reuse on hit; `stale` = clip hash != current hash.
6. Mixer: pure `build_mix_command` + `render_voiceover`: `-map 0:v -c:v copy`, each clip `adelay`,
   `amix normalize=0`, `apad`, `-t <video duration>`, AAC, output `<base>_vo<ext>`, never the source;
   original audio not mapped (D22). Holds come in phase 6.
Tests: schema round-trip / newer-version refusal / is_default; slot + budget edge cases; calibration;
hash stability; client against a fake transport (URL, headers, body, request-id rule, error and
missing-key paths, model-list fallback); cache hit; mixer command golden; REAL ffmpeg: 20 s lavfi
video + 2 sine clips at 2 s and 10 s (and one running past the end) -> duration 20 s +-0.05, video
stream copied, audio silent outside the clips, no truncation.

## Open questions (ask the user before phase 1)

1. ElevenLabs **model and voice** (voice ID); one voice for all cues or per cue? (proposed: one voice
   per video in v1). Model: answered by D21 (switchable); default model, switch scope and voice
   ID still open.
2. Is `ELEVENLABS_API_KEY` already set? The user creates the key and sets it themselves.
3. Original audio: always dropped, or an option to keep it quietly under speed-up parts? (default:
   dropped; speed-up parts are muted by Cut anyway).
4. Confirm the migration order Voiceover -> Trim -> Cut -> Overlay.
5. Confirm English labels.

**Verify against current ElevenLabs docs at implementation time** (not checked in the design
session): endpoint and response format, `previous_text`/`next_text` (prosody continuity between
cues), request stitching and which models support it, the `speed` setting's range, pronunciation
dictionaries, character billing, Indonesian support per model. Do not hard-code assumptions.

## Architecture (as built, 2026-12-17 10:02 - phases 1-4; the code is the reference)

Pattern: pure logic in `core/` tested without Tk, thin widgets, the panel owns a `SpecSession` (spec -> widgets in
`session.applying()`, widgets -> spec via `session.update`; `session.running` blocks video switching), like
[[effects-panel]] / [[cut-trim-spec]]. Sizes: `core/voiceover.py` 1375 lines, `panels/voiceover.py` 1205,
`widgets/timeline_view.py` 423, `widgets/cue_timeline.py` 100, `core/timeline_geom.py` 273, `core/playhead.py` 128.

**Data on disk (per video)**
- Spec `<video base>.voiceover.json` (`core/sidecar.Schema`, v1): `voice_id, voice_name, model_id, voice_settings
  {stability, similarity_boost, style, speed...}, language_code ("id"), output_format ("mp3_44100_128"), breath (0.3)`,
  `cues[{id, start, end, anchor (start|end|span; only start used before phase 6), text, origin (manual|suggested),
  edited, clip{hash, file, duration, speech_end, request_id, model_id, chars}}]`. Times are the strings the user sees.
- Clip cache `<video base>.voiceover/<hash>.mp3`; `hash = cue_hash(text, voice, model, settings, language (only if the
  model accepts it), format, normalization, seed, HASH_VERSION)`. Same hash = reuse, no API call (switch model and
  back = free). Clip state: none / ok / stale (hash differs) / missing (file gone); only `ok` is heard or rendered.
- Preview `<cache>/preview-<signature>.flac` (new name per change), temp `tmp-*`, `render-*.flac` (removed after).
- settings.json (`%APPDATA%\vfast`): `voiceover_rates` (words/s per voice|model, running average of ~20 fresh
  clips), `elevenlabs_models`, `elevenlabs_voices` (incl. category "saved" entered by ID), `voiceover_hear_original`.
  The API key is NEVER stored (D16): env `ELEVENLABS_API_KEY`, else `HKCU\Environment` (no restart needed).

**Layers in `core/voiceover.py`** (top to bottom; which parts are ElevenLabs-specific matters for other providers)
1. Provider-neutral: schema/sanitize/normalize/validate, `cue_slot` (start .. End or next start or video end, minus
   breath), budget (`count_words`, `pause_seconds`, `estimate_duration`, `text_budget`; ok <= 90 %, tight <= 100 %),
   calibration (`measured_rate`, `get_rate`, `update_rate`), cue editing helpers (`add_cue_at`, `with_cue`,
   `without_cue`, `cue_rows`, `summary`), `GenPlan`/`generation_plan`/`confirm_text`/`run_generation` (sequential,
   stop between cues, stop at first error, emit by cue id).
2. **ElevenLabs-specific** (the seam for another engine): `ModelInfo` + `FALLBACK_MODELS` + `NO_LANGUAGE_CODE`,
   `VoiceInfo` + voice list, `api_key`/`MISSING_KEY`/`PERMISSION_HINT`, `urllib_transport` (injectable),
   `ElevenLabsClient` (`list_models` GET /v1/models, `list_voices` GET /v2/voices paged, `synthesize` POST
   /v1/text-to-speech/{voice}/with-timestamps -> `Synthesis(audio, speech_end from alignment, request_id,
   chars from character-cost)`), `request_context` (previous/next text; `previous/next_request_ids` only for
   contiguous neighbours with a current clip of the SAME model, max 3), `voice_settings` fields, cost multiplier in
   `confirm_text`, `max_chars` check. `produce_clip(client, ...)` is the one place that calls `client.synthesize`
   and writes the clip; it takes `client=None` for cache-only runs.
3. Audio assembly (provider-neutral): `mix_plan` -> `Placement(path, start, duration)` for ok clips + skipped list;
   `timeline_segments` (absolute samples; overlapping clips form one island mixed with amix; cut at the video end);
   `timeline_graph` (`amovie=<bare name>`, `asetpts=PTS-STARTPTS`, exact `atrim`/`apad`, concat);
   `build_timeline_audio` (chunks of 60 segments, ffmpeg cwd = cache folder, graph from a file via
   `-/filter_complex`, parts joined by the concat demuxer re-encoded -> one mono FLAC exactly the video length);
   `build_mix_command(video, audio, output)` (video `-c:v copy`, AAC 192k stereo, no `-shortest`, original audio
   not mapped - D9/D22); `render` -> `<base>_vo<ext>`.
4. Synced preview: `preview_signature`, `build_preview` (same builder at 44.1 kHz mono s16), `clean_previews`,
   `apply_player_audio(send, query, path, hear_original)` (IPC: `audio-add <file> auto "vfast voiceover"`, remove our
   older track, `aid` + `mute`).

**Widgets**: `core/timeline_geom.py` (immutable `Viewport`, ticks, lanes, hit test, snap, drag, minimap),
`core/playhead.py` (`PlayheadPoller` 150/500 ms, gen counter, suspend for RangePreview), `widgets/timeline_view.py`
(generic canvas: ruler, background strip, item lanes, minimap; `_redraw_item` during drags; one palette `STYLES`),
`widgets/cue_timeline.py` (cues -> items, measured vs estimate length, stale/over/tight styles),
`widgets/mpv_embed.py` (+ `load(mute=)`, `set_mute`, `set_voiceover_audio` worker with retry, newest wish wins).

**Panel `panels/voiceover.py`**: PanedWindow [shared VideoPane | scrollable editor: cue editor (Start/End capture,
text, budget bar, "Generate" this cue), cue Treeview, voice ▾ (+ "Enter voice ID...") ↻ / model ▾ / speed ▾ /
Hear original], timeline full width, bottom bar summary + Fit cue / Full + Generate changed (-> Stop) / Render.
Threads never touch Tk: workers put `("clip"|"gen_done"|"render_done"|"lists"|"preview", ...)` on `self._jobs`,
`_poll_jobs` drains it every 50 ms. Typing: 150 ms commit, 600 ms full refresh, preview rebuild 800 ms after the last
change. Keys M (add at playhead), Ctrl+Up/Down.

**Planned, NOT built**: fit suggestions + End at / Fill span + holds with ripple and re-encode (phase 6), cutmap
suggestions (phase 5), timeline migration of Trim/Cut/Overlay (phase 7), undo/redo and loop one cue (ask first).

**Encoder note (user 2026-12-17 10:02: "catat dulu")**: Render encodes AAC with ffmpeg's native `aac` (55 min ~100 s
of the ~109 s render). Windows `aac_mf` measured ~4x faster (600 s audio: 5.9 s vs 25.7 s) but missing on Windows N
editions and not judged by ear. Not switched; decision deferred - see todo.

## Layout (from the mockup the user approved as "menarik")

Top bar: panel title, video file chip, "Voice: <name> · speed 1.00" chip, Spec ▾, summary
("4 cues · 1 over · 612 chars").
Row 1, left: mpv preview (largest area: start points are chosen while watching) with -1 s / +1 s /
frame step and time readout. Overlay tag in the preview is NOT possible (mpv HWND) - show the
active cue in the Tk area instead (or via the existing mpv Lua OSD mechanism, see [[cut-speed-ranges]]).
Row 1, right: **editor for the selected cue**: segmented Start at / End at / Fill span; Start and
End (optional) fields each with a ⏺ capture button; Slot readout; fixed-height scrollable text box;
**budget bar directly under the text box** (eyes don't leave the text) - e.g. "38 / 31 words · 7
over" + "≈ 15.1 s of 12.5 s · estimate"; fix chips when over: "Hold 1.7 s", "Speed 1.08x",
"Cut 7 words".
Row 2: the timeline (full width).
Row 3: cue list - # / Start / Slot / text (ellipsized) / budget "26/31 · 84 %" / status dot.
Bottom bar: "Generate will use ≈ N chars (k changed cues)", Generate changed (secondary), Render
(primary).
Narrow window (vfast minsize 760x520, see [[effects-panel]]): the editor drops below the preview.
Not measured yet.

Budget colours: green <= 90 % of slot, yellow 90-100 %, red > 100 %, grey = no slot.

## Comfort features (editor's point of view)

- Placing: ⏺ takes the playhead; **M** = add cue at playhead, then Enter focuses the text box;
  selecting a row/block seeks the preview there; drag block edges on the timeline.
- Writing: live budget per keystroke (~150 ms debounce); Ctrl+Up/Down moves between cues; text box
  height fixed (layout never jumps).
- Listening: Space plays from the selected cue with original audio muted (cue without audio plays
  picture only); loop one cue while rewriting. HOW to play a generated clip in sync inside mpv is
  UNDECIDED (options: mpv `audio-add` + offset, or a temporary mixed preview file) - prototype first.
- Safety: Ctrl+Z undo/redo for text and times (also undoes delete); autosave to the sidecar like
  other panels; Generate with missing key stays enabled and explains how to set the key.

## Cue suggestions from Cut (cutmap)

- **Cut render writes `<output base>.cutmap.json`** on success: the `plan_segments` result
  (`[[start, end, kind]]` on the SOURCE timeline), factor, audio mode, source total, output
  duration. Additive change in the Cut panel, no behaviour change.
- New pure `source_to_output(plan, factor)` in `core/cut.py`: output time = sum of keep durations +
  fast durations / factor before the point. Tested against the same plan the render uses.
- Suggestion rules (thresholds are guesses - calibrate on real lessons):
  1. one cue at output 0 (opening);
  2. one cue at the output start of each `keep` segment, **merging keeps separated only by short
     removals (< ~3 s)** - removing an "eee" is not a topic change;
  3. each `fast` segment -> optional "bridge" cue labelled "silent or one sentence";
  4. long keeps are not split automatically (content unknown); the budget shows the big slot.
- Accuracy: renders match the plan within ~0.2 s (Cut speed-up tests). Panel compares the opened
  file's duration with the cutmap's; warns when off by > ~0.5 s and then offers no suggestions.
- The same cutmap feeds the timeline's background lanes: speed-up ranges ("x3") and cut markers.
- Refresh never overwrites an edited cue (D15); unedited suggestions update or disappear.
- OPEN: Overlay output is named differently (`*_cut_overlay.mp4`): find the cutmap by stripping
  `_overlay`, plus a "Load cut map…" button as fallback. Effects renders with speed/fade change the
  duration -> warn, no suggestions.

## Phases (each ends with tests + a memory update; ask before starting the next)

0. Answer the open questions; read current ElevenLabs docs.
1. `core/voiceover.py`: spec schema, slot, budget + calibration, client with fake HTTP, cache,
   mixer (real ffmpeg test: clips at offsets, exact duration, video stream copied, no truncation).
2. `core/timeline_geom.py` + `core/playhead.py` with unit tests (fakes, no Tk).
3. `widgets/timeline_view.py` + CueTimeline: static draw, playhead, select, seek; then drag/resize,
   zoom/pan, minimap. Headless Tk tests with generated events + screenshots (incl. 760x520).
4. `panels/voiceover.py`: layout, cue list, editor, live budget, capture, Generate, Render;
   registry + sidebar; per-cue preview prototype.
5. Cutmap in the Cut render + `source_to_output` + suggestions + background lanes.
6. End at / Fill span anchors, fit chips, holds with ripple + re-encode path.
7. **Superseded by [[timeline-migration]] (no facade).** Old text: Migrate Trim to the generic timeline via a facade keeping `widgets/timeline.py`'s API
   (`set_ranges`, `set_fast_ranges`, `set_active`, `on_change`, `on_change_layer`, `on_scrub`) so
   panel code does not change; existing Cut/Trim tests are the safety net. Then Cut (two layers,
   badge/Simulate untouched), then Overlay (adds a timeline next to its still-frame canvas;
   placement to design then).
Later/maybe: waveform in blocks; different voice per cue.

## Risks / not verified
- Nothing here was run. Real mpv polling load, sync preview playback, and Indonesian voice quality
  (only the user's ears can judge) are unknown.
- Cut/Trim migration changes panels whose speed-up work is uncommitted and not click-tested -
  every migration needs a click-test by the user.
- All "≈" numbers (words/s, lead time, hold/speed caps, merge threshold) are rules of thumb.

## Change log
- 2026-12-23 05:11: Phase 7 superseded by [[timeline-migration]]; poller/nav glue moved to core/timeline_player.py.
- 2026-12-17 11:51: Pointer: Recorded engine (R1+R2) built, see [[voiceover-engines]]; ElevenLabs Free cannot use Rangga via API.
- 2026-12-17 05:15: Created from a design session in the YT Dosen Berarti project (strategy, fit
  ladder, anchor modes, text budget, layout, timeline architecture, cutmap suggestions, phases).
- 2026-12-17 05:21: Phase 0 (part 1) in a vfast session: plan checked against code, ElevenLabs docs read; findings in "Phase 0 findings". Open questions still unanswered.
- 2026-12-17 05:25: D21 model switchable (user answer) + its design consequences; other open questions still unanswered.
- 2026-12-17 05:27: Phase 0 closed (answers: model per video, audio dropped, order + English confirmed); phase 1 breakdown proposed, awaiting approval.
- 2026-12-17 07:23: Phase 1 done (core/voiceover.py, 37 tests, suite 199 OK); "Phase 1 result" with deviations; key read from registry too.
- 2026-12-17 07:32: Phase 2 done (timeline_geom + playhead, 33 tests, real-mpv IPC latency measured); "Phase 2 result".
- 2026-12-17 07:48: Phase 3 done (TimelineView + CueTimeline, 21 Tk tests, double-click bug fixed, screenshots); "Phase 3 result".
- 2026-12-17 11:23: Spec is v2 now (engine, recording, takes) - details in [[voiceover-engines]] R1 result.
- 2026-12-17 10:57: D23-D27 pointer row (voice sources) -> [[voiceover-engines]].
- 2026-12-17 10:02: "Architecture (as built)" replaces the planned architecture (layers, ElevenLabs seam, files on disk); encoder note (aac_mf deferred); 4b verified block moved back under 4b.
- 2026-12-17 09:50: Render command-line limit fixed: one chunked voice-track builder (graph files, amovie bare names, overlap islands mixed) for render + preview; 500-clip timings; aac_mf noted, not switched.
- 2026-12-17 09:20: Synced preview option B built (user choice): FLAC concat track in mpv, IPC swap, Hear original = track switch; 14 tests; render command-line limit noted.
- 2026-12-17 08:55: Phase 4b done: first live call (TTS-only key, error shapes, character-cost < len), Generate/Stop/Render, voice ID entry (Rangga saved), preview prototype A vs B measured (B + concat recommended, decision pending).
- 2026-12-17 08:24: Phase 4 plan-vs-code findings + split 4a/4b approved; phase 4a done (panel, voices client, 287 tests, real-mpv latency + 500-cue costs measured, drag/typing optimised); "Phase 4 ..." section.
