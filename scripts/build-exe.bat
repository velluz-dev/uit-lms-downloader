@echo off
REM Builds "UIT LMS Downloader.exe" in the project folder. Run once; takes about a minute.
REM Publisher: Hein Thu Aung (), UIT Student
cd /d "%~dp0.."
echo.
echo  Building UIT LMS Downloader.exe ...
echo.
where python >nul 2>nul || goto :nopython

python -m pip install --user --upgrade -r requirements.txt pyinstaller pywin32-ctypes || goto :fail

python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "UIT LMS Downloader" ^
  --icon src\uitlms\assets\app_icon.ico ^
  --paths src ^
  --add-data "src\uitlms\assets;assets" ^
  --collect-submodules keyring --copy-metadata keyring ^
  --hidden-import keyring.backends.Windows --hidden-import truststore ^
  --version-file packaging\version_info.txt ^
  main.py || goto :fail

copy /y "dist\UIT LMS Downloader.exe" "UIT LMS Downloader.exe" >nul
rmdir /s /q build 2>nul
rmdir /s /q dist 2>nul
del /q "UIT LMS Downloader.spec" 2>nul

echo.
echo  Done!  Double-click "UIT LMS Downloader.exe" in the project folder.
echo  You can move the .exe anywhere or pin it to the taskbar.
echo.
pause
exit /b 0

:nopython
echo  Python was not found. Install it from https://www.python.org/downloads/
echo  and tick "Add python.exe to PATH" during setup, then run this again.
pause
exit /b 1

:fail
echo.
echo  Build failed. Check the messages above for the error.
pause
exit /b 1
