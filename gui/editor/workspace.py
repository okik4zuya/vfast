"""One open video at work: the layout plus player, live overlays, moving an overlay, saving and rendering."""
import os
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from core import editspec as es
from core.cut import ranges_payload
from core.live_overlay import LiveOverlay
from core.overlay_assets import effect_size, image_size
from core.play import play
from core.timeline_player import TimelinePlayer
from core.voiceover import clip_path, time_or_none
from editor import recent, theme
from editor.cue_player import CuePlayer
from editor.eleven import Eleven
from editor.layout import Layout
from editor.recording import Mics, Recording
from editor.render_job import RenderJob
from editor.still import Still, active, grab

ROTATE = {0: "", 90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}
IMAGES = [("Images", "*.png *.jpg *.jpeg *.webp *.bmp"), ("All files", "*.*")]
PUSH_MS = 120             # the preview follows a change this fast


class Workspace(Layout):
    def __init__(self, parent, model, post, on_open):
        """post(fn): run fn on the Tk thread; on_open(): the user wants another video."""
        self.post, self.open_other = post, on_open
        self.t = 0.0                          # where the playhead is
        self.result_view = False
        self._still_wish = 0                  # number of the newest wish for a still frame
        self._push_job = self._load_job = self._voice_job = None
        self._graph = self._ranges = None     # what the player has
        super().__init__(parent, model, RenderJob(post, self._render_changed))
        self.live = LiveOverlay()
        self.embed = self.stage.embed
        self.player = TimelinePlayer(self.embed, self.after, self.after_cancel, self._player_at,
                                     log=lambda text: None, tag="Editor")
        self.mics = Mics(post, self._voice_changed)
        self.eleven = Eleven(model, post, self._voice_changed, self._ask_generate)
        self.cue_player = CuePlayer(self.embed, post, self._cue_player_changed)
        self.rec = Recording(model, post, self.after, self.after_cancel, self.cue_player, self._voice_changed)
        self._sim = False                     # what the player was told last
        src = model.source
        self.stage.set_video_size(src.width, src.height)
        self.timeline.set_fps(float(src.fps))
        model.on_change, model.on_select, model.on_saved = self._changed, self._selected, self.refresh_header
        self.timeline.refresh()
        self.show_selected()
        self.t = min(recent.position(src.path), max(model.total - 0.5, 0.0))
        self.timeline.set_playhead(self.t)
        self._load_job = self.after(60, self._load_player)

    # ---- player ----------------------------------------------------------------------------------------------
    def _load_player(self):
        self._load_job = None
        src = self.model.source
        self._graph = self._make_graph()
        options = ("--pause",) + (("--video-rotate=no",) if src.rotation else ())
        try:
            self.embed.load(src.path, start=f"{self.t:.3f}", vf=self._graph, options=options)
        except OSError as exc:
            self.toast(f"The player could not be started: {exc}")
            return
        self._push_ranges()
        self.player.start()
        self.embed.surface.focus_set()

    def _player_at(self, t):
        if t is None or self.moving:
            return
        self.t = t
        self.timeline.set_playhead(t)

    def seek(self, t: float, final: bool = True):
        self.end_move()
        if self.cue_player.cue:
            self.cue_player.stop(back=False)
        self.t = t
        self.player.seek(t, final)

    def with_playhead(self, do):
        """do(seconds): exact also while the video plays."""
        if self.timeline.playing and not self.moving:
            self.embed.get_time_pos_async(lambda t: do(self.t if t is None else t))
        else:
            do(self.t)

    def _make_graph(self) -> str:
        return self.live.graph(self.model.spec["overlay"], self.model.total, ROTATE[self.model.source.rotation])

    def _push_soon(self):
        if self._push_job is None:
            self._push_job = self.after(PUSH_MS, self._push)

    def _push(self):
        self._push_job = None
        graph = self._make_graph()
        if graph != self._graph:
            self._graph = graph
            self.embed.set_video_filter(graph)
        self._push_ranges()

    def _push_ranges(self):
        m = self.model
        payload = ranges_payload(es.plan_of(m.spec, m.total), m.total, es.factor_of(m.spec), m.spec["fast_audio"])
        if payload != self._ranges:
            self._ranges = payload
            self.embed.set_ranges(payload, sim=self._sim)

    def toggle_result(self):
        self.end_move()
        self.result_view = not self.result_view
        self.show_result_button(self.result_view)
        self._cue_player_changed()

    def _cue_player_changed(self):
        """A cue is always heard with the picture as it will be: cuts skipped, speed-ups fast."""
        sim = self.result_view or self.cue_player.active
        if sim != self._sim:
            self._sim = sim
            self.embed.set_simulate(sim)
        self._voice_changed()

    # ---- the model changed -------------------------------------------------------------------------------------
    def _changed(self):
        self.timeline.refresh()
        self.page.sync()
        self.refresh_header()
        self._push_soon()
        self._sync_still()

    def _selected(self):
        self._sync_still()
        self.timeline.show_selection()
        self.show_selected()

    def add_here(self, track: str):
        self.with_playhead(lambda t: self.add_at(track, t))

    def add_at(self, track: str, t: float):
        if track == "overlay":
            self.popup_overlay(t)
        else:
            self._added(self.model.add(track, t))

    def add_overlay(self, kind: str):
        at, self._add_time = self._add_time, None
        fields = {}
        if kind == "image":
            path = self.ask_image()
            if not path:
                return
            fields["path"] = path

        def add(t):
            self._added(self.model.add("overlay", t, kind, **fields))
        self.with_playhead(add) if at is None else add(at)

    def _added(self, row_id):
        if row_id is None:
            self.toast("There is no room for a block at the end of the video.")

    def ask_image(self) -> str:
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="Image", filetypes=IMAGES)
        if path and image_size(path) is None:
            self.toast(f"{os.path.basename(path)} is not a picture that can be used.")
            return ""
        return path

    def mark(self, is_start: bool):
        key = self.model.selected
        if key is None:
            return

        def do(t):
            if self.model.selected == key and not self.model.mark(*key, is_start, t):
                self.toast("Start must be before End." if key[0] != "voice" else "A cue has only a Start.")
        self.with_playhead(do)

    def delete_selected(self):
        if self.model.selected == ("voice", self.rec.cue) and self.rec.busy:
            self.toast("Stop the recording first.")
        elif self.model.selected:
            self.model.delete(*self.model.selected)

    def undo(self):
        self.page.commit()
        self.model.undo()

    def redo(self):
        self.page.commit()
        self.model.redo()

    def drop_notices(self):
        self.model.notices = []
        self.page.sync()

    # ---- voice --------------------------------------------------------------------------------------------------------
    def _voice_changed(self):
        """Later, once: it may be called while a page is being built or from one of its buttons."""
        if self._voice_job is None:
            self._voice_job = self.after_idle(self._show_voice)

    def _show_voice(self):
        self._voice_job = None
        if self.page is not None:                  # else one is being built, and shows the newest state by itself
            self.page.sync()
        self.show_recording()

    def show_recording(self):
        """In the header, because the user may look at another page meanwhile."""
        if self.rec.busy:
            text = {"count": f"● {self.rec.count}", "rec": f"■ Stop  {self.rec.seconds:.0f} s", "finish": "Finishing…"}[self.rec.state]
            self.rec_button.configure(text=text, state="normal" if self.rec.active else "disabled", text_color=theme.REC)
            if not self.rec_button.winfo_manager():
                self.rec_button.pack(side="left", padx=8)
        elif self.rec_button.winfo_manager():
            self.rec_button.pack_forget()

    def stop_recording(self):
        self.rec.stop()

    @property
    def cue_id(self) -> str:
        return self.model.selected[1] if self.model.selected and self.model.selected[0] == "voice" else ""

    def _cue_start(self, cue_id: str) -> float | None:
        """Where its picture starts: at the cut when the cue lies in a removed part."""
        t = time_or_none(self.model.row("voice", cue_id)["start"])
        return self.model.tmap.next_kept(t) if t is not None and t < self.model.total else None

    def record(self):
        cid = self.cue_id
        if not cid or self.rec.busy:
            return
        self.end_move()
        self.cue_player.stop()
        self.page.commit()
        start = self._cue_start(cid)
        why = self.rec.start(cid, self.mics.ready, self.t if start is None else start)
        if why:
            self.toast(why)

    def record_key(self):
        if self.rec.busy:
            self.rec.stop()
        elif self.cue_id and self.model.spec["voice"]["engine"] == "recorded":
            self.record()

    def toggle_cue(self):
        """The selected cue, heard with its picture."""
        cid, m = self.cue_id, self.model
        if self.cue_player.cue:
            self.cue_player.stop()
        elif cid and not self.rec.busy:
            self.end_move()
            start, path = self._cue_start(cid), clip_path(m.row("voice", cid), m.spec["voice"], m.home)
            if start is None:
                self.toast("Nothing of the video is left where this cue starts.")
            elif path and os.path.isfile(path):
                self.cue_player.play(cid, path, start, m.spec["original"] != "keep")

    def generate(self, cue_id: str = ""):
        self.page.commit()
        self.eleven.generate(cue_id or self.cue_id)

    def _ask_generate(self, text: str) -> bool:
        return messagebox.askyesno("Generate", text, parent=self.winfo_toplevel())

    def fix(self, w):
        """The button of a warning. What takes time or credits is done here, the rest by the model."""
        if w.kind == "leftover":
            self.rec.recover(w.id)
        elif w.fix == "Generate again":
            self.show_block(w.track, w.id)               # its progress and its problems are shown there
            self.generate(w.id)
        else:
            self.model.fix(w)

    def discard(self, w):
        self.rec.discard(w.id)

    # ---- moving an overlay -----------------------------------------------------------------------------------------
    def toggle_move(self):
        if self.moving:
            self.end_move()
            return
        key, src = self.model.selected, self.model.source
        fx = self.model.current
        if not key or key[0] != "overlay" or effect_size(fx) is None:
            self.toast("This overlay is not complete yet.")
            return
        span = self.model.span(*key)
        if span is None:
            self.toast("Its times cannot be used.")
            return
        frame = 1 / float(src.fps)
        t = self.t if span[0] <= self.t < span[1] else span[0]
        t = min(t, max(self.model.total - frame, 0.0))
        self.player.goto(t)                       # pauses it too
        self.t = t
        self.timeline.set_playhead(t)
        self._still_wish += 1
        wish = self._still_wish
        self.toast("Loading the picture…")

        def work():
            try:
                img = grab(src.path, t, frame)
            except OSError:
                img = None
            self.post(lambda: self._show_still(wish, img, t))
        threading.Thread(target=work, daemon=True).start()

    def _show_still(self, wish: int, img, t: float):
        if wish != self._still_wish or not (self.model.selected and self.model.selected[0] == "overlay"):
            return
        if img is None:
            self.toast("This frame of the video could not be read.")
            return
        self.toast("")
        self.moving = True
        m = self.model
        self.stage.show_still(Still(img, t, m.source.width, m.total), m.spec["overlay"], m.selected[1])
        self.page.sync()

    def _sync_still(self):
        if not self.moving:
            return
        m = self.model
        if m.selected and m.selected[0] == "overlay" and active(m.current, self.stage.still.seconds, m.total):
            self.stage.update_still(m.spec["overlay"], m.selected[1])
        else:
            self.end_move()

    def end_move(self):
        self._still_wish += 1
        if self.moving:
            self.moving = False
            self.stage.hide_still()
            self._push()
            self.page.sync()

    def placed(self, box: dict):
        if self.model.selected and self.model.selected[0] == "overlay":
            self.model.place(self.model.selected[1], **box)

    def picked(self, x: float, y: float):
        """A click beside the box: the topmost other overlay there."""
        m = self.model
        for fx in reversed(m.spec["overlay"]):
            size = effect_size(fx) if active(fx, self.stage.still.seconds, m.total) else None
            if size and 0 <= x - int(fx["x"]) <= size[0] and 0 <= y - int(fx["y"]) <= size[1]:
                m.select("overlay", fx["id"])
                return

    # ---- keys (window.py calls these) ----------------------------------------------------------------------------------
    def play_pause(self):
        self.end_move()
        if self.cue_player.cue:
            self.cue_player.stop()
            return
        self.embed.toggle_pause()

    def step(self, seconds: float):
        self.end_move()
        if self.cue_player.cue:
            self.cue_player.stop(back=False)
        self.embed.seek_relative(seconds)

    def go_start(self):
        self.seek(0.0)

    def go_end(self):
        self.seek(max(self.model.total - 1 / float(self.model.source.fps), 0.0))

    def escape(self):
        if self.moving:
            self.end_move()
        else:
            self.model.select(None)
            self.show_selected()

    # ---- render -----------------------------------------------------------------------------------------------------------
    def start_render(self):
        if self.rec.busy:
            self.toast("Stop the recording first.")
            return
        self.page.commit()
        self.model.save_now()
        self.job.start(self.model.video, self.model.spec)

    def _render_changed(self):
        self.page.sync() if self.showing_render else None
        self.refresh_header()
        if not self.showing_render and self.job.state in ("done", "failed"):
            self.toast("The render is finished." if self.job.state == "done" else "The render failed.")

    def play_result(self):
        try:
            play(self.job.result.output)
        except OSError as exc:
            self.toast(f"The player could not be started: {exc}")

    def open_result_folder(self):
        show_in_folder(self.job.result.output)

    # ---- file ---------------------------------------------------------------------------------------------------------------
    def open_location(self):
        show_in_folder(self.model.video)

    def save_again(self):
        self.model.save_now()

    def can_leave(self) -> bool:
        """Everything saved and no render left behind; False = the user wants to stay."""
        top = self.winfo_toplevel()
        self.page.commit()
        if self.rec.active and not messagebox.askyesno("Recording", "A cue is being recorded. Stop and keep what was said so far?",
                                                       parent=top):
            return False
        self.rec.settle()
        if self.job.running:
            if not messagebox.askyesno("Rendering", "The video is still being rendered. Stop it?", parent=top):
                return False
            self.job.stop_and_wait()
        if not self.model.save_now():
            return messagebox.askyesno("Not saved", "The last changes could not be saved beside the video. Leave anyway "
                                                    "and lose them?", icon="warning", parent=top)
        return True

    def leave(self):
        """After can_leave()."""
        self._still_wish += 1
        for job in (self._push_job, self._load_job, self._toast_job, self._voice_job):
            if job is not None:
                self.after_cancel(job)
        self.job.on_change = lambda: None
        self.eleven.closed = True
        self.cue_player.close()
        self.player.stop()
        recent.remember(self.model.video, self.t)
        self.model.on_change = self.model.on_select = self.model.on_saved = lambda: None
        self.model.close()
        self.embed.stop()
        self.live.close()
        self.destroy()


def show_in_folder(path: str):
    try:
        if os.path.exists(path):
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        else:
            os.startfile(os.path.dirname(path))
    except (OSError, tk.TclError):
        pass
