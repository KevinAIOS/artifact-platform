#!/usr/bin/env python3
"""Tiny stdio client for the Grok Bot MCP (used by the platform API).

    python3 grok-bot-mcp/client.py [all|bot|group]   # list_bots
    python3 grok-bot-mcp/client.py status            # list_status
    python3 grok-bot-mcp/client.py tools             # tools/list (names only)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

SERVER = Path(__file__).resolve().parent / "server.py"
PROTOCOL_VERSION = "2024-11-05"
DEFAULT_TIMEOUT = float(os.environ.get("GROK_BOT_MCP_TIMEOUT", "10"))


class McpError(RuntimeError):
    pass


def _rpc(method: str, params: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    """Spawn server.py, initialize, send one request (id 2), return the raw JSON-RPC reply."""
    msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "artifact-platform", "version": "0.1.0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": method, "params": params},
    ]
    stdin = "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in msgs)
    cmd = [os.environ.get("GROK_BOT_MCP_PYTHON") or sys.executable or "python3", str(SERVER)]
    try:
        proc = subprocess.run(cmd, input=stdin.encode("utf-8"), capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as e:
        raise McpError(f"grok-bot MCP timed out after {timeout}s") from e
    except OSError as e:
        raise McpError(f"cannot start grok-bot MCP: {e}") from e

    by_id: dict[Any, dict[str, Any]] = {}
    for line in proc.stdout.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(m, dict) and "id" in m:
            by_id[m["id"]] = m
    init = by_id.get(1)
    if not init or "result" not in init:
        err = proc.stderr.decode("utf-8", errors="replace").strip()[-500:]
        raise McpError(f"grok-bot MCP initialize failed (exit {proc.returncode}): {err or init}")
    resp = by_id.get(2)
    if not resp:
        err = proc.stderr.decode("utf-8", errors="replace").strip()[-500:]
        raise McpError(f"grok-bot MCP gave no {method} reply (exit {proc.returncode}): {err}")
    return resp


def call_tool(name: str, arguments: dict[str, Any] | None = None, *, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """Spawn server.py, initialize, call one tool, return its structured result."""
    resp = _rpc("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)
    if "error" in resp:
        raise McpError(f"grok-bot MCP error: {resp['error'].get('message')}")
    result = resp.get("result") or {}
    sc = result.get("structuredContent")
    if isinstance(sc, dict):
        return sc
    for c in result.get("content") or []:
        if c.get("type") == "text":
            return json.loads(c["text"])
    raise McpError("grok-bot MCP returned no content")


def list_tools(*, timeout: float = DEFAULT_TIMEOUT) -> list[str]:
    """Names of the tools this Grok Bot MCP actually advertises (tools/list)."""
    resp = _rpc("tools/list", {}, timeout=timeout)
    if "error" in resp:
        raise McpError(f"grok-bot MCP error: {resp['error'].get('message')}")
    tools = (resp.get("result") or {}).get("tools") or []
    return [str(t.get("name")) for t in tools if isinstance(t, dict) and t.get("name")]


def list_bots(kind: str = "all", *, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return call_tool("list_bots", {"kind": kind}, timeout=timeout)


def list_status(*, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return call_tool("list_status", {}, timeout=timeout)


def main() -> None:
    arg = sys.argv[1] if len(sys.argv) > 1 else "all"
    try:
        if arg == "tools":
            out = {"ok": True, "tools": list_tools()}
        else:
            out = list_status() if arg == "status" else list_bots(arg)
    except McpError as e:
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    sys.exit(0 if out.get("ok") else 1)


if __name__ == "__main__":
    main()
