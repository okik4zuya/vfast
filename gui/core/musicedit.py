"""Changing the Music track (core/music.py), like core/clipedit.py: every function takes the spec, leaves it as it is and returns a
Change with a new one. Change.ids = the items to select afterwards. Pure.

Songs follow one another without holes: silence is an item of its own, made by typing it or by dragging a song away (place)."""
import copy
from dataclasses import dataclass

from core import clipspec as cs
from core import music as mu
from core.clipedit import Change, _start
from core.sequence import Sequence


def _new(spec: dict) -> tuple[dict, list[dict]]:
    new = copy.deepcopy(spec)
    return new, new["music"]["items"]


def _index(items: list[dict], item_id: str) -> int:
    return next(k for k, r in enumerate(items) if r["id"] == item_id)


def _tidy(music: dict) -> None:
    """Files no item uses go (undo brings them back)."""
    used = {r["file"] for r in music["items"] if "file" in r}
    music["files"] = [f for f in music["files"] if f["id"] in used]


def add(spec: dict, video: str, songs: list[dict], index: int | None = None) -> Change:
    """`songs`: from core.music_render.probe_song, in the order they shall have; index None = behind the others. A file that is in the
    list already is not listed twice. Change.files: id of a new file -> its place in `songs`."""
    new, items = _new(spec)
    music, ids, brought = new["music"], [], {}
    if not songs or len(items) + len(songs) > mu.MAX_ITEMS or len(music["files"]) + len(songs) > mu.MAX_FILES:
        return Change(spec, changed=False)
    index = len(items) if index is None else index
    for k, s in enumerate(songs):
        path = cs.store_path(video, s["path"])
        f = next((f for f in music["files"] if f["path"].lower() == path.lower() and f["source"] == s["source"]), None)
        if f is None:
            f = {**{key: s[key] for key in ("source", "title", "seconds", "lufs", "peak")}, "id": mu.new_id(music["files"], mu.FILE_ID), "path": path}
            music["files"].append(f)
            brought[f["id"]] = k
        ids.append(mu.new_id(items, mu.ITEM_ID))
        items.insert(index + k, {"id": ids[-1], "file": f["id"], "in": 0.0, "out": f["seconds"], "gain": 0.0})
    return Change(new, ids, files=brought)


def split(spec: dict, item_id: str, file_t: float) -> Change:
    """At second `file_t` of the song's file; not heard until something is changed on one half. The right half is selected."""
    new, items = _new(spec)
    k, t = _index(items, item_id), round(file_t, 6)
    r = items[k]
    if "file" not in r or not r["in"] + mu.MIN_SONG <= t <= r["out"] - mu.MIN_SONG or len(items) >= mu.MAX_ITEMS:
        return Change(spec, changed=False)
    right = {**r, "id": mu.new_id(items, mu.ITEM_ID), "in": t}
    r["out"] = t
    items.insert(k + 1, right)
    return Change(new, [right["id"]])


def split_at(spec: dict, total: float, t: float) -> Change:
    """The same at final second t (the playhead). In a crossfade the later song is meant."""
    p = mu.Playlist(spec["music"], total).at(t)
    return split(spec, p.id, (p.at + t * mu.RATE - p.start) / mu.RATE) if p and p.file else Change(spec, changed=False)


def delete(spec: dict, ids) -> Change:
    new, items = _new(spec)
    ids = set(ids)
    new["music"]["items"] = [r for r in items if r["id"] not in ids]
    if len(new["music"]["items"]) == len(items):
        return Change(spec, changed=False)
    _tidy(new["music"])
    return Change(new)


def trim(spec: dict, item_id: str, edge: str, t: float) -> Change:
    """edge "in" | "out" to second t of the file; what comes after closes up. Silence: "out" = its new length."""
    new, items = _new(spec)
    r = items[_index(items, item_id)]
    if "file" not in r:
        key, t = "gap", min(max(t, mu.MIN_GAP), mu.GAP_MAX)
    else:
        key, whole = edge, next(f["seconds"] for f in new["music"]["files"] if f["id"] == r["file"])
        t = min(max(t, 0.0), r["out"] - mu.MIN_SONG) if edge == "in" else max(min(t, whole), r["in"] + mu.MIN_SONG)
    t = round(t, 6)
    if t < 0 or abs(t - r[key]) < mu.TOL:
        return Change(spec, [item_id], changed=False)
    r[key] = t
    return Change(new, [item_id])


