"""Builds the Screen Recorder launcher icon: the vfast app icon + a red "recording" dot.

Usage: venv-gui/Scripts/python.exe assets/icon/make_recorder_icon.py
Needs assets/icon/png/icon-1024.png (made by make_icon.py). Outputs assets/icon/recorder-icon.ico
(multi-res 16..256, PNG-compressed frames written by hand — Pillow's ICO writer drops sizes, see
memory/memories/app-icon.md) and assets/icon/recorder-icon-preview.png.
"""
import io
import os
import struct

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SIZES = [16, 24, 32, 48, 64, 128, 256]


def build_master() -> Image.Image:
    base = Image.open(os.path.join(HERE, "png", "icon-1024.png")).convert("RGBA")
    n = base.width
    # 4x supersampled badge so the edges stay smooth after downscaling.
    ss = 4
    badge = Image.new("RGBA", (n * ss, n * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(badge)
    cx, cy, r = int(n * 0.74) * ss, int(n * 0.74) * ss, int(n * 0.22) * ss
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255, 255))      # white ring
    r2 = int(r * 0.80)
    d.ellipse((cx - r2, cy - r2, cx + r2, cy + r2), fill=(229, 28, 35, 255))    # red dot
    badge = badge.resize((n, n), Image.LANCZOS)
    return Image.alpha_composite(base, badge)


def write_ico(master: Image.Image, path: str) -> None:
    frames = []
    for s in SIZES:
        buf = io.BytesIO()
        master.resize((s, s), Image.LANCZOS).save(buf, format="PNG")
        frames.append((s, buf.getvalue()))
    out = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries, blobs = b"", b""
    for s, data in frames:
        wh = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", wh, wh, 0, 0, 1, 32, len(data), offset + len(blobs))
        blobs += data
    with open(path, "wb") as f:
        f.write(out + entries + blobs)


if __name__ == "__main__":
    master = build_master()
    write_ico(master, os.path.join(HERE, "recorder-icon.ico"))
    master.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "recorder-icon-preview.png"))
    print("wrote recorder-icon.ico + preview")
