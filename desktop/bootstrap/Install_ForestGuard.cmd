@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" "%~dp0fg_install.pyw"
  exit /b 0
)
py -3.12 -c "import tkinter" >nul 2>&1
if errorlevel 1 (
  echo Python 3.12 with Tkinter is needed for the initial setup.
  echo Install it from python.org, then double-click this installer again.
  pause
  exit /b 1
)
start "" pyw -3.12 "%~dp0fg_install.pyw"
