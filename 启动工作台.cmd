@echo off
chcp 65001 >nul
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if "%~1"=="" (
  "%PS%" -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" -Port 8776
) else (
  "%PS%" -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
)
echo.
echo 服务已退出，按任意键关闭窗口。
pause >nul