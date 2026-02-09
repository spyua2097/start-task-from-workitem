import json, sys

fpath = r"D:\code-project\company\start-task-from-workitem\test-output1\work-item-114453\logs\-workspace\3747d970-33da-4a3a-9bc2-e313eebbaa4f.jsonl"
with open(fpath, "r", encoding="utf-8") as f:
    lines = f.readlines()

print(f"Total lines: {len(lines)}\n")

types = set()
for i, line in enumerate(lines):
    obj = json.loads(line)
    t = obj.get("type", "N/A")
    types.add(t)

print(f"Unique types: {types}\n")

for i, line in enumerate(lines):
    obj = json.loads(line)
    t = obj.get("type", "?")
    msg = obj.get("message", {})
    role = msg.get("role", "")
    content = msg.get("content", "")
    summary = ""
    if isinstance(content, str):
        summary = content[:80].replace("\n", " ")
    elif isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict):
                if c.get("type") == "text":
                    parts.append(f'text: {c["text"][:50].replace(chr(10), " ")}')
                elif c.get("type") == "tool_use":
                    inp = json.dumps(c["input"])[:50]
                    parts.append(f'tool: {c["name"]}({inp})')
                elif c.get("type") == "tool_result":
                    r = str(c.get("content", ""))[:50].replace("\n", " ")
                    parts.append(f"result: {r}")
        summary = " | ".join(parts)
    is_sc = obj.get("isSidechain", "")
    print(f"L{i+1:3d} [{t:20s}] role={role:10s} sc={str(is_sc):5s} {summary[:120]}")
