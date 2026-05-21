@echo off
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Please install Python 3, then run this again.
  pause
  exit /b 1
)

python web_logo_app.py
if errorlevel 1 pause
