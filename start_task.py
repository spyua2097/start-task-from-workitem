#!/usr/bin/env python3
"""
start_task.py - 從 Azure DevOps Work Item 拉取規格，Clone GitHub Repo，建立本地工作目錄。

Usage:
    python start_task.py <work-item-id> --repo <github-repo-url> [options]
"""

import argparse
import os
import sys
from pathlib import Path

try:
    import requests
except ImportError:
    print("錯誤：缺少 requests 套件。請執行 pip install -r requirements.txt")
    sys.exit(1)

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from src import (
    Config,
    AzureDevOpsClient,
    clone_repo,
    create_feature_branch,
    generate_work_item_info,
    slugify,
)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config(args: argparse.Namespace) -> Config:
    """從 CLI 參數和環境變數載入設定。"""
    # 嘗試載入 .env
    if load_dotenv is not None:
        env_path = Path(__file__).parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)

    pat = os.environ.get("AZURE_DEVOPS_PAT", "")
    if not pat:
        print("錯誤：未設定 AZURE_DEVOPS_PAT 環境變數。")
        print()
        print("設定方式：")
        print("  1. 複製 .env.example 為 .env 並填入 PAT")
        print("  2. 或設定環境變數：export AZURE_DEVOPS_PAT=your-pat")
        print()
        print("PAT 至少需要 Work Items (Read) 權限。")
        sys.exit(1)

    org = args.org or os.environ.get("AZURE_DEVOPS_ORG", "")
    if not org:
        print("錯誤：未指定 Azure DevOps 組織。")
        print("  使用 --org 參數或設定 AZURE_DEVOPS_ORG 環境變數。")
        sys.exit(1)

    project = args.project or os.environ.get("AZURE_DEVOPS_PROJECT", "")
    if not project:
        print("錯誤：未指定 Azure DevOps 專案。")
        print("  使用 --project 參數或設定 AZURE_DEVOPS_PROJECT 環境變數。")
        sys.exit(1)

    output_dir = Path(args.output_dir).resolve()
    return Config(pat=pat, org=org, project=project, output_dir=output_dir)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="從 Azure DevOps Work Item 拉取規格，Clone GitHub Repo，建立本地工作目錄。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
範例：
  python start_task.py 12345 --repo https://github.com/org/repo
  python start_task.py 12345 -r https://github.com/org/repo -o ./workspace
  python start_task.py 12345 -r https://github.com/org/repo --branch develop
  python start_task.py 12345 -r https://github.com/org/repo --no-clone
  python start_task.py 12345 -r https://github.com/org/repo --all-attachments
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
        "--no-clone",
        action="store_true",
        help="不 clone repo",
    )
    parser.add_argument(
        "--branch", "-b",
        default=None,
        help="Clone 後切換到指定分支",
    )
    parser.add_argument(
        "--no-feature-branch",
        action="store_true",
        help="Clone repo 後不自動建立 feature 開發分支",
    )

    return parser.parse_args()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    args = parse_args()
    config = load_config(args)

    item_id = args.work_item_id
    work_dir = config.output_dir / f"work-item-{item_id}"
    specs_dir = work_dir / "specs"
    repo_dir = work_dir / "repo"

    print(f"=== Start Task from Work Item #{item_id} ===")
    print()

    # --- 1. 取得 Work Item ---
    print(f"[1/4] 取得 Work Item #{item_id} ...")
    ado_client = AzureDevOpsClient(config.pat, config.org, config.project)

    try:
        work_item = ado_client.get_work_item(item_id)
    except ValueError as e:
        print(f"錯誤：{e}")
        sys.exit(1)
    except PermissionError as e:
        print(f"錯誤：{e}")
        sys.exit(1)
    except RuntimeError as e:
        print(f"錯誤：{e}")
        sys.exit(1)
    except requests.ConnectionError:
        print("錯誤：無法連線到 Azure DevOps。請確認網路連線與組織 URL。")
        sys.exit(1)
    except requests.RequestException as e:
        print(f"錯誤：HTTP 請求失敗 - {e}")
        sys.exit(1)

    print(f"  標題：{work_item.title}")
    print(f"  類型：{work_item.type} | 狀態：{work_item.state}")
    print()

    # --- 2. 取得 Parent ---
    print("[2/4] 取得 Parent Work Item ...")
    parent = ado_client.get_parent(work_item)
    if parent:
        print(f"  Parent: #{parent.id} {parent.title}")
    else:
        print("  無 Parent Work Item")
    print()

    # --- 3. 生成 specs ---
    print("[3/4] 生成 specs ...")

    # 生成 _work-item-info.md
    info_path = generate_work_item_info(work_item, parent, specs_dir / "_work-item-info.md")
    print(f"  已生成：{info_path.name}")

    # 下載附件
    downloaded_files: list[str] = []
    if not args.no_download:
        attachments = ado_client.list_attachments(work_item, args.all_attachments)
        if attachments:
            print(f"  找到 {len(attachments)} 個附件：")
            for att in attachments:
                result = ado_client.download_attachment(att, specs_dir)
                if result:
                    downloaded_files.append(att.name)
                    print(f"    [v] {att.name}")
        else:
            print("  無符合條件的附件")
    else:
        print("  跳過附件下載（--no-download）")
    print()

    # --- 4. Clone repo ---
    clone_success = False
    feature_branch_name = ""
    if not args.no_clone:
        branch_info = f"（分支：{args.branch}）" if args.branch else ""
        print(f"[4/4] Clone GitHub Repo {branch_info}...")
        print(f"  {args.repo}")
        clone_success = clone_repo(args.repo, repo_dir, args.branch)
        if clone_success:
            print("  [v] Clone 完成")
            # 自動建立 feature 開發分支
            if not args.no_feature_branch:
                feature_branch_name = f"feature/{item_id}-{slugify(work_item.title)}"
                if create_feature_branch(repo_dir, feature_branch_name):
                    print(f"  [v] Feature branch: {feature_branch_name}")
                else:
                    print("  [x] Feature branch 建立失敗")
                    feature_branch_name = ""
        else:
            print("  [x] Clone 失敗（specs 仍保留）")
    else:
        print("[4/4] 跳過 repo clone（--no-clone）")
    print()

    # --- 結果摘要 ---
    print("=" * 50)
    print("結果摘要")
    print("=" * 50)
    print(f"  Work Item  : #{work_item.id} - {work_item.title}")
    print(f"  輸出目錄   : {work_dir}")
    print(f"  Specs 檔案 : _work-item-info.md" + (f", {', '.join(downloaded_files)}" if downloaded_files else ""))
    if not args.no_clone:
        print(f"  Repo Clone : {'[v] 成功' if clone_success else '[x] 失敗'}")
        if feature_branch_name:
            print(f"  Branch     : {feature_branch_name}")
    print()
    print(f"目錄結構：")
    print(f"  {work_dir}/")
    print(f"  +-- specs/")
    print(f"  |   +-- _work-item-info.md")
    for f_name in downloaded_files:
        print(f"  |   +-- {f_name}")
    if not args.no_clone:
        status = "(cloned)" if clone_success else "(clone failed)"
        print(f"  +-- repo/ {status}")


if __name__ == "__main__":
    main()
