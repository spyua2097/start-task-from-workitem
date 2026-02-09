"""task_runner — ADO Work Item → specs → clone → Docker → Claude Code"""

from .models import Config, WorkItem, Attachment, ParentInfo, TaskResult
from .ado_client import AzureDevOpsClient
from .git_client import clone_repo, create_feature_branch
from .spec_generator import generate_work_item_info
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
    # Run Task Core
    "run_task",
]
