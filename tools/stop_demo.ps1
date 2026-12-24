# 停止今晚的小组体验演示服务（只停 8800 端口，不影响正式库与服务）
# 用法：powershell -ExecutionPolicy Bypass -File tools\stop_demo.ps1
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root "reports\logs\demo_server.pid"
$stopped = $false

if (Test-Path $pidFile) {
  $procId = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
  if ($procId -and (Get-Process -Id $procId -ErrorAction SilentlyContinue)) {
    Stop-Process -Id $procId -Force
    $stopped = $true
  }
  Remove-Item $pidFile -ErrorAction SilentlyContinue
}

# 兜底：按监听端口停止（只针对 8800）
$conn = Get-NetTCPConnection -State Listen -LocalPort 8800 -ErrorAction SilentlyContinue
if ($conn) {
  $conn | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
  $stopped = $true
}

if ($stopped) {
  Write-Host "已停止 8800 上的演示服务。正式服务（8765）与正式数据库未受影响。"
} else {
  Write-Host "8800 上没有运行中的演示服务。"
}
