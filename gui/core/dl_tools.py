"""The programs vfast Downloader runs: where yt-dlp and Deno are, which yt-dlp is the newest, and how a newer one is fetched.

yt-dlp is the official folder build (yt-dlp_win.zip): it starts in about 1.2 s, the one-file yt-dlp.exe in about 4 s.
The app never writes to bin/. A fetched yt-dlp goes to its own new folder, <tools>/yt-dlp-<version>/, so an update never
touches files a running download has open."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from core.paths import get_bin_dir

_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
RELEASES = "https://github.com/yt-dlp/yt-dlp-nightly-builds/releases"
ASSET = "yt-dlp_win.zip"
_FOLDER = re.compile(r"^yt-dlp-(\d+(?:\.\d+)+)$")
_VERSION = re.compile(r"^\d{4}(?:\.\d+)+$")


class UpdateError(Exception):
    """An update that did not happen; the text is meant for the user."""


def tools_dir() -> str:
    override = os.environ.get("VFAST_TOOLS")                # for tests
    if override:
        return override
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "vfast", "tools")


def version_key(version: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def _fetched() -> list[tuple[tuple, str]]:
    """(version key, exe) of every yt-dlp fetched by an update, newest first."""
    try:
        names = os.listdir(tools_dir())
    except OSError:
        return []
    found = []
    for name in names:
        match = _FOLDER.match(name)
        exe = os.path.join(tools_dir(), name, "yt-dlp.exe")
        if match and os.path.isfile(exe):
            found.append((version_key(match.group(1)), exe))
    return sorted(found, reverse=True)


def _in_bin() -> str | None:
    for parts in (("yt-dlp", "yt-dlp.exe"), ("yt-dlp.exe",)):
        path = os.path.join(get_bin_dir(), *parts)
        if os.path.isfile(path):
            return path
    return None


_versions: dict = {}


def version_of(exe: str) -> str:
    """What `yt-dlp --version` says ("" when it does not run). Remembered: asking costs about a second."""
    try:
        key = (exe, os.path.getmtime(exe))
    except OSError:
        return ""
    if key not in _versions:
        try:
            done = subprocess.run([exe, "--ignore-config", "--version"], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", stdin=subprocess.DEVNULL, creationflags=_NOWIN, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        text = done.stdout.strip()
        if done.returncode or not _VERSION.match(text):
            return ""
        _versions[key] = text
    return _versions[key]


def ytdlp_path() -> str | None:
    """The yt-dlp to use: the newest fetched one, unless the one in bin/ is newer."""
    fetched, packed = _fetched(), _in_bin()
    if fetched and packed:
        return packed if version_key(version_of(packed)) > fetched[0][0] else fetched[0][1]
    return fetched[0][1] if fetched else packed


def deno_path() -> str | None:
    path = os.path.join(get_bin_dir(), "deno.exe")
    return path if os.path.isfile(path) else None


# ---- update

def _open(url: str, timeout: float = 30):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "vfast-downloader"}), timeout=timeout)


def latest_version() -> str:
    """The newest nightly, read from where GitHub's "latest" link leads (no API, so no hourly limit)."""
    try:
        with _open(RELEASES + "/latest") as answer:
            version = answer.geturl().rstrip("/").rsplit("/", 1)[-1]
    except OSError as error:
        raise UpdateError("Could not reach GitHub to look for an update.") from error
    if not _VERSION.match(version):
        raise UpdateError("GitHub gave no version number for yt-dlp.")
    return version


def update_available(current: str) -> str | None:
    latest = latest_version()
    return latest if version_key(latest) > version_key(current) else None


def checksum_in(sums: str, name: str) -> str | None:
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower()
    return None


def install(version: str, progress=lambda done, total: None) -> str:
    """Fetch this version, check it against the published checksum, try it, and only then give it its final name."""
    if not _VERSION.match(version):
        raise UpdateError(f"Not a yt-dlp version: {version}")
    base = f"{RELEASES}/download/{version}/"
    final = os.path.join(tools_dir(), f"yt-dlp-{version}")
    exe = os.path.join(final, "yt-dlp.exe")
    if os.path.isfile(exe):
        return exe
    os.makedirs(tools_dir(), exist_ok=True)
    work = tempfile.mkdtemp(prefix="new-", dir=tools_dir())
    try:
        with _open(base + "SHA2-256SUMS") as answer:
            wanted = checksum_in(answer.read().decode("utf-8", "replace"), ASSET)
        if not wanted:
            raise UpdateError("The yt-dlp release has no checksum for this file.")
        packed, digest = os.path.join(work, ASSET), hashlib.sha256()
        with _open(base + ASSET) as answer, open(packed, "wb") as out:
            total, done = int(answer.headers.get("Content-Length") or 0), 0
            while chunk := answer.read(1 << 18):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                progress(done, total)
        if digest.hexdigest() != wanted:
            raise UpdateError("The fetched yt-dlp does not match its checksum; nothing was changed.")
        folder = os.path.join(work, "yt-dlp")
        with zipfile.ZipFile(packed) as archive:
            archive.extractall(folder)
        if not version_of(os.path.join(folder, "yt-dlp.exe")):
            raise UpdateError("The fetched yt-dlp does not start; nothing was changed.")
        os.rename(folder, final)
    except (OSError, zipfile.BadZipFile) as error:
        raise UpdateError(f"The update failed: {error}") from error
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return exe


def remove_old() -> None:
    """Delete fetched versions that are not the newest. One in use stays."""
    for _, exe in _fetched()[1:]:
        folder = os.path.dirname(exe)
        gone = os.path.join(tools_dir(), "old-" + os.path.basename(folder))
        try:
            os.rename(folder, gone)                         # refused by Windows while a second window still runs it
        except OSError:
            continue
        shutil.rmtree(gone, ignore_errors=True)
