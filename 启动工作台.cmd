@echo off
cd /d "%~dp0"
python server.py --port 8765 --open
if errorlevel 1 pause
