#!/usr/bin/env python3
"""Dispatch a panel utterance to a local harness CLI (Claude / Codex / …).

No @ → the FIRST harness that is actually dispatchable on this host, walking the
inventory order of harness_scan.HARNESS_REGISTRY (see DISPATCH_ORDER). An @name
overrides the default when that harness is dispatchable; an @ of a known but
non-dispatchable harness is a clear error. There is never a silent fallback to
another harness, and if nothing is dispatchable the send fails honestly.

"Dispatchable" = a local CLI binary was found AND build_argv() has a wired
argv (platform MCP + skill attached) for it. Today that is Claude, Codex and
OpenCode (each only when its CLI is found); Cursor is api_only; the platform-connector Grok
Bot path (grok_connector.py / start_grok_job) is kept in place but PAUSED, so
Grok Bot is never the default and @Grok Bot errors clearly.

The HTTP handler must return immediately; the CLI is spawned with Popen and
reaped in a background thread. MCP is passed for this run only via Codex `-c`
overrides, a Claude `--mcp-config` file next to the job, or an OpenCode
job-local `opencode.json` selected via OPENCODE_CONFIG. We never write
~/.codex/config.toml or use --profile (that would touch CODEX_HOME), and never
write ~/.config/opencode, ~/.opencode or a project opencode.json.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import grok_connector as GC
import harness_scan as HS
import store as S

PLATFORM_DIR = Path(__file__).resolve().parent
MCP_SERVER = PLATFORM_DIR / "mcp" / "server.py"
SKILL_PATH = PLATFORM_DIR / "SKILL.md"

# Known Mac locations (verified at runtime; may be absent on this host).
CODEX_KNOWN_PATHS = (
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
    "/Applications/CodexCLI.app/Contents/MacOS/codex",
    "/Applications/Codex.app/Contents/MacOS/codex",
)

# Do NOT search Claude-3p/claude-code-vm — that tree holds an ELF Linux VM binary.
CLAUDE_APP_SUPPORT_REL = Path("Library/Application Support/Claude/claude-code")

# Locked product rule (2026-11-23): no @ → the first harness that is actually
# dispatchable on this host. The order is the stable inventory order of
# harness_scan.HARNESS_REGISTRY (claude, codex, cursor, opencode, grok-bot-box);
# never randomized. Non-dispatchable entries are skipped for the default.
DISPATCH_ORDER = tuple(e["id"] for e in HS.HARNESS_REGISTRY)
GROK_IDS = frozenset({"grok-bot-box", "grok-bot", "grok"})
# Harnesses with a wired local-CLI argv in build_argv(). Only these can ever be
# dispatchable; everything else is a known name that errors clearly if @'d.
WIRED_CLI_IDS = frozenset({"claude", "codex", "opencode"})
API_ONLY_IDS = frozenset({"cursor"})
# Known names with no wired argv yet (empty today; kept for future harnesses).
UNWIRED_IDS: frozenset[str] = frozenset()
# Platform-connector Grok Bot (create_bot / start_session) is paused: not a
# default, not dispatchable from the panel. start_grok_job stays for later.
GROK_CONNECTOR_PAUSED = True

HARNESS_NAMES = {
    "codex": "Codex",
    "claude": "Claude",
    "opencode": "OpenCode",
    "cursor": "Cursor",
    "grok-bot-box": "Grok Bot",
    "grok-bot": "Grok Bot",
    "grok": "Grok Bot",
}

ALIASES = {
    "codex": "codex",
    "claude": "claude",
    "claude-code": "claude",
    "claudecode": "claude",
    "anthropic": "claude",
    "opencode": "opencode",
    "cursor": "cursor",
    "grok": "grok-bot-box",
    "grok-bot": "grok-bot-box",
    "grok-bot-box": "grok-bot-box",
    "grokbot": "grok-bot-box",
}

JOB_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")

# Codex `-c` is a TOML key=value override, not a config file path.
# Dotted env form is the documented working override (openai/codex#7367).
# --approve-for-me 是非交互批准路径，自身已使用 workspace-write 沙箱；
# 不能再加 -s/--sandbox（与 --approve-for-me 互斥）。我们也不传
# --dangerously-bypass-approvals-and-sandbox。
# default_tools_approval_mode=approve stops headless exec from denying MCP
# tool calls that lack readOnly hints.
#
# Claude: --permission-mode auto lets a classifier review tools so -p does
# not hang on a TTY prompt. MCP tools are also pre-allowed. We do NOT pass
# --dangerously-skip-permissions / bypassPermissions.


class DispatchError(ValueError):
    """User-facing resolve/dispatch failure (HTTP 400)."""


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _toml_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _is_exec(path: Path) -> bool:
    try:
        return path.is_file() and os.access(path, os.X_OK)
    except OSError:
        return False


def _which(name: str) -> Path | None:
    found = shutil.which(name)
    if found:
        p = Path(found)
        if _is_exec(p):
            return p.resolve()
    return None


def _which_login_shell(name: str, timeout: float = 3.0) -> Path | None:
    """Resolve a command via a login shell PATH (GUI apps often lack CLI dirs)."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        return None
    shells: list[str] = []
    env_shell = os.environ.get("SHELL")
    for s in (env_shell, "/bin/zsh", "/bin/bash"):
        if s and s not in shells and Path(s).is_file():
            shells.append(s)
    for shell in shells:
        try:
            proc = subprocess.run(
                [shell, "-lc", "command -v " + name],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        line = (proc.stdout or "").strip().splitlines()
        if not line:
            continue
        candidate = Path(line[-1].strip())
        if _is_exec(candidate):
            return candidate.resolve()
    return None


def find_on_path(name: str, *, use_login_shell: bool = True) -> Path | None:
    found = _which(name)
    if found:
        return found
    if use_login_shell:
        return _which_login_shell(name)
    return None


def _claude_search_roots(home: Path | None = None) -> list[Path]:
    roots: list[Path] = []
    homes: list[Path] = []
    if home is not None:
        homes.append(Path(home))
    homes.append(Path.home())
    seen: set[Path] = set()
    for h in homes:
        try:
            h = h.expanduser()
        except OSError:
            continue
        root = h / CLAUDE_APP_SUPPORT_REL
        key = str(root)
        if key in seen:
            continue
        seen.add(key)
        roots.append(root)
    return roots


def _version_key(path: Path) -> tuple[Any, ...]:
    """Sort Claude binaries by version folder, then mtime."""
    parts = path.parts
    ver = ""
    try:
        idx = parts.index("claude-code")
        if idx + 1 < len(parts):
            ver = parts[idx + 1]
    except ValueError:
        ver = ""
    nums = tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[^0-9]+", ver) if x)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return (nums, mtime)


def find_claude_app_binaries(home: Path | None = None) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    patterns = (
        "*/*/claude.app/Contents/MacOS/claude",
        "*/claude.app/Contents/MacOS/claude",
        "*/*/*/claude.app/Contents/MacOS/claude",
    )
    for root in _claude_search_roots(home):
        if not root.is_dir():
            continue
        for pat in patterns:
            for p in root.glob(pat):
                text = str(p)
                if "Claude-3p" in text or "claude-code-vm" in text:
                    continue
                if not _is_exec(p):
                    continue
                key = str(p.resolve()) if p.exists() else str(p)
                if key in seen:
                    continue
                seen.add(key)
                found.append(p.resolve())
    found.sort(key=_version_key, reverse=True)
    return found


def find_codex_binary(*, use_login_shell: bool = True, extra_paths: list[str] | None = None) -> Path | None:
    found = find_on_path("codex", use_login_shell=use_login_shell)
    if found:
        return found
    for raw in list(extra_paths or []) + list(CODEX_KNOWN_PATHS):
        p = Path(raw).expanduser()
        if _is_exec(p):
            return p.resolve()
    return None


def find_claude_binary(
    *,
    use_login_shell: bool = True,
    home: Path | None = None,
    extra_paths: list[str] | None = None,
) -> Path | None:
    found = find_on_path("claude", use_login_shell=use_login_shell)
    if found:
        text = str(found)
        if "Claude-3p" not in text and "claude-code-vm" not in text:
            return found
    app = find_claude_app_binaries(home=home)
    if app:
        return app[0]
    for raw in extra_paths or []:
        p = Path(raw).expanduser()
        if _is_exec(p):
            return p.resolve()
    return None


def find_opencode_binary(*, use_login_shell: bool = True) -> Path | None:
    return find_on_path("opencode", use_login_shell=use_login_shell)


def find_binaries(
    *,
    use_login_shell: bool = True,
    home: Path | None = None,
    extra: dict[str, list[str]] | None = None,
) -> dict[str, Path | None]:
    extra = extra or {}
    return {
        "codex": find_codex_binary(
            use_login_shell=use_login_shell, extra_paths=extra.get("codex")
        ),
        "claude": find_claude_binary(
            use_login_shell=use_login_shell, home=home, extra_paths=extra.get("claude")
        ),
        "opencode": find_opencode_binary(use_login_shell=use_login_shell),
    }


def normalize_harness_id(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.startswith("@"):
        text = text[1:]
    key = text.strip().lower()
    if not key:
        return None
    if key in ALIASES:
        return ALIASES[key]
    # Inventory display names: "Claude", "Grok Bot"
    compact = re.sub(r"[\s_]+", "-", key)
    if compact in ALIASES:
        return ALIASES[compact]
    for hid, name in HARNESS_NAMES.items():
        if name.lower() == key:
            return GC.HARNESS_ID if hid in GROK_IDS else hid
    return key


def harness_name(hid: str) -> str:
    return HARNESS_NAMES.get(hid, hid)


def python_bin() -> str:
    exe = sys.executable
    if exe:
        return exe
    return shutil.which("python3") or "python3"


def jobs_root(store_path: Path | None = None) -> Path:
    store = Path(store_path) if store_path else S.resolve_store_path()
    return store.expanduser().resolve().parent / "harness-jobs"


def job_json_path(job_id: str, store_path: Path | None = None) -> Path:
    return jobs_root(store_path) / f"{job_id}.json"


def job_log_path(job_id: str, store_path: Path | None = None) -> Path:
    return jobs_root(store_path) / f"{job_id}.log"


def job_work_dir(job_id: str, store_path: Path | None = None) -> Path:
    return jobs_root(store_path) / job_id


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    tmp.replace(path)


def load_job(job_id: str, store_path: Path | None = None) -> dict[str, Any] | None:
    if not JOB_ID_RE.fullmatch(job_id or ""):
        return None
    path = job_json_path(job_id, store_path)
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def save_job(job: dict[str, Any], store_path: Path | None = None) -> Path:
    job_id = str(job.get("jobId") or "")
    path = job_json_path(job_id, store_path)
    _atomic_write_json(path, job)
    return path


def pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
    except Exception:  # noqa: BLE001
        return False


def public_job(job: dict[str, Any] | None) -> dict[str, Any]:
    if not job:
        return {"ok": False, "error": "job not found"}
    status = job.get("status") or "queued"
    payload = {
        "ok": status in ("queued", "running", "done"),
        "jobId": job.get("jobId"),
        "status": status,
        "harness": job.get("harness") or {},
        "utterance": job.get("utterance") or "",
        "startedAt": job.get("startedAt"),
        "endedAt": job.get("endedAt"),
        "message": job.get("message") or "",
        "error": job.get("error"),
    }
    for k in ("code", "connector", "sessionId", "newSession", "via"):
        if job.get(k) is not None:
            payload[k] = job[k]
    if job.get("pid"):
        payload["pid"] = job["pid"]
        payload["alive"] = pid_alive(job.get("pid")) if status == "running" else False
    if status == "error":
        payload["ok"] = False
    return payload


def _dispatchable_reason(
    hid: str, binaries: dict[str, Path | None]
) -> tuple[bool, str | None]:
    """(dispatchable, Chinese error). Conservative: only wired local CLIs with a binary."""
    if hid in GROK_IDS:
        return (
            False,
            "Grok Bot 现在不能从面板派发（平台对接 Grok Bot 的建 bot／开新会话接入已暂停）。"
            "请去掉 @Grok Bot 用默认，或 @ 本机已装好的其他助手。",
        )
    if hid in API_ONLY_IDS:
        name = harness_name(hid)
        return (
            False,
            f"{name} 不能从面板派发（没有可执行的本机 CLI，属于 api_only）。请去掉 @{name}，或 @ 本机已装好的其他助手。",
        )
    if hid in UNWIRED_IDS:
        name = harness_name(hid)
        if not binaries.get(hid):
            return (
                False,
                f"{name} 还没有接上派发（未找到本机 CLI）。请去掉 @{name}，或 @ 本机已装好的其他助手。",
            )
        return (
            False,
            f"{name} 还没有接上派发（未配置经 MCP 写回店的调用）。请去掉 @{name}，或 @ 本机已装好的其他助手。",
        )
    if hid in WIRED_CLI_IDS:
        if binaries.get(hid):
            return True, None
        name = harness_name(hid)
        return False, f"找不到 {name} 的本机 CLI，无法派发。请确认已安装 {name}，或 @ 本机已装好的其他助手。"
    return False, f"不认识的 harness「{hid}」，无法派发。请去掉这个 @，或 @ 本机已装好的助手。"


# Locked copy (2026-11-23). The UI shows the same sentence from the scan
# (defaultReason) before send; the server 400 uses it if they send anyway.
NO_DISPATCHABLE_MESSAGE = (
    "这台跑面板接口的机器上还没有可派发的助手。请先在这台机器上安装 harness，再发送。没有改发给别的助手。"
)

# Copyable install steps for the wired CLIs (WIRED_CLI_IDS), shown under the
# locked sentence when nothing is dispatchable. They run on the machine that
# hosts this API (dispatch spawns the CLI here), not on the user's laptop.
# Login is per CLI account; the platform MCP + skill are attached per job, so
# no global MCP config is needed.
INSTALL_STEPS: tuple[dict[str, str], ...] = (
    {"id": "claude", "name": "Claude Code", "command": "npm install -g @anthropic-ai/claude-code && claude"},
    {"id": "codex", "name": "Codex", "command": "npm install -g @openai/codex && codex login"},
    {"id": "opencode", "name": "OpenCode", "command": "npm install -g opencode-ai && opencode auth login"},
)


def install_steps() -> list[dict[str, str]]:
    """Install steps for wired CLIs only, in DISPATCH_ORDER."""
    by_id = {row["id"]: dict(row) for row in INSTALL_STEPS if row["id"] in WIRED_CLI_IDS}
    return [by_id[h] for h in DISPATCH_ORDER if h in by_id]


def dispatch_status(
    binaries: dict[str, Path | None],
    order: tuple[str, ...] | list[str] = DISPATCH_ORDER,
) -> list[dict[str, Any]]:
    """Per-harness dispatchability in the stable DISPATCH_ORDER."""
    out: list[dict[str, Any]] = []
    for hid in order:
        ok, err = _dispatchable_reason(hid, binaries)
        row: dict[str, Any] = {"id": hid, "name": harness_name(hid), "dispatchable": ok}
        if ok:
            row["binary"] = str(binaries.get(hid))
        else:
            row["dispatchError"] = err
        out.append(row)
    return out


def default_harness_id(binaries: dict[str, Path | None]) -> str | None:
    """First dispatchable harness in DISPATCH_ORDER, or None if nothing is."""
    for row in dispatch_status(binaries):
        if row["dispatchable"]:
            return row["id"]
    return None


def resolve_harness(
    harness_id: str | None = None,
    *,
    binaries: dict[str, Path | None] | None = None,
    use_login_shell: bool = True,
    home: Path | None = None,
) -> dict[str, Any]:
    """Pick the dispatch target.

    No id → the first dispatchable harness in DISPATCH_ORDER (``defaulted``).
    If nothing is dispatchable, raise DispatchError(NO_DISPATCHABLE_MESSAGE).
    If harness_id is given and not dispatchable, raise DispatchError — never
    fall back to another harness or to regex.
    """
    if harness_id:
        hid = normalize_harness_id(harness_id)
        if not hid:
            raise DispatchError("harnessId 无效")
    else:
        hid = None
    bins = binaries if binaries is not None else find_binaries(
        use_login_shell=use_login_shell, home=home
    )
    if hid is None:
        hid = default_harness_id(bins)
        if hid is None:
            raise DispatchError(NO_DISPATCHABLE_MESSAGE)
    ok, err = _dispatchable_reason(hid, bins)
    if not ok:
        raise DispatchError(err or "无法派发该 harness")
    return {
        "id": hid,
        "name": harness_name(hid),
        "binary": str(bins.get(hid)),
        "defaulted": not harness_id,
    }


_BIN_CACHE: dict[str, Any] = {"at": 0.0, "bins": None}


def cached_binaries(ttl_seconds: float = 30.0) -> dict[str, Path | None]:
    """find_binaries() with a short in-process cache (for GET /harnesses polling only)."""
    import time

    now = time.monotonic()
    if _BIN_CACHE["bins"] is None or now - _BIN_CACHE["at"] > ttl_seconds:
        _BIN_CACHE["bins"] = find_binaries()
        _BIN_CACHE["at"] = now
    return dict(_BIN_CACHE["bins"])


def annotate_inventory(
    inv: dict[str, Any], binaries: dict[str, Path | None]
) -> dict[str, Any]:
    """Add dispatchability + the server-chosen default to a harness_scan inventory.

    Each harness row gets ``dispatchable`` (+ ``dispatchError`` when false).
    Top level gets ``defaultHarness`` (id or None), ``defaultHarnessName``,
    ``dispatchOrder``, and ``defaultReason`` when nothing is dispatchable.
    """
    out = dict(inv)
    status = {row["id"]: row for row in dispatch_status(binaries)}
    rows = []
    for h in inv.get("harnesses") or []:
        h = dict(h)
        h.pop("default", None)  # the default is decided here, not by the registry
        st = status.get(h.get("id")) or dict(
            zip(("dispatchable", "dispatchError"), _dispatchable_reason(str(h.get("id")), binaries))
        )
        h["dispatchable"] = bool(st.get("dispatchable"))
        if h["dispatchable"]:
            h.pop("dispatchError", None)
        else:
            h["dispatchError"] = st.get("dispatchError")
        rows.append(h)
    out["harnesses"] = rows
    default = default_harness_id(binaries)
    out["dispatchOrder"] = list(DISPATCH_ORDER)
    out["defaultHarness"] = default
    out["defaultHarnessName"] = harness_name(default) if default else None
    if default is None:
        out["defaultReason"] = NO_DISPATCHABLE_MESSAGE
        out["installSteps"] = install_steps()
    else:
        out.pop("defaultReason", None)
        out.pop("installSteps", None)
    return out


def grok_target(*, defaulted: bool) -> dict[str, Any]:
    return {
        "id": GC.HARNESS_ID,
        "name": GC.HARNESS_NAME,
        "binary": None,
        "via": GC.VIA,
        "connector": True,
        "defaulted": bool(defaulted),
    }


def build_prompt(
    utterance: str,
    *,
    platform_dir: Path = PLATFORM_DIR,
    store_path: Path | None = None,
    skill_path: Path = SKILL_PATH,
    page_ref: str | None = None,
    page_exists: bool | None = None,
) -> str:
    store = Path(store_path) if store_path else S.resolve_store_path()
    store = store.expanduser().resolve()
    skill = Path(skill_path).expanduser().resolve()
    plat = Path(platform_dir).expanduser().resolve()
    return (
        "你是 Artifact 控制面板顶部输入框派来的助手。用户的这句话就是任务"
        "（创建或更新 Artifact、View 和／或业务页 Page）。\n\n"
        f"用户原话：\n{utterance}\n\n"
        f"{_page_context(page_ref, page_exists)}"
        "请先阅读平台目录下的 SKILL.md，再用 artifact-platform 的 MCP 工具把结果"
        "写进面板正在用的同一份店（同一条 ARTIFACT_STORE），不要写到别的 store。\n"
        f"- 平台目录：{plat}\n"
        f"- SKILL.md：{skill}\n"
        f"- 店（ARTIFACT_STORE）：{store}\n\n"
        "优先调用结构化工具：upsert_view、delete_view、upsert_artifact、attach_ontology、"
        "query_artifacts、query_views、query_series、upsert_series、resolve_*、"
        "update_view_state、upsert_page、query_pages、delete_artifact 等。"
        "不要依赖正则版 create_view_from_utterance。\n"
        "用户要加业务页／新页面时用 upsert_page；在七岗看板（brick=agent-board）上加岗位、目标、"
        "工作项、审查记录时用 upsert_artifact（带 ontology.board=该页 reference 和类）。\n"
        f"{INTENT_RULES}"
        f"{TASK_DECLARATION}"
        "用户要删掉某张图或看板时，用 delete_view（按 name 或 reference）。"
        "不要编造日期，也不要删除用户没让你删的对象或 View。\n"
        "完成后用一句很短的中文说明写了或删了什么（名称和 reference）。"
    )


# Intent rules for the dispatched assistant (2026-11-24). Generic: no store
# needs page://agent or a role board. Kept here (prompt), not in SKILL.md.
INTENT_RULES = (
    "先看这句话有没有明确的页面／看板意图：\n"
    "- 有（用户点名要做某一页或某种看板，或要把点名的进展放到点名的看板上）→ 用 upsert_page 建或改那一页"
    "（名称用用户的说法；新页 reference 用 page://<简短英文 slug>），再用 upsert_artifact 等把用户说到的内容写进去，"
    "需要挂到页上的对象带 ontology.board=该页 reference。\n"
    "- 没有（例如只说「把进展放到这块看板上」，没点名哪一页、哪种看板、哪些进展）→ 不要建 page://agent，"
    "不要编岗位（七岗）、目标／KR、任务或示例数据，也不要照搬店里或别处现成的看板；只写用户真正说出的内容，"
    "说不出具体内容就什么都不写，最后用一句话问用户要哪一页、放哪些进展。\n"
    "- 只有用户明确要七岗目标活动看板时，才按 SKILL.md 建 page://agent。\n"
)


# Task-declaration convention (2026-11-30). Same wording as the existing standing
# brief (workflows/artifact/references/task-declaration.md / hook_standing.py),
# shipped in the product so every panel dispatch carries it by default — no
# hook-standing, no per-user file, no runtime read of a host-local path.
# It does not relax INTENT_RULES: that rule forbids inventing roles/tasks/demo
# data for a vague sentence; this one says to declare the user's own work.
TASK_DECLARATION = (
    "任务申报（既有约定，派发默认生效，不用先问或运行 hook-standing）：\n"
    "- 工作以任务为中心。用户这句话若是一项能独立说明目标和结果的工作，它对应一个 class 为「任务」的 Artifact；"
    "换聊天、换工具也复用同一个 reference。\n"
    "- 在开始、阻塞、暂停、完成时，必须当时先 query 再 upsert／attach（用本平台 MCP：query_artifacts，"
    "再 upsert_artifact／attach_ontology，写进上面同一份店），不要事后补记。"
    "任务出现实质变动（目标、状态、阻塞事由、暂停原因、结果、下一步）时，同样当时更新。\n"
    "- status：进行中 / 阻塞 / 暂停 / 完成（只用这四个）；记下一句话描述、结果、下一步；"
    "阻塞写清事由，暂停写清原因；sources 写当前聊天或工具，详细讨论留在原处，不写进任务。\n"
    "- 窗口运行状态（在跑／等输入／空闲）只做核对，不得据此把任务标完成，也不得发明阻塞事由。"
    "不要另找一个 agent 事后读聊天，代填完成或发明事由。\n"
    "- 这只申报用户自己这句话的工作，不是让你编任务：不要因此建 page://agent、七岗或示例数据。\n"
)

def _page_context(page_ref: str | None, page_exists: bool | None) -> str:
    ref = (page_ref or "").strip()
    if not ref:
        return ""
    if page_exists is False:
        return (
            f"用户是在业务页 {ref} 的输入框里说的，这一页现在不在店里。"
            "只有这句话确实要建这一页时，才用 upsert_page 以这个 reference 建它；不要因此套用任何固定模板。\n\n"
        )
    return f"用户是在业务页 {ref} 的输入框里说的；说「这一页」指的就是它。\n\n"


def build_codex_argv(
    *,
    binary: str | Path,
    utterance: str,
    job_dir: Path,
    store_path: Path,
    platform_dir: Path = PLATFORM_DIR,
    mcp_server: Path = MCP_SERVER,
    python: str | None = None,
    skill_path: Path = SKILL_PATH,
    page_ref: str | None = None,
    page_exists: bool | None = None,
) -> list[str]:
    """Codex exec, MCP injected via -c overrides only (not ~/.codex/config.toml)."""
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    last = job_dir / "last.txt"
    store = Path(store_path).expanduser().resolve()
    plat = Path(platform_dir).expanduser().resolve()
    mcp = Path(mcp_server).expanduser().resolve()
    py = python or python_bin()
    prompt = build_prompt(
        utterance, platform_dir=plat, store_path=store, skill_path=skill_path,
        page_ref=page_ref, page_exists=page_exists,
    )
    # --approve-for-me is the non-interactive approval path we want.
    # It already applies the workspace-write sandbox; do not also pass -s.
    # Do not add --dangerously-bypass-approvals-and-sandbox.
    return [
        str(binary),
        "exec",
        "--skip-git-repo-check",
        "--json",
        "-o",
        str(last),
        "-C",
        str(plat),
        "--add-dir",
        str(store.parent),
        "--approve-for-me",
        "-c",
        f"mcp_servers.artifact-platform.command={_toml_str(py)}",
        "-c",
        f"mcp_servers.artifact-platform.args=[{_toml_str(str(mcp))}]",
        "-c",
        "mcp_servers.artifact-platform.env.ARTIFACT_STORE=" + _toml_str(str(store)),
        "-c",
        'mcp_servers.artifact-platform.default_tools_approval_mode="approve"',
        prompt,
    ]


def write_claude_mcp_config(
    path: Path,
    *,
    store_path: Path,
    mcp_server: Path = MCP_SERVER,
    python: str | None = None,
) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "mcpServers": {
            "artifact-platform": {
                "command": python or python_bin(),
                "args": [str(Path(mcp_server).expanduser().resolve())],
                "env": {"ARTIFACT_STORE": str(Path(store_path).expanduser().resolve())},
            }
        }
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def claude_mcp_tool_allows() -> list[str]:
    tools = [
        "upsert_artifact",
        "resolve_artifact",
        "attach_ontology",
        "query_artifacts",
        "list_classes",
        "create_from_utterance",
        "upsert_view",
        "update_view_state",
        "query_views",
        "resolve_view",
        "upsert_series",
        "query_series",
        "create_view_from_utterance",
        "delete_view",
        "get_theme",
        "upsert_theme",
        "delete_artifact",
        "upsert_page",
        "query_pages",
        "resolve_page",
        "update_page_state",
        "delete_page",
    ]
    allows = ["mcp__artifact-platform", "mcp__artifact-platform__*", "Read"]
    allows.extend(f"mcp__artifact-platform__{t}" for t in tools)
    return allows


def build_claude_argv(
    *,
    binary: str | Path,
    utterance: str,
    job_dir: Path,
    store_path: Path,
    platform_dir: Path = PLATFORM_DIR,
    mcp_server: Path = MCP_SERVER,
    python: str | None = None,
    skill_path: Path = SKILL_PATH,
    session_id: str | None = None,
    page_ref: str | None = None,
    page_exists: bool | None = None,
) -> list[str]:
    """Interactive Claude Code in the existing Desktop window, with the prompt already sent.

    Not -p (headless) and not --bg: those never appear as a window the user can
    keep talking in. --desktop is not used here because it requires an official
    Claude account login and fails under a custom Gateway.
    """
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    store = Path(store_path).expanduser().resolve()
    plat = Path(platform_dir).expanduser().resolve()
    skill = Path(skill_path).expanduser().resolve()
    mcp_json = write_claude_mcp_config(
        job_dir / "mcp.json",
        store_path=store,
        mcp_server=mcp_server,
        python=python,
    )
    prompt = build_prompt(
        utterance, platform_dir=plat, store_path=store, skill_path=skill,
        page_ref=page_ref, page_exists=page_exists,
    )
    (job_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    # --permission-mode auto: classifier reviews tools so the first turn
    # can write the store without a TTY approval. We do not pass
    # --dangerously-skip-permissions.
    # Do not pass --session-id: --bg ignores it and issues its own short id.
    # End options with -- so a variadic --allowedTools cannot swallow the prompt
    # (that left sessions at "idle — send a prompt to start").
    argv = [
        str(binary),
        "--mcp-config",
        str(mcp_json),
        "--strict-mcp-config",
        "--permission-mode",
        "auto",
        "--add-dir",
        str(store.parent),
    ]
    if skill.is_file():
        argv.extend(["--append-system-prompt-file", str(skill)])
    for item in claude_mcp_tool_allows():
        argv.extend(["--allowedTools", item])
    argv.extend(["--", prompt])
    return argv


OPENCODE_CONFIG_NAME = "opencode.json"


def write_opencode_config(
    path: Path,
    *,
    store_path: Path,
    mcp_server: Path = MCP_SERVER,
    python: str | None = None,
    skill_path: Path = SKILL_PATH,
) -> Path:
    """Job-local OpenCode config (MCP + skill). Never the user's global config."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "$schema": "https://opencode.ai/config.json",
        "mcp": {
            "servers": {
                "artifact-platform": {
                    "type": "local",
                    "command": [
                        python or python_bin(),
                        str(Path(mcp_server).expanduser().resolve()),
                    ],
                    "environment": {
                        "ARTIFACT_STORE": str(Path(store_path).expanduser().resolve())
                    },
                    # Expose platform tools directly (v2 default wraps them in Code Mode).
                    "codemode": False,
                }
            }
        },
        "instructions": [str(Path(skill_path).expanduser().resolve())],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def opencode_config_path(job_dir: Path) -> Path:
    return Path(job_dir) / OPENCODE_CONFIG_NAME


def opencode_env(job_dir: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """Copy of the environment (PATH kept) with OPENCODE_CONFIG -> job-local config."""
    env = dict(base if base is not None else os.environ)
    env["OPENCODE_CONFIG"] = str(opencode_config_path(job_dir).resolve())
    return env


def build_opencode_argv(
    *,
    binary: str | Path,
    utterance: str,
    job_dir: Path,
    store_path: Path,
    platform_dir: Path = PLATFORM_DIR,
    mcp_server: Path = MCP_SERVER,
    python: str | None = None,
    skill_path: Path = SKILL_PATH,
    page_ref: str | None = None,
    page_exists: bool | None = None,
) -> list[str]:
    """`opencode run --auto --format json <prompt>`; MCP + skill via job-local opencode.json.

    The config is selected with OPENCODE_CONFIG (set by start_job via
    opencode_env); the process runs with cwd = job_dir so no project config is
    read from or written to platform_dir. --auto auto-approves permissions; we
    do not pass any "dangerously" bypass flag.
    """
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    store = Path(store_path).expanduser().resolve()
    plat = Path(platform_dir).expanduser().resolve()
    skill = Path(skill_path).expanduser().resolve()
    write_opencode_config(
        opencode_config_path(job_dir),
        store_path=store,
        mcp_server=mcp_server,
        python=python,
        skill_path=skill,
    )
    prompt = build_prompt(
        utterance, platform_dir=plat, store_path=store, skill_path=skill,
        page_ref=page_ref, page_exists=page_exists,
    )
    (job_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    return [str(binary), "run", "--auto", "--format", "json", prompt]


def build_argv(
    harness: dict[str, Any],
    *,
    utterance: str,
    job_dir: Path,
    store_path: Path,
    platform_dir: Path = PLATFORM_DIR,
    mcp_server: Path = MCP_SERVER,
    python: str | None = None,
    skill_path: Path = SKILL_PATH,
    page_ref: str | None = None,
    page_exists: bool | None = None,
) -> list[str]:
    hid = harness.get("id")
    binary = harness.get("binary")
    if not binary:
        raise DispatchError(f"找不到 {harness_name(hid or '')} 的本机 CLI，无法派发。")
    kwargs = dict(
        binary=binary,
        utterance=utterance,
        job_dir=job_dir,
        store_path=store_path,
        platform_dir=platform_dir,
        mcp_server=mcp_server,
        python=python,
        skill_path=skill_path,
        page_ref=page_ref,
        page_exists=page_exists,
    )
    if hid == "codex":
        return build_codex_argv(**kwargs)
    if hid == "claude":
        return build_claude_argv(**kwargs)
    if hid == "opencode":
        return build_opencode_argv(**kwargs)
    raise DispatchError(f"{harness_name(hid or '')} 还没有接上派发。")


def _maybe_json_message(text: str) -> str | None:
    text = (text or "").strip()
    if not text or (not text.startswith("{") and not text.startswith("[")):
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return _message_from_obj(data)



def is_claude_bg_argv(argv: list[str] | None) -> bool:
    return bool(argv) and (("--bg" in argv) or ("--background" in argv))


def session_id_from_argv(argv: list[str] | None) -> str | None:
    if not argv or "--session-id" not in argv:
        return None
    i = argv.index("--session-id")
    if i + 1 < len(argv):
        val = str(argv[i + 1]).strip()
        return val or None
    return None


_SESSION_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.I,
)

# After the first turn a background session often sits at "idle" but is still
# running. Those must be stopped before --desktop --resume will take them.
CLAUDE_BG_DONE_STATUSES = frozenset({
    "idle", "completed", "complete", "done", "stopped", "exited",
    "failed", "error", "success",
})


# --bg prints: "backgrounded · e079c1dc (idle — send a prompt to start)"
_BG_SHORT_ID_RE = re.compile(r"backgrounded\s*[·.]\s*([0-9a-f]{8})\b", re.I)


def parse_bg_short_id(text: str) -> str | None:
    if not text:
        return None
    m = _BG_SHORT_ID_RE.search(text)
    return m.group(1) if m else None


def parse_session_id_from_text(text: str) -> str | None:
    if not text:
        return None
    short = parse_bg_short_id(text)
    if short:
        return short
    m = _SESSION_UUID_RE.search(text)
    return m.group(0) if m else None


def resolve_claude_session_id(job: dict[str, Any], log_path: Path, job_dir: Path) -> str | None:
    # Prefer the id --bg actually printed. It ignores --session-id.
    for path in (Path(log_path), Path(job_dir) / "session-id.txt"):
        if path.is_file():
            found = parse_session_id_from_text(path.read_text(encoding="utf-8", errors="replace"))
            if found:
                return found
    sid = job.get("sessionId") or job.get("session_id")
    if isinstance(sid, str) and sid.strip():
        return sid.strip()
    return None


def list_claude_agents(
    binary: str | Path,
    *,
    cwd: Path | None = None,
    include_all: bool = True,
    runner=subprocess.run,
) -> list[dict[str, Any]]:
    cmd = [str(binary), "agents", "--json"]
    if include_all:
        cmd.append("--all")
    if cwd is not None:
        cmd.extend(["--cwd", str(cwd)])
    proc = runner(cmd, capture_output=True, text=True, cwd=str(cwd) if cwd else None)
    out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    text = (proc.stdout or "").strip()
    if proc.returncode not in (0, None) and not text:
        raise RuntimeError(out.strip() or f"claude agents 退出码 {proc.returncode}")
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Some builds print a banner before the JSON array.
        start = text.find("[")
        end = text.rfind("]")
        if start >= 0 and end > start:
            data = json.loads(text[start : end + 1])
        else:
            raise
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("agents", "sessions", "items"):
            val = data.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


def find_claude_agent(agents: list[dict[str, Any]], session_id: str) -> dict[str, Any] | None:
    sid = (session_id or "").lower()
    if not sid:
        return None
    for item in agents:
        for key in ("sessionId", "session_id", "id"):
            val = item.get(key)
            if not isinstance(val, str):
                continue
            cur = val.lower()
            if cur == sid or cur.startswith(sid + "-") or (len(sid) == 8 and cur.startswith(sid)):
                return item
    return None


def claude_agent_full_id(item: dict[str, Any] | None, fallback: str | None = None) -> str | None:
    if item:
        for key in ("sessionId", "session_id"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        val = item.get("id")
        if isinstance(val, str) and val.strip():
            return val.strip()
    return fallback


def claude_agent_waiting_for_prompt(item: dict[str, Any] | None) -> bool:
    if not item:
        return False
    status = str(item.get("status") or "").strip().lower()
    state = str(item.get("state") or "").strip().lower()
    return status in {"idle", ""} and state == "blocked"


def claude_agent_is_done(item: dict[str, Any] | None) -> bool:
    if not item:
        return False
    if claude_agent_waiting_for_prompt(item):
        return False
    status = str(item.get("status") or "").strip().lower()
    return status in CLAUDE_BG_DONE_STATUSES


def wait_claude_bg_done(
    binary: str | Path,
    session_id: str,
    *,
    cwd: Path | None = None,
    timeout_sec: float = 600,
    poll_sec: float = 2,
    sleeper=None,
    runner=subprocess.run,
) -> dict[str, Any] | None:
    """Poll `claude agents --json --all` until the session is idle/complete or gone after being seen."""
    import time as _time
    sleep = sleeper or _time.sleep
    deadline = _time.monotonic() + timeout_sec
    seen = False
    last = None
    while _time.monotonic() < deadline:
        agents = list_claude_agents(binary, cwd=cwd, include_all=True, runner=runner)
        last = find_claude_agent(agents, session_id)
        if last is not None:
            seen = True
            if claude_agent_is_done(last):
                return last
        elif seen:
            # It was listed, then dropped — treat as finished.
            return None
        sleep(poll_sec)
    return last


def run_claude_cmd(
    argv: list[str],
    *,
    cwd: Path | None = None,
    runner=subprocess.run,
    timeout: float = 60,
) -> subprocess.CompletedProcess[str]:
    return runner(
        argv,
        capture_output=True,
        text=True,
        cwd=str(cwd) if cwd else None,
        timeout=timeout,
    )


def stop_claude_session(
    binary: str | Path,
    session_id: str,
    *,
    cwd: Path | None = None,
    runner=subprocess.run,
) -> str:
    proc = run_claude_cmd(
        [str(binary), "stop", session_id],
        cwd=cwd,
        runner=runner,
        timeout=60,
    )
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return out


def open_claude_desktop(
    binary: str | Path,
    session_id: str,
    *,
    cwd: Path | None = None,
    runner=subprocess.run,
) -> tuple[bool, str]:
    # --desktop accepts only --resume/--continue plus verbose/debug.
    proc = run_claude_cmd(
        [str(binary), "--desktop", "--resume", session_id],
        cwd=cwd,
        runner=runner,
        timeout=90,
    )
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    ok = proc.returncode == 0
    return ok, out


def claude_logs_text(
    binary: str | Path,
    session_id: str,
    *,
    cwd: Path | None = None,
    runner=subprocess.run,
) -> str:
    try:
        proc = run_claude_cmd(
            [str(binary), "logs", session_id],
            cwd=cwd,
            runner=runner,
            timeout=30,
        )
    except Exception:
        return ""
    return (proc.stdout or "").strip()


def send_claude_bg_prompt(
    binary: str | Path,
    session_id: str,
    prompt: str,
    *,
    cwd: Path | None = None,
    runner=subprocess.run,
) -> str:
    """Deliver the first user turn to a --bg session that started empty."""
    proc = run_claude_cmd(
        [str(binary), "--bg", "--resume", session_id, "--", prompt],
        cwd=cwd,
        runner=runner,
        timeout=60,
    )
    return ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()


def finish_claude_bg_job(
    job: dict[str, Any],
    store_path: Path,
    job_dir: Path,
    log_path: Path,
    *,
    cwd: Path | None = None,
    runner=subprocess.run,
    sleeper=None,
    timeout_sec: float = 600,
) -> dict[str, Any]:
    """After `claude --bg` returns, wait for the first turn, then open Desktop."""
    argv = job.get("argv") or []
    binary = argv[0] if argv else (job.get("harness") or {}).get("binary")
    sid = resolve_claude_session_id(job, log_path, job_dir)
    notes: list[str] = []
    prompt = ""
    prompt_path = Path(job_dir) / "prompt.txt"
    if prompt_path.is_file():
        prompt = prompt_path.read_text(encoding="utf-8", errors="replace")
    if not binary or not sid:
        job["sessionId"] = sid
        job["status"] = "error"
        job["error"] = "Claude --bg 已退出，但没有拿到 session id，无法打开桌面端。"
        job["endedAt"] = _now_iso()
        save_job(job, store_path)
        return job
    try:
        agents = list_claude_agents(binary, cwd=cwd, include_all=True, runner=runner)
        item = find_claude_agent(agents, sid)
        sid = claude_agent_full_id(item, sid) or sid
        job["sessionId"] = sid
        try:
            (Path(job_dir) / "session-id.txt").write_text(sid, encoding="utf-8")
        except OSError:
            pass
        if item is not None and claude_agent_waiting_for_prompt(item) and prompt.strip():
            notes.append(send_claude_bg_prompt(binary, sid, prompt, cwd=cwd, runner=runner))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"检查会话时出错：{exc}")
        job["sessionId"] = sid
    try:
        wait_claude_bg_done(
            binary,
            sid,
            cwd=cwd,
            timeout_sec=timeout_sec,
            sleeper=sleeper,
            runner=runner,
        )
    except Exception as exc:  # noqa: BLE001
        notes.append(f"等待会话结束时出错：{exc}")
    try:
        stop_out = stop_claude_session(binary, sid, cwd=cwd, runner=runner)
        if stop_out:
            notes.append(stop_out)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"停止后台会话时出错：{exc}")
    opened, desk_out = False, ""
    try:
        opened, desk_out = open_claude_desktop(binary, sid, cwd=cwd, runner=runner)
    except Exception as exc:  # noqa: BLE001
        desk_out = str(exc)
    logs = claude_logs_text(binary, sid, cwd=cwd, runner=runner)
    message = extract_last_message(job_dir, log_path)
    if not message and logs:
        message = _maybe_json_message(logs) or logs[-2000:]
    if opened:
        suffix = "已在 Claude 桌面端打开这个会话，可以在客户端里接着聊。"
    else:
        suffix = "会话已留下，但打开 Claude 桌面端失败" + (f"：{desk_out}" if desk_out else "。")
        suffix += "可在终端用 claude --resume " + sid + " 继续。"
    job["endedAt"] = _now_iso()
    job["status"] = "done" if opened or not job.get("error") else job.get("status") or "done"
    if opened:
        job["error"] = None
        job["ok"] = True
        job["status"] = "done"
    elif not opened:
        # First turn may still have written the store; surface the desktop failure.
        job["ok"] = True
        job["status"] = "done"
        job["error"] = suffix
    parts = [p for p in (message, suffix) if p]
    job["message"] = "\n".join(parts) if parts else suffix
    job["desktopOpened"] = opened
    if desk_out:
        job["desktopOutput"] = desk_out[-2000:]
    save_job(job, store_path)
    return job


def _message_from_obj(data: Any) -> str | None:
    if isinstance(data, list):
        for item in reversed(data):
            msg = _message_from_obj(item)
            if msg:
                return msg
        return None
    if not isinstance(data, dict):
        return None
    for key in ("result", "message", "last_agent_message", "agent_message", "text"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    content = data.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str) and block.strip():
                parts.append(block.strip())
            elif isinstance(block, dict):
                t = block.get("text") or block.get("message")
                if isinstance(t, str) and t.strip():
                    parts.append(t.strip())
        if parts:
            return "\n".join(parts)
    item = data.get("item") or data.get("msg") or {}
    if isinstance(item, dict):
        inner = _message_from_obj(item)
        if inner:
            return inner
    return None


def extract_last_message(job_dir: Path, log_path: Path) -> str:
    last = Path(job_dir) / "last.txt"
    if last.is_file():
        text = last.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            return _maybe_json_message(text) or text
    log = Path(log_path)
    if not log.is_file():
        return ""
    raw = log.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return ""
    whole = _maybe_json_message(raw)
    if whole:
        return whole
    for line in reversed(raw.splitlines()):
        got = _maybe_json_message(line)
        if got:
            return got
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    return "\n".join(lines[-12:]).strip() if lines else ""


def _watch_job(
    job_id: str,
    proc: subprocess.Popen[Any],
    store_path: Path,
    job_dir: Path,
    log_path: Path,
    log_f=None,
    cwd: Path | None = None,
) -> None:
    try:
        code = proc.wait()
    except Exception as exc:  # noqa: BLE001
        job = load_job(job_id, store_path) or {"jobId": job_id}
        job["status"] = "error"
        job["endedAt"] = _now_iso()
        job["error"] = f"等待进程失败：{exc}"
        job["message"] = extract_last_message(job_dir, log_path)
        save_job(job, store_path)
        if log_f is not None:
            try:
                log_f.close()
            except Exception:  # noqa: BLE001
                pass
        return
    job = load_job(job_id, store_path) or {"jobId": job_id}
    message = extract_last_message(job_dir, log_path)
    job["endedAt"] = _now_iso()
    job["exitCode"] = code
    job["message"] = message
    if code == 0 and is_claude_bg_argv(job.get("argv") or []):
        if log_f is not None:
            try:
                log_f.flush()
            except Exception:  # noqa: BLE001
                pass
        finish_claude_bg_job(job, store_path, job_dir, log_path, cwd=cwd)
        if log_f is not None:
            try:
                log_f.close()
            except Exception:  # noqa: BLE001
                pass
        return
    if code == 0:
        job["status"] = "done"
        job["error"] = None
        if not message:
            job["message"] = "Harness 已结束，但没有留下说明。"
    else:
        job["status"] = "error"
        job["error"] = f"Harness 退出码 {code}" + (f"：{message}" if message else "")
        if message:
            job["message"] = message
    save_job(job, store_path)
    if log_f is not None:
        try:
            log_f.close()
        except Exception:  # noqa: BLE001
            pass


def is_claude_interactive_window_argv(argv: list[str] | None) -> bool:
    if not argv:
        return False
    flags = set(argv)
    if flags & {"-p", "--print", "--bg", "--background"}:
        return False
    return True


def _should_open_claude_window(harness: dict[str, Any] | None, argv: list[str] | None) -> bool:
    if not harness or harness.get("id") != "claude":
        return False
    if not is_claude_interactive_window_argv(argv):
        return False
    binary = str(harness.get("binary") or "").strip()
    if binary and argv and str(argv[0]) == binary:
        return True
    name = Path(str(argv[0])).name.lower() if argv else ""
    return name == "claude" or name.endswith(".app/contents/macos/claude") or name == "claude.app"


def claude_desktop_available() -> bool:
    """Claude Desktop window dispatch only works on a Mac that can open the app."""
    if sys.platform != "darwin":
        return False
    return bool(shutil.which("open"))


def ensure_claude_print_argv(argv: list[str] | None) -> list[str]:
    """Same Claude CLI, but non-interactive so the job can finish without a Desktop window."""
    argv = list(argv or [])
    if not argv:
        return argv
    if set(argv) & {"-p", "--print"}:
        return argv
    return [argv[0], "-p", *argv[1:]]


CLAUDE_DESKTOP_PROMPT_MAX = 14336


def prompt_for_claude_window(argv: list[str] | None, job_dir: Path) -> str:
    path = Path(job_dir) / "prompt.txt"
    if path.is_file():
        text = path.read_text(encoding="utf-8", errors="replace")
        if text.strip():
            return text
    if argv and "--" in argv:
        i = argv.index("--")
        if i + 1 < len(argv):
            return str(argv[i + 1])
    return ""


def build_claude_desktop_code_url(
    *,
    prompt: str,
    folder: Path | str,
    source: str = "services",
) -> str:
    """Deep link into Claude Desktop's Code surface: new session, folder, prompt."""
    from urllib.parse import quote

    text = prompt or ""
    if len(text) > CLAUDE_DESKTOP_PROMPT_MAX:
        text = text[:CLAUDE_DESKTOP_PROMPT_MAX]
    folder_s = str(Path(folder).expanduser().resolve())
    f = quote(folder_s, safe="")
    src = quote(source or "services", safe="")
    if text:
        q = quote(text, safe="")
        return f"claude://code/new?q={q}&folder={f}&source={src}"
    return f"claude://code/new?folder={f}&source={src}"


def ensure_project_mcp(
    *,
    platform_dir: Path,
    store_path: Path,
    python: str | None = None,
) -> Path:
    """Write a project .mcp.json so Desktop Code in this folder can use the platform tools."""
    return write_claude_mcp_config(
        Path(platform_dir) / ".mcp.json",
        store_path=store_path,
        python=python,
    )


def _run_osascript(script: str, *, runner=subprocess.run, timeout: float = 20) -> tuple[bool, str]:
    try:
        proc = runner(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode == 0, out


def open_claude_desktop_new_code_window(*, runner=subprocess.run) -> tuple[bool, str]:
    script = """
tell application "Claude" to activate
delay 0.35
tell application "System Events"
    tell process "Claude"
        set frontmost to true
        click menu item "New Session in New Window" of menu "File" of menu bar 1
    end tell
end tell
"""
    return _run_osascript(script, runner=runner)


def paste_and_submit_claude_prompt(
    prompt: str,
    *,
    job_dir: Path | None = None,
    send: bool = True,
    runner=subprocess.run,
) -> tuple[bool, str]:
    """Click the new Code window's composer, paste the prompt, and optionally send it."""
    text = prompt or ""
    if not text.strip():
        return False, "没有可发送的句子。"
    script = PLATFORM_DIR / "desktop_code_send.swift"
    if not script.is_file():
        return False, f"缺少发送脚本：{script}"
    if job_dir is not None:
        prompt_path = Path(job_dir) / "prompt-send.txt"
        Path(job_dir).mkdir(parents=True, exist_ok=True)
    else:
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="artifact-claude-"))
        prompt_path = tmp / "prompt-send.txt"
    prompt_path.write_text(text, encoding="utf-8")
    argv = ["swift", str(script), "--existing"]
    if send:
        argv.append("--send")
    argv.append(str(prompt_path))
    try:
        proc = runner(argv, capture_output=True, text=True, timeout=30)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        return False, out or f"发送脚本退出码 {proc.returncode}"
    return True, out


def open_claude_code_window(
    *,
    argv: list[str],
    cwd: Path,
    job_dir: Path,
    runner=subprocess.run,
    sleeper=None,
    open_url=None,
) -> tuple[bool, str]:
    """Open a Code session in the existing Claude Desktop window and send the prompt."""
    import time

    sleep = sleeper or time.sleep
    notes: list[str] = []
    prompt = prompt_for_claude_window(argv, job_dir)
    if not prompt.strip():
        return False, "没有可发送的句子。"
    # Folder only: a q= deep link prefills, but we paste+send ourselves.
    # This must land in the existing Claude window, not a new OS window.
    url = build_claude_desktop_code_url(prompt="", folder=cwd)
    (Path(job_dir) / "desktop-url.txt").write_text(url, encoding="utf-8")
    opener = open_url or (lambda u: runner(["open", u], capture_output=True, text=True, timeout=15))
    try:
        proc = opener(url)
        if hasattr(proc, "returncode"):
            ok = proc.returncode == 0
            out = ((getattr(proc, "stdout", None) or "") + "\n" + (getattr(proc, "stderr", None) or "")).strip()
        else:
            ok, out = proc if isinstance(proc, tuple) else (True, "")
    except Exception as exc:  # noqa: BLE001
        return False, "无法打开你现在的 Claude 窗口：" + str(exc)
    if out:
        notes.append(out)
    if not ok:
        return False, "无法在你现在的 Claude 窗口里打开 Code 会话" + (("：" + " | ".join(notes)) if notes else "。")
    sleep(1.8)
    sent, send_out = paste_and_submit_claude_prompt(prompt, job_dir=job_dir, runner=runner)
    if send_out:
        notes.append(send_out)
    if not sent:
        notes.append("已切到你现在的 Claude 窗口，但自动发送失败，请在输入框里确认句子。")
        return False, "\n".join(n for n in notes if n)
    return True, "\n".join(n for n in notes if n)


def start_job(
    utterance: str,
    harness: dict[str, Any],
    *,
    store_path: Path | None = None,
    argv: list[str] | None = None,
    argv_factory=None,
    platform_dir: Path = PLATFORM_DIR,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    python: str | None = None,
    window_opener=None,
    page_ref: str | None = None,
    page_exists: bool | None = None,
) -> dict[str, Any]:
    """Write the job file, spawn argv (or a built CLI), return immediately."""
    text = (utterance or "").strip()
    if not text:
        raise DispatchError("句子不能为空")
    store = Path(store_path) if store_path else S.resolve_store_path()
    store = store.expanduser().resolve()
    store.parent.mkdir(parents=True, exist_ok=True)
    job_id = "hj-" + uuid.uuid4().hex[:12]
    work = job_work_dir(job_id, store)
    work.mkdir(parents=True, exist_ok=True)
    log_path = job_log_path(job_id, store)
    if argv is None and argv_factory is not None:
        argv = argv_factory(work)
    if argv is None:
        argv = build_argv(
            harness,
            utterance=text,
            job_dir=work,
            store_path=store,
            platform_dir=platform_dir,
            python=python,
            page_ref=page_ref,
            page_exists=page_exists,
        )
    # Desktop window only when this API host can open Claude.app. Otherwise
    # run the same CLI with -p so the job can finish and write the store.
    open_window = _should_open_claude_window(harness, argv) and claude_desktop_available()
    if (
        (not open_window)
        and harness.get("id") == "claude"
        and is_claude_interactive_window_argv(argv)
    ):
        argv = ensure_claude_print_argv(list(argv))
    # Persist the prompt beside the job for debugging (not in ~/.codex).
    try:
        (work / "prompt.txt").write_text(
            build_prompt(text, platform_dir=platform_dir, store_path=store,
                         page_ref=page_ref, page_exists=page_exists),
            encoding="utf-8",
        )
    except OSError:
        pass
    if harness.get("id") == "opencode":
        # Job-local config only: copy the environment (keeps PATH) and point
        # OPENCODE_CONFIG at <job_dir>/opencode.json; run inside the job dir.
        env = opencode_env(work, env)
        if cwd is None:
            cwd = work
    job = {
        "ok": True,
        "jobId": job_id,
        "status": "running",
        "harness": {
            "id": harness.get("id"),
            "name": harness.get("name") or harness_name(harness.get("id") or ""),
            "binary": harness.get("binary"),
        },
        "defaulted": bool(harness.get("defaulted")),
        "utterance": text,
        "pageRef": (page_ref or None),
        "startedAt": _now_iso(),
        "endedAt": None,
        "message": "",
        "error": None,
        "argv": argv,
        "workDir": str(work),
        "logPath": str(log_path),
        "store": str(store),
        "pid": None,
    }
    save_job(job, store)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if open_window:
        opener = window_opener or open_claude_code_window
        try:
            ensure_project_mcp(platform_dir=Path(cwd or platform_dir), store_path=store, python=python)
        except Exception:
            pass
        try:
            with open(log_path, "w", encoding="utf-8") as log_f:
                log_f.write("argv: " + json.dumps(argv, ensure_ascii=False) + "\n\n")
                ok, out = opener(
                    argv=argv,
                    cwd=Path(cwd or platform_dir),
                    job_dir=work,
                )
                if out:
                    log_f.write(out + "\n")
        except Exception as exc:  # noqa: BLE001
            job["status"] = "error"
            job["endedAt"] = _now_iso()
            job["error"] = f"无法打开 Claude Code 窗口：{exc}"
            job["ok"] = False
            save_job(job, store)
            return job
        job["endedAt"] = _now_iso()
        job["windowOpened"] = bool(ok)
        if ok:
            job["status"] = "done"
            job["error"] = None
            job["message"] = "已在你现在的 Claude 窗口里打开 Code 会话，可在那里接着聊。"
        else:
            job["status"] = "error"
            job["ok"] = False
            job["error"] = "无法打开 Claude Code 窗口" + (f"：{out}" if out else "。")
            job["message"] = job["error"]
        save_job(job, store)
        return job
    try:
        log_f = open(log_path, "w", encoding="utf-8")  # noqa: SIM115
        try:
            log_f.write("argv: " + json.dumps(argv, ensure_ascii=False) + "\n\n")
            log_f.flush()
        except OSError:
            pass
        popen_kw = dict(
            cwd=str(cwd or platform_dir),
            stdout=log_f,
            stderr=subprocess.STDOUT,
            env=env if env is not None else os.environ.copy(),
            start_new_session=True,
        )
        stdin_f = None
        # Only --print needs the prompt on stdin; --bg takes it as an argument.
        # If the prompt is already after --, don't also feed stdin.
        has_prompt_arg = bool(argv) and ("--" in argv) and (argv.index("--") + 1 < len(argv))
        use_stdin = (
            (harness.get("id") == "claude")
            and (("-p" in argv) or ("--print" in argv))
            and (work / "prompt.txt").is_file()
            and not has_prompt_arg
        )
        if use_stdin:
            stdin_f = open(work / "prompt.txt", "r", encoding="utf-8")  # noqa: SIM115
            popen_kw["stdin"] = stdin_f
        try:
            proc = subprocess.Popen(argv, **popen_kw)  # noqa: S603
        finally:
            if stdin_f is not None:
                try:
                    stdin_f.close()
                except Exception:  # noqa: BLE001
                    pass
    except OSError as exc:
        try:
            log_f.close()
        except Exception:  # noqa: BLE001
            pass
        job["status"] = "error"
        job["endedAt"] = _now_iso()
        job["error"] = f"无法启动 harness：{exc}"
        job["ok"] = False
        save_job(job, store)
        return job
    job["pid"] = proc.pid
    save_job(job, store)
    watcher = threading.Thread(
        target=_watch_job,
        args=(job_id, proc, store, work, log_path, log_f, cwd or platform_dir),
        name=f"harness-job-{job_id}",
        daemon=True,
    )
    watcher.start()
    return job


def dispatch(
    utterance: str,
    harness_id: str | None = None,
    *,
    store_path: Path | None = None,
    binaries: dict[str, Path | None] | None = None,
    argv: list[str] | None = None,
    use_login_shell: bool = True,
    grok_backend: Any = None,
    page_ref: str | None = None,
    page_exists: bool | None = None,
) -> dict[str, Any]:
    """Resolve a harness and start a background job. Never waits on the model.

    ``grok_backend`` is accepted for compatibility; the connector path is paused
    (GROK_CONNECTOR_PAUSED) so resolve_harness never returns it.
    """
    if not (utterance or "").strip():
        raise DispatchError("句子不能为空")
    harness = resolve_harness(
        harness_id, binaries=binaries, use_login_shell=use_login_shell
    )
    if harness.get("connector") and not GROK_CONNECTOR_PAUSED:
        return start_grok_job(utterance, harness, store_path=store_path, backend=grok_backend)
    if page_ref:
        return start_job(utterance, harness, store_path=store_path, argv=argv,
                         page_ref=page_ref, page_exists=page_exists)
    return start_job(utterance, harness, store_path=store_path, argv=argv)


def start_grok_job(
    utterance: str,
    harness: dict[str, Any],
    *,
    store_path: Path | None = None,
    backend: Any = None,
    platform_dir: Path = PLATFORM_DIR,
    mcp_server: Path = MCP_SERVER,
    skill_path: Path = SKILL_PATH,
    python: str | None = None,
) -> dict[str, Any]:
    """PAUSED (not reachable from dispatch()): connector Grok Bot, NEW session,
    platform MCP + skill attached. Kept for when the connector work resumes.

    The job record lives in the same harness-jobs/ dir as CLI jobs (next to the
    store the board reads). The store file itself is never written here; only the
    connector binding sidecar may be, and only for a bot that really exists.
    """
    text = (utterance or "").strip()
    if not text:
        raise DispatchError("句子不能为空")
    store = (Path(store_path) if store_path else S.resolve_store_path()).expanduser().resolve()
    job_id = "hj-" + uuid.uuid4().hex[:12]
    work = job_work_dir(job_id, store)
    work.mkdir(parents=True, exist_ok=True)
    prompt = build_prompt(text, platform_dir=platform_dir, store_path=store, skill_path=skill_path)
    try:
        (work / "prompt.txt").write_text(prompt, encoding="utf-8")
    except OSError:
        pass
    job: dict[str, Any] = {
        "ok": True,
        "jobId": job_id,
        "status": "running",
        "harness": {"id": harness.get("id"), "name": harness.get("name"), "binary": None},
        "via": GC.VIA,
        "defaulted": bool(harness.get("defaulted")),
        "utterance": text,
        "startedAt": _now_iso(),
        "endedAt": None,
        "message": "",
        "error": None,
        "workDir": str(work),
        "store": str(store),
        "newSession": True,
        "pid": None,
    }
    save_job(job, store)
    try:
        res = GC.open_new_session(
            utterance=text,
            store_path=store,
            prompt=prompt,
            skill_path=skill_path,
            mcp_server=mcp_server,
            python=python or python_bin(),
            backend=backend,
        )
    except GC.ConnectorUnavailable as e:
        job.update({
            "ok": False,
            "status": "error",
            "endedAt": _now_iso(),
            "code": e.code,
            "error": str(e),
            "message": str(e),
            "connector": e.connector or None,
        })
        save_job(job, store)
        return job
    conn = res["connector"]
    label = conn.get("name") or conn.get("botId")
    job.update({
        "status": "done",
        "endedAt": _now_iso(),
        "connector": conn,
        "sessionId": res["sessionId"],
        "newSession": True,
        "message": f"已在 Grok Bot 对接 bot「{label}」里开了一个新会话，并带上平台 MCP 和 skill；进展会写回这份店。",
    })
    save_job(job, store)
    return job


def dispatch_response(job: dict[str, Any]) -> dict[str, Any]:
    out = {
        "ok": True,
        "jobId": job.get("jobId"),
        "harness": {
            "id": (job.get("harness") or {}).get("id"),
            "name": (job.get("harness") or {}).get("name"),
        },
        "status": job.get("status") or "running",
    }
    for k in ("connector", "sessionId", "newSession", "message"):
        if job.get(k):
            out[k] = job[k]
    return out
