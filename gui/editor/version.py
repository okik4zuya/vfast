"""vfast Editor's own version (gui/EDITOR_VERSION; vfast itself has gui/VERSION)."""
import os
import sys


def _read() -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(base, "EDITOR_VERSION"), encoding="utf-8") as f:
            return f.read().strip() or "unknown"
    except OSError:
        return "unknown"


VERSION = _read()
