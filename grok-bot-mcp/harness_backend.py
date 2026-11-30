#!/usr/bin/env python3
"""Backend for the grok-bot MCP's write tools (create_bot / start_session).

The MCP itself cannot create a Grok Bot or open a session: bots and sessions
live on the Grok Bot harness server. This module forwards the two §10 tool
calls, unchanged in shape, to a Grok Bot harness connector endpoint that the
**operator of each deployment configures** (no personal cookies, no host-
assistant CreateAgent / SendToAgent, no `grokbot launch`):

  GROK_BOT_HARNESS_URL         base URL, e.g. https://grok-bot.example/api/platform-connector
  GROK_BOT_HARNESS_TOKEN       bearer token (optional), or
  GROK_BOT_HARNESS_TOKEN_FILE  file holding the token (optional)
  GROK_BOT_HARNESS_TIMEOUT     seconds, default 20

Wire contract (JSON over HTTPS, same field names as the MCP tools):

  POST {URL}/create_bot     {platformRole, platformStoreKey, store, name, description,
                             skillPath, skill:{path,sha256,text}, mcpServers}
                            -> {ok, bot:{id, name, serverId}}
  POST {URL}/start_session  {botId, newSession:true, prompt, skillPath,
                             skill:{path,sha256,text}, mcpServers, platformRole, platformStoreKey}
                            -> {ok, sessionId}

With no URL configured the tools still exist and answer honestly
(`code = grok_harness_unconfigured`); they never invent an id.

Every bot really created through this MCP is recorded (identity only, no
message bodies) in GROK_BOT_CREATED_REGISTRY (default <repo>/runtime/
grok-bot-created.json) so list_bots can report its platformRole /
platformStoreKey even before the harness roster syncs, and so a repeat
create_bot for the same store returns the existing bot instead of a duplicate.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY = ROOT / "runtime" / "grok-bot-created.json"

CONNECTOR_ROLE = "artifact-platform-connector"
CODE_UNCONFIGURED = "grok_harness_unconfigured"
CODE_UNREACHABLE = "grok_harness_unreachable"
CODE_REJECTED = "grok_harness_rejected"
CODE_BAD_REPLY = "grok_harness_bad_reply"
CODE_BAD_ARGS = "invalid_arguments"
CODE_NEW_SESSION = "new_session_required"

SKILL_MAX_BYTES = 256 * 1024
_KEY_RE = re.compile(r"^[0-9a-f]{16}$")


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- config

def harness_url() -> str:
    return (os.environ.get("GROK_BOT_HARNESS_URL") or "").strip().rstrip("/")


def _token() -> str:
    tok = (os.environ.get("GROK_BOT_HARNESS_TOKEN") or "").strip()
    if tok:
        return tok
    f = (os.environ.get("GROK_BOT_HARNESS_TOKEN_FILE") or "").strip()
    if f:
        try:
            return Path(f).expanduser().read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


def _timeout() -> float:
    try:
        return float(os.environ.get("GROK_BOT_HARNESS_TIMEOUT") or 20)
    except ValueError:
        return 20.0


def status() -> dict[str, Any]:
    """Read-only: is a real create/session backend configured? Never calls it."""
    url = harness_url()
    out: dict[str, Any] = {
        "ok": True,
        "configured": bool(url),
        "backend": "http" if url else None,
        # Host only (no path / query / credentials) so nothing secret leaks to the UI.
        "endpointHost": urllib.request.urlparse(url).hostname if url else None,
        "tokenConfigured": bool(_token()) if url else False,
        "registry": str(registry_path()),
    }
    if not url:
        out["code"] = CODE_UNCONFIGURED
        out["missing"] = "GROK_BOT_HARNESS_URL"
        out["note"] = (
            "create_bot / start_session 已提供，但这台主机没有配置 Grok Bot harness 的平台对接接口"
            "（GROK_BOT_HARNESS_URL），所以不能真正新建 bot 或开会话。"
        )
    return out


def _unconfigured(what: str) -> dict[str, Any]:
    return {
        "ok": False,
        "code": CODE_UNCONFIGURED,
        "missing": "GROK_BOT_HARNESS_URL",
        "error": (
            f"这台主机的 Grok Bot MCP 没有配置 Grok Bot harness 的平台对接接口（GROK_BOT_HARNESS_URL），"
            f"无法{what}；没有新建任何东西，也没有发出任何内容"
        ),
    }


# ---------------------------------------------------------------- registry

def registry_path() -> Path:
    env = os.environ.get("GROK_BOT_CREATED_REGISTRY")
    return Path(env).expanduser() if env else DEFAULT_REGISTRY


def load_registry() -> list[dict[str, Any]]:
    p = registry_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("bots") if isinstance(data, dict) else None
    return [r for r in (rows or []) if isinstance(r, dict) and r.get("id")]


def _save_registry(rows: list[dict[str, Any]]) -> None:
    p = registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"version": 1, "bots": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def _record_created(bot: dict[str, Any], args: dict[str, Any]) -> None:
    rows = [r for r in load_registry() if str(r.get("id")) != bot["id"]]
    rows.append({
        "id": bot["id"],
        "name": bot.get("name") or "",
        "serverId": bot.get("serverId") or "",
        "platformRole": args["platformRole"],
        "platformStoreKey": args["platformStoreKey"],
        "store": str(args.get("store") or ""),
        "createdAt": _now_iso(),
        "createdVia": "mcp:grok-bot/create_bot",
    })
    _save_registry(rows)


def overlay_roster(bots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill platformRole/StoreKey for bots this MCP created; append ones the roster
    has not synced yet (flagged registeredOnly) so the platform does not create a
    duplicate in the meantime."""
    reg = {str(r["id"]): r for r in load_registry()}
    seen = set()
    for b in bots:
        r = reg.get(str(b.get("id")))
        if not r:
            continue
        seen.add(str(b.get("id")))
        if not b.get("platformRole"):
            b["platformRole"] = str(r.get("platformRole") or "")
        if not b.get("platformStoreKey"):
            b["platformStoreKey"] = str(r.get("platformStoreKey") or "")
    for rid, r in reg.items():
        if rid in seen:
            continue
        bots.append({
            "id": rid,
            "name": str(r.get("name") or ""),
            "title": "",
            "description": "",
            "harness": "",
            "serverId": str(r.get("serverId") or ""),
            "kind": "bot",
            "platformRole": str(r.get("platformRole") or ""),
            "platformStoreKey": str(r.get("platformStoreKey") or ""),
            "registeredOnly": True,
        })
    return bots


