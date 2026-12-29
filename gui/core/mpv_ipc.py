import json
import time
from typing import Callable, Optional


def _open_pipe(pipe_name: str, deadline: float):
    """Retry until deadline — covers the brief window after Popen() before
    mpv has bound --input-ipc-server."""
    last_exc = None
    while time.monotonic() < deadline:
        try:
            return open(pipe_name, "r+b", buffering=0)
        except OSError as e:
            last_exc = e
            time.sleep(0.1)
    raise last_exc or TimeoutError(f"mpv IPC pipe not available: {pipe_name}")


def send_command(pipe_name: str, command: list, timeout: float = 1.5) -> Optional[dict]:
    """Send one JSON IPC command, read one JSON response line, close.
    Returns parsed dict or None on failure/timeout. MUST be called off the
    Tk main thread — the underlying pipe read has no OS-level timeout."""
    deadline = time.monotonic() + timeout
    try:
        with _open_pipe(pipe_name, deadline) as pipe:
            pipe.write(json.dumps({"command": command}).encode("utf-8") + b"\n")
            buf = b""
            while time.monotonic() < deadline:
                chunk = pipe.read(4096)
                if not chunk:
                    break
                buf += chunk
                # mpv also broadcasts events (seek, playback-restart, ...) to every client: the reply is
                # the first line that is not one.
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    if not line.strip():
                        continue
                    msg = json.loads(line.decode("utf-8"))
                    if isinstance(msg, dict) and "event" in msg and "error" not in msg:
                        continue
                    return msg
            return None
    except (OSError, TimeoutError, ValueError):
        return None


def listen_client_messages(pipe_name: str, on_message: Callable[[list], None],
                           connect_timeout: float = 10.0) -> None:
    """Stay connected to mpv's IPC pipe and call on_message(args) for every `script-message`
    (mpv broadcasts them to all IPC clients as "client-message" events). Blocks until mpv exits and
    the pipe closes, so run it in a daemon thread. on_message runs on that thread."""
    try:
        with _open_pipe(pipe_name, time.monotonic() + connect_timeout) as pipe:
            buf = b""
            while True:
                chunk = pipe.read(4096)
                if not chunk:
                    return
                buf += chunk
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except ValueError:
                        continue
                    if isinstance(msg, dict) and msg.get("event") == "client-message":
                        on_message(list(msg.get("args") or []))
    except (OSError, TimeoutError):
        return


def watch_property(pipe_name: str, prop: str, on_value: Callable[[object], None], connect_timeout: float = 10.0) -> None:
    """Stay connected and call on_value(value) with the property's value now and at every change, a few ms after it.
    Blocks until mpv exits, so run it in a daemon thread; on_value runs on that thread."""
    try:
        with _open_pipe(pipe_name, time.monotonic() + connect_timeout) as pipe:
            pipe.write(json.dumps({"command": ["observe_property", 1, prop]}).encode("utf-8") + b"\n")
            buf = b""
            while chunk := pipe.read(4096):
                buf += chunk
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except ValueError:
                        continue
                    if isinstance(msg, dict) and msg.get("event") == "property-change" and msg.get("name") == prop:
                        on_value(msg.get("data"))
    except (OSError, TimeoutError):
        return


class Connection:
    """One lasting connection, one question after another: a question takes under 1 ms, where send_command needs a new pipe each time.
    OSError when mpv is gone. For one thread that is not Tk's."""

    def __init__(self, pipe_name: str, connect_timeout: float = 10.0):
        self._pipe = _open_pipe(pipe_name, time.monotonic() + connect_timeout)
        self._n, self._buf = 0, b""

    def ask(self, *command):
        """The answer's data; None also when mpv says no."""
        self._n += 1
        self._pipe.write(json.dumps({"command": list(command), "request_id": self._n}).encode("utf-8") + b"\n")
        while True:
            while b"\n" in self._buf:
                line, _, self._buf = self._buf.partition(b"\n")
                try:
                    msg = json.loads(line.decode("utf-8"))
                except ValueError:
                    continue
                if isinstance(msg, dict) and msg.get("request_id") == self._n and "error" in msg:
                    return msg.get("data") if msg["error"] == "success" else None
            chunk = self._pipe.read(65536)
            if not chunk:
                raise OSError("mpv is gone")
            self._buf += chunk

    def get(self, prop: str):
        return self.ask("get_property", prop)

    def set(self, prop: str, value):
        return self.ask("set_property", prop, value)

    def close(self):
        try:
            self._pipe.close()
        except OSError:
            pass


def query_property(pipe_name: str, prop: str, timeout: float = 1.5) -> Optional[float]:
    resp = send_command(pipe_name, ["get_property", prop], timeout=timeout)
    if resp and resp.get("error") == "success":
        return resp.get("data")
    return None
