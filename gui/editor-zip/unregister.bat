@echo off
:: Takes away what register.bat made: the Desktop shortcut and "Edit with vfast Editor" in the right-click menu.
setlocal
set "REG=%SystemRoot%\System32\reg.exe"

powershell -NoProfile -Command "$l=Join-Path ([Environment]::GetFolderPath('Desktop')) 'vfast Editor.lnk'; if (Test-Path -LiteralPath $l) { Remove-Item -LiteralPath $l -ErrorAction Stop }"
if errorlevel 1 (
    echo The shortcut could not be removed, see above.
) else (
    echo Desktop: "vfast Editor" is gone.
)

for %%X in (mp4 mkv mov m4v webm avi mp3 m4a aac wav flac ogg opus) do (
    "%REG%" delete "HKCU\Software\Classes\SystemFileAssociations\.%%X\shell\vfastEditor" /f >nul 2>nul
)
echo Right-click menu: "Edit with vfast Editor" is gone.
if not "%~1"=="quiet" pause
