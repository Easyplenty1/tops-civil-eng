@echo off
title TOPS Result Web v3.0 - Server (keep this window open)
cd /d "%~dp0"
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":5000 .*LISTENING"') do (echo Stopping the old copy of the app still running... & taskkill /F /PID %%p >nul 2>&1 & timeout /t 1 >nul)
echo Starting TOPS Result Web from %CD% ... the browser opens by itself when it is ready.
python app.py --open
if errorlevel 77 (
  echo Installing the missing packages now, internet needed this once...
  python -m pip install -r requirements.txt
  python app.py --open
)
pause
