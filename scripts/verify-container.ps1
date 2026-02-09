# verify-container.ps1 - 驗證容器 mount、認證與工具狀態
$ErrorActionPreference = "Stop"

Write-Host "=== 驗證 Docker 容器狀態 ===" -ForegroundColor Cyan

# 確認容器運行中
$running = docker ps --filter "name=claude-worker" --format "{{.Names}}" 2>$null
if (-not $running) {
    Write-Host "ERROR: 容器 claude-worker 未運行" -ForegroundColor Red
    exit 1
}

docker exec claude-worker bash -c @"
echo '=== Mount 檢查 ==='
echo 'specs:' && ls /workspace/specs/
echo 'repo:'  && ls /workspace/repo/
echo 'skills:' && ls /workspace/skills/
echo 'credentials:' && (test -f /home/coder/.claude/.credentials.json && echo 'OK' || echo 'MISSING')
echo ''
echo '=== 認證檢查 ==='
echo 'GH_TOKEN:' && (test -n "\$GH_TOKEN" && echo 'SET' || echo 'MISSING')
echo 'Claude auth:' && (test -f /home/coder/.claude/.credentials.json && echo 'OAuth OK' || echo 'NO AUTH')
echo ''
echo '=== 工具檢查 ==='
claude --version
gh --version | head -1
git --version
java -version 2>&1 | head -1
mvn --version 2>&1 | head -1
"@

Write-Host ""
Write-Host "=== 驗證完成 ===" -ForegroundColor Green
