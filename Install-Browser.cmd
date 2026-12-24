@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-Browser.ps1"
set "RESULT=%ERRORLEVEL%"
if /i not "%~1"=="/quiet" pause
exit /b %RESULT%
