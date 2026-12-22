@echo off
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v V380CCTVWall /f >nul 2>&1
echo V380 CCTV Wall will no longer launch automatically at sign-in.
echo This does not delete camera settings or close a running dashboard.
pause
