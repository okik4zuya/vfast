"""Is this video open in another editor window? A named object of Windows says so; it goes away by itself when its program
ends, also after a crash, so nothing is left behind that would have to be cleaned up. No tkinter."""
import hashlib
import os
import sys

ALREADY_EXISTS = 183


def _same(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


class Claim:
    """`shared`: another window had it open when this one took it."""

    def __init__(self, path: str):
        self.path, self.shared, self._handle = _same(path), False, None
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            self._k = ctypes.WinDLL("kernel32", use_last_error=True)
            self._k.CreateMutexW.restype = wintypes.HANDLE
            self._k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            self._k.CloseHandle.argtypes = [wintypes.HANDLE]
            ctypes.set_last_error(0)
            self._handle = self._k.CreateMutexW(None, False, "Local\\vfast-editor-" + hashlib.sha256(self.path.encode("utf-8")).hexdigest())
            self.shared = bool(self._handle) and ctypes.get_last_error() == ALREADY_EXISTS

    def of(self, path: str) -> bool:
        return self.path == _same(path)

    def release(self):
        if self._handle:
            self._k.CloseHandle(self._handle)
            self._handle = None
