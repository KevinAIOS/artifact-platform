#!/usr/bin/env python3
"""PAUSED: the dedicated platform-connector Grok Bot for this deployment.

As of 2026-11-23 this is NOT the panel default (see harness_dispatch: no-@ goes
to the first dispatchable local CLI) and harness_dispatch never calls it. The
code is kept as-is for when connector work resumes. Original design: "Grok Bot" here means one connector bot per deployment/store that does all
platform work for this panel; it is reused if it exists, created if not, and every
send opens a NEW session with that bot, with the platform MCP + skill attached.

Identity (portable, no display names, no hard-coded agent ids):
  - storeKey     = sha256(resolved ARTIFACT_STORE path)[:16]
  - role marker  = CONNECTOR_ROLE ("artifact-platform-connector")
  - binding file = "<store file>.grok-connector.json" next to the store (a sidecar
                   owned by that store; the store rows are never touched).
Reuse order: binding sidecar (verified against the roster when the roster is
readable) → a roster bot whose profile carries platformRole=CONNECTOR_ROLE and
platformStoreKey=<this storeKey> → create via the Grok Bot MCP.

Everything that talks to Grok Bot goes through the grok-bot MCP (the platform
only calls MCP). Create / new-session need two MCP tools the Grok Bot harness
must provide:

  create_bot    {platformRole, platformStoreKey, store, name, description,
                 skillPath, mcpServers}              -> {ok, bot:{id, name, serverId}}
  start_session {botId, newSession:true, prompt, skillPath, mcpServers,
                 platformRole, platformStoreKey}     -> {ok, sessionId}

The grok-bot MCP now implements both, forwarding them to the Grok Bot harness
endpoint the operator configures (GROK_BOT_HARNESS_URL, see
grok-bot-mcp/harness_backend.py). Its read-only `connector_backend` tool says
whether that endpoint is configured; if not, the caller gets
ConnectorUnavailable(code=grok_harness_unconfigured) before anything is
attempted. If a tool is absent, the caller gets a specific Chinese message
naming the missing piece. We never write a binding for a bot that was not really found or
created, never append to an existing chat, and never return message bodies.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import store as S

# grok-bot-mcp/ beside this module (flat layout, as in this repo) or
# one level up (split layout: <repo>/api/ + <repo>/grok-bot-mcp/).
_HERE = Path(__file__).resolve().parent
_MCP_DIR = next((d for d in (_HERE / "grok-bot-mcp", _HERE.parent / "grok-bot-mcp") if d.is_dir()),
                _HERE.parent / "grok-bot-mcp")
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

import client as GBC  # noqa: E402  (grok-bot-mcp/client.py)

HARNESS_ID = "grok-bot-box"
HARNESS_NAME = "Grok Bot"
CONNECTOR_ROLE = "artifact-platform-connector"
BINDING_SUFFIX = ".grok-connector.json"
TOOL_CREATE = "create_bot"
TOOL_SESSION = "start_session"
TOOL_BACKEND = "connector_backend"
VIA = "mcp:grok-bot"

# Missing-piece codes (also returned to the UI as `code`).
CODE_MCP_DOWN = "grok_mcp_unreachable"
CODE_NO_CREATE = "grok_connector_create_unavailable"
CODE_CREATE_FAILED = "grok_connector_create_failed"
CODE_NO_SESSION = "grok_session_unavailable"
CODE_SESSION_FAILED = "grok_session_failed"
CODE_HARNESS_UNCONFIGURED = "grok_harness_unconfigured"

_SUFFIX_OVERRIDE = "没有改发给 Claude／Codex。要现在就用本机 CLI，请在句子里 @Claude 或 @Codex。"


class ConnectorUnavailable(RuntimeError):
    """The connector bot or its new-session path cannot be reached. User-facing."""

    def __init__(self, code: str, message: str, connector: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.connector = connector or {}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def store_key(store_path: Path | None = None) -> str:
    p = Path(store_path) if store_path else S.resolve_store_path()
    return hashlib.sha256(str(p.expanduser().resolve()).encode("utf-8")).hexdigest()[:16]


def binding_path(store_path: Path | None = None) -> Path:
    p = Path(store_path) if store_path else S.resolve_store_path()
    p = p.expanduser().resolve()
    return p.with_name(p.name + BINDING_SUFFIX)


def load_binding(store_path: Path | None = None) -> dict[str, Any] | None:
    path = binding_path(store_path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not data.get("botId"):
        return None
    if data.get("platformRole") != CONNECTOR_ROLE:
        return None
    if data.get("platformStoreKey") and data["platformStoreKey"] != store_key(store_path):
        # Sidecar copied from another deployment: not ours.
        return None
    return data


def save_binding(bot: dict[str, Any], *, store_path: Path | None, via: str) -> dict[str, Any]:
    """Persist a binding for a bot that really exists (found in roster or created)."""
    store = (Path(store_path) if store_path else S.resolve_store_path()).expanduser().resolve()
    data = {
        "version": 1,
        "platformRole": CONNECTOR_ROLE,
        "platformStoreKey": store_key(store),
        "store": str(store),
        "botId": str(bot.get("id")),
        "botName": str(bot.get("name") or ""),
        "serverId": str(bot.get("serverId") or ""),
        "boundVia": via,
        "boundAt": _now_iso(),
    }
    path = binding_path(store)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return data


class McpBackend:
    """Thin seam over grok-bot-mcp/client.py so tests can inject a fake."""

    def list_tools(self) -> list[str]:
        return GBC.list_tools()

    def list_bots(self) -> dict[str, Any]:
        return GBC.list_bots("bot")

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        return GBC.call_tool(name, args, timeout=max(GBC.DEFAULT_TIMEOUT, 30))


def backend_status(be: McpBackend, tools: list[str]) -> dict[str, Any] | None:
    """connector_backend result, or None when the MCP has no such tool (older
    harness MCPs: then create_bot / start_session are taken at face value)."""
    if TOOL_BACKEND not in tools:
        return None
    try:
        st = be.call(TOOL_BACKEND, {})
    except GBC.McpError as e:
        return {"ok": False, "configured": False, "error": str(e)}
    return st if isinstance(st, dict) else {"ok": False, "configured": False}


def _unconfigured_message(st: dict[str, Any]) -> str:
    missing = st.get("missing") or "GROK_BOT_HARNESS_URL"
    return (
        "发给 Grok Bot（本面板专属的平台对接 bot），但现在没法派发：这台面板主机的 Grok Bot MCP 已经有 "
        f"{TOOL_CREATE} / {TOOL_SESSION}，可是没有配置能真正新建 bot、开会话的 Grok Bot harness 接口"
        f"（{missing} 未设置），所以没有新建 bot，这句话也没有发出去。需要部署方配置该接口。" + _SUFFIX_OVERRIDE
    )


def _is_marked_connector(bot: dict[str, Any], key: str) -> bool:
    return bot.get("platformRole") == CONNECTOR_ROLE and bot.get("platformStoreKey") == key


def _public_connector(bot_id: str | None, name: str | None, how: str | None, **extra: Any) -> dict[str, Any]:
    out = {"botId": bot_id, "name": name or None, "resolvedBy": how, "role": CONNECTOR_ROLE}
    out.update(extra)
    return out


def resolve_connector(
    *,
    store_path: Path,
    tools: list[str],
    backend: McpBackend,
    create_args: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Find-or-create the connector bot. Returns {botId, name, resolvedBy}."""
    key = store_key(store_path)
    roster: list[dict[str, Any]] | None
    try:
        data = backend.list_bots()
        roster = list(data.get("bots") or []) if data.get("ok") else None
    except GBC.McpError:
        roster = None

    binding = load_binding(store_path)
    if binding:
        bid = str(binding["botId"])
        if roster is None:
            # Cannot verify right now; trust the durable binding (it was only ever
            # written for a real bot).
            return _public_connector(bid, binding.get("botName"), "binding")
        for b in roster:
            if str(b.get("id")) == bid:
                return _public_connector(bid, b.get("name") or binding.get("botName"), "binding")
        # Bound bot is gone from the roster → fall through to marker / create.

    if roster:
        marked = [b for b in roster if _is_marked_connector(b, key)]
        if marked:
            b = marked[0]
            save_binding(b, store_path=store_path, via="roster-marker")
            return _public_connector(str(b["id"]), b.get("name"), "roster-marker")

    if roster is None:
        # Cannot see the roster, so cannot rule out an existing connector: do not
        # create a possible duplicate.
        raise ConnectorUnavailable(
            CODE_MCP_DOWN,
            "发给 Grok Bot，但读不到 Grok Bot 名单（MCP list_bots 失败），无法确认这份店是否已有对接 bot；"
            "为免重复新建，没有新建。" + _SUFFIX_OVERRIDE,
        )
    if TOOL_CREATE not in tools:
        lost = "原来绑定的对接 bot 已不在 Grok Bot 名单里，" if binding else "这份店还没有绑定对接 bot，名单里也没有带对接标记的 bot，"
        raise ConnectorUnavailable(
            CODE_NO_CREATE,
            "发给 Grok Bot（本面板专属的平台对接 bot），但现在没法派发："
            + lost
            + f"而这台面板主机能调用的 Grok Bot MCP 没有提供创建 bot 的工具（{TOOL_CREATE}），"
            "所以没能新建对接 bot。" + _SUFFIX_OVERRIDE,
        )
    try:
        res = backend.call(TOOL_CREATE, create_args())
    except GBC.McpError as e:
        raise ConnectorUnavailable(CODE_CREATE_FAILED, f"新建 Grok Bot 对接 bot 失败：{e}。" + _SUFFIX_OVERRIDE) from e
    bot = (res or {}).get("bot") or {}
    if not (res or {}).get("ok") or not bot.get("id"):
        if (res or {}).get("code") == CODE_HARNESS_UNCONFIGURED:
            raise ConnectorUnavailable(CODE_HARNESS_UNCONFIGURED, _unconfigured_message(res))
        err = (res or {}).get("error") or "没有返回 bot id"
        raise ConnectorUnavailable(CODE_CREATE_FAILED, f"新建 Grok Bot 对接 bot 失败：{err}。" + _SUFFIX_OVERRIDE)
    save_binding(bot, store_path=store_path, via="created")
    return _public_connector(str(bot["id"]), bot.get("name"), "created")


