"""Recording one take for a cue: countdown (recorded too: its room tone), Stop, trimming in a thread, and finishing what an
interrupted recording left behind. Capture and trimming are core/vo_record.py. No tkinter: `post`, `after`, `cancel` are
injected."""
import os
import threading

from core import settings
from core import vo_record as vr
from core import voiceover as vo
from core.screen_record import list_microphones
from editor import trouble

COUNT, COUNT_MS, TICK_MS = 3, 600, 100
SILENT_S = 4.0            # s without anything new in the file: the microphone gives nothing any more
MIC_KEY, PANEL_MIC_KEY = "editor_mic", "voiceover_mic"      # the Voiceover panel's choice is the first proposal
DROPPED = ".dropped"


class Mics:
    """The microphones Windows knows, asked for once, in a thread."""

    def __init__(self, post, on_change):
        self._post, self._changed = post, on_change
        self.names: list[str] | None = None          # None = not known yet
        self.looking = False

    def want(self, again: bool = False):
        if self.looking or (self.names is not None and not again):
            return
        self.looking = True

        def work():
            try:
                names = list_microphones()
            except Exception:                        # noqa: BLE001 - an empty list says it
                names = []
            self._post(lambda: self._found(names))
        threading.Thread(target=work, daemon=True).start()
        self._changed()

    def _found(self, names: list[str]):
        self.names, self.looking = names, False
        self._changed()

    @property
    def wanted(self) -> str:
        """The chosen one, also when it is not plugged in; else the first there is."""
        return settings.get(MIC_KEY) or settings.get(PANEL_MIC_KEY) or (self.names or [""])[0]

    @property
    def ready(self) -> str:
        return self.wanted if self.wanted in (self.names or []) else ""

    def choose(self, name: str):
        settings.set(MIC_KEY, name)
        self._changed()


def advice(levels) -> str:
    """After a take, in the words of this window ("" = fine). Limits from core/vo_record.py."""
    if levels.speech_db is None:
        return ""
    if levels.speech_db < vr.TOO_QUIET_DB:
        return "This take is quiet. Move closer to the microphone, or raise its level in the Windows sound settings."
    if levels.noise_db is not None and levels.speech_db - levels.noise_db < vr.NOISY_GAP_DB:
        return "There is a lot of noise in this take. A quieter room or a closer microphone helps."
    return ""


