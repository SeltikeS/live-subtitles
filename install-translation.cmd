@echo off
cd /d "%~dp0" || exit /b 1
call install.cmd -TranslationOnly
set "rc=%errorlevel%"
pause
exit /b %rc%