# ---------------------------------------------------------------- http

def _post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    url = harness_url() + "/" + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": "artifact-platform-grok-bot-mcp/0.2"}
    tok = _token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    host = urllib.request.urlparse(url).hostname
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as resp:
            raw = resp.read(1024 * 1024)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            j = json.loads(e.read(64 * 1024).decode("utf-8", "replace"))
            if isinstance(j, dict):
                detail = str(j.get("error") or j.get("message") or "")[:300]
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "code": CODE_REJECTED,
                "error": f"Grok Bot harness（{host}）拒绝了 {path}：HTTP {e.code}" + (f"，{detail}" if detail else "")}
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        reason = getattr(e, "reason", e)
        return {"ok": False, "code": CODE_UNREACHABLE, "error": f"连不上 Grok Bot harness（{host}）：{reason}"}
    try:
        out = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"ok": False, "code": CODE_BAD_REPLY, "error": f"Grok Bot harness（{host}）的 {path} 回复不是 JSON"}
    if not isinstance(out, dict):
        return {"ok": False, "code": CODE_BAD_REPLY, "error": f"Grok Bot harness（{host}）的 {path} 回复格式不对"}
    return out


def _skill_payload(skill_path: str) -> dict[str, Any] | None:
    """Ship the skill text too: the harness may not share this host's filesystem."""
    if not skill_path:
        return None
    p = Path(skill_path).expanduser()
    try:
        data = p.read_bytes()[:SKILL_MAX_BYTES]
    except OSError:
        return {"path": str(p), "sha256": None, "text": None}
    return {"path": str(p), "sha256": hashlib.sha256(data).hexdigest(),
            "text": data.decode("utf-8", "replace")}


