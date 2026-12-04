@echo off
setlocal
pushd "%~dp0" || exit /b 1
python -m PyInstaller --noconfirm --distpath dist --workpath build ControlPanel\CirceControlPanel.spec
set "result=%errorlevel%"
if "%result%"=="0" echo Built "%CD%\dist\Circe Control Panel.exe"
popd
exit /b %result%
