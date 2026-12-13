@echo off
rem ---------------------------------------------------------------------------
rem  Closers Assistant launcher, console mode (for troubleshooting).
rem  Keep this file ASCII-only - see the note in the normal launcher.
rem ---------------------------------------------------------------------------
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if not defined PY (
    echo [ERROR] python.exe not found.
    echo         Install Python 3.12 or add it to PATH.
    pause
    exit /b 1
)

"%PY%" -m tools.ui.app
if errorlevel 1 (
    echo.
    echo [exit code] !errorlevel!
    pause
)
