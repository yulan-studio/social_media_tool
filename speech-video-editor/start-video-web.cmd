@echo off
powershell -NoProfile -File "%~dp0video-web-windows.ps1"
if errorlevel 1 pause
