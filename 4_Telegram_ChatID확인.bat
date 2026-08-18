@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 telegram_sender.py setup
) else (
  python telegram_sender.py setup
)
echo.
pause
