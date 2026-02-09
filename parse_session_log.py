#!/usr/bin/env python3
"""
Claude Code Session JSONL Log Parser

Converts Claude Code session JSONL logs into human-readable Markdown reports
and structured JSON summaries.

Usage:
    python parse_session_log.py <jsonl-file> [options]

Options:
    --format md|json|both    Output format (default: both)
    --detail summary|full    Detail level (default: summary)
    --output-dir <dir>       Output directory (default: same as input file)
    --no-subagents           Skip subagent log processing
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


# ---------------------------------------------------------------------------
# Pricing (per 1M tokens)
# ---------------------------------------------------------------------------

MODEL_PRICING: dict[str, dict[str, float]] = {
    "claude-opus-4-6":            {"input": 15.0,  "output": 75.0, "cache_read": 1.5,  "cache_creation": 18.75},
    "claude-sonnet-4-5-20250514": {"input": 3.0,   "output": 15.0, "cache_read": 0.3,  "cache_creation": 3.75},
    "claude-haiku-4-5-20251001":  {"input": 0.80,  "output": 4.0,  "cache_read": 0.08, "cache_creation": 1.0},
}

# Fallback if model not found – use Sonnet pricing as middle ground
_DEFAULT_PRICING = {"input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_creation": 3.75}


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class SessionMeta:
    session_id: str = ""
    start_time: str = ""
    end_time: str = ""
    duration_seconds: float = 0.0
    model: str = ""
    version: str = ""
    git_branch: str = ""
    cwd: str = ""
    permission_mode: str = ""
    slug: str = ""


@dataclass
class Step:
    index: int = 0
    type: str = ""            # user_prompt | assistant_text | tool_use | tool_result
    timestamp: str = ""
    text: str = ""
    model: str = ""
    tool_name: str = ""
    tool_input: dict = field(default_factory=dict)
    tool_input_summary: str = ""
    tool_result_content: str = ""
    tool_result_summary: str = ""
    is_error: bool = False
    tokens: dict = field(default_factory=dict)  # {input, output, cache_read, cache_creation}
    uuid: str = ""
    request_id: str = ""
    subagent_id: str = ""


@dataclass
class SubagentInfo:
    agent_id: str = ""
    prompt: str = ""
    steps: list[Step] = field(default_factory=list)
    model: str = ""
    total_tokens: dict = field(default_factory=dict)
    total_tool_uses: int = 0


@dataclass
class SessionStats:
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cache_read_tokens: int = 0
    total_cache_creation_tokens: int = 0
    api_calls: int = 0
    tool_use_count: int = 0
    duration_seconds: float = 0.0
    cost_estimate: float = 0.0
    models_used: list[str] = field(default_factory=list)


@dataclass
class ParsedSession:
    meta: SessionMeta = field(default_factory=SessionMeta)
    steps: list[Step] = field(default_factory=list)
    subagents: dict[str, SubagentInfo] = field(default_factory=dict)
    stats: SessionStats = field(default_factory=SessionStats)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_jsonl_file(path: str) -> list[dict]:
    """Read a JSONL file, skipping blank/broken lines."""
    entries = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line_no, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"[WARN] {path}:{line_no}: bad JSON – {e}", file=sys.stderr)
    return entries


def _extract_tokens(usage: dict | None) -> dict:
    """Normalise a usage dict into {input, output, cache_read, cache_creation}."""
    if not usage:
        return {}
    return {
        "input": usage.get("input_tokens", 0),
        "output": usage.get("output_tokens", 0),
        "cache_read": usage.get("cache_read_input_tokens", 0),
        "cache_creation": usage.get("cache_creation_input_tokens", 0),
    }


def _time_str(ts: str) -> str:
    """Return HH:MM:SS from an ISO timestamp."""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.strftime("%H:%M:%S")
    except Exception:
        return ts[:8] if len(ts) >= 8 else ts


def _parse_ts(ts: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def _truncate(s: str, max_len: int = 200) -> str:
    if len(s) <= max_len:
        return s
    return s[:max_len] + "..."


# ---------------------------------------------------------------------------
# Tool input / result summarisers
# ---------------------------------------------------------------------------

def _summarise_tool_input(name: str, inp: dict) -> str:
    if name == "Read":
        parts = [inp.get("file_path", "")]
        if "offset" in inp:
            parts.append(f"offset={inp['offset']}")
        if "limit" in inp:
            parts.append(f"limit={inp['limit']}")
        return ", ".join(parts)
    if name == "Glob":
        parts = [f"pattern={inp.get('pattern', '')}"]
        if inp.get("path"):
            parts.append(f"path={inp['path']}")
        return ", ".join(parts)
    if name == "Grep":
        parts = [f"pattern={inp.get('pattern', '')}"]
        if inp.get("path"):
            parts.append(f"path={inp['path']}")
        if inp.get("glob"):
            parts.append(f"glob={inp['glob']}")
        return ", ".join(parts)
    if name == "Bash":
        cmd = inp.get("command", "")
        desc = inp.get("description", "")
        summary = _truncate(cmd)
        if desc:
            summary = f"{desc} | {summary}"
        return summary
    if name == "Write":
        return inp.get("file_path", "")
    if name == "Edit":
        return inp.get("file_path", "")
    if name == "Task":
        desc = inp.get("description", "")
        prompt = _truncate(inp.get("prompt", ""), 120)
        return f"{desc}: {prompt}" if desc else prompt
    if name == "TodoWrite":
        todos = inp.get("todos", [])
        if todos:
            status_counts: dict[str, int] = {}
            for t in todos:
                s = t.get("status", "unknown")
                status_counts[s] = status_counts.get(s, 0) + 1
            parts = [f"{v} {k}" for k, v in status_counts.items()]
            return f"{len(todos)} todos ({', '.join(parts)})"
        return "TodoWrite"
    if name == "NotebookEdit":
        return inp.get("notebook_path", "")
    # Fallback
    return _truncate(json.dumps(inp, ensure_ascii=False), 200)


def _summarise_tool_result(tool_use_result: Any, tool_name: str) -> str:
    """Produce a one-line summary from the structured toolUseResult."""
    if tool_use_result is None:
        return ""
    # Some results are plain strings (e.g. Bash errors)
    if isinstance(tool_use_result, str):
        lines = tool_use_result.strip().splitlines()
        preview = lines[0] if lines else ""
        if len(lines) > 1:
            preview += f" (+{len(lines)-1} lines)"
        return _truncate(preview, 200)

    if not isinstance(tool_use_result, dict):
        return str(tool_use_result)[:100]

    # Read tool
    if tool_use_result.get("type") == "text" and "file" in tool_use_result:
        f = tool_use_result["file"]
        return f"Read {f.get('numLines', '?')} lines from {f.get('filePath', '?')}"

    # Glob tool
    if "numFiles" in tool_use_result and "filenames" in tool_use_result:
        n = tool_use_result["numFiles"]
        names = tool_use_result.get("filenames", [])
        preview = ", ".join(os.path.basename(f) for f in names[:3])
        suffix = f" ..." if len(names) > 3 else ""
        return f"{n} file(s) found: {preview}{suffix}"

    # Write tool
    if tool_use_result.get("type") == "update" and "filePath" in tool_use_result:
        return f"Wrote {tool_use_result['filePath']}"

    # Edit tool
    if "filePath" in tool_use_result and "structuredPatch" in tool_use_result:
        return f"Edited {tool_use_result['filePath']}"

    # Task (subagent) tool
    if "agentId" in tool_use_result:
        status = tool_use_result.get("status", "")
        agent_id = tool_use_result["agentId"]
        dur = tool_use_result.get("totalDurationMs")
        dur_str = f" ({dur/1000:.0f}s)" if dur else ""
        return f"Subagent {agent_id} [{status}]{dur_str}"

    # TodoWrite
    if "newTodos" in tool_use_result:
        todos = tool_use_result["newTodos"]
        return f"{len(todos)} todos updated"

    # Fallback
    text = json.dumps(tool_use_result, ensure_ascii=False)
    return _truncate(text, 100)


# ---------------------------------------------------------------------------
# Main session parser
# ---------------------------------------------------------------------------

def parse_session(entries: list[dict], subagent_dir: Optional[str], include_subagents: bool) -> ParsedSession:
    session = ParsedSession()
    step_index = 0
    seen_request_ids: set[str] = set()
    token_accum: dict[str, dict[str, int]] = {}  # requestId -> {input, output, ...}

    # Map tool_use_id -> tool_name (so we can annotate tool_result steps)
    tool_use_id_to_name: dict[str, str] = {}

    for entry in entries:
        entry_type = entry.get("type", "")
        ts = entry.get("timestamp", "")
        msg = entry.get("message", {})
        uuid = entry.get("uuid", "")

        # ------------------------------------------------------------------
        # queue-operation (session start)
        # ------------------------------------------------------------------
        if entry_type == "queue-operation":
            session.meta.session_id = entry.get("sessionId", "")
            session.meta.start_time = ts
            continue

        # Collect meta from first entries
        if not session.meta.version:
            session.meta.version = entry.get("version", "")
        if not session.meta.cwd:
            session.meta.cwd = entry.get("cwd", "")
        if not session.meta.git_branch and entry.get("gitBranch"):
            session.meta.git_branch = entry.get("gitBranch", "")
        if not session.meta.slug and entry.get("slug"):
            session.meta.slug = entry.get("slug", "")
        if not session.meta.permission_mode and entry.get("permissionMode"):
            session.meta.permission_mode = entry.get("permissionMode", "")
        if not session.meta.session_id:
            session.meta.session_id = entry.get("sessionId", "")

        # ------------------------------------------------------------------
        # user message
        # ------------------------------------------------------------------
        if entry_type == "user":
            content = msg.get("content", "")
            # String content → user prompt
            if isinstance(content, str):
                step_index += 1
                session.steps.append(Step(
                    index=step_index,
                    type="user_prompt",
                    timestamp=ts,
                    text=content,
                    uuid=uuid,
                ))
            # Array content → tool_result(s)
            elif isinstance(content, list):
                for block in content:
                    if block.get("type") == "tool_result":
                        step_index += 1
                        tool_use_id = block.get("tool_use_id", "")
                        tool_name = tool_use_id_to_name.get(tool_use_id, "")
                        raw_content = block.get("content", "")
                        is_err = block.get("is_error", False)
                        tur = entry.get("toolUseResult")
                        session.steps.append(Step(
                            index=step_index,
                            type="tool_result",
                            timestamp=ts,
                            text=raw_content if isinstance(raw_content, str) else json.dumps(raw_content, ensure_ascii=False)[:500],
                            tool_name=tool_name,
                            tool_result_content=raw_content if isinstance(raw_content, str) else json.dumps(raw_content, ensure_ascii=False),
                            tool_result_summary=_summarise_tool_result(tur, tool_name),
                            is_error=is_err,
                            uuid=uuid,
                        ))
            # Update end time
            session.meta.end_time = ts
            continue

        # ------------------------------------------------------------------
        # assistant message
        # ------------------------------------------------------------------
        if entry_type == "assistant":
            request_id = entry.get("requestId", "")
            model = msg.get("model", "")
            if model and not session.meta.model:
                session.meta.model = model

            # Token accounting – deduplicate by requestId
            usage = msg.get("usage")
            if usage and request_id:
                if request_id not in token_accum:
                    token_accum[request_id] = _extract_tokens(usage)
                    # Count API calls (one per unique requestId)

            content_blocks = msg.get("content", [])
            if not isinstance(content_blocks, list):
                content_blocks = []

            for block in content_blocks:
                btype = block.get("type", "")
                if btype == "text":
                    text = block.get("text", "").strip()
                    if text:
                        step_index += 1
                        session.steps.append(Step(
                            index=step_index,
                            type="assistant_text",
                            timestamp=ts,
                            text=text,
                            model=model,
                            uuid=uuid,
                            request_id=request_id,
                            tokens=_extract_tokens(usage) if request_id not in seen_request_ids else {},
                        ))
                elif btype == "tool_use":
                    tool_name = block.get("name", "")
                    tool_input = block.get("input", {})
                    tool_id = block.get("id", "")
                    tool_use_id_to_name[tool_id] = tool_name
                    step_index += 1
                    session.steps.append(Step(
                        index=step_index,
                        type="tool_use",
                        timestamp=ts,
                        tool_name=tool_name,
                        tool_input=tool_input,
                        tool_input_summary=_summarise_tool_input(tool_name, tool_input),
                        model=model,
                        uuid=uuid,
                        request_id=request_id,
                        tokens=_extract_tokens(usage) if request_id not in seen_request_ids else {},
                    ))

            if request_id:
                seen_request_ids.add(request_id)
            session.meta.end_time = ts
            continue

    # Discover & parse subagents
    if include_subagents and subagent_dir and os.path.isdir(subagent_dir):
        for fname in sorted(os.listdir(subagent_dir)):
            if fname.startswith("agent-") and fname.endswith(".jsonl"):
                agent_id = fname.replace("agent-", "").replace(".jsonl", "")
                agent_path = os.path.join(subagent_dir, fname)
                session.subagents[agent_id] = _parse_subagent(agent_path, agent_id)

    # Compute stats
    session.stats = _compute_stats(session, token_accum)

    # Compute duration
    t_start = _parse_ts(session.meta.start_time)
    t_end = _parse_ts(session.meta.end_time)
    if t_start and t_end:
        session.meta.duration_seconds = (t_end - t_start).total_seconds()
        session.stats.duration_seconds = session.meta.duration_seconds

    return session


def _parse_subagent(path: str, agent_id: str) -> SubagentInfo:
    """Parse a subagent JSONL file into SubagentInfo."""
    entries = parse_jsonl_file(path)
    info = SubagentInfo(agent_id=agent_id)
    step_index = 0
    seen_request_ids: set[str] = set()
    token_accum: dict[str, dict[str, int]] = {}
    tool_use_id_to_name: dict[str, str] = {}

    for entry in entries:
        entry_type = entry.get("type", "")
        ts = entry.get("timestamp", "")
        msg = entry.get("message", {})
        uuid = entry.get("uuid", "")

        if entry_type == "user":
            content = msg.get("content", "")
            if isinstance(content, str):
                step_index += 1
                if not info.prompt:
                    info.prompt = content
                info.steps.append(Step(
                    index=step_index, type="user_prompt", timestamp=ts,
                    text=content, uuid=uuid, subagent_id=agent_id,
                ))
            elif isinstance(content, list):
                for block in content:
                    if block.get("type") == "tool_result":
                        step_index += 1
                        tool_use_id = block.get("tool_use_id", "")
                        tool_name = tool_use_id_to_name.get(tool_use_id, "")
                        raw_content = block.get("content", "")
                        is_err = block.get("is_error", False)
                        tur = entry.get("toolUseResult")
                        info.steps.append(Step(
                            index=step_index, type="tool_result", timestamp=ts,
                            text=raw_content if isinstance(raw_content, str) else "",
                            tool_name=tool_name,
                            tool_result_content=raw_content if isinstance(raw_content, str) else json.dumps(raw_content, ensure_ascii=False),
                            tool_result_summary=_summarise_tool_result(tur, tool_name),
                            is_error=is_err, uuid=uuid, subagent_id=agent_id,
                        ))

        elif entry_type == "assistant":
            request_id = entry.get("requestId", "")
            model = msg.get("model", "")
            if model and not info.model:
                info.model = model
            usage = msg.get("usage")
            if usage and request_id and request_id not in token_accum:
                token_accum[request_id] = _extract_tokens(usage)

            for block in msg.get("content", []):
                btype = block.get("type", "")
                if btype == "text":
                    text = block.get("text", "").strip()
                    if text:
                        step_index += 1
                        info.steps.append(Step(
                            index=step_index, type="assistant_text", timestamp=ts,
                            text=text, model=model, uuid=uuid,
                            request_id=request_id, subagent_id=agent_id,
                            tokens=_extract_tokens(usage) if request_id not in seen_request_ids else {},
                        ))
                elif btype == "tool_use":
                    tool_name = block.get("name", "")
                    tool_input = block.get("input", {})
                    tool_id = block.get("id", "")
                    tool_use_id_to_name[tool_id] = tool_name
                    step_index += 1
                    info.steps.append(Step(
                        index=step_index, type="tool_use", timestamp=ts,
                        tool_name=tool_name, tool_input=tool_input,
                        tool_input_summary=_summarise_tool_input(tool_name, tool_input),
                        model=model, uuid=uuid, request_id=request_id,
                        subagent_id=agent_id,
                        tokens=_extract_tokens(usage) if request_id not in seen_request_ids else {},
                    ))
            if request_id:
                seen_request_ids.add(request_id)

    # Aggregate subagent tokens
    for tok in token_accum.values():
        info.total_tokens["input"] = info.total_tokens.get("input", 0) + tok.get("input", 0)
        info.total_tokens["output"] = info.total_tokens.get("output", 0) + tok.get("output", 0)
        info.total_tokens["cache_read"] = info.total_tokens.get("cache_read", 0) + tok.get("cache_read", 0)
        info.total_tokens["cache_creation"] = info.total_tokens.get("cache_creation", 0) + tok.get("cache_creation", 0)
    info.total_tool_uses = sum(1 for s in info.steps if s.type == "tool_use")
    return info


def _compute_stats(session: ParsedSession, token_accum: dict[str, dict[str, int]]) -> SessionStats:
    stats = SessionStats()

    # Main session tokens (deduplicated by requestId)
    for tok in token_accum.values():
        stats.total_input_tokens += tok.get("input", 0)
        stats.total_output_tokens += tok.get("output", 0)
        stats.total_cache_read_tokens += tok.get("cache_read", 0)
        stats.total_cache_creation_tokens += tok.get("cache_creation", 0)

    # Add subagent tokens
    for sa in session.subagents.values():
        stats.total_input_tokens += sa.total_tokens.get("input", 0)
        stats.total_output_tokens += sa.total_tokens.get("output", 0)
        stats.total_cache_read_tokens += sa.total_tokens.get("cache_read", 0)
        stats.total_cache_creation_tokens += sa.total_tokens.get("cache_creation", 0)

    stats.api_calls = len(token_accum)
    stats.tool_use_count = sum(1 for s in session.steps if s.type == "tool_use")
    for sa in session.subagents.values():
        stats.api_calls += sum(1 for s in sa.steps if s.type in ("assistant_text", "tool_use") and s.request_id)
        stats.tool_use_count += sa.total_tool_uses

    # Models
    models_seen: set[str] = set()
    if session.meta.model:
        models_seen.add(session.meta.model)
    for sa in session.subagents.values():
        if sa.model:
            models_seen.add(sa.model)
    stats.models_used = sorted(models_seen)

    # Cost estimate
    stats.cost_estimate = _estimate_cost(session, token_accum)
    return stats


def _estimate_cost(session: ParsedSession, token_accum: dict[str, dict[str, int]]) -> float:
    """Estimate cost based on per-model pricing."""
    cost = 0.0

    # Main session – use session model
    main_pricing = MODEL_PRICING.get(session.meta.model, _DEFAULT_PRICING)
    for tok in token_accum.values():
        cost += tok.get("input", 0) * main_pricing["input"] / 1_000_000
        cost += tok.get("output", 0) * main_pricing["output"] / 1_000_000
        cost += tok.get("cache_read", 0) * main_pricing["cache_read"] / 1_000_000
        cost += tok.get("cache_creation", 0) * main_pricing["cache_creation"] / 1_000_000

    # Subagents
    for sa in session.subagents.values():
        sa_pricing = MODEL_PRICING.get(sa.model, _DEFAULT_PRICING)
        t = sa.total_tokens
        cost += t.get("input", 0) * sa_pricing["input"] / 1_000_000
        cost += t.get("output", 0) * sa_pricing["output"] / 1_000_000
        cost += t.get("cache_read", 0) * sa_pricing["cache_read"] / 1_000_000
        cost += t.get("cache_creation", 0) * sa_pricing["cache_creation"] / 1_000_000

    return round(cost, 4)


# ---------------------------------------------------------------------------
# Output: Markdown
# ---------------------------------------------------------------------------

def _format_duration(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}h {m}m {s}s"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


def _fmt_num(n: int) -> str:
    return f"{n:,}"


def render_markdown(session: ParsedSession, detail: str) -> str:
    lines: list[str] = []
    _a = lines.append

    _a("# Claude Code Session Report")
    _a("")

    # --- Session Info ---
    _a("## Session Info")
    _a("")
    _a("| Field | Value |")
    _a("|-------|-------|")
    _a(f"| Session ID | `{session.meta.session_id}` |")
    _a(f"| Duration | {_format_duration(session.meta.duration_seconds)} |")
    _a(f"| Model | {session.meta.model} |")
    _a(f"| Version | {session.meta.version} |")
    _a(f"| Branch | {session.meta.git_branch} |")
    _a(f"| CWD | `{session.meta.cwd}` |")
    if session.meta.permission_mode:
        _a(f"| Permission Mode | {session.meta.permission_mode} |")
    _a(f"| Start | {session.meta.start_time} |")
    _a(f"| End | {session.meta.end_time} |")
    if session.subagents:
        _a(f"| Subagents | {len(session.subagents)} |")
    _a("")
    _a("---")
    _a("")

    # --- Timeline ---
    _a("## Timeline")
    _a("")

    for step in session.steps:
        _render_step(lines, step, detail, session.subagents, indent=0)

    _a("---")
    _a("")

    # --- Subagent Details ---
    if session.subagents:
        _a("## Subagent Details")
        _a("")
        for aid, sa in session.subagents.items():
            _a(f"### Subagent `{aid}` ({sa.model})")
            _a("")
            _a(f"- **Prompt**: {_truncate(sa.prompt, 200)}")
            _a(f"- **Tool Uses**: {sa.total_tool_uses}")
            _a(f"- **Steps**: {len(sa.steps)}")
            _a("")
        _a("---")
        _a("")

    # --- Statistics ---
    _a("## Statistics")
    _a("")
    _a("| Metric | Value |")
    _a("|--------|-------|")
    _a(f"| Input Tokens | {_fmt_num(session.stats.total_input_tokens)} |")
    _a(f"| Output Tokens | {_fmt_num(session.stats.total_output_tokens)} |")
    _a(f"| Cache Read | {_fmt_num(session.stats.total_cache_read_tokens)} |")
    _a(f"| Cache Creation | {_fmt_num(session.stats.total_cache_creation_tokens)} |")
    _a(f"| API Calls | {session.stats.api_calls} |")
    _a(f"| Tool Uses | {session.stats.tool_use_count} |")
    _a(f"| Models | {', '.join(session.stats.models_used)} |")
    _a(f"| **Estimated Cost** | **${session.stats.cost_estimate:.4f}** |")
    _a("")

    return "\n".join(lines)


def _render_step(lines: list[str], step: Step, detail: str,
                 subagents: dict[str, SubagentInfo], indent: int):
    _a = lines.append
    prefix = "> " * indent
    ts = _time_str(step.timestamp)

    if step.type == "user_prompt":
        _a(f"{prefix}### [{ts}] User Prompt")
        _a(f"{prefix}")
        for ln in step.text.splitlines():
            _a(f"{prefix}> {ln}")
        _a(f"{prefix}")

    elif step.type == "assistant_text":
        _a(f"{prefix}### [{ts}] Assistant")
        _a(f"{prefix}")
        _a(f"{prefix}{step.text}")
        _a(f"{prefix}")

    elif step.type == "tool_use":
        label = f"Tool: {step.tool_name}"
        if step.tool_name == "Task" and step.tool_input.get("description"):
            label += f" — {step.tool_input['description']}"
        _a(f"{prefix}### [{ts}] {label}")
        _a(f"{prefix}")
        _a(f"{prefix}- **Summary**: {step.tool_input_summary}")
        _a(f"{prefix}")

        # If this is a Task tool, try to embed subagent inline
        if step.tool_name == "Task":
            _embed_subagent_preview(lines, step, subagents, detail)

    elif step.type == "tool_result":
        tool_label = f" ({step.tool_name})" if step.tool_name else ""
        error_label = " [ERROR]" if step.is_error else ""
        _a(f"{prefix}#### Result{tool_label}{error_label}")
        _a(f"{prefix}")
        if detail == "full":
            # Show full content (capped at reasonable length)
            content = step.tool_result_content
            if len(content) > 5000:
                content = content[:5000] + "\n... (truncated)"
            _a(f"{prefix}```")
            for ln in content.splitlines():
                _a(f"{prefix}{ln}")
            _a(f"{prefix}```")
        else:
            # Summary mode
            _a(f"{prefix}{step.tool_result_summary}")
        _a(f"{prefix}")


def _embed_subagent_preview(lines: list[str], step: Step,
                            subagents: dict[str, SubagentInfo], detail: str):
    """Look for a matching subagent and embed a compact summary."""
    # Find matching subagent from tool_input
    # The agent_id comes from the tool_result, but we can match by description
    # We'll look at the next step (tool_result) to find the agentId
    # For now, search subagents by prompt similarity
    prompt = step.tool_input.get("prompt", "")
    matched: Optional[SubagentInfo] = None
    for sa in subagents.values():
        if sa.prompt and sa.prompt.strip() == prompt.strip():
            matched = sa
            break

    if not matched:
        return

    lines.append(f"")
    lines.append(f"> **Subagent `{matched.agent_id}`** ({matched.model}, {matched.total_tool_uses} tool uses, {len(matched.steps)} steps)")
    lines.append(f">")

    # Show condensed subagent timeline
    for sa_step in matched.steps:
        ts = _time_str(sa_step.timestamp)
        if sa_step.type == "user_prompt":
            lines.append(f"> [{ts}] **User**: {_truncate(sa_step.text, 100)}")
        elif sa_step.type == "assistant_text":
            lines.append(f"> [{ts}] **Assistant**: {_truncate(sa_step.text, 100)}")
        elif sa_step.type == "tool_use":
            lines.append(f"> [{ts}] **{sa_step.tool_name}**: {_truncate(sa_step.tool_input_summary, 120)}")
        elif sa_step.type == "tool_result":
            if sa_step.tool_result_summary:
                error_flag = " [ERROR]" if sa_step.is_error else ""
                lines.append(f"> ↳ {sa_step.tool_result_summary}{error_flag}")

    lines.append(f"")


# ---------------------------------------------------------------------------
# Output: JSON
# ---------------------------------------------------------------------------

def render_json(session: ParsedSession) -> dict:
    def step_to_dict(s: Step) -> dict:
        d: dict[str, Any] = {
            "index": s.index,
            "type": s.type,
            "timestamp": s.timestamp,
        }
        if s.text:
            d["text"] = s.text
        if s.model:
            d["model"] = s.model
        if s.tool_name:
            d["tool_name"] = s.tool_name
        if s.tool_input:
            d["tool_input"] = s.tool_input
        if s.tool_input_summary:
            d["tool_input_summary"] = s.tool_input_summary
        if s.tool_result_summary:
            d["tool_result_summary"] = s.tool_result_summary
        if s.is_error:
            d["is_error"] = True
        if s.tokens:
            d["tokens"] = s.tokens
        if s.uuid:
            d["uuid"] = s.uuid
        if s.request_id:
            d["request_id"] = s.request_id
        if s.subagent_id:
            d["subagent_id"] = s.subagent_id
        return d

    return {
        "session": {
            "session_id": session.meta.session_id,
            "start_time": session.meta.start_time,
            "end_time": session.meta.end_time,
            "duration_seconds": session.meta.duration_seconds,
            "model": session.meta.model,
            "version": session.meta.version,
            "git_branch": session.meta.git_branch,
            "cwd": session.meta.cwd,
            "permission_mode": session.meta.permission_mode,
        },
        "steps": [step_to_dict(s) for s in session.steps],
        "subagents": [
            {
                "agent_id": sa.agent_id,
                "prompt": sa.prompt,
                "model": sa.model,
                "total_tokens": sa.total_tokens,
                "total_tool_uses": sa.total_tool_uses,
                "steps": [step_to_dict(s) for s in sa.steps],
            }
            for sa in session.subagents.values()
        ],
        "stats": {
            "total_input_tokens": session.stats.total_input_tokens,
            "total_output_tokens": session.stats.total_output_tokens,
            "total_cache_read_tokens": session.stats.total_cache_read_tokens,
            "total_cache_creation_tokens": session.stats.total_cache_creation_tokens,
            "api_calls": session.stats.api_calls,
            "tool_use_count": session.stats.tool_use_count,
            "duration_seconds": session.stats.duration_seconds,
            "cost_estimate": session.stats.cost_estimate,
            "models_used": session.stats.models_used,
        },
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Parse Claude Code session JSONL logs into Markdown/JSON reports."
    )
    parser.add_argument("jsonl_file", help="Path to the session JSONL file")
    parser.add_argument("--format", choices=["md", "json", "both"], default="both",
                        help="Output format (default: both)")
    parser.add_argument("--detail", choices=["summary", "full"], default="summary",
                        help="Detail level (default: summary)")
    parser.add_argument("--output-dir", default=None,
                        help="Output directory (default: same as input file)")
    parser.add_argument("--no-subagents", action="store_true",
                        help="Skip subagent log processing")
    args = parser.parse_args()

    jsonl_path = args.jsonl_file
    if not os.path.isfile(jsonl_path):
        print(f"Error: File not found: {jsonl_path}", file=sys.stderr)
        sys.exit(1)

    # Determine session ID from filename
    basename = os.path.splitext(os.path.basename(jsonl_path))[0]
    session_id = basename

    # Subagent directory
    parent_dir = os.path.dirname(jsonl_path)
    subagent_dir = os.path.join(parent_dir, session_id, "subagents")

    # Output directory
    output_dir = args.output_dir or parent_dir
    os.makedirs(output_dir, exist_ok=True)

    # Parse
    print(f"Parsing {jsonl_path} ...", file=sys.stderr)
    entries = parse_jsonl_file(jsonl_path)
    print(f"  {len(entries)} entries loaded", file=sys.stderr)

    include_subagents = not args.no_subagents
    if include_subagents and os.path.isdir(subagent_dir):
        sa_files = [f for f in os.listdir(subagent_dir) if f.endswith(".jsonl")]
        print(f"  {len(sa_files)} subagent file(s) found in {subagent_dir}", file=sys.stderr)
    elif include_subagents:
        print(f"  No subagent directory at {subagent_dir}", file=sys.stderr)

    session = parse_session(entries, subagent_dir, include_subagents)
    print(f"  {len(session.steps)} main steps, {len(session.subagents)} subagent(s)", file=sys.stderr)

    # Write outputs
    if args.format in ("md", "both"):
        md_path = os.path.join(output_dir, f"{session_id}-report.md")
        md_content = render_markdown(session, args.detail)
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(md_content)
        print(f"  -> {md_path}", file=sys.stderr)

    if args.format in ("json", "both"):
        json_path = os.path.join(output_dir, f"{session_id}-report.json")
        json_content = render_json(session)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(json_content, f, ensure_ascii=False, indent=2)
        print(f"  -> {json_path}", file=sys.stderr)

    # Print summary to stdout
    s = session.stats
    print(f"\nSession: {session.meta.session_id}")
    print(f"Duration: {_format_duration(session.meta.duration_seconds)}")
    print(f"Model: {session.meta.model}")
    print(f"Steps: {len(session.steps)} main + {sum(len(sa.steps) for sa in session.subagents.values())} subagent")
    print(f"Tokens: {_fmt_num(s.total_input_tokens)} in / {_fmt_num(s.total_output_tokens)} out / {_fmt_num(s.total_cache_read_tokens)} cache_read / {_fmt_num(s.total_cache_creation_tokens)} cache_create")
    print(f"API Calls: {s.api_calls} | Tool Uses: {s.tool_use_count}")
    print(f"Estimated Cost: ${s.cost_estimate:.4f}")


if __name__ == "__main__":
    main()
