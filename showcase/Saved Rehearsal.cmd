@echo off
setlocal
call "%~dp0Start Demo.cmd" --saved %*
set "RESULT=%errorlevel%"
if "%~1"=="" pause
exit /b %RESULT%