def trim_to_video(spec: dict, total: float) -> Change:
    """Takes away what lies behind the end of the video, so that the last song ends with it. Repeating goes off: there is nothing left to
    fill, and the first song would come in once more under the last fade."""
    new, _ = _new(spec)
    music = new["music"]

    def drop(ids):
        gone = set(with_silence(music, ids))
        music["items"] = [r for r in music["items"] if r["id"] not in gone]
    pl = mu.Playlist(music, total)
    if pl.total <= 0 or pl.over < 0.001:
        return Change(spec, changed=False)
    drop([p.id for p in pl.laid if p.file and p.start >= pl.total])
    music["repeat"] = False
    while True:                                      # a shorter song may get a shorter crossfade, then it starts later: again
        pl = mu.Playlist(music, total)
        last = next((p for p in reversed(pl.laid) if p.file), None)
        if last is None or pl.over < 0.001:
            break
        length = (last.end - last.start) / mu.RATE - pl.over
        if length < mu.MIN_SONG:
            drop([last.id])
        else:
            music["items"][_index(music["items"], last.id)]["out"] = round(last.at / mu.RATE + length, 6)
    _tidy(music)
    return Change(new)


def move(spec: dict, ids, index: int) -> Change:
    """The items `ids` (they keep their order) before the one that is now at `index`; the number of items = at the end."""
    new, items = _new(spec)
    ids = set(ids)
    taken = [r for r in items if r["id"] in ids]
    row = [r for r in items[:index] if r["id"] not in ids] + taken + [r for r in items[index:] if r["id"] not in ids]
    new["music"]["items"] = row
    return Change(new, [r["id"] for r in taken], changed=[r["id"] for r in row] != [r["id"] for r in items])


# ---- songs with the silence before them (what the window works with) ---------------------------------------------------
def songs(music: dict) -> list[dict]:
    return [r for r in music["items"] if "file" in r]


def with_silence(music: dict, ids) -> list[str]:
    """These songs and the silence right before each: it belongs to its song, and goes where that goes."""
    ids, out, gaps = set(ids), [], []
    for r in music["items"]:
        if "file" not in r:
            gaps.append(r["id"])
            continue
        if r["id"] in ids:
            out += [*gaps, r["id"]]
        gaps = []
    return out


def place_of(music: dict, k: int) -> int:
    """Index among the items for something that shall stand before the song number `k` (and before its silence); the number of songs
    = behind the last one."""
    items, rows = music["items"], songs(music)
    if k >= len(rows):
        return _index(items, rows[-1]["id"]) + 1 if rows else len(items)
    at = _index(items, rows[max(k, 0)]["id"])
    while at and "file" not in items[at - 1]:
        at -= 1
    return at


