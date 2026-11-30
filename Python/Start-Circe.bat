@echo off
cd /d "%~dp0"
set "CIRCE_OBSIDIAN_VAULT=C:/CirceVault"
python "%~dp0circe_bridge.py"
pause
