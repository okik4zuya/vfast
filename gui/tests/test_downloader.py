"""vfast Downloader without the network: links, errors, progress, stopping with all children, the queue, updating.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_downloader"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import dl_engine as en, dl_queue as dq, dl_store, dl_tools as tools  # noqa: E402

T = "@vfast@"


def until(check, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return str(pid) in out


class Texts(unittest.TestCase):
    def test_links(self):
        self.assertEqual(en.links_in("see https://a.b/x?v=1&t=2, (https://c.d/y)\nhttps://a.b/x?v=1&t=2 ftp://no --exec"),
                         ["https://a.b/x?v=1&t=2", "https://c.d/y"])

    def test_reasons(self):
        for text, key, update in [
                ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "private", False),
                ("ERROR: [youtube] x: Sign in to confirm you're not a bot. Use --cookies", "login", False),
                ("ERROR: [youtube] x: Sign in to confirm your age", "age", False),
                ("ERROR: [youtube] x: The page needs to be reloaded.", "outdated", True),
                ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "outdated", True),
                ("ERROR: [youtube] x: Video unavailable", "gone", False),
                ("ERROR: [youtube] x: This video is unavailable", "gone", False),
                ("ERROR: [generic] Unable to download webpage: [Errno 11001] getaddrinfo failed", "network", False),
                ("ERROR: something new", "unknown", True)]:
            failure = en.explain("WARNING: HTTP Error 429 earlier\n" + text)
            self.assertEqual((failure.key, failure.update_may_help), (key, update), text)
            self.assertEqual(failure.detail, text)

    def test_quality(self):
        self.assertIn("lang,vcodec:h264,res:720,fps,acodec:aac", en.format_args("720"))
        self.assertIn("-x", en.format_args("audio"))
        with self.assertRaises(ValueError):
            en.format_args("4K")
        self.assertIn("lang,res:1440,fps,hdr:SDR,acodec:aac", en.format_args("1440"))
        self.assertTrue(en.format_args("1080", "299+140")[1].startswith("299+140/bv+ba"))

    def test_tiers(self):
        for size, tier in {(1920, 1080): 1080, (1080, 1920): 1080, (1920, 804): 1080, (2560, 1072): 1440, (1440, 1080): 1080,
                           (1080, 1080): 1080, (2160, 1080): 1080, (640, 480): 480, (854, 480): 480, (320, 240): 240, (None, 720): 720,
                           (3840, 1600): 2160, (100, 60): 60, (None, None): 0}.items():
            self.assertEqual(en.tier_of(*size), tier, size)

    @staticmethod
    def f(id, w=None, h=None, v="none", a="none", size=None, **more):
        return {"format_id": id, "width": w, "height": h, "vcodec": v, "acodec": a, "filesize": size, **more}

    def test_what_a_video_offers(self):
        f = self.f
        info = en.to_info({"id": "a", "extractor_key": "Youtube", "duration": 100, "formats": [
            f("sb0", 48, 27), f("18", 640, 360, "avc1", "mp4a", 9), f("139", a="mp4a.40.5", size=5, abr=48), f("140", a="mp4a.40.2", size=10, abr=129),
            f("251", a="opus", size=12, abr=140), f("258", a="mp4a.40.2", size=50, abr=386, audio_channels=6),
            f("140-dub", a="mp4a.40.2", size=10, abr=129, language_preference=-10),
            f("134", 640, 360, "avc1", size=30), f("135", 854, 480, "avc1", size=40), f("136", 1280, 720, "avc1", size=70, fps=30),
            f("298", 1280, 720, "avc1", size=90, fps=60), f("247", 1280, 720, "vp9", size=60, fps=60),
            f("248", 1920, 1080, "vp9", size=100), f("400", 2560, 1440, "av01", tbr=8), f("401", 3840, 2160, "av01", size=500),
            f("313", 3840, 2160, "vp9", size=900), f("701", 3840, 2160, "av01", size=950, dynamic_range="HDR10"),
            f("999", 7680, 4320, "av01", size=1, has_drm=True)]})
        self.assertEqual([(c.tier, c.ids, c.size, c.easy) for c in info.offered()],
                         [(2160, "401+140", 510, False), (1440, "400+140", 100010, False), (1080, "248+140", 110, False),
                          (720, "298+140", 100, True), (480, "135+140", 50, True), (0, "140", 10, False)])
        self.assertEqual([info.choose(q).ids for q in ("best", "1080", "720", "audio")], ["401+140", "248+140", "298+140", "140"])
        self.assertEqual(info.key, "Youtube a")

    def test_a_poor_video_and_an_unknown_one(self):
        low = en.to_info({"formats": [self.f("134", 640, 360, "avc1", size=3), self.f("133", 426, 240, "avc1", size=2), self.f("140", a="mp4a")]})
        self.assertEqual([(c.tier, c.size) for c in low.offered()], [(360, None), (0, None)])
        self.assertEqual(low.choose("1080").tier, 360)
        high = en.to_info({"formats": [self.f("a", 1920, 1080, "avc1", "mp4a", 7)]})
        self.assertEqual((high.choose("720").ids, high.choose("720").size, high.choose("audio")), ("a", 7, None))
        self.assertIsNone(en.to_info({"formats": [{"format_id": "0", "url": "x"}]}).choose("1080"))

    def test_info(self):
        one = en.to_info({"id": "a", "title": "T", "uploader": "U", "duration": 5, "live_status": "not_live",
                          "thumbnails": [{"url": "s"}, {"url": "l"}]}, "u")
        self.assertEqual((one.url, one.channel, one.thumbnail, one.live, one.is_playlist), ("u", "U", "l", "", False))
        many = en.to_info({"_type": "playlist", "title": "P", "entries": [
            {"id": "a", "url": "https://y/a"}, None, {"id": "b", "url": "https://y/b", "live_status": "is_upcoming"}]})
        self.assertEqual([(e.id, e.url, e.live) for e in many.entries], [("a", "https://y/a", ""), ("b", "https://y/b", "is_upcoming")])


class ProgressLines(unittest.TestCase):
    def test_picture_and_sound_are_one_bar(self):
        seen = []
        reader = en.ProgressReader(seen.append)
        reader.line(T + 'i {"filesize_approx": 1000, "height": 1080}')
        for part, done, total in (("v", 400, 800), ("v", 800, 800), ("a", 100, 200), ("a", 200, 200)):
            reader.line(T + "p " + json.dumps({"filename": part, "downloaded_bytes": done, "total_bytes": total, "speed": 100}))
        reader.line("[Merger] some other line")
        reader.line(T + "p {broken")
        reader.line(T + 'f "started"')
        reader.line(T + "d " + json.dumps("D:\\ä 日本.mp4"))
        self.assertEqual([p.fraction for p in seen], [0.4, 0.8, 0.9, 1.0, 1.0])
        self.assertEqual(seen[0].eta, 6)
        self.assertEqual(seen[-1].stage, "finishing")
        self.assertEqual((reader.path, reader.format["height"]), ("D:\\ä 日本.mp4", 1080))

    def test_unknown_size(self):
        seen = []
        en.ProgressReader(seen.append).line(T + 'p {"filename": "v", "downloaded_bytes": 5}')
        self.assertIsNone(seen[0].fraction)


class Processes(unittest.TestCase):
    CHILD = "import subprocess,sys,time;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);print(p.pid,flush=True);time.sleep(60)"

    def test_stop_ends_the_children_too(self):
        run, pids = en.Run(), []
        out = []

        def work():
            try:
                run.lines([sys.executable, "-c", self.CHILD], lambda line: pids.append(int(line)))
            except en.Stopped:
                out.append("stopped")
        thread = threading.Thread(target=work)
        thread.start()
        self.assertTrue(until(lambda: pids))
        self.assertTrue(alive(pids[0]))
        run.stop()
        thread.join(10)
        self.assertEqual(out, ["stopped"])
        self.assertTrue(until(lambda: not alive(pids[0]), 5))

    def test_stop_before_the_start(self):
        run = en.Run()
        run.stop()
        with self.assertRaises(en.Stopped):
            run.lines([sys.executable, "-c", "print(1)"], print)

    def test_output_code_and_much_stderr(self):
        got = []
        code, err = en.Run().lines([sys.executable, "-c",
                                    "import sys;sys.stderr.write('e'*300000);print('hi');sys.exit(3)"], got.append)
        self.assertEqual((code, got, len(err)), (3, ["hi"], 300000))


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.gate, self.now, self.most, self.calls, self.reads = threading.Event(), 0, 0, [], []
        self.lock = threading.Lock()
        for name, fake in (("read_info", self.read), ("download", self.download)):
            patch = mock.patch.object(en, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        self.kept = tempfile.TemporaryDirectory()
        self.addCleanup(self.kept.cleanup)
        self.open()

    def open(self):
        self.q = dq.Queue(self.dir.name, pause=0, store=dl_store.Store(self.kept.name))
        self.addCleanup(self.q.close)

    def read(self, url, playlist=False, run=None):
        self.reads.append(url)
        if "bad" in url:
            raise en.EngineError(en.Failure("private", "Private video."))
        if playlist or "list" in url and "v=" not in url:
            return en.Info(url, "L", "List", is_playlist=True, entries=[
                en.Info(f"https://y/{i}", str(i), f"t{i}", live="is_live" if i == 3 else "") for i in range(4)])
        return en.Info(url, "i", "Title", live="is_live" if "live" in url else "", raw="{}", key="Y " + url[-1],
                       choices=[en.Choice(1080, "299+140", 1000, True), en.Choice(720, "298+140", 600, True), en.Choice(0, "140", 100)])

    def download(self, url, folder, quality, report, run, info_file=None, ids="", suffix=""):
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
            self.calls.append((url, quality, bool(info_file), ids))
        try:
            part = os.path.join(folder, url[-1] + ".mp4.part")
            open(part, "w").close()
            report(en.Progress("downloading", 0.5, part=part))
            while not self.gate.wait(0.01):
                if run.stopped:
                    raise en.Stopped
            if "boom" in url:
                raise RuntimeError("bug")
            path = os.path.join(folder, url[-1] + suffix + ".mp4")
            os.replace(part, path)
            return en.Result(path, {})
        finally:
            with self.lock:
                self.now -= 1

    def states(self):
        return [row.state for row in self.q.rows]

    def wait(self, *states):
        self.assertTrue(until(lambda: self.states() == list(states)), self.states())

    def test_nothing_downloads_before_start_and_failures_stay_alone(self):
        self.q.add("https://y/a https://y/bad https://y/live https://y/boom https://y/a")
        self.wait("waiting", "failed", "skipped", "waiting")
        self.assertEqual(self.calls, [])
        self.gate.set()
        self.q.start()
        self.wait("done", "failed", "skipped", "failed")
        self.assertEqual(self.q.rows[1].failure.reason, "Private video.")
        self.assertEqual(self.q.counts(), (1, 3))
        self.q.add("https://y/later")
        self.wait("done", "failed", "skipped", "failed", "waiting")

    def test_two_at_a_time_and_quality_per_row(self):
        rows = self.q.add(" ".join(f"https://y/{i}" for i in range(5)))
        rows[1].quality = "best"
        self.q.start()                                      # while they are still being read
        self.assertTrue(until(lambda: self.states().count("downloading") == 2))
        time.sleep(0.05)
        self.assertEqual(self.now, 2)
        self.gate.set()
        self.wait(*["done"] * 5)
        self.assertEqual(self.most, 2)
        self.assertEqual({(u[-1], q, i, f) for u, q, i, f in self.calls},
                         {(n, "best" if n == "1" else "1080", True, "299+140") for n in "01234"})

    def test_a_new_link_is_read_while_two_downloads_run(self):
        self.q.add("https://y/1 https://y/2 https://y/3")
        self.q.start()
        self.assertTrue(until(lambda: self.now == 2))
        self.q.add("https://y/4")
        self.assertTrue(until(lambda: self.states()[2:] == ["waiting", "waiting"]))
        self.assertEqual(self.most, 2)

    def test_stop_all_then_go_on(self):
        self.q.add("https://y/1 https://y/2 https://y/3")
        self.wait(*["waiting"] * 3)
        self.q.start()
        self.assertTrue(until(lambda: self.now == 2))
        self.q.stop()
        self.assertTrue(until(lambda: self.now == 0))
        self.wait("stopped", "stopped", "waiting")
        time.sleep(0.05)
        self.assertEqual(len(self.calls), 2)
        self.gate.set()
        self.q.start()
        self.wait(*["done"] * 3)

    def test_stop_and_remove_one(self):
        a, b = self.q.add("https://y/1 https://y/2")
        self.q.start()
        self.assertTrue(until(lambda: self.now == 2))
        self.q.stop(a)
        self.wait("stopped", "downloading")
        self.q.remove(b)
        self.assertTrue(until(lambda: self.now == 0))
        self.assertEqual(self.q.rows, [a])
        self.assertTrue(until(lambda: os.listdir(self.dir.name) == ["1.mp4.part"]))   # kept, to go on from
        self.q.remove(a)
        self.assertEqual(os.listdir(self.dir.name), [])

    def test_playlist_is_chosen_from(self):
        row, = self.q.add("https://y/list")
        self.wait("choose")
        self.q.choose(row, ["1", "3"])
        self.assertEqual([(r.url, r.state) for r in self.q.rows], [("https://y/1", "waiting"), ("https://y/3", "skipped")])
        self.gate.set()
        self.q.start()
        self.wait("done", "skipped")
        self.assertEqual(self.calls, [("https://y/1", "1080", True, "299+140")])     # read just before its download
        self.assertEqual(self.reads, ["https://y/list", "https://y/1"])

    def test_a_video_of_a_playlist_or_the_whole(self):
        row, mix = self.q.add("https://y/watch?v=abc&list=PL1 https://y/watch?v=abc&list=RDabc")
        self.wait("waiting", "waiting")
        self.assertEqual((row.in_a_list, mix.in_a_list), (True, False))
        self.q.read_list(row)
        self.wait("choose", "waiting")
        self.assertFalse(row.in_a_list)

    def test_sizes_to_come(self):
        self.q.add("https://y/1 https://y/2 https://y/bad")
        self.wait("waiting", "waiting", "failed")
        self.q.rows[0].quality = "720"
        self.assertEqual(self.q.to_fetch(), (1600, 0))
        self.q.quality = "audio"
        self.assertEqual(self.q.to_fetch(), (700, 0))
        self.q.rows[1].info.choices = []
        self.assertEqual(self.q.to_fetch(), (600, 1))

    def test_fetched_before(self):
        self.gate.set()
        self.q.add("https://y/1")
        self.q.start()
        self.wait("done")
        self.q.remove(self.q.rows[0])
        row, = self.q.add("https://y/1")
        self.q.start()
        self.wait("seen")
        self.assertEqual((len(self.calls), self.q.counts()), (1, (0, 0)))
        self.q.again(row)
        self.wait("done")
        self.assertEqual(sorted(os.listdir(self.dir.name)), ["1 (2).mp4", "1.mp4"])          # the older file is kept

    def test_the_queue_comes_back_after_a_restart(self):
        self.q.add("https://y/1 https://y/2 https://y/3 https://y/list https://y/bad")
        self.wait("waiting", "waiting", "waiting", "choose", "failed")
        self.q.rows[1].quality = "720"
        self.q.retry(self.q.rows[1])
        self.assertTrue(until(lambda: self.now == 1 and self.q.rows[1].progress.fraction))
        self.gate.set()
        self.q.retry(self.q.rows[0])
        self.wait("done", "done", "waiting", "choose", "failed")
        self.gate.clear()
        self.q.retry(self.q.rows[2])
        self.assertTrue(until(lambda: self.now == 1 and self.q.rows[2].progress.fraction))
        self.q.close()
        self.calls.clear()
        self.open()
        self.assertEqual([r.url[-1] for r in self.q.rows], ["3", "t", "d"])
        self.wait("stopped", "choose", "failed")
        self.assertEqual((self.q.rows[0].title, self.q.rows[0].progress.fraction, self.q.rows[0].choice("720").size), ("Title", 0.5, 600))
        self.assertEqual(self.q.rows[2].failure.reason, "Private video.")
        time.sleep(0.05)
        self.assertEqual(self.calls, [])                    # nothing starts by itself
        self.gate.set()
        self.q.start()
        self.wait("done", "choose", "failed")

    def test_a_second_window_leaves_the_queue_alone(self):
        self.q.add("https://y/1")
        self.wait("waiting")
        other = dl_store.Store(self.kept.name)
        self.assertEqual(other.load_queue(), [])
        other.save_queue([])
        other.close()
        self.q.close()
        again = dl_store.Store(self.kept.name)
        self.assertEqual(len(again.load_queue()), 1)
        again.close()

    def test_a_damaged_file_is_no_trouble(self):
        self.q.close()
        for text in ('{"a": 1}', "[1, {}, {\"url\": \"https://y/7\"}]", "nonsense"):
            for name in ("downloader-queue.json", "downloader-history.json"):
                with open(os.path.join(self.kept.name, name), "w") as f:
                    f.write(text)
            self.open()
            self.wait(*["waiting"] * text.count("url"))
            self.q.close()

    def test_pause_between_downloads(self):
        self.q._pause = 0.4
        self.gate.set()
        self.q.add("https://y/1 https://y/2")
        self.wait("waiting", "waiting")
        began = time.monotonic()
        self.q.start()
        self.wait("done", "done")
        self.assertGreater(time.monotonic() - began, 0.35)


class Tools(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tools, self.bin = os.path.join(self.dir.name, "tools"), os.path.join(self.dir.name, "bin")
        for patch in (mock.patch.dict(os.environ, VFAST_TOOLS=self.tools),
                      mock.patch.object(tools, "get_bin_dir", lambda: self.bin)):
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, *parts):
        path = os.path.join(self.dir.name, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        return path

    def test_the_newest_is_used(self):
        self.assertIsNone(tools.ytdlp_path())
        packed = self.put("bin", "yt-dlp", "yt-dlp.exe")
        self.assertEqual(tools.ytdlp_path(), packed)
        old = self.put("tools", "yt-dlp-2026.9.9.1", "yt-dlp.exe")
        new = self.put("tools", "yt-dlp-2026.12.28.232931", "yt-dlp.exe")
        self.put("tools", "new-half", "yt-dlp.exe")
        with mock.patch.object(tools, "version_of", return_value="2026.12.12"):
            self.assertEqual(tools.ytdlp_path(), new)
        with mock.patch.object(tools, "version_of", return_value="2027.01.01"):
            self.assertEqual(tools.ytdlp_path(), packed)
        tools.remove_old()
        self.assertEqual((os.path.exists(old), os.path.exists(new)), (False, True))

    def update(self, wrong_sum=False, starts="2026.12.28.1"):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr("yt-dlp.exe", "x")
        data = packed.getvalue()
        digest = "0" * 64 if wrong_sum else hashlib.sha256(data).hexdigest()

        def answer(url, timeout=30):
            body = io.BytesIO(f"{digest}  {tools.ASSET}\n".encode() if url.endswith("SUMS") else data)
            body.headers = {"Content-Length": str(len(data))}
            return body
        with mock.patch.object(tools, "_open", answer), mock.patch.object(tools, "version_of", return_value=starts):
            return tools.install("2026.12.28.1")

    def test_install(self):
        exe = self.update()
        self.assertEqual(os.path.relpath(exe, self.tools), os.path.join("yt-dlp-2026.12.28.1", "yt-dlp.exe"))
        self.assertEqual(os.listdir(self.tools), ["yt-dlp-2026.12.28.1"])

    def test_a_bad_update_changes_nothing(self):
        for bad in ({"wrong_sum": True}, {"starts": ""}):
            with self.assertRaises(tools.UpdateError):
                self.update(**bad)
            self.assertEqual(os.listdir(self.tools), [])


if __name__ == "__main__":
    unittest.main()
