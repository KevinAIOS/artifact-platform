# 注册平台 MCP

> 正常路径：`bash scripts/install.sh` 会自动把 `artifact-platform` 合并进 `~/.claude.json` 和 `~/.codex/config.toml`（见 `harness/INSTALL.md`）。下面是手动注册的写法。

已有 `user-artifact` 时二选一：

1. **推荐新名字 `artifact-platform`**，在本仓库根目录下（或把 `mcp/server.py` 换成 `${REPO}/mcp/server.py` 绝对路径）：

```json
{
  "name": "artifact-platform",
  "command": "python3",
  "args": ["mcp/server.py"],
  "env": {
    "ARTIFACT_STORE": "~/.artifact-platform/store.json"
  }
}
```

2. 或把现有 `user-artifact` 的 `ARTIFACT_STORE` 改成同一份店文件，与面板 HTTP API 同源。

完整示例见 `mcp.json.example`。

HTTP 面板 API：`python3 server.py`（端口 8770）。
