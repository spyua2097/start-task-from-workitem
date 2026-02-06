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