def mcp_servers_for(store_path: Path, *, mcp_server: Path, python: str) -> dict[str, Any]:
    """Same artifact-platform MCP entry the Claude/Codex path attaches, per run."""
    return {
        "artifact-platform": {
            "command": python,
            "args": [str(Path(mcp_server).expanduser().resolve())],
            "env": {"ARTIFACT_STORE": str(Path(store_path).expanduser().resolve())},
        }
    }


def open_new_session(
    *,
    utterance: str,
    store_path: Path,
    prompt: str,
    skill_path: Path,
    mcp_server: Path,
    python: str,
    backend: McpBackend | None = None,
) -> dict[str, Any]:
    """Resolve the connector, then open a NEW session with the prompt + MCP + skill.

    Returns {connector, sessionId, newSession:True, tools}. Raises
    ConnectorUnavailable with a specific code/message for the missing piece.
    """
    be = backend or McpBackend()
    store = Path(store_path).expanduser().resolve()
    key = store_key(store)
    mcp_servers = mcp_servers_for(store, mcp_server=mcp_server, python=python)
    skill = str(Path(skill_path).expanduser().resolve())
    try:
        tools = be.list_tools()
    except GBC.McpError as e:
        raise ConnectorUnavailable(
            CODE_MCP_DOWN,
            f"发给 Grok Bot，但这台面板主机连不上 Grok Bot MCP：{e}。" + _SUFFIX_OVERRIDE,
        ) from e

    def create_args() -> dict[str, Any]:
        return {
            "platformRole": CONNECTOR_ROLE,
            "platformStoreKey": key,
            "store": str(store),
            "name": "Artifact 平台对接",
            "description": "本面板专属的平台对接 bot：面板里所有平台工作（Artifact／View／Page）都交给它，"
            "通过 artifact-platform MCP 写回同一份店。",
            "skillPath": skill,
            "mcpServers": mcp_servers,
        }

    st = backend_status(be, tools)
    if st is not None and not st.get("configured"):
        # Tools exist but have no real backend on this host: say exactly that, attempt nothing.
        binding = load_binding(store)
        raise ConnectorUnavailable(
            CODE_HARNESS_UNCONFIGURED,
            _unconfigured_message(st),
            _public_connector(binding.get("botId"), binding.get("botName"), "binding") if binding else None,
        )
    connector = resolve_connector(store_path=store, tools=tools, backend=be, create_args=create_args)
    if TOOL_SESSION not in tools:
        raise ConnectorUnavailable(
            CODE_NO_SESSION,
            f"发给 Grok Bot 对接 bot「{connector.get('name') or connector.get('botId')}」，但这台面板主机能调用的 "
            f"Grok Bot MCP 没有提供开新会话的工具（{TOOL_SESSION}），这句话没有发出去。" + _SUFFIX_OVERRIDE,
            connector,
        )
    args = {
        "botId": connector["botId"],
        "newSession": True,  # never append to an existing chat
        "prompt": prompt,
        "skillPath": skill,
        "mcpServers": mcp_servers,
        "platformRole": CONNECTOR_ROLE,
        "platformStoreKey": key,
    }
    try:
        res = be.call(TOOL_SESSION, args)
    except GBC.McpError as e:
        raise ConnectorUnavailable(CODE_SESSION_FAILED, f"给 Grok Bot 对接 bot 开新会话失败：{e}。" + _SUFFIX_OVERRIDE, connector) from e
    sid = (res or {}).get("sessionId")
    if not (res or {}).get("ok") or not sid:
        if (res or {}).get("code") == CODE_HARNESS_UNCONFIGURED:
            raise ConnectorUnavailable(CODE_HARNESS_UNCONFIGURED, _unconfigured_message(res), connector)
        err = (res or {}).get("error") or "没有返回新会话 id"
        raise ConnectorUnavailable(CODE_SESSION_FAILED, f"给 Grok Bot 对接 bot 开新会话失败：{err}。" + _SUFFIX_OVERRIDE, connector)
    return {"connector": connector, "sessionId": str(sid), "newSession": True, "tools": tools}


