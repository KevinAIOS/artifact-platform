# 窗口状态自动上报

用户要能看到助手窗口现在是不是在干活，不必每次手动开监视进程。

在**运行 Grok Bot 的那台电脑**上执行一次：

```
python3 scripts/install-status-reporter.py --publish http://<board-host>:<api-port>
```

装好后，上报会随用户登录自动开始；进程挂了会自己拉起来；和看板之间的状态流断了会重试。看板（服务端）只接收状态，不运行 `grokbot launch`；安装脚本本身也**不会**运行 `grokbot launch`、不会打开 Grok Bot，生成的 LaunchAgent／systemd 单元只启动 `watch-status.py`。

- macOS：用户 LaunchAgent `com.aios.artifact-status-reporter`（`RunAtLoad` + `KeepAlive`）
- Linux：systemd 用户单元 `artifact-status-reporter.service`（`Restart=always`，`StartLimitIntervalSec=0`：连续快速退出也不会被 systemd 停掉）。普通桌面登录即随会话起来；仅 SSH 且希望登出后仍在时，可由操作者自行 `loginctl enable-linger`。
- 数据目录：`~/.artifact-platform/status-reporter/`（不会读写旁边的 `store.json`）
- 卸载：`python3 scripts/install-status-reporter.py --uninstall`
- 监视进程内部某一轮出错（例如 grokbot 刚被删、状态文件临时写不进），不退出：写一条 `reason=error` 的心跳后按退避重试（2026-11-24）。
- 上报缺失／停了时怎么恢复（「全部类」输入框下在有灯看板时也会给这几条）：macOS `launchctl kickstart -k gui/$(id -u)/com.aios.artifact-status-reporter`；Linux `systemctl --user restart artifact-status-reporter`；不行就重跑上面的安装命令。
- 排查仍可用：`python3 scripts/watch-status.py --once --publish http://<board-host>:<api-port>`

### 用普通方式打开时自动换成能读状态的方式（2026-11-30）

只有 `grokbot launch` 打开的 Grok Bot 才带本机调试端口（`127.0.0.1:9333`，可用 `GROKBOT_CDP_PORT` 改），上报进程才读得到 working／idle／needs_input。用户点 Dock／图标直接打开时通常没有这个端口。上报进程（`watch-status.py` 的常驻循环）因此这样做：

- **Grok Bot 没打开**：不启动它，只是等着重试（`grokbot launch` 在应用没开时会把它打开，所以先确认应用进程已在跑才会调用）。
- **已打开、但调试端口没起来**（`grokbot status --json` 为 `connected:false`，且 `http://127.0.0.1:<port>/json/version` 不通）：同一轮里**立刻**执行 `grokbot launch`（退出后带调试端口重开），然后马上再取一次状态。闪一下发生在刚打开时，用户一般还没开始打字。
- **上报进程启动（加载／kickstart／崩溃重启）时 Grok Bot 已经开着**：不换开，即使调试端口不通也照常报「未连接」；只有本进程先看到应用完全退出、之后又用普通方式打开，才立刻换开（启动时应用没开的话，第一次打开就会换开）。
- 未连接时的退避等待（3 秒起，最长 `GROK_BOT_RETRY_MAX_SEC` 30 秒）期间，每 `GROK_BOT_APP_POLL_SEC`（默认 1 秒）查一次：应用在本进程看到它退出之后刚被打开（且不在冷却／放弃期）或调试端口刚变通，就立刻结束等待进入下一轮，所以换开在打开后约 1–2 秒内发生，而不是等满退避；应用一直没开就照常等满，等待本身从不启动 Grok Bot。
- **已经用正确方式打开**（已连接，或调试端口能通；包括最小化后再点回来）：不重启。`grokbot launch` 本身在端口已通时也是空操作。
- 防循环：每次尝试后冷却 `GROK_BOT_RELAUNCH_COOLDOWN_SEC`（默认 60 秒），冷却内不再重开；连续 `GROK_BOT_RELAUNCH_MAX_ATTEMPTS`（默认 3）次没连上就停 `GROK_BOT_RELAUNCH_GIVE_UP_SEC`（默认 900 秒）再试；连上一次即清零。`grokbot launch` 超时（`GROK_BOT_LAUNCH_TIMEOUT_SEC`，默认 60 秒）或出错只记到上报日志，循环继续。
- 不做「离开 3 秒／最小化后再重启」。`--once` 只取一次状态，从不重开。`GROK_BOT_RELAUNCH_ENABLED=0` 可关掉这个行为。
- 判断「应用在跑」：macOS 不用 pgrep（它看不到 Grok Bot 主进程），先用 `osascript -e 'application "Grok Bot" is running'`，osascript 失败时再从 `ps -axo pid=,command=` 找主可执行文件 `…/Grok Bot.app/Contents/MacOS/Grok Bot`（Helper／crashpad 不算），换开前先用 osascript 让已开的应用退出、确认已退出才执行 `grokbot launch`，没退出就不执行、计一次失败；Linux `pgrep -f` 找名为 `grok-bot`／`Grok Bot` 的可执行文件；设了 `GROKBOT_APP`（且路径存在）时按它找；Windows 尽力用 `tasklist` 查 `Grok Bot.exe`。`GROK_BOT_APP_PROCESS_PATTERN` 可覆盖匹配式。
- `grokbot launch` 在独立会话里运行；Linux 单元设了 `KillMode=process`、macOS plist 设了 `AbandonProcessGroup`，重启上报进程不会连带关掉它重开的 Grok Bot。

以上即完整行为说明。灯的规则和看板不渲染窗口状态横幅，都不变。
