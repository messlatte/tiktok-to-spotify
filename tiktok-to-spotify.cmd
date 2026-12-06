@echo off
rem Runs the tool from wherever this folder is:  tiktok-to-spotify <command>   (see README.md)
setlocal
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
where py >nul 2>nul
if %errorlevel%==0 (py -3 -m tiktok_to_spotify %*) else (python -m tiktok_to_spotify %*)
exit /b %errorlevel%
