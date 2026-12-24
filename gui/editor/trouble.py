"""What went wrong, in words that say what to do: tools that are missing, a full disk. No tkinter."""
import errno
import os
import shutil
import sys
import tempfile

from core.paths import ffmpeg_path, ffprobe_path, get_bin_dir, mpv_path

LOW = 20_000_000          # bytes: with less than this a program that just failed most likely had no room
_FULL = ("no space left", "disk is full", "not enough space on the disk")
_FULL_CODES = (39, 112)   # Windows: ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL


def missing_tools(paths=None) -> list[str]:
    return [os.path.basename(p) for p in paths or (ffmpeg_path(), ffprobe_path(), mpv_path()) if not os.path.isfile(p)]


def tools_text(names: list[str]) -> str:
    if getattr(sys, "frozen", False) and not os.path.isdir(get_bin_dir()):
        return (f"The folder {get_bin_dir()} is missing. If you started the editor from inside the zip: extract the whole zip first, "
                "then start vfast-editor.exe from the extracted folder.")
    return (f"Missing in the bin folder: {', '.join(names)}. The editor cannot work without {'it' if len(names) == 1 else 'them'}. "
            f"Put {'it' if len(names) == 1 else 'them'} back into {get_bin_dir()} and try again.")


def _free(folder: str) -> int | None:
    try:
        return shutil.disk_usage(folder).free
    except OSError:                                          # e.g. the drive was unplugged
        return None


def _low(folder: str) -> list[str]:
    """Drives without room, among that of the video and that of the temporary files."""
    out = []
    for f in (folder, tempfile.gettempdir()):
        free, drive = _free(f) if f else None, os.path.splitdrive(os.path.abspath(f))[0] if f else ""
        if free is not None and free < LOW and drive not in out:
            out.append(drive)
    return out


def is_full(error, folder: str = "") -> bool:
    """Did `error` (an exception or its text) happen because a disk is full? Programs often do not say it, or could not even
    write it down, so the room that is left counts too."""
    if isinstance(error, OSError) and (error.errno == errno.ENOSPC or getattr(error, "winerror", None) in _FULL_CODES):
        return True
    text = str(error).lower()
    return any(s in text for s in _FULL) or bool(folder and _low(folder))


def explain(error, folder: str = "") -> str:
    """`folder`: where was being written. An error that is not known keeps its own words."""
    gone = missing_tools()
    if gone:
        return tools_text(gone)
    if is_full(error, folder):
        drives = " and ".join(_low(folder)) if folder else ""
        return f"Nothing more can be written: the disk is full{f' ({drives})' if drives else ''}. Free some space, then try again."
    return str(error) or type(error).__name__
