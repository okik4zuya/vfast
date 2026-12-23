"""Editor overlays -> effects that only need `movie=` pictures: every text becomes a transparent PNG drawn here, every
image a copy with a plain name. The live preview (core/live_overlay.py), the still frame and the render
(core/edit_render.py) all use these files, so they show exactly the same thing, and the size of a text is known (for the
box that is dragged on the still frame). drawtext is not used: the libav inside mpv draws a stray box at every line
break, and it expands % and \\ in what the user typed. Pillow only, no tkinter.
"""
import functools
import hashlib
import json
import os
import shutil

from PIL import Image, ImageColor, ImageDraw, ImageFont

from core.overlay import DEFAULT_FONT, effect_problem

TEXT_VERSION = 1
PADDING = 10                 # px round a text with a background


def _rgba(color: str, default: str) -> tuple:
    """"white", "#ffcc00" or "black@0.6" (ffmpeg's way to write opacity)."""
    name, _, alpha = str(color or default).partition("@")
    try:
        rgb = ImageColor.getrgb(name.strip())[:3]
    except ValueError:
        rgb = ImageColor.getrgb(default.partition("@")[0])[:3]
    try:
        a = min(max(float(alpha), 0.0), 1.0) if alpha else 1.0
    except ValueError:
        a = 1.0
    return (*rgb, round(a * 255))


@functools.lru_cache(maxsize=32)
def _font(path: str, size: int):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


def _layout(fx: dict):
    font = _font(str(fx.get("font") or DEFAULT_FONT), min(max(int(fx.get("size") or 36), 4), 1000))
    lines = str(fx.get("text") or "").expandtabs(4).splitlines() or [""]
    ascent, descent = font.getmetrics()
    pad = PADDING if fx.get("bg") else 0
    width = max(1, max(round(font.getlength(line)) for line in lines))
    return font, lines, ascent + descent, pad, width + 2 * pad, (ascent + descent) * len(lines) + 2 * pad


def text_size(fx: dict) -> tuple[int, int]:
    """(width, height) in video pixels of a text overlay, its background included."""
    *_, w, h = _layout(fx)
    return w, h


def draw_text(fx: dict) -> Image.Image:
    font, lines, line_h, pad, w, h = _layout(fx)
    color = _rgba(fx.get("color"), "white")
    back = _rgba(fx["bg"], "black") if fx.get("bg") else (*color[:3], 0)     # no dark fringe round the letters
    img = Image.new("RGBA", (w, h), back)
    for k, line in enumerate(lines):
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).text((pad, pad + k * line_h), line, font=font, fill=color[3])
        ink = Image.new("RGBA", (w, h), (*color[:3], 255))
        ink.putalpha(mask)
        img.alpha_composite(ink)
    return img


def _write(path: str, make) -> None:
    if not os.path.isfile(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        make(tmp)
        os.replace(tmp, path)


def _key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def picture_effect(fx: dict, folder: str) -> dict | None:
    """`fx` ready for overlay.build_filter(movie_images=True), its file written into `folder`. None = nothing to
    draw: unfinished (overlay.effect_problem), blank text, or an image that cannot be read."""
    if effect_problem(fx) is not None:
        return None
    if fx["type"] == "text":
        if not str(fx["text"]).strip():
            return None
        look = {k: fx.get(k) for k in ("text", "size", "color", "bg", "font")}
        path = os.path.join(folder, f"text-{_key(TEXT_VERSION, look)}.png")
        _write(path, lambda tmp: draw_text(fx).save(tmp, "PNG"))
        return {"type": "image", "path": path, "x": fx["x"], "y": fx["y"], "start": fx.get("start"), "end": fx.get("end")}
    if fx["type"] == "image":
        try:
            st = os.stat(fx["path"])
            ext = os.path.splitext(fx["path"])[1].lower()
            path = os.path.join(folder, f"img-{_key(os.path.abspath(fx['path']), st.st_size, st.st_mtime)}{ext}")
            _write(path, lambda tmp: shutil.copyfile(fx["path"], tmp))
        except OSError:
            return None
        return dict(fx, path=path)
    return dict(fx)


def image_size(path: str) -> tuple[int, int] | None:
    try:
        with Image.open(path) as im:
            return im.size
    except (OSError, ValueError):
        return None


def effect_size(fx: dict) -> tuple[int, int] | None:
    """What the overlay covers, in video pixels (None: not known yet)."""
    if fx.get("type") == "text":
        return text_size(fx) if str(fx.get("text") or "").strip() else None
    if fx.get("type") == "image":
        size = image_size(str(fx.get("path") or ""))
        if not size:
            return None
        w = int(fx.get("w") or size[0])
        return w, int(fx.get("h") or max(1, round(size[1] * w / size[0])))
    if fx.get("w") and fx.get("h"):
        return int(fx["w"]), int(fx["h"])
    return None
