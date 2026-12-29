@echo off
:: Builds vfast Downloader: dist\vfast-downloader\ (PyInstaller onedir + bin\).
:: Usage:  build-downloader.bat             build + (re)create the Desktop shortcut
::         build-downloader.bat noshortcut  build only
::         build-downloader.bat shortcut    only (re)create the Desktop shortcut
setlocal
cd /d "%~dp0"

set PY=venv-gui\Scripts\python.exe
set OUT=dist\vfast-downloader
set DO_BUILD=1
set DO_LNK=1
for %%A in (%*) do (
    if /i "%%A"=="noshortcut" set DO_LNK=0
    if /i "%%A"=="shortcut" set DO_BUILD=0
)
if "%DO_BUILD%"=="0" goto :shortcut

if not exist "%PY%" (
    echo ERROR: %PY% not found. Create it first:  python -m venv venv-gui
    exit /b 1
)
for %%F in (ffmpeg.exe ffprobe.exe mpv.exe deno.exe yt-dlp\yt-dlp.exe yt-dlp\_internal) do (
    if not exist "bin\%%F" (
        echo ERROR: bin\%%F is missing - see README "Bundled binaries".
        exit /b 1
    )
)

set /p VERSION=<gui\DOWNLOADER_VERSION
echo === Building vfast Downloader %VERSION% ===
"%PY%" assets\icon\make_downloader_icon.py || goto :fail

echo [1/2] PyInstaller...
"%PY%" -m PyInstaller gui\downloader.spec --noconfirm --clean --distpath dist --workpath build\downloader || goto :fail
if not exist %OUT%\vfast-downloader.exe goto :fail

echo [2/2] Copying bin...
mkdir %OUT%\bin || goto :fail
for %%F in (ffmpeg.exe ffprobe.exe mpv.exe deno.exe) do copy /y bin\%%F %OUT%\bin\ >nul || goto :fail
xcopy bin\yt-dlp %OUT%\bin\yt-dlp\ /e /i /q /y >nul || goto :fail

:shortcut
if not exist %OUT%\vfast-downloader.exe goto :fail
if "%DO_LNK%"=="1" (
    powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut(\"$d\vfast Downloader.lnk\"); $s.TargetPath='%~dp0%OUT%\vfast-downloader.exe'; $s.WorkingDirectory='%~dp0%OUT%'; $s.IconLocation='%~dp0%OUT%\vfast-downloader.exe,0'; $s.Save()" || goto :fail
    echo Desktop shortcut: vfast Downloader
)
echo Done: %OUT%\vfast-downloader.exe
exit /b 0

:fail
echo Build FAILED.
exit /b 1
