@echo off
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"
if exist "%~dp0runtime\python\python.exe" goto portable
if exist "..\RouteReplay\versions\0.8.10\desktop\launch.py" if exist "..\RouteReplay\Start.cmd" goto installed
echo Portable Python is missing. Extract the complete ZIP first.
pause
exit /b 1
:installed
call "..\RouteReplay\Start.cmd"
exit /b %errorlevel%
:portable
"%~dp0runtime\python\python.exe" -B "%~dp0desktop\launch.py"
if errorlevel 1 pause
