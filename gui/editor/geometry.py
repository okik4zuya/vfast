"""Where an overlay may stand, in video pixels; which row of the timeline it gets; where material was cut out. Pure."""
from core.overlay_assets import effect_size, image_size
from core.sequence import TOL, Sequence

MIN_SIZE = 16             # px: blur and image are never smaller


def _inside(pos: float, size: int, room: int) -> int:
    """`size` within 0..room; something larger than the video may stick out on both sides, never leave a gap."""
    lo, hi = min(0, room - size), max(0, room - size)
    return round(min(max(pos, lo), hi))


def keep_inside(fx: dict, box: dict, width: int, height: int) -> dict:
    """The fields to change when `fx` gets the x / y / w / h in `box` (missing ones stay as they are)."""
    want = {**fx, **box}
    x, y = float(want.get("x") or 0), float(want.get("y") or 0)
    if fx["type"] == "blur":                         # even numbers: the colour planes have half the size
        w, h = (round(min(max(float(want.get(k) or 0), MIN_SIZE), room)) // 2 * 2
                for k, room in (("w", width), ("h", height)))
        return {"x": _inside(x, w, width) // 2 * 2, "y": _inside(y, h, height) // 2 * 2, "w": w, "h": h}
    if fx["type"] == "image":
        real = image_size(str(fx.get("path") or ""))
        if real is None:                             # gone: nothing to measure, the position alone
            return {"x": _inside(x, 0, width), "y": _inside(y, 0, height), **{k: box[k] for k in ("w",) if k in box}}
        largest = min(width, int(height * real[0] / real[1]))
        w = round(min(max(float(want.get("w") or real[0]), MIN_SIZE), max(largest, MIN_SIZE)))
        h = effect_size({"type": "image", "path": fx["path"], "w": w})[1]
        return {"x": _inside(x, w, width), "y": _inside(y, h, height), "w": w, "h": None}
    w, h = effect_size(fx) or (0, 0)
    return {"x": _inside(x, w, width), "y": _inside(y, h, height)}


def first_place(fx: dict, width: int, height: int) -> dict:
    """x / y / w of a new overlay: blur and image in the middle, text a little above the bottom."""
    if fx["type"] == "blur":
        w, h = width // 3, height // 4
        box = {"x": (width - w) / 2, "y": (height - h) / 2, "w": w, "h": h}
    elif fx["type"] == "image":
        real = image_size(str(fx.get("path") or "")) or (width // 3, height // 3)
        w = min(real[0], max(width // 3, MIN_SIZE))
        box = {"w": w, "x": (width - w) / 2, "y": (height - real[1] * w / real[0]) / 2}
    else:
        w, h = effect_size(fx) or (0, 0)
        box = {"x": (width - w) / 2, "y": height * 0.88 - h}
    return {k: v for k, v in keep_inside(fx, box, width, height).items() if v is not None}


def stack_rows(spans: list[list[tuple[float, float]]], rows: int) -> list[int]:
    """One row per overlay, given in stacking order (the front one last): what is in front stands higher, and only what is on at
    the same time needs another row. What does not fit into `rows` shares the lowest."""
    out = [0] * len(spans)
    for i in range(len(spans) - 1, -1, -1):
        over = [out[j] for j in range(i + 1, len(spans)) if any(a < d - 1e-6 and c < b - 1e-6 for a, b in spans[i] for c, d in spans[j])]
        out[i] = min(max(over, default=-1) + 1, rows - 1)
    return out


def cuts(seq: Sequence) -> list[float]:
    """Final seconds at which a piece of the file is missing between two clips that follow each other in it."""
    return [seq.seconds(b)[0] for a, b in zip(seq.items, seq.items[1:]) if a.clip.file == b.clip.file and b.clip.start > a.clip.end + TOL]
