@echo off
setlocal
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0Stop-Wall.ps1"
set "RESULT=%ERRORLEVEL%"
if /i not "%~1"=="/quiet" pause
exit /b %RESULT%
