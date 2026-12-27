@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" (
    echo Run install.cmd first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -X utf8 transcribe.py --translate %*
set "rc=%errorlevel%"
pause
exit /b %rc%
