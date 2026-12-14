@echo off
setlocal
cd /d "%~dp0.."
set "PYTHONUTF8=1"
set "APP_PY=python"
if exist ".venv\Scripts\python.exe" set "APP_PY=.venv\Scripts\python.exe"
"%APP_PY%" -B -u -m showcase %*
set "RESULT=%errorlevel%"
if "%~1"=="" pause
exit /b %RESULT%
