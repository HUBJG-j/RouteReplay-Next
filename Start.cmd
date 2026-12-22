@echo off
setlocal
set "PYTHONUTF8=1"
set "ROOT=%~dp0"
set "RUNTIME=%~dp0..\RouteReplay-Next-Runtime"
if defined ROUTEREPLAY_RUNTIME set "RUNTIME=%ROUTEREPLAY_RUNTIME%"
set "VERDIR=%RUNTIME%\versions\1.1.0"
if not exist "%VERDIR%\desktop\launch.py" set "VERDIR=%RUNTIME%\versions\0.9.0"
set "ROUTE_PYTHON=%VERDIR%\runtime\python\python.exe"
if not exist "%ROUTE_PYTHON%" set "ROUTE_PYTHON=python"
"%ROUTE_PYTHON%" -B "%VERDIR%\desktop\launch.py" --state-dir "%RUNTIME%\data"
if errorlevel 1 pause
