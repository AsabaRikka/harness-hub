$ErrorActionPreference = 'Stop'
$HubRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $HubRoot

Write-Host "====================================================================" -ForegroundColor Cyan
Write-Host "  Harness Hub - Antigravity 侧边栏离线全量对账同步工具" -ForegroundColor Cyan
Write-Host "====================================================================" -ForegroundColor Cyan
Write-Host ""

try {
    $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessName -match '^(Antigravity|language_server)'
    })
    if ($running.Count -gt 0) {
        $names = ($running.ProcessName | Select-Object -Unique) -join ', '
        Write-Host "[!] 检测到 Antigravity 相关进程仍在运行: $names (共 $($running.Count) 个)" -ForegroundColor Yellow
        $ans = Read-Host "是否现在关闭这些进程并执行侧边栏同步? (Y/N)"
        if ($ans -match '^[Yy]$') {
            $running | Stop-Process -Force -ErrorAction SilentlyContinue
            Write-Host "已结束进程，等待 2 秒释放文件锁..." -ForegroundColor Yellow
            Start-Sleep -Seconds 2
        } else {
            Write-Host "已取消。请先完全退出 Antigravity（含托盘图标）后再运行。" -ForegroundColor Gray
            exit 1
        }
    }

    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pyCmd) {
        throw "未在 PATH 中找到 python，请确认已安装 Python 3。"
    }

    $ErrorActionPreference = 'Continue'
    & $pyCmd.Source (Join-Path $HubRoot 'harness_hub\ag_offline_reconcile.py')
    $exitCode = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'

    Write-Host ""
    if ($exitCode -ne 0) {
        Write-Host "[FAILED] 同步未完成，退出码: $exitCode" -ForegroundColor Red
    } else {
        Write-Host "[DONE] 同步完成！现在可以重新打开 Antigravity 了。" -ForegroundColor Green
    }
} catch {
    Write-Host ""
    Write-Host "[ERROR] 执行失败: $($_.Exception.Message)" -ForegroundColor Red
} finally {
    Write-Host ""
    [void](Read-Host "按回车键关闭窗口")
}
