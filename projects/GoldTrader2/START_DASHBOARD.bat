@echo off
echo ========================================
echo   GoldTrader2 Dashboard - Quick Start
echo ========================================
echo.

cd dashboard

echo [1/3] Checking Node.js...
node --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js not found!
    echo Please install Node.js from: https://nodejs.org/
    pause
    exit /b 1
)
echo [OK] Node.js installed

echo.
echo [2/3] Checking dependencies...
if not exist "node_modules" (
    echo [INFO] Installing dependencies... (this may take 1-2 minutes)
    call npm install
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies
        pause
        exit /b 1
    )
    echo [OK] Dependencies installed
) else (
    echo [OK] Dependencies already installed
)

echo.
echo [3/3] Starting dashboard...
echo ========================================
echo   Dashboard will open at:
echo   http://localhost:3000
echo.
echo   Press Ctrl+C to stop
echo ========================================
echo.

call npm run dev
