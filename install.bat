@echo off
title TOPS Result Web - Install
cd /d "%~dp0"
echo Installing the packages TOPS Result Web needs (internet needed only this once)...
python --version >nul 2>&1 || (echo. & echo Python is not installed. Install Python 3.10+ from python.org and tick "Add Python to PATH". & pause & exit /b 1)
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (echo. & echo Install failed. Check your internet connection and try again. & pause & exit /b 1)
echo.
echo Done. Now run allow_firewall.bat once (Run as administrator), then start.bat
pause
