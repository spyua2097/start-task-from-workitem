#!/usr/bin/env python3
"""
start_task.py - 從 Azure DevOps Work Item 拉取規格，Clone GitHub Repo，建立本地工作目錄。

Usage:
    python start_task.py <work-item-id> --repo <github-repo-url> [options]
"""

import argparse
import base64
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

try:
    import requests
except ImportError:
    print("錯誤：缺少 requests 套件。請執行 pip install -r requirements.txt")
    sys.exit(1)

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class Config:
    pat: str
    org: str
    project: str
    output_dir: Path


@dataclass
class WorkItem:
    id: int
    title: str
    type: str
    state: str
    description: str
    acceptance_criteria: str
    assigned_to: str
    iteration: str
    url: str
    relations: list = field(default_factory=list)


@dataclass
class Attachment:
    name: str
    url: str


@dataclass
class ParentInfo:
    id: int
    title: str


# ---------------------------------------------------------------------------
# HTML → plain text
# ---------------------------------------------------------------------------

class _HTMLTextExtractor(HTMLParser):
    """將 HTML 轉為純文字，保留基本換行。"""

    def __init__(self):
        super().__init__()
        self._parts: list[str] = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "div", "li", "tr"):
            self._parts.append("\n")
        if tag in ("script", "style"):
            self._skip = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = False
        if tag in ("p", "div", "table"):
            self._parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self._parts.append(data)

    def get_text(self) -> str:
        text = "".join(self._parts)
        # 移除連續空行
        lines = [line.rstrip() for line in text.splitlines()]
        cleaned: list[str] = []
        prev_blank = False
        for line in lines:
            if not line:
                if not prev_blank:
                    cleaned.append("")
                prev_blank = True
            else:
                cleaned.append(line)
                prev_blank = False
        return "\n".join(cleaned).strip()


def html_to_text(html_content: str) -> str:
    """將 HTML 內容轉為純文字。"""
    if not html_content:
        return ""
    extractor = _HTMLTextExtractor()
    extractor.feed(html_content)
    return extractor.get_text()


# ---------------------------------------------------------------------------
# Config & Auth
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


def create_ado_session(pat: str, org: str) -> requests.Session:
    """建立帶有認證 header 的 requests Session。"""
    session = requests.Session()
    token = base64.b64encode(f":{pat}".encode()).decode()
    session.headers.update({
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
    })
    return session


# ---------------------------------------------------------------------------
# ADO Client
# ---------------------------------------------------------------------------

def _build_api_base(org: str) -> str:
    """組合 API base URL。支援完整 URL 或僅組織名稱。"""
    if org.startswith("https://"):
        return org.rstrip("/")
    return f"https://dev.azure.com/{org}"


def get_work_item(session: requests.Session, org: str, project: str, item_id: int) -> WorkItem:
    """從 ADO REST API 取得 Work Item 詳情。"""
    base = _build_api_base(org)
    url = f"{base}/{project}/_apis/wit/workitems/{item_id}"
    params = {"$expand": "relations", "api-version": "7.0"}

    resp = session.get(url, params=params)
    if resp.status_code == 404:
        print(f"錯誤：Work Item #{item_id} 不存在。")
        sys.exit(1)
    if resp.status_code == 401:
        print("錯誤：認證失敗。請確認 PAT 是否正確且未過期。")
        sys.exit(1)
    if resp.status_code != 200:
        print(f"錯誤：取得 Work Item 失敗（HTTP {resp.status_code}）")
        print(f"  回應：{resp.text[:500]}")
        sys.exit(1)

    data = resp.json()
    fields = data.get("fields", {})

    assigned_to_field = fields.get("System.AssignedTo", {})
    if isinstance(assigned_to_field, dict):
        assigned_to = assigned_to_field.get("displayName", "")
    else:
        assigned_to = str(assigned_to_field) if assigned_to_field else ""

    work_item_url = f"{base}/{project}/_workitems/edit/{item_id}"

    return WorkItem(
        id=item_id,
        title=fields.get("System.Title", ""),
        type=fields.get("System.WorkItemType", ""),
        state=fields.get("System.State", ""),
        description=fields.get("System.Description", "") or "",
        acceptance_criteria=fields.get("Microsoft.VSTS.Common.AcceptanceCriteria", "") or "",
        assigned_to=assigned_to,
        iteration=fields.get("System.IterationPath", ""),
        url=work_item_url,
        relations=data.get("relations", []) or [],
    )


