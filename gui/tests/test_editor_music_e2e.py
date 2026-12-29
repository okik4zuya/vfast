"""Music in vfast Editor from the outside: the REAL window, both REAL players and REAL ffmpeg, without a sound (volume 0). Songs are added,
arranged with mouse and keys, heard with the picture, ducked under a cue; close, open again, render, and measure the file; then the clips as
files with and without the music. VFAST_SHOTS=<folder> saves a picture of every screen."""
import array
import json
import math
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import music as mu, music_render as mr, vo_record as vr, voiceover as vo  # noqa: E402
from core.clip_render import each_outputs, probe_media  # noqa: E402
from core.paths import ffmpeg_path, mpv_path  # noqa: E402
from editor import clip_embed  # noqa: E402
from editor.inspector.music import MusicPage, SongPage  # noqa: E402
from tests import test_editor_e2e as e2e  # noqa: E402

TONES = {"video": 440, "one": 1000, "two": 2300, "three": 3700, "voice": 5200}
RATE = 16000


@unittest.skipUnless(os.path.exists(ffmpeg_path()) and os.path.exists(mpv_path()), "bundled ffmpeg / mpv missing")
class MusicJob(e2e.WholeJob):
    test_edit_close_reopen_render = test_an_edit_of_version_1 = None          # those have their own file

    def setUp(self):
        super().setUp()
        p = mock.patch.object(clip_embed, "OPTIONS", (*clip_embed.OPTIONS, "--volume=0"))
        p.start()
        self.addCleanup(p.stop)
        self.songs = [os.path.join(self.dir, n) for n in ("1 one.mp3", "2 two.wav", "10 it's three, 100%.m4a")]
        for path, name, s in zip(self.songs, ("one", "two", "three"), (12, 10, 14)):
            e2e.ff("-f", "lavfi", "-i", f"sine=frequency={TONES[name]}:duration={s}:sample_rate=44100", "-ac", "2", path)

    # ---- helpers ------------------------------------------------------------------------------------------------------
    def opened(self):
        yield from self.until(lambda: self.win.ws is not None)
        yield from self.until(lambda: self.win.ws.embed.is_running() and self.ask("time-pos") is not None and not self.win.ws.embed.loading)
        yield 0.3

    def heard(self, more=0.0):
        """The music plays beside the picture."""
        music = self.win.ws.music
        music.trace = []
        yield from self.until(lambda: len(music.trace) > 12 and all(r[3] and abs(r[2]) < 0.13 for r in music.trace[-10:]))
        yield more

    def pieces_there(self):
        music, m = self.win.ws.music, self.win.ws.model
        yield from self.until(lambda: not m.unmeasured and music.track is not None and music.track.looked and music.track.row
                              and all(p.name in music.track.ready for p in music.track.row if p.layers), 30)

    def levels(self, path):
        """{tone: [dB per half second]}"""
        a = array.array("h")
        a.frombytes(e2e.ff("-i", path, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"))
        n, out = RATE // 2, {}
        for name, f in TONES.items():
            w, rows = 2 * math.cos(2 * math.pi * f / RATE), []
            for k in range(0, len(a) - n + 1, n):
                s1 = s2 = 0.0
                for x in a[k:k + n]:
                    s1, s2 = x + w * s1 - s2, s1
                rows.append(10 * math.log10(max(s1 * s1 + s2 * s2 - w * s1 * s2, 1e-9) / (n / 2 * 32768) ** 2))
            out[name] = rows
        return out

    # ---- the job --------------------------------------------------------------------------------------------------------
    def edit(self):
        win = self.win
        win.open_video(self.video)
        yield from self.opened()
        ws, m = win.ws, win.ws.model
        self.assertIsNone(ws.music.proc)                                         # no music: no second player
        self.assertEqual(ws.music._threads, [])
        m.split(10)
        m.split(34)
        m.set_speed(["v2"], 3)                                                    # 10 + 8 + 6 s
        self.assertAlmostEqual(m.total, 24, delta=0.01)
        with mock.patch("editor.workspace.filedialog.askopenfilenames", return_value=[self.songs[2], self.songs[0], self.songs[1]]):
            ws.audio_button.invoke()
        yield from self.until(lambda: len(m.rows("music")) == 3)
        yield from self.pieces_there()
        self.assertIsInstance(ws.page, MusicPage)
        self.shot("music_page")
        self.assertEqual([f["title"] for f in m.spec["music"]["files"]], ["1 one", "2 two", "10 it's three, 100%"])
        self.assertTrue(all(f["lufs"] is not None for f in m.spec["music"]["files"]))
        steps = len(m.history._past)

        ws.page.mode._command("Music first")
        yield 0.2
        self.assertTrue(all(r.get("mute") for r in m.rows("clips")))
        self.assertEqual(len(m.history._past), steps + 1)                        # measuring was no step
        m.set_mute(["v1"], False)                                                # this one is heard under the music, 6 dB down
        m.set_gain(["v1"], -6)
        yield from self.pieces_there()
        ws.seek(2)
        yield from self.player_at(2)
        self.key("<space>")
        yield from self.heard()
        self.assertEqual(self.ask("volume-gain"), -6)
        y = self.track_y(3)
        self.click(4, y)                                                        # a song; then its end 4 s earlier (a click pauses, as everywhere)
        self.assertEqual(m.selected, ("music", "a1"))
        self.assertIsInstance(ws.page, SongPage)
        end = m.span("music", "a1")[1]
        self.assertAlmostEqual(end, 12, delta=0.1)
        self.drag(self.x(m.strips("music")[0].b) - 2, self.x(m.strips("music")[0].b - 4) - 2, y)
        self.assertAlmostEqual(m.row("music", "a1")["out"], 8, delta=0.15)
        m.trim_song("a1", "out", 8)
        yield from self.pieces_there()
        self.key("<space>")
        yield from self.heard()
        m.set_song("a1", gain=-1)                                                # an edit while it plays: heard after a moment
        yield from self.pieces_there()
        yield from self.heard()
        self.assertFalse(self.ask("pause"))
        m.set_song("a1", gain=0)
        self.shot("song_playing")
        self.key("<space>")
        yield 0.6
        self.assertFalse(ws.music.playing)
        self.assertLess(abs(ws.music.trace[-1][2]), 0.03)                        # it waits at the right place
        m.select("music", "a3")
        self.key("<Alt-Left>")                                                   # one, three, two
        self.assertEqual(m.ids("music"), ["a1", "a3", "a2"])
        ws.seek(12)
        yield from self.player_at(12)
        self.key("<KeyPress-s>")                                                 # three is cut at 12, its rest deleted
        self.assertEqual(len(m.ids("music")), 4)
        rest = m.ids("music")[2]
        m.select("music", rest)
        self.key("<KeyPress-Delete>")
        self.assertEqual(m.ids("music"), ["a1", "a3", "a2"])
        m.set_music(crossfade=1, fade_out=2)
        cue = m.add("voice", 3.0)                                                # a take of 2 s: the music goes down
        os.makedirs(vo.rec_dir(m.home), exist_ok=True)
        name = vo.take_file_name(cue, "t1")
        e2e.ff("-f", "lavfi", "-i", f"sine=frequency={TONES['voice']}:duration=2:sample_rate=48000", vr.take_path(m.home, name))
        m.change(voice=dict(m.spec["voice"], engine="recorded"))
        m.add_take(cue, {"id": "t1", "file": name, "duration": 2.0, "onset": 0.0, "speech_end": 2.0, "text_hash": "", "created": ""})
        self.assertAlmostEqual(mu.level_at(m.envelope, 4), -12, delta=0.1)
        yield from self.pieces_there()
        ws.seek(14)                                                              # through the 3x clip
        yield from self.player_at(14)
        self.key("<space>")
        yield from self.heard(1.0)
        self.key("<space>")
        yield from self.until(lambda: self.ask("pause") and m.save_state == "saved")
        self.spec = json.loads(json.dumps(m.spec["music"]))
        self.shot("four_tracks")

    def again(self):
        win = self.win
        win.open_video(self.video)
        yield from self.opened()
        ws, m = win.ws, win.ws.model
        self.assertEqual(m.spec["music"], self.spec)
        yield from self.pieces_there()
        used = {p.name for p in ws.music.track.row if p.layers}
        self.assertLessEqual({n for n in os.listdir(mr.folder_of(self.video)) if not n.startswith("silence")}, used)       # what is not used is gone
        before = {n: os.stat(os.path.join(mr.folder_of(self.video), n)).st_ctime_ns for n in used}
        self.key("<space>")
        yield from self.heard()
        ws.show_render()
        yield 0.1
        self.shot("render")
        ws.start_render()
        yield from self.until(lambda: not ws.job.running, 90)
        self.assertEqual(ws.job.state, "done", ws.job.result)
        self.assertEqual({n: os.stat(os.path.join(mr.folder_of(self.video), n)).st_ctime_ns for n in used}, before)          # the same pieces
        self.output = ws.job.result.output
        self.placed = {i: m.span("music", i) for i in m.ids("music")}
        ws.page.again()
        ws.page._pick(each=True)
        yield 0.1
        self.shot("render_each")
        self.files = list(each_outputs(self.video, m.seq).values())
        ws.start_render("full", m.all_clips)
        yield from self.until(lambda: not ws.job.running, 90)
        self.assertEqual(ws.job.state, "done", ws.job.result)
        self.with_music = self.levels(self.files[0]), self.levels(self.files[2])
        ws.page.again()
        ws.page._pick(each_music=False)
        ws.start_render("full", m.all_clips)
        yield from self.until(lambda: not ws.job.running, 90)
        self.assertEqual(ws.job.state, "done", ws.job.result)
        self.without = self.levels(self.files[0])

    def test_import_edit_close_reopen_render(self):
        self.run_window(self.edit)
        with open(os.path.splitext(self.video)[0] + ".edit.json", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["music"], self.spec)
        self.run_window(self.again)
        self.assertAlmostEqual(probe_media(self.output).duration, 24, delta=0.06)
        got = self.levels(self.output)
        one, three, two = (self.placed[i] for i in ("a1", "a3", "a2"))
        self.assertEqual((round(one[0], 2), round(one[1], 2), round(three[0], 2)), (0, 8, 7))

        def mean(name, a, b):
            rows = got[name][round(a * 2):round(b * 2)]
            return sum(rows) / len(rows)
        self.assertGreater(mean("one", 0.5, 2.5), -25)                            # each song where the window showed it, and nowhere else
        self.assertLess(mean("one", 8.5, 23), -60)
        self.assertGreater(mean("three", 8.5, three[1] - 1.5), -25)
        self.assertLess(mean("three", 0, 6.5), -60)
        self.assertGreater(mean("two", three[1] + 0.5, min(two[1], 24) - 2.5), -25)
        self.assertLess(mean("two", 0, three[0] + 3), -60)
        self.assertGreater(mean("video", 0.5, 9.5), -45)                          # the clip that is not muted
        self.assertLess(mean("video", 10.5, 23), -60)
        self.assertGreater(mean("voice", 3.5, 4.5), -30)                          # the cue, and the music 12 dB lower under it
        self.assertAlmostEqual(mean("one", 0.5, 2.5) - mean("one", 3.5, 4.5), 12, delta=1.5)
        self.assertAlmostEqual(mean("one", 0.5, 2.5) - mean("one", 6, 7), 0, delta=1)
        self.assertGreater(max(self.with_music[0]["one"]), -30)
        self.assertGreater(max(self.with_music[1]["two"]), -30)
        self.assertLess(max(self.without["one"]), -60)
        self.assertGreater(max(self.without["video"]), -45)
        self.assertFalse(probe_media(self.files[2]).has_audio)                    # muted, and no music: no sound at all, as before


if __name__ == "__main__":
    unittest.main()
