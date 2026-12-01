@echo off
REM ============================================================
REM  Parser2GIS Contacts - AUTOSTART
REM  Wrapper for the Windows Task Scheduler (logon trigger).
REM  Starts the local Backend and the public tunnel in the background,
REM  and keeps the tunnel alive (free tunnels drop on their own).
REM ============================================================
setlocal
cd /d "%~dp0.."
if not exist "runtime" mkdir "runtime"
powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0start_parser.ps1" -Watch -Detach >> "runtime\autostart.log" 2>&1
exit /b %ERRORLEVEL%
