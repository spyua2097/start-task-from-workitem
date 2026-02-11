"""
task_manager.py - 任務狀態管理（掃描目錄、推斷狀態、背景執行）
"""

import json
import logging
import os
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from .ado_client import AzureDevOpsClient
from .models import WorkItem

logger = logging.getLogger(__name__)


class TaskManager:
    """管理本地 work-item-*/ 目錄的任務狀態。"""

    def __init__(self, base_dir: Path, ado_client: Optional[AzureDevOpsClient] = None):
        self.base_dir = base_dir
        self.ado_client = ado_client
        self._running_tasks: set[int] = set()
        self._running_processes: dict[int, subprocess.Popen] = {}

    # ------------------------------------------------------------------
    # 公開方法
    # ------------------------------------------------------------------

    def list_tasks(self) -> list[dict]:
        """掃描 work-item-*/ 目錄，推斷每個任務的狀態。"""
        tasks = []
        for d in sorted(self.base_dir.iterdir()):
            if not d.is_dir():
                continue
            m = re.match(r"^work-item-(\d+)$", d.name)
            if not m:
                continue
            work_item_id = int(m.group(1))
            tasks.append(self._build_task_summary(work_item_id, d))
        return tasks

    def get_task_detail(self, work_item_id: int) -> Optional[dict]:
        """取得單一任務的詳細資訊（含 specs 摘要）。"""
        task_dir = self.base_dir / f"work-item-{work_item_id}"
        if not task_dir.is_dir():
            return None

        summary = self._build_task_summary(work_item_id, task_dir)

        # 讀取 _work-item-info.md 摘要
        info_path = task_dir / "specs" / "_work-item-info.md"
        if info_path.exists():
            summary["specs_content"] = info_path.read_text(encoding="utf-8")
        else:
            summary["specs_content"] = ""

        # 列出 specs 中的附件
        specs_dir = task_dir / "specs"
        if specs_dir.is_dir():
            summary["specs_files"] = [
                f.name for f in sorted(specs_dir.iterdir())
                if f.is_file() and f.name != "_work-item-info.md"
            ]
        else:
            summary["specs_files"] = []

        return summary

    def get_task_logs(self, work_item_id: int) -> list[dict]:
        """讀取最新的 session JSONL，回傳格式化的事件列表。"""
        jsonl_path = self._find_latest_session(work_item_id)
        if not jsonl_path:
            return []

        events = []
        for line in _read_lines(jsonl_path):
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            events.append(_format_log_event(event))
        return [e for e in events if e is not None]

    def get_task_files(self, work_item_id: int) -> list[dict]:
        """從 repo/ 目錄的 git diff 取得檔案變更。"""
        repo_dir = self.base_dir / f"work-item-{work_item_id}" / "repo"
        if not repo_dir.is_dir():
            return []

        try:
            # 取得目前分支與 main/master 的差異
            base_branch = _detect_base_branch(repo_dir)
            result = subprocess.run(
                ["git", "-C", str(repo_dir), "diff", "--stat", base_branch],
                capture_output=True, text=True, encoding="utf-8", timeout=15,
            )
            if result.returncode != 0:
                # fallback: 嘗試 diff HEAD
                result = subprocess.run(
                    ["git", "-C", str(repo_dir), "diff", "--stat", "HEAD"],
                    capture_output=True, text=True, encoding="utf-8", timeout=15,
                )

            files = []
            for line in result.stdout.strip().splitlines():
                # 格式: " file.py | 10 ++---"
                m = re.match(r"^\s*(.+?)\s*\|\s*(\d+)", line)
                if m:
                    filepath = m.group(1).strip()
                    changes = int(m.group(2))
                    files.append({"file": filepath, "changes": changes})
            return files
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return []

    def get_pipeline_steps(self, work_item_id: int) -> list[dict]:
        """從 JSONL log 推斷 pipeline 步驟進度。"""
        task_dir = self.base_dir / f"work-item-{work_item_id}"
        specs_exists = (task_dir / "specs" / "_work-item-info.md").exists()
        jsonl_path = self._find_latest_session(work_item_id)

        steps = [
            {"name": "讀取 Story Card", "status": "done" if specs_exists else "pending"},
            {"name": "啟動容器", "status": "pending"},
            {"name": "載入 Skill", "status": "pending"},
            {"name": "Claude Code 開發", "status": "pending"},
            {"name": "執行測試", "status": "pending"},
            {"name": "發送 PR", "status": "pending"},
        ]

        if not jsonl_path:
            return steps

        has_assistant = False
        has_tool_use = False
        has_test = False
        has_pr = False
        has_result = False

        for line in _read_lines(jsonl_path):
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue

            etype = event.get("type", "")

            if etype == "system" and event.get("subtype") == "init":
                steps[1]["status"] = "done"  # 容器已啟動

            if etype == "assistant":
                has_assistant = True
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use":
                        has_tool_use = True
                        cmd = block.get("input", {}).get("command", "")
                        if _is_test_command(cmd):
                            has_test = True
                        if "gh pr create" in cmd or "gh pr " in cmd:
                            has_pr = True

            if etype == "result":
                has_result = True

        if has_assistant:
            steps[2]["status"] = "done"  # 載入 Skill
        if has_tool_use:
            steps[3]["status"] = "done" if has_result else "running"
        if has_test:
            steps[4]["status"] = "done"
        if has_pr:
            steps[5]["status"] = "done"

        return steps

    def dispatch_task(self, work_item_id: int, repo_url: str, options: dict | None = None) -> dict:
        """背景執行 start_task.py + docker exec。"""
        # 檢查是否已有執行中的任務（涵蓋整個 dispatch 生命週期）
        if work_item_id in self._running_tasks:
            return {"ok": False, "error": "任務正在執行中"}

        options = options or {}
        self._running_tasks.add(work_item_id)

        def _run():
            task_dir = self.base_dir / f"work-item-{work_item_id}"
            log_fh = None

            try:
                # Step 1: 執行 start_task.py 準備環境
                self._dispatch_log(work_item_id, f"Step 1: 執行 start_task.py (repo={repo_url})")
                result = subprocess.run(
                    ["python", "start_task.py", str(work_item_id), "--repo", repo_url],
                    cwd=str(self.base_dir),
                    capture_output=True, text=True, encoding="utf-8", timeout=600,
                )
                if result.returncode != 0:
                    self._dispatch_log(work_item_id, f"ERROR: start_task.py 失敗 (exit={result.returncode})")
                    self._dispatch_log(work_item_id, result.stderr[-500:] if result.stderr else "(no stderr)")
                    return
                self._dispatch_log(work_item_id, "Step 1 完成: specs 與 repo 已準備")

                # 驗證目錄存在
                if not (task_dir / "specs").is_dir():
                    self._dispatch_log(work_item_id, "ERROR: specs/ 目錄未建立")
                    return

                # Step 2: 設定環境變數 (繼承完整系統環境)
                env = os.environ.copy()
                env.update({
                    "SPECS_PATH": str(task_dir / "specs"),
                    "REPO_PATH": str(task_dir / "repo"),
                    "LOGS_PATH": str(task_dir / "logs"),
                    "SKILLS_PATH": str(self.base_dir / "skills-repo"),
                    "WORK_ITEM_ID": str(work_item_id),
                })

                (task_dir / "logs").mkdir(parents=True, exist_ok=True)

                # Step 3: 重新啟動 container
                self._dispatch_log(work_item_id, "Step 2: docker-compose down")
                subprocess.run(
                    ["docker-compose", "down"],
                    cwd=str(self.base_dir), env=env,
                    capture_output=True, text=True, timeout=60,
                )

                self._dispatch_log(work_item_id, "Step 3: docker-compose up -d")
                result = subprocess.run(
                    ["docker-compose", "up", "-d"],
                    cwd=str(self.base_dir), env=env,
                    capture_output=True, text=True, timeout=120,
                )
                if result.returncode != 0:
                    self._dispatch_log(work_item_id, "ERROR: docker-compose up 失敗")
                    self._dispatch_log(work_item_id, result.stderr[-500:] if result.stderr else "")
                    return

                # Step 4: 等待容器就緒
                self._dispatch_log(work_item_id, "Step 4: 等待容器就緒...")
                for attempt in range(10):
                    check = subprocess.run(
                        ["docker", "exec", "claude-worker", "echo", "ready"],
                        capture_output=True, text=True, timeout=10,
                    )
                    if check.returncode == 0:
                        break
                    time.sleep(2)
                else:
                    self._dispatch_log(work_item_id, "ERROR: 容器未就緒 (10 次重試失敗)")
                    return
                self._dispatch_log(work_item_id, "容器已就緒")

                # Step 5: 執行 Claude Code
                prompt = options.get(
                    "prompt",
                    "請讀取 /workspace/specs 中的 Taskfile（檔名以 TASK- 開頭的 .md 檔），"
                    "依照其中「具體執行步驟」章節的指示，在 /workspace/repo 中完成所有工作。"
                    "可參考 /workspace/skills 中的範例。",
                )

                log_name = f"session-{datetime.now().strftime('%Y%m%d-%H%M%S')}.jsonl"
                log_file = task_dir / "logs" / log_name

                self._dispatch_log(work_item_id, f"Step 5: 啟動 Claude Code → {log_name}")

                # 用 line-buffered 寫入，讓前端能即時讀取 JSONL
                log_fh = open(str(log_file), "w", encoding="utf-8", buffering=1)
                proc = subprocess.Popen(
                    [
                        "docker", "exec", "claude-worker",
                        "claude", "--print", "--verbose",
                        "--output-format", "stream-json",
                        "--dangerously-skip-permissions",
                        prompt,
                    ],
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    cwd=str(self.base_dir),
                    env=env,
                )
                self._running_processes[work_item_id] = proc

                # 等待完成（在背景 thread 中等）
                proc.wait()
                self._dispatch_log(work_item_id, f"Claude Code 結束 (exit={proc.returncode})")

            except Exception as e:
                self._dispatch_log(work_item_id, f"EXCEPTION: {e}")
                logger.exception(f"[Task #{work_item_id}] dispatch 失敗")
            finally:
                self._running_tasks.discard(work_item_id)
                if log_fh and not log_fh.closed:
                    log_fh.close()

        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
        return {"ok": True, "message": f"任務 #{work_item_id} 已派發"}

    def query_ado_stories(self, iteration: str = "") -> list[dict]:
        """從 ADO 查詢可用的 Story/Task 清單。"""
        if not self.ado_client:
            return []

        try:
            wiql = (
                "SELECT [System.Id], [System.Title], [System.WorkItemType], "
                "[System.State], [System.AssignedTo], [System.IterationPath] "
                "FROM workitems WHERE [System.WorkItemType] IN ('User Story', 'Task', 'Bug') "
                "AND [System.State] <> 'Closed' AND [System.State] <> 'Removed' "
                f"AND [System.AreaPath] UNDER '{self.ado_client.project}' "
            )
            if iteration:
                wiql += f"AND [System.IterationPath] UNDER '{iteration}' "
            wiql += "ORDER BY [System.ChangedDate] DESC"

            url = f"{self.ado_client._api_base}/{self.ado_client.project}/_apis/wit/wiql"
            resp = self.ado_client._session.post(
                url,
                json={"query": wiql},
                params={"api-version": "7.0", "$top": "200"},
            )
            if resp.status_code != 200:
                return []

            data = resp.json()
            work_item_ids = [wi["id"] for wi in data.get("workItems", [])[:200]]
            if not work_item_ids:
                return []

            # Batch 取得 work item 詳情
            ids_param = ",".join(str(i) for i in work_item_ids)
            detail_url = (
                f"{self.ado_client._api_base}/{self.ado_client.project}"
                f"/_apis/wit/workitems?ids={ids_param}"
                f"&fields=System.Id,System.Title,System.WorkItemType,"
                f"System.State,System.AssignedTo,System.IterationPath"
                f"&api-version=7.0"
            )
            detail_resp = self.ado_client._session.get(detail_url)
            if detail_resp.status_code != 200:
                return []

            stories = []
            for wi in detail_resp.json().get("value", []):
                fields = wi.get("fields", {})
                assigned = fields.get("System.AssignedTo", {})
                if isinstance(assigned, dict):
                    assigned = assigned.get("displayName", "")
                stories.append({
                    "id": wi.get("id"),
                    "title": fields.get("System.Title", ""),
                    "type": fields.get("System.WorkItemType", ""),
                    "state": fields.get("System.State", ""),
                    "assigned_to": assigned or "",
                    "iteration": fields.get("System.IterationPath", ""),
                })
            return stories
        except Exception as e:
            print(f"[TaskManager] ADO 查詢失敗: {e}")
            return []

    # ------------------------------------------------------------------
    # 內部方法
    # ------------------------------------------------------------------

    def _dispatch_log(self, work_item_id: int, msg: str):
        """寫入 dispatch 進度 log。"""
        log_dir = self.base_dir / f"work-item-{work_item_id}" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "dispatch.log"
        timestamp = datetime.now().strftime("%H:%M:%S")
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {msg}\n")
        logger.info(f"[Task #{work_item_id}] {msg}")

    def _build_task_summary(self, work_item_id: int, task_dir: Path) -> dict:
        """組合單一任務的摘要資訊。"""
        status = self._infer_status(work_item_id, task_dir)
        title = self._read_title(task_dir)
        jsonl_path = self._find_latest_session(work_item_id)
        cost = 0.0
        duration_s = 0.0
        num_turns = 0
        started_at = ""

        if jsonl_path:
            stats = _extract_result_stats(jsonl_path)
            cost = stats.get("cost_usd", 0.0)
            duration_s = stats.get("duration_s", 0.0)
            num_turns = stats.get("num_turns", 0)
            # 從 session 檔名解析開始時間：session-YYYYMMDD-HHMMSS.jsonl
            m = re.match(r"session-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})\.jsonl$", jsonl_path.name)
            if m:
                started_at = f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}:{m.group(6)}"

        return {
            "id": work_item_id,
            "title": title,
            "status": status,
            "cost_usd": cost,
            "duration_s": duration_s,
            "num_turns": num_turns,
            "started_at": started_at,
            "has_specs": (task_dir / "specs" / "_work-item-info.md").exists(),
            "has_repo": (task_dir / "repo").is_dir(),
            "has_logs": jsonl_path is not None,
        }

    def _infer_status(self, work_item_id: int, task_dir: Path) -> str:
        """推斷任務狀態。"""
        # 正在執行的任務（涵蓋 dispatch 全流程）
        if work_item_id in self._running_tasks:
            return "running"
        # 正在執行的 process（向後相容）
        if work_item_id in self._running_processes:
            proc = self._running_processes[work_item_id]
            if proc.poll() is None:
                return "running"

        jsonl_path = self._find_latest_session(work_item_id)
        if jsonl_path:
            if _has_result_event(jsonl_path):
                return "done"
            # 有 session 檔但無 result → 可能正在執行或異常中斷
            return "running"

        if (task_dir / "specs").is_dir():
            return "queued"

        return "idle"

    def _read_title(self, task_dir: Path) -> str:
        """從 _work-item-info.md 讀取標題。"""
        info_path = task_dir / "specs" / "_work-item-info.md"
        if not info_path.exists():
            return ""
        try:
            first_line = info_path.read_text(encoding="utf-8").split("\n", 1)[0]
            # 格式: "# Work Item #12345 - Title"
            m = re.match(r"^#\s*Work Item #\d+\s*-\s*(.+)$", first_line)
            return m.group(1).strip() if m else first_line.lstrip("# ").strip()
        except Exception:
            return ""

    def _find_latest_session(self, work_item_id: int) -> Optional[Path]:
        """找到最新的 session JSONL 檔。"""
        logs_dir = self.base_dir / f"work-item-{work_item_id}" / "logs"
        if not logs_dir.is_dir():
            return None
        sessions = sorted(logs_dir.glob("session-*.jsonl"), reverse=True)
        return sessions[0] if sessions else None


