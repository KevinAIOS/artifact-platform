# Claude Code hookup

`bash scripts/install.sh` (see `INSTALL.md`) does this:

- skill: `~/.claude/skills/artifact-platform/SKILL.md` (+ `harness/`, `install-info.json` with repo/store/ports)
- MCP: `~/.claude.json` → `mcpServers["artifact-platform"]` = `python3 <checkout>/mcp/server.py`, `ARTIFACT_STORE=~/.artifact-platform/store.json`. The script merges into the existing file, so other servers are kept.

Then restart Claude Code. Check the result with `/mcp`: `artifact-platform` should be connected. Also try a tool call such as `list_classes`.

Only the API/UI were wanted? Re-run with `--no-mcp --no-skill`.
