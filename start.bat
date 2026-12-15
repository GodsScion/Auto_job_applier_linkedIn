@echo on
REM
REM Author:  Sai Vignesh Golla
REM License: MIT License
REM          https://opensource.org/license/mit
REM GitHub:  https://github.com/GodsScion/Auto_job_applier_linkedIn
REM
REM One-click launcher for Windows. Double-click this file. It sets up everything
REM the first time, then opens the control panel in your web browser. Safe to run
REM again any time.

setlocal
cd /d "%~dp0"

echo.
echo ========================================================
echo   Auto Job Applier - starting your control panel
echo ========================================================
echo.

REM Find Python, preferring the py launcher.
set "PYLAUNCH="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PYLAUNCH=py -3"
if defined PYLAUNCH goto python_found

python --version >nul 2>&1
if not errorlevel 1 set "PYLAUNCH=python"
if defined PYLAUNCH goto python_found

echo Python was not found on this computer.
echo Install it from https://www.python.org/downloads/ and try again.
pause
exit /b 1

:python_found

set "VENV_PY=.venv\Scripts\python.exe"

REM 2) Create a private Python environment the first time.
if exist "%VENV_PY%" goto venv_ready

echo Setting up for the first time - this can take a minute...
%PYLAUNCH% -m venv .venv
if not errorlevel 1 goto venv_ready

echo Could not create the Python environment.
pause
exit /b 1

:venv_ready

REM 3) Install the required packages once (quietly).
if not exist ".venv\.deps_installed" (
    echo Installing required packages - one time only...
    "%VENV_PY%" -m pip install --quiet --upgrade pip
    "%VENV_PY%" -m pip install --quiet -r requirements.txt
    if errorlevel 1 (
        echo Could not install required packages.
        pause
        exit /b 1
    )
    echo done> ".venv\.deps_installed"
)

REM 4) Start the control panel. It chooses a free port, prints the address, and
REM    opens Microsoft Edge so Chrome remains available to the bot.
set "PANEL_OPEN_BROWSER=1"

echo.
echo Starting the control panel and opening it in Microsoft Edge...
echo Keep this window open while you use the tool. Close it to stop the server.
echo.

REM 5) Start the local control panel (runs until you close this window).
"%VENV_PY%" app.py

echo.
echo The control panel has stopped.
pause
