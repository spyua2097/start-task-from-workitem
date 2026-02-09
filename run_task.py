#!/usr/bin/env python3
"""
run_task.py - 一鍵執行端到端任務流程

從 Azure DevOps Work Item 出發，自動完成 specs 生成、repo clone、
Docker 容器啟動、Claude Code 執行、PR 建立的完整流程。

Progress 輸出到 stderr（供 UI 即時顯示），JSON 結果輸出到 stdout（供 UI 解析）。

Usage:
    python run_task.py <work-item-id> --repo <github-repo-url> [options]
"""

import argparse
import json
import os
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from task_runner.models import Config
from task_runner.run_task_core import run_task


def _progress(msg: str) -> None:
    """輸出進度訊息到 stderr。"""
    print(msg, file=sys.stderr, flush=True)


def _load_config(args: argparse.Namespace) -> Config:
    """從 CLI 參數和環境變數載入設定。"""
    if load_dotenv is not None:
        env_path = Path(__file__).parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)

    pat = os.environ.get("AZURE_DEVOPS_PAT", "")
    if not pat:
        _progress("錯誤：未設定 AZURE_DEVOPS_PAT 環境變數。")
        _progress("  複製 .env.example 為 .env 並填入 PAT，或設定環境變數。")
        sys.exit(1)

    org = args.org or os.environ.get("AZURE_DEVOPS_ORG", "")
    if not org:
        _progress("錯誤：未指定 Azure DevOps 組織。使用 --org 或設定 AZURE_DEVOPS_ORG。")
        sys.exit(1)

    project = args.project or os.environ.get("AZURE_DEVOPS_PROJECT", "")
    if not project:
        _progress("錯誤：未指定 Azure DevOps 專案。使用 --project 或設定 AZURE_DEVOPS_PROJECT。")
        sys.exit(1)

    output_dir = Path(args.output_dir).resolve()
    return Config(pat=pat, org=org, project=project, output_dir=output_dir)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="一鍵執行：ADO Work Item → specs → clone → Docker → Claude Code → PR",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
範例：
  python run_task.py 114453 --repo https://github.com/org/repo
  python run_task.py 114453 -r https://github.com/org/repo --skip-docker
  python run_task.py 114453 -r https://github.com/org/repo --dry-run
  python run_task.py 114453 -r https://github.com/org/repo --prompt "自訂提示詞"
""",
    )

    parser.add_argument(
        "work_item_id",
        type=int,
        help="Azure DevOps Work Item ID",
    )
    parser.add_argument(
        "--repo", "-r",
        required=True,
        help="GitHub Repo URL（必填）",
    )
    parser.add_argument(
        "--output-dir", "-o",
        default=".",
        help="輸出目錄（預設：當前目錄）",
    )
    parser.add_argument(
        "--org",
        default="",
        help="Azure DevOps 組織名稱或 URL（預設從 AZURE_DEVOPS_ORG 環境變數）",
    )
    parser.add_argument(
        "--project", "-p",
        default="",
        help="Azure DevOps 專案名稱（預設從 AZURE_DEVOPS_PROJECT 環境變數）",
    )
    parser.add_argument(
        "--prompt",
        default=None,
        help="覆蓋預設 Claude 提示詞",
    )
    parser.add_argument(
        "--all-attachments",
        action="store_true",
        help="下載所有附件（預設僅 .md/.txt/.pdf）",
    )
    parser.add_argument(
        "--no-download",
        action="store_true",
        help="不下載附件",
    )
    parser.add_argument(
        "--branch", "-b",
        default=None,
        help="Clone 後切換到指定分支",
    )
    parser.add_argument(
        "--skip-docker",
        action="store_true",
        help="僅準備 specs/repo，不啟動 Docker 與 Claude Code",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="顯示計畫不執行",
    )

    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    config = _load_config(args)

    result = run_task(
        work_item_id=args.work_item_id,
        repo_url=args.repo,
        config=config,
        branch=args.branch,
        all_attachments=args.all_attachments,
        no_download=args.no_download,
        prompt=args.prompt,
        skip_docker=args.skip_docker,
        dry_run=args.dry_run,
    )

    # JSON 結果輸出到 stdout
    json.dump(result.to_dict(), sys.stdout, ensure_ascii=False, indent=2)
    print(file=sys.stdout)  # trailing newline

    sys.exit(0 if result.status == "success" else 1)


if __name__ == "__main__":
    main()
