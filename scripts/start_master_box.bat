@echo off
setlocal
powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_master_box.ps1" %*
exit /b %ERRORLEVEL%
