#!/usr/bin/env python3
"""
server.py - Agentic DevOps Platform Web Server

啟動方式：python server.py（開發用，port 5000）
"""

import os
import sys
from pathlib import Path

try:
    from flask import Flask, jsonify, request, send_from_directory
except ImportError:
    print("錯誤：缺少 flask 套件。請執行 pip install -r requirements.txt")
    sys.exit(1)

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from src import AzureDevOpsClient, TaskManager

# ---------------------------------------------------------------------------
# 初始化
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).parent.resolve()

if load_dotenv is not None:
    env_path = BASE_DIR / ".env"
    if env_path.exists():
        load_dotenv(env_path)

# 建立 ADO Client（如果有設定 PAT）
ado_client = None
pat = os.environ.get("AZURE_DEVOPS_PAT", "")
org = os.environ.get("AZURE_DEVOPS_ORG", "")
project = os.environ.get("AZURE_DEVOPS_PROJECT", "")
if pat and org and project:
    ado_client = AzureDevOpsClient(pat, org, project)

task_manager = TaskManager(BASE_DIR, ado_client)

# ---------------------------------------------------------------------------
# Flask App
# ---------------------------------------------------------------------------

app = Flask(__name__, static_folder=None)


@app.route("/")
def index():
    """提供 web/index.html。"""
    return send_from_directory(str(BASE_DIR / "web"), "index.html")


@app.route("/api/tasks", methods=["GET"])
def api_list_tasks():
    """任務列表（含狀態）。"""
    tasks = task_manager.list_tasks()
    return jsonify(tasks)


@app.route("/api/tasks/<int:work_item_id>", methods=["GET"])
def api_get_task(work_item_id: int):
    """單一任務詳情。"""
    detail = task_manager.get_task_detail(work_item_id)
    if detail is None:
        return jsonify({"error": f"找不到任務 #{work_item_id}"}), 404
    return jsonify(detail)


@app.route("/api/tasks/<int:work_item_id>/logs", methods=["GET"])
def api_get_task_logs(work_item_id: int):
    """Session log 事件。"""
    logs = task_manager.get_task_logs(work_item_id)
    return jsonify(logs)


@app.route("/api/tasks/<int:work_item_id>/files", methods=["GET"])
def api_get_task_files(work_item_id: int):
    """檔案變更。"""
    files = task_manager.get_task_files(work_item_id)
    return jsonify(files)


@app.route("/api/tasks/<int:work_item_id>/pipeline", methods=["GET"])
def api_get_task_pipeline(work_item_id: int):
    """Pipeline 步驟。"""
    steps = task_manager.get_pipeline_steps(work_item_id)
    return jsonify(steps)


@app.route("/api/tasks", methods=["POST"])
def api_dispatch_task():
    """派發新任務。"""
    body = request.get_json(silent=True) or {}
    work_item_id = body.get("work_item_id")
    repo_url = body.get("repo_url")
    if not work_item_id or not repo_url:
        return jsonify({"error": "需要 work_item_id 和 repo_url"}), 400

    try:
        work_item_id = int(work_item_id)
    except (ValueError, TypeError):
        return jsonify({"error": "work_item_id 必須是數字"}), 400

    result = task_manager.dispatch_task(work_item_id, repo_url, body.get("options"))
    status_code = 200 if result.get("ok") else 409
    return jsonify(result), status_code


@app.route("/api/ado/stories", methods=["GET"])
def api_ado_stories():
    """從 ADO 查詢可用 Story。"""
    iteration = request.args.get("iteration", "")
    stories = task_manager.query_ado_stories(iteration)
    return jsonify(stories)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"=== Agentic DevOps Platform ===")
    print(f"啟動 Web Server: http://localhost:{port}")
    if ado_client:
        print(f"ADO 連線: {org}/{project}")
    else:
        print("警告: 未設定 ADO 連線（缺少 PAT/ORG/PROJECT 環境變數）")
    print()
    app.run(host="0.0.0.0", port=port, debug=True)
