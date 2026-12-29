"""Which edit a finished file shows. A note about it is kept in `<base>.edit/rendered.json`, so that is also known after the
video was closed and opened again. No tkinter."""
import hashlib
import json
import os

from core import clipspec as cs
from core import style
from core.edit_render import default_output
from core.sidecar import sidecar_path


def _plain(x):
    """10 and 10.0 are the same edit: what is read from the disk has floats where a click may have left a whole number."""
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return float(x) if isinstance(x, int) and not isinstance(x, bool) else x


def signature(spec: dict) -> str:
    clean = cs.sanitize_edit(spec)[0]
    if clean["music"] == cs.default_edit()["music"]:           # the same as before there was music: older notes stay good
        del clean["music"]
    if clean["style"] == cs.default_edit()["style"]:           # the same for Styles
        del clean["style"]
    return hashlib.sha256(json.dumps(_plain({k: clean[k] for k in cs.EDITABLE if k in clean}), sort_keys=True).encode("utf-8")).hexdigest()[:20]


def without_music(spec: dict) -> dict:
    """The edit a file shows that was made without the Music track."""
    return {k: v for k, v in spec.items() if k != "music"}


def _file(video: str) -> str:
    return os.path.join(cs.work_dir(video), "rendered.json")


def _name(video: str, output: str) -> str:
    """Drafts and full files of the clips have the same names, in two folders."""
    return os.path.relpath(output, os.path.dirname(os.path.abspath(video))).replace(os.sep, "/")


def _notes(video: str) -> dict:
    try:
        with open(_file(video), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def note(video: str, spec: dict, output: str) -> None:
    """`output` was just made from `spec`. Not worth an error: without the note the times of the files are compared."""
    path = _file(video)
    try:
        st = os.stat(output)
        rows = {**_notes(video), _name(video, output): {"edit": signature(spec), "size": st.st_size, "mtime": st.st_mtime, "style": spec.get("style")}}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def last_style(video: str, output: str) -> dict | None:
    """The Style (core/style.py) `output` was made with; None = no render of this edit made it."""
    row = _notes(video).get(_name(video, output))
    return style.sanitize(row.get("style")) if isinstance(row, dict) and os.path.isfile(output) else None


def ours(video: str, output: str) -> bool:
    """A render of this edit wrote a file of this name before."""
    return _name(video, output) in _notes(video)


def state(video: str, spec: dict, quality: str = "full") -> str:
    """"none" (no file) | "current" (shows this edit) | "older" (than the last edit) | "unknown" """
    return states(video, spec, [default_output(video, quality)])[0]


def states(video: str, spec: dict, outputs: list[str]) -> list[str]:
    """state() of any files made from this edit."""
    notes, now = _notes(video), signature(spec)
    return [_state(video, notes, now, out) for out in outputs]


def _state(video: str, notes: dict, now: str, out: str) -> str:
    try:
        st = os.stat(out)
    except OSError:
        return "none"
    row = notes.get(_name(video, out))
    if isinstance(row, dict) and row.get("size") == st.st_size and abs(float(row.get("mtime") or 0) - st.st_mtime) < 2:
        return "current" if row.get("edit") == now else "older"
    try:                                                     # made by an earlier version, or by something else
        return "older" if os.path.getmtime(sidecar_path(video, cs.EDIT)) > st.st_mtime else "unknown"
    except OSError:
        return "unknown"
