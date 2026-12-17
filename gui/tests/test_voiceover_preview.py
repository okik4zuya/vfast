"""Voiceover synced preview (phase 4b, option B): one FLAC of the whole timeline, added to mpv as one external audio
track. Pure parts with fakes, the build with REAL ffmpeg, the track handling with a REAL bin/mpv.exe (--vo=null,
--ao=pcm: the tone's onset in the written samples tells whether it is in sync).
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_voiceover_preview"""
import array
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import voiceover as vo  # noqa: E402
from core.mpv_ipc import query_property, send_command  # noqa: E402
from core.paths import ffmpeg_path, ffprobe_path, mpv_path  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
R = vo.PREVIEW_RATE
P = vo.Placement


def ff(*args):
    r = subprocess.run([ffmpeg_path(), "-v", "error", "-y", *args], capture_output=True, text=True, creationflags=NOWIN)
    assert r.returncode == 0, r.stderr


def tone(path, seconds, freq=1000):
    ff("-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration={seconds}", "-c:a", "libmp3lame",
       "-b:a", "128k", path)


def onsets(path):
    """Starts of sound (silencedetect ends) in any audio file."""
    r = subprocess.run([ffmpeg_path(), "-i", path, "-af", "silencedetect=noise=-50dB:d=0.3", "-f", "null", "-"],
                       capture_output=True, text=True, creationflags=NOWIN)
    return [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]


class Pure(unittest.TestCase):
    def test_preview_uses_the_render_builder(self):
        segs = vo.timeline_segments([P("b.mp3", 6.0, 1.0), P("a.mp3", 2.0, 1.0)], 10.0, R)
        self.assertEqual([(g.first, g.end, [c[0] for c in g.clips]) for g in segs],
                         [(0, 2 * R, []), (2 * R, 3 * R, ["a.mp3"]), (3 * R, 6 * R, []), (6 * R, 7 * R, ["b.mp3"]),
                          (7 * R, 10 * R, [])])
        g = vo.timeline_graph(segs, R, "mono", "s16")
        self.assertIn("anullsrc=r=44100:cl=mono", g)
        self.assertIn("amovie=a.mp3,asetpts=PTS-STARTPTS", g)       # bare name, timestamps reset before trimming
        self.assertIn("sample_fmts=s16", g)

    def test_end_and_unknown_duration(self):
        segs = vo.timeline_segments([P("b.mp3", 4.0, 0.0), P("c.mp3", 9.5, 3.0), P("late.mp3", 12.0, 1.0)], 10.0, R)
        self.assertEqual([(g.first, g.end, [c[0] for c in g.clips]) for g in segs],
                         [(0, 4 * R, []), (4 * R, round(9.5 * R), ["b.mp3"]),    # unknown length: up to c
                          (round(9.5 * R), 10 * R, ["c.mp3"])])                  # cut at the end; late left out
        self.assertEqual([(g.first, g.end) for g in vo.timeline_segments([], 3.0, R)], [(0, 3 * R)])

    def test_signature(self):
        a = [P("x/a.mp3", 2.0, 1.0)]
        self.assertIsNone(vo.preview_signature([], 10.0))
        self.assertEqual(vo.preview_signature(a, 10.0), vo.preview_signature([P("y/a.mp3", 2.0, 1.0)], 10.0))
        self.assertNotEqual(vo.preview_signature(a, 10.0), vo.preview_signature([P("a.mp3", 2.5, 1.0)], 10.0))
        self.assertNotEqual(vo.preview_signature(a, 10.0), vo.preview_signature(a, 11.0))


