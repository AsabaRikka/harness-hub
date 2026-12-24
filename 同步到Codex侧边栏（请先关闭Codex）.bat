@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ====================================================================
echo   Harness Hub - Codex 桌面端侧边栏离线对齐工具
echo   (运行前请先彻底关闭 Codex 客户端，避免内存缓存回写)
echo ====================================================================
echo.
python harness_hub\three_way_sync.py --codex-only
echo.
pause
