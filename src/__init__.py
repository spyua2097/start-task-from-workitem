"""
start-task-from-workitem 核心模組

提供 Azure DevOps Work Item 拉取、Git 操作、規格生成、Docker 管理等功能。
"""

from .models import Config, WorkItem, Attachment, ParentInfo, TaskResult
from .ado_client import AzureDevOpsClient
from .git_client import clone_repo, create_feature_branch
from .spec_generator import generate_work_item_info
from .utils import html_to_text, slugify
from . import docker_manager
from .run_task_core import run_task

__all__ = [
    # Models
    "Config",
    "WorkItem",
    "Attachment",
    "ParentInfo",
    "TaskResult",
    # ADO Client
    "AzureDevOpsClient",
    # Git Client
    "clone_repo",
    "create_feature_branch",
    # Spec Generator
    "generate_work_item_info",
    # Utils
    "html_to_text",
    "slugify",
    # Docker Manager
    "docker_manager",
    # Run Task Core
    "run_task",
]
