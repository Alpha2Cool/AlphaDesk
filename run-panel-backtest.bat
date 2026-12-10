@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo.
echo  ============================================
echo   AlphaDesk  -  Panel Strategy Report
echo   Building backtest report, please wait ...
echo  ============================================
echo.

set "PY=python"
where py >nul 2>nul && set "PY=py -3"

%PY% panel_report.py
if errorlevel 1 (
    echo.
    echo   [ERROR] Failed. Make sure Python 3 is installed and on PATH.
    echo.
    pause
    exit /b 1
)

echo.
echo   Done. The report should be open in your browser.
echo   File: reports\panel_report.html
echo.
ping -n 4 127.0.0.1 >nul