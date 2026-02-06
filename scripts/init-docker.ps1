# init-docker.ps1 - 一次性初始化腳本

$ErrorActionPreference = "Stop"

Write-Host "=== Claude Code Docker 環境初始化 ===" -ForegroundColor Cyan

# 1. Clone Skills repo (如果不存在)
$skillsPath = ".\skills-repo"
if (-not (Test-Path $skillsPath)) {
    Write-Host "Cloning Skills repo..."
    git clone https://github.com/pnetwork/claude-code-skills.git $skillsPath
}

# 2. Build Docker image
Write-Host "Building Docker image..."
docker-compose build

# 3. 啟動 container
Write-Host "Starting container..."
docker-compose up -d

# 4. 引導使用者設定 Claude Code
Write-Host ""
Write-Host "=== 請手動完成 Claude Code 設定 ===" -ForegroundColor Yellow
Write-Host "執行以下命令進入 container 並登入:"
Write-Host ""
Write-Host "  docker exec -it claude-worker bash" -ForegroundColor Green
Write-Host "  claude login" -ForegroundColor Green
Write-Host ""
Write-Host "完成後，認證資料將持久化，之後無需再次登入。"
