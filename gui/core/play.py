import subprocess
import sys

from core.paths import mpv_path

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def play(path: str, start: str | None = None, window: bool = False):
    """Launch bin/mpv.exe on `path`, optionally seeking to `start` (HH:MM:SS[.ms]).
    window: also for a file with sound only, which mpv plays without any window (no way to stop it) otherwise."""
    cmd = [mpv_path(), path, "--osd-fractions", "--osd-level=3"]
    if start:
        cmd.append(f"--start={start}")
    if window:
        cmd.append("--force-window=yes")
    subprocess.Popen(
        cmd,
        creationflags=_CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
