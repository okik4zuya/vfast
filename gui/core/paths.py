import os
import sys


def get_tool_dir() -> str:
    """Root of the vfast install: dev = repo root, frozen = folder holding the exe."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def get_bin_dir() -> str:
    """bin/ folder. Frozen: the one beside the exe when it holds a tool of ours (vfast Editor's zip), else the one PyInstaller
    packed (vfast.exe, the recorder), else, when neither is there, the place beside the exe where it belongs."""
    beside = os.path.join(get_tool_dir(), "bin")
    if not getattr(sys, "frozen", False):
        return beside
    packed = os.path.join(getattr(sys, "_MEIPASS", get_tool_dir()), "bin")
    ours = any(os.path.isfile(os.path.join(beside, n)) for n in ("ffmpeg.exe", "ffprobe.exe", "mpv.exe"))
    return beside if ours or not os.path.isdir(packed) else packed


def ffmpeg_path() -> str:
    return os.path.join(get_bin_dir(), "ffmpeg.exe")


def ffprobe_path() -> str:
    return os.path.join(get_bin_dir(), "ffprobe.exe")


def mpv_path() -> str:
    return os.path.join(get_bin_dir(), "mpv.exe")


def mpv_script_path() -> str:
    """Lua script run inside the embedded mpv (range badge + simulate). dev = repo assets/, frozen = bundled data."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = get_tool_dir()
    return os.path.join(base, "assets", "mpv", "vfast_ranges.lua")


def mpv_clips_script_path() -> str:
    """The script of vfast Editor's player (speed per clip, clock on final time)."""
    return os.path.join(os.path.dirname(mpv_script_path()), "vfast_clips.lua")


def rnnoise_model_path() -> str:
    return os.path.join(get_bin_dir(), "models", "rnnoise-general.rnnn")
