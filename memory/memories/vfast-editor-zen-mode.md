---
name: vfast-editor-zen-mode
description: Plan (not built) for a zen / immersive mode in vfast Editor - video fullscreen, timeline floating at the bottom on hover, right panel follows the selection; behaviour table, keys, technical risks to try first
metadata:
  type: project
  tier: T1
  created: 2026-12-24 08:29
  updated: 2026-12-24 08:50
---

# vfast Editor - zen mode (plan)

Status: **plan only, from a discussion on 2026-12-24. Nothing built or tried.** Builds on [[vfast-editor-clips]].

## Decided by the user
- Z1. Video fullscreen; the timeline floats at the bottom and appears when the pointer goes there.
- Z8. **Pause also brings up the timeline**, not only the pointer.
- Z11. **H hides timeline and right panel together, H again shows them** (not while typing). Not Tab. The pointer at the bottom also brings them back; a pause does not.
- Z2. **The right panel follows the selection, not the pointer.**

## Proposed by Claude, not objected to, not explicitly confirmed
Right panel:

| situation | panel |
|---|---|
| nothing selected | hidden; Project does not come up by itself |
| click on a clip, overlay or cue | floats at the right, above the timeline, as high as its content |
| click on another block | stays, content changes |
| Esc, or click on an empty part of the timeline | selection gone, panel gone |
| video plays | panel and timeline go, both come back on pause |
| typing | never goes by itself |
| dragging an overlay on the video | gone during the drag |
| recording | shrinks to time, bar and Stop |
| Render, Settings or Project opened | stays until closed |

- Z3. A pin keeps it, also while playing. Warnings are a small mark on the timeline and do not open the panel.
- Z4. F11 in and out. Esc in steps: end typing, drop the selection, leave zen mode.
- Z5. While playing: the timeline goes about 1 s after the pointer has left, never during a drag; hovering does not pause. While paused it stays, wherever the pointer is.
- Z9. H (Z11) is for a free view of the paused frame, e.g. text at the bottom.
  Dragging an overlay hides both; a pause the editor makes by itself for that does not bring up the timeline.
- Z5b. No header: Undo and Render move into the button row of the timeline.
- Z10. Space twice quickly (the user's way to find a split point) must not make anything flicker: after Play, timeline and panel stay until the video has played 1.5 s without a stop
  (value to be tried); a pause before that changes nothing; pointer on the timeline = never hidden. Not yet confirmed.
- Z12. A small "Hide (H)" button in the button row of the timeline; H in the F1 list.
- Z6. Panels solid, not see-through, in the first version.
- Z7. Built after the merge / split / mute phase, before packaging: it has to hold those buttons too. Order in [[vfast-editor-merge-split-audio]].

## Try first (throw-away script)
1. Pointer over the video: mpv's own window gets the mouse (`mpv_embed.py`, EnableWindow), Tk sees no motion there. Idea: read the pointer position on a timer.
2. mpv's own controls (`--osc=yes`, always visible) are at the bottom, where the timeline comes: switch them off in zen mode.
3. Tk frames over the embedded mpv: drawn on top, no flicker? See-through would need a separate window, which may take the keyboard focus.
4. 1366x768: panel + timeline hide much of the picture.

Code: `editor/layout.py` is a grid of header / stage + panel / bottom (stage and panel side by side), so zen mode needs a second arrangement of the same widgets.

## Change log
- 2026-12-24 08:50: Key decided: H instead of Tab.
- 2026-12-24 08:48: Z10 (delay after Play), Z11 (key open).
- 2026-12-24 08:42: Pause shows the timeline (user); Tab for both; voice phase no longer before it.
- 2026-12-24 08:29: Created from the discussion after phase 8.
