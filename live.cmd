@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" (
    echo Run install-live.cmd first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -X utf8 live.py %*
set "rc=%errorlevel%"
pause
exit /b %rc%
