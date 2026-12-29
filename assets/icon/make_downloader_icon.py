"""Builds the vfast Downloader icon: the vfast app icon + a green badge with a download arrow.

Usage: venv-gui/Scripts/python.exe assets/icon/make_downloader_icon.py
Same way as make_recorder_icon.py (same place and size of the badge, same ICO writer). Outputs assets/icon/downloader-icon.ico
and assets/icon/downloader-icon-preview.png.
"""
import os

from PIL import Image, ImageDraw

from make_recorder_icon import HERE, write_ico

GREEN, WHITE = (22, 163, 74, 255), (255, 255, 255, 255)


def build_master() -> Image.Image:
    base = Image.open(os.path.join(HERE, "png", "icon-1024.png")).convert("RGBA")
    n, ss = base.width, 4                                   # 4x supersampled, as the recorder's dot
    badge = Image.new("RGBA", (n * ss, n * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(badge)
    c, r = int(n * 0.74) * ss, int(n * 0.22) * ss
    r2 = int(r * 0.86)
    d.ellipse((c - r, c - r, c + r, c + r), fill=WHITE)
    d.ellipse((c - r2, c - r2, c + r2, c + r2), fill=GREEN)

    def at(x: float, y: float) -> tuple[int, int]:          # in parts of the green circle's radius, from its middle
        return int(c + x * r2), int(c + y * r2)
    # thick and without a line under it: at 16 px the badge is 7 px wide
    d.rectangle((*at(-0.19, -0.66), *at(0.19, 0.06)), fill=WHITE)
    d.polygon((at(-0.60, 0.0), at(0.60, 0.0), at(0, 0.68)), fill=WHITE)
    return Image.alpha_composite(base, badge.resize((n, n), Image.LANCZOS))


if __name__ == "__main__":
    master = build_master()
    write_ico(master, os.path.join(HERE, "downloader-icon.ico"))
    master.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "downloader-icon-preview.png"))
    print("wrote downloader-icon.ico + preview")
