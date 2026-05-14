@echo off
echo ============================================================
echo     GOLD TRADER BOT - STARTUP SCRIPT
echo ============================================================
echo.
echo Starting all bots in separate windows...
echo.

:: Start ADX Optimizer in background
echo [1] Starting ADX Optimizer Bot...
start "ADX Optimizer" cmd /k "cd /d %~dp0 && python adx_optimizer.py"

:: Wait 5 seconds for optimizer to initialize
timeout /t 5 /nobreak > nul

:: Start Main Trading Bot
echo [2] Starting Main Trading Bot...
start "Main Bot" cmd /k "cd /d %~dp0 && python main.py"

echo.
echo ============================================================
echo All bots started successfully!
echo.
echo Running bots:
echo   - ADX Optimizer (continuous mode - updates every 60 min)
echo   - Main Trading Bot
echo.
echo To stop: Close each window or press Ctrl+C
echo ============================================================
pause
