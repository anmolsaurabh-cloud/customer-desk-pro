@echo off
setlocal
cd /d "%~dp0"

echo [1/3] Installing Windows Python dependencies...
python -m pip install --upgrade pip
python -m pip install -r requirements-windows.txt
if errorlevel 1 (
    echo Failed to install dependencies. Make sure Python 3.11+ is installed.
    pause
    exit /b 1
)

echo [2/3] Running test suite...
set QT_QPA_PLATFORM=offscreen
python -m unittest discover -s tests -v
if errorlevel 1 (
    echo Tests failed! Aborting build.
    pause
    exit /b 1
)

echo [3/3] Building standalone CustomerDeskPro.exe...
pyinstaller --noconfirm --clean CustomerDeskPro.spec
if errorlevel 1 (
    echo PyInstaller build failed!
    pause
    exit /b 1
)

echo.
echo SUCCESS! Standalone executable created at:
echo   %~dp0dist\CustomerDeskPro.exe
pause
