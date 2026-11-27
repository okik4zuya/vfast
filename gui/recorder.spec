# -*- mode: python ; coding: utf-8 -*-
# Build with: venv-gui\Scripts\pyinstaller gui\recorder.spec --noconfirm --clean --distpath dist --workpath build
# Result: dist\vfast-recorder\vfast-recorder.exe (onedir on purpose: onefile re-extracts everything
# to %TEMP% on every launch, which is exactly the startup delay this launcher exists to avoid).
import os

ROOT = os.path.dirname(SPECPATH)

a = Analysis(
    [os.path.join(SPECPATH, 'recorder.py')],
    pathex=[SPECPATH],
    binaries=[],
    datas=[
        (os.path.join(ROOT, 'bin', 'ffmpeg.exe'), 'bin'),
        (os.path.join(ROOT, 'assets', 'icon', 'recorder-icon.ico'), 'assets/icon'),
        (os.path.join(SPECPATH, 'VERSION'), '.'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['customtkinter', 'PIL', 'yt_dlp', 'numpy'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='vfast-recorder',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(ROOT, 'assets', 'icon', 'recorder-icon.ico'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='vfast-recorder',
)
