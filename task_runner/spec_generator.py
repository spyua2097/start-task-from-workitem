"""
spec_generator.py - 規格檔案生成
"""

from datetime import datetime
from pathlib import Path
from typing import Optional

from .models import WorkItem, ParentInfo
from .utils import html_to_text


def generate_work_item_info(
    work_item: WorkItem,
    parent: Optional[ParentInfo],
    target_path: Path
) -> Path:
    """
    生成 _work-item-info.md 摘要檔。

    Args:
        work_item: Work Item 資料
        parent: Parent Work Item 資訊（可選）
        target_path: 輸出檔案路徑

    Returns:
        生成的檔案路徑
    """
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
