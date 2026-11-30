#!/usr/bin/env python3
"""Snapshot + watch Grok Bot run state via grokbot-bridge → runtime/status.json.

Grok Bot commands: `grokbot status|bots|watch --json` (run_json / ALLOWED_SUBCOMMANDS,
which still refuse `launch`), plus ONE guarded exception, `grokbot launch` via
run_launch(), used only by maybe_relaunch_wrong_open():

  Wrong-open swap (watch loop only; never in --once, never by the installer):
    If `grokbot status` says not connected (reason=not_attached) AND the Grok Bot
    desktop app is already running (is_grok_bot_running) AND the loopback CDP port
    is not usable (cdp_port_usable), the user opened the app the ordinary way
    (Dock / icon) without the debug port. The watcher then immediately runs
    `grokbot launch` (quit + reopen with --remote-debugging-port on 127.0.0.1) in
    the same cycle, then snapshots again. The flash happens at open time.
    Only an open that THIS reporter process saw happen fires: the app must have
    been observed not running first (RelaunchGuard.seen_closed). A session that
    was already open when the reporter started (load / kickstart / respawn) is
    left alone and keeps reporting not_attached until it is quit and reopened.
    Never fires when: the app is not running (launch would START it — never do
    that), status is connected, the CDP port answers (already opened correctly,
    including minimized/restored windows), grokbot is missing, a previous attempt
    is inside its cooldown, or max attempts were used up (then a long give-up
    window). A successful connect resets the counters. Failures/timeouts are
    logged to stderr and never stop the loop. There is no "wait N seconds or
    minimize, then restart" path.
  App running: GROK_BOT_APP_PROCESS_PATTERN (pgrep -f override, any OS) wins. macOS:
    `osascript -e 'application "Grok Bot" is running'` (name = .app stem of GROKBOT_APP,
    else "Grok Bot"); if osascript fails, parse `ps -axo pid=,command=` for the MAIN
    executable …/Grok Bot.app/Contents/MacOS/Grok Bot (Helper / crashpad never count).
    pgrep is NOT used on macOS: it cannot see the main Electron process there.
    Linux: `pgrep -f` (GROKBOT_APP path if it exists, else an executable named
    grok-bot / "Grok Bot"); Windows `tasklist` "Grok Bot.exe".
  macOS swap: the open app is quit first (`tell application "Grok Bot" to quit`, wait
    until gone, GROK_BOT_QUIT_TIMEOUT_SEC 10). Only then `grokbot launch` — with the
    app still open, `open -a … --args` would just focus it and drop the debug flag.
    If the quit does not complete, launch is NOT run; the attempt counts as failed.
  Correctly open: status connected, or http://127.0.0.1:$GROKBOT_CDP_PORT(9333)/json/version answers.

Behavior (any deployment):
  - Loops forever: snapshot; if not connected → write a disconnected payload with
    a fresh heartbeat, sleep with backoff, retry. If connected → follow
    `grokbot watch --json`; when watch ends (or a periodic `status` recheck says
    disconnected), loop back to snapshot. No busy spin.
  - grokbot missing → writes connected=false, reason=no_grokbot, a clear error,
    and a heartbeat; keeps retrying. Never invents window state.
  - heartbeatAt (ISO UTC) is written on every write and on a timer (default 10s)
    even without watch events. updatedAt = last state change. Readers judge
    freshness by heartbeatAt (see grok-bot-mcp/status_freshness.py).
  - On SIGTERM/SIGINT writes reason=stopped so readers stop trusting it at once.
  - --once: one snapshot, then exit (0 if connected, 2 otherwise).
  - --which: print the resolved grokbot path and exit 0, or exit 1 if none.
  - --write-waiting: write a reason=waiting_remote marker to the local status file
    and exit 0 (serve.sh, when the board host has no local grokbot CLI).
  - --publish <board-api>: after every local write, also POST the payload to
    <board-api>/grok-status (repeatable; comma-separated values also work).
    Env alternatives: GROK_BOT_STATUS_PUBLISH (full URL(s)) or ARTIFACT_API (base URL(s));
    --publish wins. Failures are logged to stderr and retried on the next write;
    one URL failing does not skip the others; the watcher keeps running.
    One-time user setup: scripts/install-status-reporter.py --publish <board-api>.

grokbot resolution (resolve_grokbot_bin): GROK_BOT_BIN (file or on PATH) →
<repo>/tools/node_modules/.bin/grokbot (executable; not on PATH is fine) → PATH.

Same-host: supervised by serve.sh (restarted if it dies). Split-host: install the
login-session reporter once on the Grok Bot host
(python3 scripts/install-status-reporter.py --publish http://<board-host>:<api-port>).

Env: GROK_BOT_BIN, GROK_BOT_STATUS_FILE, GROK_BOT_WATCH_PID, GROK_BOT_STATUS_HOST (origin host label),
     ARTIFACT_API, GROK_BOT_STATUS_PUBLISH, ARTIFACT_STATUS_TOKEN, GROK_BOT_PUBLISH_TIMEOUT_SEC (8),
     GROK_BOT_HEARTBEAT_SEC (10), GROK_BOT_RETRY_MIN_SEC (3), GROK_BOT_RETRY_MAX_SEC (30),
     GROK_BOT_RECHECK_SEC (60), GROK_BOT_STATUS_TIMEOUT_SEC (8), GROK_BOT_BOTS_TIMEOUT_SEC (15).
Wrong-open swap: GROK_BOT_RELAUNCH_ENABLED (1; 0/false/no/off disables),
     GROK_BOT_RELAUNCH_COOLDOWN_SEC (60), GROK_BOT_RELAUNCH_MAX_ATTEMPTS (3),
     GROK_BOT_RELAUNCH_GIVE_UP_SEC (900), GROK_BOT_LAUNCH_TIMEOUT_SEC (60),
     GROK_BOT_CDP_PROBE_TIMEOUT_SEC (1.5), GROKBOT_CDP_PORT (9333), GROKBOT_APP,
     GROK_BOT_APP_PROCESS_PATTERN (pgrep -f ERE override), GROK_BOT_QUIT_TIMEOUT_SEC (10, macOS),
     GROK_BOT_APP_POLL_SEC (1; during the not-connected backoff, how often to check
     whether the app opened / the debug port came up, to wake early).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
STATUS_FILE = Path(os.environ.get("GROK_BOT_STATUS_FILE") or (ROOT / "runtime" / "status.json"))
PID_FILE = Path(os.environ.get("GROK_BOT_WATCH_PID") or (ROOT / "runtime" / "watch.pid"))


def _f(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name) or default)
    except ValueError:
        v = default
    return v if v > 0 else default


HEARTBEAT_SEC = _f("GROK_BOT_HEARTBEAT_SEC", 10)
RETRY_MIN_SEC = _f("GROK_BOT_RETRY_MIN_SEC", 3)
RETRY_MAX_SEC = _f("GROK_BOT_RETRY_MAX_SEC", 30)
RECHECK_SEC = _f("GROK_BOT_RECHECK_SEC", 60)
STATUS_TIMEOUT = _f("GROK_BOT_STATUS_TIMEOUT_SEC", 8)
BOTS_TIMEOUT = _f("GROK_BOT_BOTS_TIMEOUT_SEC", 15)
PUBLISH_TIMEOUT = _f("GROK_BOT_PUBLISH_TIMEOUT_SEC", 8)
RELAUNCH_COOLDOWN_SEC = _f("GROK_BOT_RELAUNCH_COOLDOWN_SEC", 60)
RELAUNCH_MAX_ATTEMPTS = int(_f("GROK_BOT_RELAUNCH_MAX_ATTEMPTS", 3))
RELAUNCH_GIVE_UP_SEC = _f("GROK_BOT_RELAUNCH_GIVE_UP_SEC", 900)
LAUNCH_TIMEOUT = _f("GROK_BOT_LAUNCH_TIMEOUT_SEC", 60)
CDP_PROBE_TIMEOUT = _f("GROK_BOT_CDP_PROBE_TIMEOUT_SEC", 1.5)
QUIT_TIMEOUT = _f("GROK_BOT_QUIT_TIMEOUT_SEC", 10)
# While in the not-connected backoff, look for "app opened" / "port up" this often.
APP_POLL_SEC = _f("GROK_BOT_APP_POLL_SEC", 1)

# Subcommands run_json / _follow_watch may run. `launch` is deliberately absent:
# it only goes through run_launch(), behind maybe_relaunch_wrong_open().
ALLOWED_SUBCOMMANDS = frozenset({"status", "bots", "watch"})

_write_lock = threading.Lock()
_publish_lock = threading.Lock()
# Set by main() from --publish / env. Empty → local file only.
PUBLISH_URLS: list[str] = []
PUBLISH_URL: str | None = None  # first of PUBLISH_URLS, kept for callers


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def origin_host() -> str:
    """Label for the machine this watcher runs on (GROK_BOT_STATUS_HOST, else hostname)."""
    return (os.environ.get("GROK_BOT_STATUS_HOST") or "").strip() or socket.gethostname() or "unknown-host"


def _is_exe(p: Path) -> bool:
    return p.is_file() and os.access(p, os.X_OK)


def resolve_grokbot_bin(root: Path, env_bin: str | None = None,
                        which: Callable[[str], str | None] = shutil.which) -> str | None:
    """Path to an executable grokbot, or None.

    1. env_bin (GROK_BOT_BIN) if it is an executable file, or which(env_bin) finds one;
    2. <root>/tools/node_modules/.bin/grokbot if executable (symlink OK; not on PATH is fine);
    3. which("grokbot").
    An invalid GROK_BOT_BIN falls through to 2 and 3.
    """
    if env_bin:
        p = Path(env_bin).expanduser()
        if _is_exe(p):
            return str(p)
        found = which(env_bin)
        if found and _is_exe(Path(found)):
            return found
    cand = Path(root) / "tools" / "node_modules" / ".bin" / "grokbot"
    if _is_exe(cand):
        return str(cand)
    found = which("grokbot")
    return found or None


def grokbot_bin() -> str | None:
    return resolve_grokbot_bin(ROOT, env_bin=os.environ.get("GROK_BOT_BIN") or None)


def _split_publish_parts(raw: str) -> list[str]:
    """Split comma/semicolon-separated URL lists; keep order, drop empties."""
    parts: list[str] = []
    for chunk in (raw or "").replace(";", ",").split(","):
        s = chunk.strip()
        if s:
            parts.append(s)
    return parts


def _one_publish_url(raw: str, full: bool) -> str:
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("publish URL must not be empty")
    if not raw.startswith(("http://", "https://")):
        raise ValueError(f"publish URL must start with http:// or https://: {raw!r}")
    url = raw.rstrip("/")
    if full or url.endswith("/grok-status") or url.endswith("/grok-status/ingest"):
        return url
    return url + "/grok-status"


def resolve_publish_urls(cli: str | list[str] | tuple[str, ...] | None = None,
                         env: dict | None = None) -> list[str]:
    """--publish (repeatable or comma-separated, base or full) wins, then
    GROK_BOT_STATUS_PUBLISH (full URL(s), as-is), then ARTIFACT_API (base URL(s)).
    Returns unique POST URLs in order (empty list if none configured)."""
    env = os.environ if env is None else env
    items: list[str] = []
    full = False
    if cli:
        items = list(cli) if isinstance(cli, (list, tuple)) else [cli]
        full = False
    if not any(str(i).strip() for i in items):
        items = _split_publish_parts(env.get("GROK_BOT_STATUS_PUBLISH") or "")
        full = True
    if not items:
        items = _split_publish_parts(env.get("ARTIFACT_API") or "")
        full = False
    urls: list[str] = []
    seen: set[str] = set()
    for item in items:
        for part in _split_publish_parts(str(item)):
            url = _one_publish_url(part, full)
            if url not in seen:
                seen.add(url)
                urls.append(url)
    return urls


def resolve_publish_url(cli: str | list[str] | tuple[str, ...] | None = None,
                        env: dict | None = None) -> str | None:
    """First URL from resolve_publish_urls, or None. Kept for existing callers."""
    urls = resolve_publish_urls(cli, env)
    return urls[0] if urls else None


def publish(body: bytes, url: str, token: str | None = None, timeout: float | None = None) -> bool:
    """POST one status payload to the board API. Never raises; logs to stderr."""
    headers = {"Content-Type": "application/json; charset=utf-8"}
    token = os.environ.get("ARTIFACT_STATUS_TOKEN") if token is None else token
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with _publish_lock, urllib.request.urlopen(req, timeout=timeout or PUBLISH_TIMEOUT) as r:
            r.read()
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        sys.stderr.write(f"[watch-status] publish to {url} failed: HTTP {e.code}\n")
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[watch-status] publish to {url} failed: {e}\n")
    return False


def _as_publish_urls(publish_url: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """None → configured PUBLISH_URLS; empty string → none; str/list → those URLs."""
    if publish_url is None:
        return list(PUBLISH_URLS)
    if isinstance(publish_url, str):
        return [publish_url] if publish_url else []
    return [u for u in publish_url if u]


def write_status(data: dict, path: Path | None = None,
                 publish_url: str | list[str] | tuple[str, ...] | None = None) -> None:
    """Atomic write; stamps a fresh heartbeatAt on every write. Then POSTs to each board if configured."""
    path = path or STATUS_FILE
    urls = _as_publish_urls(publish_url)
    with _write_lock:
        data["heartbeatAt"] = now()
        data.setdefault("updatedAt", data["heartbeatAt"])
        data["watcherPid"] = os.getpid()
        data.setdefault("originHost", origin_host())
        data["origin"] = "local"
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    body = text.encode("utf-8")
    for url in urls:
        publish(body, url)


def state_of(b: dict) -> str:
    if b.get("needsInput"):
        return "needs_input"
    if b.get("running"):
        return "working"
    return "idle"


def normalize(bots) -> list[dict]:
    out = []
    for b in bots or []:
        if not isinstance(b, dict):
            continue
        out.append({
            "id": str(b.get("id") or ""),
            "name": str(b.get("name") or ""),
            "state": state_of(b),
            "running": bool(b.get("running")),
            "needsInput": bool(b.get("needsInput")),
            "unread": int(b.get("unread") or 0),
            "lastActivity": b.get("lastActivity"),
            "updatedAt": now(),
        })
    return out


def parse_json(text: str):
    text = (text or "").strip()
    for i, ch in enumerate(text):
        if ch in "{[":
            return json.loads(text[i:])
    raise RuntimeError(f"no JSON in output: {text[:200]!r}")


def _check_sub(args: list[str]) -> None:
    if not args or args[0] not in ALLOWED_SUBCOMMANDS:
        raise RuntimeError(f"refusing grokbot subcommand {args[:1]!r}: only status/bots/watch, never launch")


def run_json(bin_: str, args: list[str], timeout: float = 30):
    # Only status / bots --json. Never launch.
    _check_sub(args)
    r = subprocess.run([bin_, *args, "--json"], capture_output=True, text=True, timeout=timeout)
    text = (r.stdout or "").strip()
    if not text:
        raise RuntimeError((r.stderr or "").strip() or f"exit {r.returncode}")
    return parse_json(text)


NOT_ATTACHED_MSG = "未连接到 Grok Bot 窗口（调试端口未连上）。监视进程会继续重试。"
WAITING_MSG = (
    "窗口状态未连接：看板正在等待运行 Grok Bot 的机器上报状态（POST /grok-status）。"
    "请在那台机器上运行一次 python3 scripts/install-status-reporter.py --publish http://<看板主机>:<API 端口>。"
)


def disconnected(bin_: str | None, extra: str | None = None, reason: str | None = None) -> dict:
    if not bin_:
        msg = (
            f"监视进程所在主机 {origin_host()} 上找不到 grokbot CLI（已查 GROK_BOT_BIN、PATH、"
            f"{ROOT}/tools/node_modules/.bin/grokbot）。这不代表 Grok Bot 应用没在运行："
            "如果 Grok Bot 在另一台机器上，请在那台机器上运行本监视进程并 --publish 到看板 API。"
        )
        reason = "no_grokbot"
    else:
        msg = extra or NOT_ATTACHED_MSG
        reason = reason or ("error" if extra else "not_attached")
    return {
        "ok": False,
        "connected": False,
        "reason": reason,
        "via": "grokbot-bridge",
        "source": bin_ or "",
        "updatedAt": now(),
        "error": msg,
        "bots": [],
    }


def build_snapshot(bin_: str | None, run: Callable[..., Any] = run_json) -> dict:
    """One snapshot payload (not written). `run` is injectable for tests."""
    if not bin_:
        return disconnected(None)
    try:
        st = run(bin_, ["status"], timeout=STATUS_TIMEOUT)
    except Exception as e:  # noqa: BLE001
        return disconnected(bin_, f"grokbot status 失败：{e}")
    if not isinstance(st, dict) or not st.get("connected"):
        payload = disconnected(bin_)
        if isinstance(st, dict):
            payload["port"] = st.get("port")
        return payload
    try:
        bots = run(bin_, ["bots"], timeout=BOTS_TIMEOUT)
    except Exception as e:  # noqa: BLE001
        payload = disconnected(bin_, f"已连接但 bots 失败：{e}", reason="error")
        payload["connected"] = True
        return payload
    if isinstance(bots, dict):
        bots = bots.get("bots") or []
    return {
        "ok": True,
        "connected": True,
        "reason": "live",
        "via": "grokbot-bridge",
        "source": bin_,
        "updatedAt": now(),
        "bots": normalize(bots if isinstance(bots, list) else []),
    }


def relaunch_enabled() -> bool:
    v = (os.environ.get("GROK_BOT_RELAUNCH_ENABLED") or "1").strip().lower()
    return v not in ("0", "false", "no", "off")


def cdp_port() -> int:
    try:
        p = int((os.environ.get("GROKBOT_CDP_PORT") or "").strip() or 9333)
    except ValueError:
        return 9333
    return p if 0 < p < 65536 else 9333


def _ere_escape(text: str) -> str:
    """Escape a literal for pgrep -f (POSIX ERE)."""
    return re.sub(r"([.\[\](){}*+?|^$\\])", r"\\\1", text)


# Linux: an executable named grok-bot or "Grok Bot" (start of line or after "/",
# followed by a space or end). Does not match grok-bot-mcp, /etc/grok-bot/…,
# the grokbot CLI, or this reporter.
LINUX_APP_PATTERN = r"(^|/)(grok-bot|Grok Bot)( |$)"
MAC_APP_NAME = "Grok Bot"


def mac_app_bundle(env: dict | None = None) -> tuple[str, str | None]:
    """(application name, .app path or None) for macOS. The name is the .app stem of
    GROKBOT_APP when that points at a bundle, else "Grok Bot"."""
    env = os.environ if env is None else env
    app = (env.get("GROKBOT_APP") or "").strip()
    if app:
        path = str(Path(app).expanduser()).rstrip("/")
        if path.endswith(".app") and Path(path).stem:
            return Path(path).stem, path
    return MAC_APP_NAME, None


def app_process_pattern(platform: str | None = None, env: dict | None = None) -> str:
    """pgrep -f pattern for Linux (and the explicit override on any OS). Not used for
    macOS detection: pgrep cannot see the main Grok Bot process there."""
    env = os.environ if env is None else env
    platform = platform or sys.platform
    override = (env.get("GROK_BOT_APP_PROCESS_PATTERN") or "").strip()
    if override:
        return override
    app = (env.get("GROKBOT_APP") or "").strip()
    if app and Path(app).expanduser().exists():
        path = str(Path(app).expanduser()).rstrip("/")
        if path.endswith(".app"):
            name = Path(path).stem
            return _ere_escape(f"{path}/Contents/MacOS/{name}")
        return _ere_escape(path) + "( |$)"
    return LINUX_APP_PATTERN


def _as_str(text: str) -> str:
    """AppleScript string literal."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def mac_osascript_running(name: str, run: Callable[..., Any] = subprocess.run) -> bool | None:
    """`application "<name>" is running` → True/False; None if osascript failed or
    answered something else (caller falls back to ps). Does not launch the app."""
    try:
        r = run(["osascript", "-e", f"application {_as_str(name)} is running"],
                capture_output=True, text=True, timeout=10)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[watch-status] osascript running check failed: {e}\n")
        return None
    out = (r.stdout or "").strip().lower()
    if r.returncode == 0 and out in ("true", "false"):
        return out == "true"
    sys.stderr.write(f"[watch-status] osascript running check rc={r.returncode}: "
                     f"{(r.stderr or r.stdout or '').strip()[:200]}\n")
    return None


