# Installing artifact-platform (for the assistant)

You are an AI assistant on the user's own computer. The user gave you this repository and asked you to install it. Run one script. Do not walk the user through manual steps.

Platforms: macOS first. Linux is supported. There is no Windows package. Everything is local: nothing is deployed to a server.

## 1. Run

From the root of this checkout:

```bash
bash scripts/install.sh
```

What it does (safe to re-run):

| Step | Result |
| --- | --- |
| Prerequisites | Python 3.10+ (`python3`). Fails with an `ERROR:` line if it is missing or too old. |
| Data dir | `~/.artifact-platform/`. Copies `store.json` from `examples/empty-store.json` **only if it is missing**. An existing store is never overwritten. |
| API | `server.py` on `127.0.0.1:8770` with `ARTIFACT_STORE=~/.artifact-platform/store.json`, run from the repo checkout |
| UI | static `ui/` on `127.0.0.1:8766`. The UI reaches the API on port 8770 by itself. |
| Persistence | macOS: LaunchAgents `com.artifact-platform.api` / `.ui`. Linux: systemd user units `artifact-platform-api.service` / `-ui.service`. Without either (or with `--prefix`), it starts background processes with pid and log files in `~/.artifact-platform/run/` |
| Skill | `~/.claude/skills/artifact-platform/` and `~/.agents/skills/artifact-platform/` (`SKILL.md` + these notes) |
| MCP | merges an `artifact-platform` entry into `~/.claude.json` (`mcpServers`) and `~/.codex/config.toml` (`[mcp_servers.artifact-platform]`). Other servers are kept, and a `.bak-artifact-platform` backup is written. |
| Lamps | only if Grok Bot is **already** installed: runs `scripts/install-status-reporter.py --publish http://127.0.0.1:8770` |

Logs go to `~/.artifact-platform/run/api.log` and `ui.log`.

## 2. Verify

```bash
curl -s http://127.0.0.1:8770/health      # {"ok": true, "service": "artifact-platform", "store": ".../store.json", ...}
bash scripts/install.sh --status
```

Then open the board for the user: **http://127.0.0.1:8766** (macOS: `open http://127.0.0.1:8766`).

## 3. Hook assistants

The script has already installed the skill dir and MCP entry. Tell the user to **restart Claude Code / Codex** so that they load the skill and the `artifact-platform` MCP server. See `harness/claude-code.md` and `harness/codex.md`. If you skipped this step with `--no-mcp`, `mcp.json.example` / `MCP_INSTALL.md` show the entry to add by hand.

## 4. Lamps (window status)

- Lamps need **Grok Bot already installed** (`grokbot` on PATH, or `Grok Bot.app` in `/Applications` or `~/Applications`). If it is present, the installer runs the existing status-reporter installer (`docs/STATUS_REPORTER.md`).
- If Grok Bot is absent, the installer prints `lamps: Grok Bot not found … Skipped`. That is fine and is not an error. The board works without lamps.
- **Never install Grok Bot, never open it, never run `grokbot launch`** as part of this install. It is a separate app.

## 5. Flags

```
--prefix DIR        home-like root instead of $HOME (data in DIR/.artifact-platform; always background processes)
--api-port N        API port (default 8770). Given alone, the UI port becomes N-4.
--ui-port N         UI port (default 8766). Given alone, the API port becomes N+4 (this matches the UI's own rule).
--service auto|launchd|systemd|background
--no-start  --no-mcp  --no-skill  --no-reporter
--status            show manifest + whether API/UI answer
--uninstall         stop/remove only the services this installer created (store.json is kept)
```

If the API port is not the one the UI expects (8766 maps to 8770; any other UI port N maps to N+4), the script prints a board URL with `?api=http://127.0.0.1:<api-port>`. Give that exact URL to the user.

## 6. When it fails

Exit codes: 3 = prerequisites, 4 = port, 5 = board up but an optional step failed, 6 = service did not start, 7 = cannot write.

| Message | What to do |
| --- | --- |
| `python3 not found` / `needs Python 3.10+` | Install Python (macOS `brew install python` or python.org; Linux package manager), or set `ARTIFACT_PLATFORM_PYTHON=/path/to/python3.x`. Then re-run. |
| `port N (API) is in use by another process` | The script never kills other processes, and you should not either. Ask the user, or pick free ports: `bash scripts/install.sh --ui-port 18766 --api-port 18770` |
| `already runs an artifact-platform API for a DIFFERENT store` | Another board instance owns the port. Leave it alone and use other ports as above. |
| `port 8866/8870 is reserved` | Choose different ports |
| `cannot create data dir` / `cannot write …` | Fix permissions on the named path, or use `--prefix` with a writable directory |
| `store: kept existing …` | Normal. The user's data is preserved. Do not delete or replace it. |
| `… is not valid JSON/TOML; not modified` | The user's `~/.claude.json` / `~/.codex/config.toml` is broken. The board still works. Show the user the error. The snippet is in `~/.artifact-platform/codex-mcp.toml` / `mcp.json.example`. |
| `did not come up … Log …` | Read the printed log tail and fix the cause (often a port or Python problem), then re-run |
| `Grok Bot not found` | Not an error. Lamps are skipped. |

Re-running after any fix is always safe.

## 7. Uninstall

```bash
bash scripts/install.sh --uninstall
```

This stops only this installer's LaunchAgents, systemd units or pid-file processes. It never touches `store.json` and never stops processes it did not start. Skill dirs and MCP entries stay in place. Remove them by hand if the user asks.