# ======================================================================
# 工具函數（模組層級）
# ======================================================================

def _read_lines(path: Path) -> list[str]:
    """讀取檔案，自動偵測編碼（處理 PowerShell Tee-Object 的 UTF-16 LE）。"""
    raw = path.read_bytes()
    if raw[:2] == b"\xff\xfe":
        text = raw.decode("utf-16")
    elif raw[:2] == b"\xfe\xff":
        text = raw.decode("utf-16")
    elif raw[:3] == b"\xef\xbb\xbf":
        text = raw[3:].decode("utf-8")
    else:
        text = raw.decode("utf-8")
    return text.splitlines()


def _has_result_event(jsonl_path: Path) -> bool:
    """檢查 JSONL 是否包含 result 事件。"""
    try:
        for line in _read_lines(jsonl_path):
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
                if event.get("type") == "result":
                    return True
            except json.JSONDecodeError:
                continue
    except Exception:
        pass
    return False


def _extract_result_stats(jsonl_path: Path) -> dict:
    """從 JSONL 的 result 事件擷取統計。"""
    stats = {"cost_usd": 0.0, "duration_s": 0.0, "num_turns": 0}
    try:
        for line in _read_lines(jsonl_path):
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
                if event.get("type") == "result":
                    stats["cost_usd"] = event.get("total_cost_usd", 0.0) or event.get("cost_usd", 0.0)
                    duration_ms = event.get("duration_ms", 0)
                    stats["duration_s"] = duration_ms / 1000 if duration_ms else 0.0
                    stats["num_turns"] = event.get("num_turns", 0)
                    break
            except json.JSONDecodeError:
                continue
    except Exception:
        pass
    return stats


