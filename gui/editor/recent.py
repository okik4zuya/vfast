"""Recently opened videos, the last folder and where the playhead was, in settings.json (`editor_*`). No tkinter."""
import os

from core import settings

RECENT, FOLDER, POSITIONS = "editor_recent", "editor_last_dir", "editor_positions"
MAX_RECENT, MAX_POSITIONS = 8, 50


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def videos() -> list[str]:
    raw = settings.get(RECENT, [])
    return [p for p in raw if isinstance(p, str)][:MAX_RECENT] if isinstance(raw, list) else []


def opened(path: str) -> None:
    path = os.path.abspath(path)
    settings.set(RECENT, ([path] + [p for p in videos() if not _same(p, path)])[:MAX_RECENT])
    settings.set(FOLDER, os.path.dirname(path))


def forget(path: str) -> None:
    settings.set(RECENT, [p for p in videos() if not _same(p, path)])


def folder() -> str:
    last = settings.get(FOLDER, "")
    return last if isinstance(last, str) and os.path.isdir(last) else os.path.expanduser("~/Videos")


def position(path: str) -> float:
    raw = settings.get(POSITIONS, {})
    value = raw.get(os.path.normcase(os.path.abspath(path)), 0.0) if isinstance(raw, dict) else 0.0
    return float(value) if isinstance(value, (int, float)) and value > 0 else 0.0


def remember(path: str, seconds: float) -> None:
    raw = settings.get(POSITIONS, {})
    key = os.path.normcase(os.path.abspath(path))
    kept = {k: v for k, v in raw.items() if k != key} if isinstance(raw, dict) else {}
    kept = dict(list(kept.items())[-(MAX_POSITIONS - 1):])
    kept[key] = round(float(seconds), 2)
    settings.set(POSITIONS, kept)
