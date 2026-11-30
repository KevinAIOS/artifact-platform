#!/usr/bin/env python3
"""Grok Bot harness MCP (stdio, stdlib only).

The Grok Bot harness opens this MCP; the platform only calls it.
Tools: list_bots (identity roster), list_status (run state cache from grokbot-bridge),
create_bot / start_session (platform-connector bot + NEW session, forwarded to the
operator-configured Grok Bot harness endpoint, see harness_backend.py) and
connector_backend (read-only: is that endpoint configured).
Role binding is the platform's job. Nothing here launches the desktop app.

Source of truth (read only inside this process):
  GROK_BOT_AGENTS_DIR  (<dir>/*/profile.json; no default, set it to enable)  → live:true
  else GROK_BOT_SNAPSHOT or <repo>/bots.json                                  → live:false
  GROK_BOT_GROUP_IDS   comma-separated ids listed as kind=group (default: none)
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))
import status_freshness as SF  # noqa: E402  (shared with api/grok_bots.py)
import harness_backend as HB  # noqa: E402  (create_bot / start_session backend)

SERVER_NAME = "grok-bot"
SERVER_VERSION = "0.2.0"
PROTOCOL_VERSION = "2024-11-05"

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SNAP = ROOT / "bots.json"



def _group_ids_from_env() -> frozenset[str]:
    raw = os.environ.get("GROK_BOT_GROUP_IDS") or ""
    return frozenset(x.strip() for x in raw.split(",") if x.strip())


# Group chats are listed as kind=group, never as role bots. Configure via env.
GROUP_IDS = _group_ids_from_env()
FIELDS = ("id", "name", "title", "description", "harness", "serverId", "kind")
KINDS = ("bot", "group", "all")

TOOLS = [
    {
        "name": "list_bots",
        "description": (
            "List Grok Bot identities known to this harness (bots and group chats). "
            "Each entry: id, name, title, description, harness, serverId, kind (bot|group). "
            "Identity roster only; role binding is the platform's job."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": list(KINDS),
                    "description": "Filter: bot | group | all (default all)",
                }
            },
        },
    },
    {
        "name": "list_status",
        "description": (
            "Read the current Grok Bot run-state cache written by scripts/watch-status.py "
            "(local file, or the last POST /grok-status from a watcher on the Grok Bot host; "
            "statusOrigin / statusOriginHost say which) "
            "(via unofficial grokbot-bridge: working / idle / needs_input, unread, lastActivity). "
            "Does not launch the desktop app. connected=true only when the cache says connected AND its "
            "heartbeat is fresh (GROK_BOT_STATUS_STALE_SEC, default 45). Missing/stale cache or a watcher not "
            "attached to the window → connected=false, statusKind explains why, and no per-bot state is returned."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "create_bot",
        "description": (
            "Create the dedicated platform-connector Grok Bot for one panel store (or return the one already "
            "created for that platformStoreKey). Forwarded to the Grok Bot harness endpoint the operator "
            "configured (GROK_BOT_HARNESS_URL); unconfigured → ok:false, code=grok_harness_unconfigured, "
            "nothing created. Returns {ok, bot:{id,name,serverId}}. platformRole/platformStoreKey are kept "
            "as identity metadata so list_bots reports them."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "platformRole": {"type": "string", "enum": [HB.CONNECTOR_ROLE]},
                "platformStoreKey": {"type": "string", "description": "sha256(store path)[:16]"},
                "store": {"type": "string"},
                "name": {"type": "string"},
                "description": {"type": "string"},
                "skillPath": {"type": "string"},
                "mcpServers": {"type": "object"},
            },
            "required": ["platformRole", "platformStoreKey", "name"],
        },
    },
    {
        "name": "start_session",
        "description": (
            "Open a NEW session with a Grok Bot (newSession must be true; never appends to an existing chat), "
            "attaching the per-run skill and MCP servers, and send the prompt. Forwarded to the configured "
            "Grok Bot harness endpoint (GROK_BOT_HARNESS_URL). Returns {ok, sessionId} only — no message bodies."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "botId": {"type": "string"},
                "newSession": {"type": "boolean", "const": True},
                "prompt": {"type": "string"},
                "skillPath": {"type": "string"},
                "mcpServers": {"type": "object"},
                "platformRole": {"type": "string", "enum": [HB.CONNECTOR_ROLE]},
                "platformStoreKey": {"type": "string"},
            },
            "required": ["botId", "newSession", "prompt", "platformRole", "platformStoreKey"],
        },
    },
    {
        "name": "connector_backend",
        "description": (
            "Read-only: whether create_bot / start_session have a real Grok Bot harness endpoint configured "
            "on this host ({ok, configured, backend, endpointHost, code?, missing?}). Never calls the endpoint."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _live_dir() -> Path | None:
    env = os.environ.get("GROK_BOT_AGENTS_DIR")
    return Path(env).expanduser() if env else None


def _snapshot_path() -> Path:
    env = os.environ.get("GROK_BOT_SNAPSHOT")
    return Path(env).expanduser() if env else DEFAULT_SNAP


def _entry(id_: str, p: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": id_,
        "name": str(p.get("name") or ""),
        "title": str(p.get("title") or ""),
        "description": str(p.get("description") or ""),
        "harness": str(p.get("harness") or ""),
        "serverId": str(p.get("serverId") or ""),
        "kind": "group" if id_ in GROUP_IDS else "bot",
        # Identity metadata only (never message bodies): lets the platform recognise
        # "the dedicated platform-connector bot for store X" without a display name.
        "platformRole": str(p.get("platformRole") or ""),
        "platformStoreKey": str(p.get("platformStoreKey") or ""),
    }


def _read_live(agents: Path) -> tuple[list[dict[str, Any]], list[str]]:
    bots: list[dict[str, Any]] = []
    warnings: list[str] = []
    for d in sorted(agents.iterdir()):
        prof = d / "profile.json"
        if not d.is_dir() or not prof.is_file():
            continue
        try:
            p = json.loads(prof.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            warnings.append(f"{d.name}: {e}")
            continue
        if isinstance(p, dict):
            bots.append(_entry(d.name, p))
    return bots, warnings


def _read_snapshot(snap: Path) -> list[dict[str, Any]]:
    data = json.loads(snap.read_text(encoding="utf-8"))
    rows = data.get("bots") if isinstance(data, dict) else data
    return [_entry(str(b.get("id") or ""), b) for b in (rows or []) if isinstance(b, dict) and b.get("id")]


def tool_list_bots(args: dict[str, Any]) -> dict[str, Any]:
    kind = (args.get("kind") or "all").strip().lower()
    if kind not in KINDS:
        return {"ok": False, "error": f"invalid kind: {kind!r} (expected bot|group|all)"}
    live_dir = _live_dir()
    warnings: list[str] = []
    if live_dir is not None and live_dir.is_dir():
        bots, warnings = _read_live(live_dir)
        live, source = True, str(live_dir)
    else:
        snap = _snapshot_path()
        if not snap.is_file():
            return {
                "ok": False,
                "live": False,
                "error": (
                    f"no Grok Bot source: {live_dir or 'GROK_BOT_AGENTS_DIR unset'} "
                    f"and snapshot {snap} missing"
                ),
            }
        bots = _read_snapshot(snap)
        live, source = False, str(snap)
    # Bots this MCP really created: fill their identity markers / list them until the roster syncs.
    bots = HB.overlay_roster(bots)
    if kind != "all":
        bots = [b for b in bots if b["kind"] == kind]
    out: dict[str, Any] = {
        "ok": True,
        "live": live,
        "source": source,
        "kind": kind,
        "count": len(bots),
        "bots": bots,
    }
    if warnings:
        out["warnings"] = warnings
    return out



def _status_path() -> Path:
    return SF.local_status_path()


def _remote_status_path() -> Path:
    return SF.remote_status_path()


def _status_result(path: Path, data: dict[str, Any] | None, error: str | None = None,
                   fr: dict[str, Any] | None = None) -> dict[str, Any]:
    """Apply the shared freshness rule. Not live → no per-bot state is passed on."""
    fr = fr or SF.classify(data)
    live = fr["statusConnected"]
    bots: list[dict[str, Any]] = []
    if live and isinstance(data, dict):
        # Never pass message previews through.
        for b in data.get("bots") or []:
            if not isinstance(b, dict):
                continue
            bots.append({
                "id": str(b.get("id") or ""),
                "name": str(b.get("name") or ""),
                "state": str(b.get("state") or ""),
                "running": bool(b.get("running")),
                "needsInput": bool(b.get("needsInput")),
                "unread": int(b.get("unread") or 0),
                "lastActivity": b.get("lastActivity"),
                "updatedAt": b.get("updatedAt"),
            })
    d = data if isinstance(data, dict) else {}
    return {
        "ok": live,
        # connected = cache says connected AND heartbeat fresh (see status_freshness.py).
        "connected": live,
        "cacheConnected": bool(d.get("connected")),
        "statusKind": fr["statusKind"],
        "watcherLive": fr["watcherLive"],
        "heartbeatAt": fr["heartbeatAt"],
        "ageSec": fr["ageSec"],
        "staleAfterSec": fr["staleAfterSec"],
        "statusOrigin": fr.get("statusOrigin"),
        "statusOriginHost": fr.get("statusOriginHost"),
        "statusNote": None if live else fr["statusNote"],
        "via": d.get("via") or "grokbot-bridge",
        "source": d.get("source") or str(path),
        "updatedAt": d.get("updatedAt"),
        "ingestedAt": d.get("ingestedAt"),
        "error": error or (None if live else fr["statusNote"]),
        "bots": bots,
    }


def tool_list_status(_args: dict[str, Any]) -> dict[str, Any]:
    """Local watcher cache + remote ingest cache → SF.select_status (same rule as the API)."""
    lp, rp = _status_path(), _remote_status_path()
    data, fr, errs = SF.read_selected(lp, rp)
    path = rp if isinstance(data, dict) and data.get("origin") == "remote" else lp
    r = _status_result(path, data, fr=fr)
    if errs and fr["statusKind"] == SF.MISSING:
        # Half-written / unreadable: treated like missing, report why.
        r["error"] = "；".join(errs)
    return r


def tool_create_bot(args: dict[str, Any]) -> dict[str, Any]:
    roster = tool_list_bots({"kind": "bot"})
    if not roster.get("ok"):
        # Cannot see the roster → cannot rule out an existing connector: do not create a duplicate.
        return {"ok": False, "code": "roster_unreadable",
                "error": "读不到 Grok Bot 名单，为免重复新建，没有新建：" + str(roster.get("error") or "")}
    return HB.create_bot(args, roster.get("bots") or [])


def tool_start_session(args: dict[str, Any]) -> dict[str, Any]:
    return HB.start_session(args)


def tool_connector_backend(_args: dict[str, Any]) -> dict[str, Any]:
    return HB.status()


DISPATCH = {
    "list_bots": tool_list_bots,
    "list_status": tool_list_status,
    "create_bot": tool_create_bot,
    "start_session": tool_start_session,
    "connector_backend": tool_connector_backend,
}


def ok_result(id_: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def err_result(id_: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    id_ = msg.get("id", None)
    method = msg.get("method") or ""
    params = msg.get("params") or {}
    is_notification = "id" not in msg

    if method == "initialize":
        return ok_result(
            id_,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        )
    if method in ("notifications/initialized", "initialized"):
        return None if is_notification else ok_result(id_, {})
    if method == "ping":
        return ok_result(id_, {})
    if method in ("tools/list", "list_tools"):
        return ok_result(id_, {"tools": TOOLS})
    if method in ("tools/call", "call_tool"):
        name = params.get("name")
        arguments = params.get("arguments") or params.get("args") or {}
        if name not in DISPATCH:
            return err_result(id_, -32601, f"unknown tool: {name}")
        try:
            result = DISPATCH[name](arguments if isinstance(arguments, dict) else {})
        except Exception as e:  # noqa: BLE001
            return err_result(id_, -32000, str(e))
        return ok_result(
            id_,
            {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "structuredContent": result,
                "isError": not result.get("ok", False),
            },
        )
    if is_notification:
        return None
    return err_result(id_, -32601, f"method not found: {method}")


def write_message(msg: dict[str, Any], *, framed: bool) -> None:
    body = json.dumps(msg, ensure_ascii=False)
    if framed:
        data = body.encode("utf-8")
        sys.stdout.buffer.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii") + data)
    else:
        sys.stdout.buffer.write((body + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def iter_messages() -> Iterator[tuple[Any, bool]]:
    """Newline-delimited JSON (MCP stdio) plus Content-Length framing, like artifact-platform."""
    stdin = sys.stdin.buffer
    while True:
        line = stdin.readline()
        if not line:
            return
        if line.lower().startswith(b"content-length:"):
            try:
                length = int(line.split(b":", 1)[1].strip())
            except ValueError:
                write_message(err_result(None, -32700, "bad Content-Length"), framed=True)
                continue
            while True:  # skip remaining headers up to blank line
                h = stdin.readline()
                if not h or not h.strip():
                    break
            payload = stdin.read(length)
            try:
                yield json.loads(payload.decode("utf-8")), True
            except json.JSONDecodeError as e:
                write_message(err_result(None, -32700, f"parse error: {e}"), framed=True)
            continue
        text = line.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        try:
            yield json.loads(text), False
        except json.JSONDecodeError as e:
            write_message(err_result(None, -32700, f"parse error: {e}"), framed=False)


def main() -> None:
    for msg, framed in iter_messages():
        if not isinstance(msg, dict):
            write_message(err_result(None, -32600, "invalid request"), framed=framed)
            continue
        out = handle(msg)
        if out is not None:
            write_message(out, framed=framed)


if __name__ == "__main__":
    main()
