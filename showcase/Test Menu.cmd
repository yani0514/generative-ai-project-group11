@echo off
setlocal
call "%~dp0Start Demo.cmd" --menu %*
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
