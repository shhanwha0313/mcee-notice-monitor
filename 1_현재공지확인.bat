@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 notice_checker.py check
) else (
  python notice_checker.py check
)
echo.
pause
