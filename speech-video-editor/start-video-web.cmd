@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
py -3.12 "%~dp0video_web_windows.py" start
set "VIDEO_EXIT=%ERRORLEVEL%"
if not "%VIDEO_EXIT%"=="0" pause
exit /b %VIDEO_EXIT%
