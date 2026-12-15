@echo off
setlocal
set "PYTHONUTF8=1"
set "RUNTIME=..\RouteReplay-Next-Runtime"
set "ROUTE_PYTHON=..\RouteReplay-Next-Runtime\versions\0.9.0\runtime\python\python.exe"
if not exist "%RUNTIME%\versions\0.9.0\desktop\launch.py" (
  echo Runtime folder not found: %RUNTIME%
  pause
  exit /b 1
)
if not exist "%ROUTE_PYTHON%" set "ROUTE_PYTHON=python"
"%ROUTE_PYTHON%" -B "%RUNTIME%\versions\0.9.0\desktop\launch.py" --state-dir "%RUNTIME%\data"
if errorlevel 1 pause