def mac_main_in_ps(ps_text: str, name: str = MAC_APP_NAME, app_path: str | None = None,
                   exclude_pid: int | None = None) -> bool:
    """True if `ps -axo pid=,command=` output has the MAIN app executable
    (…/<name>.app/Contents/MacOS/<name>) as a process's own executable. Helpers
    (…/<name> Helper*.app/…), crashpad, and processes that merely mention the path
    in their arguments (open -a …, this reporter, grokbot) do not count."""
    exe = f"{app_path}/Contents/MacOS/{name}" if app_path else None
    suffix = f"{name}.app/Contents/MacOS/{name}"
    for raw in ps_text.splitlines():
        pid, _, cmd = raw.strip().partition(" ")
        cmd = cmd.strip()
        if not pid.isdigit() or (exclude_pid is not None and int(pid) == exclude_pid):
            continue
        if exe:
            if cmd == exe or cmd.startswith(exe + " "):
                return True
            continue
        i = cmd.find(suffix)
        if i < 0:
            continue
        pre, rest = cmd[:i], cmd[i + len(suffix):]
        if rest and not rest.startswith(" "):
            continue  # e.g. "Grok Bot Helper"
        if pre and not (pre.startswith("/") and pre.endswith("/")):
            continue
        # The main executable is the first thing on the line: no earlier bundle,
        # no earlier argument (" -x" or a second " /path").
        if ".app/" in pre or " -" in pre or " /" in pre:
            continue
        return True
    return False


