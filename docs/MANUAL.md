# Agentic DevOps Platform — 系統說明書

> **版本**：v0.2 (2026-02-11)
> **語言**：Python 3 / PowerShell / HTML (SPA)
> **平台**：Windows (Host) + Linux (Docker Container)

---

## 目錄

1. [系統概述](#1-系統概述)
2. [架構總覽](#2-架構總覽)
3. [環境需求與安裝](#3-環境需求與安裝)
4. [設定檔說明](#4-設定檔說明)
5. [端到端流程](#5-端到端流程)
6. [CLI 工具 — start_task.py](#6-cli-工具--start_taskpy)
7. [Web Server — server.py](#7-web-server--serverpy)
8. [Web UI — web/index.html](#8-web-ui--webindexhtml)
9. [任務管理引擎 — TaskManager](#9-任務管理引擎--taskmanager)
10. [Docker 容器環境](#10-docker-容器環境)
11. [PowerShell 自動化腳本](#11-powershell-自動化腳本)
12. [Python 模組參考](#12-python-模組參考)
13. [輸出目錄結構](#13-輸出目錄結構)
14. [API 端點參考](#14-api-端點參考)
15. [故障排除](#15-故障排除)

---

## 1. 系統概述

**Agentic DevOps Platform** 是一個自動化開發平台，串接 Azure DevOps (ADO) 工作項目管理與 GitHub 程式碼儲存庫，透過 Docker 容器中的 AI Agent (Claude Code) 自動完成開發任務。

**核心能力：**

- 從 Azure DevOps 拉取 User Story / Task / Bug 作為任務規格
- 自動 Clone GitHub Repo、建立 Feature Branch
- 在隔離的 Docker 容器中啟動 Claude Code 執行開發工作
- AI Agent 自主閱讀程式碼、修改檔案、執行測試、建立 Git Commit
- 自動透過 GitHub CLI 發送 Pull Request
- Web UI 即時監控任務狀態、Pipeline 進度、Terminal Log、檔案變更

---

## 2. 架構總覽

### 2.1 簡化架構圖

```
┌──────────────┐                           ┌──────────────┐
│ Azure DevOps │  ◄── REST API v7.0 ────   │   GitHub     │
│ (Work Items) │       (PAT 認證)           │ (Repos / PR) │
└──────┬───────┘                           └──────┬───────┘
       │ ① 取得 Story Card                        │ ③ Clone + Feature Branch
       │ ② 下載附件                                │ ⑦ Push + PR
       │                                          │
┌──────▼──────────────────────────────────────────▼───────┐
│                    Host (Windows)                        │
│                                                         │
│  ┌─────────────┐    ┌──────────────┐    ┌────────────┐  │
│  │start_task.py│───►│ work-item-*/ │◄───│ server.py  │  │
│  │ (CLI 準備)  │    │  specs/      │    │ (Flask API)│  │
│  └─────────────┘    │  repo/       │    └─────┬──────┘  │
│                     │  logs/       │          │         │
│                     └──────┬───────┘    ┌─────▼──────┐  │
│                            │            │web/index.  │  │
│                            │            │html (SPA)  │  │
│  ┌─────────────────────────▼─────┐      └────────────┘  │
│  │  Docker Container             │                      │
│  │  (claude-worker)              │                      │
│  │                               │                      │
│  │  ④ 讀取 specs                 │                      │
│  │  ⑤ Claude Code 開發           │                      │
│  │  ⑥ 執行測試 + Commit          │                      │
│  │  ⑦ gh pr create               │                      │
│  └───────────────────────────────┘                      │
└─────────────────────────────────────────────────────────┘
```

### 2.2 端到端完整架構圖

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    Agentic DevOps Platform 架構圖                       │
└─────────────────────────────────────────────────────────────────────────┘

┌──────────────┐       WIQL Query        ┌──────────────────┐
│ Azure DevOps │ ◄──── REST API v7.0 ──── │  ado_client.py   │
│              │       (PAT 認證)         │  AzureDevOpsClient│
│  ┌────────┐  │                          └────────┬─────────┘
│  │Story   │  │  ① 取得 Work Item                 │
│  │Task    │  │     + Parent + 附件               │
│  │Bug     │  │                                    │
│  └────────┘  │                                    │
└──────────────┘                                    │
                                                    │
┌──────────────┐                           ┌────────▼─────────┐
│   GitHub     │ ◄──── git clone ───────── │  start_task.py   │
│              │       + feature branch    │  (CLI 進入點)     │
│  ┌────────┐  │                           │                   │
│  │  Repo  │  │                           │ ② 產生 specs/     │
│  └────────┘  │                           │ ③ Clone repo      │
│              │                           │ ④ 建 feature branch│
└──────┬───────┘                           └────────┬──────────┘
       │                                            │
       │                                            │ 輸出
       │                                            ▼
       │                                   ┌─────────────────┐
       │                                   │  work-item-<id>/│
       │                                   │  ├── specs/     │
       │                                   │  │   ├── _work-item-info.md
       │                                   │  │   └── *.md / *.pdf
       │                                   │  ├── repo/      │
       │                                   │  │   └── (cloned repo)
       │                                   │  └── logs/      │
       │                                   │      ├── dispatch.log
       │                                   │      └── session-*.jsonl
       │                                   └────────┬────────┘
       │                                            │
═══════╪════════════════════════════════════════════╪══════════════════════
 Web UI│& API 層                                    │
═══════╪════════════════════════════════════════════╪══════════════════════
       │                                            │
       │   ┌────────────────────────────────────────▼───────────────────┐
       │   │  server.py (Flask :5000)                                   │
       │   │                                                            │
       │   │  GET  /api/ado/stories      ← WIQL 查詢 ADO Story 清單    │
       │   │  GET  /api/tasks            ← 掃描 work-item-*/ 目錄      │
       │   │  POST /api/tasks            ← 派發任務 (dispatch)          │
       │   │  GET  /api/tasks/<id>       ← 任務詳情                     │
       │   │  GET  /api/tasks/<id>/logs  ← Session JSONL 事件          │
       │   │  GET  /api/tasks/<id>/files ← git diff 檔案變更           │
       │   │  GET  /api/tasks/<id>/pipeline ← Pipeline 步驟推斷        │
       │   │                                                            │
       │   │  task_manager.py (TaskManager)                             │
       │   │  ├── list_tasks()       掃描目錄推斷狀態                    │
       │   │  ├── dispatch_task()    背景 Thread 執行完整流程            │
       │   │  ├── query_ado_stories() WIQL 查詢                        │
       │   │  └── get_pipeline_steps() 從 JSONL 推斷進度               │
       │   └───────────────────────────────┬────────────────────────────┘
       │                                   │
       │          ┌────────────────────────┐│
       │          │  web/index.html (SPA)  ││
       │          │                        ││
       │          │  Views:                ││
       │          │  ├── Story 佇列        ││   每 5 秒
       │          │  ├── 執行紀錄          ││◄── Polling
       │          │  └── 容器狀態          ││   /api/tasks
       │          │                        ││
       │          │  Panel:                ││
       │          │  ├── Pipeline 步驟     ││
       │          │  ├── Terminal (JSONL)  ││
       │          │  └── 檔案變更          ││
       │          └────────────────────────┘│
       │                                   │
═══════╪═══════════════════════════════════╪═══════════════════════════════
 Docker│容器層                              │ dispatch_task() 背景 Thread
═══════╪═══════════════════════════════════╪═══════════════════════════════
       │                                   │
       │                          ┌────────▼──────────────────────────┐
       │                          │  dispatch_task() 流程：            │
       │                          │                                    │
       │                          │  Step 1: python start_task.py      │
       │                          │          → 準備 specs/ + repo/     │
       │                          │                                    │
       │                          │  Step 2: docker-compose down       │
       │                          │  Step 3: docker-compose up -d      │
       │                          │          (動態 Volume Mounts)       │
       │                          │                                    │
       │                          │  Step 4: 等待容器就緒 (10次重試)   │
       │                          │                                    │
       │                          │  Step 5: docker exec claude-worker │
       │                          │          claude --print             │
       │                          │          --output-format stream-json│
       │                          │          → session-*.jsonl          │
       │                          └────────┬──────────────────────────┘
       │                                   │
       │    ┌──────────────────────────────▼──────────────────────────┐
       │    │  Docker Container: claude-worker                        │
       │    │  (node:22-bookworm + Java 17 + Maven + Git + gh)       │
       │    │                                                         │
       │    │  entrypoint.sh:                                         │
       │    │  ├── Symlink skills/.claude → ~/.claude/                │
       │    │  ├── 驗證 Claude Code 認證 (OAuth credentials)          │
       │    │  ├── 驗證 GH_TOKEN                                     │
       │    │  ├── git config (user: Claude Code)                     │
       │    │  └── gh auth setup-git                                  │
       │    │                                                         │
       │    │  Volume Mounts:                                         │
       │    │  ├── /workspace/specs   ← specs/         (RO)          │
       │    │  ├── /workspace/repo    ← repo/          (RW)          │
       │    │  ├── /workspace/skills  ← skills-repo/   (RO)          │
       │    │  └── ~/.claude/.credentials.json          (RO)          │
       │    │                                                         │
       │    │  ┌───────────────────────────────────────────────┐      │
       │    │  │  Claude Code (AI Agent)                       │      │
       │    │  │                                               │      │
       │    │  │  1. 讀取 /workspace/specs (任務規格)          │      │
       │    │  │  2. 參考 /workspace/skills (開發模式)         │      │
       │    │  │  3. 在 /workspace/repo 中開發                 │      │
       │    │  │     ├── 閱讀程式碼                             │      │
       │    │  │     ├── 撰寫 / 修改檔案                       │      │
       │    │  │     ├── 執行測試 (mvn test etc.)              │      │
       │    │  │     └── git commit                            │      │
       │    │  │  4. gh pr create → 發送 Pull Request          │──────┼──► GitHub PR
       │    │  │                                               │      │
       │    │  │  Output: stream-json → session-*.jsonl        │      │
       │    │  └───────────────────────────────────────────────┘      │
       │    └─────────────────────────────────────────────────────────┘
       │
       ▼
┌──────────────┐
│   GitHub     │
│  Pull Request│
│  (feature/   │
│   <id>-slug) │
└──────────────┘
```

### 2.3 流程摘要

| 階段 | 元件 | 動作 |
|------|------|------|
| **1. 選取任務** | Web UI → ADO REST API | WIQL 查詢 Story/Task/Bug 清單 |
| **2. 準備環境** | `start_task.py` | 取得 Work Item + Parent → 產生 `specs/` → Clone repo → 建 feature branch |
| **3. 啟動容器** | `docker-compose` | 動態掛載 specs(RO)、repo(RW)、skills(RO)、logs(RW)、credentials(RO) |
| **4. AI 開發** | Container 內 Claude Code | 讀取 specs → 參考 skills → 開發 + 測試 → git commit |
| **5. 發送 PR** | Container 內 `gh pr create` | 透過 GH_TOKEN 認證，將 feature branch 推送並建立 PR |
| **6. 監控** | Web UI (Polling 5s) | Pipeline 步驟、Terminal 即時 log、檔案變更、執行紀錄 |

### 元件對照表

| 元件 | 檔案 | 職責 |
|------|------|------|
| CLI 工具 | `start_task.py` | 從 ADO 取得 Work Item → 生成 specs → Clone repo |
| Web Server | `server.py` | Flask API (port 5000)，提供 REST 端點 |
| Web UI | `web/index.html` | SPA 前端，任務監控與派發 |
| 任務引擎 | `src/task_manager.py` | 狀態推斷、背景 dispatch、JSONL 解析 |
| ADO 客戶端 | `src/ado_client.py` | Azure DevOps REST API v7.0 封裝 |
| Git 操作 | `src/git_client.py` | Clone、建立 Feature Branch |
| 規格生成 | `src/spec_generator.py` | 產生 `_work-item-info.md` |
| 工具函數 | `src/utils.py` | HTML→文字、Slugify |
| 資料模型 | `src/models.py` | Config / WorkItem / Attachment / ParentInfo |
| Docker 映像 | `docker/Dockerfile` | Node 22 + Java 17 + Maven + Git + gh + Claude Code |
| 容器初始化 | `docker/entrypoint.sh` | Skills 連結、認證檢查、Git 設定 |
| 初始化腳本 | `scripts/init-docker.ps1` | 首次環境設定 |
| 執行腳本 | `scripts/run-task.ps1` | 完整任務流程（Host 端） |
| Log 格式化 | `scripts/format-session-log.py` | JSONL → Markdown 報告 |

---

## 3. 環境需求與安裝

### 3.1 前置需求

| 軟體 | 版本 | 用途 |
|------|------|------|
| Python | 3.10+ | CLI 工具、Web Server |
| Docker Desktop | Latest | 執行 Claude Code 容器 |
| Git | 2.x+ | Repo 操作 |
| PowerShell | 5.1+ / 7+ | 自動化腳本 |

### 3.2 安裝步驟

```bash
# 1. Clone 本專案
git clone <repository-url>
cd start-task-from-workitem

# 2. 安裝 Python 相依套件
pip install -r requirements.txt
```

**requirements.txt 內容：**
```
requests>=2.31.0
python-dotenv>=1.0.0
flask>=3.0.0
```

### 3.3 首次 Docker 環境初始化

```powershell
.\scripts\init-docker.ps1
```

此腳本執行：
1. Clone Skills Repo（`tool-spring-boot-code-ai-plugin`）至 `./skills-repo`
2. `docker-compose build` 建置映像
3. `docker-compose up -d` 啟動容器

---

## 4. 設定檔說明

### 4.1 `.env`

複製 `.env.example` 為 `.env` 並填入：

```ini
# Azure DevOps（必要）
AZURE_DEVOPS_PAT=<your-personal-access-token>
AZURE_DEVOPS_ORG=<organization-name>
AZURE_DEVOPS_PROJECT=<project-name>

# GitHub（容器內 gh CLI 使用）
GH_TOKEN=<github-personal-access-token>

# Claude Code 認證（Windows 路徑，用於 Docker volume mount）
CLAUDE_CREDENTIALS_PATH=C:\Users\<username>\.claude\.credentials.json
```

| 變數 | 必要 | 說明 |
|------|------|------|
| `AZURE_DEVOPS_PAT` | Yes | ADO Personal Access Token，需 Work Items (Read) 權限 |
| `AZURE_DEVOPS_ORG` | Yes | ADO 組織名稱（或完整 URL） |
| `AZURE_DEVOPS_PROJECT` | Yes | ADO 專案名稱 |
| `GH_TOKEN` | Yes | GitHub PAT，需 repo 權限（push / PR） |
| `CLAUDE_CREDENTIALS_PATH` | Yes | Host 上 Claude Code OAuth 憑證路徑 |

### 4.2 `docker-compose.yml`

```yaml
services:
  claude-worker:
    image: claude-code-worker:latest
    container_name: claude-worker
    volumes:
      - ${CLAUDE_CREDENTIALS_PATH}:/home/coder/.claude/.credentials.json:ro
      - ${SKILLS_PATH:-./skills-repo}:/workspace/skills:ro
      - ${SPECS_PATH:-./work-item-*/specs}:/workspace/specs:ro
      - ${REPO_PATH:-./work-item-*/repo}:/workspace/repo:rw
      - ${LOGS_PATH:-./work-item-*/logs}:/home/coder/.claude/projects:rw
    environment:
      - WORK_ITEM_ID=${WORK_ITEM_ID:-}
      - GH_TOKEN=${GH_TOKEN:-}
    working_dir: /workspace
```

**Volume Mount 對照：**

| 容器路徑 | Host 路徑 | 權限 | 用途 |
|----------|-----------|------|------|
| `/home/coder/.claude/.credentials.json` | `CLAUDE_CREDENTIALS_PATH` | RO | Claude Code OAuth 憑證 |
| `/workspace/skills` | `./skills-repo` | RO | 開發技能模板 |
| `/workspace/specs` | `./work-item-<id>/specs` | RO | 任務規格（Work Item） |
| `/workspace/repo` | `./work-item-<id>/repo` | RW | Git 工作目錄 |
| `/home/coder/.claude/projects` | `./work-item-<id>/logs` | RW | Session Log 輸出 |

---

## 5. 端到端流程

### 5.1 方式一：Web UI 派發（推薦）

```
啟動 Server → 開啟瀏覽器 → 選取 Story → 填入 Repo URL → 派發 → 即時監控
```

```bash
python server.py
# 瀏覽器開啟 http://localhost:5000
```

**Web UI 派發流程：**

1. 左側 Sidebar 點選「Story 佇列」
2. 點選「開始任務」按鈕 → 開啟派發 Modal
3. 從 ADO 清單選取 Work Item（或手動輸入 ID）
4. 填入 GitHub Repo URL
5. （選填）自訂 Prompt
6. 點選「派發」

**後台執行流程（`dispatch_task()`）：**

| Step | 動作 | 說明 |
|------|------|------|
| 1 | `python start_task.py <id> --repo <url>` | 取得 ADO Work Item → 生成 specs/ → Clone repo |
| 2 | `docker-compose down` | 停止舊容器 |
| 3 | `docker-compose up -d` | 以新的 Volume Mounts 啟動容器 |
| 4 | 等待容器就緒 | 最多重試 10 次，每次間隔 2 秒 |
| 5 | `docker exec claude-worker claude --print ...` | 啟動 Claude Code AI Agent |

### 5.2 方式二：PowerShell 腳本

```powershell
.\scripts\run-task.ps1 -WorkItemId 114453 -Repo https://github.com/org/repo
```

### 5.3 方式三：CLI 手動執行

```bash
# Step 1: 準備環境
python start_task.py 114453 --repo https://github.com/org/repo

# Step 2: 設定環境變數 + 重啟容器
$env:SPECS_PATH = ".\work-item-114453\specs"
$env:REPO_PATH = ".\work-item-114453\repo"
$env:LOGS_PATH = ".\work-item-114453\logs"
docker-compose down && docker-compose up -d

# Step 3: 執行 Claude Code
docker exec claude-worker claude --print --verbose `
    --output-format stream-json `
    --dangerously-skip-permissions `
    "請讀取 /workspace/specs 中的 Taskfile..."
```

---

## 6. CLI 工具 — start_task.py

### 6.1 用法

```bash
python start_task.py <work-item-id> --repo <github-repo-url> [options]
```

### 6.2 參數

| 參數 | 縮寫 | 必要 | 預設 | 說明 |
|------|------|------|------|------|
| `work_item_id` | — | Yes | — | ADO Work Item ID（數字） |
| `--repo` | `-r` | Yes | — | GitHub Repo URL |
| `--output-dir` | `-o` | No | `.` | 輸出目錄 |
| `--org` | — | No | 環境變數 | ADO 組織名稱 |
| `--project` | `-p` | No | 環境變數 | ADO 專案名稱 |
| `--all-attachments` | — | No | false | 下載所有類型附件（預設僅 .md/.txt/.pdf） |
| `--no-download` | — | No | false | 不下載附件 |
| `--no-clone` | — | No | false | 不 Clone Repo |
| `--branch` | `-b` | No | — | Clone 後切換到指定分支 |
| `--no-feature-branch` | — | No | false | 不建立 Feature Branch |

### 6.3 執行流程

```
[1/4] 取得 Work Item
      ├── ADO REST API → WorkItem 資料
      └── 標題、類型、狀態、Description、AC、Relations

[2/4] 取得 Parent Work Item
      └── 從 relations 找 System.LinkTypes.Hierarchy-Reverse

[3/4] 生成 specs
      ├── _work-item-info.md（結構化 Markdown）
      └── 下載附件（.md / .txt / .pdf）

[4/4] Clone Repo
      ├── git clone <url> work-item-<id>/repo/
      └── git checkout -b feature/<id>-<slug>
```

### 6.4 輸出範例

```
=== Start Task from Work Item #114453 ===

[1/4] 取得 Work Item #114453 ...
  標題：[TASK] Consent-001 Entity 層實作
  類型：Task | 狀態：Active

[2/4] 取得 Parent Work Item ...
  Parent: #114400 [Story] 同意書管理模組

[3/4] 生成 specs ...
  已生成：_work-item-info.md
  找到 1 個附件：
    [v] TASK-consent-001-entity.md

[4/4] Clone GitHub Repo ...
  https://github.com/org/repo
  [v] Clone 完成
  [v] Feature branch: feature/114453-task-consent-001-entity-層實作
```

---

## 7. Web Server — server.py

### 7.1 啟動

```bash
python server.py
# === Agentic DevOps Platform ===
# 啟動 Web Server: http://localhost:5000
# ADO 連線: cfhclouddevops/CSD-HealthAP
```

### 7.2 初始化流程

1. 載入 `.env` 環境變數
2. 建立 `AzureDevOpsClient`（若 PAT / ORG / PROJECT 皆有設定）
3. 建立 `TaskManager` 實例（以專案根目錄為 base_dir）
4. 啟動 Flask App（port 5000, debug mode）

### 7.3 路由對照

詳見 [第 14 節 API 端點參考](#14-api-端點參考)。

---

## 8. Web UI — web/index.html

單頁應用程式（SPA），無前端框架，使用原生 JavaScript。

### 8.1 版面配置

```
┌─────────┬──────────────────────┬──────────────┐
│ Sidebar │    Main Content      │  Right Panel │
│         │                      │              │
│ ┌─────┐ │  Story 佇列          │  Pipeline    │
│ │Stats│ │  / 執行紀錄          │  Terminal    │
│ └─────┘ │  / 容器狀態          │  檔案變更    │
│         │                      │              │
│ Views:  │  ┌──────┐ ┌──────┐  │              │
│ • Story │  │Card 1│ │Card 2│  │              │
│ • 執行  │  └──────┘ └──────┘  │              │
│ • 容器  │                      │              │
└─────────┴──────────────────────┴──────────────┘
```

### 8.2 功能區塊

**左側 Sidebar：**
- 統計摘要（總任務數、執行中、已完成、失敗）
- 導覽項目：Story 佇列、執行紀錄、容器狀態
- 「開始任務」按鈕

**主內容區 — Story 佇列：**
- 以卡片呈現所有任務
- 狀態標籤：`idle` / `queued` / `running` / `done`
- 顯示 Work Item ID、標題、費用、執行時間

**主內容區 — 執行紀錄：**
- 統計摘要（總執行次數、成功數、總費用、平均耗時）
- 歷史清單，依開始時間倒序排列
- 每筆紀錄顯示：ID、狀態、標題、開始時間、費用、耗時、Turns

**右側 Panel — Pipeline：**
- 六個步驟的進度條：讀取 Story Card → 啟動容器 → 載入 Skill → Claude Code 開發 → 執行測試 → 發送 PR
- 狀態：`pending` / `running` / `done`

**右側 Panel — Terminal：**
- 顯示 Claude Code 的 session JSONL 事件
- 事件類型：system（初始化）、assistant（文字 + 工具呼叫）、result（完成統計）
- 模擬終端機外觀（黑底綠字）

**右側 Panel — 檔案變更：**
- 從 `git diff --stat` 解析的檔案變更清單
- 顯示檔名與變更行數

**派發 Modal：**
- 從 ADO WIQL 查詢可用的 Story/Task/Bug
- 輸入 GitHub Repo URL
- 可自訂 Prompt
- 派發按鈕觸發 `POST /api/tasks`

### 8.3 即時更新機制

- 每 5 秒 Polling `GET /api/tasks` 更新任務列表
- 選取任務後，右側 Panel 按需載入 Pipeline / Terminal / Files
- 無 WebSocket（目前透過輪詢實現）

---

## 9. 任務管理引擎 — TaskManager

檔案：`src/task_manager.py`

### 9.1 任務狀態模型

```
idle ──► queued ──► running ──► done
                        │
                        └──► running (中斷後重啟仍顯示 running)
```

| 狀態 | 判斷條件 |
|------|----------|
| `idle` | `work-item-<id>/` 目錄存在但無 specs |
| `queued` | 有 `specs/` 但無 session JSONL |
| `running` | 在 `_running_tasks` 集合中，或有 JSONL 但無 result 事件 |
| `done` | JSONL 中存在 `{"type": "result"}` 事件 |

### 9.2 Race Condition 防護

使用 `_running_tasks: set[int]` 追蹤整個 dispatch 生命週期（Steps 1-5），避免同一任務被重複派發：

```python
def dispatch_task(self, work_item_id, repo_url, options=None):
    if work_item_id in self._running_tasks:
        return {"ok": False, "error": "任務正在執行中"}
    self._running_tasks.add(work_item_id)
    # ... background thread ...
    # finally: self._running_tasks.discard(work_item_id)
```

### 9.3 Pipeline 步驟推斷

從 session JSONL 事件推斷 Claude Code 的執行進度：

| Pipeline Step | JSONL 判斷依據 |
|---------------|---------------|
| 讀取 Story Card | `specs/_work-item-info.md` 存在 |
| 啟動容器 | `system.init` 事件 |
| 載入 Skill | 出現 `assistant` 事件 |
| Claude Code 開發 | 出現 `tool_use` 事件（有 result → done，無 → running） |
| 執行測試 | tool command 包含 `mvn test` / `npm test` / `pytest` 等 |
| 發送 PR | tool command 包含 `gh pr create` 或 `gh pr` |

### 9.4 JSONL 事件格式

Claude Code `--output-format stream-json` 的事件類型：

```jsonl
{"type":"system","subtype":"init","model":"claude-sonnet-4-5-20250929",...}
{"type":"assistant","message":{"content":[{"type":"text","text":"..."},{"type":"tool_use","name":"Bash","input":{"command":"..."}}]}}
{"type":"result","total_cost_usd":1.81,"duration_ms":393456,"num_turns":35,...}
```

### 9.5 編碼處理

`_read_lines()` 自動偵測 UTF-8 / UTF-16 LE / UTF-16 BE 編碼，相容 PowerShell `Tee-Object` 輸出的 BOM。

---

## 10. Docker 容器環境

### 10.1 映像內容（`docker/Dockerfile`）

| 軟體 | 版本 | 用途 |
|------|------|------|
| Node.js | 22 (bookworm) | 基底映像 |
| OpenJDK | 17 | Java 專案編譯 |
| Maven | — | Java 建置工具 |
| Git | — | 版本控制 |
| GitHub CLI (`gh`) | Latest | PR 建立、認證 |
| Claude Code CLI | Latest | AI Agent 執行 |

**使用者：** `coder`（非 root）
**工作目錄：** `/workspace`

### 10.2 容器初始化（`docker/entrypoint.sh`）

```bash
# 1. Symlink skills/.claude/* → ~/.claude/（跳過已掛載的檔案）
# 2. 檢查 Claude Code 認證（ANTHROPIC_API_KEY 或 .credentials.json）
# 3. 檢查 GH_TOKEN
# 4. git config --global user.name "Claude Code"
# 5. gh auth setup-git（用 GH_TOKEN 設定 git credential helper）
# 6. exec "$@"（執行傳入的命令）
```

### 10.3 容器內的 Claude Code 指令

```bash
claude --print --verbose \
    --output-format stream-json \
    --dangerously-skip-permissions \
    "請讀取 /workspace/specs 中的 Taskfile..."
```

| 旗標 | 說明 |
|------|------|
| `--print` | 非互動模式，直接輸出結果 |
| `--verbose` | 顯示詳細資訊（tool_use 等） |
| `--output-format stream-json` | 以 JSONL 格式輸出（供前端解析） |
| `--dangerously-skip-permissions` | 跳過工具確認（容器內安全使用） |

---

## 11. PowerShell 自動化腳本

### 11.1 `scripts/init-docker.ps1`（首次設定）

```powershell
.\scripts\init-docker.ps1
```

| Step | 動作 |
|------|------|
| 1 | Clone Skills Repo → `./skills-repo` |
| 2 | `docker-compose build` |
| 3 | `docker-compose up -d` |

### 11.2 `scripts/run-task.ps1`（完整流程）

```powershell
.\scripts\run-task.ps1 -WorkItemId <id> -Repo <url> [-Prompt "自訂提示"]
```

| 參數 | 必要 | 說明 |
|------|------|------|
| `-WorkItemId` | Yes | ADO Work Item ID |
| `-Repo` | Yes | GitHub Repo URL |
| `-Prompt` | No | 自訂 Claude Code Prompt |

| Step | 動作 |
|------|------|
| 1 | 更新 Skills Repo (`git pull --ff-only`) |
| 2 | `python start_task.py <id> --repo <url>` |
| 3 | 設定環境變數（SPECS_PATH, REPO_PATH, LOGS_PATH 等） |
| 4 | `docker-compose down && docker-compose up -d` |
| 5 | `docker exec claude-worker claude ...` → pipe 至 `session-*.jsonl` |
| 6 | `python scripts/format-session-log.py <jsonl>` |

### 11.3 `scripts/format-session-log.py`（Log 格式化）

```bash
python scripts/format-session-log.py <session.jsonl>
```

將 JSONL 轉換為可讀的 Markdown 報告，輸出至同目錄。

---

## 12. Python 模組參考

### 12.1 `src/models.py` — 資料模型

```python
@dataclass
class Config:
    pat: str                # ADO Personal Access Token
    org: str                # ADO 組織
    project: str            # ADO 專案
    output_dir: Path        # 輸出目錄

@dataclass
class WorkItem:
    id: int                 # Work Item ID
    title: str              # 標題
    type: str               # User Story / Task / Bug
    state: str              # New / Active / Closed
    description: str        # HTML 描述
    acceptance_criteria: str # HTML 驗收標準
    assigned_to: str        # 指派人員
    iteration: str          # Iteration Path
    url: str                # ADO URL
    relations: list         # Relations（附件、Parent 等）

@dataclass
class Attachment:
    name: str               # 檔案名稱
    url: str                # 下載 URL

@dataclass
class ParentInfo:
    id: int                 # Parent ID
    title: str              # Parent 標題
```

### 12.2 `src/ado_client.py` — Azure DevOps 客戶端

**`AzureDevOpsClient(pat, org, project)`**

| 方法 | 回傳 | 說明 |
|------|------|------|
| `get_work_item(item_id)` | `WorkItem` | 取得 Work Item（含 relations） |
| `get_parent(work_item)` | `ParentInfo \| None` | 從 relations 取得 Parent |
| `list_attachments(work_item, all_types=False)` | `list[Attachment]` | 篩選附件（預設 .md/.txt/.pdf） |
| `download_attachment(attachment, target_dir)` | `Path \| None` | 下載附件 |

**例外處理：**
- `ValueError` — Work Item 不存在 (404)
- `PermissionError` — 認證失敗 (401)
- `RuntimeError` — 其他 HTTP 錯誤

### 12.3 `src/git_client.py` — Git 操作

| 函數 | 回傳 | 說明 |
|------|------|------|
| `clone_repo(repo_url, target_dir, branch=None)` | `bool` | Git Clone（timeout 300s） |
| `create_feature_branch(repo_dir, branch_name)` | `bool` | `git checkout -b`（timeout 30s） |

### 12.4 `src/spec_generator.py` — 規格生成

| 函數 | 回傳 | 說明 |
|------|------|------|
| `generate_work_item_info(work_item, parent, target_path)` | `Path` | 生成 `_work-item-info.md` |

**輸出格式：**
```markdown
# Work Item #12345 - 標題

| 欄位 | 值 |
|------|-----|
| Type | Task |
| State | Active |
| Assigned To | Mario |
| Iteration | Sprint 10 |
| Parent | #12300 Feature 名稱 |

## Description
（純文字描述）

## Acceptance Criteria
（純文字驗收標準）
```

### 12.5 `src/utils.py` — 工具函數

| 函數 | 回傳 | 說明 |
|------|------|------|
| `html_to_text(html_content)` | `str` | HTML → 純文字（保留換行） |
| `slugify(text, max_length=50)` | `str` | 文字 → Git Branch 安全的 slug（支援 CJK） |

### 12.6 `src/task_manager.py` — 任務管理

**`TaskManager(base_dir, ado_client=None)`**

| 方法 | 回傳 | 說明 |
|------|------|------|
| `list_tasks()` | `list[dict]` | 掃描 work-item-*/ 目錄，回傳所有任務摘要 |
| `get_task_detail(work_item_id)` | `dict \| None` | 含 specs_content 與 specs_files 的詳情 |
| `get_task_logs(work_item_id)` | `list[dict]` | Session JSONL 格式化事件 |
| `get_task_files(work_item_id)` | `list[dict]` | `git diff --stat` 檔案變更 |
| `get_pipeline_steps(work_item_id)` | `list[dict]` | Pipeline 六步驟狀態 |
| `dispatch_task(work_item_id, repo_url, options=None)` | `dict` | 背景派發任務 |
| `query_ado_stories(iteration="")` | `list[dict]` | WIQL 查詢 ADO 工作項目 |

**任務摘要結構：**
```python
{
    "id": 114453,
    "title": "[TASK] Consent-001 Entity 層實作",
    "status": "done",            # idle / queued / running / done
    "cost_usd": 1.81,
    "duration_s": 393.5,
    "num_turns": 35,
    "started_at": "2026-02-10 17:38:57",
    "has_specs": True,
    "has_repo": True,
    "has_logs": True,
}
```

---

## 13. 輸出目錄結構

```
start-task-from-workitem/              # 專案根目錄
├── .env                               # 環境變數
├── docker-compose.yml                 # Docker Compose 設定
├── server.py                          # Web Server 進入點
├── start_task.py                      # CLI 進入點
├── requirements.txt                   # Python 相依套件
├── CLAUDE.md                          # AI Agent 指引
│
├── src/                               # Python 模組
│   ├── __init__.py
│   ├── models.py
│   ├── ado_client.py
│   ├── git_client.py
│   ├── spec_generator.py
│   ├── task_manager.py
│   └── utils.py
│
├── web/
│   └── index.html                     # SPA 前端
│
├── docker/
│   ├── Dockerfile                     # 容器映像定義
│   └── entrypoint.sh                  # 容器啟動腳本
│
├── scripts/
│   ├── init-docker.ps1                # 首次初始化
│   ├── run-task.ps1                   # 完整執行流程
│   └── format-session-log.py          # Log 格式化
│
├── skills-repo/                       # Skills 模板（git clone）
│
└── work-item-<id>/                    # 任務工作目錄（每任務一個）
    ├── specs/
    │   ├── _work-item-info.md         # Work Item 摘要
    │   └── TASK-*.md                  # 附件（任務說明）
    ├── repo/                          # Cloned GitHub Repo
    │   └── (feature branch)
    └── logs/
        ├── dispatch.log               # 派發進度 log
        └── session-YYYYMMDD-HHMMSS.jsonl  # Claude Code 執行紀錄
```

---

## 14. API 端點參考

Base URL: `http://localhost:5000`

### 14.1 任務列表

```
GET /api/tasks
```

**Response:**
```json
[
  {
    "id": 114453,
    "title": "[TASK] Consent-001 Entity 層實作",
    "status": "done",
    "cost_usd": 1.81,
    "duration_s": 393.5,
    "num_turns": 35,
    "started_at": "2026-02-10 17:38:57",
    "has_specs": true,
    "has_repo": true,
    "has_logs": true
  }
]
```

### 14.2 任務詳情

```
GET /api/tasks/<id>
```

**Response:** 任務摘要 + `specs_content`（_work-item-info.md 全文）+ `specs_files`（附件列表）

### 14.3 Session Log

```
GET /api/tasks/<id>/logs
```

**Response:**
```json
[
  {"type": "system", "text": "Session 啟動 (model: claude-sonnet-4-5-20250929)", "timestamp": null},
  {"type": "assistant", "parts": [{"type": "text", "content": "..."}, {"type": "tool_use", "tool": "Bash", "summary": "mvn test"}]},
  {"type": "result", "text": "完成 — Cost: $1.8100, Turns: 35, Duration: 393.5s"}
]
```

### 14.4 檔案變更

```
GET /api/tasks/<id>/files
```

**Response:**
```json
[
  {"file": "src/main/java/com/example/Entity.java", "changes": 45},
  {"file": "src/test/java/com/example/EntityTest.java", "changes": 80}
]
```

### 14.5 Pipeline 步驟

```
GET /api/tasks/<id>/pipeline
```

**Response:**
```json
[
  {"name": "讀取 Story Card", "status": "done"},
  {"name": "啟動容器", "status": "done"},
  {"name": "載入 Skill", "status": "done"},
  {"name": "Claude Code 開發", "status": "done"},
  {"name": "執行測試", "status": "done"},
  {"name": "發送 PR", "status": "done"}
]
```

### 14.6 派發任務

```
POST /api/tasks
Content-Type: application/json

{
  "work_item_id": 114453,
  "repo_url": "https://github.com/org/repo",
  "options": {
    "prompt": "（選填）自訂提示"
  }
}
```

**Response (200):** `{"ok": true, "message": "任務 #114453 已派發"}`
**Response (409):** `{"ok": false, "error": "任務正在執行中"}`

### 14.7 ADO Story 查詢

```
GET /api/ado/stories?iteration=<iteration-path>
```

**Response:**
```json
[
  {
    "id": 114453,
    "title": "[TASK] Consent-001 Entity 層實作",
    "type": "Task",
    "state": "Active",
    "assigned_to": "Mario Yu",
    "iteration": "CSD-HealthAP\\Sprint 10"
  }
]
```

WIQL 查詢條件：
- `WorkItemType IN ('User Story', 'Task', 'Bug')`
- `State <> 'Closed' AND State <> 'Removed'`
- `AreaPath UNDER '<project>'`
- 結果上限：200 筆

---

## 15. 故障排除

### 15.1 Claude Code 認證失敗

**症狀：** Session JSONL 只有一筆 `Not logged in · Please run /login`

**解法：**
1. 確認 `.env` 中 `CLAUDE_CREDENTIALS_PATH` 指向正確的 `.credentials.json`
2. 確認該檔案存在且非空
3. 在 Host 上執行 `claude /login` 重新認證
4. 重新啟動容器：`docker-compose down && docker-compose up -d`

### 15.2 PR 已存在

**症狀：** `gh pr create` 回報 `a pull request for branch ... already exists`

**說明：** 這不是錯誤。如果 Feature Branch 的 PR 已存在（例如前次執行已建立），Claude Code 會偵測到並驗證既有 PR，任務仍會正常完成（exit=0）。

### 15.3 容器未就緒

**症狀：** `ERROR: 容器未就緒 (10 次重試失敗)`

**解法：**
1. 檢查 Docker Desktop 是否運行中
2. `docker ps` 查看容器狀態
3. `docker logs claude-worker` 查看容器 log
4. 可能是映像未建置：`docker-compose build`

### 15.4 ADO 查詢無結果

**解法：**
1. 確認 `AZURE_DEVOPS_PAT` 未過期
2. 確認 PAT 有 Work Items (Read) 權限
3. 確認 `AZURE_DEVOPS_ORG` 和 `AZURE_DEVOPS_PROJECT` 正確
4. WIQL 查詢會篩選 `AreaPath UNDER '<project>'`，確認 Work Items 在正確的 Area Path 下

### 15.5 Git Clone 失敗

**解法：**
1. 確認 Repo URL 正確
2. 若為 Private Repo，確認 `GH_TOKEN` 有權限
3. 檢查網路連線
4. 如果目錄已存在，刪除 `work-item-<id>/repo/` 後重試

### 15.6 UTF-16 編碼問題

**症狀：** JSONL 解析失敗

**說明：** PowerShell `Tee-Object` 預設輸出 UTF-16 LE。`run-task.ps1` 已設定 `-Encoding utf8`，而 `_read_lines()` 也會自動偵測 BOM 並正確解碼。如仍有問題，確認使用最新版本的 `run-task.ps1`。
