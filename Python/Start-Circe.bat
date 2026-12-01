@echo off
setlocal
cd /d "%~dp0"
python "%~dp0circe_bridge.py"
set "CIRCE_EXIT=%errorlevel%"
pause
exit /b %CIRCE_EXIT%