class Recording:
    """state: idle | count | rec | finish"""

    def __init__(self, model, post, after, cancel, picture, on_change, recorder=None):
        """picture.hush(seconds) / .roll() / .stop(): the silent picture beside the speaking (CuePlayer)."""
        self.model, self._post, self._after, self._cancel = model, post, after, cancel
        self._picture, self._changed = picture, on_change
        self._recorder = recorder or vr.TakeRecorder(popen=vr.tied_popen)
        self.state, self.cue, self.count = "idle", "", 0
        self.on_lost = lambda: None                  # the microphone gave up: which ones are there now?
        self.notes: dict[str, str] = {}              # cue id -> advice or what went wrong
        self._take, self._raw, self._t0 = "", "", 0.0
        self._job = self._thread = self._result = None
        self._size, self._grew = 0, 0.0

    @property
    def active(self) -> bool:
        return self.state in ("count", "rec")

    @property
    def busy(self) -> bool:
        return self.state != "idle"

    @property
    def seconds(self) -> float:
        """Spoken so far, without the countdown."""
        return max(self._recorder.elapsed() - self._t0, 0.0) if self.state == "rec" else 0.0

    # ---- start and stop ----------------------------------------------------------------------------------------
    def start(self, cue_id: str, mic: str, at: float) -> str:
        """"" or why not. `at`: where the picture starts (player seconds)."""
        m, cue = self.model, self.model.row("voice", cue_id)
        if self.busy or cue is None:
            return ""
        if not m.writable:
            return "This folder is read-only: nothing can be recorded here."
        if not mic:
            return "Choose a microphone first."
        if not vo.can_add_take(cue):
            return f"A cue holds {vo.MAX_TAKES} takes. Remove one first."
        m.save_now()                                   # after a crash the cue must be there for its recording
        n = int(vo.next_take_id(cue)[1:])
        while any(os.path.exists(p) for p in (vr.take_path(m.home, vo.take_file_name(cue_id, f"t{n}")),
                                              vr.raw_path(m.home, cue_id, f"t{n}"))):
            n += 1                                     # also those of a removed take: never written over
        self._take, self._raw = f"t{n}", vr.raw_path(m.home, cue_id, f"t{n}")
        try:
            self._recorder.start(vr.dshow_input(mic), self._raw, log=lambda t: None)
        except (vr.RecordError, OSError) as exc:
            return f"The recording could not start: {trouble.explain(exc, m.home)}"
        self.notes.pop(cue_id, None)
        self.state, self.cue, self.count = "count", cue_id, COUNT
        self._size, self._grew = 0, 0.0
        self._picture.hush(at)
        self._job = self._after(COUNT_MS, self._tick)
        self._changed()
        return ""

    def _tick(self):
        self._job = None
        if not self.active:
            return
        why = self._recorder.failure()
        if why is not None or self._stalled():
            full = trouble.is_full(why or "", self.model.home)
            if not full:
                self.on_lost()
            if self.state == "rec":
                self._finish("The disk is full: this take ends there. Free some space before the next one." if full else
                             "The microphone stopped by itself: this take ends there. Is it still plugged in?")
            else:
                self._throw_away("Nothing can be recorded: the disk is full. Free some space, then try again." if full else
                                 "The microphone cannot be used. Is it plugged in, or is another program using it?")
            return
        if self.state == "count":
            self.count -= 1
            if self.count > 0:
                self._job = self._after(COUNT_MS, self._tick)
                self._changed()
                return
            self.state, self._t0 = "rec", self._recorder.elapsed()
            self._picture.roll()
        self._job = self._after(TICK_MS, self._tick)
        self._changed()

    def _stalled(self) -> bool:
        """Some drivers go on without a word when the microphone is pulled out. Silence is written too, so a file that has begun
        and does not grow means that."""
        try:
            size = os.path.getsize(self._raw)
        except OSError:
            size = 0
        now = self._recorder.elapsed()
        if size != self._size:
            self._size, self._grew = size, now
        return size > 0 and now - self._grew > SILENT_S

    def _no_tick(self):
        if self._job is not None:
            self._cancel(self._job)
            self._job = None

    def stop(self):
        """During the countdown nothing was said yet: nothing is kept."""
        if self.state == "count":
            self._throw_away("")
        elif self.state == "rec":
            self._finish("")

    def _throw_away(self, note: str):
        self._no_tick()
        raw = self._raw
        try:
            self._recorder.stop(3.0)
        except vr.RecordError:
            pass
        _remove(raw, raw + ".log")
        if note:
            self.notes[self.cue] = note
        self.state, self.cue = "idle", ""
        self._picture.stop()
        self._changed()

    # ---- the take ----------------------------------------------------------------------------------------------------
    def _finish(self, note: str):
        self._no_tick()
        self.state = "finish"
        self._picture.stop()
        self._make(self.cue, self._take, self._raw, note, self._recorder.stop)

    def recover(self, cue_id: str):
        """What an interrupted recording of this cue left behind becomes a take."""
        found = next((x for x in self.model.leftovers if x[0] == cue_id), None)
        if found and not self.busy:
            self.state, self.cue = "finish", cue_id
            self.notes.pop(cue_id, None)
            self._make(cue_id, found[1], found[2], "", lambda: None)

    def discard(self, cue_id: str):
        """Not offered again. The files stay, under another name."""
        for cid, _, raw in list(self.model.leftovers):
            if cid == cue_id:
                _drop(raw)
        self._look_again()

    def _make(self, cue_id: str, take_id: str, raw: str, note: str, first):
        m = self.model
        cue = m.row("voice", cue_id) or {}
        home, text, how = m.home, cue.get("text", ""), dict(m.spec["voice"]["recording"])

        def work():
            take = levels = None
            said = note
            try:
                first()
                take, levels = vr.make_take(raw, home, cue_id, take_id, text, how, log=lambda t: None)
                said = note or advice(levels)
                _remove(raw + ".log")
            except vr.NoSpeech:
                said = "Nobody was heard in this recording. Is it the right microphone, and is it switched on?"
                _drop(raw)
            except Exception as exc:                   # noqa: BLE001 - never leave the page on "Finishing"
                said = f"The take could not be finished: {trouble.explain(exc, home)[-300:]}"
            self._result = (cue_id, text, take, said)
            self._post(self._collect)
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()
        self._changed()

    def _collect(self):
        """Also called by settle(): the result is taken once."""
        if self._result is None:
            return
        (cue_id, text, take, note), self._result = self._result, None
        self.state, self.cue = "idle", ""
        if take is not None:
            if text.strip() and take.get("speech_end"):
                vo.update_rate(*vo.RECORDED_RATE_KEY, text, take["speech_end"], 1.0)
            if not self.model.add_take(cue_id, take):
                note = f"The recording could not be added to its cue; it was kept as {take['file']}."
        if note:
            self.notes[cue_id] = note
        self._look_again()

    def _look_again(self):
        self.model.leftovers = vr.leftovers(self.model.home)
        self.model.refresh()
        self._changed()

    def settle(self, seconds: float = 20.0):
        """Leaving the video: what is being recorded is finished and in the edit when this returns."""
        self.stop()
        if self.state == "finish" and self._thread is not None:
            self._thread.join(seconds)
            self._collect()


def _drop(raw: str):
    try:
        os.replace(raw, raw + DROPPED)
    except OSError:
        pass
    _remove(raw + ".log")


def _remove(*paths: str):
    for p in paths:
        try:
            os.remove(p)
        except OSError:
            pass
