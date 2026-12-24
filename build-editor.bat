@echo off
:: Builds vfast Editor: dist\vfast-editor\ (PyInstaller onedir + bin\) and dist\vfast-editor-<version>.zip.
:: Usage:  build-editor.bat          full build (folder + zip)
::         build-editor.bat nozip    folder only
::         build-editor.bat nopip    skip "pip install" (dependencies already installed)
setlocal
cd /d "%~dp0"

set PY=venv-gui\Scripts\python.exe
set OUT=dist\vfast-editor
set DO_PIP=1
set DO_ZIP=1
for %%A in (%*) do (
    if /i "%%A"=="nozip" set DO_ZIP=0
    if /i "%%A"=="nopip" set DO_PIP=0
)

if not exist "%PY%" (
    echo ERROR: %PY% not found. Create it first:  python -m venv venv-gui
    exit /b 1
)
for %%F in (ffmpeg.exe ffprobe.exe mpv.exe models\rnnoise-general.rnnn) do (
    if not exist "bin\%%F" (
        echo ERROR: bin\%%F is missing - see README "Bundled binaries".
        exit /b 1
    )
)

set /p VERSION=<gui\EDITOR_VERSION
set ZIP=dist\vfast-editor-%VERSION%.zip
echo === Building vfast Editor %VERSION% ===

if "%DO_PIP%"=="1" (
    echo [1/4] Installing build dependencies...
    "%PY%" -m pip install -r gui\requirements.txt -r gui\requirements-build.txt || goto :fail
) else (
    echo [1/4] Skipping pip install.
)

echo [2/4] PyInstaller...
"%PY%" -m PyInstaller gui\editor.spec --noconfirm --clean --distpath dist --workpath build\editor || goto :fail
if not exist %OUT%\vfast-editor.exe goto :fail

echo [3/4] Copying bin and scripts...
mkdir %OUT%\bin\models || goto :fail
for %%F in (ffmpeg.exe ffprobe.exe mpv.exe) do copy /y bin\%%F %OUT%\bin\ >nul || goto :fail
copy /y bin\models\rnnoise-general.rnnn %OUT%\bin\models\ >nul || goto :fail
copy /y gui\editor-zip\*.* %OUT%\ >nul || goto :fail

if "%DO_ZIP%"=="0" (
    echo [4/4] Skipping zip.
    goto :done
)
echo [4/4] Zip...
if exist %ZIP% del %ZIP%
"%PY%" -m zipfile -c %ZIP% %OUT% || goto :fail

:done
echo.
echo Build complete (vfast Editor %VERSION%):
echo   %OUT%\vfast-editor.exe
if "%DO_ZIP%"=="1" echo   %ZIP%
exit /b 0

:fail
echo.
echo Build FAILED.
exit /b 1
