"""The ElevenLabs key where the Voiceover panel of vfast looks for it: the Windows User environment variable
ELEVENLABS_API_KEY. Never in the edit, settings.json or a log. No tkinter."""
import os
import re
import sys
import threading

from core import voiceover as vo


class Registry:
    """HKEY_CURRENT_USER\\Environment"""

    @staticmethod
    def _open(access):
        import winreg
        return winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, access)

    def read(self) -> str | None:
        return vo._registry_key()

    def write(self, value: str) -> None:
        import winreg
        with self._open(winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, vo.ENV_KEY, 0, winreg.REG_SZ, value)

    def delete(self) -> None:
        import winreg
        try:
            with self._open(winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, vo.ENV_KEY)
        except FileNotFoundError:
            pass

    def announce(self) -> None:
        """Tell Windows, so programs started from now on see the change. Waits for every window: not on the Tk thread."""
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 2, 500, None)


registry = Registry()


def get() -> str | None:
    return vo.api_key(registry=registry.read)


def put(key: str) -> None:
    """May raise OSError. This program's own environment comes first when the key is read, so it changes too."""
    registry.write(key)
    os.environ[vo.ENV_KEY] = key
    threading.Thread(target=registry.announce, daemon=True).start()


def remove() -> None:
    registry.delete()
    os.environ.pop(vo.ENV_KEY, None)
    threading.Thread(target=registry.announce, daemon=True).start()


def usable(text: str) -> bool:
    """Something that can be sent as a key at all (one word of plain characters)."""
    return re.fullmatch(r"[A-Za-z0-9_\-]{8,200}", text) is not None


def masked(key: str) -> str:
    return "•" * 8 + key[-4:]
