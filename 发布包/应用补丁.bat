@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Users\axmls\.workbuddy\binaries\python\envs\hanhua\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "应用补丁.py"
echo.
pause
