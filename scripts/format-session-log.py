"""format-session-log.py — 將 Claude Code stream-json JSONL 格式化為可讀的 Markdown。

用法：
    python scripts/format-session-log.py <session.jsonl>

輸出：
    - 同目錄下產生同名 .md 檔（如 session-20260210-091500.md）
    - stdout 印出摘要（cost、tokens、tool calls）

Claude Code stream-json 事件格式：
    {"type":"system","subtype":"init", ...}
    {"type":"assistant","message":{"content":[...], ...}, ...}
    {"type":"tool_result", ...}
    {"type":"result","subtype":"success", "total_cost_usd":..., ...}
"""

import json
import sys
from pathlib import Path


def read_lines(path: Path) -> list[str]:
    """讀取檔案並回傳行列表，自動偵測編碼（處理 PowerShell Tee-Object 的 UTF-16 LE）。"""
    raw = path.read_bytes()
    # 偵測 BOM
    if raw[:2] == b"\xff\xfe":
        text = raw.decode("utf-16")
    elif raw[:2] == b"\xfe\xff":
        text = raw.decode("utf-16")
    elif raw[:3] == b"\xef\xbb\xbf":
        text = raw[3:].decode("utf-8")
    else:
        text = raw.decode("utf-8")
    return text.splitlines()

# 截斷長內容的上限（字元數）
MAX_CONTENT_LEN = 2000


def truncate(text: str, limit: int = MAX_CONTENT_LEN) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n... (截斷，共 {len(text)} 字元)"


def format_tool_input(input_data: dict) -> str:
    """將 tool input 格式化為可讀字串，長欄位截斷。"""
    formatted = {}
    for k, v in input_data.items():
        s = str(v)
        formatted[k] = truncate(s, 500) if len(s) > 500 else v
    return json.dumps(formatted, indent=2, ensure_ascii=False)


