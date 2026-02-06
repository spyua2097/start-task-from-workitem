#!/bin/bash
set -e

# 建立 .claude symlink (如果 skills 已 mount)
if [ -d "/workspace/skills/.claude" ] && [ ! -L "/workspace/.claude" ]; then
    ln -sf /workspace/skills/.claude /workspace/.claude
    echo "✓ Linked .claude from skills"
fi

# 檢查 Claude Code 認證狀態
if [ -f "/home/coder/.claude/credentials.json" ]; then
    echo "✓ Claude Code authenticated"
else
    echo "⚠ Claude Code not authenticated. Run: claude login"
fi

# 執行傳入的命令
exec "$@"