def capabilities(backend: McpBackend | None = None, store_path: Path | None = None) -> dict[str, Any]:
    """Cheap, read-only: what the connector path can do on this host (for inventory/UI)."""
    be = backend or McpBackend()
    try:
        tools = be.list_tools()
        reachable = True
    except GBC.McpError:
        tools, reachable = [], False
    binding = load_binding(store_path)
    st = backend_status(be, tools) if reachable else None
    # Older MCPs without connector_backend: tool presence is all we can know.
    configured = True if st is None else bool(st.get("configured"))
    has_create, has_session = TOOL_CREATE in tools, TOOL_SESSION in tools
    out: dict[str, Any] = {
        "mcpReachable": reachable,
        "hasCreateTool": has_create,
        "hasSessionTool": has_session,
        "backendConfigured": configured if reachable else False,
        "backendHost": (st or {}).get("endpointHost"),
        "canCreate": has_create and configured,
        "canStartSession": has_session and configured,
        "bound": bool(binding),
        "botId": (binding or {}).get("botId"),
        "role": CONNECTOR_ROLE,
        "gap": None,
    }
    if not reachable:
        out["gap"] = CODE_MCP_DOWN
    elif not has_create and not bool(binding):
        out["gap"] = CODE_NO_CREATE
    elif not has_session:
        out["gap"] = CODE_NO_SESSION
    elif not configured:
        out["gap"] = CODE_HARNESS_UNCONFIGURED
        out["gapMissing"] = (st or {}).get("missing") or "GROK_BOT_HARNESS_URL"
    return out
