# artifact-platform

把开源 [KevinAIOS/artifact](https://github.com/KevinAIOS/artifact) 接到控制面板的薄适配层：同一份 JSON store，由 HTTP API、MCP 和网页面板共用。

## 目录

| 路径 | 内容 |
| --- | --- |
| `store.py` | JSON store 读写（Artifact／View／序列／业务页） |
| `server.py` | HTTP API，默认端口 **8770** |
| `mcp/server.py` | MCP（stdio），工具见 `SKILL.md` |
| `harness_scan.py`、`harness_dispatch.py` | 本机 harness 发现与派发 |
| `grok-bot-mcp/` | Grok Bot harness 的 MCP |
| `ui/` | 静态网页面板 |
| `scripts/` | 状态上报、样例页重建、冒烟脚本 |
| `docs/`、`*.md` | 协议与行为说明 |
| `tests/`、`test_harness_dispatch.py`、`ui/tests/` | 测试 |
| `examples/empty-store.json` | 空店模板 |

## Store

默认 `~/.artifact-platform/store.json`，用 `ARTIFACT_STORE` 覆盖。文件不存在时按空店读取。

## 运行

```bash
# API（http://127.0.0.1:8770）
python3 server.py

# UI：静态服务，端口 8766 会自动连到 8770（其他端口连 +4；也可用 ?api=http://host:port 覆盖）
cd ui && python3 -m http.server 8766
```

## MCP

见 `mcp.json.example`（在仓库根目录运行；或把 `mcp/server.py` 换成绝对路径）：

```json
{
  "mcpServers": {
    "artifact-platform": {
      "command": "python3",
      "args": ["mcp/server.py"],
      "env": { "ARTIFACT_STORE": "~/.artifact-platform/store.json" }
    }
  }
}
```

## 测试

```bash
python3 -m unittest test_harness_dispatch
python3 -m unittest discover -s tests -p 'test_*.py'
cd ui && node --test tests/*.js
```

## License

MIT，见 [LICENSE](./LICENSE)。
