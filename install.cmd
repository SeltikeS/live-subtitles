@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\install.ps1" %*
set "rc=%errorlevel%"
if "%~1"=="" pause
exit /b %rc%
