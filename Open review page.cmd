@echo off
rem Double-click: opens the review page (starts its server in the background if needed).
call "%~dp0tiktok-to-spotify.cmd" review
if errorlevel 1 pause
