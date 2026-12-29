"""vfast Downloader's window with real Tk widgets; the site and yt-dlp are faked.
Run from gui/:  ..\\venv-gui\\Scripts\\python -m unittest tests.test_downloader_window"""
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import customtkinter as ctk  # noqa: E402

import core.play  # noqa: E402
import downloader as app  # noqa: E402
from core import dl_engine as en, dl_queue as dq, settings  # noqa: E402


class WindowBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.version, self.latest, self.installs = "2026.12.12", "2026.12.12", []
        self.gate, self.asked, self.pictures, self.broken = threading.Event(), [], [], []
        for patch in (mock.patch.dict(os.environ, VFAST_SETTINGS=os.path.join(self.dir, "settings.json")),
                      mock.patch.object(en, "read_info", self.read), mock.patch.object(en, "download", self.download),
                      mock.patch.object(app.Thumbs, "ask", lambda s, key, url: self.pictures.append(key)),
                      mock.patch.object(app.dl_tools, "ytdlp_path", lambda: "x"),
                      mock.patch.object(app.dl_tools, "deno_path", lambda: "x"),
                      mock.patch.object(app.dl_tools, "remove_old", lambda: None),
                      mock.patch.object(app.dl_tools, "version_of", lambda exe: self.version),
                      mock.patch.object(app.dl_tools, "latest_version", lambda: self.latest),
                      mock.patch.object(app.dl_tools, "install", self.install)):
            patch.start()
            self.addCleanup(patch.stop)
        settings.set("downloader_dir", self.dir)
        ctk.set_appearance_mode("dark")
        self.open()
        self.addCleanup(lambda: self.assertEqual(self.broken, []))
        self.addCleanup(lambda: self.win.close())

    def open(self):
        self.win = app.DownloaderWindow(lambda *a, **k: dq.Queue(*a, pause=0, **k))
        self.win.report_callback_exception = lambda *error: self.broken.append(error)
        self.pump()

    def install(self, version, progress):
        self.installs.append(version)
        progress(1, 2)
        self.version = version

    def read(self, url, playlist=False, run=None):
        if "bad" in url:
            raise en.EngineError(en.Failure("private", "Private video.", False, "ERROR: Private video"))
        if "outdated" in url and self.version == "2026.12.12":
            raise en.EngineError(en.Failure("outdated", "yt-dlp could not read the site; an update may help.", True))
        if playlist or "list" in url and "v=" not in url:
            return en.Info(url, "L", "My list", is_playlist=True,
                           entries=[en.Info(f"https://y/e{i}", f"e{i}", f"Part {i}", "Chan", 61, key=f"Y e{i}") for i in range(self.LIST)])
        return en.Info(url, "i", "A title that is long enough to be cut off somewhere " * 3, "Channel", 760, "https://t/x.jpg", raw="{}", key="Y " + url[-1], choices=[
            en.Choice(c[0], c[1], c[2] * 2**20 if c[2] else None, c[3]) for c in self.HAS])

    LIST = 14
    HAS = [(2160, "401+140", 679, False), (1080, "299+140", 279, True), (720, "298+140", 162, True), (0, "140", 10, False)]

    def download(self, url, folder, quality, report, run, info_file=None, ids="", suffix=""):
        self.asked.append((url, quality))
        report(en.Progress("downloading", 0.68, 4.2 * 2**20, 21, 182 * 2**20))
        while not self.gate.wait(0.01):
            if run.stopped:
                raise en.Stopped
        path = os.path.join(folder, url[-1] + suffix + ".mp4")
        with open(path, "wb") as f:
            f.write(b"0" * 2**20)
        return en.Result(path, {"width": 1080, "height": 1920})

    def pump(self, seconds=0.15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.win.update()
            time.sleep(0.005)

    def until(self, check, seconds=8):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not check():
            self.pump(0.03)
        self.assertTrue(check(), self.texts())
        self.pump()

    def buttons(self, root=None):
        found = []
        for child in (root or self.win).winfo_children():
            if isinstance(child, ctk.CTkButton) and child.winfo_ismapped():
                found.append(child)
            found += self.buttons(child)
        return found

    def press(self, text, root=None):
        button, = [b for b in self.buttons(root) if b.cget("text") == text]
        self.assertEqual(button.cget("state"), "normal", text)
        button.invoke()
        self.pump()

    def view(self, at):
        return self.win.views[self.win.queue.rows[at].id]

    def texts(self):
        return [self.win.views[r.id].line.cget("text") if r.id in self.win.views else None for r in self.win.queue.rows]


class Window(WindowBase):
    def test_one_video_from_paste_to_done(self):
        self.assertTrue(self.win.empty.winfo_ismapped())
        self.assertEqual(self.win.start_button.cget("state"), "disabled")
        self.win.clipboard_clear()
        self.win.clipboard_append("https://y/1")
        self.press("Paste")
        self.assertFalse(self.win.empty.winfo_ismapped())
        self.until(lambda: self.texts() == ["Channel  ·  12:40"])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.pictures, [1])
        title = self.view(0).title
        self.assertTrue(title.cget("text").endswith("…"))
        self.assertLessEqual(app.th.text_width(title, title.cget("text"), bold=True), title.winfo_width())
        self.press("Download")
        self.until(lambda: self.texts() == ["68%  ·  of 182 MB  ·  4.2 MB/s  ·  0:21 left"])
        self.win.choose_quality("audio")                    # changes nothing for a video on its way
        self.until(lambda: self.win.count.cget("text") == "0 of 1 done  ·  about 58 MB to fetch")
        self.assertAlmostEqual(self.view(0).bar.get(), 0.68)
        self.assertTrue(self.view(0).bar.winfo_ismapped())
        self.gate.set()
        self.until(lambda: self.texts() == ["Done  ·  1080p  ·  1.0 MB"])
        self.assertFalse(self.view(0).bar.winfo_ismapped())
        self.assertEqual(self.win.count.cget("text"), "1 of 1 done")
        self.assertIn(os.path.join(self.dir, "1.mp4"), self.win.details.get("1.0", "end"))
        self.assertNotIn("Edit", [b.cget("text") for b in self.buttons(self.view(0))])

    def test_play(self):
        self.win.add("https://y/1")
        self.gate.set()
        self.press("Download")
        self.until(lambda: self.win.count.cget("text") == "1 of 1 done")
        video, mpv = os.path.join(self.dir, "1.mp4"), os.path.join(self.dir, "mpv.exe")
        with mock.patch.object(app, "mpv_path", lambda: mpv), mock.patch.object(core.play, "mpv_path", lambda: mpv), \
                mock.patch.object(core.play.subprocess, "Popen") as started, mock.patch.object(os, "startfile", create=True) as opened:
            self.press("Play", self.view(0))                # no mpv.exe: the player of Windows
            opened.assert_called_once_with(video)
            started.assert_not_called()
            open(mpv, "w").close()
            self.press("Play", self.view(0))
            opened.assert_called_once()
            started.assert_called_once()
            command = started.call_args.args[0]
            self.assertEqual(command[:2], [mpv, video])
            self.assertIn("--force-window=yes", command)    # a sound file has a window too
            started.side_effect = OSError(5, "Access is denied")
            self.press("Play", self.view(0))
            self.assertIn("could not be started", self.win.count.cget("text"))
            os.remove(video)
            self.press("Play", self.view(0))
            self.assertEqual(self.win.count.cget("text"), "The file is not there any more.")
            self.assertEqual((opened.call_count, started.call_count), (1, 2))

    def test_several_with_a_quality_of_their_own(self):
        self.win.add("https://y/1 https://y/bad https://y/2 https://y/3")
        self.until(lambda: self.texts()[1:] == ["Private video.", "Channel  ·  12:40", "Channel  ·  12:40"])
        self.win.set_quality(self.win.queue.rows[2], "best")
        self.win.choose_quality("720")
        self.pump()
        self.press("Download")
        self.until(lambda: self.texts()[3] == "Channel  ·  12:40  ·  Next in line")
        self.gate.set()
        self.until(lambda: self.win.count.cget("text") == "3 of 4 done")
        self.assertEqual(sorted(self.asked), [("https://y/1", "720"), ("https://y/2", "best"), ("https://y/3", "720")])
        self.press("Retry", self.view(1))
        self.until(lambda: self.texts()[1] == "Private video.")

    def test_stop_and_go_on(self):
        self.win.add("https://y/1 https://y/2")
        self.until(lambda: self.texts() == ["Channel  ·  12:40"] * 2)
        self.press("Download")
        self.until(lambda: len(self.asked) == 2)
        self.press("Stop", self.view(0))
        self.until(lambda: self.texts()[0] == "Stopped  ·  68% fetched")
        self.press("Stop all")
        self.until(lambda: self.texts()[1] == "Stopped  ·  68% fetched")
        self.assertEqual(self.win.stop_button.cget("state"), "disabled")
        self.gate.set()
        self.press("Continue", self.view(0))
        self.until(lambda: self.win.count.cget("text") == "1 of 2 done  ·  about 89 MB to fetch")
        self.press("✕", self.view(1))
        self.until(lambda: self.win.count.cget("text") == "1 of 1 done")

    def test_playlist_takes_the_place_of_its_row(self):
        self.win.add("https://y/list")
        self.until(lambda: self.texts() == ["Playlist  ·  14 videos"])
        self.press("Add all 14")
        self.until(lambda: self.texts() == ["Chan  ·  1:01"] * 14)
        self.assertEqual([self.win.views[r.id].grid_info()["row"] for r in self.win.queue.rows], list(range(14)))

    def test_a_long_playlist_is_shown_in_pages(self):
        self.LIST = 45
        self.win.add("https://y/list")
        self.until(lambda: self.texts() == ["Playlist  ·  45 videos"])
        self.press("Add all 45")
        self.until(lambda: len(self.win.views) == 20)
        self.assertEqual(self.win.page_text.cget("text"), "1-20 of 45")
        self.press("›")
        self.press("›")
        self.until(lambda: list(self.win.views) == [r.id for r in self.win.queue.rows[40:]])
        self.assertEqual((self.win.page_text.cget("text"), self.win.on.cget("state")), ("41-45 of 45", "disabled"))
        for row in self.win.queue.rows[20:]:
            self.win.queue.remove(row)
        self.win._sync()
        self.until(lambda: len(self.win.views) == 20)
        self.assertFalse(self.win.pager.winfo_ismapped())

    def test_the_page_follows_the_downloads(self):
        self.LIST = 21
        self.win.add("https://y/list")
        self.until(lambda: self.texts() == ["Playlist  ·  21 videos"])
        self.press("Add all 21")
        self.gate.set()
        self.press("Download")
        self.until(lambda: self.win.count.cget("text") == "21 of 21 done", 20)
        self.assertEqual(self.win.page, 1)

    def test_quality_and_size_of_each_video(self):
        self.win.add("https://y/1 https://y/2")
        self.until(lambda: self.texts() == ["Channel  ·  12:40"] * 2)
        self.assertEqual(self.win.count.cget("text"), "0 of 2 done  ·  about 558 MB to fetch")
        menu = self.view(0).quality_menu()
        self.assertEqual([(menu.entrycget(i, "label").strip(), menu.entrycget(i, "accelerator")) for i in range(menu.index("end") + 1)],
                         [("2160p (4K)", "~679 MB"), ("✓  1080p  ·  easy to edit", "~279 MB"), ("720p  ·  easy to edit", "~162 MB"),
                          ("Audio only", "~10 MB")])
        menu.invoke(0)
        self.pump()
        self.assertEqual([[b.cget("text") for b in self.buttons(self.view(n).side)] for n in (0, 1)], [["2160p  679 MB  ▾"], ["1080p  279 MB  ▾"]])
        self.assertEqual(self.win.count.cget("text"), "0 of 2 done  ·  about 958 MB to fetch")
        self.win.choose_quality("audio")
        self.pump()
        self.assertEqual([[b.cget("text") for b in self.buttons(self.view(n).side)] for n in (0, 1)], [["2160p  679 MB  ▾"], ["Audio  10 MB  ▾"]])

    def test_a_video_that_has_only_a_low_quality(self):
        self.HAS = [(240, "18", 1, True)]
        self.win.add("https://y/1")
        self.until(lambda: self.texts() == ["Channel  ·  12:40"])
        self.assertEqual([b.cget("text") for b in self.buttons(self.view(0).side)], ["240p  1.0 MB  ▾"])

    def test_choosing_from_a_playlist(self):
        self.win.queue.store.fetched("Y e2", "x")
        self.win.add("https://y/watch?v=1&list=PL")
        self.until(lambda: self.texts() == ["Channel  ·  12:40"])
        self.press("Whole playlist", self.view(0))
        self.until(lambda: self.texts() == ["Playlist  ·  14 videos"])
        self.press("Choose…", self.view(0))
        picker, = [w for w in self.win.winfo_children() if isinstance(w, app.Picker)]
        self.until(lambda: picker.count.cget("text") == "13 of 14 chosen")       # the downloaded one is not ticked
        self.press("None", picker)
        self.assertEqual(picker.ok.cget("state"), "disabled")
        x, y, w, h = picker.table.bbox("4")
        picker.table.event_generate("<Button-1>", x=x + 60, y=y + h // 2)
        picker._flip("2")
        self.pump()
        self.press("Add 2", picker)
        self.until(lambda: len(self.win.views) == 2)
        self.assertTrue(self.texts()[0].startswith("Already downloaded on "), self.texts())
        self.assertEqual(self.texts()[1], "Chan  ·  1:01")
        self.gate.set()
        self.press("Download again", self.view(0))
        self.until(lambda: self.win.count.cget("text") == "1 of 2 done")

    def test_the_queue_is_there_again(self):
        self.win.add("https://y/1 https://y/2")
        self.until(lambda: self.texts() == ["Channel  ·  12:40"] * 2)
        self.win.set_quality(self.win.queue.rows[1], "720")
        self.win.close()
        self.open()
        self.until(lambda: self.texts() == ["Channel  ·  12:40"] * 2)
        self.assertEqual([b.cget("text") for b in self.buttons(self.view(1).side)], ["720p  162 MB  ▾"])

    def test_a_newer_ytdlp(self):
        self.assertFalse(self.win.notice.winfo_ismapped())
        self.latest = "2026.12.22.1"
        self.win.check_update()                             # looked today already
        self.pump()
        self.assertFalse(self.win.notice.winfo_ismapped())
        self.press("About")
        self.press("Check for update")
        self.until(lambda: "2026.12.22.1" in self.win.notice_text.cget("text"))
        self.assertEqual(self.installs, [])                 # never by itself
        self.press("Update")
        self.until(lambda: "in use now" in self.win.notice_text.cget("text"))
        self.assertEqual(self.installs, ["2026.12.22.1"])

    def test_update_and_retry(self):
        self.latest = "2026.12.22.1"
        self.win.add("https://y/outdated")
        self.until(lambda: self.texts() == ["yt-dlp could not read the site; an update may help."])
        self.press("Update and retry", self.view(0))
        self.until(lambda: self.asked)
        self.gate.set()
        self.until(lambda: self.win.count.cget("text") == "1 of 1 done")

    def test_typed_links_and_wrong_ones(self):
        entry = self.win.entry
        entry.insert(0, "hello there")
        self.win.add_typed()
        self.assertIn("No link found", self.win.count.cget("text"))
        self.assertEqual(entry.get(), "hello there")
        entry.delete(0, "end")
        entry.insert(0, "youtu.be/abc")
        self.win.add_typed()
        self.assertEqual((self.win.queue.rows[0].url, entry.get()), ("https://youtu.be/abc", ""))
        self.win.add("https://youtu.be/abc")
        self.assertIn("already", self.win.count.cget("text"))

    def test_choices_are_remembered(self):
        self.win.choose_quality("best")
        self.win._kind_chosen("Audio")
        self.pump()
        self.assertFalse(self.win.quality.winfo_ismapped())
        self.win.close()
        self.open()
        self.assertEqual((self.win.queue.quality, self.win.kind.get(), self.win.queue.folder), ("audio", "Audio", self.dir))
        self.win._kind_chosen("Video")
        self.assertEqual(self.win.queue.quality, "1080")

    def test_closing_while_busy_asks(self):
        self.win.add("https://y/1")
        self.press("Download")
        self.until(lambda: self.asked)
        with mock.patch.object(app.messagebox, "askyesno", return_value=False) as ask:
            self.win.close()
        ask.assert_called_once()
        self.assertTrue(self.win.winfo_exists())
        self.gate.set()
        self.until(lambda: self.win.count.cget("text") == "1 of 1 done")


class Texts(unittest.TestCase):
    def test_a_sound_file_has_no_picture_size(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (("a.mp4", "Done  ·  240p  ·  2.0 MB"), ("a.m4a", "Done  ·  2.0 MB")):
                row = dq.Row(1, "https://y/1", state=dq.DONE, path=os.path.join(folder, name), format={"width": 320, "height": 240})
                with open(row.path, "wb") as f:
                    f.write(b"0" * 2**21)
                self.assertEqual(app.state_text(row), text)

    def test_the_editor_starts_mpv_as_before(self):
        with mock.patch.object(core.play.subprocess, "Popen") as started:
            core.play.play("a.mp4")
            core.play.play("a.mp4", "00:00:05")
        plain = [core.play.mpv_path(), "a.mp4", "--osd-fractions", "--osd-level=3"]
        self.assertEqual([c.args[0] for c in started.call_args_list], [plain, plain + ["--start=00:00:05"]])

    def test_version_and_icon_are_there(self):
        self.assertRegex(app.version(), r"^\d+\.\d+\.\d+$")
        self.assertTrue(os.path.isfile(app.icon_path()))

    def test_numbers(self):
        self.assertEqual([app.size_text(n) for n in (None, 1.5 * 2**20, 182 * 2**20, 1.5 * 2**30)], ["", "1.5 MB", "182 MB", "1.5 GB"])
        self.assertEqual([app.time_text(n) for n in (None, 0, 61.7, 3723)], ["", "0:00", "1:01", "1:02:03"])

    def test_pictures_are_cut_to_the_frame(self):
        for size in ((1280, 720), (480, 360), (720, 1280)):
            self.assertEqual(app.fill(app.Image.new("RGB", size)).size, (192, 108))


if __name__ == "__main__":
    unittest.main()
