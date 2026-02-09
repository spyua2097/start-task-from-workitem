"""
ado_client.py - Azure DevOps API 客戶端
"""

import base64
from pathlib import Path
from typing import Optional

import requests

from .models import WorkItem, Attachment, ParentInfo


class AzureDevOpsClient:
    """Azure DevOps REST API 封裝。"""

    def __init__(self, pat: str, org: str, project: str):
        """
        初始化 Azure DevOps 客戶端。

        Args:
            pat: Personal Access Token
            org: 組織名稱或完整 URL
            project: 專案名稱
        """
        self.org = org
        self.project = project
        self._session = self._create_session(pat)
        self._api_base = self._build_api_base(org)

    @staticmethod
    def _create_session(pat: str) -> requests.Session:
        """建立帶有認證 header 的 requests Session。"""
        session = requests.Session()
        token = base64.b64encode(f":{pat}".encode()).decode()
        session.headers.update({
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
        })
        return session

    @staticmethod
    def _build_api_base(org: str) -> str:
        """組合 API base URL。支援完整 URL 或僅組織名稱。"""
        if org.startswith("https://"):
            return org.rstrip("/")
        return f"https://dev.azure.com/{org}"

    def get_work_item(self, item_id: int) -> WorkItem:
        """
        從 ADO REST API 取得 Work Item 詳情。

        Args:
            item_id: Work Item ID

        Returns:
            WorkItem 資料物件

        Raises:
            SystemExit: 當 Work Item 不存在或認證失敗時
            requests.RequestException: 網路或 HTTP 錯誤
        """
        url = f"{self._api_base}/{self.project}/_apis/wit/workitems/{item_id}"
        params = {"$expand": "relations", "api-version": "7.0"}

        resp = self._session.get(url, params=params)
        if resp.status_code == 404:
            raise ValueError(f"Work Item #{item_id} 不存在")
        if resp.status_code == 401:
            raise PermissionError("認證失敗。請確認 PAT 是否正確且未過期。")
        if resp.status_code != 200:
            raise RuntimeError(f"取得 Work Item 失敗（HTTP {resp.status_code}）：{resp.text[:500]}")

        data = resp.json()
        fields = data.get("fields", {})

        assigned_to_field = fields.get("System.AssignedTo", {})
        if isinstance(assigned_to_field, dict):
            assigned_to = assigned_to_field.get("displayName", "")
        else:
            assigned_to = str(assigned_to_field) if assigned_to_field else ""

        work_item_url = f"{self._api_base}/{self.project}/_workitems/edit/{item_id}"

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

    def get_parent(self, work_item: WorkItem) -> Optional[ParentInfo]:
        """
        從 relations 找到 Parent Work Item 並取得標題。

        Args:
            work_item: 要查詢 parent 的 Work Item

        Returns:
            ParentInfo 或 None
        """
        for rel in work_item.relations:
            if rel.get("rel") == "System.LinkTypes.Hierarchy-Reverse":
                parent_url = rel.get("url", "")
                if not parent_url:
                    continue
                try:
                    resp = self._session.get(parent_url, params={"api-version": "7.0"})
                    if resp.status_code == 200:
                        data = resp.json()
                        parent_id = data.get("id", 0)
                        parent_title = data.get("fields", {}).get("System.Title", "")
                        return ParentInfo(id=parent_id, title=parent_title)
                except requests.RequestException:
                    pass
        return None

    def list_attachments(self, work_item: WorkItem, all_types: bool = False) -> list[Attachment]:
        """
        從 Work Item relations 中篩選附件。

        Args:
            work_item: Work Item 資料
            all_types: 是否包含所有類型（預設僅 .md/.txt/.pdf）

        Returns:
            附件列表
        """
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

            if not all_types:
                ext = Path(name).suffix.lower()
                if ext not in allowed_ext:
                    continue

            attachments.append(Attachment(name=name, url=url))

        return attachments

    def download_attachment(self, attachment: Attachment, target_dir: Path) -> Optional[Path]:
        """
        下載單一附件到指定目錄。

        Args:
            attachment: 附件資訊
            target_dir: 目標目錄

        Returns:
            下載成功的檔案路徑，失敗時返回 None
        """
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / attachment.name

        try:
            resp = self._session.get(attachment.url, stream=True)
            resp.raise_for_status()
            with open(target_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)
            return target_path
        except requests.RequestException as e:
            print(f"  警告：下載 {attachment.name} 失敗 - {e}")
            return None