class FakePlayer:
    """track-list + the commands apply_player_audio sends."""

    def __init__(self, original=True):
        self.tracks = [{"id": 1, "type": "video"}]
        if original:
            self.tracks.append({"id": 1, "type": "audio", "external": False})
        self.sent, self.props, self.next_id = [], {}, 2

    def send(self, cmd):
        self.sent.append(cmd)
        if cmd[0] == "audio-add":
            self.tracks.append({"id": self.next_id, "type": "audio", "external": True, "external-filename": cmd[1],
                                "title": cmd[3]})
            self.next_id += 1
        elif cmd[0] == "audio-remove":
            self.tracks = [t for t in self.tracks if not (t["type"] == "audio" and t["id"] == cmd[1])]
        elif cmd[0] == "set_property":
            self.props[cmd[1]] = cmd[2]
        return {"error": "success"}

    def query(self, prop):
        return [dict(t) for t in self.tracks] if prop == "track-list" else None

    def ours(self):
        return [t for t in self.tracks if t.get("title") == vo.VO_TRACK_TITLE]


class PlayerAudio(unittest.TestCase):
    def apply(self, pl, path, orig):
        return vo.apply_player_audio(pl.send, pl.query, path, orig)

    def test_add_select_swap_remove(self):
        pl = FakePlayer()
        self.assertTrue(self.apply(pl, "C:/c/preview-1.flac", False))
        self.assertEqual(pl.props, {"aid": 2, "mute": False})
        self.apply(pl, "C:/c/preview-1.flac", False)                          # same file: not added twice
        self.assertEqual(len(pl.ours()), 1)
        self.apply(pl, "C:/c/preview-2.flac", False)                          # newer preview replaces it
        self.assertEqual([t["external-filename"] for t in pl.ours()], ["C:/c/preview-2.flac"])
        self.assertEqual(pl.props["aid"], 3)
        self.apply(pl, "C:/c/preview-2.flac", True)                           # Hear original
        self.assertEqual(pl.props, {"aid": 1, "mute": False})
        self.apply(pl, None, False)                                           # nothing generated: silent
        self.assertEqual((pl.ours(), pl.props), ([], {"aid": 1, "mute": True}))

    def test_video_without_audio_and_player_not_ready(self):
        pl = FakePlayer(original=False)
        self.apply(pl, None, True)
        self.assertEqual(pl.props, {"aid": "no", "mute": True})
        self.assertFalse(vo.apply_player_audio(lambda c: None, lambda p: None, "x.flac", False))


@unittest.skipUnless(os.path.exists(ffmpeg_path()), "bundled ffmpeg missing")
class RealBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.video = os.path.join(cls.tmp.name, "lesson_cut.mp4")
        folder = vo.cache_dir(cls.video)
        os.makedirs(folder)
        cls.clips = []
        for name, secs, freq in (("aa11.mp3", 1.5, 440), ("bb22.mp3", 3.0, 660), ("cc33.mp3", 3.0, 880)):
            path = os.path.join(folder, name)
            tone(path, secs, freq)
            cls.clips.append(path)
        # b (3 s) at 10.0 overlaps c at 12.0 -> one island, both mixed (as in the render)
        cls.placements = [P(cls.clips[0], 2.0, 1.5), P(cls.clips[1], 10.0, 3.0), P(cls.clips[2], 12.0, 3.0)]
        cls.t0 = time.perf_counter()
        cls.out = vo.build_preview(cls.video, cls.placements, 20.0)
        cls.secs = time.perf_counter() - cls.t0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_exact_length_mono_flac(self):
        r = subprocess.run([ffprobe_path(), "-v", "error", "-show_entries", "stream=codec_name,channels,duration",
                            "-of", "csv=p=0", self.out], capture_output=True, text=True, creationflags=NOWIN)
        codec, channels, dur = r.stdout.strip().split(",")
        self.assertEqual((codec, channels), ("flac", "1"))
        self.assertAlmostEqual(float(dur), 20.0, delta=0.001)
        self.assertLess(self.secs, 10)

    def test_onsets_on_time(self):
        found = onsets(self.out)
        for t in (2.0, 10.0):
            self.assertTrue(any(abs(x - t) < 0.01 for x in found), (t, found))
        # c starts right where b is cut (no silence between): check by level around 12 s instead
        self.assertNotIn(12.0, [round(x, 1) for x in found])

    def test_reused_and_cleaned(self):
        mtime = os.path.getmtime(self.out)
        self.assertEqual(vo.build_preview(self.video, self.placements, 20.0), self.out)
        self.assertEqual(os.path.getmtime(self.out), mtime)
        other = vo.build_preview(self.video, self.placements[:1], 20.0)
        self.assertNotEqual(other, self.out)
        vo.clean_previews(self.video, keep=self.out)
        self.assertFalse(os.path.exists(other))
        self.assertTrue(os.path.exists(self.out))
        self.assertEqual([n for n in os.listdir(vo.cache_dir(self.video)) if n.endswith((".txt", ".part"))], [])

    def test_no_placements_is_an_error(self):
        with self.assertRaises(vo.VoiceoverError):
            vo.build_preview(self.video, [], 20.0)