def _mac_app_running(env: dict, run: Callable[..., Any]) -> bool:
    name, app_path = mac_app_bundle(env)
    osa = mac_osascript_running(name, run)
    if osa is not None:
        return osa
    r = run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        sys.stderr.write(f"[watch-status] ps failed rc={r.returncode}\n")
        return False
    return mac_main_in_ps(r.stdout or "", name, app_path, exclude_pid=os.getpid())


def is_grok_bot_running(platform: str | None = None, env: dict | None = None,
                        run: Callable[..., Any] = subprocess.run) -> bool:
    """True only if the Grok Bot desktop app (main process) exists. Never raises."""
    platform = platform or sys.platform
    env = os.environ if env is None else env
    try:
        if platform.startswith("win"):
            r = run(["tasklist", "/FI", "IMAGENAME eq Grok Bot.exe", "/NH"],
                    capture_output=True, text=True, timeout=10)
            return "grok bot.exe" in (r.stdout or "").lower()
        override = (env.get("GROK_BOT_APP_PROCESS_PATTERN") or "").strip()
        if platform == "darwin" and not override:
            return _mac_app_running(env, run)
        r = run(["pgrep", "-f", app_process_pattern(platform, env)],
                capture_output=True, text=True, timeout=10)
        me = str(os.getpid())
        return r.returncode == 0 and any(x.strip() and x.strip() != me for x in (r.stdout or "").split())
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[watch-status] app process check failed: {e}\n")
        return False


