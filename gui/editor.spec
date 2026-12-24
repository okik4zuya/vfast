# -*- mode: python ; coding: utf-8 -*-
# vfast Editor. Build with build-editor.bat (repo root): it also puts bin\ and the scripts of gui\editor-zip beside the exe.
# Result: dist\vfast-editor\vfast-editor.exe (onedir: starts without unpacking 500 MB each time).
# bin\ is NOT listed here on purpose: ffmpeg / ffprobe / mpv stay plain files beside the exe (core/paths.py:get_bin_dir).
import os

ROOT = os.path.dirname(SPECPATH)

a = Analysis(
    [os.path.join(SPECPATH, 'editor_main.py')],
    pathex=[SPECPATH],
    binaries=[],
    datas=[
        (os.path.join(ROOT, 'assets', 'icon', 'app-icon.ico'), 'assets/icon'),
        # Lua scripts run inside the embedded mpv; without vfast_clips.lua the player never gets ready
        (os.path.join(ROOT, 'assets', 'mpv', 'vfast_clips.lua'), 'assets/mpv'),
        (os.path.join(ROOT, 'assets', 'mpv', 'vfast_ranges.lua'), 'assets/mpv'),
        (os.path.join(SPECPATH, 'EDITOR_VERSION'), '.'),
        (os.path.join(ROOT, 'venv-gui', 'Lib', 'site-packages', 'customtkinter'), 'customtkinter'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['yt_dlp', 'numpy', 'panels'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='vfast-editor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(ROOT, 'assets', 'icon', 'app-icon.ico'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='vfast-editor',
)
