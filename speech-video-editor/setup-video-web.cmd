@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
py -3.12 "%~dp0video_web_windows.py" setup
set "VIDEO_EXIT=%ERRORLEVEL%"
pause
exit /b %VIDEO_EXIT%
