@echo off
if "%~1"=="" if exist "%~dp0samples\speech.mov" (
    call "%~dp0start.cmd" "%~dp0samples\speech.mov"
    exit /b
)
call "%~dp0start.cmd" "%~1"
