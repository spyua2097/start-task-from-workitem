"""
docker_manager.py - Docker Compose 操作封裝
"""

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

SKILLS_REPO_URL = "https://github.com/cathaylife-kh-cloud-team/tool-spring-boot-code-ai-plugin.git"

DEFAULT_PROMPT = (
    "請讀取 /workspace/specs 中的 Taskfile（檔名以 TASK- 開頭的 .md 檔），"
    "依照其中「具體執行步驟」章節的指示，在 /workspace/repo 中完成所有工作。"
    "可參考 /workspace/skills 中的範例。"
    "完成後，請在 /workspace/repo 中 commit 所有變更並使用 gh pr create 發送 Pull Request。"
)


def _progress(msg: str) -> None:
    """輸出進度訊息到 stderr。"""
    print(msg, file=sys.stderr, flush=True)


def check_docker_available() -> None:
    """
    確認 Docker daemon 運行中。

    Raises:
        RuntimeError: Docker 未安裝或未啟動
    """
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True, text=True, encoding="utf-8", timeout=15,
        )
        if result.returncode != 0:
            raise RuntimeError("Docker daemon 未啟動。請啟動 Docker Desktop 後重試。")
    except FileNotFoundError:
        raise RuntimeError("找不到 docker 指令。請確認已安裝 Docker。")
    except subprocess.TimeoutExpired:
        raise RuntimeError("Docker daemon 回應逾時。請確認 Docker Desktop 已正常啟動。")


def _get_compose_cmd() -> list[str]:
    """
    偵測 docker compose (V2) 或 docker-compose (V1)。

    Returns:
        compose 指令列表，例如 ["docker", "compose"] 或 ["docker-compose"]
    """
    # 優先嘗試 V2
    try:
        result = subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        if result.returncode == 0:
            return ["docker", "compose"]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # 回退到 V1
    try:
        result = subprocess.run(
            ["docker-compose", "version"],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        if result.returncode == 0:
            return ["docker-compose"]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    raise RuntimeError("找不到 docker compose 或 docker-compose 指令。")


def ensure_skills_repo(project_root: Path) -> Path:
    """
    確保 skills repo 存在且為最新。不存在就 clone，存在就 git pull。

    Args:
        project_root: 專案根目錄

    Returns:
        skills repo 路徑
    """
    skills_path = project_root / "skills-repo"

    if skills_path.exists():
        _progress("  Skills repo 已存在，執行 git pull ...")
        result = subprocess.run(
            ["git", "-C", str(skills_path), "pull", "--ff-only"],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        if result.returncode != 0:
            _progress(f"  警告：git pull 失敗，使用現有版本 ({result.stderr.strip()})")
    else:
        _progress(f"  Cloning skills repo ...")
        result = subprocess.run(
            ["git", "clone", SKILLS_REPO_URL, str(skills_path)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Clone skills repo 失敗：{result.stderr.strip()}")

    return skills_path


def ensure_docker_image(project_root: Path) -> None:
    """
    確認 Docker image 存在，不存在就 compose build。

    Args:
        project_root: 專案根目錄（含 docker-compose.yml）
    """
    # 檢查 image 是否已存在
    result = subprocess.run(
        ["docker", "images", "-q", "claude-code-worker:latest"],
        capture_output=True, text=True, encoding="utf-8", timeout=15,
    )
    if result.returncode == 0 and result.stdout.strip():
        _progress("  Docker image 已存在")
        return

    _progress("  Building Docker image（首次可能需要數分鐘）...")
    compose_cmd = _get_compose_cmd()
    result = subprocess.run(
        [*compose_cmd, "build"],
        cwd=str(project_root),
        env={**os.environ, "HOME": str(Path.home())},
        capture_output=True, text=True, encoding="utf-8", timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Docker image build 失敗：{result.stderr.strip()}")
    _progress("  Docker image build 完成")


def restart_container(
    project_root: Path,
    specs_path: Path,
    repo_path: Path,
    logs_path: Path,
    skills_path: Path,
    work_item_id: int,
) -> None:
    """
    設定環境變數後重新啟動 Docker container。

    Args:
        project_root: 專案根目錄
        specs_path: specs 目錄路徑
        repo_path: repo 目錄路徑
        logs_path: logs 目錄路徑
        skills_path: skills repo 路徑
        work_item_id: Work Item ID
    """
    # 確保 logs 目錄存在
    logs_path.mkdir(parents=True, exist_ok=True)

    compose_cmd = _get_compose_cmd()
    env = {
        **os.environ,
        "HOME": str(Path.home()),  # Windows 相容：確保 HOME 有值供 docker-compose.yml 使用
        "SPECS_PATH": str(specs_path),
        "REPO_PATH": str(repo_path),
        "LOGS_PATH": str(logs_path),
        "SKILLS_PATH": str(skills_path),
        "WORK_ITEM_ID": str(work_item_id),
    }

    # compose down
    _progress("  停止舊容器 ...")
    subprocess.run(
        [*compose_cmd, "down"],
        cwd=str(project_root),
        env=env,
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )

    # compose up -d
    _progress("  啟動新容器 ...")
    result = subprocess.run(
        [*compose_cmd, "up", "-d"],
        cwd=str(project_root),
        env=env,
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Docker container 啟動失敗：{result.stderr.strip()}")


def run_claude_in_container(prompt: str, timeout: int = 1800) -> str:
    """
    在 Docker 容器中執行 Claude Code。

    Args:
        prompt: 給 Claude 的提示詞
        timeout: 逾時秒數（預設 30 分鐘）

    Returns:
        Claude Code 的輸出文字

    Raises:
        RuntimeError: 執行失敗
    """
    _progress("  正在執行 Claude Code（可能需要數分鐘）...")
    try:
        result = subprocess.run(
            [
                "docker", "exec", "claude-worker",
                "claude", "--print", "--dangerously-skip-permissions", prompt,
            ],
            capture_output=True, text=True, encoding="utf-8", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Claude Code 執行逾時（超過 {timeout // 60} 分鐘）")

    if result.returncode != 0:
        stderr_msg = result.stderr.strip() if result.stderr else ""
        stdout_msg = result.stdout.strip() if result.stdout else ""
        raise RuntimeError(
            f"Claude Code 執行失敗（exit code {result.returncode}）"
            + (f"：{stderr_msg}" if stderr_msg else "")
            + (f"\n{stdout_msg}" if stdout_msg and not stderr_msg else "")
        )

    return result.stdout


def extract_pr_url(output: str) -> Optional[str]:
    """
    從 Claude Code 輸出中提取 GitHub PR URL。

    Args:
        output: Claude Code 的完整輸出

    Returns:
        PR URL 或 None
    """
    match = re.search(r"https://github\.com/[^\s]+/pull/\d+", output)
    return match.group(0) if match else None
