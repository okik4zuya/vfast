# -*- mode: python ; coding: utf-8 -*-
# vfast Downloader. Build with build-downloader.bat (repo root): it also puts bin\ beside the exe.
# Result: dist\vfast-downloader\vfast-downloader.exe (onedir: starts without unpacking everything each time).
# bin\ is NOT listed here on purpose: its programs stay plain files beside the exe (core/paths.py:get_bin_dir).
import os

ROOT = os.path.dirname(SPECPATH)

a = Analysis(
    [os.path.join(SPECPATH, 'downloader.py')],
    pathex=[SPECPATH],
    binaries=[],
    datas=[
        (os.path.join(ROOT, 'assets', 'icon', 'downloader-icon.ico'), 'assets/icon'),
        (os.path.join(SPECPATH, 'DOWNLOADER_VERSION'), '.'),
        (os.path.join(ROOT, 'venv-gui', 'Lib', 'site-packages', 'customtkinter'), 'customtkinter'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['yt_dlp', 'numpy', 'panels'],                 # yt-dlp is a program of its own in bin\
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='vfast-downloader',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(ROOT, 'assets', 'icon', 'downloader-icon.ico'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='vfast-downloader',
)
