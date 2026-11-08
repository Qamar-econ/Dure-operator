@echo off
REM Dure demo launcher for Windows. Double-click this file.
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Install Python 3.12 from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" on the first screen, then run this file again.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up Dure. This takes 1-2 minutes...
  py -3 -m venv .venv
  if errorlevel 1 ( echo Could not create the Python environment. & pause & exit /b 1 )
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-core.txt
  if errorlevel 1 ( echo Installing packages failed. Check the internet connection and try again. & rmdir /s /q .venv & pause & exit /b 1 )
)
echo Starting the Dure demo. Your browser will open. Keep this window open; close it to stop Dure.
".venv\Scripts\python.exe" -m dure --demo --no-window
pause
