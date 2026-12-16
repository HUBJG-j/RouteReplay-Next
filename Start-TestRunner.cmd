@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
if not defined ROUTE_PYTHON set "ROUTE_PYTHON=%~dp0..\RouteReplay-Next-Runtime\versions\0.9.0\runtime\python\python.exe"
if not exist "%ROUTE_PYTHON%" set "ROUTE_PYTHON=python"
"%ROUTE_PYTHON%" -B "%~dp0tools\user-session-runner.py" %*
if errorlevel 1 pause
