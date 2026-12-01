@echo off
REM ============================================================
REM  Parser2GIS Contacts - CHECK
REM  Проверяет Backend, туннель и окружение.
REM  Код возврата: 0 - все работает, 1 - есть проблема.
REM ============================================================
setlocal
chcp 65001 >nul
title Parser2GIS Contacts - CHECK

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0check_parser.ps1"
set "EXITCODE=%ERRORLEVEL%"

echo.
pause
exit /b %EXITCODE%
