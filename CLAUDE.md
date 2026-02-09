# CLAUDE.md

本檔案為 Claude Code (claude.ai/code) 在本專案中工作時提供指引。

## 專案概述

一個從 Azure DevOps Work Item 啟動本地開發工作區的 CLI 工具。它會從 ADO 取得 Work Item 詳細資料（標題、描述、驗收標準、附件），複製 GitHub repo，建立 feature branch，並產生 `specs/` 目錄，內含結構化的 markdown 供下游使用（例如在 Docker 容器中的 Claude Code）。

語言：Python 3（尚未設定測試框架）。UI 文字使用繁體中文 (zh-TW)。

## 指令

```bash
# 安裝相依套件
pip install -r requirements.txt

# 執行 CLI（僅準備 specs + clone repo）
python run_task.py <work-item-id> --repo <github-repo-url> --skip-docker [options]

# 執行 CLI（完整流程含 Docker + Claude Code）
python run_task.py <work-item-id> --repo <github-repo-url> [options]

# Docker 工作流程
.\scripts\init-docker.ps1          # 首次設定：複製 skills repo、建置映像檔、啟動容器
.\scripts\run-task.ps1 -WorkItemId <id> -Repo <url>   # 完整流程：準備 specs → 重啟容器 → 執行 Claude Code
```

## 必要環境變數

將 `.env.example` 複製為 `.env` 並填入：
- `AZURE_DEVOPS_PAT`（必要）— ADO Personal Access Token，需具備 Work Items (Read) 權限
- `AZURE_DEVOPS_ORG` — 組織名稱或完整 URL（可透過 `--org` 覆蓋）
- `AZURE_DEVOPS_PROJECT` — 專案名稱（可透過 `--project` 覆蓋）
- `GH_TOKEN` — 供 Docker 容器內 `gh` CLI 使用的 GitHub PAT

## 架構

**進入點：** `run_task.py` — 唯一 CLI 進入點，參數解析與七步驟流程協調：
1. Preflight 檢查（Docker 可用性）
2. 確保 skills repo 存在
3. 從 ADO 取得 Work Item
4. 產生 specs（markdown + 下載附件）至 `work-item-<id>/specs/`
5. 複製 repo 至 `work-item-<id>/repo/` 並建立 `feature/<id>-<slug>` 分支
6. 啟動 Docker 容器（`--skip-docker` 跳過此步驟及以下）
7. 在容器內執行 Claude Code

**`task_runner/` 模組：**
- `models.py` — 資料類別：`Config`、`WorkItem`、`Attachment`、`ParentInfo`、`TaskResult`
- `ado_client.py` — `AzureDevOpsClient` 封裝 ADO REST API v7.0（work items、relations、attachments）
- `git_client.py` — `clone_repo()` 與 `create_feature_branch()`，透過 subprocess 執行
- `spec_generator.py` — `generate_work_item_info()` 從 Work Item 資料產生 `_work-item-info.md`
- `utils.py` — `html_to_text()`（HTML→純文字，使用 HTMLParser）、`slugify()`（文字→分支安全 slug，支援 CJK）
- `docker_manager.py` — Docker 容器管理（映像檔建置、容器啟動、Claude Code 執行）
- `run_task_core.py` — 七步驟 pipeline 核心邏輯

**Docker 環境（`Dockerfile` + `docker-compose.yml`）：**
Docker 映像檔（基於 `node:22-bookworm`）包含 Java 17、Maven、Git、GitHub CLI 與 Claude Code CLI。設計用於在容器內執行 Claude Code，specs 與 repo 以 volume 掛載。`scripts/entrypoint.sh` 從 skills repo 連結 `.claude` 設定並檢查認證狀態。

## 輸出目錄結構

```
work-item-<id>/
├── specs/
│   ├── _work-item-info.md      # 產生的 Work Item 摘要
│   └── <attachments>           # 下載的 .md/.txt/.pdf（使用 --all-attachments 則下載全部）
└── repo/                       # 複製的 GitHub repository（含 feature branch）
```

`work-item-*/` 目錄已加入 gitignore。
