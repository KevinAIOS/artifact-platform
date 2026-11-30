"""Grok Bot roster for the platform API — via the grok-bot MCP only.

The API never opens the Grok Bot agents dir itself. It calls the MCP tools
list_bots and list_status, then attaches boundRoleRef / boundRoleName and
run-state fields. If list_bots fails, the caller gets a clear error — no
silent disk fallback. If status is missing, stale (old heartbeat) or
disconnected (or the board is waiting for a remote
Grok Bot host to POST /grok-status), the roster still succeeds, statusConnected is false, statusKind /
statusNote say why, and no runState is attached.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import store as S

# grok-bot-mcp/ beside this module (flat layout, as in this repo) or
# one level up (split layout: <repo>/api/ + <repo>/grok-bot-mcp/).
_HERE = Path(__file__).resolve().parent
_MCP_DIR = next((d for d in (_HERE / "grok-bot-mcp", _HERE.parent / "grok-bot-mcp") if d.is_dir()),
                _HERE.parent / "grok-bot-mcp")
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

import client as GBC  # noqa: E402  (grok-bot-mcp/client.py)
import status_freshness as SF  # noqa: E402  (grok-bot-mcp/status_freshness.py, shared with the MCP)


def _bindings_from_store() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    try:
        store = S.load_store()
    except Exception:
        return out
    for a in store.get("artifacts") or []:
        ont = a.get("ontology") or {}
        cl = ont.get("class")
        if not (cl == "岗位" or (isinstance(cl, list) and "岗位" in cl)):
            continue
        bot_id = ont.get("botId")
        if bot_id:
            out[str(bot_id)] = {
                "boundRoleRef": a.get("reference") or "",
                "boundRoleName": a.get("name") or "",
            }
    return out


def read_status() -> dict[str, Any]:
    """MCP list_status → selected cache, re-checked with the shared freshness rule.

    The MCP loads both GROK_BOT_STATUS_FILE (local watcher) and
    GROK_BOT_STATUS_REMOTE_FILE (POST /grok-status from a Grok Bot host) and picks
    one via status_freshness.select_status — the same function the API's ingest
    uses — so they cannot drift. Never launches the desktop app.
    """
    try:
        st = dict(GBC.list_status())
    except GBC.McpError as e:
        return {
            "ok": False, "connected": False, "via": "mcp:grok-bot/list_status", "error": str(e), "bots": [],
            "statusKind": "error", "watcherLive": False,
        }
    # Defense in depth: the MCP already applies this; re-applying is idempotent and
    # protects against an older MCP that still trusts a stale file. Only a "connected"
    # answer is re-judged; a non-live kind from the MCP (e.g. waiting_remote) stands.
    if st.get("statusKind") != SF.MISSING and (st.get("connected") or not st.get("statusKind")):
        fr = SF.classify(st)
        if not fr["statusConnected"]:
            st["connected"] = False
            st["ok"] = False
            st["bots"] = []
            st["statusKind"] = fr["statusKind"]
            st["watcherLive"] = fr["watcherLive"]
            st["heartbeatAt"] = fr["heartbeatAt"]
            st["ageSec"] = fr["ageSec"]
            st["error"] = st.get("error") or fr["statusNote"]
            if fr["statusKind"] == SF.STALE:
                st["error"] = fr["statusNote"]
    if not st.get("connected"):
        st["bots"] = []
        st["statusNote"] = st.get("error") or st.get("statusNote")
    st.setdefault("statusOrigin", None)
    st.setdefault("statusOriginHost", None)
    return st


def _merge_status(data: dict[str, Any]) -> dict[str, Any]:
    st = read_status()
    live = bool(st.get("connected"))
    data["statusVia"] = "mcp:grok-bot/list_status"
    # True only when the cache says connected AND its heartbeat is fresh.
    data["statusConnected"] = live
    data["statusKind"] = st.get("statusKind") or ("live" if live else "error")
    data["statusWatcherLive"] = bool(st.get("watcherLive"))
    data["statusAt"] = st.get("updatedAt")
    data["statusHeartbeatAt"] = st.get("heartbeatAt")
    data["statusAgeSec"] = st.get("ageSec")
    data["statusStaleAfterSec"] = st.get("staleAfterSec")
    # Which host the window status came from (local watcher or a remote publisher).
    data["statusOrigin"] = st.get("statusOrigin")
    data["statusOriginHost"] = st.get("statusOriginHost")
    data["statusNote"] = None if live else (st.get("error") or SF.NOTE_NOT_ATTACHED)
    if not live:
        # Do not attach runState from a stale / disconnected cache.
        for b in data.get("bots") or []:
            for k in ("runState", "unread", "lastActivity", "statusAt"):
                b.pop(k, None)
        return data
    by_id: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for s in st.get("bots") or []:
        if s.get("id"):
            by_id[str(s["id"])] = s
        if s.get("name"):
            by_name[str(s["name"])] = s
    for b in data.get("bots") or []:
        s = by_id.get(str(b.get("id") or "")) or by_name.get(str(b.get("name") or ""))
        if not s:
            continue
        b["runState"] = s.get("state")
        b["unread"] = s.get("unread")
        b["lastActivity"] = s.get("lastActivity")
        b["statusAt"] = s.get("updatedAt") or st.get("updatedAt")
    return data


def list_bots(kind: str = "all") -> tuple[int, dict[str, Any]]:
    """Return (http_status, payload)."""
    try:
        data = GBC.list_bots(kind)
    except GBC.McpError as e:
        return 502, {"ok": False, "via": "mcp:grok-bot/list_bots", "error": str(e), "bots": []}
    data = dict(data)
    data["via"] = "mcp:grok-bot/list_bots"
    if not data.get("ok"):
        data.setdefault("bots", [])
        return 502 if "invalid kind" not in str(data.get("error")) else 400, data
    bindings = _bindings_from_store()
    bound_ids = set()
    for b in data.get("bots") or []:
        bind = bindings.get(b.get("id"))
        if bind:
            b.update(bind)
            bound_ids.add(b["id"])
    data["boundCount"] = len(bound_ids)
    data["danglingBindings"] = (
        [{"botId": bid, **v} for bid, v in bindings.items() if bid not in bound_ids]
        if (data.get("kind") or "all") == "all"
        else []
    )
    return 200, _merge_status(data)
