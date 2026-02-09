# run-task.ps1 - 執行任務腳本
param(
    [Parameter(Mandatory=$true)]
    [string]$WorkItemId,

    [Parameter(Mandatory=$true)]
    [string]$Repo,

    [string]$Prompt = "請讀取 /workspace/specs 中的 Taskfile（檔名以 TASK- 開頭的 .md 檔），依照其中「具體執行步驟」章節的指示，在 /workspace/repo 中完成所有工作。可參考 /workspace/skills 中的範例。完成後，請在 /workspace/repo 中 commit 所有變更並使用 gh pr create 發送 Pull Request。"
)

$ErrorActionPreference = "Stop"

# Windows 相容：docker-compose.yml 需要 HOME 變數
if (-not $env:HOME) { $env:HOME = $env:USERPROFILE }

# 1. 更新 Skills repo
Write-Host "=== 更新 Skills repo ===" -ForegroundColor Cyan
Push-Location ".\skills-repo"
git pull --ff-only
Pop-Location

# 2. 執行 start_task.py 準備任務環境
Write-Host "=== 準備任務環境 ===" -ForegroundColor Cyan
python run_task.py $WorkItemId --repo $Repo --skip-docker

# 3. 設定 mount 路徑
$taskDir = ".\work-item-$WorkItemId"
$env:SPECS_PATH = "$taskDir\specs"
$env:REPO_PATH = "$taskDir\repo"
$env:LOGS_PATH = "$taskDir\logs"
$env:SKILLS_PATH = ".\skills-repo"
$env:WORK_ITEM_ID = $WorkItemId

# 確保 logs 目錄存在（Docker bind mount 需要 host 目錄先存在）
New-Item -ItemType Directory -Force -Path "$taskDir\logs" | Out-Null

# 4. 重新啟動 container 以套用新的 mount
Write-Host "=== 重新載入 Docker volumes ===" -ForegroundColor Cyan
docker-compose down
docker-compose up -d

# 5. 執行 Claude Code (非互動模式)
Write-Host "=== 執行 Claude Code ===" -ForegroundColor Cyan
docker exec claude-worker claude --print --dangerously-skip-permissions "$Prompt"

Write-Host "=== 任務完成 ===" -ForegroundColor Green
