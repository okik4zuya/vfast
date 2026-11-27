@echo off
:: Builds the vfast GUI: dist\vfast.exe (PyInstaller) and vfast-setup.exe (NSIS installer).
:: Usage:  build.bat            full build (exe + installer)
::         build.bat exe        exe only, skip the installer
::         build.bat nopip      skip "pip install" (dependencies already installed)
setlocal
cd /d "%~dp0"

set PY=venv-gui\Scripts\python.exe
set DO_PIP=1
set DO_NSIS=1
for %%A in (%*) do (
    if /i "%%A"=="exe" set DO_NSIS=0
    if /i "%%A"=="nopip" set DO_PIP=0
)

if not exist "%PY%" (
    echo ERROR: %PY% not found. Create it first:  python -m venv venv-gui
    exit /b 1
)
for %%F in (ffmpeg.exe ffprobe.exe ffplay.exe mpv.exe) do (
    if not exist "bin\%%F" (
        echo ERROR: bin\%%F is missing - download it first, see README "Bundled binaries".
        exit /b 1
    )
)

set /p VERSION=<gui\VERSION
echo === Building vfast %VERSION% ===

if "%DO_PIP%"=="1" (
    echo.
    echo [1/3] Installing build dependencies...
    "%PY%" -m pip install -r gui\requirements-build.txt || goto :fail
) else (
    echo [1/3] Skipping pip install.
)

echo.
echo [2/3] PyInstaller...
"%PY%" -m PyInstaller gui\vfast.spec --noconfirm --clean --distpath dist --workpath build || goto :fail
if not exist dist\vfast.exe goto :fail

if "%DO_NSIS%"=="0" (
    echo.
    echo [3/3] Skipping installer.
    goto :done
)

echo.
echo [3/3] NSIS installer...
set MAKENSIS=makensis
where makensis >nul 2>nul || set "MAKENSIS=%ProgramFiles(x86)%\NSIS\makensis.exe"
if not exist "%MAKENSIS%" if /i not "%MAKENSIS%"=="makensis" (
    echo ERROR: makensis not found. Install NSIS from https://nsis.sourceforge.io/ or add it to PATH.
    exit /b 1
)
"%MAKENSIS%" gui\installer.nsi || goto :fail

:done
echo.
echo Build complete (vfast %VERSION%):
echo   dist\vfast.exe
if "%DO_NSIS%"=="1" echo   vfast-setup.exe
exit /b 0

:fail
echo.
echo Build FAILED.
exit /b 1
