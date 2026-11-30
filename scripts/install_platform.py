#!/usr/bin/env python3
"""artifact-platform local installer (called by scripts/install.sh). Stdlib only.

Your AI assistant runs this on your own computer. It reads harness/INSTALL.md
first. When it finishes, the board is open at http://127.0.0.1:<ui-port>
(default 8766) and the API at http://127.0.0.1:<api-port> (default 8770).

Steps (each one can run again safely):
  1. data dir  <prefix>/.artifact-platform/ ; store.json is copied from
     examples/empty-store.json only when it is missing. It is never overwritten.
  2. services  API (server.py) + UI (static ui/). Uses a macOS LaunchAgent, a
     Linux systemd user unit, or background processes with pid/log files in
     <prefix>/.artifact-platform/run/ (when --prefix is not $HOME, or when no
     service manager is available).
     If our API is already healthy on the port with this store, it is left
     running. If any other process holds a port, the install fails and that
     process is not touched.
  3. assistants  skill copies in <prefix>/.claude/skills/artifact-platform and
     <prefix>/.agents/skills/artifact-platform. Adds an `artifact-platform` MCP
     entry to <prefix>/.claude.json and to <prefix>/.codex/config.toml; other
     servers are kept.
  4. lamps     If Grok Bot is already installed, runs
     scripts/install-status-reporter.py. It never installs or launches Grok Bot.

--uninstall stops and removes only the services this installer created.
store.json is always left in place.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import plistlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
UI_DIR = REPO / "ui"
API_SCRIPT = REPO / "server.py"
MCP_SCRIPT = REPO / "mcp" / "server.py"
TEMPLATE_STORE = REPO / "examples" / "empty-store.json"
REPORTER_INSTALLER = REPO / "scripts" / "install-status-reporter.py"

DEFAULT_API_PORT = 8770
DEFAULT_UI_PORT = 8766
# server.py refuses 8870/8866 (side-by-side deployment); UI 8866 maps to API 8870.
RESERVED_API_PORTS = (8870, 8866)
RESERVED_UI_PORTS = (8866, 8870)
SERVER_NAME = "artifact-platform"
LAUNCHD_LABEL = {"api": "com.artifact-platform.api", "ui": "com.artifact-platform.ui"}
SYSTEMD_UNIT = {"api": "artifact-platform-api.service", "ui": "artifact-platform-ui.service"}
BASE_PATH = ["/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
HEALTH_TIMEOUT_SEC = float(os.environ.get("ARTIFACT_INSTALL_HEALTH_TIMEOUT", "25"))

EXIT_PREREQ = 3      # python / OS / repo files missing
EXIT_PORT = 4        # port busy or reserved
EXIT_PARTIAL = 5     # board is up, an optional step (MCP / skill / reporter) failed
EXIT_START = 6       # service did not come up
EXIT_WRITE = 7       # cannot create/write data dir


class InstallError(Exception):
    def __init__(self, msg: str, code: int):
        super().__init__(msg)
        self.code = code


def say(msg: str = "") -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(f"WARNING: {msg}", flush=True)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- layout

class Layout:
    def __init__(self, prefix: Path, api_port: int, ui_port: int):
        self.prefix = prefix
        self.data = prefix / ".artifact-platform"
        self.store = self.data / "store.json"
        self.run = self.data / "run"
        self.manifest = self.run / "install.json"
        self.api_port = api_port
        self.ui_port = ui_port
        # The service manager (launchd / systemd --user) reads units from the account's
        # real home, so compare with the passwd entry, not a possibly overridden $HOME.
        self.is_real_home = prefix == account_home()

    def pid_file(self, svc: str) -> Path:
        return self.run / f"{svc}.pid"

    def log_file(self, svc: str) -> Path:
        return self.run / f"{svc}.log"

    def plist(self, svc: str) -> Path:
        return self.prefix / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL[svc]}.plist"

    def unit(self, svc: str) -> Path:
        return self.prefix / ".config" / "systemd" / "user" / SYSTEMD_UNIT[svc]

    def board_url(self) -> str:
        url = f"http://127.0.0.1:{self.ui_port}/"
        if self.api_port != expected_api_for_ui(self.ui_port):
            url += f"?api=http://127.0.0.1:{self.api_port}"
        return url


def account_home() -> Path:
    try:
        import pwd
        return Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    except Exception:
        return Path.home().resolve()


def expected_api_for_ui(ui_port: int) -> int:
    """Same rule as ui/boot-live-bind.js (not changed here)."""
    return {8766: 8770, 8866: 8870}.get(ui_port, ui_port + 4)


def resolve_ports(api: int | None, ui: int | None) -> tuple[int, int]:
    if api is None and ui is None:
        return DEFAULT_API_PORT, DEFAULT_UI_PORT
    if api is None:
        return expected_api_for_ui(ui), ui  # type: ignore[arg-type]
    if ui is None:
        return api, (DEFAULT_UI_PORT if api == DEFAULT_API_PORT else api - 4)
    return api, ui


def python_exe() -> str:
    exe = sys.executable or shutil.which("python3") or "python3"
    return str(Path(exe).absolute())


def service_path() -> str:
    parts: list[str] = []
    for d in [str(Path(python_exe()).parent), *(os.environ.get("PATH") or "").split(os.pathsep), *BASE_PATH]:
        if d and d not in parts:
            parts.append(d)
    node = shutil.which("node")
    if node and str(Path(node).parent) not in parts:
        parts.append(str(Path(node).parent))
    return os.pathsep.join(parts)


def service_env(lay: Layout) -> dict[str, str]:
    return {
        "HOME": str(lay.prefix),
        "PATH": service_path(),
        "ARTIFACT_STORE": str(lay.store),
        "ARTIFACT_API_HOST": "127.0.0.1",
        "ARTIFACT_API_PORT": str(lay.api_port),
        "PYTHONUNBUFFERED": "1",
    }


def service_argv(svc: str, lay: Layout) -> tuple[list[str], Path]:
    py = python_exe()
    if svc == "api":
        return [py, str(API_SCRIPT)], REPO
    return [py, "-m", "http.server", str(lay.ui_port), "--bind", "127.0.0.1",
            "--directory", str(UI_DIR)], UI_DIR


# ---------------------------------------------------------------- probes

def http_get(url: str, timeout: float = 2.0) -> tuple[int, bytes] | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 (local only)
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception:
        return None


def port_busy(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def probe_api(port: int) -> dict[str, Any] | None:
    got = http_get(f"http://127.0.0.1:{port}/health")
    if not got or got[0] != 200:
        return None
    try:
        data = json.loads(got[1].decode("utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def api_is_ours(port: int, lay: Layout) -> tuple[bool, dict[str, Any] | None]:
    info = probe_api(port)
    if not info or info.get("service") != SERVER_NAME:
        return False, info
    try:
        same = Path(str(info.get("store"))).resolve() == lay.store.resolve()
    except Exception:
        same = False
    return same, info


def ui_is_ours(port: int) -> bool:
    got = http_get(f"http://127.0.0.1:{port}/index.html")
    if not got or got[0] != 200:
        return False
    try:
        return got[1] == (UI_DIR / "index.html").read_bytes()
    except OSError:
        return False


# ---------------------------------------------------------------- process helpers

def proc_cmdline(pid: int) -> str:
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True,
                             text=True, timeout=5)
        return out.stdout.strip()
    except Exception:
        return ""


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def read_pid(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("pid"), int) else None
    except Exception:
        return None


def pid_is_ours(svc: str, rec: dict[str, Any]) -> bool:
    """The process from our pid file is still the command we started, not a recycled pid."""
    pid = rec["pid"]
    if not pid_alive(pid):
        return False
    cmd = proc_cmdline(pid)
    if not cmd:
        return False
    if svc == "api":
        return str(API_SCRIPT) in cmd
    return "http.server" in cmd and str(UI_DIR) in cmd and str(rec.get("port", "")) in cmd


def stop_pid(svc: str, lay: Layout) -> str:
    pf = lay.pid_file(svc)
    rec = read_pid(pf)
    if rec is None:
        if pf.exists():
            pf.unlink()
        return "no pid file"
    if not pid_is_ours(svc, rec):
        pf.unlink()
        return f"pid {rec['pid']} is not running our {svc} anymore; removed stale pid file (no process was signalled)"
    pid = rec["pid"]
    try:
        os.killpg(pid, signal.SIGTERM)  # started with start_new_session → pid is the group leader
    except Exception:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(50):
        if not pid_alive(pid):
            break
        time.sleep(0.1)
    if pid_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    pf.unlink(missing_ok=True)
    return f"stopped pid {pid}"


def run_quiet(argv: list[str], timeout: float = 20) -> int:
    try:
        return subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=timeout).returncode
    except Exception:
        return 127


def systemd_user_ok() -> bool:
    if not shutil.which("systemctl"):
        return False
    return run_quiet(["systemctl", "--user", "show-environment"], timeout=5) == 0


def pick_mode(requested: str, lay: Layout) -> str:
    sysname = platform.system()
    if requested in ("launchd", "systemd") and not lay.is_real_home:
        raise InstallError(
            f"--service {requested} needs --prefix to be your real $HOME (the service manager "
            f"only reads units from there). Use --service background with a custom --prefix.", EXIT_PREREQ)
    if requested == "launchd" and sysname != "Darwin":
        raise InstallError("--service launchd only works on macOS.", EXIT_PREREQ)
    if requested == "systemd" and not systemd_user_ok():
        raise InstallError("--service systemd: `systemctl --user` is not usable here. "
                           "Use --service background.", EXIT_PREREQ)
    if requested != "auto":
        return requested
    if not lay.is_real_home:
        return "background"
    if sysname == "Darwin" and shutil.which("launchctl"):
        return "launchd"
    if sysname == "Linux" and systemd_user_ok():
        return "systemd"
    return "background"


# ---------------------------------------------------------------- service units

def render_plist(svc: str, lay: Layout) -> bytes:
    argv, cwd = service_argv(svc, lay)
    return plistlib.dumps({
        "Label": LAUNCHD_LABEL[svc],
        "ProgramArguments": argv,
        "WorkingDirectory": str(cwd),
        "EnvironmentVariables": service_env(lay),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "StandardOutPath": str(lay.log_file(svc)),
        "StandardErrorPath": str(lay.log_file(svc)),
    })


def _sd_quote(v: str) -> str:
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_unit(svc: str, lay: Layout) -> str:
    argv, cwd = service_argv(svc, lay)
    env_lines = "\n".join(f"Environment={_sd_quote(f'{k}={v}')}" for k, v in service_env(lay).items())
    what = "API" if svc == "api" else "UI (static)"
    return f"""[Unit]
