"""
git_client.py - Git 操作封裝
"""

import subprocess
from pathlib import Path
from typing import Optional


def clone_repo(repo_url: str, target_dir: Path, branch: Optional[str] = None) -> bool:
    """
    Clone GitHub Repo 到指定目錄。

    Args:
        repo_url: Git repository URL
        target_dir: 目標目錄
        branch: 指定分支（可選）

    Returns:
        是否成功
    """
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


def create_feature_branch(repo_dir: Path, branch_name: str) -> bool:
    """
    在 clone 好的 repo 中建立 feature 開發分支。

    Args:
        repo_dir: Repository 目錄
        branch_name: 分支名稱

    Returns:
        是否成功
    """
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
