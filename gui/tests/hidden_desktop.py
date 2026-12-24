"""Runs a command on a Windows desktop of its own: its windows are not seen and cannot take the focus from the user.

    python tests/hidden_desktop.py SECONDS OUTPUT.txt command arg ...

for example, from gui/:

    ..\\venv-gui\\Scripts\\python tests\\hidden_desktop.py 600 out.txt ..\\venv-gui\\Scripts\\python.exe -m unittest -v tests.test_editor_window

Programs started by the command come along (mpv). Tk's focus and sent keys work there. A picture of the screen (ImageGrab) does
not; PrintWindow(hwnd, dc, 2) gives a window, but the video of mpv is black in it. After SECONDS the command and its children are ended (exit code 124), else the exit code is the command's.
Standard library only, not a test."""
import ctypes
import msvcrt
import os
import subprocess
import sys
from ctypes import wintypes as w

GENERIC_ALL, USE_STD_HANDLES, NO_WINDOW = 0x10000000, 0x100, 0x08000000


class StartupInfo(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR),
                *((n, w.DWORD) for n in ("x", "y", "width", "height", "columns", "rows", "fill", "flags")),
                ("show", w.WORD), ("cb2", w.WORD), ("reserved2", ctypes.c_void_p),
                ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE)]


class ProcessInfo(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def run(seconds: float, output: str, command: list[str]) -> int:
    user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.restype = w.HANDLE
    user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p]
    kernel.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD, ctypes.c_void_p, w.LPCWSTR,
                                      ctypes.POINTER(StartupInfo), ctypes.POINTER(ProcessInfo)]
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]

    name = f"hidden-{os.getpid()}"                       # Windows removes it when its last program has ended
    if not user.CreateDesktopW(name, None, None, 0, GENERIC_ALL, None):
        raise ctypes.WinError(ctypes.get_last_error())
    with open(output, "w") as f:
        handle = msvcrt.get_osfhandle(f.fileno())
        os.set_handle_inheritable(handle, True)
        start, proc = StartupInfo(), ProcessInfo()
        start.cb, start.desktop, start.flags = ctypes.sizeof(start), name, USE_STD_HANDLES
        start.stdout = start.stderr = handle
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        if not kernel.CreateProcessW(None, line, None, None, True, NO_WINDOW, None, None, ctypes.byref(start), ctypes.byref(proc)):
            raise ctypes.WinError(ctypes.get_last_error())
        if kernel.WaitForSingleObject(proc.process, int(seconds * 1000)):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            print("time is up")
            return 124
        code = w.DWORD()
        kernel.GetExitCodeProcess(proc.process, ctypes.byref(code))
        return code.value


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    sys.exit(run(float(sys.argv[1]), sys.argv[2], sys.argv[3:]))
