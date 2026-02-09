# init-docker.ps1 - 一次性初始化腳本

$ErrorActionPreference = "Stop"

# Windows 相容：docker-compose.yml 需要 HOME 變數
if (-not $env:HOME) { $env:HOME = $env:USERPROFILE }

Write-Host "=== Claude Code Docker 環境初始化 ===" -ForegroundColor Cyan

# 1. Clone Skills repo (如果不存在)
$skillsPath = ".\skills-repo"
if (-not (Test-Path $skillsPath)) {
    Write-Host "Cloning Skills repo..."
    git clone https://github.com/cathaylife-kh-cloud-team/tool-spring-boot-code-ai-plugin.git $skillsPath
}

# 2. Build Docker image
Write-Host "Building Docker image..."
docker-compose build

# 3. 啟動 container
Write-Host "Starting container..."
docker-compose up -d

# 4. 完成提示
Write-Host ""
Write-Host "=== 初始化完成 ===" -ForegroundColor Green
Write-Host "Claude Code 認證已透過掛載 host 的 ~/.claude.json 處理，無需手動登入。"
