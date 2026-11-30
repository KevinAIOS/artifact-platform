# Codex hookup

`bash scripts/install.sh` (see `INSTALL.md`) does this:

- skill: `~/.agents/skills/artifact-platform/SKILL.md` (+ `harness/`, `install-info.json`)
- MCP: `~/.codex/config.toml` gets this table:

```toml
[mcp_servers.artifact-platform]
command = "/path/to/python3"
args = ["/path/to/checkout/mcp/server.py"]
env = { ARTIFACT_STORE = "/path/to/home/.artifact-platform/store.json" }
```

  - If the file is missing and Codex is present (`~/.codex/` or `codex` on PATH), the script creates it with only this table.
  - If the file exists, the script replaces only this table and checks the result with `tomllib` before writing. Everything else is kept, and a `.bak-artifact-platform` backup is written.
  - If a safe merge is not possible (Python 3.10 without `tomllib`, an unusual layout, or invalid TOML), the file is left untouched. The script prints the path of the ready-made snippet `~/.artifact-platform/codex-mcp.toml` so you can paste it in.

Then restart Codex.