def place(spec: dict, total: float, ids, index: int, start: float | None = None, pull: float = 0.0) -> Change:
    """The songs `ids` (they keep their order) before the song number `index`, the first of them at final second `start`, with silence in
    front of it as needed; None, or a start that the song before does not allow: right behind that one.
    The song behind them stays where it is when there was silence before it: that gets shorter or longer. Without silence, or when there is
    no room, it stays joined to them. `pull`: seconds within which they join a neighbour (the magnet of the mouse)."""
    new, _ = _new(spec)
    music, chosen = new["music"], set(ids)
    rows = songs(music)
    group = [r["id"] for r in rows if r["id"] in chosen]
    if not group:
        return Change(spec, changed=False)
    after = next((r["id"] for r in rows[index:] if r["id"] not in chosen), None)

    def parts():
        return {p.id: p for p in reversed(mu.Playlist(music, total).laid)}               # the first round of each

    def silences(song_id):
        k = _index(music["items"], song_id)
        at = k
        while at and "gap" in music["items"][at - 1]:
            at -= 1
        return music["items"][at:k]
    old = parts()
    kept = {"before": silences(group[0]), "after": silences(after) if after else []}
    stays = old[after].start / mu.RATE if after in old and kept["after"] else None
    moved = with_silence(music, group)[len(kept["before"]):]
    lead = {r["id"] for rs in kept.values() for r in rs}
    taken = [r for r in music["items"] if r["id"] in moved]
    rest = [r for r in music["items"] if r["id"] not in moved and r["id"] not in lead]
    n = next((k for k, r in enumerate(rest) if r["id"] == after), None)
    if n is None:                                    # behind the last song
        n = max((k + 1 for k, r in enumerate(rest) if "file" in r), default=0)
    near = max(pull, mu.MIN_GAP)

    def lay(before: float, behind: float):
        def silence(key, seconds):
            if seconds < mu.MIN_GAP:
                return []
            was = kept[key]
            if len(was) == 1 and abs(was[0]["gap"] - seconds) < 1e-4:
                return was
            return [{"id": was[0]["id"] if was else mu.new_id(spec["music"]["items"] + made, mu.ITEM_ID), "gap": round(min(seconds, mu.GAP_MAX), 6)}]
        made = []
        made += silence("before", before)
        first = list(made)
        made += silence("after", behind)
        music["items"] = [*rest[:n], *first, *taken, *made[len(first):], *rest[n:]]
        return parts()
    now = lay(0.0, 0.0)
    ahead = next((now[r["id"]].end / mu.RATE for r in reversed(rest[:n]) if r["id"] in now), 0.0)
    if group[0] not in now or group[-1] not in now:  # behind the end of its file: it has no place of its own
        start = None
    gap = 0.0 if start is None or start - ahead < near else start - ahead
    now, behind = lay(gap, 0.0), 0.0
    if stays is not None and group[-1] in now:
        end, begins = now[group[-1]].end / mu.RATE, now[after].start / mu.RATE
        if stays - end >= near:
            behind = stays - end
        elif begins < stays and gap and gap + stays - begins >= mu.MIN_GAP:
            gap += stays - begins                    # joined, but the song behind does not move for the crossfade
        elif begins < stays and stays - end >= mu.MIN_GAP:
            behind = stays - end
    lay(gap, behind)
    if len(music["items"]) > mu.MAX_ITEMS:
        return Change(spec, changed=False)
    return Change(new, group, changed=music["items"] != spec["music"]["items"])


@dataclass
class Clipping:
    """Songs as they were when they were copied."""
    items: list[dict]
    files: list[dict]


def take(spec: dict, ids) -> Clipping:
    music, ids = spec["music"], set(with_silence(spec["music"], ids))
    items = [copy.deepcopy(r) for r in music["items"] if r["id"] in ids]
    used = {r.get("file") for r in items}
    return Clipping(items, [copy.deepcopy(f) for f in music["files"] if f["id"] in used])


def paste(spec: dict, what: Clipping, index: int) -> Change:
    """Before the item that is at `index` now. Change.ids: the new songs."""
    new, items = _new(spec)
    if not what.items or len(items) + len(what.items) > mu.MAX_ITEMS:
        return Change(spec, changed=False)
    files, file_of, ids = new["music"]["files"], {}, []
    for f in what.files:                             # its file may be out of the edit by now, its id even given to another
        same = next((x["id"] for x in files if x["path"].lower() == f["path"].lower() and x["source"] == f["source"]), "")
        file_of[f["id"]] = same or mu.new_id(files, mu.FILE_ID)
        if not same:
            files.append({**copy.deepcopy(f), "id": file_of[f["id"]]})
    for k, r in enumerate(what.items):
        r = {**r, "id": mu.new_id(items, mu.ITEM_ID), **({"file": file_of[r["file"]]} if "file" in r else {})}
        items.insert(index + k, r)
        ids += [r["id"]] if "file" in r else []
    return Change(new, ids)


def note_measured(music: dict, found: dict) -> bool:
    """Changes `music` itself: what was measured of one file, in every state of the edit that undo knows, so that it is no step of its
    own and is not lost by one. `found`: path, source, lufs, peak, seconds. A song that was used to its end goes on to it."""
    hit = False
    for f in music["files"]:
        if f["path"].lower() != found["path"].lower() or f["source"] != found["source"]:
            continue
        now = {k: found[k] for k in ("lufs", "peak", "seconds")}
        if all(f[k] == v for k, v in now.items()):
            continue
        for r in music["items"]:
            if r.get("file") == f["id"] and abs(r["out"] - f["seconds"]) < mu.TOL and r["in"] < now["seconds"] - mu.MIN_SONG:
                r["out"] = now["seconds"]
        f.update(now)
        hit = True
    return hit


