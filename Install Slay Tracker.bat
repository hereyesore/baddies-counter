@echo off
title Slay Tracker Installer
if not exist "%~dp0install.ps1" goto notextracted
if not exist "%~dp0slay_tracker.py" goto notextracted
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
exit /b

:notextracted
echo.
echo  You need to extract the zip first.
echo  Right-click the zip, choose "Extract All...", then open the
echo  extracted folder and double-click "Install Slay Tracker" again.
echo.
pause