def list_attachments(work_item: WorkItem, all_attachments: bool) -> list[Attachment]:
    """從 Work Item relations 中篩選附件。"""
    allowed_ext = {".md", ".txt", ".pdf"}
    attachments: list[Attachment] = []

    for rel in work_item.relations:
        rel_type = rel.get("rel", "")
        if rel_type != "AttachedFile":
            continue
        attrs = rel.get("attributes", {})
        name = attrs.get("name", "attachment")
        url = rel.get("url", "")
        if not url:
            continue

        if not all_attachments:
            ext = Path(name).suffix.lower()
            if ext not in allowed_ext:
                continue

        attachments.append(Attachment(name=name, url=url))

    return attachments


def download_attachment(session: requests.Session, attachment: Attachment, target_dir: Path) -> Optional[Path]:
    """下載單一附件到指定目錄。"""
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / attachment.name

    try:
        resp = session.get(attachment.url, stream=True)
        resp.raise_for_status()
        with open(target_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        return target_path
    except requests.RequestException as e:
        print(f"  警告：下載 {attachment.name} 失敗 - {e}")
        return None


def get_parent_work_item(
    session: requests.Session, org: str, project: str, work_item: WorkItem
) -> Optional[ParentInfo]:
    """從 relations 找到 Parent Work Item 並取得標題。"""
    for rel in work_item.relations:
        if rel.get("rel") == "System.LinkTypes.Hierarchy-Reverse":
            parent_url = rel.get("url", "")
            if not parent_url:
                continue
            try:
                resp = session.get(parent_url, params={"api-version": "7.0"})
                if resp.status_code == 200:
                    data = resp.json()
                    parent_id = data.get("id", 0)
                    parent_title = data.get("fields", {}).get("System.Title", "")
                    return ParentInfo(id=parent_id, title=parent_title)
            except requests.RequestException:
                pass
    return None


# ---------------------------------------------------------------------------
# File Generation
# ---------------------------------------------------------------------------

def generate_work_item_info(
    work_item: WorkItem, parent: Optional[ParentInfo], target_path: Path
) -> Path:
    """生成 _work-item-info.md 摘要檔。"""
    target_path.parent.mkdir(parents=True, exist_ok=True)

    description_text = html_to_text(work_item.description)
    ac_text = html_to_text(work_item.acceptance_criteria)

    parent_line = f"#{parent.id} {parent.title}" if parent else "N/A"
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    content = f"""# Work Item #{work_item.id} - {work_item.title}

| 欄位 | 值 |
|------|-----|
| Type | {work_item.type} |
| State | {work_item.state} |
| Assigned To | {work_item.assigned_to} |
| Iteration | {work_item.iteration} |
| Parent | {parent_line} |

## Description

{description_text}

## Acceptance Criteria

{ac_text}

---

> 生成時間：{timestamp}
> Azure DevOps URL：{work_item.url}
"""

    target_path.write_text(content, encoding="utf-8")
    return target_path


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------

def clone_repo(repo_url: str, target_dir: Path, branch: Optional[str] = None) -> bool:
    """Clone GitHub Repo 到指定目錄。"""
    cmd = ["git", "clone"]
    if branch:
        cmd.extend(["-b", branch])
    cmd.extend([repo_url, str(target_dir)])

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=300)
        if result.returncode != 0:
            print(f"  錯誤：git clone 失敗")
            if result.stderr:
                print(f"  {result.stderr.strip()}")
            return False
        return True
    except subprocess.TimeoutExpired:
        print("  錯誤：git clone 逾時（超過 5 分鐘）")
        return False
    except FileNotFoundError:
        print("  錯誤：找不到 git 指令。請確認已安裝 Git。")
        return False


def slugify(text: str, max_length: int = 50) -> str:
    """將文字轉為 git branch 安全的 slug。"""
    text = text.lower().strip()
    text = re.sub(r'[\s_:]+', '-', text)
    text = re.sub(r'[^\w\u4e00-\u9fff-]', '', text)
    text = re.sub(r'-{2,}', '-', text)
    text = text.strip('-')
    if len(text) > max_length:
        text = text[:max_length].rstrip('-')
    return text


def create_feature_branch(repo_dir: Path, branch_name: str) -> bool:
    """在 clone 好的 repo 中建立 feature 開發分支。"""
    cmd = ["git", "-C", str(repo_dir), "checkout", "-b", branch_name]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=30)
        if result.returncode != 0:
            if result.stderr:
                print(f"  {result.stderr.strip()}")
            return False
        return True
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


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
    session = create_ado_session(config.pat, config.org)

    try:
        work_item = get_work_item(session, config.org, config.project, item_id)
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
    parent = get_parent_work_item(session, config.org, config.project, work_item)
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
        attachments = list_attachments(work_item, args.all_attachments)
        if attachments:
            print(f"  找到 {len(attachments)} 個附件：")
            for att in attachments:
                result = download_attachment(session, att, specs_dir)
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
