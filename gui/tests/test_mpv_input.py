"""Embedded-player mouse input against the REAL bundled mpv (--vo=null, no window): the click binding
from MpvEmbed's MOUSE_ARGS is installed, a click toggles pause, and listen_client_messages delivers the
`vfast-click` script-message the widget uses to take keyboard focus. The Win32 part (mpv creates its
--wid window disabled; MpvEmbed enables it) needs a real desktop and was checked by hand with real clicks.
Run from gui/:  ..\\venv\\Scripts\\python -m unittest tests.test_mpv_input"""
import os
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.mpv_ipc import listen_client_messages, query_property, send_command  # noqa: E402
from core.paths import mpv_path  # noqa: E402
from widgets.mpv_embed import CLICK_MESSAGE, MOUSE_ARGS  # noqa: E402

NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class MpvInputTest(unittest.TestCase):
    def setUp(self):
        self.pipe = rf"\\.\pipe\vfast-test-input-{os.getpid()}-{int(time.time() * 1000)}"
        self.proc = subprocess.Popen(
            [mpv_path(), "--idle=yes", "--vo=null", "--ao=null", "--no-config",
             f"--input-ipc-server={self.pipe}", *MOUSE_ARGS],
            creationflags=NOWIN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 10
        while query_property(self.pipe, "idle-active") is None:
            self.assertLess(time.monotonic(), deadline, "mpv IPC never came up")
            time.sleep(0.1)

    def tearDown(self):
        send_command(self.pipe, ["quit"])
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def test_click_bindings_installed(self):
        cmds = {}
        for b in query_property(self.pipe, "input-bindings") or []:
            cmds.setdefault(b["key"], []).append(b["cmd"])
        self.assertTrue(any("cycle pause" in c and CLICK_MESSAGE in c for c in cmds.get("MBTN_LEFT", [])),
                        cmds.get("MBTN_LEFT"))
        self.assertIn("ignore", cmds.get("MBTN_LEFT_DBL", []))
        self.assertIs(query_property(self.pipe, "window-dragging"), False)

    def test_click_toggles_pause_and_reaches_listener(self):
        got = []
        t = threading.Thread(target=listen_client_messages, args=(self.pipe, got.append), daemon=True)
        t.start()
        time.sleep(0.5)                       # let the listener connect before the "click"
        before = query_property(self.pipe, "pause")
        send_command(self.pipe, ["keypress", "MBTN_LEFT"])
        deadline = time.monotonic() + 3
        while not got and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIn([CLICK_MESSAGE], got)
        self.assertEqual(query_property(self.pipe, "pause"), not before)

    def test_listener_returns_when_mpv_exits(self):
        t = threading.Thread(target=listen_client_messages, args=(self.pipe, lambda a: None), daemon=True)
        t.start()
        time.sleep(0.5)
        send_command(self.pipe, ["quit"])
        t.join(5)
        self.assertFalse(t.is_alive())


if __name__ == "__main__":
    unittest.main()
