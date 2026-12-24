"""ElevenLabs for the editor: is the key good, which voices are there, make the voice of one cue. The requests run in
threads, one at a time; `post(fn)` brings the answers to the Tk thread. No tkinter.

Only `generate` costs credits. A check reads the account, the voices and the models, which is free."""
import copy
import json
import threading
from dataclasses import dataclass

from core import voiceover as vo
from editor import key_store, trouble


@dataclass(frozen=True)
class Note:
    good: bool
    text: str


def client(key: str | None) -> vo.ElevenLabsClient | None:
    return vo.ElevenLabsClient(key, transport=lambda *a: vo.urllib_transport(*a)) if key else None


def kind_of(exc: Exception) -> str:
    """wrong | limited | quota | offline | other"""
    body = getattr(exc, "body", "") or ""
    if "invalid_api_key" in body:
        return "wrong"
    if "missing_permissions" in body:
        return "limited"
    if "quota_exceeded" in body:
        return "quota"
    if isinstance(exc, vo.VoiceoverError) and not exc.status and "Cannot reach" in str(exc):
        return "offline"
    return "wrong" if getattr(exc, "status", 0) == 401 else "other"


WORDS = {"wrong": "ElevenLabs does not accept this key.",
         "limited": "This key may not create speech. Allow Text to Speech for it at elevenlabs.io.",
         "quota": "The credits of this ElevenLabs account are used up.",
         "offline": "ElevenLabs cannot be reached. Is there an internet connection?"}


def explain(exc: Exception, folder: str = "") -> str:
    return WORDS.get(kind_of(exc)) or trouble.explain(exc, folder)


@dataclass
class Checked:
    note: Note
    wrong: bool = False
    voices: list | None = None           # None = could not be read
    models: list | None = None


def check(key: str) -> Checked:
    """Free reads only. A key can be good for speech without the right to read any of this."""
    c = client(key)
    used_up = account = False
    try:
        data = json.loads(c._call("GET", "/v1/user/subscription")[1])
        account = True
        used, limit = data.get("character_count"), data.get("character_limit")
        used_up = bool(isinstance(used, (int, float)) and isinstance(limit, (int, float)) and used >= limit > 0
                       and not (data.get("can_extend_character_limit") and data.get("allowed_to_extend_character_limit")))
    except (vo.VoiceoverError, ValueError, AttributeError) as exc:
        if kind_of(exc) != "limited":
            return Checked(Note(False, explain(exc)), kind_of(exc) == "wrong")
    out = Checked(Note(True, ""))
    try:
        out.voices = c.list_voices()
        out.models = c.list_models()
    except vo.VoiceoverError as exc:
        if kind_of(exc) != "limited":
            out.note = Note(False, explain(exc))
            return out
    if used_up:
        out.note = Note(False, WORDS["quota"])
    elif account or out.voices is not None:
        out.note = Note(True, "The key works.")
    else:
        out.note = Note(True, "The key is known, but it may not read the account or the voices. The first Generate will show "
                              "whether it may create speech.")
    return out


