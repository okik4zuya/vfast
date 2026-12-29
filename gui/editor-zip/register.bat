@echo off
:: Puts a "vfast Editor" shortcut on the Desktop, and "Edit with vfast Editor" in Explorer's right-click menu of videos and audio files.
:: Only for this Windows user, no administrator needed; the program that opens them on a double click stays as it is.
:: Moved the folder? Run this again. Undo: unregister.bat
setlocal DisableDelayedExpansion
set "EXE=%~dp0vfast-editor.exe"
set "REG=%SystemRoot%\System32\reg.exe"
set "FAILED="
setlocal EnableDelayedExpansion

if not exist "!EXE!" (
    echo vfast-editor.exe is not beside this script. Extract the whole zip first, then run it from the extracted folder.
    goto :end
)

powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'vfast Editor.lnk')); $s.TargetPath=$env:EXE; $s.WorkingDirectory=(Split-Path $env:EXE); $s.Save()"
if errorlevel 1 (
    echo The shortcut could not be made, see above.
) else (
    echo Desktop: "vfast Editor" is there.
)

for %%X in (mp4 mkv mov m4v webm avi mp3 m4a aac wav flac ogg opus) do (
    set "KEY=HKCU\Software\Classes\SystemFileAssociations\.%%X\shell\vfastEditor"
    "%REG%" add "!KEY!" /ve /d "Edit with vfast Editor" /f >nul || set FAILED=1
    "%REG%" add "!KEY!" /v Icon /d "\"!EXE!\"" /f >nul || set FAILED=1
    "%REG%" add "!KEY!\command" /ve /d "\"!EXE!\" \"%%1\"" /f >nul || set FAILED=1
)
if defined FAILED (
    echo The right-click menu could not be written completely, see above.
) else (
    echo Right-click a video or audio file: "Edit with vfast Editor" is there ^(Windows 11: under "Show more options"^).
)

:end
if not "%~1"=="quiet" pause
