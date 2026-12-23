"""Voice in vfast Editor from the outside: the REAL window, mpv and ffmpeg. Add cues, record them (ffmpeg's lavfi instead of a
microphone), hear one with its picture, close, open again, render, measure; then the same cues from ElevenLabs (fake transport)
and render again. VFAST_SHOTS=<folder> saves a picture of every screen."""
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import clipspec as cs, voiceover as vo  # noqa: E402
from core.clip_render import clips_dir, probe_media  # noqa: E402
from core.mpv_ipc import query_property  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402
from core.sidecar import read_file  # noqa: E402
from editor.inspector.voice import KeyForm, VoiceRow  # noqa: E402
from tests import test_editor_e2e as e2e  # noqa: E402
from tests.test_edit_render import loud, onset  # noqa: E402
from tests.test_editor_voice import GOOD, FakeEleven  # noqa: E402

# room noise and, 0.4 s after the countdown (3 x 0.6 s), a "voice" of 1500 Hz
MIC = "aevalsrc=exprs='0.001*(random(0)*2-1)+0.4*sin(2*PI*1500*t)*gte(t\\,2.4)':s=48000:d=60"


def band(path, chain):
    """Samples of one voice: the original is 440 Hz, the narration 1500 (recorded) or 2500 Hz (generated)."""
    import array
    a = array.array("h")
    a.frombytes(e2e.ff("-i", path, "-vn", "-af", chain, "-ac", "1", "-ar", "44100", "-f", "s16le", "-"))
    return a


