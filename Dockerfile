FROM node:22-bookworm

# 安裝 Java 17 + Maven + Git
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    openjdk-17-jdk maven git && \
    rm -rf /var/lib/apt/lists/*

# 安裝 Claude Code CLI
RUN npm install -g @anthropic-ai/claude-code

ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64

# 建立非 root 使用者
RUN useradd -m -s /bin/bash coder

# 建立工作目錄結構
RUN mkdir -p /workspace/skills /workspace/specs /workspace/repo && \
    chown -R coder:coder /workspace

# 複製 entrypoint
COPY --chown=coder:coder scripts/entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/entrypoint.sh

USER coder
WORKDIR /workspace

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["bash"]