def _bad(msg: str, code: str = CODE_BAD_ARGS) -> dict[str, Any]:
    return {"ok": False, "code": code, "error": msg}


def _check_identity(args: dict[str, Any]) -> dict[str, Any] | None:
    if args.get("platformRole") != CONNECTOR_ROLE:
        return _bad(f"platformRole 必须是 {CONNECTOR_ROLE}")
    if not _KEY_RE.match(str(args.get("platformStoreKey") or "")):
        return _bad("platformStoreKey 必须是 16 位小写十六进制")
    if not isinstance(args.get("mcpServers") or {}, dict):
        return _bad("mcpServers 必须是对象")
    return None


# ---------------------------------------------------------------- tools

def create_bot(args: dict[str, Any], roster: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    bad = _check_identity(args)
    if bad:
        return bad
    if not str(args.get("name") or "").strip():
        return _bad("name 不能为空")
    key = args["platformStoreKey"]
    # Idempotent per store: an already-created / already-marked connector is returned, not duplicated.
    for b in list(roster or []) + load_registry():
        if b.get("platformRole") == CONNECTOR_ROLE and b.get("platformStoreKey") == key and b.get("id"):
            return {"ok": True, "reused": True,
                    "bot": {"id": str(b["id"]), "name": str(b.get("name") or ""), "serverId": str(b.get("serverId") or "")}}
    if not harness_url():
        return _unconfigured("新建平台对接 bot")
    body = {
        "platformRole": args["platformRole"],
        "platformStoreKey": key,
        "store": str(args.get("store") or ""),
        "name": str(args["name"]),
        "description": str(args.get("description") or ""),
        "skillPath": str(args.get("skillPath") or ""),
        "skill": _skill_payload(str(args.get("skillPath") or "")),
        "mcpServers": args.get("mcpServers") or {},
    }
    res = _post("create_bot", body)
    if not res.get("ok"):
        return {"ok": False, "code": res.get("code") or CODE_REJECTED,
                "error": str(res.get("error") or "Grok Bot harness 没有建出 bot")}
    b = res.get("bot") if isinstance(res.get("bot"), dict) else {}
    if not b.get("id"):
        return {"ok": False, "code": CODE_BAD_REPLY, "error": "Grok Bot harness 回复 ok 但没有 bot id"}
    bot = {"id": str(b["id"]), "name": str(b.get("name") or body["name"]), "serverId": str(b.get("serverId") or "")}
    _record_created(bot, body)
    return {"ok": True, "reused": False, "bot": bot}


def start_session(args: dict[str, Any]) -> dict[str, Any]:
    if args.get("newSession") is not True:
        return _bad("只支持开新会话：newSession 必须为 true（不会追加到已有聊天）", CODE_NEW_SESSION)
    if args.get("sessionId"):
        return _bad("不接受已有会话 id：每次都开新会话", CODE_NEW_SESSION)
    bot_id = str(args.get("botId") or "").strip()
    if not bot_id:
        return _bad("botId 不能为空")
    if not str(args.get("prompt") or "").strip():
        return _bad("prompt 不能为空")
    bad = _check_identity(args)
    if bad:
        return bad
    if not harness_url():
        return _unconfigured("开新会话")
    body = {
        "botId": bot_id,
        "newSession": True,
        "prompt": str(args["prompt"]),
        "skillPath": str(args.get("skillPath") or ""),
        "skill": _skill_payload(str(args.get("skillPath") or "")),
        "mcpServers": args.get("mcpServers") or {},
        "platformRole": args["platformRole"],
        "platformStoreKey": args["platformStoreKey"],
    }
    res = _post("start_session", body)
    if not res.get("ok"):
        return {"ok": False, "code": res.get("code") or CODE_REJECTED,
                "error": str(res.get("error") or "Grok Bot harness 没有开出新会话")}
    sid = res.get("sessionId")
    if not isinstance(sid, (str, int)) or not str(sid).strip():
        return {"ok": False, "code": CODE_BAD_REPLY, "error": "Grok Bot harness 回复 ok 但没有新会话 id"}
    # Whitelist only: never pass message bodies / previews through.
    return {"ok": True, "sessionId": str(sid), "botId": bot_id, "newSession": True}
