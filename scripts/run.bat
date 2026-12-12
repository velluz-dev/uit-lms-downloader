@echo off
REM Double-click to open the UIT LMS Downloader (runs from Python, no .exe needed).
cd /d "%~dp0.."
python -c "import requests, keyring, truststore" 2>nul || (
  echo Installing required packages ^(first run only^)...
  python -m pip install --user -r requirements.txt || (
    echo.
    echo Python was not found. Install it from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup.
    pause
    exit /b 1
  )
)
start "" pythonw "%CD%\main.py"
