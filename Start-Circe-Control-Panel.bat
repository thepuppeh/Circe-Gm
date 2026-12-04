@echo off
setlocal
where pythonw.exe >nul 2>nul
if not errorlevel 1 (
    start "" pythonw.exe "%~dp0ControlPanel\circe_panel.pyw"
    exit /b
)
py.exe -3 -c "import tkinter" >nul 2>nul
if not errorlevel 1 (
    start "" pyw.exe -3 "%~dp0ControlPanel\circe_panel.pyw"
    exit /b
)
echo Install Python 3 with Tcl/Tk support, then run this launcher again.
pause
