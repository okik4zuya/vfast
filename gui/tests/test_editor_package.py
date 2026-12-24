"""vfast Editor as a program in a folder (editor.spec, gui/editor-zip): where bin/ is found, what is said when it is missing,
and what the scripts beside the exe would write to the registry (nothing is written: reg.exe is replaced)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import paths  # noqa: E402
from editor import trouble  # noqa: E402
from editor.window import VIDEOS  # noqa: E402

ZIP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editor-zip")


def double_click(path, **env):
    """As Explorer starts a .bat: the whole path in quotes. "quiet" only leaves out the pause at the end."""
    return subprocess.run(f'cmd /d /c ""{path}" quiet"', capture_output=True, text=True, errors="replace", timeout=60, env={**os.environ, **env})


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.join(tmp.name, "Bu Zoë's a & b (100%) ! x")
        self.inner = os.path.join(self.dir, "_internal")
        os.makedirs(self.inner)

    def put(self, *parts):
        path = os.path.join(self.dir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        return path


class Paths(Folder):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "_MEIPASS", self.inner, create=True),
                  mock.patch.object(sys, "executable", os.path.join(self.dir, "x.exe"))):
            p.start()
            self.addCleanup(p.stop)

    def test_beside_the_exe(self):
        mpv = self.put("bin", "mpv.exe")
        self.assertEqual(paths.mpv_path(), mpv)
        self.assertEqual(trouble.missing_tools(), ["ffmpeg.exe", "ffprobe.exe"])
        self.assertIn(os.path.join(self.dir, "bin"), trouble.tools_text(["ffmpeg.exe"]))       # names the folder where they belong
        self.assertEqual(paths.mpv_clips_script_path(), os.path.join(self.inner, "assets", "mpv", "vfast_clips.lua"))

    def test_packed_as_before(self):
        """vfast.exe and the recorder; a bin/ of something else beside them changes nothing."""
        packed = self.put("_internal", "bin", "ffmpeg.exe")
        self.assertEqual(paths.ffmpeg_path(), packed)
        self.put("bin", "other.exe")
        self.assertEqual(paths.ffmpeg_path(), packed)

    def test_no_bin_at_all(self):
        text = trouble.tools_text(trouble.missing_tools())
        self.assertIn("extract the whole zip first", text)
        self.assertIn(os.path.join(self.dir, "bin"), text)


@unittest.skipUnless(sys.platform == "win32", "Windows scripts")
class Scripts(Folder):
    def setUp(self):
        super().setUp()
        self.link = os.path.join(self.inner, "vfast Editor.lnk")                               # self.inner stands for the Desktop

    def run_script(self, name):
        """What it says, and the command lines it gives to reg.exe, as a program gets them."""
        log, tool = (os.path.join(os.path.dirname(self.dir), n) for n in ("log.txt", "tool.py"))      # like reg.exe: no "!" in its path
        with open(tool, "w") as f:
            f.write("import json, sys\nopen(sys.argv[1], 'a').write(json.dumps(sys.argv[2:]) + '\\n')\n")
        with open(os.path.join(ZIP, name), newline="") as f:
            text = f.read()
        self.assertNotIn("\n", text.replace("\r\n", ""))                                       # cmd wants CRLF
        desktop = "[Environment]::GetFolderPath('Desktop')"
        self.assertEqual((text.count("reg.exe"), text.count(desktop)), (1, 1))
        text = text.replace('"%REG%"', '"%PYTHON_%" "%TOOL_%" "%LOG_%"').replace(desktop, "$env:DESK_")
        self.assertNotIn("%REG%", text)
        with open(os.path.join(self.dir, name), "w", newline="") as f:
            f.write(text)
        r = double_click(os.path.join(self.dir, name), PYTHON_=sys.executable, TOOL_=tool, LOG_=log, DESK_=self.inner)
        lines = []
        if os.path.exists(log):
            with open(log) as f:
                lines = [json.loads(x) for x in f]
            os.remove(log)
        return r.stdout, lines

    def test_register(self):
        exe = self.put("vfast-editor.exe")
        for _ in range(2):                                                                     # again, after moving the folder
            said, calls = self.run_script("register.bat")
            self.assertIn('Desktop: "vfast Editor" is there.', said)
            self.assertIn('"Edit with vfast Editor" is there', said)
            types = VIDEOS[0][1].replace("*", "").split()
            self.assertEqual(len(calls), 3 * len(types))
            for i, ext in enumerate(types):                                                    # the types of the Open dialog
                key = rf"HKCU\Software\Classes\SystemFileAssociations\{ext}\shell\vfastEditor"
                self.assertEqual(calls[3 * i:3 * i + 3], [["add", key, "/ve", "/d", "Edit with vfast Editor", "/f"],
                                                          ["add", key, "/v", "Icon", "/d", f'"{exe}"', "/f"],
                                                          ["add", key + r"\command", "/ve", "/d", f'"{exe}" "%1"', "/f"]])
        r = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                            "(New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK_).TargetPath"],
                           capture_output=True, text=True, encoding="utf-8", timeout=60, env={**os.environ, "LINK_": self.link})
        self.assertEqual(os.path.normcase(os.path.realpath(r.stdout.strip())), os.path.normcase(os.path.realpath(exe)))

    def test_register_without_the_program(self):
        said, calls = self.run_script("register.bat")
        self.assertIn("Extract the whole zip first", said)
        self.assertEqual(calls, [])
        self.assertFalse(os.path.exists(self.link))

    def test_unregister_takes_only_what_was_made(self):
        self.put("_internal", "vfast Editor.lnk")
        other = self.put("_internal", "other.lnk")
        for _ in range(2):                                                                     # the second time nothing is there
            said, calls = self.run_script("unregister.bat")
            self.assertIn('Desktop: "vfast Editor" is gone.', said)
            self.assertIn('"Edit with vfast Editor" is gone.', said)
            self.assertEqual(calls, [["delete", rf"HKCU\Software\Classes\SystemFileAssociations\{ext}\shell\vfastEditor", "/f"]
                                     for ext in VIDEOS[0][1].replace("*", "").split()])
            self.assertFalse(os.path.exists(self.link))
        self.assertTrue(os.path.exists(other))


if __name__ == "__main__":
    unittest.main()
