@echo off
:: ============================================================
:: START_BOT.bat — GoldTrader5 Windows Launcher
:: Double-click to start bot in DRY_RUN mode.
:: For live trading: change DRY_RUN=true → DRY_RUN=false
:: ============================================================

title GoldTrader5 Bot

:: Change to bot directory
cd /d "%~dp0"

:: Load .env if exists
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
        set "%%a=%%b"
    )
)

:: Override DRY_RUN for safety (remove this line for live trading)
set DRY_RUN=true

echo ============================================================
echo   GoldTrader5 Scalping Bot
echo   Mode: DRY_RUN=%DRY_RUN%
echo   Time: %date% %time%
echo ============================================================
echo.

:: Check Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: Python not found. Install Python 3.10+ and add to PATH.
    pause
    exit /b 1
)

:: Check MT5 package
python -c "import MetaTrader5" >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: MetaTrader5 package not found.
    echo Run: pip install MetaTrader5
    pause
    exit /b 1
)

:: Create required directories
if not exist "logs"   mkdir logs
if not exist "data"   mkdir data
if not exist "models" mkdir models

echo Starting bot with pre-flight checks...
echo (Press Ctrl+C to stop)
echo.

:: Launch
python run_bot.py --yes

:: Exit code handling
if %errorlevel% equ 0 (
    echo.
    echo Bot stopped cleanly.
) else (
    echo.
    echo Bot stopped with error code %errorlevel%.
)

pause
