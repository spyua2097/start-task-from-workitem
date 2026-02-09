"""
models.py - 資料類別定義
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class Config:
    """應用程式設定。"""
    pat: str
    org: str
    project: str
    output_dir: Path


@dataclass
class WorkItem:
    """Azure DevOps Work Item 資料結構。"""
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
    """Work Item 附件資訊。"""
    name: str
    url: str


@dataclass
class ParentInfo:
    """Parent Work Item 簡要資訊。"""
    id: int
    title: str


@dataclass
class TaskResult:
    """端到端任務執行結果，用於 JSON 輸出。"""
    status: str  # "success" | "error"
    work_item_id: int
    work_item_title: str = ""
    branch_name: str = ""
    pr_url: str = ""
    specs_path: str = ""
    repo_path: str = ""
    logs_path: str = ""
    phases_completed: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    duration_seconds: float = 0.0

    def to_dict(self) -> dict:
        """轉為 camelCase dict（對接 JS 前端）。"""
        return {
            "status": self.status,
            "workItemId": self.work_item_id,
            "workItemTitle": self.work_item_title,
            "branchName": self.branch_name,
            "prUrl": self.pr_url,
            "specsPath": self.specs_path,
            "repoPath": self.repo_path,
            "logsPath": self.logs_path,
            "phasesCompleted": self.phases_completed,
            "errors": self.errors,
            "warnings": self.warnings,
            "durationSeconds": self.duration_seconds,
        }
