@echo off
REM ============================================================
REM  Parser2GIS Contacts - STOP
REM  Корректно останавливает Backend и Cloudflare Quick Tunnel.
REM ============================================================
setlocal
chcp 65001 >nul
title Parser2GIS Contacts - STOP

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop_parser.ps1"
set "EXITCODE=%ERRORLEVEL%"

echo.
pause
exit /b %EXITCODE%
