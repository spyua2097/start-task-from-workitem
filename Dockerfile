FROM node:22-bookworm

# 安裝 Java 17 + Maven + Git
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    openjdk-17-jdk maven git && \
    rm -rf /var/lib/apt/lists/*

# 安裝 GitHub CLI
RUN curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      | tee /etc/apt/sources.list.d/github-cli.list > /dev/null && \
    apt-get update && apt-get install -y --no-install-recommends gh && \
    rm -rf /var/lib/apt/lists/*

# 安裝 Claude Code CLI
RUN npm install -g @anthropic-ai/claude-code

ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64

# 建立非 root 使用者
RUN useradd -m -s /bin/bash coder

# 建立工作目錄結構
RUN mkdir -p /workspace/skills /workspace/specs /workspace/repo && \
    chown -R coder:coder /workspace

# 預先建立 ~/.claude/ 目錄（避免 Docker volume mount 時以 root 建立）
RUN mkdir -p /home/coder/.claude && \
    chown coder:coder /home/coder/.claude

# 複製 entrypoint
COPY --chown=coder:coder scripts/entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/entrypoint.sh

USER coder
WORKDIR /workspace

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["bash"]