def pcm_onsets(path, thr=0.05):
    with wave.open(path) as w:
        ch, rate = w.getnchannels(), w.getframerate()
        data = array.array("h", w.readframes(w.getnframes()))
    lim, out, last = thr * 32767, [], -1.0
    for i in range(0, len(data), ch):
        if abs(data[i]) > lim:
            t = i / ch / rate
            if t - last > 0.05:
                out.append(round(t, 3))
            last = t
    return out


@unittest.skipUnless(os.path.exists(mpv_path()) and os.path.exists(ffmpeg_path()), "bundled mpv/ffmpeg missing")
class RealMpv(unittest.TestCase):
    """The preview track added over IPC to a RUNNING player, then a seek: the tone (clip at 2.0 s) must come 0.5 s
    after a seek to 1.5 s. Measured with --ao=pcm (the written samples, not wall-clock)."""

    def test_track_added_swapped_and_in_sync_after_seek(self):
        with tempfile.TemporaryDirectory() as d:
            video = os.path.join(d, "v.mp4")
            ff("-f", "lavfi", "-i", "testsrc2=size=160x90:rate=30", "-f", "lavfi", "-i",
               "anullsrc=r=44100:cl=stereo", "-t", "6", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
               video)
            folder = vo.cache_dir(video)
            os.makedirs(folder)
            clip = os.path.join(folder, "tone1.mp3")
            tone(clip, 1.0)
            first = vo.build_preview(video, [P(clip, 4.0, 1.0)], 6.0)
            second = vo.build_preview(video, [P(clip, 2.0, 1.0)], 6.0)
            pcm = os.path.join(d, "out.wav")
            pipe = rf"\\.\pipe\vfast-vo-test-{os.getpid()}"
            proc = subprocess.Popen([mpv_path(), video, "--no-config", "--vo=null", "--ao=pcm",
                                     f"--ao-pcm-file={pcm}", "--audio-format=s16", "--audio-samplerate=44100",
                                     "--audio-channels=stereo", "--pause", "--keep-open=yes", "--mute=yes",
                                     f"--input-ipc-server={pipe}"], creationflags=NOWIN,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                def send(cmd):
                    return send_command(pipe, cmd)

                def query(prop):
                    return query_property(pipe, prop, timeout=1.0)

                for _ in range(50):
                    if vo.apply_player_audio(send, query, first, False):
                        break
                    time.sleep(0.2)
                self.assertTrue(vo.apply_player_audio(send, query, second, False))     # swap (after Generate)
                tracks = query("track-list")
                ours = [t for t in tracks if t.get("title") == vo.VO_TRACK_TITLE]
                self.assertEqual(len(ours), 1)
                self.assertEqual(os.path.normcase(ours[0]["external-filename"]), os.path.normcase(second))
                self.assertEqual(query("aid"), ours[0]["id"])
                self.assertIs(query("mute"), False)
                send(["seek", 1.5, "absolute+exact"])
                send(["set_property", "pause", False])
                time.sleep(3.5)
                send(["quit"])
                proc.wait(10)
            finally:
                if proc.poll() is None:
                    proc.kill()
            found = pcm_onsets(pcm)
            self.assertTrue(found, "no tone written")
            self.assertAlmostEqual(found[0], 0.5, delta=0.03)


if __name__ == "__main__":
    unittest.main()
