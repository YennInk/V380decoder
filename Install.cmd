@echo off
setlocal
cd /d "%~dp0"
set "PYEXE="
for /f "delims=" %%I in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do set "PYEXE=%%I"
if not defined PYEXE for /f "delims=" %%I in ('python -c "import sys; print(sys.executable)" 2^>nul') do set "PYEXE=%%I"
if not defined PYEXE goto :noPython
"%PYEXE%" -c "import sys, tkinter, struct; assert sys.version_info >= (3,10) and struct.calcsize('P') == 8" >nul 2>&1
if errorlevel 1 goto :noPython
call "%~dp0Stop.cmd" /quiet
if errorlevel 1 (
    echo Close the previous dashboard and run Install.cmd again.
    pause
    exit /b 1
)
set "INSTALL=%LOCALAPPDATA%\V380CCTV\app"
if not exist "%INSTALL%" mkdir "%INSTALL%"
copy /Y "%~dp0cctv.py" "%INSTALL%\cctv.py" >nul
if errorlevel 1 (
    echo Could not copy the dashboard.
    pause
    exit /b 1
)
copy /Y "%~dp0Stop.cmd" "%INSTALL%\Stop.cmd" >nul
if errorlevel 1 goto :copyError
copy /Y "%~dp0Stop-Wall.ps1" "%INSTALL%\Stop-Wall.ps1" >nul
if errorlevel 1 goto :copyError
for %%F in (embedded_browser.py Install-Browser.cmd Install-Browser.ps1) do (
    copy /Y "%~dp0%%F" "%INSTALL%\%%F" >nul
    if errorlevel 1 goto :copyError
)
call "%INSTALL%\Install-Browser.cmd" /quiet
if errorlevel 1 (
    echo Browser installation failed; camera viewing is still available.
    echo Use Install-Browser.cmd to retry later.
    pause
)
for %%I in ("%PYEXE%") do set "PYW=%%~dpIpythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%INSTALL%\cctv.py"
) else (
    start "" "%PYEXE%" "%INSTALL%\cctv.py"
)
exit /b 0

:copyError
echo Could not copy the dashboard files.
pause
exit /b 1

:noPython
echo Python 3.10 or newer, 64-bit, with Tcl/Tk is required.
echo Install from https://www.python.org/downloads/windows/ and try again.
echo Make sure to install Tcl/Tk and the Python launcher.
pause
exit /b 1
