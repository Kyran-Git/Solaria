@echo off
setlocal
title Solaria Classroom Launcher
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start-Solaria.ps1" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo Solaria exited with code %EXIT_CODE%. Press any key to close.
    pause >nul
)
exit /b %EXIT_CODE%
