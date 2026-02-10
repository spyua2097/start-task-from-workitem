"""
start-task-from-workitem 核心模組

提供 Azure DevOps Work Item 拉取、Git 操作、規格生成等功能。
"""

from .models import Config, WorkItem, Attachment, ParentInfo
from .ado_client import AzureDevOpsClient
from .git_client import clone_repo, create_feature_branch
from .spec_generator import generate_work_item_info
from .task_manager import TaskManager
from .utils import html_to_text, slugify

__all__ = [
    # Models
    "Config",
    "WorkItem",
    "Attachment",
    "ParentInfo",
    # ADO Client
    "AzureDevOpsClient",
    # Git Client
    "clone_repo",
    "create_feature_branch",
    # Spec Generator
    "generate_work_item_info",
    # Task Manager
    "TaskManager",
    # Utils
    "html_to_text",
    "slugify",
]
