import os
import threading
import tkinter as tk
from typing import TYPE_CHECKING

import customtkinter as ctk

from core import segspec, settings
from core import spec as specmod
from core.media import list_videos, format_duration
from core.cut import (FACTOR_MAX, FACTOR_MIN, cut_speed_media, parse_ranges, parse_time, plan_segments,
                      ranges_payload)
from core.timeline_player import TimelinePlayer
from widgets.spec_bar import SpecBanner, ask_load_path, new_session, spec_menu
from widgets.range_timeline import RangeTimeline, TimelineBar
from widgets.preview_options import PreviewOptions
from widgets.segment_row_list import SegmentRowList
from widgets.video_pane import VideoPane

if TYPE_CHECKING:
    from app import App

_FACTORS = ("2x", "3x", "4x", "6x", "8x")

_SPEED_TIERS = {
    "fast": ("veryfast", 23),
    "balanced": ("fast", 18),
    "high": ("slow", 16),
}
REMOVE, FAST = 0, 1       # timeline tracks
_NEW_RANGE = 5.0          # seconds, a range added by double-click
_PUSH_MS = 150            # at most one badge update per this many ms


class CutPanel(ctk.CTkFrame):
    """Two-pane layout, not a single CTkScrollableFrame: the embedded mpv
    preview is a real Win32 child window (SetParent via --wid), and nesting
    that inside a Canvas-backed scrollable container (as CTkScrollableFrame
    does) breaks the embed — the native window ends up invisible/detached
    from its intended position.

    The two panes live in a `tk.PanedWindow` with a draggable sash (not a
    plain grid split) so the user can resize the video vs. the controls —
    defaults to a larger left/video pane. `MpvEmbed` always fills the left
    pane's full width (`sticky="ew"`) with height simply derived from that
    width via the video's own aspect ratio (`mpv_embed.py`'s own
    `<Configure>` handler) — no height cap, so dragging the sash or
    maximizing the window grows/shrinks the preview correctly in both
    dimensions together instead of ever pillarboxing.

    Left pane: `VideoPane` without transport buttons (video picker + `MpvEmbed`), never inside a scrolling
    container, since a foreign HWND can't live inside a `CTkScrollableFrame`'s Canvas.

    Right pane (`right`, scrollable): Remove ranges, Speed-up ranges (+ one global factor and audio
    choice), build speed, output, Run.

    Below both panes, full width: the zoomable timeline with the tracks Remove and Speed-up. The two row lists stay
    the data; the timeline is redrawn from them (`_refresh_timeline`) and writes into them (`_on_timeline_change`).
    At most one row is selected in total. Both lists start empty: every row is a range the user chose."""

    def __init__(self, parent, app: "App"):
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self._running = False
        self.videos = []
        self._push_job = None
        self._sim_suspended = False  # a row preview is running: simulate must not skip the frames it plays
        self.session = new_session(self, segspec.CutSession)
        self._build()
        self._refresh_files()
        self.tl_player.start()

    def _build(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # PanedWindow, not a grid column split: gives the user a draggable
        # sash to resize video vs. controls. bg matches the real root window
        # background (queried at build time) since PanedWindow is a plain Tk
        # widget with no CTk theming of its own.
        paned = tk.PanedWindow(self, orient="horizontal", sashwidth=6, sashrelief="raised",
                                bd=0, bg=self.winfo_toplevel().cget("bg"))
        paned.grid(row=0, column=0, sticky="nsew", padx=16, pady=(16, 6))

        # `stretch="always"`: the video pane keeps absorbing extra space when the window is resized,
        # rather than the sash staying pinned at a fixed pixel offset. `width=` only sets the
        # *initial* pane size; after that the user's drag (or window resize) decides it.
        pane = VideoPane(paned, self._on_video_change, controls=False)
        paned.add(pane, minsize=260, width=400, stretch="always")
        self.video_menu = pane.video_menu
        self.mpv_embed = pane.mpv_embed
        self.mpv_embed.log = self.app.log
        self.tl_player = TimelinePlayer(self.mpv_embed, self.after, self.after_cancel, self._on_playhead,
                                        log=self.app.log, tag="Cut", on_preview_end=self._resume_sim)
        self.timeline = RangeTimeline(self, ["Remove", "Speed-up"], ["remove", "speedup"], add_tracks={REMOVE, FAST},
                                      on_select=self._on_timeline_select, on_seek=self.tl_player.seek,
                                      on_change=self._on_timeline_change, on_add=self._on_timeline_add,
                                      on_mark=self._on_timeline_mark, on_delete=self._on_timeline_delete,
                                      on_deselect=self._on_timeline_deselect)
        self.mpv_embed.bind_keys(self.timeline.canvas)
        self.timeline.grid(row=1, column=0, sticky="ew", padx=16)
        TimelineBar(self, self.timeline).grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 10))

        right = ctk.CTkScrollableFrame(paned, fg_color="transparent")
        right.grid_columnconfigure(1, weight=1)
        # CTkScrollableFrame's real Tk parent-relationship is one level down
        # (it draws itself on an internal canvas inside `_parent_frame`,
        # which is the actual direct child of `paned`) — PanedWindow.add()
        # requires a direct child, so add that wrapper, not `right` itself.
        paned.add(right._parent_frame, minsize=220, width=345, stretch="always")

        head = ctk.CTkFrame(right, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(head, text="Cut & Speed", font=ctk.CTkFont(size=18, weight="bold")).pack(side="left")
        spec_menu(head, self._save_spec, self._load_spec, self._reset_spec).pack(side="right")

        self.banner = SpecBanner(right, on_keep=self._keep_spec)
        self.banner.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.banner.grid_remove()

        ctk.CTkLabel(right, text="Remove ranges:").grid(row=4, column=0, columnspan=2, sticky="w")
        self.segment_list = SegmentRowList(right, selectable=True,
                                            on_change=self._rows_changed,
                                            on_select=lambda i: self._on_select("remove", i),
                                            default_range=self._default_range,
                                            on_capture=lambda i, st: self._apply_mpv_time("remove", i, st),
                                            on_goto=self._on_goto,
                                            on_preview=self._preview_row)
        self.segment_list.grid(row=5, column=0, columnspan=2, sticky="ew")

        # Speed-up ranges: a second list on the same source timeline.
        ctk.CTkLabel(right, text="Speed-up ranges:").grid(row=6, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.fast_list = SegmentRowList(right, selectable=True,
                                        on_change=self._rows_changed,
                                        on_select=lambda i: self._on_select("fast", i),
                                        default_range=self._default_fast_range,
                                        on_capture=lambda i, st: self._apply_mpv_time("fast", i, st),
                                        on_goto=self._on_goto,
                                        on_preview=self._preview_fast_row,
                                        add_label="+ Add speed-up", noun="speed-up range")
        self.fast_list.grid(row=7, column=0, columnspan=2, sticky="ew")

        fast_opts = ctk.CTkFrame(right, fg_color="transparent")
        fast_opts.grid(row=8, column=0, columnspan=2, pady=(6, 0), sticky="w")
        ctk.CTkLabel(fast_opts, text="Speed:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.factor_menu = ctk.CTkOptionMenu(fast_opts, values=list(_FACTORS), width=80,
                                             command=lambda _: self._on_fast_option())
        self.factor_menu.set(_FACTORS[1])
        self.factor_menu.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(fast_opts, text="Audio in speed-up:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(6, 0))
        audio_row = ctk.CTkFrame(fast_opts, fg_color="transparent")
        audio_row.grid(row=1, column=1, sticky="w", pady=(6, 0))
        self.audio_var = ctk.StringVar(value="mute")
        self.audio_var.trace_add("write", lambda *_: self._on_fast_option())
        ctk.CTkRadioButton(audio_row, text="Mute", variable=self.audio_var, value="mute",
                           width=60).pack(side="left", padx=(0, 10))
        ctk.CTkRadioButton(audio_row, text="Keep", variable=self.audio_var, value="keep",
                           width=60).pack(side="left")

        self.actions = PreviewOptions(right, show_join=True)
        self.actions.grid(row=9, column=0, columnspan=2, pady=(8, 0), sticky="w")
        self.sim_var = ctk.BooleanVar(value=bool(settings.get("cut_simulate", False)))
        self.sim_var.trace_add("write", self._on_sim_toggle)
        ctk.CTkCheckBox(right, text="Simulate result (skip removed, speed up)", variable=self.sim_var,
                        checkbox_width=18, checkbox_height=18, font=ctk.CTkFont(size=12)).grid(
            row=10, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ctk.CTkLabel(right, text="A red REMOVED / green SPEED-UP tag shows inside the video over those ranges. "
                                 "▶ on a speed-up row previews it at the chosen speed (audio not muted). "
                                 "All times are on the original video.",
                     font=ctk.CTkFont(size=11), text_color="gray60", wraplength=320, justify="left",
                     anchor="w").grid(row=11, column=0, columnspan=2, sticky="w", pady=(2, 0))

        speed_frame = ctk.CTkFrame(right, fg_color="transparent")
        speed_frame.grid(row=12, column=0, columnspan=2, pady=(8, 0), sticky="w")
        ctk.CTkLabel(speed_frame, text="Build speed:").pack(side="left", padx=(0, 12))
        saved = settings.get("cut_quality", "balanced")
        self.speed_var = ctk.StringVar(value=saved if saved in _SPEED_TIERS else "balanced")
        self.speed_var.trace_add("write", lambda *_: settings.set("cut_quality", self.speed_var.get()))
        ctk.CTkRadioButton(speed_frame, text="Fast", variable=self.speed_var,
                           value="fast").pack(side="left", padx=(0, 12))
        ctk.CTkRadioButton(speed_frame, text="Balanced", variable=self.speed_var,
                           value="balanced").pack(side="left", padx=(0, 12))
        ctk.CTkRadioButton(speed_frame, text="High Quality", variable=self.speed_var,
                           value="high").pack(side="left")

        output_frame = ctk.CTkFrame(right, fg_color="transparent")
        output_frame.grid(row=13, column=0, columnspan=2, pady=(8, 4), sticky="ew")
        output_frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(output_frame, text="Output filename:").grid(row=0, column=0, sticky="w")
        self.output_entry = ctk.CTkEntry(output_frame)
        self.output_entry.grid(row=0, column=1, padx=8, sticky="ew")

        run_btn = ctk.CTkButton(right, text="Run Cut", command=self._run)
        run_btn.grid(row=14, column=1, pady=(12, 4), sticky="e")

    def _refresh_files(self):
        project_dir = self.app.project.project_dir
        self.videos = list_videos(project_dir) if project_dir else []
        self.video_menu.configure(values=[v.name for v in self.videos] or ["(no videos found)"])
        self.video_menu.set(self.app.preferred_video(self.videos))
        self._on_video_change()

    def _current_video(self):
        name = self.video_menu.get()
        media = next((v for v in self.videos if v.name == name), None)
        if media:
            self.app.selected_video = media.path  # survives switching panels
        return media

    def _on_video_change(self):
        self.tl_player.stop_preview()
        self._sim_suspended = False
        self._persist()  # whatever is typed belongs to the video being left
        media = self._current_video()
        duration = media.duration if media else 0.0
        self.session.switch_video(media.path if media else None)
        self.timeline.load_video(media.path if media else None, duration)
        with self.session.applying():
            self._sync_widgets()
        if media:
            fp = specmod.fingerprint(media.path, media.duration, media.width, media.height)
            if fp:
                self.session.apply_probe(self.session.generation, fp)
        self._show_issues()
        self.output_entry.delete(0, "end")
        if media:
            base, ext = os.path.splitext(media.name)
            self.output_entry.insert(0, f"{base}_cut{ext}")
            self.mpv_embed.set_aspect(media.width, media.height)
            try:
                self.mpv_embed.load(media.path)
            except OSError as e:
                self.app.log(f"[Cut] Failed to start mpv preview: {e}")
            self.tl_player.poller.jumped(0.0)
        else:
            self.mpv_embed.stop()

    def _default_range(self) -> tuple[str, str]:
        return self._range_after([e for s, e in self._parsed_ranges() if e > 0])

    def _duration(self) -> float:
        """Duration of the spec's video (not the dropdown's: while switching, rows still belong to the old one)."""
        media = next((v for v in self.videos if v.path == self.session.video), None) or self._current_video()
        return media.duration if media else 0.0

    def _range_after(self, existing: list[float]) -> tuple[str, str]:
        duration = self._duration()
        start = min(max(existing, default=0.0), duration)
        end = min(start + 5.0, duration)
        if end <= start:
            start = max(duration - 5.0, 0.0)
            end = duration
        return format_duration(start), format_duration(end)

    def _default_fast_range(self) -> tuple[str, str]:
        return self._range_after([e for s, e in self._parsed_ranges(self.fast_list) if e > 0])

    def _parsed_ranges(self, lst=None):
        ranges = []
        for start, end in (lst or self.segment_list).get_segments():
            try:
                s, e = parse_time(start), parse_time(end)
            except ValueError:
                s, e = 0.0, 0.0
            ranges.append((s, e))
        return ranges

    def _on_fast_option(self):
        self._rows_changed()  # the speed is part of the block labels

    # ---- on-video badge + Simulate result (mpv script, see assets/mpv/vfast_ranges.lua) ----
    def _on_sim_toggle(self, *_):
        settings.set("cut_simulate", self.sim_var.get())
        self._schedule_push(0)

    def _schedule_push(self, delay: int = _PUSH_MS):
        """Every edit and every mouse move of a drag lands here. A push already on its way is not put off (it reads
        the rows when it fires), so the tag in the video keeps up with a drag that never pauses."""
        try:
            if self._push_job is not None:
                if delay >= _PUSH_MS:
                    return
                self.after_cancel(self._push_job)
            self._push_job = self.after(delay, self._push_ranges)
        except tk.TclError:  # panel already destroyed
            self._push_job = None

    def _push_ranges(self):
        """Send the render's own plan to the player (badge always, simulation if switched on)."""
        self._push_job = None
        if not self.mpv_embed.is_running():
            return
        media = next((v for v in self.videos if v.name == self.video_menu.get()), None)
        if not media or media.duration <= 0:
            self.mpv_embed.set_ranges(None, sim=False)
            return
        plan = plan_segments(self.segment_list.get_segments(), self.fast_list.get_segments(), media.duration)
        payload = ranges_payload(plan, media.duration, self._factor(), self.audio_var.get())
        self.mpv_embed.set_ranges(payload, sim=self.sim_var.get() and not self._sim_suspended)

    def _suspend_sim(self):
        if self.sim_var.get() and not self._sim_suspended:
            self._sim_suspended = True
            self.mpv_embed.set_simulate(False)

    def _resume_sim(self):
        if self._sim_suspended:
            self._sim_suspended = False
            self.mpv_embed.set_simulate(self.sim_var.get())

    def _factor(self) -> float:
        try:
            return float(self.factor_menu.get().rstrip("x"))
        except ValueError:
            return 3.0

    def _set_factor_menu(self, text: str):
        label = f"{text}x"
        values = list(_FACTORS)
        if label not in values:  # a hand-edited spec value: show it rather than silently replacing it
            values.append(label)
        self.factor_menu.configure(values=values)
        self.factor_menu.set(label)

    # ---- spec (<video>.cut.json) ----
    def _sync_widgets(self):
        """spec -> widgets. Call inside `session.applying()` so nothing writes back."""
        self.segment_list.clear()
        for start, end in self.session.spec["ranges"]:
            self.segment_list.add_row(start, end)
            if not start and not end:  # add_row would replace an empty pair by the default range
                self.segment_list.set_row(len(self.segment_list.rows) - 1, "", "")
        self.fast_list.clear()
        for start, end in self.session.spec["fast"]:
            self.fast_list.add_row(start, end)
            if not start and not end:
                self.fast_list.set_row(len(self.fast_list.rows) - 1, "", "")
        self._set_factor_menu(self.session.spec["fast_factor"])
        self.audio_var.set(self.session.spec["fast_audio"])
        self.segment_list.clear_selection()  # nothing selected: a stray I / O / Delete key changes nothing
        self.fast_list.clear_selection()
        self._rows_changed()

    def _persist(self):
        """widgets -> spec."""
        self._schedule_push()
        if self.session.video is None:
            return
        try:
            rows = [list(r) for r in self.segment_list.get_segments()]
        except tk.TclError:
            return  # widgets already gone
        fast = [list(r) for r in self.fast_list.get_segments()]
        self.session.update(ranges=rows, fast=fast, fast_factor=self.factor_menu.get().rstrip("x"),
                            fast_audio=self.audio_var.get())
        self.session.revalidate()
        self._show_issues()

    def _show_issues(self):
        s = self.session
        msgs = list(s.warnings) + [i.message for i in s.issues] + ([s.save_error] if s.save_error else [])
        self.banner.show(msgs, can_keep=any(i.kind in ("file_changed", "resolution_changed") for i in s.issues))

    def _keep_spec(self):
        self.session.accept_source()
        self._show_issues()

    def _reset_spec(self):
        self.session.reset()
        with self.session.applying():
            self._sync_widgets()
        self._show_issues()

    def _save_spec(self):
        media = self._current_video()
        if not media:
            self.app.log("[Cut] No video selected.")
            return
        self._persist()
        path = self.session.default_export_path()  # always next to the video, named after it
        try:
            self.session.export_to(path)
            self.app.log(f"[Cut] Spec saved: {path}")
        except OSError as e:
            self.app.log(f"[Cut] Could not save spec: {e}")

    def _load_spec(self):
        media = self._current_video()
        if not media:
            self.app.log("[Cut] No video selected.")
            return
        path = ask_load_path(media.path, "Cut")
        if not path:
            return
        ok, warns = self.session.import_from(path)
        for w in warns:
            self.app.log(f"[Cut] {os.path.basename(path)}: {w}")
        if ok:
            with self.session.applying():
                self._sync_widgets()
            self.app.log(f"[Cut] Spec loaded: {os.path.basename(path)}")
        self._show_issues()

    def destroy(self):
        # Navigation destroys the panel: persist what is typed (an entry may not have lost focus yet).
        try:
            self.tl_player.stop()
            self._persist()
            if self._push_job is not None:  # after _persist, which schedules one
                self.after_cancel(self._push_job)
            self.session.flush()
        except Exception:
            pass
        super().destroy()

    def _on_select(self, layer: str, idx: int):
        # one selected row in total: the other list drops its selection
        (self.fast_list if layer == "remove" else self.segment_list).clear_selection()
        self._refresh_timeline(reveal=True)

    # ---- jump to / preview a range ----
    def _preview_row(self, idx: int):
        rows = self.segment_list.get_segments()
        if idx >= len(rows):
            return
        media = self._current_video()
        self._suspend_sim()  # a removed range must play its removed frames
        self.tl_player.preview(rows[idx][0], rows[idx][1], join=self.actions.join,
                               duration=media.duration if media else 0.0)
        if not self.tl_player.nav.previewing:
            self._resume_sim()

    def _preview_fast_row(self, idx: int):
        rows = self.fast_list.get_segments()
        if idx >= len(rows):
            return
        media = self._current_video()
        self._suspend_sim()  # the preview sets its own speed
        self.tl_player.preview(rows[idx][0], rows[idx][1], duration=media.duration if media else 0.0,
                               speed=self._factor())
        if not self.tl_player.nav.previewing:
            self._resume_sim()

    def _on_goto(self, idx: int, is_start: bool, seconds: float, explicit: bool):
        if explicit or self.actions.jump_on_focus:
            self.tl_player.goto(seconds)

    # ---- rows <-> timeline ----
    def _list(self, track: int) -> SegmentRowList:
        return self.fast_list if track == FAST else self.segment_list

    def _selection(self):
        """(track, row) of the one selected row, or None."""
        return next(((k, self._list(k).selected_index) for k in (REMOVE, FAST)
                     if self._list(k).selected_index is not None), None)

    def _refresh_timeline(self, reveal: bool = False):
        """rows -> timeline."""
        speed = self.factor_menu.get()
        self.timeline.set_rows([self.segment_list.get_segments(), self.fast_list.get_segments()], self._selection(),
                               labels=lambda k, i: f"{i + 1} · {speed}" if k == FAST else str(i + 1))
        if reveal and self._selection():
            self.timeline.select_row(*self._selection())

    def _rows_changed(self):
        self._persist()
        self._refresh_timeline()

    def _on_playhead(self, seconds):
        try:
            self.timeline.set_playhead(seconds)
        except tk.TclError:  # an answer that arrived after the panel was destroyed
            pass

    def _on_timeline_select(self, track: int, row: int):
        self._list(track).select(row)

    def _on_timeline_change(self, track: int, row: int, start: float, end: float, final: bool):
        self._list(track).set_row(row, format_duration(start), format_duration(end))
        if final:
            self._rows_changed()
        else:  # while dragging only the fields and the tag in the video follow; the spec is written once
            self._schedule_push()

    def _on_timeline_add(self, track: int, seconds: float, end: float | None = None):
        if end is None:
            dur = self._duration()
            seconds = min(seconds, max(dur - 0.1, 0.0))
            end = min(seconds + _NEW_RANGE, dur)
        self._list(track).add_row(format_duration(seconds), format_duration(end))

    def _on_timeline_deselect(self):
        self.segment_list.clear_selection()
        self.fast_list.clear_selection()
        self._refresh_timeline()

    def _on_timeline_mark(self, track: int, row: int, is_start: bool):
        self._apply_mpv_time("fast" if track == FAST else "remove", row, is_start)

    def _on_timeline_delete(self, track: int, row: int):
        lst = self._list(track)
        before = len(lst.rows)
        lst.request_delete(row)
        if len(lst.rows) < before:  # no next row takes over: a held Delete key must not empty the list
            lst.clear_selection()
            self._refresh_timeline()

    def _apply_mpv_time(self, layer: str, idx: int, is_start: bool):
        if not self.mpv_embed.is_running():
            self.app.log("[Cut] mpv preview is not running.")
            return

        def on_result(seconds):
            if seconds is None:
                self.app.log("[Cut] Could not read mpv position — try again.")
                return
            lst = self.fast_list if layer == "fast" else self.segment_list
            if idx >= len(lst.rows):
                return
            start_str, end_str = lst.get_segments()[idx]
            if is_start:
                start_str = format_duration(seconds)
            else:
                end_str = format_duration(seconds)
            lst.set_row(idx, start_str, end_str)
            self._rows_changed()  # set_row() doesn't fire on_change itself

        self.mpv_embed.get_time_pos_async(on_result)

    def _run(self):
        if self._running:
            return
        if not self.app.ensure_project_dir():
            return
        media = self._current_video()
        if not media:
            self.app.log("[Cut] No video selected.")
            return

        duration = media.duration
        segments, fast = self.segment_list.get_segments(), self.fast_list.get_segments()
        if not segments and not parse_ranges(fast, duration):
            self.app.log("[Cut] Add at least one range to remove or speed up.")
            return
        factor, audio = self._factor(), self.audio_var.get()
        if parse_ranges(fast, duration) and not FACTOR_MIN <= factor <= FACTOR_MAX:
            self.app.log(f"[Cut] Speed must be between {FACTOR_MIN:g}x and {FACTOR_MAX:g}x.")
            return

        output_name = self.output_entry.get().strip()
        if not output_name:
            self.app.log("[Cut] Output filename required.")
            return
        output_path = os.path.join(self.app.project.project_dir, output_name)
        preset, crf = _SPEED_TIERS[self.speed_var.get()]

        self._running = True

        def worker():
            try:
                ok = cut_speed_media(media.path, segments, fast, factor, audio, duration, output_path,
                                     log=self.app.log, preset=preset, crf=crf)
                if ok:
                    self.app.log_result(f"[Cut] Done: {os.path.basename(output_path)}", output_path)
            finally:
                self._running = False

        threading.Thread(target=worker, daemon=True).start()
