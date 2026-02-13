# 我用 AI Agent 自動完成 Azure DevOps 的開發任務 — Agentic DevOps Platform 實作分享

> 從 Work Item 到 Pull Request，全程自動化。一個結合 Azure DevOps、GitHub、Docker 與 Claude Code 的 AI 驅動開發平台。

---

## 前言：為什麼我要做這個？

身為開發者，每天的工作流程大概長這樣：

1. 打開 Azure DevOps，看看被分配到哪些 Task
2. 讀 Story Card，理解需求和驗收標準
3. Clone Repo、開 Feature Branch
4. 寫 Code、跑測試
5. Commit、Push、發 PR

這些步驟很固定，但每次都要花時間做。尤其當你一天要處理多個 Task 時，光是「準備環境」就佔掉不少時間。

所以我問自己：**如果把整個流程交給 AI Agent，從讀需求到發 PR 全部自動完成，可行嗎？**

答案是：可行，而且我已經做到了。

---

## 這個平台做了什麼？

**Agentic DevOps Platform** 是一個自動化開發平台，核心流程很簡單：

> **選一個 Azure DevOps 的 Work Item → AI Agent 自動開發 → 收到一個 Pull Request**

具體來說，它能做到：

- 從 Azure DevOps 拉取 User Story / Task / Bug 的完整規格
- 自動 Clone GitHub Repo、建立 Feature Branch
- 在隔離的 Docker 容器中啟動 AI Agent（Claude Code）
- AI Agent 自主閱讀程式碼、修改檔案、執行測試、建立 Commit
- 最後自動發送 Pull Request
- Web UI 即時監控整個過程

聽起來很瘋狂？讓我帶你看看它是怎麼運作的。

---

## 架構：五個角色，一條流水線

整個系統由五個核心角色組成：

```
Azure DevOps ──→ Host (Python CLI) ──→ Docker Container ──→ GitHub
                        ↑
                    Web UI (監控)
```

### 角色一：Azure DevOps — 任務來源

所有任務從這裡開始。系統透過 ADO REST API v7.0，用 WIQL 查詢語言拉取 Work Item，包含：
- 標題、描述、驗收標準
- 父層 Story 的上下文
- 附件（設計文件、API Spec 等）

### 角色二：Python CLI — 環境準備

`start_task.py` 是整個流程的起點，負責四件事：

```bash
python start_task.py 114453 --repo https://github.com/org/repo
```

1. 從 ADO 取得 Work Item 完整資料
2. 取得 Parent Work Item（提供更大的上下文）
3. 產生結構化的 `specs/` 目錄（Markdown 格式的任務規格）
4. Clone Repo 並建立 `feature/<id>-<slug>` 分支

執行完後，你會得到這樣的目錄結構：

```
work-item-114453/
├── specs/
│   ├── _work-item-info.md      # 結構化的任務摘要
│   └── TASK-consent-001.md     # 從 ADO 下載的附件
├── repo/                        # Clone 好的 Repo（已切到 feature branch）
└── logs/                        # AI Agent 的執行紀錄
```

### 角色三：Docker Container — 隔離的開發環境

這是最關鍵的部分。AI Agent 在一個完全隔離的 Docker 容器中工作，裝了：

| 工具 | 用途 |
|------|------|
| Node.js 22 | 基底環境 |
| OpenJDK 17 + Maven | Java 專案編譯 |
| Git + GitHub CLI | 版本控制與 PR |
| Claude Code CLI | AI Agent 核心 |

容器透過 Volume Mount 與 Host 交互：

```yaml
volumes:
  - ./specs:/workspace/specs:ro      # 任務規格（唯讀）
  - ./repo:/workspace/repo:rw        # 工作目錄（讀寫）
  - ./skills:/workspace/skills:ro    # 開發模式範本（唯讀）
```

注意 `specs` 和 `skills` 是唯讀的 — AI Agent 只能在 `repo` 裡面改東西。這是一個重要的安全設計。

### 角色四：Claude Code — AI Agent

容器啟動後，Claude Code 以非互動模式執行：

```bash
claude --print --verbose \
    --output-format stream-json \
    --dangerously-skip-permissions \
    "請讀取 /workspace/specs 中的 Taskfile，
     參考 /workspace/skills 中的開發模式，
     在 /workspace/repo 中完成開發工作..."
```

