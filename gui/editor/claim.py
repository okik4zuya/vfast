"""Is this video open in another editor window? A named object of Windows says so; it goes away by itself when its program
ends, also after a crash, so nothing is left behind that would have to be cleaned up. No tkinter."""
import hashlib
import os
import sys

SYNCHRONIZE = 0x00100000
ALREADY_EXISTS = 183


def _same(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _name(path: str, kind: str) -> str:
    return f"Local\\vfast-{kind}-" + hashlib.sha256(_same(path).encode("utf-8")).hexdigest()


def follows(path: str) -> bool | None:
    """Is the video open in an editor that takes in changes of the edit's file? None = it is not open at all;
    False = open in an older version, which would write over them."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.restype = wintypes.HANDLE
    k.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.CloseHandle.argtypes = [wintypes.HANDLE]

    def there(kind):
        h = k.OpenMutexW(SYNCHRONIZE, False, _name(path, kind))
        if h:
            k.CloseHandle(h)
        return bool(h)
    return True if there("follows") else False if there("editor") else None


class Claim:
    """`shared`: another window had it open when this one took it. `following`: this window takes in changes of the file."""

    def __init__(self, path: str, following: bool = False):
        self.path, self.shared, self._handle, self._follows = _same(path), False, None, None
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            self._k = ctypes.WinDLL("kernel32", use_last_error=True)
            self._k.CreateMutexW.restype = wintypes.HANDLE
            self._k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            self._k.CloseHandle.argtypes = [wintypes.HANDLE]
            ctypes.set_last_error(0)
            self._handle = self._k.CreateMutexW(None, False, _name(path, "editor"))
            self.shared = bool(self._handle) and ctypes.get_last_error() == ALREADY_EXISTS
            if following:
                self._follows = self._k.CreateMutexW(None, False, _name(path, "follows"))

    def of(self, path: str) -> bool:
        return self.path == _same(path)

    def release(self):
        if self._handle:
            self._k.CloseHandle(self._handle)
            self._handle = None
        if self._follows:
            self._k.CloseHandle(self._follows)
            self._follows = None