@unittest.skipUnless(os.path.exists(ffmpeg_path()) and os.path.exists(mpv_path()), "bundled ffmpeg / mpv missing")
class VoiceJob(e2e.WholeJob):
    test_edit_close_reopen_render = test_an_edit_of_version_1 = None          # those have their own file

    def setUp(self):
        super().setUp()
        self.api = FakeEleven()
        self.api.audio = e2e.ff("-f", "lavfi", "-i", "sine=frequency=2500:duration=2.5:sample_rate=44100", "-af", "volume=6",
                                "-f", "mp3", "-")
        for p in (mock.patch("core.voiceover.urllib_transport", self.api),
                  mock.patch("editor.recording.list_microphones", lambda: ["USB Microphone (test)"]),
                  mock.patch("core.vo_record.dshow_input", lambda mic: ["-re", "-f", "lavfi", "-i", MIC])):
            p.start()
            self.addCleanup(p.stop)

    def opened(self):
        yield from self.until(lambda: self.win.ws is not None)
        yield from self.until(lambda: self.win.ws.embed.is_running() and self.ask("time-pos") is not None and not self.win.ws.embed.loading)
        yield 0.4

    def write(self, text):
        box = self.win.ws.page.box
        box.insert("end", text)
        box.event_generate("<KeyRelease>")
        self.win.ws.page._typed()

    def record(self, seconds, shots=""):
        ws = self.win.ws
        volume = self.ask("volume")
        self.key("<KeyPress-r>")
        yield 0.3
        self.assertEqual(ws.rec.state, "count")
        self.assertEqual(self.ask("volume"), 0)                          # nothing from the loudspeakers into the microphone
        if shots:
            self.shot(shots + "_count")
        yield from self.until(lambda: ws.rec.seconds > 1.0)
        self.assertFalse(self.ask("pause"))                              # the picture runs
        if shots:
            self.shot(shots + "_rec")
        yield from self.until(lambda: ws.rec.seconds > seconds)
        self.press("■ Stop", ws.page)
        yield from self.until(lambda: not ws.rec.busy)
        yield from self.until(lambda: self.ask("volume") == volume)
        yield 0.2

    def hear(self, cue_id, name):
        """Play one cue; how far picture and voice are apart, in seconds of the finished video."""
        ws, m = self.win.ws, self.win.ws.model
        m.select("voice", cue_id)
        yield 0.1
        start = m.span("voice", cue_id)[0]
        self.press("▶ Play", ws.page)
        pipe = rf"\\.\pipe\vfast-voice-{os.getpid()}-{id(ws.cue_player)}-{ws.cue_player._run}"
        off, shown = [], False
        yield from self.until(lambda: not self.ask("pause"))
        while ws.cue_player.cue:
            a = time.monotonic()
            v = query_property(pipe, "time-pos", timeout=0.3)
            p = self.ask("time-pos")
            took = time.monotonic() - a
            if v and p and took < 0.03:
                off.append(m.seq.from_player(p) - start - v)
            if len(off) > 4 and not shown:
                shown = True
                self.shot(name)
            yield 0.05
        yield from self.until(lambda: self.ask("pause") and self.ask("volume") == 100 and self.ask("aid") == 1)
        yield from self.player_at(start)
        self.offsets.append(off)

    # ---- the job -------------------------------------------------------------------------------------------------------
    def edit(self):
        win, self.offsets = self.win, []
        win.open_video(self.video)
        yield from self.opened()
        ws, m = win.ws, win.ws.model
        m.split(10)
        m.split(14)
        m.delete("clips", m.selected[1])
        m.split(16)
        m.split(25)
        m.set_speed(m.selected[1], 3)
        yield 0.2
        self.assertAlmostEqual(m.total, 30, delta=0.001)
        self.click(12)
        yield from self.player_at(12)
        self.press("Voice", ws)
        yield from self.until(lambda: ws.mics.names)
        self.shot("cue_empty")
        self.write("Halo semua, selamat datang di video ini.")
        yield from self.record(2.4, "cue")
        self.shot("cue_take")
        yield from self.record(1.6)
        self.assertEqual([t["id"] for t in m.current["takes"]], ["t1", "t2"])
        self.press(next(b for b in self.labels(ws.page) if b.startswith("○  Take 1")), ws.page)

        c = ws.timeline.canvas                                            # double-click on the Voice track, in the speed-up
        for _ in range(2):
            c.event_generate("<ButtonPress-1>", x=self.x(18.333), y=self.track_y(2))
            c.event_generate("<ButtonRelease-1>", x=self.x(18.333), y=self.track_y(2))
        yield 0.7
        m.set_span("voice", m.selected[1], 18 + 1 / 3)
        self.write("Bagian ini dipercepat.")
        yield from self.record(2.2)
        self.assertEqual([x["id"] for x in m.rows("voice")], ["c1", "c2"])
        yield from self.hear("c1", "cue_playing")
        yield from self.hear("c2", "cue_playing_fast")
        ws.escape()
        yield 0.2
        self.shot("project_voice")
        yield from self.until(lambda: m.save_state == "saved")
        self.kept = json.loads(json.dumps(m.spec))

    def labels(self, where):
        import customtkinter as ctk
        out = [where.cget("text")] if isinstance(where, ctk.CTkButton) else []
        for c in where.winfo_children():
            out += self.labels(c)
        return out

    def render(self, name):
        ws = self.win.ws
        self.press("Render", ws)
        if "Render again" in self.labels(ws.page):
            self.press("Render again", ws.page)
        self.press("Start", ws.page)
        yield from self.until(lambda: not ws.job.running, 90)
        self.assertEqual(ws.job.state, "done", ws.job.result)
        os.replace(ws.job.result.output, name)
        self.pictures.append(ws.job.result.picture)

    def again(self):
        win, self.pictures = self.win, []
        win.open_video(self.video)
        yield from self.opened()
        ws, m = win.ws, win.ws.model
        self.assertEqual(m.spec, self.kept)
        self.assertEqual(m.warnings, [])
        yield from self.render(self.first)
        self.assertEqual(self.pictures, ["made"])
        made = {n: os.path.getmtime(os.path.join(clips_dir(self.video), n)) for n in os.listdir(clips_dir(self.video))}
        self.assertEqual(len(made), 4)

        ws.show_block()                                                   # now ElevenLabs speaks the same cues
        ws.page._set_source("ElevenLabs")
        yield 0.2
        self.shot("project_no_key")
        m.select("voice", "c1")
        yield 0.2
        self.shot("cue_no_key")
        form = self.find(ws.page, KeyForm)
        form.entry.insert(0, GOOD)
        self.press("Save key", form)
        yield from self.until(lambda: ws.eleven.key and not ws.eleven.busy)
        yield 0.1
        self.find(ws.page, VoiceRow)._chosen("George · premade")
        yield 0.1
        self.shot("cue_generate")
        for cid in ("c1", "c2"):
            m.select("voice", cid)
            yield 0.1
            self.press("Generate", ws.page)
            yield from self.until(lambda: m.cue_state(cid) == "ok")
        yield 0.2
        self.shot("cue_generated")
        yield from self.hear("c2", "cue_playing_generated")
        self.key("<Control-comma>")
        yield 0.2
        self.shot("settings")
        yield from self.render(self.second)
        self.assertEqual(self.pictures, ["made", "reused"])
        self.assertEqual({n: os.path.getmtime(os.path.join(clips_dir(self.video), n)) for n in os.listdir(clips_dir(self.video))}, made)

    def find(self, where, cls):
        if isinstance(where, cls):
            return where
        return next((f for c in where.winfo_children() if (f := self.find(c, cls))), None)

    def measure(self, path, spec, chain, name):
        seq = cs.sequence_of(spec, {"m1": probe_media(self.video)})
        voice, orig = band(path, chain), band(path, "lowpass=f=700,lowpass=f=700,lowpass=f=700")
        rows = []
        for cue in spec["voice"]["cues"]:
            clip = vo.active_clip(cue, spec["voice"])
            start = cs.cue_start(cue, seq)
            end = start + clip["duration"]
            lead = clip.get("onset", 0.0)
            rows.append((start, end))
            heard = onset(voice, start - 0.5, end, 2500)
            print(f"{name} {cue['id']}: computed {start + lead:.3f} s, measured {heard:.3f} s")
            self.assertAlmostEqual(heard, start + lead, delta=0.035)
        self.assertLess(max(abs(s - t) for (s, _), t in zip(rows, (12.0, 18.333))), 0.03)     # a click is one pixel exact
        heard = [(0.1, 10), (10.1, rows[0][0] - 0.05), (rows[0][1] + 0.05, 15.95), (rows[1][1] + 0.05, 29.9)]     # 16-19 is the muted speed-up
        for a, b in heard:
            self.assertGreater(loud(orig, a, b), 0.98, (a, b))
        for a, b in rows:
            # (0.04: AAC smears an edge over its 23 ms block) only where the test voice itself starts or stops from one sample to the next (its click is in every band)
            win = [t / 200 for t in range(int((a + 0.04) * 200), int((b - 0.02) * 200)) if loud(orig, t / 200, t / 200 + 0.0051)]
            print(f"{name}: original sound heard under the cue at", win or "no moment")
            self.assertLess(len(win), 4)
            self.assertEqual([t for t in win if min(abs(t - a - 0.05), abs(t - b + 0.15)) > 0.02], [])
        self.assertAlmostEqual(vo.audio_duration(path), 30.0, delta=0.06)

    def test_voice_from_adding_to_the_file(self):
        self.first, self.second = os.path.join(self.dir, "one.mp4"), os.path.join(self.dir, "two.mp4")
        self.run_window(self.edit)
        self.assertEqual(sorted(os.listdir(vo.rec_dir(cs.voice_home(self.video)))), ["c1-t1.flac", "c1-t2.flac", "c2-t1.flac"])
        self.run_window(self.again)
        for off in self.offsets:
            print("picture ahead of voice, s:", " ".join(f"{x:+.2f}" for x in off))
            self.assertGreater(len(off), 5)
            self.assertLess(max(map(abs, off)), 0.15)
        with open(os.path.splitext(self.video)[0] + ".edit.json", encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn(GOOD, text)
        last = read_file(os.path.splitext(self.video)[0] + ".edit.json", cs.EDIT)[0]
        self.assertEqual(last["voice"]["cues"][0]["takes"], self.kept["voice"]["cues"][0]["takes"])     # the takes are still there
        self.measure(self.first, self.kept, "highpass=f=1000,highpass=f=1000", "recorded")
        self.measure(self.second, last, "highpass=f=2000,highpass=f=2000", "ElevenLabs")
        self.assertEqual(len(self.api.sent), 2)


if __name__ == "__main__":
    unittest.main()