def set_gain(spec: dict, ids: str | list[str], gain: float) -> Change:
    new, items = _new(spec)
    gain = round(min(max(float(gain), mu.GAIN_MIN), mu.GAIN_MAX), 6)
    ids = {ids} if isinstance(ids, str) else set(ids)
    rows = [r for r in items if r["id"] in ids and "file" in r and r["gain"] != gain]
    for r in rows:
        r["gain"] = gain
    return Change(new, [r["id"] for r in rows]) if rows else Change(spec, changed=False)


def set_silence(spec: dict, item_id: str, seconds: float) -> Change:
    """"Silence before (s)" of a song: made, changed, or taken away with 0."""
    new, items = _new(spec)
    k, seconds = _index(items, item_id), round(min(max(float(seconds), 0.0), mu.GAP_MAX), 6)
    seconds = seconds if seconds >= mu.MIN_GAP else 0.0
    before = items[k - 1] if k and "gap" in items[k - 1] else None
    if seconds == (before["gap"] if before else 0.0) or (before is None and len(items) >= mu.MAX_ITEMS):
        return Change(spec, [item_id], changed=False)
    if before is None:
        items.insert(k, {"id": mu.new_id(items, mu.ITEM_ID), "gap": seconds})
    elif seconds:
        before["gap"] = seconds
    else:
        del items[k - 1]
    return Change(new, [item_id])


def silence_before(music: dict, item_id: str) -> float:
    k = _index(music["items"], item_id)
    return music["items"][k - 1].get("gap", 0.0) if k else 0.0


def set_mode(spec: dict, seq: Sequence, mode: str) -> Change:
    """"main" (Music first): full level, all clips are muted. "back" (Background): low level, and the clips that "main" had muted are
    heard again; those the user muted stay muted. Change.ids: the clips it switched."""
    new, ids = _start(spec, seq), []
    new["music"].update(mode=mode, level=mu.LEVEL[mode])
    for c in new["clips"]:
        if mode == "main" and not c.get("mute"):
            c.update(mute=True, hush=True)
            ids.append(c["id"])
        elif mode == "back" and c.get("hush"):
            del c["mute"], c["hush"]
            ids.append(c["id"])
    if not ids and new["music"] == spec["music"]:
        return Change(spec, changed=False)
    return Change(new if ids else {**new, "clips": copy.deepcopy(spec["clips"])}, ids)


def settle(spec: dict, **values) -> Change:
    """Level, crossfade, fade_in, fade_out, repeat, duck: whatever is given, within the limits."""
    new, _ = _new(spec)
    new["music"] = mu.sanitize({**new["music"], **{k: v for k, v in values.items() if k in ("level", "crossfade", "fade_in", "fade_out", "repeat", "duck")}})[0]
    return Change(new, changed=new["music"] != spec["music"])


def set_title(spec: dict, file_id: str, title: str) -> Change:
    new, _ = _new(spec)
    f = next(f for f in new["music"]["files"] if f["id"] == file_id)
    f["title"] = mu.clean_title(title, f["path"])
    return Change(new, changed=new["music"] != spec["music"])


def measured(spec: dict, file_id: str, lufs: float | None, peak: float | None, seconds: float) -> Change:
    """What core.music_render.measure found, some time after the song was added. Nothing for undo to stop at."""
    new, _ = _new(spec)
    f = next((f for f in new["music"]["files"] if f["id"] == file_id), None)
    if f is None:
        return Change(spec, changed=False)
    f.update(lufs=lufs, peak=peak, seconds=round(seconds, 6))
    return Change(new, changed=new["music"] != spec["music"])


def relink(spec: dict, video: str, file_id: str, song: dict) -> Change:
    """"Choose the file again", and "Keep the edit" for a file that changed: the items keep their times, the title stays."""
    new, _ = _new(spec)
    f = next(f for f in new["music"]["files"] if f["id"] == file_id)
    f.update({k: song[k] for k in ("source", "seconds", "lufs", "peak")}, path=cs.store_path(video, song["path"]))
    return Change(new, file=file_id)