它會：
1. 讀取 `specs/` 裡的任務規格，理解「要做什麼」
2. 參考 `skills/` 裡的開發模式，知道「怎麼做」
3. 在 `repo/` 裡自主開發 — 閱讀既有程式碼、撰寫新程式碼、執行測試
4. 完成後 `git commit` 並透過 `gh pr create` 發送 PR

整個過程的輸出以 Stream JSON 格式記錄，每一行都是一個事件：

```jsonl
{"type":"system","subtype":"init","model":"claude-sonnet-4-5-20250929"}
{"type":"assistant","message":{"content":[{"type":"text","text":"正在閱讀 specs..."}]}}
{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"mvn test"}}]}}
{"type":"result","total_cost_usd":1.81,"duration_ms":393456,"num_turns":35}
```

### 角色五：Web UI — 即時監控

Web UI 是一個單頁應用（SPA），讓你可以：

- **瀏覽 ADO 任務清單**：直接從 Azure DevOps 拉取可執行的 Story / Task / Bug
- **一鍵派發任務**：選一個 Work Item、填入 Repo URL、按下派發
- **即時監控 Pipeline**：六個步驟的進度追蹤
- **觀看 Terminal Log**：像看直播一樣，看 AI Agent 在做什麼
- **檢視檔案變更**：AI 改了哪些檔案、改了幾行

Pipeline 的六個步驟：

```
讀取 Story Card → 啟動容器 → 載入 Skill → Claude Code 開發 → 執行測試 → 發送 PR
```

每個步驟都有 `pending` / `running` / `done` 三種狀態，讓你清楚知道目前進展到哪裡。

---

## 實際跑一次看看

讓我用一個真實案例來展示端到端的流程。

### Step 1：啟動 Web Server

```bash
python server.py
# === Agentic DevOps Platform ===
# 啟動 Web Server: http://localhost:5000
```

### Step 2：在 Web UI 派發任務

打開瀏覽器，進入 `http://localhost:5000`：

1. 左側 Sidebar 點選「Story 佇列」
2. 點選「開始任務」按鈕
3. 從 ADO 清單選取 Work Item `#114453 [TASK] Consent-001 Entity 層實作`
4. 填入 GitHub Repo URL
5. 按下「派發」

### Step 3：後台自動執行

派發按鈕背後，系統在背景 Thread 中依序執行：

| Step | 動作 | 耗時 |
|------|------|------|
| 1 | 取得 ADO Work Item → 生成 specs → Clone repo | ~30s |
| 2 | 停止舊容器 (`docker-compose down`) | ~5s |
| 3 | 以新的 Volume 啟動容器 (`docker-compose up -d`) | ~10s |
| 4 | 等待容器就緒（最多 10 次重試） | ~20s |
| 5 | 啟動 Claude Code AI Agent | 5~15 min |

### Step 4：觀看 AI 開發過程

切到 Terminal 頁籤，你會看到 Claude Code 的即時輸出：

```
[system] Session 啟動 (model: claude-sonnet-4-5-20250929)

[assistant] 正在閱讀 /workspace/specs/_work-item-info.md...
  這是一個 Entity 層實作的任務，需要建立 Consent 相關的 JPA Entity...

[tool_use] Read: src/main/java/com/example/model/
[tool_use] Bash: mvn compile
[tool_use] Write: src/main/java/com/example/model/Consent.java
[tool_use] Write: src/test/java/com/example/model/ConsentTest.java
[tool_use] Bash: mvn test

[assistant] 所有測試通過，正在建立 commit...

[tool_use] Bash: git add . && git commit -m "feat: implement Consent entity"
[tool_use] Bash: gh pr create --title "[TASK-114453] Consent-001 Entity 層實作" ...

[result] 完成 — Cost: $1.81, Turns: 35, Duration: 393.5s
```

### Step 5：收到 PR

大約 6 分鐘後，你的 GitHub Repo 上就會出現一個 Pull Request，包含：
- 符合規格的程式碼變更
- 通過測試的 Commit
- 結構化的 PR 描述

---

## 技術細節：幾個有趣的設計決策

### 1. 任務狀態是「推斷」出來的

系統不使用資料庫。任務狀態完全從檔案系統推斷：

| 狀態 | 判斷條件 |
|------|----------|
| `idle` | 目錄存在但沒有 specs |
| `queued` | 有 specs 但還沒有 session log |
| `running` | 有 session log 但沒有 result 事件 |
| `done` | Session log 中出現 `{"type": "result"}` |

這個設計的好處是：**即使 Server 重啟，狀態也不會遺失**。因為狀態就是檔案本身。

