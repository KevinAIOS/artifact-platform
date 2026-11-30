#!/usr/bin/env python3
"""Install a login-session Grok Bot window-status reporter.

One-time setup on the machine that runs Grok Bot. After this, window status
starts reporting with the user session and the reporter respawns on crash.
This installer itself NEVER runs `grokbot launch` and NEVER starts the Grok Bot
app; the generated unit only starts watch-status.py. If Grok Bot is not running,
the reporter waits and retries (it never starts a closed app). If the user opened
Grok Bot the ordinary way (no debug port), the reporter immediately swaps that
already-open instance via `grokbot launch` (cooldown + attempt limits; see
watch-status.py / docs/STATUS_REPORTER.md).

    python3 scripts/install-status-reporter.py --publish http://<board-host>:<api-port>

macOS:  ~/Library/LaunchAgents/com.aios.artifact-status-reporter.plist
        (RunAtLoad + KeepAlive, AbandonProcessGroup so a Grok Bot window the
        reporter swapped is not killed when the agent restarts)

Linux:  ~/.config/systemd/user/artifact-status-reporter.service
        (WantedBy=default.target, Restart=always, KillMode=process so a
        Grok Bot window the reporter swapped is not stopped with the unit)
        A graphical login starts it with the user session. For a lingering
        SSH-only session, the operator may run `loginctl enable-linger`
        (optional; not required for a normal logged-in desktop).

User data lives in ~/.artifact-platform/status-reporter/ (script copy, config,
logs, local status). This tool never reads or writes ~/.artifact-platform/store.json
or ~/.artifact/store.json.

Other flags: --publish (repeatable), --grokbot, --token, --user-dir, --home
(test override), --os auto|macos|linux|both, --dry-run, --no-start,
--uninstall, --status, --purge (with --uninstall, also remove the data dir).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import plistlib
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LABEL = "com.aios.artifact-status-reporter"
PLIST_NAME = f"{LABEL}.plist"
UNIT_NAME = "artifact-status-reporter.service"
DEFAULT_REL_DIR = Path(".artifact-platform") / "status-reporter"
STORE_NAMES = ("store.json",)
# launchd's default PATH is too thin for a `#!/usr/bin/env node` grokbot.
BASE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"

HERE = Path(__file__).resolve().parent
SOURCE_WATCHER = HERE / "watch-status.py"


def _load_watcher():
    spec = importlib.util.spec_from_file_location("watch_status_for_install", SOURCE_WATCHER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {SOURCE_WATCHER}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def home_dir(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("HOME")
    if env:
        return Path(env).expanduser()
    return Path.home()


def user_data_dir(home: Path, explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    return home / DEFAULT_REL_DIR


def plist_path(home: Path) -> Path:
    return home / "Library" / "LaunchAgents" / PLIST_NAME


def unit_path(home: Path) -> Path:
    return home / ".config" / "systemd" / "user" / UNIT_NAME


def detect_os(flag: str) -> list[str]:
    if flag == "both":
        return ["macos", "linux"]
    if flag in ("macos", "linux"):
        return [flag]
    return ["macos"] if sys.platform == "darwin" else ["linux"]


def discover_python() -> str:
    exe = Path(sys.executable or "")
    name = exe.name.lower()
    if exe.is_file() and "python" in name:
        return str(exe)
    found = shutil.which("python3")
    if found:
        return found
    return "/usr/bin/python3"


def discover_node_dirs() -> list[str]:
    dirs: list[str] = []
    node = shutil.which("node")
    if node:
        dirs.append(str(Path(node).resolve().parent))
    for p in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        if (Path(p) / "node").exists():
            dirs.append(p)
    return dirs


def reporter_path(extra_dirs: list[str] | None = None) -> str:
    parts: list[str] = []
    seen: set[str] = set()
    for item in [*((extra_dirs or [])), *BASE_PATH.split(":"), *(os.environ.get("PATH") or "").split(":")]:
        item = (item or "").strip()
        if item and item not in seen:
            seen.add(item)
            parts.append(item)
    return ":".join(parts)


def discover_grokbot(source_root: Path, explicit: str | None, watcher) -> str | None:
    env_bin = (explicit or os.environ.get("GROK_BOT_BIN") or "").strip() or None
    found = watcher.resolve_grokbot_bin(source_root, env_bin=env_bin)
    return found


def render_plist(python: str, script: Path, urls: list[str], env: dict[str, str],
                 log: Path, workdir: Path) -> bytes:
    args = [python, str(script)]
    for url in urls:
        args.extend(["--publish", url])
    payload: dict[str, Any] = {
        "Label": LABEL,
        "RunAtLoad": True,
        "KeepAlive": True,
        # Like systemd KillMode=process: a reporter restart must not kill other
        # processes in its group (e.g. an in-flight swap of the Grok Bot window).
        "AbandonProcessGroup": True,
        "ThrottleInterval": 10,
        "ProgramArguments": args,
        "WorkingDirectory": str(workdir),
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
    }
    if env:
        payload["EnvironmentVariables"] = env
    return plistlib.dumps(payload)


def _systemd_escape(value: str) -> str:
    """Quote an Environment= value if needed."""
    if value.isascii() and all(c not in value for c in ' \t\n"\'=\\'):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_systemd(python: str, script: Path, urls: list[str], env: dict[str, str],
                   log: Path, workdir: Path) -> str:
    args = [python, str(script)]
    for url in urls:
        args.extend(["--publish", url])
    exec_start = " ".join(_systemd_escape(a) for a in args)
    lines = [
        "[Unit]",
        "Description=AIOS artifact window-status reporter",
        "Documentation=file://docs/STATUS_REPORTER.md",
        # Never stop respawning after a burst of quick exits (default limit 5/10s).
        "StartLimitIntervalSec=0",
        "",
        "[Service]",
        "Type=simple",
        f"WorkingDirectory={_systemd_escape(str(workdir))}",
        f"ExecStart={exec_start}",
        "Restart=always",
        "RestartSec=3",
        # Only stop the reporter itself on restart/stop: a Grok Bot app it swapped via
        # `grokbot launch` must not be killed with the unit's cgroup.
        "KillMode=process",
        f"StandardOutput=append:{_systemd_escape(str(log))}",
        f"StandardError=append:{_systemd_escape(str(log))}",
    ]
    for key, value in env.items():
        lines.append(f"Environment={key}={_systemd_escape(value)}")
    lines += [
        "",
        "[Install]",
        "WantedBy=default.target",
        "",
    ]
    return "\n".join(lines)


def reporter_env(grokbot: str | None, status: Path, pid: Path, token: str | None,
                 extra_path_dirs: list[str] | None = None) -> dict[str, str]:
    env = {
        "PATH": reporter_path(extra_path_dirs or discover_node_dirs()),
        "GROK_BOT_STATUS_FILE": str(status),
        "GROK_BOT_WATCH_PID": str(pid),
    }
    if grokbot:
        env["GROK_BOT_BIN"] = grokbot
    if token:
        env["ARTIFACT_STATUS_TOKEN"] = token
    return env


def write_config(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def copy_watcher(dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "watch-status.py"
    shutil.copy2(SOURCE_WATCHER, dest)
    try:
        dest.chmod(0o755)
    except OSError:
        pass
    return dest


def _try_run(argv: list[str]) -> int:
    import subprocess
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return 1
    return r.returncode


def start_macos(home: Path) -> None:
    uid = os.getuid()
    target = f"gui/{uid}/{LABEL}"
    plist = str(plist_path(home))
    _try_run(["launchctl", "bootout", target])
    rc = _try_run(["launchctl", "bootstrap", f"gui/{uid}", plist])
    if rc != 0:
        _try_run(["launchctl", "load", "-w", plist])
    _try_run(["launchctl", "enable", target])
    _try_run(["launchctl", "kickstart", "-k", target])


def stop_macos(home: Path) -> None:
    uid = os.getuid()
    target = f"gui/{uid}/{LABEL}"
    _try_run(["launchctl", "bootout", target])
    _try_run(["launchctl", "unload", "-w", str(plist_path(home))])


def start_linux() -> None:
    _try_run(["systemctl", "--user", "daemon-reload"])
    _try_run(["systemctl", "--user", "enable", "--now", UNIT_NAME])


def stop_linux() -> None:
    _try_run(["systemctl", "--user", "disable", "--now", UNIT_NAME])
    _try_run(["systemctl", "--user", "daemon-reload"])


def sibling_store_paths(home: Path) -> list[Path]:
    return [
        home / ".artifact-platform" / "store.json",
        home / ".artifact" / "store.json",
    ]


def install(args: argparse.Namespace) -> int:
    watcher = _load_watcher()
    home = home_dir(args.home)
    data_dir = user_data_dir(home, args.user_dir)
    try:
        urls = watcher.resolve_publish_urls(args.publish)
    except ValueError as e:
        sys.stderr.write(f"{e}\n")
        return 2
    if not urls:
        sys.stderr.write("install-status-reporter: --publish http://<board-host>:<api-port> is required\n")
        return 2

    source_root = HERE.parent
    grokbot = discover_grokbot(source_root, args.grokbot, watcher)
    python = discover_python()
    log = data_dir / "reporter.log"
    status = data_dir / "status.json"
    pid = data_dir / "watch.pid"
    token = (args.token or os.environ.get("ARTIFACT_STATUS_TOKEN") or "").strip() or None
    env = reporter_env(grokbot, status, pid, token)

    script = data_dir / "watch-status.py"
    targets: dict[str, Path] = {}
    oses = detect_os(args.os)
    if "macos" in oses:
        targets["macos"] = plist_path(home)
    if "linux" in oses:
        targets["linux"] = unit_path(home)

    config = {
        "publish": urls,
        "grokbot": grokbot,
        "python": python,
        "userDir": str(data_dir),
        "label": LABEL,
        "installedAt": now(),
        "tokenSet": bool(token),
    }

    if args.dry_run:
        # Print generated files; never write or start a service.
        print(f"# dry-run python={python} grokbot={grokbot or '(none; reporter will retry)'}")
        print(f"# user-dir would be {data_dir}")
        print(f"# publish {', '.join(urls)}")
        if "macos" in targets:
            print("# --- macos plist ---")
            sys.stdout.buffer.write(render_plist(python, script, urls, env, log, data_dir))
            sys.stdout.write("\n")
        if "linux" in targets:
            print("# --- linux systemd unit ---")
            sys.stdout.write(render_systemd(python, script, urls, env, log, data_dir))
        return 0

    data_dir.mkdir(parents=True, exist_ok=True)
    copy_watcher(data_dir)
    write_config(data_dir / "config.json", config)

    for kind, path in targets.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "macos":
            blob = render_plist(python, script, urls, env, log, data_dir)
            path.write_bytes(blob)
        else:
            text = render_systemd(python, script, urls, env, log, data_dir)
            path.write_text(text, encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
        print(f"wrote {path}")

    print(f"copied watcher to {script}")
    if grokbot:
        print(f"GROK_BOT_BIN={grokbot}")
    else:
        print("grokbot CLI not found at install time; reporter will retry (never starts Grok Bot)")
    print("this installer never runs grokbot launch and never starts the Grok Bot app; "
          "the reporter only swaps an already-open Grok Bot that lacks the debug port")

    if args.dry_run or args.no_start:
        print("not starting the reporter (--dry-run / --no-start)")
        return 0

    if "macos" in targets and sys.platform == "darwin":
        start_macos(home)
        print(f"loaded LaunchAgent {LABEL}")
    if "linux" in targets and sys.platform.startswith("linux"):
        start_linux()
        print(f"enabled systemd user unit {UNIT_NAME}")
    if sys.platform == "darwin" and "macos" not in targets:
        pass
    return 0


def _unit_files(home: Path, oses: list[str]) -> list[Path]:
    paths: list[Path] = []
    if "macos" in oses:
        paths.append(plist_path(home))
    if "linux" in oses:
        paths.append(unit_path(home))
    # auto already maps to the current OS; tests may pass --os both or a specific OS.
    return paths


def uninstall(args: argparse.Namespace) -> int:
    home = home_dir(args.home)
    data_dir = user_data_dir(home, args.user_dir)
    oses = detect_os(args.os)
    # Also consider the other platform file so a fake-home test (or a copied
    # checkout) can uninstall whatever was written.
    if args.os == "auto":
        oses = ["macos", "linux"]
    if not args.dry_run and not args.no_start:
        if sys.platform == "darwin":
            stop_macos(home)
        elif sys.platform.startswith("linux"):
            stop_linux()
    removed = []
    for path in _unit_files(home, oses):
        if path.exists():
            if not args.dry_run:
                path.unlink()
            removed.append(str(path))
    if args.purge and data_dir.exists() and not args.dry_run:
        # Only the status-reporter dir, never the parent folder or store.json.
        shutil.rmtree(data_dir)
        removed.append(str(data_dir))
    print("uninstalled:" if removed else "nothing to remove")
    for r in removed:
        print(f"  {r}")
    for s in sibling_store_paths(home):
        if s.exists():
            print(f"left in place: {s}")
    return 0


def show_status(args: argparse.Namespace) -> int:
    home = home_dir(args.home)
    data_dir = user_data_dir(home, args.user_dir)
    cfg = data_dir / "config.json"
    print(f"user-dir: {data_dir} {'(exists)' if data_dir.exists() else '(missing)'}")
    print(f"config:   {cfg} {'(exists)' if cfg.exists() else '(missing)'}")
    if cfg.exists():
        print(cfg.read_text(encoding="utf-8"))
    for label, path in (("plist", plist_path(home)), ("unit", unit_path(home))):
        print(f"{label}: {path} {'(exists)' if path.exists() else '(missing)'}")
    return 0


def _args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Install a login-session window-status reporter (the installer never starts Grok Bot).",
    )
    ap.add_argument("--publish", metavar="BOARD_API", action="append", default=None,
                    help="board API base or POST URL (repeatable)")
    ap.add_argument("--grokbot", metavar="PATH", default=None, help="path to grokbot CLI (not run by the installer)")
    ap.add_argument("--token", default=None, help="ARTIFACT_STATUS_TOKEN for POST /grok-status")
    ap.add_argument("--user-dir", default=None, help="override data dir (default ~/.artifact-platform/status-reporter)")
    ap.add_argument("--home", default=None, help="override home (tests)")
    ap.add_argument("--os", choices=("auto", "macos", "linux", "both"), default="auto")
    ap.add_argument("--dry-run", action="store_true", help="print or write files without starting a service")
    ap.add_argument("--no-start", action="store_true", help="write files but do not load/start the service")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--purge", action="store_true", help="with --uninstall, also remove the data dir (not store.json)")
    ap.add_argument("--status", action="store_true")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _args(sys.argv[1:] if argv is None else argv)
    if args.status and not args.uninstall:
        return show_status(args)
    if args.uninstall:
        return uninstall(args)
    return install(args)


if __name__ == "__main__":
    sys.exit(main())
