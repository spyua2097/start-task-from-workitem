"""
run_task_core.py - 7 階段 Pipeline 編排

從 ADO 取得 Work Item → 生成 specs → clone repo → Docker → Claude Code → PR
Progress 輸出到 stderr，結果回傳 TaskResult。
"""

import os
import sys
import time
from pathlib import Path
from typing import Optional

from .models import Config, TaskResult
from .ado_client import AzureDevOpsClient
from .git_client import clone_repo, create_feature_branch
from .spec_generator import generate_work_item_info
from .utils import slugify
from . import docker_manager


def _progress(msg: str) -> None:
    """輸出進度訊息到 stderr。"""
    print(msg, file=sys.stderr, flush=True)


def run_task(
    work_item_id: int,
    repo_url: str,
    config: Config,
    *,
    branch: Optional[str] = None,
    all_attachments: bool = False,
    no_download: bool = False,
    prompt: Optional[str] = None,
    skip_docker: bool = False,
    dry_run: bool = False,
) -> TaskResult:
    """
    執行端到端任務流程（7 個階段）。

    Args:
        work_item_id: Azure DevOps Work Item ID
        repo_url: GitHub repository URL
        config: ADO 設定（PAT、org、project、output_dir）
        branch: clone 時指定分支
        all_attachments: 下載所有附件類型
        no_download: 不下載附件
        prompt: 自訂 Claude 提示詞
        skip_docker: 僅準備 specs/repo，不啟動 Docker
        dry_run: 顯示計畫不執行

    Returns:
        TaskResult 執行結果
    """
    start_time = time.time()
    project_root = Path(__file__).parent.parent.resolve()
    work_dir = config.output_dir / f"work-item-{work_item_id}"
    specs_dir = work_dir / "specs"
    repo_dir = work_dir / "repo"
    logs_dir = work_dir / "logs"

    result = TaskResult(
        status="success",
        work_item_id=work_item_id,
        specs_path=str(specs_dir),
        repo_path=str(repo_dir),
        logs_path=str(logs_dir),
    )

    if dry_run:
        _progress("=== Dry Run 模式 ===")
        _progress(f"  Work Item ID : {work_item_id}")
        _progress(f"  Repo URL     : {repo_url}")
        _progress(f"  Output Dir   : {config.output_dir}")
        _progress(f"  Skip Docker  : {skip_docker}")
        _progress(f"  Prompt       : {prompt or docker_manager.DEFAULT_PROMPT}")
        _progress(f"  Specs Path   : {specs_dir}")
        _progress(f"  Repo Path    : {repo_dir}")
        _progress(f"  Logs Path    : {logs_dir}")
        result.phases_completed.append("dry_run")
        result.duration_seconds = time.time() - start_time
        return result

    # --- [1/7] 環境檢查 ---
    _progress("[1/7] 環境檢查 ...")
    try:
        if not skip_docker:
            docker_manager.check_docker_available()
            _progress("  Docker daemon 正常")
        else:
            _progress("  跳過 Docker 檢查（--skip-docker）")
        result.phases_completed.append("preflight")
    except Exception as e:
        result.status = "error"
        result.errors.append(f"環境檢查失敗：{e}")
        result.duration_seconds = time.time() - start_time
        return result

    # --- [2/7] Skills repo ---
    _progress("[2/7] Skills repo ...")
    try:
        if not skip_docker:
            skills_path = docker_manager.ensure_skills_repo(project_root)
            _progress(f"  Skills repo: {skills_path}")
        else:
            _progress("  跳過 Skills repo（--skip-docker）")
            skills_path = project_root / "skills-repo"
        result.phases_completed.append("skills_repo")
    except Exception as e:
        result.status = "error"
        result.errors.append(f"Skills repo 操作失敗：{e}")
        result.duration_seconds = time.time() - start_time
        return result

    # --- [3/7] 取得 Work Item ---
    _progress(f"[3/7] 取得 Work Item #{work_item_id} ...")
    try:
        ado_client = AzureDevOpsClient(config.pat, config.org, config.project)
        work_item = ado_client.get_work_item(work_item_id)
        result.work_item_title = work_item.title
        _progress(f"  標題：{work_item.title}")
        _progress(f"  類型：{work_item.type} | 狀態：{work_item.state}")
        result.phases_completed.append("fetch_work_item")
    except Exception as e:
        result.status = "error"
        result.errors.append(f"取得 Work Item 失敗：{e}")
        result.duration_seconds = time.time() - start_time
        return result

    # --- [4/7] 生成 specs ---
    _progress("[4/7] 生成 specs ...")
    try:
        parent = ado_client.get_parent(work_item)
        if parent:
            _progress(f"  Parent: #{parent.id} {parent.title}")

        generate_work_item_info(work_item, parent, specs_dir / "_work-item-info.md")
        _progress("  已生成 _work-item-info.md")

        if not no_download:
            attachments = ado_client.list_attachments(work_item, all_attachments)
            if attachments:
                _progress(f"  下載 {len(attachments)} 個附件 ...")
                for att in attachments:
                    dl_result = ado_client.download_attachment(att, specs_dir)
                    if dl_result:
                        _progress(f"    [v] {att.name}")
                    else:
                        result.warnings.append(f"附件下載失敗：{att.name}")
            else:
                _progress("  無符合條件的附件")
        else:
            _progress("  跳過附件下載（--no-download）")

        result.phases_completed.append("generate_specs")
    except Exception as e:
        result.status = "error"
        result.errors.append(f"生成 specs 失敗：{e}")
        result.duration_seconds = time.time() - start_time
        return result

    # --- [5/7] Clone repo ---
    _progress(f"[5/7] Clone repo ...")
    try:
        _progress(f"  {repo_url}")
        clone_success = clone_repo(repo_url, repo_dir, branch)
        if not clone_success:
            raise RuntimeError("git clone 失敗")
        _progress("  [v] Clone 完成")

        feature_branch_name = f"feature/{work_item_id}-{slugify(work_item.title)}"
        if create_feature_branch(repo_dir, feature_branch_name):
            result.branch_name = feature_branch_name
            _progress(f"  [v] Feature branch: {feature_branch_name}")
        else:
            result.warnings.append("Feature branch 建立失敗")
            _progress("  [x] Feature branch 建立失敗")

        result.phases_completed.append("clone_repo")
    except Exception as e:
        result.status = "error"
        result.errors.append(f"Clone repo 失敗：{e}")
        result.duration_seconds = time.time() - start_time
        return result

    # --- 若 skip_docker，到此結束 ---
    if skip_docker:
        _progress("=== 完成（skip-docker 模式）===")
        result.duration_seconds = time.time() - start_time
        return result

    # --- [6/7] Docker 容器 ---
    _progress("[6/7] Docker 容器 ...")
    try:
        docker_manager.ensure_docker_image(project_root)
        docker_manager.restart_container(
            project_root=project_root,
            specs_path=specs_dir,
            repo_path=repo_dir,
            logs_path=logs_dir,
            skills_path=skills_path,
            work_item_id=work_item_id,
        )
        _progress("  [v] 容器已啟動")
        result.phases_completed.append("docker_start")
    except Exception as e:
        result.status = "error"
        result.errors.append(f"Docker 容器操作失敗：{e}")
        result.duration_seconds = time.time() - start_time
        return result

    # --- [7/7] Claude Code ---
    _progress("[7/7] Claude Code ...")
    try:
        claude_prompt = prompt or docker_manager.DEFAULT_PROMPT
        output = docker_manager.run_claude_in_container(claude_prompt)
        _progress("  [v] Claude Code 執行完成")

        pr_url = docker_manager.extract_pr_url(output)
        if pr_url:
            result.pr_url = pr_url
            _progress(f"  [v] PR: {pr_url}")
        else:
            result.warnings.append("未偵測到 PR URL")
            _progress("  [!] 未偵測到 PR URL")

        result.phases_completed.append("claude_exec")
    except Exception as e:
        result.status = "error"
        result.errors.append(f"Claude Code 執行失敗：{e}")
        result.duration_seconds = time.time() - start_time
        return result

    _progress("=== 任務完成 ===")
    result.duration_seconds = time.time() - start_time
    return result
