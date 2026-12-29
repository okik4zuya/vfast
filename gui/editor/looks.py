"""Pictures with a Style on them (core/style.py): the small ones to choose from, and the still frame on which an overlay is moved.
ffmpeg draws them with the filters of the render. No tkinter."""
import subprocess
import threading

from PIL import Image, ImageDraw, ImageFont, ImageOps

from core import style as st
from core.paths import ffmpeg_path
from editor.still import _NOWIN

SIZE = (160, 90)          # of a small picture; shown at about half of that
SOON = "Soon"


def dress(img: Image.Image, looks: list[list[str]], full: bool = False) -> list[Image.Image]:
    """`img` once with each list of filters. ValueError = ffmpeg could not do it."""
    w, h = (x // 2 * 2 for x in img.size)
    n, rng = len(looks), "pc" if full else "tv"
    names = [f"[s{k}]" for k in range(n)]
    parts = [f"scale=out_color_matrix=bt709:out_range={rng},format=yuv420p,split={n}{''.join(names)}"]
    parts += [f"{a}{','.join(look) or 'null'}[d{k}]" for k, (a, look) in enumerate(zip(names, looks))]
    parts.append("".join(f"[d{k}]" for k in range(n)) + (f"vstack=inputs={n}" if n > 1 else "null") +
                 f",scale=in_color_matrix=bt709:in_range={rng}:out_range=pc,format=rgb24")
    out = subprocess.run([ffmpeg_path(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-i", "-", "-filter_complex",
                          ";".join(parts), "-frames:v", "1", "-f", "rawvideo", "-"], input=img.crop((0, 0, w, h)).convert("RGB").tobytes(),
                         capture_output=True, creationflags=_NOWIN).stdout
    if len(out) != w * h * 3 * n:
        raise ValueError("no picture")
    whole = Image.frombytes("RGB", (w, h * n), out)
    return [whole.crop((0, k * h, w, (k + 1) * h)) for k in range(n)]


def soon(img: Image.Image) -> Image.Image:
    """Of a Style that cannot be chosen yet."""
    img = Image.blend(img, Image.new("RGB", img.size, "#18191b"), 0.65)
    try:
        font = ImageFont.truetype("segoeuib.ttf", 30)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((img.width / 2, img.height / 2), SOON, font=font, fill="#a5a7ab", anchor="mm")
    return img


def small(img: Image.Image, strength: str, brighter: int, full: bool = False) -> dict[str, Image.Image]:
    """Style -> its picture."""
    img = ImageOps.fit(img, SIZE, Image.BILINEAR)
    out = dict(zip(st.STYLES, dress(img, [st.colors(name, strength, brighter, full) for name in st.STYLES], full)))
    return {name: pic if st.STYLES[name].ready else soon(pic) for name, pic in out.items()}


class Pictures:
    """Makes small() of a moment of the video in a thread; the newest wish wins."""

    def __init__(self, post, grab):
        """grab(seq, seconds) -> the picture of the video there, or None"""
        self._post, self._grab = post, grab
        self._lock = threading.Lock()
        self._wish = None
        self._busy = self.closed = False
        self._base = (None, None)             # (what it is of, picture)
        self.made = {}                        # the newest ones: shown at once when a page is opened again

    def want(self, key, seq, t: float, strength: str, brighter: int, full: bool, show):
        """show(pictures) on the Tk thread. `key`: the moment; the same one is not read again."""
        with self._lock:
            self._wish = (key, seq, t, strength, brighter, full, show)
            if self._busy or self.closed:
                return
            self._busy = True
        threading.Thread(target=self._work, daemon=True).start()

    def close(self):
        self.closed = True

    def _work(self):
        while True:
            with self._lock:
                wish, self._wish = self._wish, None
                if wish is None or self.closed:
                    self._busy = False
                    return
            key, seq, t, strength, brighter, full, show = wish
            try:
                if self._base[0] != key:
                    self._base = key, self._grab(seq, t)
                pics = small(self._base[1], strength, brighter, full) if self._base[1] is not None else {}
            except (OSError, ValueError):
                pics = {}
            if self._wish is None and not self.closed:
                self._post(lambda pics=pics, show=show: self._show(pics, show))

    def _show(self, pics, show):
        if not self.closed:
            self.made = pics
            show(pics)