def _format_log_event(event: dict) -> Optional[dict]:
    """將 JSONL 事件格式化為前端可用的格式。"""
    etype = event.get("type", "")

    if etype == "system" and event.get("subtype") == "init":
        return {
            "type": "system",
            "text": f"Session 啟動 (model: {event.get('model', 'unknown')})",
            "timestamp": None,
        }

    if etype == "assistant":
        msg = event.get("message", {})
        blocks = msg.get("content", [])
        parts = []
        for block in blocks:
            btype = block.get("type", "")
            if btype == "text":
                text = block.get("text", "").strip()
                if text:
                    parts.append({"type": "text", "content": text})
            elif btype == "tool_use":
                name = block.get("name", "unknown")
                inp = block.get("input", {})
                # 簡化 tool input 顯示
                summary = _summarize_tool_input(name, inp)
                parts.append({"type": "tool_use", "tool": name, "summary": summary})
        if parts:
            return {"type": "assistant", "parts": parts, "timestamp": None}

    if etype == "result":
        cost = event.get("total_cost_usd", 0.0) or event.get("cost_usd", 0.0)
        turns = event.get("num_turns", 0)
        duration_ms = event.get("duration_ms", 0)
        return {
            "type": "result",
            "text": f"完成 — Cost: ${cost:.4f}, Turns: {turns}, Duration: {duration_ms / 1000:.1f}s",
            "timestamp": None,
        }

    return None