class Eleven:
    def __init__(self, model, post, on_change, confirm):
        """confirm(text) -> bool: asked before a long text is sent."""
        self.model, self._post, self._changed, self._confirm = model, post, on_change, confirm
        self.busy = ""                         # "" | "check" | "voices" | "generate"
        self.cue = ""                          # the cue being generated
        self.note: Note | None = None          # last thing learned about the key
        self.problems: dict[str, str] = {}     # cue id -> why its last Generate failed
        self.key = key_store.get()
        self.voices = vo.cached_voices()
        self.unlisted = False                  # this key may not read the voices
        self._asked = False
        self.closed = False
        self._thread = None

    def _start(self, busy: str, work, then):
        """work() in a thread, then(result) on the Tk thread."""
        self.busy = busy

        def run():
            try:
                res = work()
            except Exception as exc:                       # noqa: BLE001 - never leave a page on "busy"
                res = exc
            self._post(lambda: self._finished(then, res))
        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        self._changed()

    def _finished(self, then, res):
        if self.closed:
            return
        self.busy, self.cue, cue = "", "", self.cue
        then(res, cue)
        self._changed()

    # ---- key --------------------------------------------------------------------------------------------------
    def check(self) -> None:
        if self.key and not self.busy:
            self.note = None
            self._start("check", lambda key=self.key: check(key), lambda res, _: self._learned(res))

    def save(self, text: str) -> str:
        """Checks the key first; a wrong one is never stored over a good one. "" or why not even that."""
        key = "".join(text.split())
        if not key_store.usable(key):
            return "This is not an ElevenLabs key."
        if self.busy:
            return "Wait a moment…"

        def checked(res, _):
            if isinstance(res, Checked) and res.wrong:
                self.note = res.note
                return
            try:
                key_store.put(key)
            except OSError as exc:
                self.note = Note(False, f"Windows did not store the key: {exc}")
                return
            self.key, self.voices, self.problems = key, [], {}
            vo.store_voices([])
            self._learned(res)
        self.note = None
        self._start("check", lambda: check(key), checked)
        return ""

    def remove(self) -> None:
        try:
            key_store.remove()
        except OSError as exc:
            self.note = Note(False, f"Windows did not remove the key: {exc}")
        else:
            self.key, self.note, self.voices, self.problems = None, None, [], {}
            self.unlisted = self._asked = False
            vo.store_voices([])
        self._changed()

    def _learned(self, res):
        if isinstance(res, Exception):
            self.note = Note(False, explain(res))
            return
        self.note = res.note
        self._voices_read(res.voices, res.note.good)
        if res.models:
            vo.store_models(res.models)

    # ---- voices -------------------------------------------------------------------------------------------------
    def _voices_read(self, voices, good: bool):
        self._asked = True
        if voices is not None:
            self.voices, self.unlisted = voices, False
            vo.store_voices(voices)
        elif good:
            self.unlisted = True

    def want_voices(self) -> None:
        """Reads the list once, when a page first needs it."""
        if not self.key or self.voices or self._asked or self.busy:
            return
        self._asked = True

        def read(res, _):
            if isinstance(res, Exception):
                self.unlisted = kind_of(res) == "limited"
                if not self.unlisted:
                    self.note = Note(False, explain(res))
            else:
                self._voices_read(res, True)
        self._start("voices", client(self.key).list_voices, read)

    def labels(self) -> dict[str, vo.VoiceInfo]:
        """What the voice menu shows; two voices of one name get a piece of their id."""
        out = {}
        for v in self.voices:
            label = vo.voice_label(v)
            out[label if label not in out else f"{label} · {v.voice_id[:5]}"] = v
        return out

    # ---- generate ---------------------------------------------------------------------------------------------------
    def generate(self, cue_id: str) -> None:
        m = self.model
        voice = m.spec["voice"]
        cue = m.row("voice", cue_id)
        if cue is None or self.busy:
            return
        self.problems.pop(cue_id, None)
        plan = vo.generation_plan(voice, m.home, vo.cached_models(), [cue_id])
        problem = ("Write the text first." if not str(cue.get("text") or "").strip() else
                   "This folder is read-only: the voice cannot be saved here." if not m.writable else
                   "Choose a voice first." if not voice["voice_id"] else
                   f"The text is too long: {plan.too_long[0][1]} of {plan.too_long[0][2]} characters." if plan.too_long else
                   "Add your ElevenLabs key first." if plan.send and not self.key else "")
        if problem:
            self.problems[cue_id] = problem
            self._changed()
            return
        if plan.empty or (plan.needs_confirm and not self._confirm(vo.confirm_text(plan))):
            return
        snap, home, key = copy.deepcopy(voice), m.home, self.key
        i = vo.cue_index(snap["cues"], cue_id)
        text = snap["cues"][i]["text"]

        def made(res, _):
            if isinstance(res, Exception):
                self.problems[cue_id] = explain(res, home)
                return
            clip, fresh = res
            if fresh and clip.get("speech_end"):
                vo.update_rate(*vo.rate_key(snap), text, clip["speech_end"], vo.spec_speed(snap))
            if m.row("voice", cue_id) is not None:         # else deleted meanwhile: the file is kept and found again
                m.update_row("voice", cue_id, clip=clip)
        self.cue = cue_id
        self._start("generate", lambda: vo.produce_clip(client(key), home, snap, i, log=lambda t: None), made)
