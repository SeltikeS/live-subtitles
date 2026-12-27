@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" (
    echo Run install.cmd first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -c "import pyaudiowpatch" 2>nul
if errorlevel 1 (
    echo Run install.cmd again to add WASAPI support.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -X utf8 capture.py %*
set "rc=%errorlevel%"
pause
exit /b %rc%