def _summarize_tool_input(tool_name: str, inp: dict) -> str:
    """簡化 tool input 為一行摘要。"""
    if tool_name == "Bash":
        cmd = inp.get("command", "")
        return cmd[:120] + ("..." if len(cmd) > 120 else "")
    if tool_name in ("Read", "Glob", "Grep"):
        path = inp.get("file_path", "") or inp.get("path", "") or inp.get("pattern", "")
        return str(path)[:120]
    if tool_name in ("Edit", "Write"):
        path = inp.get("file_path", "")
        return str(path)[:120]
    # 預設：JSON 摘要
    s = json.dumps(inp, ensure_ascii=False)
    return s[:120] + ("..." if len(s) > 120 else "")


def _detect_base_branch(repo_dir: Path) -> str:
    """偵測 repo 的基底分支（main 或 master）。"""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_dir), "branch", "-a"],
            capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        branches = result.stdout
        if "remotes/origin/main" in branches:
            return "origin/main"
        if "remotes/origin/master" in branches:
            return "origin/master"
    except Exception:
        pass
    return "HEAD~1"


def _is_test_command(cmd: str) -> bool:
    """判斷是否為測試指令。"""
    test_patterns = ["mvn test", "npm test", "pytest", "jest", "gradle test", "dotnet test"]
    cmd_lower = cmd.lower()
    return any(p in cmd_lower for p in test_patterns)
