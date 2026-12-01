@echo off
REM ============================================================
REM  Parser2GIS Contacts - START
REM  Запускает локальный Backend и Cloudflare Quick Tunnel.
REM  Подробный вывод - в scripts\start_parser.ps1
REM ============================================================
setlocal
chcp 65001 >nul
title Parser2GIS Contacts - START

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_parser.ps1" %*
set "EXITCODE=%ERRORLEVEL%"

echo.
if "%EXITCODE%"=="0" (
    echo Backend and tunnel are running. This window can be closed.
) else (
    echo Startup failed with code %EXITCODE%. See the messages above.
)

echo.
pause
exit /b %EXITCODE%