Description=artifact-platform {what} (local board, installed by scripts/install.sh)
After=default.target

[Service]
Type=simple
WorkingDirectory={_sd_quote(str(cwd))}
{env_lines}
ExecStart={' '.join(_sd_quote(a) for a in argv)}
Restart=on-failure
RestartSec=3
StandardOutput=append:{lay.log_file(svc)}
StandardError=append:{lay.log_file(svc)}

[Install]
WantedBy=default.target
"""


def start_service(svc: str, mode: str, lay: Layout) -> None:
    log = lay.log_file(svc)
    log.parent.mkdir(parents=True, exist_ok=True)
    if mode == "launchd":
        p = lay.plist(svc)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(render_plist(svc, lay))
        target = f"gui/{os.getuid()}/{LAUNCHD_LABEL[svc]}"
        run_quiet(["launchctl", "bootout", target])
        if run_quiet(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(p)]) != 0:
            run_quiet(["launchctl", "load", "-w", str(p)])
        run_quiet(["launchctl", "enable", target])
        run_quiet(["launchctl", "kickstart", "-k", target])
        return
    if mode == "systemd":
        u = lay.unit(svc)
        u.parent.mkdir(parents=True, exist_ok=True)
        u.write_text(render_unit(svc, lay), encoding="utf-8")
        run_quiet(["systemctl", "--user", "daemon-reload"])
        run_quiet(["systemctl", "--user", "enable", SYSTEMD_UNIT[svc]])
        run_quiet(["systemctl", "--user", "restart", SYSTEMD_UNIT[svc]])
        return
    # background
    stop_pid(svc, lay)  # an older process of ours (e.g. other port) is replaced
    argv, cwd = service_argv(svc, lay)
    env = dict(os.environ)
    env.update(service_env(lay))
    with open(log, "ab") as fh:
        fh.write(f"\n--- {now()} start {' '.join(argv)}\n".encode())
        proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                stdout=fh, stderr=fh, start_new_session=True)
    lay.pid_file(svc).write_text(json.dumps({"pid": proc.pid, "port": lay.api_port if svc == "api" else lay.ui_port,
                                             "argv": argv, "started": now()}) + "\n", encoding="utf-8")


def log_tail(path: Path, n: int = 15) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "(no log)"
    return "\n".join("    " + ln for ln in lines[-n:]) or "(empty log)"


def wait_up(svc: str, lay: Layout) -> bool:
    deadline = time.time() + HEALTH_TIMEOUT_SEC
    while time.time() < deadline:
        if svc == "api":
            if api_is_ours(lay.api_port, lay)[0]:
                return True
        elif ui_is_ours(lay.ui_port):
            return True
        time.sleep(0.3)
    return False


# ---------------------------------------------------------------- steps

def check_repo() -> None:
    missing = [str(p.relative_to(REPO)) for p in (API_SCRIPT, MCP_SCRIPT, TEMPLATE_STORE, UI_DIR / "index.html")
               if not p.exists()]
    if missing:
        raise InstallError(f"this checkout is incomplete, missing: {', '.join(missing)}. "
                           f"Re-clone the repository and run scripts/install.sh from it.", EXIT_PREREQ)


def step_store(lay: Layout) -> None:
    try:
        lay.data.mkdir(parents=True, exist_ok=True)
        lay.run.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise InstallError(f"cannot create data dir {lay.data}: {e}. Fix permissions or pass "
                           f"--prefix DIR to a writable directory.", EXIT_WRITE)
    if lay.store.exists():
        say(f"store: kept existing {lay.store} (never overwritten)")
        try:
            json.loads(lay.store.read_text(encoding="utf-8"))
        except Exception as e:
            warn(f"existing store {lay.store} is not valid JSON ({e}); left untouched. "
                 f"The board may show errors until it is fixed or moved aside by the user.")
        return
    try:
        # exclusive create: never clobbers a store that appeared in the meantime
        with open(lay.store, "x", encoding="utf-8") as fh:
            fh.write(TEMPLATE_STORE.read_text(encoding="utf-8"))
    except FileExistsError:
        say(f"store: kept existing {lay.store} (never overwritten)")
        return
    except OSError as e:
        raise InstallError(f"cannot write {lay.store}: {e}", EXIT_WRITE)
    say(f"store: created {lay.store} from examples/empty-store.json")


def preflight_ports(lay: Layout) -> dict[str, str]:
    """Return {svc: 'running'|'free'}; raise if a port is reserved or held by something else."""
    errors: list[str] = []
    state: dict[str, str] = {}
    for p, label in ((lay.api_port, "API"), (lay.ui_port, "UI")):
        if not (1 <= p <= 65535):
            errors.append(f"{label} port {p} is out of range.")
    if lay.api_port == lay.ui_port:
        errors.append("API and UI ports must differ.")
    if lay.api_port in RESERVED_API_PORTS:
        errors.append(f"API port {lay.api_port} is reserved (server.py refuses 8866/8870). Pick another --api-port.")
    if lay.ui_port in RESERVED_UI_PORTS:
        errors.append(f"UI port {lay.ui_port} is reserved (it maps to API 8870). Pick another --ui-port.")
    if errors:
        raise InstallError(" ".join(errors), EXIT_PORT)

    ours, info = api_is_ours(lay.api_port, lay)
    if ours:
        state["api"] = "running"
    elif port_busy(lay.api_port):
        if info and info.get("service") == SERVER_NAME:
            errors.append(f"port {lay.api_port} already runs an artifact-platform API for a DIFFERENT store "
                          f"({info.get('store')}), not {lay.store}. It was left alone. Re-run with "
                          f"--api-port/--ui-port set to free ports, e.g. --ui-port 18766 --api-port 18770.")
        else:
            errors.append(f"port {lay.api_port} (API) is in use by another process. It was left alone "
                          f"(this installer never kills other processes). Free it yourself or re-run with "
                          f"--api-port N --ui-port N-4.")
    else:
        state["api"] = "free"

    if ui_is_ours(lay.ui_port):
        state["ui"] = "running"
    elif port_busy(lay.ui_port):
        errors.append(f"port {lay.ui_port} (UI) is in use by another process. It was left alone. "
                      f"Free it or re-run with --ui-port N --api-port N+4.")
    else:
        state["ui"] = "free"
    if errors:
        raise InstallError(" ".join(errors), EXIT_PORT)
    return state


def step_services(lay: Layout, mode: str) -> None:
    state = preflight_ports(lay)
    for svc in ("api", "ui"):
        port = lay.api_port if svc == "api" else lay.ui_port
        if state[svc] == "running":
            say(f"{svc}: already running on 127.0.0.1:{port} for this install, left as is")
            continue
        try:
            start_service(svc, mode, lay)
        except OSError as e:
            raise InstallError(f"cannot write service files for {svc}: {e}", EXIT_WRITE)
        if not wait_up(svc, lay):
            raise InstallError(
                f"{svc} did not come up on 127.0.0.1:{port} within {HEALTH_TIMEOUT_SEC:.0f}s "
                f"(mode={mode}). Log {lay.log_file(svc)}:\n{log_tail(lay.log_file(svc))}", EXIT_START)
        say(f"{svc}: started on 127.0.0.1:{port} (mode={mode})")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".artifact-platform.tmp")
    tmp.write_text(text, encoding="utf-8")
    if path.exists():
        try:
            os.chmod(tmp, path.stat().st_mode & 0o7777)
        except OSError:
            pass
    os.replace(tmp, path)


def mcp_entry(lay: Layout) -> dict[str, Any]:
    return {"type": "stdio", "command": python_exe(), "args": [str(MCP_SCRIPT)],
            "env": {"ARTIFACT_STORE": str(lay.store)}}


def step_claude_mcp(lay: Layout) -> str:
    path = lay.prefix / ".claude.json"
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8") or "{}")
        except Exception as e:
            raise InstallError(f"{path} is not valid JSON ({e}); not modified. Fix it, or add the "
                               f"`artifact-platform` entry from mcp.json.example by hand.", EXIT_PARTIAL)
        if not isinstance(data, dict):
            raise InstallError(f"{path} is not a JSON object; not modified.", EXIT_PARTIAL)
    servers = data.get("mcpServers")
    if servers is None:
        servers = data["mcpServers"] = {}
    if not isinstance(servers, dict):
        raise InstallError(f"{path}: mcpServers is not an object; not modified.", EXIT_PARTIAL)
    entry = mcp_entry(lay)
    if servers.get(SERVER_NAME) == entry:
        return f"Claude Code MCP: {path} already has `{SERVER_NAME}` (unchanged)"
    servers[SERVER_NAME] = entry
    try:
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak-artifact-platform"))
        _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except OSError as e:
        raise InstallError(f"cannot write {path}: {e}", EXIT_PARTIAL)
    return f"Claude Code MCP: merged `{SERVER_NAME}` into {path} (other servers kept)"


def _toml_str(v: str) -> str:
    return json.dumps(v, ensure_ascii=False)


def codex_block(lay: Layout) -> str:
    e = mcp_entry(lay)
    return (f"[mcp_servers.{SERVER_NAME}]\n"
            f"# added by artifact-platform scripts/install.sh\n"
            f"command = {_toml_str(e['command'])}\n"
            f"args = [{_toml_str(e['args'][0])}]\n"
            f"env = {{ ARTIFACT_STORE = {_toml_str(e['env']['ARTIFACT_STORE'])} }}\n")


_HDR = re.compile(r"^\s*\[\s*mcp_servers\s*\.\s*(?:\"artifact-platform\"|'artifact-platform'|artifact-platform)\s*\]\s*(?:#.*)?$")
_OWN_SUB = re.compile(r"^\s*\[\s*mcp_servers\s*\.\s*(?:\"artifact-platform\"|'artifact-platform'|artifact-platform)\s*\.")
_ANY_HDR = re.compile(r"^\s*\[")


def merge_codex_toml(text: str, block: str) -> str:
    lines = text.splitlines(keepends=True)
    start = next((i for i, ln in enumerate(lines) if _HDR.match(ln)), None)
    if start is None:
        if not text.strip():
            return block
        return text + ("\n" if text.endswith("\n") else "\n\n") + block
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if _ANY_HDR.match(lines[j]) and not _OWN_SUB.match(lines[j]):
            end = j
            break
    tail = lines[end:]
    return "".join(lines[:start]) + block + ("\n" if tail else "") + "".join(tail)


def step_codex_mcp(lay: Layout) -> str:
    block = codex_block(lay)
    snippet = lay.data / "codex-mcp.toml"
    try:
        snippet.write_text(block, encoding="utf-8")
    except OSError:
        pass
    path = lay.prefix / ".codex" / "config.toml"
    have_codex = (lay.prefix / ".codex").is_dir() or bool(shutil.which("codex"))
    if not path.exists():
        if not have_codex:
            return f"Codex MCP: Codex not detected; snippet at {snippet} (append it to ~/.codex/config.toml if you install Codex)"
        try:
            _atomic_write(path, block)
        except OSError as e:
            raise InstallError(f"cannot write {path}: {e}. Snippet: {snippet}", EXIT_PARTIAL)
        return f"Codex MCP: created {path} with only `{SERVER_NAME}`"
    try:
        import tomllib  # Python 3.11+
    except ImportError:
        return (f"Codex MCP: {path} exists and this Python has no tomllib to check a merge safely; "
                f"not modified. Append {snippet} to it by hand (or replace the old [mcp_servers.{SERVER_NAME}] table).")
    text = path.read_text(encoding="utf-8")
    try:
        old = tomllib.loads(text)
    except Exception as e:
        raise InstallError(f"{path} is not valid TOML ({e}); not modified. Snippet to add later: {snippet}", EXIT_PARTIAL)
    new_text = merge_codex_toml(text, block)
    want = {"command": python_exe(), "args": [str(MCP_SCRIPT)], "env": {"ARTIFACT_STORE": str(lay.store)}}
    try:
        new = tomllib.loads(new_text)
        ok = new.get("mcp_servers", {}).get(SERVER_NAME) == want
        strip = lambda d: {k: v for k, v in d.items() if k != "mcp_servers"}  # noqa: E731
        others = lambda d: {k: v for k, v in d.get("mcp_servers", {}).items() if k != SERVER_NAME}  # noqa: E731
        ok = ok and strip(old) == strip(new) and others(old) == others(new)
    except Exception:
        ok = False
    if not ok:
        raise InstallError(f"could not merge `{SERVER_NAME}` into {path} safely (unusual layout); not modified. "
                           f"Add the table from {snippet} by hand.", EXIT_PARTIAL)
    if new_text == text:
        return f"Codex MCP: {path} already has `{SERVER_NAME}` (unchanged)"
    try:
        shutil.copy2(path, path.with_name(path.name + ".bak-artifact-platform"))
        _atomic_write(path, new_text)
    except OSError as e:
        raise InstallError(f"cannot write {path}: {e}. Snippet: {snippet}", EXIT_PARTIAL)
    return f"Codex MCP: merged `{SERVER_NAME}` into {path} (other servers kept)"


def step_skills(lay: Layout) -> list[str]:
    out = []
    docs = [REPO / "SKILL.md", REPO / "MCP_INSTALL.md"]
    harness = sorted((REPO / "harness").glob("*.md"))
    info = {
        "repo": str(REPO), "store": str(lay.store), "api": f"http://127.0.0.1:{lay.api_port}",
        "board": lay.board_url(), "mcp_server": str(MCP_SCRIPT), "installed": now(),
    }
    for dest in (lay.prefix / ".claude" / "skills" / SERVER_NAME, lay.prefix / ".agents" / "skills" / SERVER_NAME):
        try:
            (dest / "harness").mkdir(parents=True, exist_ok=True)
            for f in docs:
                if f.exists():
                    shutil.copy2(f, dest / f.name)
            for f in harness:
                shutil.copy2(f, dest / "harness" / f.name)
            (dest / "install-info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError as e:
            raise InstallError(f"cannot write skill dir {dest}: {e}", EXIT_PARTIAL)
        out.append(str(dest))
    return out


def find_grokbot(lay: Layout) -> str | None:
    found = shutil.which("grokbot")
    if found:
        return found
    if platform.system() == "Darwin":
        cands = [Path("/Applications/Grok Bot.app"), lay.prefix / "Applications" / "Grok Bot.app"]
        home = os.environ.get("HOME")
        if home:
            cands.append(Path(home) / "Applications" / "Grok Bot.app")
        for c in cands:
            if c.exists():
                return str(c)
    return None


def step_reporter(lay: Layout, no_start: bool) -> tuple[bool, str]:
    gb = find_grokbot(lay)
    if not gb:
        return False, ("lamps: Grok Bot not found (no `grokbot` on PATH, no Grok Bot.app). Skipped the status "
                       "reporter. Lamps only work if Grok Bot is already installed; this installer does not "
                       "install or open it. Re-run after Grok Bot is installed to add lamps.")
    argv = [python_exe(), str(REPORTER_INSTALLER), "--publish", f"http://127.0.0.1:{lay.api_port}",
            "--home", str(lay.prefix)]
    if no_start or not lay.is_real_home:
        argv.append("--no-start")
    r = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0:
        raise InstallError(f"status reporter install failed (rc={r.returncode}):\n{out}", EXIT_PARTIAL)
    return True, f"lamps: Grok Bot found ({gb}); status reporter installed via scripts/install-status-reporter.py " \
                 f"(it never launches Grok Bot)\n" + "\n".join("    " + ln for ln in out.splitlines())


# ---------------------------------------------------------------- commands

def load_manifest(lay: Layout) -> dict[str, Any]:
    try:
        return json.loads(lay.manifest.read_text(encoding="utf-8"))
    except Exception:
        return {}


def cmd_install(args: argparse.Namespace, lay: Layout) -> int:
    say("== artifact-platform install ==")
    say(f"repo:   {REPO}")
    say(f"prefix: {lay.prefix}")
    say(f"data:   {lay.data}")
    say(f"ports:  UI {lay.ui_port}  API {lay.api_port}")
    check_repo()
    step_store(lay)

    mode = "none"
    if args.no_start:
        say("services: skipped (--no-start)")
    else:
        mode = pick_mode(args.service, lay)
        step_services(lay, mode)

    problems: list[str] = []
    notes: list[str] = []
    if not args.no_skill:
        try:
            for d in step_skills(lay):
                notes.append(f"skill: {d}")
        except InstallError as e:
            problems.append(str(e))
    if not args.no_mcp:
        for fn in (step_claude_mcp, step_codex_mcp):
            try:
                notes.append(fn(lay))
            except InstallError as e:
                problems.append(str(e))
    reporter = False
    if args.no_reporter:
        notes.append("lamps: skipped (--no-reporter)")
    else:
        try:
            reporter, msg = step_reporter(lay, args.no_start)
            notes.append(msg)
        except Exception as e:
            problems.append(str(e))

    prev = load_manifest(lay)
    manifest = {
        "repo": str(REPO), "prefix": str(lay.prefix), "store": str(lay.store),
        "api_port": lay.api_port, "ui_port": lay.ui_port,
        "mode": mode if mode != "none" else prev.get("mode", "none"),
        "python": python_exe(), "reporter": reporter or bool(prev.get("reporter")),
        "updated": now(),
    }
    try:
        lay.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    except OSError as e:
        problems.append(f"cannot write {lay.manifest}: {e}")

    for n in notes:
        say(n)
    say("")
    say("== result ==")
    if not args.no_start:
        say(f"board:  {lay.board_url()}")
        say(f"health: curl -s http://127.0.0.1:{lay.api_port}/health")
        say(f"logs:   {lay.run}/api.log  {lay.run}/ui.log")
    else:
        say("services not started; re-run without --no-start to open the board")
    say(f"store:  {lay.store}")
    if not args.no_mcp or not args.no_skill:
        say("next:   restart Claude Code / Codex so they load the artifact-platform skill + MCP")
    if problems:
        say("")
        for p in problems:
            print(f"ERROR: {p}", file=sys.stderr, flush=True)
        say("The board itself is installed; fix the errors above and re-run (re-running is safe).")
        return EXIT_PARTIAL
    say("Done.")
    return 0


def cmd_uninstall(args: argparse.Namespace, lay: Layout) -> int:
    say("== artifact-platform uninstall (services only) ==")
    man = load_manifest(lay)
    for svc in ("api", "ui"):
        p = lay.plist(svc)
        if p.exists():
            if platform.system() == "Darwin" and lay.is_real_home:
                run_quiet(["launchctl", "bootout", f"gui/{os.getuid()}/{LAUNCHD_LABEL[svc]}"])
                run_quiet(["launchctl", "unload", "-w", str(p)])
            p.unlink()
            say(f"{svc}: removed LaunchAgent {p}")
        u = lay.unit(svc)
        if u.exists():
            if platform.system() == "Linux" and lay.is_real_home and shutil.which("systemctl"):
                run_quiet(["systemctl", "--user", "disable", "--now", SYSTEMD_UNIT[svc]])
            u.unlink()
            if lay.is_real_home and shutil.which("systemctl"):
                run_quiet(["systemctl", "--user", "daemon-reload"])
            say(f"{svc}: removed systemd unit {u}")
        say(f"{svc}: {stop_pid(svc, lay)}")
    if man.get("reporter") and not args.no_reporter:
        argv = [python_exe(), str(REPORTER_INSTALLER), "--uninstall", "--home", str(lay.prefix)]
        if not lay.is_real_home:
            argv.append("--no-start")
        r = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        say("lamps: " + (r.stdout + r.stderr).strip().replace("\n", "\n    "))
    if lay.manifest.exists():
        lay.manifest.unlink()
    say(f"left in place: {lay.store} (store is never removed)")
    say(f"left in place: skill dirs and the `{SERVER_NAME}` MCP entries in {lay.prefix}/.claude.json and "
        f"{lay.prefix}/.codex/config.toml (remove by hand if wanted)")
    return 0


def cmd_status(lay: Layout) -> int:
    man = load_manifest(lay)
    say(json.dumps(man or {"installed": False}, indent=2))
    api = probe_api(lay.api_port)
    say(f"api {lay.api_port}: {'up ' + json.dumps(api) if api else 'down'}")
    say(f"ui  {lay.ui_port}: {'up' if ui_is_ours(lay.ui_port) else 'down'}")
    say(f"store: {lay.store} {'(exists)' if lay.store.exists() else '(missing)'}")
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="bash scripts/install.sh",
        description="Install the artifact-platform board on this computer (store + API + UI + assistant "
                    "skill/MCP + status reporter if Grok Bot is already installed). Safe to re-run. "
                    "Assistant guide: harness/INSTALL.md.",
    )
    ap.add_argument("--prefix", metavar="DIR", help="home-like root (default: $HOME); data goes to DIR/.artifact-platform")
    ap.add_argument("--api-port", type=int, help=f"API port (default {DEFAULT_API_PORT}; or UI port + 4)")
    ap.add_argument("--ui-port", type=int, help=f"UI port (default {DEFAULT_UI_PORT}; or API port - 4)")
    ap.add_argument("--service", choices=("auto", "launchd", "systemd", "background"), default="auto",
                    help="how to keep API/UI running (auto: LaunchAgent on macOS, systemd user unit on Linux, "
                         "else background processes; always background when --prefix is not $HOME)")
    ap.add_argument("--no-start", action="store_true", help="do not start API/UI")
    ap.add_argument("--no-mcp", action="store_true", help="do not touch Claude Code / Codex MCP config")
    ap.add_argument("--no-skill", action="store_true", help="do not copy the skill into ~/.claude and ~/.agents")
    ap.add_argument("--no-reporter", action="store_true", help="do not install the Grok Bot status reporter")
    ap.add_argument("--uninstall", action="store_true", help="stop/remove only services this installer created (store kept)")
    ap.add_argument("--status", action="store_true", help="show install manifest and whether API/UI answer")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if sys.version_info < (3, 10):
        print("ERROR: Python 3.10+ required.", file=sys.stderr)
        return EXIT_PREREQ
    if platform.system() not in ("Darwin", "Linux"):
        print("ERROR: macOS or Linux only (no Windows package).", file=sys.stderr)
        return EXIT_PREREQ
    prefix = Path(args.prefix or os.environ.get("HOME") or str(Path.home())).expanduser().resolve()
    lay_ports = resolve_ports(args.api_port, args.ui_port)
    if (args.uninstall or args.status) and args.api_port is None and args.ui_port is None:
        man = load_manifest(Layout(prefix, *lay_ports))
        if man.get("api_port") and man.get("ui_port"):
            lay_ports = (int(man["api_port"]), int(man["ui_port"]))
    lay = Layout(prefix, *lay_ports)
    try:
        if args.uninstall:
            return cmd_uninstall(args, lay)
        if args.status:
            return cmd_status(lay)
        return cmd_install(args, lay)
    except InstallError as e:
        print(f"ERROR: {e}", file=sys.stderr, flush=True)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