def process_jsonl(path: Path):
    """讀取 JSONL 檔，回傳格式化的 Markdown 字串與統計。"""
    md_parts: list[str] = []
    stats = {
        "model": "unknown",
        "cost_usd": 0.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "num_turns": 0,
        "tool_calls": 0,
        "session_id": "",
        "duration_ms": 0,
    }

    md_parts.append("# Claude Code Session Log\n")

    for line in read_lines(path):
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue

        event_type = event.get("type")

        # --- system init ---
        if event_type == "system" and event.get("subtype") == "init":
            model = event.get("model", "")
            if model:
                stats["model"] = model
            session_id = event.get("session_id", "")
            if session_id:
                stats["session_id"] = session_id
            md_parts.append(f"**Model:** {model}  ")
            md_parts.append(f"**Session:** `{session_id}`\n")
            md_parts.append("---\n")

        # --- assistant message ---
        elif event_type == "assistant":
            msg = event.get("message", {})
            content_blocks = msg.get("content", [])
            usage = msg.get("usage", {})
            stats["input_tokens"] += usage.get("input_tokens", 0)
            stats["input_tokens"] += usage.get("cache_read_input_tokens", 0)
            stats["input_tokens"] += usage.get("cache_creation_input_tokens", 0)
            stats["output_tokens"] += usage.get("output_tokens", 0)

            for block in content_blocks:
                block_type = block.get("type")

                if block_type == "text":
                    text = block.get("text", "").strip()
                    if text:
                        md_parts.append(f"### Assistant\n\n{truncate(text)}\n")

                elif block_type == "thinking":
                    thinking = block.get("thinking", "").strip()
                    if thinking:
                        md_parts.append(
                            f"### Thinking\n\n<details>\n<summary>展開思考過程</summary>\n\n{truncate(thinking, 3000)}\n\n</details>\n"
                        )

                elif block_type == "tool_use":
                    tool_name = block.get("name", "unknown")
                    tool_input = block.get("input", {})
                    stats["tool_calls"] += 1
                    input_str = format_tool_input(tool_input) if isinstance(tool_input, dict) else truncate(str(tool_input))
                    md_parts.append(
                        f"### Tool: {tool_name}\n\n```json\n{input_str}\n```\n"
                    )

        # --- tool_result ---
        elif event_type == "tool_result":
            # tool_result 可能有不同的結構
            content = event.get("content", "")
            tool_name = event.get("name", "")
            if isinstance(content, list):
                # content 是 block 陣列
                texts = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        texts.append(block.get("text", ""))
                content = "\n".join(texts)
            elif isinstance(content, dict):
                content = json.dumps(content, indent=2, ensure_ascii=False)

            content_str = str(content).strip()
            if content_str:
                header = f"### Result ({tool_name})" if tool_name else "### Result"
                md_parts.append(
                    f"{header}\n\n```\n{truncate(content_str)}\n```\n"
                )

        # --- result (最終事件) ---
        elif event_type == "result":
            cost = event.get("total_cost_usd", 0.0) or event.get("cost_usd", 0.0)
            stats["cost_usd"] = cost
            stats["num_turns"] = event.get("num_turns", 0)
            stats["duration_ms"] = event.get("duration_ms", 0)
            if event.get("session_id"):
                stats["session_id"] = event["session_id"]
            # fallback: 從 modelUsage 取得 model 名稱
            model_usage = event.get("modelUsage", {})
            if model_usage and stats["model"] == "unknown":
                stats["model"] = next(iter(model_usage), "unknown")

            # 從 result 事件中取得更精確的 token 統計
            usage = event.get("usage", {})
            if usage:
                total_input = (
                    usage.get("input_tokens", 0)
                    + usage.get("cache_read_input_tokens", 0)
                    + usage.get("cache_creation_input_tokens", 0)
                )
                total_output = usage.get("output_tokens", 0)
                if total_input > 0:
                    stats["input_tokens"] = total_input
                if total_output > 0:
                    stats["output_tokens"] = total_output

            result_text = event.get("result", "")
            duration_s = stats["duration_ms"] / 1000 if stats["duration_ms"] else 0

            md_parts.append("---\n")
            md_parts.append("### Summary\n")
            md_parts.append(f"- **Model:** {stats['model']}")
            md_parts.append(f"- **Cost:** ${stats['cost_usd']:.4f}")
            md_parts.append(
                f"- **Tokens:** {stats['input_tokens']:,} input / {stats['output_tokens']:,} output"
            )
            md_parts.append(f"- **Turns:** {stats['num_turns']}")
            md_parts.append(f"- **Tool calls:** {stats['tool_calls']}")
            if duration_s:
                md_parts.append(f"- **Duration:** {duration_s:.1f}s")
            if stats["session_id"]:
                md_parts.append(f"- **Session ID:** `{stats['session_id']}`")
            if result_text:
                md_parts.append(
                    f"\n**Final result:**\n\n{truncate(str(result_text))}\n"
                )
            md_parts.append("")

    return "\n".join(md_parts), stats


def main():
    if len(sys.argv) < 2:
        print("用法: python scripts/format-session-log.py <session.jsonl>")
        sys.exit(1)

    jsonl_path = Path(sys.argv[1])
    if not jsonl_path.exists():
        print(f"錯誤: 找不到檔案 {jsonl_path}")
        sys.exit(1)

    md_content, stats = process_jsonl(jsonl_path)

    # 寫出 .md 檔
    md_path = jsonl_path.with_suffix(".md")
    md_path.write_text(md_content, encoding="utf-8")

    # 印出摘要
    print(f"已產生格式化 log: {md_path}")
    print(f"  Model:      {stats['model']}")
    print(f"  Cost:       ${stats['cost_usd']:.4f}")
    print(f"  Tokens:     {stats['input_tokens']:,} input / {stats['output_tokens']:,} output")
    print(f"  Turns:      {stats['num_turns']}")
    print(f"  Tool calls: {stats['tool_calls']}")
    if stats["duration_ms"]:
        print(f"  Duration:   {stats['duration_ms'] / 1000:.1f}s")


if __name__ == "__main__":
    main()
