@echo off
title GoldTrader2 - Starting...

:: Chuyển đến thư mục script
cd /d "%~dp0"

:: Kiểm tra Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python khong duoc cai dat hoac khong nam trong PATH
    pause
    exit /b 1
)

:: Kiểm tra venv
if exist ".venv\Scripts\activate.bat" (
    echo [INFO] Activating virtual environment...
    @REM call .venv\Scripts\activate.bat
)

echo.
echo ============================================================
echo            GOLDTRADER2 - SAFE WINDOWS WRAPPER
echo ============================================================
echo.
echo [TIP] Script nay se tu dong:
echo   - Tat Quick Edit Mode de tranh console bi freeze
echo   - Tu dong restart neu bot bi crash/treo
echo   - Theo doi bot va canh bao khi co van de
echo.
echo [IMPORTANT] De TAT QUICK EDIT thu cong:
echo   1. Click chuot phai vao Title Bar cua console
echo   2. Chon "Properties"
echo   3. Bo chon "Quick Edit Mode"
echo   4. Chon OK
echo.

:: Chạy wrapper
python run_bot.py

echo.
echo [INFO] Bot da dung.
pause
