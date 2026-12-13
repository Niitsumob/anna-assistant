@echo off
rem ---------------------------------------------------------------------------
rem  Closers Assistant launcher (no console window)
rem  NOTE: keep this file ASCII-only. cmd.exe parses .bat with the ANSI code
rem  page (GBK here), so UTF-8 Chinese comments corrupt the command lines.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "PYW="
where pythonw >nul 2>nul && set "PYW=pythonw"
if not defined PYW if exist "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" (
    set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
)
if not defined PYW (
    echo [ERROR] pythonw.exe not found.
    echo         Install Python 3.12 or add it to PATH.
    pause
    exit /b 1
)

rem The UI elevates itself; UAC is silent on this machine.
start "" "%PYW%" -m tools.ui.app
exit /b 0
