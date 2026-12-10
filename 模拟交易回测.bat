@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================
echo   AlphaDesk 模拟交易回测（T+1 / T+0）
echo ==========================================
where python >nul 2>nul
if %errorlevel%==0 (
  python sim_trade.py
) else (
  py -3 sim_trade.py
)
if exist "reports\simulation_report.html" start "" "reports\simulation_report.html"
echo.
pause
