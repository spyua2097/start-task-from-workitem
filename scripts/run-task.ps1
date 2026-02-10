# run-task.ps1 - 執行任務腳本
param(
    [Parameter(Mandatory=$true)]
    [string]$WorkItemId,

    [Parameter(Mandatory=$true)]
    [string]$Repo,

    [string]$Prompt = "請讀取 /workspace/specs 中的 Taskfile（檔名以 TASK- 開頭的 .md 檔），依照其中「具體執行步驟」章節的指示，在 /workspace/repo 中完成所有工作。可參考 /workspace/skills 中的範例。"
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

# 5. 執行 Claude Code (非互動模式，stream-json 輸出)
Write-Host "=== 執行 Claude Code ===" -ForegroundColor Cyan
$logFile = "$taskDir\logs\session-$(Get-Date -Format 'yyyyMMdd-HHmmss').jsonl"

# 確保 Tee-Object 使用 UTF-8 編碼（避免 UTF-16 LE）
$PSDefaultParameterValues['Tee-Object:Encoding'] = 'utf8'
docker exec claude-worker claude --print --verbose --output-format stream-json --dangerously-skip-permissions "$Prompt" | Tee-Object -FilePath $logFile -Encoding utf8

Write-Host "=== 任務完成 ===" -ForegroundColor Green
Write-Host "Session log: $logFile" -ForegroundColor Yellow

# 6. 格式化 Session Log
Write-Host "=== 格式化 Session Log ===" -ForegroundColor Cyan
python scripts/format-session-log.py $logFile
