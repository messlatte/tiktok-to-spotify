@echo off
rem Runs the tool from wherever this folder is:  .\tiktok-to-spotify.cmd <command>   (see README.md)
rem No parenthesised block around %*: a path like "Downloads (1)\user_data.json" would end it early.
setlocal
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
where py >nul 2>nul
if errorlevel 1 goto plain
py -3 -m tiktok_to_spotify %*
exit /b %errorlevel%
:plain
python -m tiktok_to_spotify %*
exit /b %errorlevel%