def quit_grok_bot_app(timeout: float | None = None, *, env: dict | None = None,
                      run: Callable[..., Any] = subprocess.run,
                      is_running: Callable[[], bool] | None = None,
                      clock: Callable[[], float] = time.monotonic,
                      sleep: Callable[[float], None] = time.sleep,
                      poll: float = 0.25) -> bool:
    """macOS: ask the already-open app to quit (same AppleScript quit as
    grokbot-bridge, guarded by `is running` so it can never start the app), then wait
    until it is really gone. True if gone within `timeout`. Only called from the
    swap path in maybe_relaunch_wrong_open(). Never raises."""
    env = os.environ if env is None else env
    timeout = timeout or QUIT_TIMEOUT
    name = _as_str(mac_app_bundle(env)[0])
    check = is_running or (lambda: is_grok_bot_running("darwin", env, run))
    deadline = clock() + timeout
    try:
        r = run(["osascript", "-e", f"if application {name} is running then tell application {name} to quit"],
                capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            sys.stderr.write(f"[watch-status] osascript quit rc={r.returncode}: "
                             f"{(r.stderr or '').strip()[:200]}\n")
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[watch-status] osascript quit failed: {e}\n")
    while True:
        try:
            if not check():
                return True
        except Exception:  # noqa: BLE001
            pass
        if clock() >= deadline:
            return False
        sleep(poll)


def cdp_port_usable(port: int | None = None, timeout: float | None = None) -> bool:
    """True if the loopback debug port answers /json/version (already opened correctly)."""
    url = f"http://127.0.0.1:{port or cdp_port()}/json/version"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout or CDP_PROBE_TIMEOUT) as r:
            return 200 <= r.status < 300
    except Exception:  # noqa: BLE001
        return False


