# run-task.ps1 - 執行任務腳本
param(
    [Parameter(Mandatory=$true)]
    [string]$WorkItemId,

    [Parameter(Mandatory=$true)]
    [string]$Repo,

    [string]$Prompt = "請根據 /workspace/specs 中的規格，在 /workspace/repo 中實作程式碼。參考 /workspace/skills 中的範例。"
)

$ErrorActionPreference = "Stop"

# 1. 更新 Skills repo
Write-Host "=== 更新 Skills repo ===" -ForegroundColor Cyan
Push-Location ".\skills-repo"
git pull --ff-only
Pop-Location

# 2. 執行 start_task.py 準備任務環境
Write-Host "=== 準備任務環境 ===" -ForegroundColor Cyan
python start_task.py $WorkItemId --repo $Repo

# 3. 設定 mount 路徑
$taskDir = ".\test-output1\work-item-$WorkItemId"
$env:SPECS_PATH = "$taskDir\specs"
$env:REPO_PATH = "$taskDir\repo"
$env:SKILLS_PATH = ".\skills-repo"
$env:WORK_ITEM_ID = $WorkItemId

# 4. 重新啟動 container 以套用新的 mount
Write-Host "=== 重新載入 Docker volumes ===" -ForegroundColor Cyan
docker-compose down
docker-compose up -d

# 5. 執行 Claude Code (非互動模式)
Write-Host "=== 執行 Claude Code ===" -ForegroundColor Cyan
docker exec claude-worker claude --print "$Prompt"

Write-Host "=== 任務完成 ===" -ForegroundColor Green
