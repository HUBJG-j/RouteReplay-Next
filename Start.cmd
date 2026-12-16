@echo off
setlocal
set "PYTHONUTF8=1"
set "ROOT=%~dp0"
set "RUNTIME=%~dp0..\RouteReplay-Next-Runtime"
if not exist "%RUNTIME%\versions\1.0.0\desktop\launch.py" set "RUNTIME=..\RouteReplay-Next-Runtime"
set "ROUTE_PYTHON=%RUNTIME%\versions\1.0.0\runtime\python\python.exe"
if not exist "%ROUTE_PYTHON%" set "ROUTE_PYTHON=python"
"%ROUTE_PYTHON%" -B "%RUNTIME%\versions\1.0.0\desktop\launch.py" --state-dir "%RUNTIME%\data"
if errorlevel 1 pause