def run_launch(bin_: str, timeout: float | None = None) -> bool:
    """Run `grokbot launch` (quit + reopen with the debug port). Only called from
    maybe_relaunch_wrong_open(). Own session so a reporter restart never takes the
    app down with it; stdout discarded, stderr → reporter log. Never raises."""
    try:
        r = subprocess.run([bin_, "launch"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           timeout=timeout or LAUNCH_TIMEOUT, start_new_session=True)
    except subprocess.TimeoutExpired:
        sys.stderr.write("[watch-status] grokbot launch timed out\n")
        return False
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[watch-status] grokbot launch failed: {e}\n")
        return False
    if r.returncode != 0:
        sys.stderr.write(f"[watch-status] grokbot launch exited {r.returncode}\n")
    return r.returncode == 0


class RelaunchGuard:
    """Cooldown + attempt limit + "seen closed" latch for the wrong-open swap
    (one per watch() loop).

    `seen_closed` starts False and flips to True the first time this reporter
    process observes Grok Bot not running. Until then an app that is already open
    (e.g. it was open when the reporter was started / kickstarted / respawned) is
    left alone even without the debug port, so a draft is never wiped just because
    the reporter restarted. Only an open that follows an observed close is swapped.
    reset() (on connect) keeps the latch: an app that had the port and is now
    running without it was quit and reopened.
    """

    def __init__(self) -> None:
        self.attempts = 0
        self.last_attempt: float | None = None
        self.give_up_until = 0.0
        self.seen_closed = False
        self._deferred_logged = False

    def reset(self) -> None:
        self.attempts = 0
        self.last_attempt = None
        self.give_up_until = 0.0

    def observe(self, running: bool) -> bool:
        """Record one app-running observation; returns `running`."""
        if not running:
            self.seen_closed = True
        return running

    def swap_ok(self, running: bool) -> bool:
        """App is running and was opened after we saw it closed."""
        return running and self.seen_closed

    def blocked(self, t: float) -> bool:
        if t < self.give_up_until:
            return True
        return self.last_attempt is not None and t - self.last_attempt < RELAUNCH_COOLDOWN_SEC


def maybe_relaunch_wrong_open(bin_: str | None, payload: dict, guard: RelaunchGuard, *,
                              is_running: Callable[[], bool] | None = None,
                              cdp_usable: Callable[[], bool] | None = None,
                              launch: Callable[[str], bool] | None = None,
                              quit_app: Callable[[], bool] | None = None,
                              platform: str | None = None,
                              clock: Callable[[], float] = time.monotonic) -> bool:
    """If Grok Bot is open the ordinary way (running, no debug port), swap it via
    `grokbot launch` now. On macOS the open app is quit first (quit_app, default
    quit_grok_bot_app); if it does not go away, launch is skipped and the attempt
    counts as failed. Returns True if a swap was attempted."""
    if payload.get("connected"):
        guard.reset()
        return False
    if not bin_ or not relaunch_enabled() or payload.get("reason") != "not_attached":
        return False
    t = clock()
    # Observe before the cooldown check so a close is never missed.
    running = guard.observe(bool((is_running or is_grok_bot_running)()))
    if guard.blocked(t):
        return False
    if not running:
        return False  # user has not opened Grok Bot: never start it
    if not guard.swap_ok(running):
        # Already open before this reporter ever saw it closed: leave it alone.
        if not guard._deferred_logged:
            guard._deferred_logged = True
            sys.stderr.write("[watch-status] Grok Bot was already open when the reporter started; "
                             "not swapping it (will swap after it is quit and reopened)\n")
        return False
    if (cdp_usable or cdp_port_usable)():
        return False  # debug port already up: opened correctly, leave it alone
    guard.attempts += 1
    guard.last_attempt = t
    max_attempts = max(1, RELAUNCH_MAX_ATTEMPTS)
    sys.stderr.write(f"[watch-status] Grok Bot is open without the debug port; "
                     f"relaunching via grokbot launch (attempt {guard.attempts}/{max_attempts})\n")
    if quit_app is None and (platform or sys.platform) == "darwin":
        quit_app = quit_grok_bot_app
    try:
        if quit_app is not None and not quit_app():
            # Still open: `open -a … --args` would only focus it and drop the flag.
            sys.stderr.write("[watch-status] Grok Bot did not quit in time; "
                             "not running grokbot launch\n")
            ok = False
        else:
            ok = bool((launch or run_launch)(bin_))
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[watch-status] grokbot launch failed: {e}\n")
        ok = False
    if guard.attempts >= max_attempts:
        # Stop trying for a while; a successful connect (reset) lifts this early.
        guard.give_up_until = t + RELAUNCH_GIVE_UP_SEC
        guard.attempts = 0
        sys.stderr.write(f"[watch-status] relaunch attempts used up; pausing swaps for {RELAUNCH_GIVE_UP_SEC:.0f}s\n")
    elif not ok:
        sys.stderr.write(f"[watch-status] relaunch did not succeed; may retry after {RELAUNCH_COOLDOWN_SEC:.0f}s\n")
    return True


def snapshot() -> dict:
    payload = build_snapshot(grokbot_bin())
    write_status(payload)
    return payload


def merge_event(cache: dict, ev: dict) -> None:
    typ = ev.get("type")
    name = ev.get("bot") or ev.get("name")
    at = ev.get("at") or now()
    if typ == "message":
        # Only the timestamp; never message bodies / previews.
        for b in cache.get("bots") or []:
            if b.get("name") == name:
                b["lastActivity"] = at
                b["updatedAt"] = at
        cache["updatedAt"] = at
        return
    if typ not in ("working", "idle", "needs_input"):
        return
    found = False
    for b in cache.get("bots") or []:
        if b.get("name") == name:
            b["state"] = typ
            b["running"] = typ == "working"
            b["needsInput"] = typ == "needs_input"
            b["updatedAt"] = at
            found = True
    if not found and name:
        cache.setdefault("bots", []).append({
            "id": "",
            "name": name,
            "state": typ,
            "running": typ == "working",
            "needsInput": typ == "needs_input",
            "unread": 0,
            "lastActivity": at,
            "updatedAt": at,
        })
    cache["updatedAt"] = at
    cache["ok"] = True
    cache["connected"] = True
    cache["reason"] = "live"


def _sleep_with_heartbeat(stop: threading.Event, seconds: float, cache: dict,
                          guard: RelaunchGuard | None = None, bin_: str | None = None, *,
                          poll_sec: float | None = None,
                          is_running: Callable[[], bool] | None = None,
                          cdp_usable: Callable[[], bool] | None = None,
                          clock: Callable[[], float] = time.monotonic) -> str | None:
    """Sleep up to `seconds`, rewriting the current payload every HEARTBEAT_SEC.

    With a `guard` (the not-connected backoff in watch()), also poll every
    APP_POLL_SEC and return early so the next cycle reacts at open time:
      "cdp" - the debug port went from unusable to usable (attach / follow watch);
      "app" - Grok Bot is now running without the debug port and the wrong-open
              swap is allowed (same preconditions as maybe_relaunch_wrong_open:
              guard not in cooldown / give-up, and the app was seen closed by this
              reporter first), so the next cycle swaps at once. A session that was
              already open when the reporter started never wakes us.
    Every poll records not-running observations on the guard (the latch).
    Never launches anything itself. Returns None after a full (or stopped) sleep.
    """
    cdp = cdp_usable or cdp_port_usable
    running = is_running or is_grok_bot_running
    poll = (poll_sec if poll_sec is not None else APP_POLL_SEC) if guard is not None else 0.0
    # Waking for "app" must lead to a launch next cycle, or it would just spin.
    app_wake_ok = bool(guard is not None and bin_ and relaunch_enabled()
                       and cache.get("reason") == "not_attached")
    # Baseline: only a not-usable → usable change wakes us (a port that is up but
    # still reported unattached must not turn the backoff into a 1s loop).
    cdp_was = bool(poll > 0 and cdp())
    start = time.monotonic()
    deadline = start + seconds
    next_beat = start + HEARTBEAT_SEC
    while not stop.is_set():
        t = time.monotonic()
        if t >= deadline:
            return None
        step = min(deadline, next_beat) - t
        if poll > 0:
            step = min(step, poll)
        if stop.wait(max(step, 0.0)):
            return None
        t = time.monotonic()
        if t >= next_beat or t >= deadline:
            write_status(cache)
            while next_beat <= t:
                next_beat += HEARTBEAT_SEC
        if poll <= 0 or t >= deadline:
            continue
        up = cdp()
        if up and not cdp_was:
            return "cdp"
        cdp_was = up
        r = guard.observe(bool(running()))
        if not up and app_wake_ok and guard.swap_ok(r) and not guard.blocked(clock()):
            return "app"
    return None


def _follow_watch(bin_: str, cache: dict, stop: threading.Event, procs: list) -> None:
    """Run `grokbot watch --json` until it ends, a recheck says disconnected, or stop."""
    _check_sub(["watch"])
    proc = subprocess.Popen(
        [bin_, "watch", "--json"],
        stdout=subprocess.PIPE,
        stderr=None,  # inherit → supervisor log
        text=True,
        bufsize=1,
    )
    procs.append(proc)

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(ev, dict):
                with _write_lock:
                    merge_event(cache, ev)
                write_status(cache)

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    since_check = 0.0
    try:
        while proc.poll() is None and not stop.is_set():
            if stop.wait(HEARTBEAT_SEC):
                break
            write_status(cache)
            since_check += HEARTBEAT_SEC
            if since_check >= RECHECK_SEC:
                since_check = 0.0
                try:
                    st = run_json(bin_, ["status"], timeout=STATUS_TIMEOUT)
                    still = isinstance(st, dict) and bool(st.get("connected"))
                except Exception:  # noqa: BLE001
                    still = False
                if not still:
                    break
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        t.join(timeout=2)
        if proc in procs:
            procs.remove(proc)


def watch(stop: threading.Event | None = None, max_cycles: int | None = None) -> int:
    """Resilient loop. Returns 0 when stopped. `max_cycles` is for tests."""
    stop = stop or threading.Event()
    procs: list = []
    backoff = RETRY_MIN_SEC
    guard = RelaunchGuard()
    cycles = 0
    while not stop.is_set():
        if max_cycles is not None and cycles >= max_cycles:
            break
        cycles += 1
        bin_ = None
        try:
            bin_ = grokbot_bin()
            cache = build_snapshot(bin_)
            write_status(cache)
            if stop.is_set():
                break
            if not cache.get("connected") and maybe_relaunch_wrong_open(bin_, cache, guard):
                # Same cycle, before any backoff: see whether the swap attached.
                if stop.is_set():
                    break
                cache = build_snapshot(bin_)
                write_status(cache)
            if not cache.get("connected") or not cache.get("ok"):
                woke = _sleep_with_heartbeat(stop, backoff, cache, guard, bin_)
                if woke:
                    # App just opened / port just came up: react now, retry fast.
                    sys.stderr.write(f"[watch-status] woke early from backoff ({woke})\n")
                    backoff = RETRY_MIN_SEC
                else:
                    backoff = min(backoff * 2, RETRY_MAX_SEC)
                continue
            guard.reset()
            backoff = RETRY_MIN_SEC
            assert bin_ is not None
            _follow_watch(bin_, cache, stop, procs)
            if not stop.is_set():
                stop.wait(min(RETRY_MIN_SEC, 1.0))  # avoid a hot loop if watch exits at once
        except Exception as e:  # noqa: BLE001 - keep reporting; never die on one bad cycle
            # e.g. grokbot removed between resolve and spawn, a transient disk
            # error on the status file. The supervisor would respawn us anyway;
            # staying alive keeps heartbeats flowing without its throttle delay.
            sys.stderr.write(f"[watch-status] cycle failed, retrying: {e!r}\n")
            try:
                write_status(disconnected(bin_ or "grokbot", reason="error",
                                          extra=f"监视进程这一轮出错，正在重试：{e}"))
            except Exception:  # noqa: BLE001
                pass
            if stop.wait(backoff):
                break
            backoff = min(backoff * 2, RETRY_MAX_SEC)
    for p in procs:
        if p.poll() is None:
            p.terminate()
    return 0


def _stopped_payload() -> dict:
    return {
        "ok": False,
        "connected": False,
        "reason": "stopped",
        "via": "grokbot-bridge",
        "source": "",
        "updatedAt": now(),
        "error": "状态监视进程已停止。",
        "bots": [],
    }


def _waiting_payload() -> dict:
    return {
        "ok": False,
        "connected": False,
        "reason": "waiting_remote",
        "via": "board",
        "source": "",
        "updatedAt": now(),
        "error": WAITING_MSG,
        "bots": [],
    }


def _args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Grok Bot run-state watcher (never starts a closed app; "
                                             "swaps an already-open, unattached one via grokbot launch).")
    ap.add_argument("--once", action="store_true",
                    help="one snapshot, then exit (0 connected, 2 otherwise); never launches")
    ap.add_argument("--which", action="store_true", help="print resolved grokbot path; exit 1 if none")
    ap.add_argument("--write-waiting", action="store_true", help="write a waiting_remote marker locally and exit")
    ap.add_argument("--publish", metavar="BOARD_API", action="append", default=None,
                    help="also POST each payload to BOARD_API/grok-status (repeatable; "
                         "e.g. http://board-host:8770). Comma-separated values are ok.")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    global PUBLISH_URL, PUBLISH_URLS
    args = _args(sys.argv[1:] if argv is None else argv)
    if args.which:
        b = grokbot_bin()
        if b:
            print(b)
        sys.exit(0 if b else 1)
    if args.write_waiting:
        write_status(_waiting_payload(), publish_url="")
        sys.exit(0)
    try:
        PUBLISH_URLS = resolve_publish_urls(args.publish)
        PUBLISH_URL = PUBLISH_URLS[0] if PUBLISH_URLS else None
    except ValueError as e:
        sys.exit(str(e))
    if PUBLISH_URLS:
        dest = ", ".join(PUBLISH_URLS)
        sys.stderr.write(f"[watch-status] publishing to {dest} as host {origin_host()}\n")
    if args.once:
        payload = snapshot()
        sys.exit(0 if payload.get("connected") else 2)
    stop = threading.Event()

    def on_signal(*_):
        stop.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    try:
        watch(stop)
    finally:
        try:
            write_status(_stopped_payload())
        except OSError:
            pass
        try:
            if PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_FILE.unlink()
        except OSError:
            pass
    sys.exit(0)


if __name__ == "__main__":
    main()
