#!/usr/bin/env python3
"""Discover local AI harness chat/session roots (tokscale-style inventory).

Discovery layer only: counts matching files and sizes. Does NOT read jsonl
contents or extract Artifacts (that is the next slice).
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Fixed registry of known clients → local transcript / session roots.
# Patterns are filename suffixes (lowercase). Count only; never open files.
#
# The ORDER of this list is also the stable dispatch order: an un-@ panel send
# goes to the first entry that is actually dispatchable on this host (local CLI
# found + wired in harness_dispatch.build_argv). See harness_dispatch.DISPATCH_ORDER.
# Do not reorder casually — it changes the default target.
HARNESS_REGISTRY: list[dict[str, Any]] = [
    {
        "id": "claude",
        "name": "Claude",
        "roots": [
            {
                "path": "~/.claude/projects",
                "patterns": [".jsonl"],
                "label": "projects",
            },
        ],
        "notes": "Claude Code / CLI 本地会话（projects 下 jsonl）",
    },
    {
        "id": "codex",
        "name": "Codex",
        "roots": [
            {
                "path": "~/.codex/sessions",
                "patterns": [".jsonl", ".zst"],
                "label": "sessions",
            },
            {
                "path": "~/.codex/archived_sessions",
                "patterns": [".jsonl", ".zst"],
                "label": "archived",
            },
        ],
        "notes": "Codex 会话；大量历史为 .zst 压缩 rollout",
    },
    {
        "id": "cursor",
        "name": "Cursor",
        "api_only": True,
        "roots": [],
        "notes": "本地无完整 agent transcript；需 API sync（本刀不登录）",
    },
    {
        "id": "opencode",
        "name": "OpenCode",
        "roots": [
            {
                "path": "~/.opencode",
                "patterns": [".jsonl", ".json"],
                "label": "home",
            },
            {
                "path": "~/.config/opencode",
                "patterns": [".jsonl", ".json"],
                "label": "config",
            },
        ],
        "notes": "面板派发已接上（与 Claude／Codex 同样按任务带平台 MCP 和 skill，只写任务目录里的 opencode.json）；只有找到本机 opencode CLI 才可派发，且只有在真正可派发的助手里排第一时才是默认；没装时 @OpenCode 会如实报错",
    },
    {
        "id": "grok-bot-box",
        "name": "Grok Bot",
        "api_only": True,
        "roots": [],
        "notes": "平台对接 Grok Bot（经 grok-bot MCP）；建 bot／开新会话接入已暂停，"
        "现在不能从面板派发，也不是不 @ 时的默认对象",
        "via": "mcp:grok-bot",
    },
]


def _expand(p: str, home: Path | None = None) -> Path:
    """Expand ~ against *home* (not process HOME) so scans can target another user."""
    home = Path(home) if home else Path.home()
    s = str(p)
    if s == "~":
        return home
    if s.startswith("~/") or s.startswith("~\\"):
        return home / s[2:]
    # Absolute or relative — leave as-is (resolve later only for display)
    return Path(s)


def _match(name: str, patterns: list[str]) -> bool:
    lower = name.lower()
    return any(lower.endswith(pat) for pat in patterns)


def _stat_root(root: Path, patterns: list[str]) -> dict[str, Any]:
    """Walk root; count matching files + approx bytes. No file reads."""
    file_count = 0
    bytes_approx = 0
    if not root.is_dir():
        return {
            "path": str(root),
            "exists": root.exists(),
            "fileCount": 0,
            "bytesApprox": 0,
        }
    try:
        for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
            for name in filenames:
                if not _match(name, patterns):
                    continue
                fp = Path(dirpath) / name
                try:
                    st = fp.stat()
                except OSError:
                    continue
                if not os.path.isfile(fp):
                    continue
                file_count += 1
                bytes_approx += int(st.st_size)
    except OSError:
        pass
    return {
        "path": str(root),
        "exists": True,
        "fileCount": file_count,
        "bytesApprox": bytes_approx,
    }


def scan_harnesses(home: Path | None = None) -> dict[str, Any]:
    """Return inventory JSON: scannedAt + harnesses[]."""
    home = Path(home) if home else Path.home()
    harnesses: list[dict[str, Any]] = []
    for entry in HARNESS_REGISTRY:
        roots_out: list[dict[str, Any]] = []
        for r in entry.get("roots") or []:
            path = _expand(r["path"], home)
            info = _stat_root(path, list(r.get("patterns") or [".jsonl"]))
            if r.get("label"):
                info["label"] = r["label"]
            roots_out.append(info)

        api_only = bool(entry.get("api_only"))
        present = any(r.get("exists") for r in roots_out) if roots_out else False
        total_files = sum(int(r.get("fileCount") or 0) for r in roots_out)
        total_bytes = sum(int(r.get("bytesApprox") or 0) for r in roots_out)

        harnesses.append(
            {
                "id": entry["id"],
                "name": entry["name"],
                "present": present,
                "apiOnly": api_only,
                "roots": roots_out,
                "fileCount": total_files,
                "bytesApprox": total_bytes,
                "notes": entry.get("notes") or "",
            }
        )
        if entry.get("via"):
            harnesses[-1]["via"] = entry["via"]

    now = datetime.now(timezone.utc).astimezone()
    return {
        "ok": True,
        "scannedAt": now.isoformat(timespec="seconds"),
        "home": str(home),
        "harnesses": harnesses,
    }


def default_cache_path(store_path: Path | None = None) -> Path:
    """Prefer beside Artifact store; else ~/.artifact-platform/harness-inventory.json."""
    if store_path is not None:
        return Path(store_path).expanduser().resolve().parent / "harness-inventory.json"
    env = os.environ.get("ARTIFACT_STORE")
    if env:
        return Path(env).expanduser().resolve().parent / "harness-inventory.json"
    return Path.home() / ".artifact-platform" / "harness-inventory.json"


def load_cache(cache_path: Path | None = None) -> dict[str, Any] | None:
    p = Path(cache_path) if cache_path else default_cache_path()
    if not p.exists():
        return None
    try:
        with p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "harnesses" in data:
            return data
    except (OSError, json.JSONDecodeError):
        return None
    return None


def save_cache(data: dict[str, Any], cache_path: Path | None = None) -> Path:
    p = Path(cache_path) if cache_path else default_cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    tmp.replace(p)
    return p


def cache_age_seconds(data: dict[str, Any]) -> float | None:
    raw = data.get("scannedAt")
    if not raw or not isinstance(raw, str):
        return None
    try:
        ts = datetime.fromisoformat(raw)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return max(0.0, time.time() - ts.timestamp())
    except ValueError:
        return None


def get_inventory(
    *,
    force: bool = False,
    ttl_seconds: float = 10.0,
    home: Path | None = None,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Return inventory; rescan if force or cache missing/stale."""
    cache_path = Path(cache_path) if cache_path else default_cache_path()
    if not force:
        cached = load_cache(cache_path)
        if cached is not None:
            age = cache_age_seconds(cached)
            if age is not None and age <= ttl_seconds:
                cached = dict(cached)
                cached["ok"] = True
                cached["cached"] = True
                cached["cachePath"] = str(cache_path)
                return cached

    data = scan_harnesses(home=home)
    path = save_cache(data, cache_path)
    data["cached"] = False
    data["cachePath"] = str(path)
    return data


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Scan local harness session roots")
    ap.add_argument("--home", default=None, help="Override HOME")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--ttl", type=float, default=0.0, help="Cache TTL seconds (0=always scan)")
    args = ap.parse_args()
    home = Path(args.home) if args.home else None
    data = get_inventory(force=args.force or args.ttl <= 0, ttl_seconds=args.ttl, home=home)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
