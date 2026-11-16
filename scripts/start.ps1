param([int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { throw '未找到项目 Python 环境。' }
$client = New-Object System.Net.Sockets.TcpClient
try { $client.Connect('127.0.0.1', $Port); $occupied = $true } catch { $occupied = $false } finally { $client.Dispose() }
if ($occupied) { throw "端口 $Port 已有服务在监听。请先关闭它，或用 -Port 指定其它端口。" }
Write-Host "围串标识别本地工作台：http://127.0.0.1:$Port"
& $pythonPath -m uvicorn backend.main:app --host 127.0.0.1 --port $Port