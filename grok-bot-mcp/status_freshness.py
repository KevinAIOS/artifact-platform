"""Freshness + local/remote selection of the Grok Bot run-state cache.

Shared by grok-bot-mcp/server.py (list_status), api/grok_bots.py, api/status_ingest.py
and the API's SSE stream so they cannot drift. Pure functions, stdlib only.

Rule: the window state is "live" only when the cache says connected AND its
heartbeat is fresh. A stale file (dead watcher, yesterday's idle) is never
used to paint lamps: callers drop per-bot runState and fall back to tasks.

Two cache files (any deployment):
  GROK_BOT_STATUS_FILE         local watcher on the board host (default <repo>/runtime/status.json)
  GROK_BOT_STATUS_REMOTE_FILE  last POST /grok-status from a watcher on a Grok Bot host
                               (default <repo>/runtime/status.remote.json)
select_status(local, remote) picks one (see its docstring). The board host may
have no grokbot CLI at all while Grok Bot runs on another machine; that is
"waiting_remote", never "the user has no grokbot".

Freshness uses heartbeatAt (written by scripts/watch-status.py on a timer and on
every write; for remote ingest it is the board server's receive time); old files
without it fall back to updatedAt.

Env:
  GROK_BOT_STATUS_STALE_SEC  seconds after the last heartbeat before the cache
                             counts as stale (default 45; must stay clearly
                             longer than the watcher heartbeat, default 10s).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_STALE_SEC = 45.0
REPO_ROOT = Path(__file__).resolve().parent.parent

# statusKind values
LIVE = "live"                  # watcher fresh, connected to the window
MISSING = "missing"            # no cache file at all (neither local nor remote)
STALE = "stale"                # cache exists but heartbeat too old (watcher / publisher down)
STOPPED = "stopped"            # watcher wrote a clean "stopped" marker
NO_GROKBOT = "no_grokbot"      # watcher fresh, but grokbot CLI missing on the *watcher host*
NOT_ATTACHED = "not_attached"  # watcher fresh, grokbot present, window debug port not attached
ERROR = "error"                # watcher fresh, but grokbot status/bots failed
WAITING_REMOTE = "waiting_remote"  # board host has no local CLI; waiting for POST /grok-status

WATCHER_LIVE_KINDS = frozenset({LIVE, NO_GROKBOT, NOT_ATTACHED, ERROR})
# Kinds that are a real window-relevant report (a stale copy of them is surfaced as "stale").
REAL_REASONS = frozenset({LIVE, NOT_ATTACHED, ERROR})

PUBLISH_HINT = (
    "请在运行 Grok Bot 的那台机器上运行一次 python3 scripts/install-status-reporter.py --publish http://<看板主机>:<API 端口>"
    "（或设 ARTIFACT_API）。装好后会随用户登录自动上报，断线会重试；不会启动 Grok Bot。"
    "窗口状态发到看板 API 的 POST /grok-status。"
)
NOTE_MISSING = (
    "窗口状态未连接：看板这边还没有任何窗口状态（本地缓存和远端上报都没有）。serve.sh 启动时会写入等待标记，"
    "并在看板主机有 grokbot 时监督 scripts/watch-status.py；看到这条说明服务里的监视进程或标记丢了。"
    + PUBLISH_HINT
)
NOTE_WAITING_REMOTE = (
    "窗口状态未连接：看板正在等待运行 Grok Bot 的机器上报状态（看板主机上没有 grokbot CLI，也还没有收到新鲜的远端状态）。"
    + PUBLISH_HINT
    + "这不代表 Grok Bot 应用没在运行，也不是只有「在服务器上装 grokbot」一条路。"
)
NOTE_NOT_ATTACHED = (
    "未连接到 Grok Bot 窗口（需要在运行 Grok Bot 的那台机器上由操作者显式执行 grokbot launch；平台不会自动 launch）。"
    "监视进程会继续重试。"
)
NOTE_NO_GROKBOT_TAIL = (
    "（已查 GROK_BOT_BIN、PATH、<repo>/tools/node_modules/.bin/grokbot）。"
    "这不代表 Grok Bot 应用没在运行：如果 Grok Bot 在另一台机器上，请在那台机器上运行监视进程并上报到看板。"
)
NOTE_STOPPED = "状态监视进程已停止，不使用其中的 idle/working。"

_MAX_HOST = 128


def clean_host(v: Any) -> str | None:
    """A printable, bounded host label, or None."""
    if not isinstance(v, str):
        return None
    s = "".join(ch for ch in v.strip() if ch.isprintable())[:_MAX_HOST].strip()
    return s or None


def _from(host: str | None) -> str:
    return f"（来自 {host}）" if host else ""


def note_no_grokbot(host: str | None) -> str:
    where = f"监视进程所在主机 {host}" if host else "监视进程所在主机"
    return f"{where} 上找不到 grokbot CLI" + NOTE_NO_GROKBOT_TAIL


def note_not_attached(host: str | None) -> str:
    return NOTE_NOT_ATTACHED + (f"状态来自 {host}。" if host else "")


def local_status_path() -> Path:
    env = os.environ.get("GROK_BOT_STATUS_FILE")
    return Path(env).expanduser() if env else REPO_ROOT / "runtime" / "status.json"


def remote_status_path() -> Path:
    env = os.environ.get("GROK_BOT_STATUS_REMOTE_FILE")
    return Path(env).expanduser() if env else REPO_ROOT / "runtime" / "status.remote.json"


def load_status_file(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """(data, error). Missing file → (None, None); unreadable / not an object → (None, reason)."""
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return None, f"状态缓存读不了（{path.name}）：{e}"
    if not isinstance(data, dict):
        return None, f"status cache {path.name} is not an object"
    return data, None


def stale_after_sec() -> float:
    raw = os.environ.get("GROK_BOT_STATUS_STALE_SEC")
    try:
        v = float(raw) if raw not in (None, "") else DEFAULT_STALE_SEC
    except ValueError:
        v = DEFAULT_STALE_SEC
    return v if v > 0 else DEFAULT_STALE_SEC


def parse_iso(v: Any) -> datetime | None:
    if not v or not isinstance(v, str):
        return None
    s = v.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def heartbeat_of(data: dict[str, Any]) -> str | None:
    return data.get("heartbeatAt") or data.get("updatedAt")


def _reason(data: dict[str, Any]) -> str:
    r = str(data.get("reason") or "")
    if r:
        return r
    # Older watcher files had no reason field.
    err = str(data.get("error") or "")
    if "找不到 grokbot" in err:
        return NO_GROKBOT
    if data.get("connected"):
        return ERROR if data.get("ok") is False else LIVE
    return NOT_ATTACHED


def _origin(data: dict[str, Any]) -> dict[str, Any]:
    o = data.get("origin")
    return {"statusOrigin": o if o in ("local", "remote") else None, "statusOriginHost": clean_host(data.get("originHost"))}


def classify(data: dict[str, Any] | None, now: datetime | None = None, stale_sec: float | None = None) -> dict[str, Any]:
    """Classify one status cache (raw file dict, or a list_status result).

    Returns {statusKind, statusConnected, watcherLive, heartbeatAt, ageSec,
    staleAfterSec, statusNote, statusOrigin, statusOriginHost}. statusConnected
    is True only for kind=live.
    """
    now = now or datetime.now(timezone.utc)
    limit = float(stale_sec) if stale_sec is not None else stale_after_sec()
    base = {"staleAfterSec": limit, "heartbeatAt": None, "ageSec": None, "statusOrigin": None, "statusOriginHost": None}
    if not isinstance(data, dict) or data.get("statusKind") == MISSING or data.get("missing"):
        return {**base, "statusKind": MISSING, "statusConnected": False, "watcherLive": False, "statusNote": NOTE_MISSING}

    org = _origin(data)
    host = org["statusOriginHost"]
    hb_raw = heartbeat_of(data)
    hb = parse_iso(hb_raw)
    age = (now - hb).total_seconds() if hb else None
    out = {**base, **org, "heartbeatAt": hb_raw, "ageSec": None if age is None else round(age, 1)}

    reason = _reason(data)
    # A standing state, not a report: it never turns stale just because the marker aged.
    if reason == WAITING_REMOTE or data.get("statusKind") == WAITING_REMOTE:
        return {**out, "statusKind": WAITING_REMOTE, "statusConnected": False, "watcherLive": False,
                "statusNote": NOTE_WAITING_REMOTE}

    # Stale: no heartbeat, too old, or absurdly far in the future (clock jump).
    if age is None or age > limit or age < -limit:
        when = hb_raw or "无"
        src = f"来自 {host}，" if host else ""
        return {**out, "statusKind": STALE, "statusConnected": False, "watcherLive": False,
                "statusNote": f"窗口状态缓存已过期（{src}最后心跳 {when}），不使用其中的 idle/working。状态流断开或过期。"}

    if reason == STOPPED:
        note = (f"{host} 上的" + NOTE_STOPPED) if host else NOTE_STOPPED
        return {**out, "statusKind": STOPPED, "statusConnected": False, "watcherLive": False, "statusNote": note}
    if data.get("connected") and data.get("ok", True) is not False and reason in (LIVE, ""):
        return {**out, "statusKind": LIVE, "statusConnected": True, "watcherLive": True, "statusNote": None}
    if reason == NO_GROKBOT:
        return {**out, "statusKind": NO_GROKBOT, "statusConnected": False, "watcherLive": True,
                "statusNote": note_no_grokbot(host)}
    if reason == NOT_ATTACHED:
        return {**out, "statusKind": NOT_ATTACHED, "statusConnected": False, "watcherLive": True,
                "statusNote": note_not_attached(host)}
    err = data.get("error") or "窗口状态读取失败。"
    return {**out, "statusKind": ERROR, "statusConnected": False, "watcherLive": True,
            "statusNote": (f"{host}：{err}" if host else err)}


def _hb_key(data: dict[str, Any]) -> datetime:
    return parse_iso(heartbeat_of(data)) or datetime.min.replace(tzinfo=timezone.utc)


def _waiting() -> tuple[dict[str, Any], dict[str, Any]]:
    data = {"ok": False, "connected": False, "reason": WAITING_REMOTE, "bots": [], "error": NOTE_WAITING_REMOTE}
    return data, classify(data)


def select_status(
    local: dict[str, Any] | None,
    remote: dict[str, Any] | None,
    now: datetime | None = None,
    stale_sec: float | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Pick which cache to trust. Returns (chosen_raw_or_None, classify_result).

    Policy (general, not name-specific):
      1. any fresh connected (live) snapshot; both → newer heartbeat.
      2. fresh not_attached / error (a real window-relevant report); both → remote.
      3. fresh stopped marker; both → remote.
      4. fresh *remote* no_grokbot (the publisher host really lacks the CLI).
      5. a stale snapshot that had been a real window report (live / not_attached /
         error / connected) → stale (its bots are never used).
      6. neither file exists → missing.
      7. otherwise waiting_remote (incl. only a local no_grokbot: the board host
         missing the CLI is not "the user has no grokbot"; or a waiting marker).
    """
    now = now or datetime.now(timezone.utc)
    cands: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for origin, data in (("remote", remote), ("local", local)):  # remote first → wins ties
        if isinstance(data, dict):
            d = dict(data)
            if origin == "remote":
                d["origin"] = "remote"
            else:
                d.setdefault("origin", "local")
            cands.append((origin, d, classify(d, now=now, stale_sec=stale_sec)))
    if not cands:
        return None, classify(None, now=now, stale_sec=stale_sec)

    def pick(kinds: frozenset[str] | set[str], origins: tuple[str, ...] = ("remote", "local")):
        return [(o, d, f) for o, d, f in cands if f["statusKind"] in kinds and o in origins]

    live = pick({LIVE})
    if live:
        o, d, f = max(live, key=lambda c: _hb_key(c[1]))
        return d, f
    for kinds, origins in (({NOT_ATTACHED, ERROR}, ("remote", "local")), ({STOPPED}, ("remote", "local")),
                           ({NO_GROKBOT}, ("remote",))):
        hit = pick(kinds, origins)
        if hit:
            return hit[0][1], hit[0][2]
    stale_real = [(o, d, f) for o, d, f in cands
                  if f["statusKind"] == STALE and (_reason(d) in REAL_REASONS or bool(d.get("connected")))]
    if stale_real:
        o, d, f = max(stale_real, key=lambda c: _hb_key(c[1]))
        return d, f
    return _waiting()


def read_selected(local_path: Path | None = None, remote_path: Path | None = None,
                  now: datetime | None = None) -> tuple[dict[str, Any] | None, dict[str, Any], list[str]]:
    """Load both cache files and select. Returns (chosen, classify_result, read_errors)."""
    lp = local_path or local_status_path()
    rp = remote_path or remote_status_path()
    local, e1 = load_status_file(lp)
    remote, e2 = load_status_file(rp)
    errs = [e for e in (e1, e2) if e]
    data, fr = select_status(local, remote, now=now)
    return data, fr, errs
