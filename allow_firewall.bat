@echo off
title Allow TOPS Result Web through Windows Firewall
net session >nul 2>&1
if errorlevel 1 (
  echo Please right-click this file and choose "Run as administrator".
  pause
  exit /b 1
)
netsh advfirewall firewall delete rule name="TOPS Result Web" >nul 2>&1
netsh advfirewall firewall add rule name="TOPS Result Web" dir=in action=allow protocol=TCP localport=5000 profile=any
echo.
echo Done. Phones and PCs on the same WiFi/LAN can now reach port 5000 on this PC.
pause
