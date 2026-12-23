"""The still picture on which an overlay is moved: one frame of the video with the overlays of that moment, drawn with
Pillow at the size of the screen (fast enough to follow the mouse). No tkinter."""
import io
import subprocess
import sys

from PIL import Image, ImageFilter

from core import clipspec as cs
from core.clip_render import fit_box
from core.overlay import effect_problem
from core.overlay_assets import draw_text, effect_size
from core.paths import ffmpeg_path
from core.sequence import Media, Sequence

_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def grab(path: str, seconds: float, frame: float = 1 / 30) -> Image.Image | None:
    """The frame shown at `seconds`, upright. The last one when nothing comes after it."""
    for t in (seconds - frame / 2, seconds - 3 * frame, seconds - 1.0):
        out = subprocess.run([ffmpeg_path(), "-v", "error", "-ss", f"{max(t, 0.0):.4f}", "-i", path, "-an", "-frames:v", "1",
                              "-c:v", "bmp", "-f", "image2pipe", "-"], capture_output=True, stdin=subprocess.DEVNULL,
                             creationflags=_NOWIN).stdout
        if out:
            img = Image.open(io.BytesIO(out))
            return img.convert("RGB")
    return None


def grab_final(seq: Sequence, t: float) -> Image.Image | None:
    """The picture of the project at final second t, without overlays: a frame of the clip there, with bars when its file has
    another shape."""
    here = seq.at(t)
    if here is None:
        return None
    m, main = seq.media[here[0].file], seq.media[cs.MAIN]
    img = None if m.missing else grab(m.path, m.frame_at(here[1]), 1 / float(m.fps))
    return img and fitted(img, m, main)


def fitted(img: Image.Image, m: Media, main: Media) -> Image.Image:
    w, h, x, y = fit_box(m, main)
    if (w, h) == (main.width, main.height):
        return img
    out = Image.new("RGB", (main.width, main.height))
    out.paste(img.resize((w, h), Image.BILINEAR), (x, y))
    return out


def active(fx: dict, t: float, seq: Sequence) -> bool:
    k = round(t * float(seq.fps))
    return effect_problem(fx) is None and any(a <= k < b for a, b in cs.visible(fx, seq))


def _blur(plane: Image.Image, radius: float) -> Image.Image:
    for _ in range(3):
        plane = plane.filter(ImageFilter.BoxBlur(radius))
    return plane


class Still:
    def __init__(self, frame: Image.Image, seconds: float, video_width: int, seq: Sequence):
        self.frame, self.seconds, self.video_width, self.seq = frame, seconds, video_width, seq
        self._base = None
        self._pictures = {}              # look -> picture at screen size

    def compose(self, size: tuple[int, int], effects: list[dict]) -> Image.Image:
        """The picture at `size` screen pixels; effects in the order of the edit, as in the render."""
        if self._base is None or self._base.size != size:
            self._base, self._pictures = self.frame.resize(size, Image.BILINEAR), {}
        img, k = self._base.copy(), size[0] / self.video_width
        for fx in effects:
            if not active(fx, self.seconds, self.seq):
                continue
            box = effect_size(fx)
            if box is None:
                continue
            x, y, w, h = (round(int(v) * k) for v in (fx["x"], fx["y"], *box))
            w, h = max(w, 1), max(h, 1)
            if fx["type"] == "blur":
                # as core/overlay.py does it: the colour planes have half the size, so their blur is twice as wide
                r = max(1, min(int(fx.get("strength", 20)), min(box) // 2 - 1))
                wide = 2 * max(0, min(r, min(box) // 4 - 1))
                planes = img.crop((x, y, x + w, y + h)).convert("YCbCr").split()
                part = [_blur(p, radius * k) for p, radius in zip(planes, (r, wide, wide))]
                img.paste(Image.merge("YCbCr", part).convert("RGB"), (x, y))
            else:
                pic = self._picture(fx, (w, h))
                if pic is not None:
                    img.paste(pic, (x, y), pic)
        return img

    def _picture(self, fx: dict, size: tuple[int, int]) -> Image.Image | None:
        key = (size, *(str(fx.get(k)) for k in ("type", "text", "size", "color", "bg", "path")))
        if key not in self._pictures:
            try:
                raw = draw_text(fx) if fx["type"] == "text" else Image.open(fx["path"]).convert("RGBA")
                self._pictures[key] = raw.resize(size, Image.BILINEAR)
            except (OSError, ValueError):
                self._pictures[key] = None
        return self._pictures[key]
