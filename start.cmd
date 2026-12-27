@echo off
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\pythonw.exe" goto missing
".venv\Scripts\python.exe" -c "import PySide6.QtWidgets, vosk, pyaudiowpatch" 2>nul || goto missing
start "" ".venv\Scripts\pythonw.exe" -X utf8 src\desktop.py %*
exit /b
:missing
echo Run install.cmd first.
pause
exit /b 1
