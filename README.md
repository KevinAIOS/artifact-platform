# artifact-platform

把开源 [KevinAIOS/artifact](https://github.com/KevinAIOS/artifact) 接到本机看板的薄适配层：同一份 JSON store，由 HTTP API、MCP 和网页面板共用。

## 安装

把这个仓库交给你电脑上的 AI 助手（Claude Code、Codex 等），对它说「帮我装好」。助手会读 [`harness/INSTALL.md`](./harness/INSTALL.md)（或 `SKILL.md` 的 Install 一节），然后运行：

```bash
bash scripts/install.sh
```

装好后打开看板：**http://127.0.0.1:8766**

目前支持 macOS，Linux 也能用。数据存在 `~/.artifact-platform/store.json`，已有的数据不会被覆盖。本安装不包含 Grok Bot；状态灯只在你已经装了 Grok Bot 时才会亮。

## License

MIT，见 [LICENSE](./LICENSE)。
