# 今晚小组体验：启动演示服务（局域网 0.0.0.0:8800，使用 data/demo.db）
# 用法：右键“使用 PowerShell 运行”，或在项目目录执行：
#   powershell -ExecutionPolicy Bypass -File tools\start_demo_lan.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = "C:\Users\Administrator\AppData\Local\Python\pythoncore-3.14-64\python.exe"

$existing = Get-NetTCPConnection -State Listen -LocalPort 8800 -ErrorAction SilentlyContinue
if ($existing) {
  Write-Host "8800 端口已被占用（PID $($existing.OwningProcess)）。如需重启请先运行 tools\stop_demo.ps1" -ForegroundColor Yellow
  exit 0
}

$env:PYTHONIOENCODING = "utf-8"
$env:SUDIAN_DB = Join-Path $root "data\demo.db"          # 演示库，不碰正式库
$env:SUDIAN_DATA_DIR = Join-Path $root "data"
$env:SUDIAN_ADMIN_KEY = "demo-admin-key"                 # 演示专用密钥

$logDir = Join-Path $root "reports\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$outLog = Join-Path $logDir "demo_server.out.log"
$errLog = Join-Path $logDir "demo_server.err.log"
$pidFile = Join-Path $logDir "demo_server.pid"

$proc = Start-Process -FilePath $py `
  -ArgumentList @("run.py", "--host", "0.0.0.0", "--port", "8800") `
  -WorkingDirectory $root -WindowStyle Hidden `
  -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
  -PassThru

$proc.Id | Set-Content -Encoding ascii $pidFile
Start-Sleep -Seconds 2
if ($proc.HasExited) {
  Write-Host "启动失败，请看 $errLog" -ForegroundColor Red
  exit 1
}
Write-Host "演示服务已启动 PID=$($proc.Id)"
Write-Host "本机访问：http://127.0.0.1:8800"
$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
  Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' } |
  Select-Object -ExpandProperty IPAddress -Unique
foreach ($ip in $ips) {
  Write-Host "局域网访问：http://${ip}:8800"
}
