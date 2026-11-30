"""Remote window-status ingest: POST /grok-status from a watcher on a Grok Bot host.

The board host and the Grok Bot host may be different machines. A watcher
(scripts/watch-status.py --publish <board-api>) on the Grok Bot host POSTs its
status payload here; this module validates it, strips anything that could be a
message body, stamps the board server's clock and atomically writes
GROK_BOT_STATUS_REMOTE_FILE (default <repo>/runtime/status.remote.json) — a file
separate from the local watcher's GROK_BOT_STATUS_FILE so they never fight.

Freshness: heartbeatAt is the *board server's* receive time, so "fresh" means
"time since the last successful POST" and clock skew between hosts cannot make a
just-posted snapshot look stale. The publisher's own heartbeat is kept as
originHeartbeatAt. Same 45s rule (status_freshness.py) as the local file.

Auth (optional): if ARTIFACT_STATUS_TOKEN is set, require
`Authorization: Bearer <token>` or `X-Artifact-Status-Token: <token>`. If unset,
anyone who can reach the API port can post window status (same trust model as
the rest of this isolated API; only run-state flags, never message bodies, are
accepted). Set the token when the API is reachable beyond a trusted network.

Never launches anything. Stdlib only.
"""
from __future__ import annotations

import hmac
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

# grok-bot-mcp/ beside this module (flat layout, as in this repo) or
# one level up (split layout: <repo>/api/ + <repo>/grok-bot-mcp/).
_HERE = Path(__file__).resolve().parent
_MCP_DIR = next((d for d in (_HERE / "grok-bot-mcp", _HERE.parent / "grok-bot-mcp") if d.is_dir()),
                _HERE.parent / "grok-bot-mcp")
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

import status_freshness as SF  # noqa: E402

MAX_BODY_BYTES = 1_000_000
MAX_BOTS = 1000
_STATES = ("working", "idle", "needs_input")
_REASONS = (SF.LIVE, SF.NOT_ATTACHED, SF.NO_GROKBOT, SF.ERROR, SF.STOPPED)
FALLBACK_HOST = "未上报主机名的 Grok Bot 主机"


class IngestError(ValueError):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _str(v: Any, limit: int = 200) -> str:
    return "".join(ch for ch in str(v) if ch.isprintable())[:limit] if v is not None else ""


def _ts(v: Any) -> str | None:
    return v if isinstance(v, str) and SF.parse_iso(v) else None


def _int(v: Any) -> int:
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def check_auth(headers: Mapping[str, str] | Any, token: str | None = None) -> bool:
    """True if no ARTIFACT_STATUS_TOKEN is configured, or the request carries it."""
    token = os.environ.get("ARTIFACT_STATUS_TOKEN") if token is None else token
    if not token:
        return True
    got = (headers.get("X-Artifact-Status-Token") or "").strip()
    auth = (headers.get("Authorization") or "").strip()
    if not got and auth[:7].lower() == "bearer ":
        got = auth[7:].strip()
    return bool(got) and hmac.compare_digest(got.encode("utf-8"), token.encode("utf-8"))


def _clean_bot(b: Any) -> dict[str, Any] | None:
    """Whitelist run-state fields only. preview / body / text / content / message never survive."""
    if not isinstance(b, dict):
        return None
    state = b.get("state")
    if state not in _STATES:
        state = "needs_input" if b.get("needsInput") else "working" if b.get("running") else "idle"
    return {
        "id": _str(b.get("id")),
        "name": _str(b.get("name")),
        "state": state,
        "running": state == "working",
        "needsInput": state == "needs_input",
        "unread": _int(b.get("unread")),
        "lastActivity": _ts(b.get("lastActivity")),
        "updatedAt": _ts(b.get("updatedAt")),
    }


def sanitize(body: Any, now: datetime | None = None, peer: str | None = None) -> dict[str, Any]:
    """Validated, body-free remote snapshot (not yet written). Raises IngestError(400)."""
    if not isinstance(body, dict):
        raise IngestError(400, "JSON body must be an object")
    now = now or datetime.now(timezone.utc)
    connected = bool(body.get("connected"))
    ok = body.get("ok", connected) is not False
    reason = body.get("reason") if body.get("reason") in _REASONS else None
    if reason is None:
        reason = (SF.LIVE if ok else SF.ERROR) if connected else SF.NOT_ATTACHED
    if not connected and reason == SF.LIVE:
        reason = SF.NOT_ATTACHED
    bots: list[dict[str, Any]] = []
    if connected:
        raw = body.get("bots")
        if raw is not None and not isinstance(raw, list):
            raise IngestError(400, "bots must be a list")
        for b in (raw or [])[:MAX_BOTS]:
            c = _clean_bot(b)
            if c:
                bots.append(c)
    host = SF.clean_host(body.get("originHost")) or SF.clean_host(body.get("host"))
    stamp = _iso(now)
    out: dict[str, Any] = {
        "ok": ok and connected and reason == SF.LIVE,
        "connected": connected,
        "reason": reason,
        "via": "grokbot-bridge (remote ingest)",
        "source": _str(body.get("source"), 300),
        "origin": "remote",
        "originHost": host or FALLBACK_HOST,
        "originHostReported": bool(host),
        "updatedAt": _ts(body.get("updatedAt")) or stamp,
        "originHeartbeatAt": _ts(body.get("heartbeatAt")),
        "heartbeatAt": stamp,
        "ingestedAt": stamp,
        "bots": bots,
    }
    if peer:
        out["peer"] = _str(peer, 64)
    if body.get("port") is not None:
        out["port"] = _int(body.get("port"))
    if body.get("error"):
        out["error"] = _str(body.get("error"), 500)
    return out


def write_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.ingest.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def ingest(body: Any, path: Path | None = None, now: datetime | None = None,
           peer: str | None = None) -> tuple[int, dict[str, Any]]:
    """Validate + persist one remote snapshot. Returns (http_status, payload)."""
    try:
        snap = sanitize(body, now=now, peer=peer)
    except IngestError as e:
        return e.code, {"ok": False, "error": str(e)}
    path = path or SF.remote_status_path()
    write_atomic(path, snap)
    fr = SF.classify(snap, now=now)
    return 200, {
        "ok": True,
        "stored": str(path.name),
        "statusKind": fr["statusKind"],
        "statusConnected": fr["statusConnected"],
        "statusNote": fr["statusNote"],
        "heartbeatAt": snap["heartbeatAt"],
        "ingestedAt": snap["ingestedAt"],
        "originHeartbeatAt": snap["originHeartbeatAt"],
        "origin": snap["origin"],
        "originHost": snap["originHost"],
        "botCount": len(snap["bots"]),
        "staleAfterSec": fr["staleAfterSec"],
    }


def ingest_raw(raw: bytes, path: Path | None = None, now: datetime | None = None,
               peer: str | None = None) -> tuple[int, dict[str, Any]]:
    """Same as ingest() but from the raw request body (400 on bad JSON / too large)."""
    if len(raw) > MAX_BODY_BYTES:
        return 413, {"ok": False, "error": "status payload too large"}
    try:
        body = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return 400, {"ok": False, "error": f"invalid JSON: {e}"}
    return ingest(body, path=path, now=now, peer=peer)
