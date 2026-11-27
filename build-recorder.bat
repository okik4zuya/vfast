@echo off
:: Builds the standalone Screen Recorder launcher: dist\vfast-recorder\vfast-recorder.exe (PyInstaller onedir).
:: Usage:  build-recorder.bat             build + (re)create the Desktop shortcut
::         build-recorder.bat noshortcut  build only
::         build-recorder.bat shortcut    only (re)create the Desktop shortcut
setlocal
cd /d "%~dp0"

set PY=venv-gui\Scripts\python.exe
set DO_BUILD=1
set DO_LNK=1
for %%A in (%*) do (
    if /i "%%A"=="noshortcut" set DO_LNK=0
    if /i "%%A"=="shortcut" set DO_BUILD=0
)

if not exist "%PY%" (
    echo ERROR: %PY% not found. Create it first:  python -m venv venv-gui
    exit /b 1
)

if "%DO_BUILD%"=="1" (
    if not exist bin\ffmpeg.exe (
        echo ERROR: bin\ffmpeg.exe is missing.
        exit /b 1
    )
    "%PY%" assets\icon\make_recorder_icon.py || goto :fail
    "%PY%" -m PyInstaller gui\recorder.spec --noconfirm --clean --distpath dist --workpath build\recorder || goto :fail
)
if not exist dist\vfast-recorder\vfast-recorder.exe goto :fail

if "%DO_LNK%"=="1" (
    powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut(\"$d\vfast Screen Recorder.lnk\"); $s.TargetPath='%~dp0dist\vfast-recorder\vfast-recorder.exe'; $s.WorkingDirectory='%~dp0dist\vfast-recorder'; $s.IconLocation='%~dp0assets\icon\recorder-icon.ico'; $s.Save()" || goto :fail
    echo Desktop shortcut: vfast Screen Recorder
)
echo Done: dist\vfast-recorder\vfast-recorder.exe
exit /b 0

:fail
echo Build FAILED.
exit /b 1
