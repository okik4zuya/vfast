"""The picture: the embedded mpv, or (while an overlay is moved) a still frame on which its box can be dragged. Nothing
can be drawn over the mpv window, so the two take turns."""
import tkinter as tk

import customtkinter as ctk
from PIL import ImageTk

from core.overlay_assets import effect_size
from editor import theme
from editor.clip_embed import ClipEmbed

GRIP = 9                  # px: a corner can be grabbed this close


class Stage(ctk.CTkFrame):
    def __init__(self, parent, on_place, on_pick, on_done):
        """on_place(box): the overlay was dropped, box = its new x, y (and w, h); on_pick(x, y): a click beside it, in
        video pixels; on_done(): the user is finished."""
        super().__init__(parent, fg_color=theme.VIDEO_BG, corner_radius=0)
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.on_place, self.on_pick, self.on_done = on_place, on_pick, on_done
        self.on_drag = lambda: None               # the box begins to move, or was let go
        self.embed = ClipEmbed(self)
        self.canvas = tk.Canvas(self, bg=theme.VIDEO_BG, highlightthickness=0)
        self.video_size = (16, 9)
        self.sound = None                         # editor/sound_panel.py, instead of the picture of an audio project
        self.still = None
        self._effects, self._id, self._photo, self._drag, self._box = [], "", None, None, None
        self._area = (0, 0, 1, 1)                 # x, y, w, h of the picture on the canvas
        self._show_player()
        self.bind("<Configure>", self._on_resize)
        self.canvas.bind("<Configure>", lambda e: self._paint())
        for seq, fn in (("<ButtonPress-1>", self._press), ("<B1-Motion>", self._motion), ("<ButtonRelease-1>", self._release),
                        ("<Motion>", self._hover), ("<Double-Button-1>", self._press)):
            self.canvas.bind(seq, fn)

    def set_video_size(self, width: int, height: int):
        self.video_size = (width, height)
        self.embed.set_aspect(width, height)

    def show_sound(self, panel):
        self.sound = panel
        self.embed.place_forget()
        panel.place(relx=0.5, rely=0.5, anchor="center")

    def _on_resize(self, event):
        if event.widget in (self, getattr(self, "_canvas", None)):
            self.embed.set_max_height(max(event.height, 40))

    def _show_player(self):
        self.canvas.place_forget()
        if self.sound is not None:
            return
        self.embed.place(relx=0.5, rely=0.5, anchor="center", relwidth=1)

    # ---- still frame ---------------------------------------------------------------------------------------
    @property
    def moving(self) -> bool:
        return self.still is not None

    @property
    def dragging(self) -> bool:
        return self._drag is not None and self._drag["moved"]

    def show_still(self, still, effects: list[dict], row_id: str):
        self.still = still
        self.canvas.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.embed.place_forget()
        self.update_still(effects, row_id)
        self.canvas.focus_set()

    def update_still(self, effects: list[dict], row_id: str):
        self._effects, self._id = effects, row_id
        if self._drag is None:
            self._box = None
        self._paint()

    def hide_still(self):
        if self.still is not None:
            self.still = self._photo = self._drag = self._box = None
            self.canvas.delete("all")
            self._show_player()

    @property
    def _fx(self) -> dict | None:
        return next((fx for fx in self._effects if fx["id"] == self._id), None)

    def _current_box(self) -> tuple | None:
        """(x, y, w, h) in video pixels, as it is being dragged or as it is in the edit."""
        fx = self._fx
        if self._box is not None:
            return self._box
        size = effect_size(fx) if fx else None
        return (int(fx["x"]), int(fx["y"]), *size) if size else None

    @property
    def _scale(self) -> float:
        return self._area[2] / self.video_size[0]

    def _paint(self):
        if self.still is None:
            return
        c = self.canvas
        cw, ch = max(c.winfo_width(), 2), max(c.winfo_height(), 2)
        k = min(cw / self.video_size[0], ch / self.video_size[1])
        w, h = max(round(self.video_size[0] * k), 1), max(round(self.video_size[1] * k), 1)
        self._area = ((cw - w) // 2, (ch - h) // 2, w, h)
        box, effects = self._current_box(), self._effects
        if self._box is not None:
            x, y, bw, bh = self._box
            moved = {"x": x, "y": y, **({"w": bw, "h": bh} if self._fx["type"] != "text" else {})}
            effects = [dict(fx, **moved) if fx["id"] == self._id else fx for fx in effects]
        self._photo = ImageTk.PhotoImage(self.still.compose((w, h), effects), master=c)
        c.delete("all")
        c.create_image(self._area[0], self._area[1], image=self._photo, anchor="nw")
        if box:
            x1, y1, x2, y2 = self._on_canvas(box)
            c.create_rectangle(x1, y1, x2, y2, outline="#ffffff", width=1, tags="box")
            c.create_rectangle(x1, y1, x2, y2, outline="#7f77dd", width=1, dash=(4, 4), tags="box")
            if self._resizable:
                for x in (x1, x2):
                    for y in (y1, y2):
                        c.create_rectangle(x - 4, y - 4, x + 4, y + 4, fill="#ffffff", outline="#3c3489", tags="grip")

    def _on_canvas(self, box) -> tuple[float, float, float, float]:
        k, (ax, ay, _, _) = self._scale, self._area
        x, y, w, h = box
        return ax + x * k, ay + y * k, ax + (x + w) * k, ay + (y + h) * k

    @property
    def _resizable(self) -> bool:
        return bool(self._fx) and self._fx["type"] in ("blur", "image")

    def _hit(self, x: float, y: float) -> str:
        """"" | "body" | the corner "nw" "ne" "sw" "se" """
        box = self._current_box()
        if box is None:
            return ""
        x1, y1, x2, y2 = self._on_canvas(box)
        if self._resizable:
            for name, cx, cy in (("se", x2, y2), ("nw", x1, y1), ("ne", x2, y1), ("sw", x1, y2)):
                if abs(x - cx) <= GRIP and abs(y - cy) <= GRIP:
                    return name
        return "body" if x1 <= x <= x2 and y1 <= y <= y2 else ""

    def _hover(self, event):
        hit = self._hit(event.x, event.y)
        self.canvas.configure(cursor={"": "", "body": "fleur", "nw": "size_nw_se", "se": "size_nw_se"}.get(hit, "size_ne_sw"))

    def _press(self, event):
        self.canvas.focus_set()
        hit = self._hit(event.x, event.y)
        if not hit:
            ax, ay, _, _ = self._area
            self.on_pick((event.x - ax) / self._scale, (event.y - ay) / self._scale)
            return
        self._drag = {"hit": hit, "x": event.x, "y": event.y, "box": self._current_box(), "moved": False}

    def _motion(self, event):
        d = self._drag
        if d is None:
            return
        dx, dy = (event.x - d["x"]) / self._scale, (event.y - d["y"]) / self._scale
        if not d["moved"] and max(abs(event.x - d["x"]), abs(event.y - d["y"])) < 2:
            return
        first, d["moved"] = not d["moved"], True
        if first:
            self.on_drag()
        self._box = dragged(d["hit"], d["box"], dx, dy, self.video_size, self._fx["type"] == "image")
        self._paint()

    def _release(self, event):
        d, self._drag = self._drag, None
        if d and d["moved"] and self._box is not None:
            x, y, w, h = self._box
            sized = {"w": w, "h": h} if d["hit"] != "body" and self._fx["type"] == "blur" else \
                {"w": w} if d["hit"] != "body" else {}
            self._box = None
            self.on_place({"x": x, "y": y, **sized})
            self._paint()
            self.on_drag()


def dragged(hit: str, box: tuple, dx: float, dy: float, room: tuple[int, int], keep_shape: bool, least: int = 16) -> tuple:
    """The box after dragging its body or a corner by (dx, dy) video pixels; it stays inside the video."""
    x, y, w, h = box
    rw, rh = room
    if hit == "body":
        lo_x, hi_x, lo_y, hi_y = min(0, rw - w), max(0, rw - w), min(0, rh - h), max(0, rh - h)
        return round(min(max(x + dx, lo_x), hi_x)), round(min(max(y + dy, lo_y), hi_y)), w, h
    right, down = "e" in hit, "s" in hit
    ax, ay = (x if right else x + w), (y if down else y + h)            # the opposite corner stands still
    max_w, max_h = (rw - ax if right else ax), (rh - ay if down else ay)
    nw, nh = w + (dx if right else -dx), h + (dy if down else -dy)
    if keep_shape:
        k = max(nw / w, nh / h, least / w)
        k = min(k, max_w / w, max_h / h)
        nw, nh = w * k, h * k
    else:
        nw, nh = min(max(nw, least), max_w), min(max(nh, least), max_h)
    nw, nh = max(round(nw), 1), max(round(nh), 1)
    return round(ax if right else ax - nw), round(ay if down else ay - nh), nw, nh
