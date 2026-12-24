@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ======================================================
echo   Harness Console - 唯一统一前后端入口 (Port 8788)
echo ======================================================
python hub.py serve --port 8788
pause
