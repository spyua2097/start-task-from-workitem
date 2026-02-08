#!/bin/bash
set -e

# 將 skills .claude 內容逐項 symlink 到 user-scope ~/.claude/
if [ -d "/workspace/skills/.claude" ]; then
    mkdir -p /home/coder/.claude
    for item in /workspace/skills/.claude/*; do
        [ -e "$item" ] || continue
        name=$(basename "$item")
        # 跳過已由 volume mount 的檔案（如 .credentials.json）
        if [ ! -e "/home/coder/.claude/$name" ]; then
            ln -sf "$item" "/home/coder/.claude/$name"
        fi
    done
    echo "✓ Linked skills .claude items to ~/.claude (user-scope)"
fi

# 檢查 Claude Code 認證狀態
if [ -n "$ANTHROPIC_API_KEY" ]; then
    echo "✓ Claude Code authenticated via ANTHROPIC_API_KEY"
elif [ -f "/home/coder/.claude/.credentials.json" ]; then
    echo "✓ Claude Code authenticated via OAuth (.credentials.json)"
else
    echo "⚠ Claude Code not authenticated. Set ANTHROPIC_API_KEY or mount credentials."
fi

# 檢查 GitHub CLI 認證狀態
if [ -n "$GH_TOKEN" ]; then
    echo "✓ GitHub CLI authenticated via GH_TOKEN"
else
    echo "⚠ GH_TOKEN not set. GitHub operations may fail."
fi

# 執行傳入的命令
exec "$@"