### 2. Race Condition 防護

使用 `_running_tasks: set[int]` 追蹤正在執行的任務，防止同一個 Work Item 被重複派發：

```python
def dispatch_task(self, work_item_id, repo_url, options=None):
    if work_item_id in self._running_tasks:
        return {"ok": False, "error": "任務正在執行中"}
    self._running_tasks.add(work_item_id)
    # ... background thread ...
    # finally: self._running_tasks.discard(work_item_id)
```

### 3. Pipeline 進度從 JSONL 推斷

Claude Code 的輸出是 Stream JSON 格式，每一行是一個事件。系統透過分析這些事件來推斷 Pipeline 進度：

- 看到 `system.init` → 容器已啟動
- 看到 `assistant` 事件 → Skill 已載入
- 看到 `tool_use` 事件 → 正在開發
- 看到 `mvn test` / `npm test` → 正在跑測試
- 看到 `gh pr create` → 正在發 PR
- 看到 `result` → 全部完成

不需要 WebSocket，不需要額外的狀態管理。**一個 JSONL 檔案搞定一切。**

### 4. UTF-16 編碼相容

這是一個踩坑紀錄。PowerShell 的 `Tee-Object` 預設輸出 UTF-16 LE 編碼，但 Python 預設讀 UTF-8。解法是在讀檔時自動偵測 BOM：

```python
def _read_lines(filepath):
    # 自動偵測 UTF-8 / UTF-16 LE / UTF-16 BE
    with open(filepath, 'rb') as f:
        raw = f.read(4)
    if raw[:2] == b'\xff\xfe':
        encoding = 'utf-16-le'
    elif raw[:2] == b'\xfe\xff':
        encoding = 'utf-16-be'
    else:
        encoding = 'utf-8-sig'
    # ...
```

看似小事，但如果不處理，整個 JSONL 解析都會壞掉。

---

## 成本與效率

從實際運行的數據來看：

| 指標 | 數值 |
|------|------|
| 平均每個 Task 的 AI 費用 | ~$1.5 - $3.0 USD |
| 平均執行時間 | 5 - 15 分鐘 |
| 平均 AI Turns | 20 - 50 |

以一個中等複雜度的 Task（例如建立一個 JPA Entity + Repository + 單元測試）來說，大約花 $2 美元、10 分鐘就能完成。

當然，AI 生成的 PR 還是需要人工 Review。但重點是：**你可以同時派發多個任務，讓 AI 並行工作，你只需要在最後做 Code Review。**

---

## 目前的限制

誠實地說，這個系統有一些限制：

1. **單一容器**：目前一次只能跑一個任務。未來計劃支援多容器並行。
2. **Polling 而非 WebSocket**：Web UI 每 5 秒輪詢一次 API。對於即時性要求高的場景不夠好。
3. **無持久化儲存**：沒有資料庫，Server 重啟後 `_running_tasks` 會清空（但歷史任務狀態可從檔案系統恢復）。
4. **AI 的能力邊界**：對於需要深度領域知識或跨多個微服務的複雜任務，AI 可能力不從心。

---

## 技術棧一覽

| 元件 | 技術 |
|------|------|
| CLI 工具 | Python 3 |
| Web Server | Flask |
| Web UI | 原生 JavaScript (SPA) |
| AI Agent | Claude Code CLI |
| 容器化 | Docker + Docker Compose |
| CI/CD 整合 | Azure DevOps REST API + GitHub CLI |

特別值得一提的是：**Web UI 完全沒用任何前端框架**。一個 HTML 檔案搞定所有事情。不是因為我排斥框架，而是對這個場景來說，原生 JavaScript 已經夠用了。

---

## 結語：AI 不是取代開發者，而是放大開發者

這個平台的目標不是取代工程師，而是把「繁瑣但有規律的開發工作」自動化掉。

AI Agent 擅長的是：
- 根據明確規格寫 CRUD
- 建立標準化的 Entity / Repository / Controller
- 寫單元測試
- 處理 Boilerplate Code

工程師應該專注的是：
- 架構設計
- 複雜的業務邏輯
- Code Review
- 系統整合

**把 80% 的標準化工作交給 AI，工程師專注在 20% 真正需要人類智慧的地方。**

這就是我對「Agentic DevOps」的理解。

---

*如果你對這個專案有興趣，或是有任何問題和建議，歡迎留言討論。*

*技術棧：Python 3 / Flask / Docker / Claude Code / Azure DevOps API / GitHub CLI*
