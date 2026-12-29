"""editor/music_player.py. First without any player: which pieces are made and when a row is loaded. Then with the real mpv and ffmpeg:
does the music follow, how loud is it, and does nobody write a piece twice."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import music as mu, music_render as mr  # noqa: E402
from core.edit_render import RenderError  # noqa: E402
from core.mpv_ipc import Connection, query_property, send_command  # noqa: E402
from core.paths import ffmpeg_path, mpv_clips_script_path, mpv_path  # noqa: E402
from core.sequence import Clip, Media, Sequence  # noqa: E402
from editor import music_player as mp  # noqa: E402
from editor.songs import Loudness  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def music(*seconds, crossfade=0.0, **values):
    files = [{"id": f"s{k}", "path": f"song{k}.wav", "source": None, "title": f"Song {k}", "seconds": float(n), "lufs": -14.0, "peak": -6.0}
             for k, n in enumerate(seconds, 1)]
    items = [{"id": f"a{k}", "file": f["id"], "in": 0.0, "out": f["seconds"], "gain": 0.0} for k, f in enumerate(files, 1)]
    return {**mu.default_music(), "files": files, "items": items, "crossfade": crossfade, "fade_in": 0.0, "fade_out": 0.0, **values}


def row_of(m, total=100.0):
    return mu.pieces(mu.Playlist(m, total))


class Rows(unittest.TestCase):
    def track(self, m, **kw):
        t = mp.Track(row_of(m), "v.mp4", "folder", None, [(0.0, 0.0)], **kw)
        t.looked = True
        return t

    def test_what_is_made_first(self):
        t = self.track(music(30, 30, 30), gone={"s2"}, waiting={"s3"})
        songs = [p for p in t.row if p.layers]
        self.assertEqual(t.missing(0), [songs[0]])                      # gone: never, being measured: not yet
        t.gone = t.waiting = frozenset()
        self.assertEqual(t.missing(45), [songs[1], songs[2], songs[0]])
        t.ready.add(songs[2].name)
        t.failed.add(songs[0].name)
        self.assertEqual(t.missing(45), [songs[1]])
        self.assertTrue(t.hopeless(songs[0]))

    def test_silence_where_a_piece_is_not_there(self):
        t = self.track(music(30, 30))
        self.assertEqual(t.edl(), "")
        songs = [p for p in t.row if p.layers]
        t.ready.add(songs[1].name)
        text = t.edl()
        self.assertEqual((text.count(songs[1].name), text.count(songs[0].name)), (1, 0))
        self.assertGreaterEqual(text.count(mu.GAP.name), 1)
        t.ready |= {p.name for p in t.row}
        self.assertEqual(t.edl(), mu.edl(t.row, "folder"))
        long = mu.pieces(mu.Playlist(music(5, repeat=False), 1500.0))
        text = mu.edl_with_gaps(long, "x", {long[0].name})
        self.assertEqual(sum(float(e.rsplit(",", 1)[1]) for e in text[6:].split(";")), 1500)

    def following(self, track):
        owner = mock.Mock(_closed=False, playing=True, track=track)
        asked = []

        class Fake:
            def ask(self, *command):
                asked.append(command)

            def set(self, prop, value):
                asked.append((prop, value))

            def get(self, prop):
                loaded = [c for c in asked if c[0] == "loadfile"]
                return {"path": loaded[-1][1] if loaded else None, "time-pos": 0.0, "seeking": False}.get(prop)
        f = mp._Following(owner, Fake(), Fake())
        return f, lambda: sum(c[0] == "loadfile" for c in asked)

    def test_when_a_row_is_loaded(self):
        with mock.patch.object(mp.os.path, "isfile", return_value=True):
            old = self.track(music(30, 30, 30))
            f, loads = self.following(old)
            songs = [p for p in old.row if p.layers]
            self.assertFalse(f.load_if_due(old, 0, True))                # nothing is there yet
            old.ready.add(songs[0].name)
            self.assertTrue(f.load_if_due(old, 0, True))                 # what is heard now is there
            old.ready.add(songs[1].name)
            self.assertFalse(f.load_if_due(old, 5, True))                # that one is far away: no gap for it now
            self.assertTrue(f.load_if_due(old, 21, True))
            old.ready |= {p.name for p in old.row}
            self.assertFalse(f.load_if_due(old, 5, True))
            self.assertTrue(f.load_if_due(old, 5, False))                # paused, and everything is there
            self.assertFalse(f.load_if_due(old, 5, False))
            self.assertEqual(loads(), 3)
            new = self.track(music(20, 30, 30))                          # another edit: the old music goes on ...
            self.assertFalse(f.load_if_due(new, 5, True))
            self.assertIs(f.track, old)
            new.ready.add([p for p in new.row if p.layers][0].name)      # ... until the pieces here are there
            self.assertTrue(f.load_if_due(new, 5, True))
            self.assertIs(f.track, new)

    def test_a_song_that_is_gone_holds_nothing_up(self):
        with mock.patch.object(mp.os.path, "isfile", return_value=True):
            t = self.track(music(30, 30), gone={"s1"})
            f, loads = self.following(t)
            t.ready.add([p for p in t.row if p.layers][1].name)
            self.assertTrue(f.load_if_due(t, 0, True))

    def test_a_folder_that_was_cleared(self):
        t = self.track(music(30))
        t.ready |= {p.name for p in t.row}
        f, loads = self.following(t)
        self.assertFalse(f.load_if_due(t, 0, True))
        self.assertEqual((loads(), t.looked, t.ready), (0, False, set()))


class Alone(unittest.TestCase):
    """The preview and a render want the same piece at the same time."""

    def test_a_piece_is_written_once(self):
        with tempfile.TemporaryDirectory() as d:
            row = [p for p in row_of(music(30)) if p.layers]
            runs, inside, most = [], [0], [0]

            def run(args):
                inside[0] += 1
                most[0] = max(most[0], inside[0])
                time.sleep(0.2)
                with open(args[-1], "wb") as f:
                    f.write(b"x")
                runs.append(args[-1])
                inside[0] -= 1
            made = []
            ts = [threading.Thread(target=lambda: made.append(mr.make(row, os.path.join(d, "v.mp4"), run))) for _ in range(3)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(10)
            self.assertEqual((len(runs), most[0], sorted(made)), (len(row), 1, [0, 0, len(row)]))

    def test_after_a_failure_the_other_one_makes_it(self):
        with tempfile.TemporaryDirectory() as d:
            row, first = [p for p in row_of(music(30)) if p.layers][:1], threading.Event()

            def bad(args):
                first.set()
                time.sleep(0.2)
                raise RenderError("no")

            def good(args):
                open(args[-1], "wb").close()
            said = []

            def one():
                try:
                    mr.make(row, os.path.join(d, "v.mp4"), bad)
                except RenderError:
                    said.append("failed")
            t = threading.Thread(target=one)
            t.start()
            first.wait(5)
            self.assertEqual(mr.make(row, os.path.join(d, "v.mp4"), good, folder=mr.folder_of(os.path.join(d, "v.mp4"))), 1)
            t.join(5)
            self.assertEqual((said, mr._busy), (["failed"], set()))


class Measuring(unittest.TestCase):
    def test_each_file_once_and_the_others_after_a_bad_one(self):
        calls, found, steps = [], [], []

        def measure(path, running):
            calls.append(path)
            if path == "bad":
                raise RenderError("no")
            return (None, None, 3.0) if path == "silent" else (-9.0, -1.0, 3.0)
        with mock.patch("editor.songs.mr.measure", measure):
            loud = Loudness(lambda fn: fn(), found.append, lambda: steps.append(1))
            files = [({"path": p, "source": None}, p) for p in ("bad", "silent", "good")]
            for _ in range(3):
                loud.want(files)
                end = time.time() + 5
                while loud.busy and time.time() < end:
                    time.sleep(0.01)
        self.assertEqual((calls, [f["path"] for f in found], len(steps)), (["bad", "silent", "good"], ["silent", "good"], 3))
        self.assertFalse(any(loud.waiting(p) for p in ("bad", "silent", "good")))


class Embed:
    """As much of editor/clip_embed.py as the music looks at."""

    def __init__(self, video, *options):
        self.pipe_name, self.loading = rf"\\.\pipe\vfast-test-music-{os.getpid()}-{time.monotonic_ns()}", False
        self.proc = subprocess.Popen([mpv_path(), "--no-config", "--vo=null", "--ao=null", "--osc=no", "--keep-open=yes", "--pause", "--hr-seek=yes",
                                      f"--script={mpv_clips_script_path()}", f"--input-ipc-server={self.pipe_name}", *options, video],
                                     creationflags=NOWIN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def is_running(self):
        return self.proc.poll() is None

    def ask(self, prop):
        return query_property(self.pipe_name, prop)

    def set(self, prop, value):
        send_command(self.pipe_name, ["set_property", prop, value])

    def state(self, segs, length, rev):
        send_command(self.pipe_name, ["script-message", "vfast-state", json.dumps({"rev": rev, "segs": segs, "length": length, "audio": "mute"})])


@unittest.skipUnless(os.path.exists(ffmpeg_path()) and os.path.exists(mpv_path()), "bundled ffmpeg / mpv missing")
class Real(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        cls.dir, cls.video = tmp.name, os.path.join(tmp.name, "v.mp4")
        cls.ff("-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=60", "-f", "lavfi", "-i", "sine=d=60", "-c:v", "libx264", "-preset", "ultrafast",
               "-g", "15", "-c:a", "aac", cls.video)
        for k, f in ((1, 300), (2, 900)):
            cls.ff("-f", "lavfi", "-i", f"sine=f={f}:d=30", os.path.join(tmp.name, f"song{k}.wav"))

    @staticmethod
    def ff(*args):
        subprocess.run([ffmpeg_path(), "-v", "error", "-y", *args], check=True, creationflags=NOWIN)

    def setUp(self):
        self.embed = Embed(self.video, "--volume=0")                        # and so is the music, on the real sound device
        self.addCleanup(lambda: (self.embed.proc.kill(), self.embed.proc.wait()))
        self.problems, self.quiet, self.held = [], False, False
        self.player = mp.MusicPlayer(self.embed, lambda fn: fn(), self.problems.append, lambda: self.quiet, lambda: self.held)
        self.addCleanup(self.player.close)
        self.player.trace = []
        self.until(lambda: self.embed.ask("time-pos") is not None)

    def until(self, what, seconds=10.0):
        end = time.time() + seconds
        while not what():
            self.assertLess(time.time(), end, "waited in vain")
            time.sleep(0.03)

    def seq(self, *clips):
        return Sequence([Clip(f"v{k}", "m1", *c) for k, c in enumerate(clips or [(0.0, 60.0)], 1)], Fraction(30),
                        {"m1": Media(self.video, 60.0, 320, 180, Fraction(30), "h264", True)})

    def give(self, m, seq=None, points=((0.0, 0.0),), **kw):
        self.now = seq or self.seq()
        self.player.update(self.video, mr.folder_of(self.video), mu.Playlist(m, self.now.length), self.now, list(points), 0.0, **kw)

    def volume(self):
        f = self.player.proc
        if f is None:
            return -99
        c = [a for a in f.args if a.startswith("--input-ipc-server=")][0].split("=", 1)[1]
        return query_property(c, "volume") or 0

    def near(self, seconds=0.12):
        t = self.player.trace
        return len(t) > 5 and all(r[3] and abs(r[2]) < seconds for r in t[-5:])

    def test_it_follows(self):
        self.give(music(30, 30, crossfade=2.0))
        self.until(lambda: self.player.trace)
        self.assertFalse(self.player.playing)
        self.embed.set("pause", False)
        self.until(self.near)
        send_command(self.embed.pipe_name, ["seek", 40, "absolute+exact"])
        time.sleep(0.2)
        self.until(lambda: self.near() and self.player.trace[-1][1] > 40)
        self.embed.set("pause", True)
        self.until(lambda: not self.player.playing)
        time.sleep(0.3)
        self.assertLess(abs(self.player.trace[-1][2]), 0.03)                 # waits at the right place
        self.quiet = True                                                       # a take is being recorded
        self.embed.set("pause", False)
        time.sleep(0.5)
        self.assertFalse(self.player.playing)
        self.quiet = False
        self.until(self.near)
        self.give(music())                                                      # the last song was deleted
        self.until(lambda: self.player.proc is None)
        self.give(music(30))
        self.until(self.near)
        self.assertEqual(self.problems, [])

    def test_final_time_in_a_fast_part(self):
        seq = self.seq((0.0, 3.0), (3.0, 27.0, 8.0), (27.0, 60.0))
        self.embed.state([[0, 3, 1, 0], [3, 27, 8, 3], [27, 60, 1, 6]], seq.length, 1)
        self.give(music(30), seq)
        self.until(lambda: self.player.trace)
        self.player.trace.clear()
        self.embed.set("pause", False)
        self.until(lambda: self.player.trace and self.player.trace[-1][1] > 9, 20)
        rows = [r for r in self.player.trace if r[3]]
        self.assertTrue(any(3.5 < r[1] < 5.5 for r in rows))
        self.assertLess(max(abs(r[2]) for r in rows), 0.5)                       # the picture stops for about 0.3 s when it speeds up
        self.assertLess(max(abs(r[2]) for r in rows if r[1] > 8), 0.15)          # soon behind the fast part they are together again

    def test_the_other_choice_at_the_end_of_a_fast_part(self):
        """WAITS_WITH_PICTURE False: the music goes on while the picture stands still for a moment, but stops at a pause."""
        seq = self.seq((0.0, 1.0), (1.0, 17.0, 8.0), (17.0, 60.0))
        self.embed.state([[0, 1, 1, 0], [1, 17, 8, 1], [17, 60, 1, 3]], seq.length, 1)
        with mock.patch.object(mp, "WAITS_WITH_PICTURE", False):
            self.give(music(30), seq)
            self.until(lambda: self.player.trace)
            self.embed.set("pause", False)
            self.until(lambda: self.player.playing)
            stopped = []
            self.until(lambda: stopped.append(self.player.playing) or self.player.trace[-1][1] > 5, 20)
            self.assertTrue(all(stopped))
            self.assertLess(abs(self.player.trace[-1][2]), 1.0)
            self.embed.set("pause", True)
            self.until(lambda: not self.player.playing, 2)

    def test_loudness(self):
        """Ducking, the user's own volume and mute, and what the clips and a cue do to the picture's player."""
        p = mock.patch.object(mp, "OPTIONS", (*mp.OPTIONS, "--ao=null"))         # nothing is heard, though it is not at 0 here
        p.start()
        self.addCleanup(p.stop)
        self.embed.set("volume", 100)
        self.give(music(30, 30), points=[(0.0, 0.0), (10.0, 0.0), (10.1, -12.0), (20.0, -12.0), (20.1, 6.0)])
        self.until(lambda: abs(self.volume() - 100) < 0.5)
        for t, db in ((15, -12), (30, 6)):
            send_command(self.embed.pipe_name, ["seek", t, "absolute+exact"])
            self.until(lambda: abs(self.volume() - 100 * 10 ** (db / 60)) < 0.5)
        self.embed.set("volume", 50)
        self.until(lambda: abs(self.volume() - 50 * 10 ** 0.1) < 0.5)
        self.held = True                                                        # a cue plays: the 0 is not the user's
        time.sleep(0.3)
        self.embed.set("volume", 0)
        time.sleep(0.4)
        self.assertGreater(self.volume(), 50)
        self.embed.set("volume", 50)
        self.held = False
        self.embed.set("mute", True)
        self.until(lambda: self.volume() == 0)
        self.embed.set("mute", False)
        self.until(lambda: self.volume() > 50)
        self.embed.state([[0, 60, 1, 0, True]], 60, 1)                          # a muted clip
        self.until(lambda: self.embed.ask("mute"))
        time.sleep(0.4)
        self.assertGreater(self.volume(), 50)

    def test_volume_of_a_clip(self):
        self.embed.set("volume", 80)
        self.embed.state([[0, 20, 1, 0, False, -6], [20, 40, 1, 20], [40, 60, 1, 40, False, 4.5]], 60, 1)
        for t, db in ((5, -6), (30, 0), (50, 4.5)):
            send_command(self.embed.pipe_name, ["seek", t, "absolute+exact"])
            self.until(lambda: self.embed.ask("volume-gain") == db)
            self.assertEqual((self.embed.ask("volume"), self.embed.ask("mute")), (80, False))

    def test_a_song_that_cannot_be_made(self):
        with open(os.path.join(self.dir, "song3.wav"), "wb") as f:
            f.write(b"not a song")
        self.give(music(5, 5, 5))
        self.until(lambda: self.problems)
        self.embed.set("pause", False)
        self.until(self.near)
        self.assertEqual(len(self.problems), 1)
        self.assertIn("cannot be made", self.problems[0])

    def test_the_music_player_ends_by_itself(self):
        self.give(music(30))
        self.embed.set("pause", False)
        self.until(self.near)
        first = self.player.proc
        first.kill()
        self.until(lambda: self.player.proc not in (None, first))
        self.player.trace.clear()
        self.until(self.near)

    def test_closing_ends_everything(self):
        self.give(music(30))
        self.until(lambda: self.player.proc is not None)
        proc = self.player.proc
        self.player.close()
        self.assertIsNotNone(proc.poll())
        self.assertFalse(any(t.is_alive() for t in self.player._threads))
        self.assertFalse([n for n in os.listdir(mr.folder_of(self.video)) if n.endswith(".part")])

    def test_connection(self):
        c = Connection(self.embed.pipe_name)
        self.addCleanup(c.close)
        self.assertEqual((c.get("pause"), c.get("no-such-thing")), (True, None))
        c.set("volume", 40)
        self.assertEqual(c.get("volume"), 40)
        self.embed.proc.kill()
        self.embed.proc.wait()
        with self.assertRaises(OSError):
            for _ in range(3):
                c.get("pause")


if __name__ == "__main__":
    unittest.main()
