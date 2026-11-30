"""watch-status.py: heartbeat, disconnected payload, retry loop, guarded wrong-open swap.

`grokbot launch` only ever runs through maybe_relaunch_wrong_open → run_launch, and
only when the Grok Bot app is already running without the debug port.

No real grokbot: uses a missing binary and a fake grokbot script in a tmp dir.
"""
from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
WATCHER = REPO / "scripts" / "watch-status.py"
sys.path.insert(0, str(REPO / "grok-bot-mcp"))
import status_freshness as SF  # noqa: E402

FAKE = r'''#!/usr/bin/env python3
import json, os, sys, time
log = os.environ["FAKE_LOG"]
with open(log, "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
cmd = sys.argv[1]
if cmd == "launch":
    sys.exit(99)
if cmd == "status":
    print(json.dumps({"connected": os.environ.get("FAKE_CONNECTED") == "1", "port": 9222}))
elif cmd == "bots":
    print(json.dumps({"bots": [{"id": "b1", "name": "甲", "running": False, "needsInput": False, "unread": 0}]}))
elif cmd == "watch":
    print(json.dumps({"type": "working", "bot": "甲", "at": "2030-01-01T00:00:00.000Z"}), flush=True)
    time.sleep(float(os.environ.get("FAKE_WATCH_SEC", "0.3")))
'''


def free_port() -> int:
    """A loopback port with nothing listening (so the CDP probe fails fast)."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def load_watcher():
    spec = importlib.util.spec_from_file_location("watch_status_under_test", WATCHER)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


class Pure(unittest.TestCase):
    def test_launch_only_via_guarded_helper(self):
        w = load_watcher()
        self.assertNotIn("launch", w.ALLOWED_SUBCOMMANDS)
        with self.assertRaises(RuntimeError):
            w.run_json("/bin/true", ["launch"])
        with self.assertRaises(RuntimeError):
            w._check_sub(["launch"])
        src = WATCHER.read_text(encoding="utf-8")
        code = [l for l in src.splitlines() if not l.strip().startswith("#")]
        hits = [l for l in code if '"launch"' in l or "'launch'" in l]
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("[bin_, \"launch\"]", hits[0])
        # run_launch is called only from maybe_relaunch_wrong_open (+ its definition).
        callers = [l for l in code if "run_launch" in l and "def run_launch" not in l]
        self.assertTrue(all("launch or run_launch" in l or "run_launch()" in l for l in callers), callers)
        # --once path does not go near the relaunch helper.
        once = src.split("if args.once:")[1].split("stop = threading.Event()")[0]
        self.assertNotIn("relaunch", once)
        self.assertNotIn("launch", once)

    def test_missing_binary_payload(self):
        w = load_watcher()
        p = w.build_snapshot(None)
        self.assertFalse(p["connected"])
        self.assertEqual(p["reason"], "no_grokbot")
        self.assertEqual(p["bots"], [])
        self.assertIn("grokbot", p["error"])

    def test_not_attached_payload(self):
        w = load_watcher()
        p = w.build_snapshot("/fake", run=lambda *a, **k: {"connected": False, "port": 9333})
        self.assertEqual(p["reason"], "not_attached")
        self.assertEqual(p["port"], 9333)
        self.assertIn("未连接到 Grok Bot 窗口", p["error"])
        self.assertIn("继续重试", p["error"])
        # No "run this command" instruction and no stale "never launches" claim.
        self.assertNotIn("grokbot launch", p["error"])
        self.assertNotIn("平台不会自动 launch", p["error"])
        self.assertNotIn("没有 grokbot", p["error"])
        self.assertNotIn("本机", p["error"])
        r = SF.classify({**p, "heartbeatAt": w.now()})
        self.assertEqual(r["statusKind"], SF.NOT_ATTACHED)
        self.assertNotIn("本机没有 grokbot", r["statusNote"])

    def test_missing_binary_copy_names_watcher_host(self):
        w = load_watcher()
        with mock.patch.dict(os.environ, {"GROK_BOT_STATUS_HOST": "host-b"}):
            p = w.build_snapshot(None)
        self.assertIn("host-b", p["error"])
        self.assertIn("GROK_BOT_BIN", p["error"])
        self.assertIn("PATH", p["error"])
        self.assertIn("tools/node_modules/.bin/grokbot", p["error"])
        self.assertIn("不代表 Grok Bot 应用没在运行", p["error"])
        self.assertNotIn("本机没有 grokbot", p["error"])

    def test_write_status_includes_origin(self):
        w = load_watcher()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GROK_BOT_STATUS_HOST": "host-b"}):
            path = Path(d) / "s.json"
            w.write_status(w.build_snapshot(None), path, publish_url="")
            data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["origin"], "local")
        self.assertEqual(data["originHost"], "host-b")


class Resolve(unittest.TestCase):
    """resolve_grokbot_bin: GROK_BOT_BIN → <root>/tools/node_modules/.bin/grokbot → PATH."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        self.w = load_watcher()
        self.no_path = lambda name: None  # nothing on PATH

    def tearDown(self):
        self.tmp.cleanup()

    def make_tools_bin(self, symlink=False):
        bindir = self.root / "tools" / "node_modules" / ".bin"
        bindir.mkdir(parents=True)
        real = self.root / "tools" / "node_modules" / "grokbot-bridge" / "cli.js"
        real.parent.mkdir(parents=True)
        real.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        real.chmod(0o755)
        link = bindir / "grokbot"
        if symlink:
            link.symlink_to(real)
        else:
            link.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            link.chmod(0o755)
        return link

    def test_tools_bin_not_on_path_is_found(self):
        link = self.make_tools_bin()
        self.assertEqual(self.w.resolve_grokbot_bin(self.root, env_bin=None, which=self.no_path), str(link))

    def test_tools_bin_symlink_is_found(self):
        link = self.make_tools_bin(symlink=True)
        self.assertEqual(self.w.resolve_grokbot_bin(self.root, env_bin=None, which=self.no_path), str(link))

    def test_nothing_anywhere_is_none(self):
        self.assertIsNone(self.w.resolve_grokbot_bin(self.root, env_bin=None, which=self.no_path))

    def test_tools_bin_not_executable_is_skipped(self):
        link = self.make_tools_bin()
        link.chmod(0o644)
        self.assertIsNone(self.w.resolve_grokbot_bin(self.root, env_bin=None, which=self.no_path))

    def test_invalid_env_bin_falls_through_to_tools_bin(self):
        link = self.make_tools_bin()
        got = self.w.resolve_grokbot_bin(self.root, env_bin=str(self.root / "nope"), which=self.no_path)
        self.assertEqual(got, str(link))

    def test_valid_env_bin_wins(self):
        self.make_tools_bin()
        env_bin = Path(self.tmp.name) / "custom-grokbot"
        env_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        env_bin.chmod(0o755)
        self.assertEqual(self.w.resolve_grokbot_bin(self.root, env_bin=str(env_bin), which=self.no_path), str(env_bin))

    def test_path_last(self):
        on_path = Path(self.tmp.name) / "grokbot"
        on_path.write_text("#!/bin/sh\n", encoding="utf-8")
        on_path.chmod(0o755)
        which = lambda name: str(on_path) if name == "grokbot" else None  # noqa: E731
        self.assertEqual(self.w.resolve_grokbot_bin(self.root, env_bin=None, which=which), str(on_path))


class PublishUrl(unittest.TestCase):
    def test_resolution(self):
        w = load_watcher()
        f = w.resolve_publish_url
        self.assertIsNone(f(None, env={}))
        self.assertEqual(f("http://board:8870", env={}), "http://board:8870/grok-status")
        self.assertEqual(f("http://board:8870/", env={}), "http://board:8870/grok-status")
        self.assertEqual(f("http://board:8870/grok-status", env={}), "http://board:8870/grok-status")
        self.assertEqual(f("http://board:8870/grok-status/ingest", env={}), "http://board:8870/grok-status/ingest")
        self.assertEqual(f(None, env={"ARTIFACT_API": "http://b:1"}), "http://b:1/grok-status")
        self.assertEqual(f(None, env={"GROK_BOT_STATUS_PUBLISH": "http://b:1/custom"}), "http://b:1/custom")
        self.assertEqual(f("http://cli:2", env={"ARTIFACT_API": "http://b:1"}), "http://cli:2/grok-status", "--publish wins")
        with self.assertRaises(ValueError):
            f("board:8870", env={})

    def test_multi_publish_urls(self):
        w = load_watcher()
        f = w.resolve_publish_urls
        self.assertEqual(f(None, env={}), [])
        self.assertEqual(
            f(["http://board:8770", "http://board:8870"], env={}),
            ["http://board:8770/grok-status", "http://board:8870/grok-status"],
        )
        self.assertEqual(
            f("http://board:8770,http://board:8870/grok-status", env={}),
            ["http://board:8770/grok-status", "http://board:8870/grok-status"],
        )
        self.assertEqual(
            f(None, env={"ARTIFACT_API": "http://a:1,http://a:2"}),
            ["http://a:1/grok-status", "http://a:2/grok-status"],
        )
        self.assertEqual(
            f(None, env={"GROK_BOT_STATUS_PUBLISH": "http://a:1/custom,http://a:2/grok-status"}),
            ["http://a:1/custom", "http://a:2/grok-status"],
        )
        # duplicates collapse, --publish wins over env
        self.assertEqual(
            f(["http://cli:9", "http://cli:9/"], env={"ARTIFACT_API": "http://b:1"}),
            ["http://cli:9/grok-status"],
        )

    def test_write_status_publishes_each_url_and_survives_one_failure(self):
        w = load_watcher()
        hits: list[str] = []

        def fake_publish(body, url, token=None, timeout=None):
            hits.append(url)
            if "fail" in url:
                return False
            return True

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.json"
            orig = w.publish
            w.publish = fake_publish
            try:
                w.write_status(w.build_snapshot(None), path,
                               publish_url=["http://ok/grok-status", "http://fail/grok-status", "http://ok2/grok-status"])
            finally:
                w.publish = orig
            self.assertEqual(hits, ["http://ok/grok-status", "http://fail/grok-status", "http://ok2/grok-status"])
            self.assertTrue(path.is_file())

    def test_live_payload(self):
        w = load_watcher()

        def run(_b, args, timeout=0):
            return {"connected": True} if args[0] == "status" else [{"id": "1", "name": "a", "running": True}]

        p = w.build_snapshot("/fake", run=run)
        self.assertTrue(p["connected"])
        self.assertEqual(p["reason"], "live")
        self.assertEqual(p["bots"][0]["state"], "working")

    def test_write_status_stamps_heartbeat(self):
        w = load_watcher()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.json"
            w.write_status(w.build_snapshot(None), path)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("heartbeatAt", data)
            r = SF.classify(data)
            self.assertEqual(r["statusKind"], SF.NO_GROKBOT)
            self.assertTrue(r["watcherLive"])


class Process(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.status = self.d / "status.json"
        self.pid = self.d / "watch.pid"
        self.log = self.d / "fake.log"
        self.fake = self.d / "grokbot"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.fake.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, **env):
        e = dict(os.environ)
        e.update({
            "GROK_BOT_STATUS_FILE": str(self.status),
            "GROK_BOT_WATCH_PID": str(self.pid),
            "GROK_BOT_HEARTBEAT_SEC": "0.2",
            "GROK_BOT_RETRY_MIN_SEC": "0.2",
            "GROK_BOT_RETRY_MAX_SEC": "0.4",
            "FAKE_LOG": str(self.log),
            # No Grok Bot app process in tests unless a test spawns a stand-in.
            "GROK_BOT_APP_PROCESS_PATTERN": f"no-such-grok-bot-app-{uuid.uuid4().hex}",
            "GROKBOT_CDP_PORT": str(free_port()),
        })
        e.pop("GROKBOT_APP", None)
        e.update(env)
        return subprocess.Popen([sys.executable, str(WATCHER)], env=e,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def fake_app(self, token: str | None = None) -> tuple[subprocess.Popen, str]:
        """A stand-in 'Grok Bot is running' process with a unique cmdline token."""
        token = token or f"fake-grok-bot-app-{uuid.uuid4().hex}"
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", token])
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        return proc, token

    def launches(self) -> int:
        if not self.log.exists():
            return 0
        return sum(1 for c in self.log.read_text(encoding="utf-8").splitlines() if c.startswith("launch"))

    def read(self):
        return json.loads(self.status.read_text(encoding="utf-8"))

    def stop(self, p):
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=10)

    def empty_path(self):
        d = self.d / "empty-bin"
        d.mkdir(exist_ok=True)
        return str(d)

    def test_missing_grokbot_keeps_running_with_heartbeat(self):
        p = self.start(GROK_BOT_BIN=str(self.d / "does-not-exist"), PATH=self.empty_path())
        try:
            time.sleep(1.0)
            self.assertIsNone(p.poll(), "watcher must not exit when grokbot is missing")
            a = self.read()
            self.assertFalse(a["connected"])
            self.assertEqual(a["reason"], "no_grokbot")
            time.sleep(0.6)
            b = self.read()
            self.assertGreater(b["heartbeatAt"], a["heartbeatAt"], "heartbeat keeps advancing")
            self.assertEqual(SF.classify(b)["statusKind"], SF.NO_GROKBOT)
            self.assertTrue(self.pid.is_file())
        finally:
            self.stop(p)
        self.assertEqual(self.read()["reason"], "stopped")
        self.assertFalse(self.pid.exists())

    def test_not_attached_retries_and_never_launches(self):
        # App NOT running + not connected → retry status, never `launch` (would start the app).
        p = self.start(GROK_BOT_BIN=str(self.fake), FAKE_CONNECTED="0")
        try:
            time.sleep(1.5)
            self.assertIsNone(p.poll())
            data = self.read()
            self.assertEqual(data["reason"], "not_attached")
            self.assertTrue(SF.classify(data)["watcherLive"])
        finally:
            self.stop(p)
        calls = self.log.read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(sum(1 for c in calls if c.startswith("status")), 2, "retries status")
        self.assertFalse(any(c.startswith("launch") for c in calls))

    def test_connected_watch_merges_and_loops(self):
        p = self.start(GROK_BOT_BIN=str(self.fake), FAKE_CONNECTED="1", FAKE_WATCH_SEC="0.3")
        try:
            time.sleep(2.0)
            self.assertIsNone(p.poll())
            data = self.read()
            self.assertTrue(data["connected"])
            self.assertTrue(SF.classify(data)["statusConnected"])
        finally:
            self.stop(p)
        calls = self.log.read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(sum(1 for c in calls if c.startswith("watch")), 2, "watch ended → loop back to snapshot")
        self.assertFalse(any(c.startswith("launch") for c in calls))

    def test_wrong_open_swapped_once_then_cooldown(self):
        # Reporter starts with the app closed; the app (stand-in) is then opened
        # without the port → exactly one launch; the fake launch fails (exit 99) and
        # stays unattached, cooldown blocks any second launch.
        token = f"fake-grok-bot-app-{uuid.uuid4().hex}"
        p = self.start(GROK_BOT_BIN=str(self.fake), FAKE_CONNECTED="0",
                       GROK_BOT_APP_PROCESS_PATTERN=token, GROK_BOT_RELAUNCH_COOLDOWN_SEC="600")
        try:
            time.sleep(0.6)
            self.assertEqual(self.launches(), 0, "app closed: never started")
            self.fake_app(token)
            time.sleep(2.0)
            self.assertIsNone(p.poll(), "watcher survives a failed launch")
            self.assertEqual(self.read()["reason"], "not_attached")
        finally:
            self.stop(p)
        self.assertEqual(self.launches(), 1)
        calls = self.log.read_text(encoding="utf-8").splitlines()
        i = calls.index("launch")
        self.assertTrue(calls[i + 1].startswith("status"), "re-snapshot right after the swap")

    def test_app_already_open_at_reporter_start_is_not_swapped(self):
        # Reporter (re)started while Grok Bot is already open without the port:
        # leave it alone and keep reporting not_attached.
        _app, token = self.fake_app()
        time.sleep(0.2)
        p = self.start(GROK_BOT_BIN=str(self.fake), FAKE_CONNECTED="0",
                       GROK_BOT_APP_PROCESS_PATTERN=token, GROK_BOT_RELAUNCH_COOLDOWN_SEC="0")
        try:
            time.sleep(1.5)
            self.assertIsNone(p.poll())
            self.assertEqual(self.read()["reason"], "not_attached")
        finally:
            self.stop(p)
        self.assertEqual(self.launches(), 0)

    def test_relaunch_disabled_by_env(self):
        token = f"fake-grok-bot-app-{uuid.uuid4().hex}"
        p = self.start(GROK_BOT_BIN=str(self.fake), FAKE_CONNECTED="0",
                       GROK_BOT_APP_PROCESS_PATTERN=token, GROK_BOT_RELAUNCH_ENABLED="0")
        try:
            time.sleep(0.6)
            self.fake_app(token)  # opened after start: would swap if enabled
            time.sleep(1.0)
        finally:
            self.stop(p)
        self.assertEqual(self.launches(), 0)

    def test_once_never_launches_even_if_app_running(self):
        _app, token = self.fake_app()
        r = subprocess.run([sys.executable, str(WATCHER), "--once"], env={
            **os.environ, "GROK_BOT_STATUS_FILE": str(self.status), "GROK_BOT_BIN": str(self.fake),
            "FAKE_LOG": str(self.log), "FAKE_CONNECTED": "0",
            "GROK_BOT_APP_PROCESS_PATTERN": token, "GROKBOT_CDP_PORT": str(free_port())},
            capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.read()["reason"], "not_attached")
        self.assertEqual(self.launches(), 0)
        self.assertGreaterEqual(len(self.log.read_text(encoding="utf-8").splitlines()), 1)

    def test_once(self):
        r = subprocess.run([sys.executable, str(WATCHER), "--once"], env={**os.environ,
                           "GROK_BOT_STATUS_FILE": str(self.status), "GROK_BOT_BIN": str(self.d / "nope"),
                           "PATH": self.empty_path()},
                           capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.read()["reason"], "no_grokbot")


if __name__ == "__main__":
    unittest.main()


class CycleGuard(unittest.TestCase):
    """2026-11-24: one bad cycle (e.g. grokbot vanished before spawn) must not end the watcher."""

    def test_exception_in_cycle_keeps_looping_and_reports_error(self):
        W = load_watcher()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        status = Path(tmp.name) / "status.json"
        W.STATUS_FILE = status
        W.PUBLISH_URLS = []
        W.RETRY_MIN_SEC = 0.01
        W.RETRY_MAX_SEC = 0.02
        calls = {"n": 0}

        def boom(_bin):
            calls["n"] += 1
            raise OSError("grokbot disappeared")

        with mock.patch.object(W, "grokbot_bin", return_value="/x/grokbot"), \
                mock.patch.object(W, "build_snapshot", side_effect=boom):
            rc = W.watch(max_cycles=3)
        self.assertEqual(rc, 0)
        self.assertEqual(calls["n"], 3, "loop kept going after the exception")
        data = json.loads(status.read_text(encoding="utf-8"))
        self.assertEqual(data["reason"], "error")
        self.assertIn("正在重试", data["error"])
        self.assertTrue(data["heartbeatAt"])
        self.assertEqual(SF.classify(data)["statusKind"], SF.ERROR)
        self.assertTrue(SF.classify(data)["watcherLive"])


class Relaunch(unittest.TestCase):
    """maybe_relaunch_wrong_open: injected app/port/launch, fake clock; no real app."""

    NA = {"connected": False, "reason": "not_attached"}

    def setUp(self):
        self.w = load_watcher()
        self.w.RELAUNCH_COOLDOWN_SEC = 60
        self.w.RELAUNCH_MAX_ATTEMPTS = 3
        self.w.RELAUNCH_GIVE_UP_SEC = 900
        self.t = 1000.0
        self.launched: list[str] = []
        self.guard = self.w.RelaunchGuard()
        # Most tests here cover the swap itself (cooldown, limits, ...), i.e. after this
        # reporter has already seen the app closed. Deferral tests use a fresh guard.
        self.guard.seen_closed = True
        env = {k: v for k, v in os.environ.items() if k != "GROK_BOT_RELAUNCH_ENABLED"}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def go(self, payload=None, running=True, cdp=False, ok=False, bin_="/x/grokbot"):
        def launch(b):
            self.launched.append(b)
            return ok
        return self.w.maybe_relaunch_wrong_open(
            bin_, dict(payload or self.NA), self.guard,
            is_running=lambda: running, cdp_usable=lambda: cdp, launch=launch, clock=lambda: self.t)

    def test_app_not_running_never_launches(self):
        for _ in range(5):
            self.assertFalse(self.go(running=False))
            self.t += 1000
        self.assertEqual(self.launched, [])

    def test_app_running_not_connected_launches_once(self):
        self.assertTrue(self.go(running=True))
        self.assertEqual(self.launched, ["/x/grokbot"])

    def test_after_launch_connected_or_port_usable_no_more(self):
        self.assertTrue(self.go(ok=True))
        self.t += 3600
        self.assertFalse(self.go({"connected": True, "ok": True, "reason": "live"}))
        self.assertFalse(self.go(cdp=True), "debug port up → opened correctly, leave it")
        self.assertEqual(len(self.launched), 1)
        self.assertEqual(self.guard.attempts, 0, "connect reset the counter")

    def test_already_connected_never_launches(self):
        for p in ({"connected": True, "ok": True, "reason": "live"},
                  {"connected": True, "ok": False, "reason": "error"}):
            self.assertFalse(self.go(p))
        self.assertEqual(self.launched, [])

    def test_cooldown_blocks_second_launch(self):
        self.assertTrue(self.go())
        for dt in (0, 3, 10, 30, 59):
            self.t = 1000.0 + dt
            self.assertFalse(self.go(), f"no relaunch {dt}s after an attempt")
        self.assertEqual(len(self.launched), 1)
        self.t = 1000.0 + 61
        self.assertTrue(self.go())
        self.assertEqual(len(self.launched), 2)

    def test_max_attempts_then_give_up(self):
        for i in range(3):
            self.assertTrue(self.go(), i)
            self.t += 61
        # Used up: no attempts during the give-up window, even long after cooldown.
        for _ in range(10):
            self.assertFalse(self.go())
            self.t += 61
        self.assertEqual(len(self.launched), 3)
        self.t = 1000.0 + 2 * 61 + 900 + 1
        self.assertTrue(self.go(), "tries again after the give-up window")

    def test_missing_grokbot_never_launches(self):
        self.assertFalse(self.go(bin_=None))
        self.assertFalse(self.go({"connected": False, "reason": "no_grokbot"}, bin_=None))
        self.assertEqual(self.launched, [])

    def test_only_not_attached_reason(self):
        self.assertFalse(self.go({"connected": False, "reason": "error"}))
        self.assertEqual(self.launched, [])

    def test_disabled_env(self):
        with mock.patch.dict(os.environ, {"GROK_BOT_RELAUNCH_ENABLED": "0"}):
            self.assertFalse(self.go())
        self.assertEqual(self.launched, [])

    def test_launch_exception_is_contained(self):
        def boom(_b):
            raise OSError("spawn failed")
        got = self.w.maybe_relaunch_wrong_open("/x/grokbot", dict(self.NA), self.guard,
                                               is_running=lambda: True, cdp_usable=lambda: False,
                                               launch=boom, clock=lambda: self.t)
        self.assertTrue(got)
        self.assertEqual(self.guard.attempts, 1)

    def test_run_launch_timeout_and_failure_return_false(self):
        with tempfile.TemporaryDirectory() as d:
            slow = Path(d) / "grokbot"
            slow.write_text("#!/bin/sh\nsleep 5\n", encoding="utf-8")
            slow.chmod(0o755)
            self.assertFalse(self.w.run_launch(str(slow), timeout=0.3))
            bad = Path(d) / "bad"
            bad.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
            bad.chmod(0o755)
            self.assertFalse(self.w.run_launch(str(bad)))
            self.assertFalse(self.w.run_launch(str(Path(d) / "missing")))

    def test_watch_loop_swaps_then_follows(self):
        """Closed, then wrong open: same cycle launch → re-snapshot connected → follow watch."""
        w = self.w
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.STATUS_FILE = Path(tmp.name) / "status.json"
        w.PUBLISH_URLS = []
        w.RETRY_MIN_SEC = 0.01
        snaps = iter([dict(self.NA, ok=False), dict(self.NA, ok=False),
                      {"connected": True, "ok": True, "reason": "live", "bots": []}])
        running = iter([False, True])
        launched, followed = [], []
        with mock.patch.object(w, "grokbot_bin", return_value="/x/grokbot"), \
                mock.patch.object(w, "build_snapshot", side_effect=lambda b: next(snaps)), \
                mock.patch.object(w, "is_grok_bot_running", side_effect=lambda: next(running)), \
                mock.patch.object(w, "cdp_port_usable", return_value=False), \
                mock.patch.object(w, "run_launch", side_effect=lambda b: launched.append(b) or True), \
                mock.patch.object(w, "_sleep_with_heartbeat", return_value=None) as slept, \
                mock.patch.object(w, "_follow_watch", side_effect=lambda *a: followed.append(1)):
            w.watch(max_cycles=2)
        self.assertEqual(launched, ["/x/grokbot"])
        self.assertEqual(followed, [1])
        self.assertEqual(slept.call_count, 1, "only the closed cycle backed off; swap cycle did not")

    # -- already open when the reporter starts: defer until an observed close --

    def test_already_open_at_start_is_deferred_until_seen_closed(self):
        """1) first observation running+unattached → no launch, even long after cooldown;
        2) then not running → running+unattached → exactly one launch."""
        self.guard = self.w.RelaunchGuard()
        self.assertFalse(self.guard.seen_closed)
        for _ in range(6):
            self.assertFalse(self.go(running=True))
            self.t += 61 * 20  # well past cooldown and give-up
        self.assertEqual(self.launched, [], "session open at reporter start is left alone")
        self.assertEqual(self.guard.attempts, 0)
        self.assertFalse(self.go(running=False), "closed: never start it")
        self.assertTrue(self.guard.seen_closed)
        self.assertTrue(self.go(running=True), "reopened the ordinary way → swap")
        self.assertEqual(self.launched, ["/x/grokbot"])
        self.assertFalse(self.go(running=True), "cooldown still applies")
        self.assertEqual(len(self.launched), 1)

    def test_startup_closed_then_opened_swaps(self):
        """3) reporter starts with the app closed; first ordinary open swaps at once."""
        self.guard = self.w.RelaunchGuard()
        self.assertFalse(self.go(running=False))
        self.assertTrue(self.go(running=True))
        self.assertEqual(self.launched, ["/x/grokbot"])

    def test_already_open_port_usable_never_swaps(self):
        for g in (self.w.RelaunchGuard(), self.guard):
            self.guard = g
            self.assertFalse(self.go(running=True, cdp=True))
        self.assertEqual(self.launched, [])

    def test_close_seen_during_cooldown_still_counts(self):
        """A close observed while the guard is in cooldown still sets the latch."""
        self.guard = self.w.RelaunchGuard()
        self.guard.last_attempt = self.t
        self.assertFalse(self.go(running=False))
        self.assertTrue(self.guard.seen_closed)

    def test_connect_reset_keeps_latch(self):
        self.guard = self.w.RelaunchGuard()
        self.go(running=False)
        self.assertFalse(self.go({"connected": True, "ok": True, "reason": "live"}))
        self.assertTrue(self.guard.seen_closed)

    def test_watch_loop_already_open_never_launches(self):
        """Loop: app open (no port) from the first cycle on → never swapped."""
        w = self.w
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.STATUS_FILE = Path(tmp.name) / "status.json"
        w.PUBLISH_URLS = []
        w.HEARTBEAT_SEC = 0.1
        w.APP_POLL_SEC = 0.05
        w.RETRY_MIN_SEC = w.RETRY_MAX_SEC = 0.2
        w.RELAUNCH_COOLDOWN_SEC = 0
        snaps = []
        with mock.patch.object(w, "grokbot_bin", return_value="/x/grokbot"), \
                mock.patch.object(w, "build_snapshot", side_effect=lambda b: snaps.append(1) or dict(self.NA, ok=False)), \
                mock.patch.object(w, "is_grok_bot_running", return_value=True), \
                mock.patch.object(w, "cdp_port_usable", return_value=False), \
                mock.patch.object(w, "run_launch") as rl:
            stop = threading.Event()
            threading.Timer(1.0, stop.set).start()
            w.watch(stop=stop)
        rl.assert_not_called()
        self.assertLessEqual(len(snaps), 7, "full backoff each time: no 1s early-wake spin")
        data = json.loads(w.STATUS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(data["reason"], "not_attached")

    def test_watch_loop_already_open_then_quit_and_reopen_swaps_once(self):
        """Loop: open at start (deferred) → user quits → reopens → one swap at reopen."""
        w = self.w
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.STATUS_FILE = Path(tmp.name) / "status.json"
        w.PUBLISH_URLS = []
        w.HEARTBEAT_SEC = 0.1
        w.APP_POLL_SEC = 0.05
        w.RETRY_MIN_SEC = w.RETRY_MAX_SEC = 30  # a missed wake would blow the time limit
        t0 = time.monotonic()
        closed_at, reopened_at = t0 + 0.3, t0 + 0.6
        launched = []

        def running():
            t = time.monotonic()
            return not (closed_at <= t < reopened_at)
        with mock.patch.object(w, "grokbot_bin", return_value="/x/grokbot"), \
                mock.patch.object(w, "build_snapshot", side_effect=lambda b: dict(self.NA, ok=False)), \
                mock.patch.object(w, "is_grok_bot_running", side_effect=running), \
                mock.patch.object(w, "cdp_port_usable", return_value=False), \
                mock.patch.object(w, "run_launch", side_effect=lambda b: launched.append(time.monotonic()) or False):
            stop = threading.Event()
            threading.Timer(1.5, stop.set).start()
            w.watch(stop=stop)
        self.assertEqual(len(launched), 1)
        self.assertGreaterEqual(launched[0], reopened_at, "not swapped while it was the startup session")
        self.assertLess(launched[0] - reopened_at, 0.5, "swap at reopen time (early wake)")
        self.assertLess(time.monotonic() - t0, 5)

    def test_backoff_sleep_no_app_wake_for_deferred_open_session(self):
        """4) early-wake: no "app" wake for a session open since start; "cdp" still wakes."""
        w = self._sleep_setup()
        g = w.RelaunchGuard()
        t0 = time.monotonic()
        woke = w._sleep_with_heartbeat(
            threading.Event(), 0.4, dict(self.NA, ok=False), g, "/x/grokbot",
            poll_sec=0.05, is_running=lambda: True, cdp_usable=lambda: False)
        self.assertIsNone(woke)
        self.assertGreaterEqual(time.monotonic() - t0, 0.4)
        up_at = time.monotonic() + 0.2
        t0 = time.monotonic()
        woke = w._sleep_with_heartbeat(
            threading.Event(), 30, dict(self.NA, ok=False), g, "/x/grokbot",
            poll_sec=0.05, is_running=lambda: True, cdp_usable=lambda: time.monotonic() >= up_at)
        self.assertEqual(woke, "cdp")
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertFalse(g.seen_closed)

    def test_backoff_sleep_app_wake_after_close_seen_while_sleeping(self):
        """Deferred session quit and reopened within one backoff sleep → "app" wake."""
        w = self._sleep_setup()
        g = w.RelaunchGuard()
        t0 = time.monotonic()
        closed_at, reopened_at = t0 + 0.15, t0 + 0.35

        def running():
            t = time.monotonic()
            return not (closed_at <= t < reopened_at)
        woke = w._sleep_with_heartbeat(
            threading.Event(), 30, dict(self.NA, ok=False), g, "/x/grokbot",
            poll_sec=0.05, is_running=running, cdp_usable=lambda: False)
        self.assertEqual(woke, "app")
        self.assertGreaterEqual(time.monotonic(), reopened_at)
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_watch_loop_app_closed_never_launches(self):
        w = self.w
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.STATUS_FILE = Path(tmp.name) / "status.json"
        w.PUBLISH_URLS = []
        w.RETRY_MIN_SEC = w.RETRY_MAX_SEC = 0.01
        with mock.patch.object(w, "grokbot_bin", return_value="/x/grokbot"), \
                mock.patch.object(w, "build_snapshot", side_effect=lambda b: dict(self.NA, ok=False)), \
                mock.patch.object(w, "is_grok_bot_running", return_value=False), \
                mock.patch.object(w, "cdp_port_usable", return_value=False), \
                mock.patch.object(w, "run_launch") as rl:
            w.watch(max_cycles=4)
        rl.assert_not_called()

    def _sleep_setup(self):
        w = self.w
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.STATUS_FILE = Path(tmp.name) / "status.json"
        w.PUBLISH_URLS = []
        w.HEARTBEAT_SEC = 0.1
        return w

    def test_backoff_sleep_wakes_when_app_opens_without_launching(self):
        """Wrong open during backoff: wake within ~1 poll; the sleep never launches."""
        w = self._sleep_setup()
        opened_at = time.monotonic() + 0.3
        with mock.patch.object(w, "run_launch") as rl:
            t0 = time.monotonic()
            woke = w._sleep_with_heartbeat(
                threading.Event(), 30, dict(self.NA, ok=False), self.guard, "/x/grokbot",
                poll_sec=0.05, is_running=lambda: time.monotonic() >= opened_at,
                cdp_usable=lambda: False)
            took = time.monotonic() - t0
        self.assertEqual(woke, "app")
        self.assertLess(took, 1.0, "woke at open time, not after the 30s backoff")
        rl.assert_not_called()
        self.assertEqual(self.guard.attempts, 0, "launch only via maybe_relaunch next cycle")
        self.assertTrue(w.STATUS_FILE.is_file(), "heartbeats still written while waiting")

    def test_backoff_sleep_wakes_when_debug_port_comes_up(self):
        """After a swap (cooldown) the relaunched app opens its port → wake to attach."""
        w = self._sleep_setup()
        self.guard.attempts = 1
        self.guard.last_attempt = time.monotonic()
        up_at = time.monotonic() + 0.3
        t0 = time.monotonic()
        woke = w._sleep_with_heartbeat(
            threading.Event(), 30, dict(self.NA, ok=False), self.guard, "/x/grokbot",
            poll_sec=0.05, is_running=lambda: True, cdp_usable=lambda: time.monotonic() >= up_at)
        self.assertEqual(woke, "cdp")
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_backoff_sleep_full_when_app_stays_closed(self):
        w = self._sleep_setup()
        probes = []
        t0 = time.monotonic()
        woke = w._sleep_with_heartbeat(
            threading.Event(), 0.6, dict(self.NA, ok=False), self.guard, "/x/grokbot",
            poll_sec=0.05, is_running=lambda: probes.append(1) or False, cdp_usable=lambda: False)
        took = time.monotonic() - t0
        self.assertIsNone(woke)
        self.assertGreaterEqual(took, 0.6)
        self.assertLess(took, 0.6 + 0.25)
        self.assertGreater(len(probes), 3, "polled while waiting")
        self.assertLess(len(probes), 0.6 / 0.05 + 3, "no busy spin")

    def test_backoff_sleep_port_already_up_does_not_spin(self):
        """Port up but still unattached at sleep start → no instant wake (no 1s loop)."""
        w = self._sleep_setup()
        t0 = time.monotonic()
        woke = w._sleep_with_heartbeat(
            threading.Event(), 0.4, dict(self.NA, ok=False), self.guard, "/x/grokbot",
            poll_sec=0.05, is_running=lambda: True, cdp_usable=lambda: True)
        self.assertIsNone(woke)
        self.assertGreaterEqual(time.monotonic() - t0, 0.4)

    def test_backoff_sleep_no_app_wake_when_swap_not_possible(self):
        """Wake for "app" only if the next cycle would really swap (else it would spin)."""
        w = self._sleep_setup()
        cases = [(dict(self.NA), None),  # no grokbot
                 ({"connected": False, "reason": "error"}, "/x/grokbot")]
        for cache, bin_ in cases:
            woke = w._sleep_with_heartbeat(threading.Event(), 0.2, cache, self.guard, bin_,
                                           poll_sec=0.05, is_running=lambda: True,
                                           cdp_usable=lambda: False)
            self.assertIsNone(woke, (cache, bin_))
        with mock.patch.dict(os.environ, {"GROK_BOT_RELAUNCH_ENABLED": "0"}):
            self.assertIsNone(w._sleep_with_heartbeat(
                threading.Event(), 0.2, dict(self.NA), self.guard, "/x/grokbot",
                poll_sec=0.05, is_running=lambda: True, cdp_usable=lambda: False))

    def test_backoff_sleep_in_cooldown_does_not_wake_for_running_app(self):
        """Just tried a swap (cooldown): a running-but-unattached app must not wake us."""
        w = self._sleep_setup()
        self.guard.attempts = 1
        self.guard.last_attempt = time.monotonic()
        t0 = time.monotonic()
        woke = w._sleep_with_heartbeat(
            threading.Event(), 0.4, dict(self.NA, ok=False), self.guard, "/x/grokbot",
            poll_sec=0.05, is_running=lambda: True, cdp_usable=lambda: False)
        self.assertIsNone(woke)
        self.assertGreaterEqual(time.monotonic() - t0, 0.4)
        self.guard.last_attempt = None
        self.guard.give_up_until = time.monotonic() + 900
        self.assertIsNone(w._sleep_with_heartbeat(
            threading.Event(), 0.2, dict(self.NA, ok=False), self.guard, "/x/grokbot",
            poll_sec=0.05, is_running=lambda: True, cdp_usable=lambda: False), "give-up window")

    def test_backoff_sleep_stop_returns_promptly(self):
        w = self._sleep_setup()
        stop = threading.Event()
        threading.Timer(0.1, stop.set).start()
        t0 = time.monotonic()
        self.assertIsNone(w._sleep_with_heartbeat(
            stop, 30, dict(self.NA), self.guard, "/x/grokbot",
            poll_sec=0.05, is_running=lambda: False, cdp_usable=lambda: False))
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_watch_loop_app_opens_during_backoff_swaps_at_open(self):
        """App closed → backoff; it opens mid-wait → early wake → one swap; cooldown → no 2nd."""
        w = self.w
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.STATUS_FILE = Path(tmp.name) / "status.json"
        w.PUBLISH_URLS = []
        w.HEARTBEAT_SEC = 0.1
        w.APP_POLL_SEC = 0.05
        w.RETRY_MIN_SEC = w.RETRY_MAX_SEC = 30  # a missed wake would blow the time limit
        opened_at = time.monotonic() + 0.3
        launched = []
        with mock.patch.object(w, "grokbot_bin", return_value="/x/grokbot"), \
                mock.patch.object(w, "build_snapshot", side_effect=lambda b: dict(self.NA, ok=False)), \
                mock.patch.object(w, "is_grok_bot_running", side_effect=lambda: time.monotonic() >= opened_at), \
                mock.patch.object(w, "cdp_port_usable", return_value=False), \
                mock.patch.object(w, "run_launch", side_effect=lambda b: launched.append(time.monotonic()) or False):
            stop = threading.Event()
            threading.Timer(1.5, stop.set).start()
            t0 = time.monotonic()
            w.watch(stop=stop)
        self.assertEqual(len(launched), 1, "exactly one swap; cooldown blocks early-wake relaunch")
        self.assertLess(launched[0] - opened_at, 0.5, "swap happens at open time")
        self.assertLess(time.monotonic() - t0, 5)

    def test_watch_loop_app_closed_full_backoff_never_launches(self):
        w = self.w
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.STATUS_FILE = Path(tmp.name) / "status.json"
        w.PUBLISH_URLS = []
        w.HEARTBEAT_SEC = 0.1
        w.APP_POLL_SEC = 0.05
        w.RETRY_MIN_SEC = w.RETRY_MAX_SEC = 0.3
        snaps = []
        with mock.patch.object(w, "grokbot_bin", return_value="/x/grokbot"), \
                mock.patch.object(w, "build_snapshot", side_effect=lambda b: snaps.append(1) or dict(self.NA, ok=False)), \
                mock.patch.object(w, "is_grok_bot_running", return_value=False), \
                mock.patch.object(w, "cdp_port_usable", return_value=False), \
                mock.patch.object(w, "run_launch") as rl:
            stop = threading.Event()
            threading.Timer(1.0, stop.set).start()
            w.watch(stop=stop)
        rl.assert_not_called()
        self.assertLessEqual(len(snaps), 5, "closed app: normal backoff, no early wakes")

    def test_default_linux_pattern_ignores_lookalikes(self):
        import re
        pat = self.w.app_process_pattern("linux", {})
        for line in ("/exec-daemon/node idx.js --capability-manifest /etc/grok-bot/capability-manifest.json",
                     "python3 /repo/grok-bot-mcp/server.py", "node /usr/bin/grokbot watch --json",
                     "python3 scripts/watch-status.py --publish http://b:1"):
            self.assertIsNone(re.search(pat, line), line)
        for line in ("/opt/Grok Bot/grok-bot --type=renderer", "/usr/bin/grok-bot"):
            self.assertIsNotNone(re.search(pat, line), line)
        self.assertEqual(self.w.app_process_pattern("linux", {"GROK_BOT_APP_PROCESS_PATTERN": "x"}), "x")


class FakeRun:
    """Stands in for subprocess.run: answers by argv[0], records every call."""

    def __init__(self, osa=None, ps="", osa_rc=0, pgrep_out="", raise_osa=False):
        self.osa, self.ps, self.osa_rc, self.pgrep_out, self.raise_osa = osa, ps, osa_rc, pgrep_out, raise_osa
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        tool = argv[0]
        if tool == "osascript":
            if self.raise_osa:
                raise FileNotFoundError("osascript")
            out = "" if self.osa is None else ("true" if self.osa else "false")
            rc = self.osa_rc if self.osa is not None else 1
            return subprocess.CompletedProcess(argv, rc, out + "\n", "" if rc == 0 else "execution error")
        if tool == "ps":
            return subprocess.CompletedProcess(argv, 0, self.ps, "")
        if tool == "pgrep":
            return subprocess.CompletedProcess(argv, 0 if self.pgrep_out else 1, self.pgrep_out, "")
        raise AssertionError(f"unexpected command {argv}")

    def tools(self):
        return [c[0] for c in self.calls]


MAIN = "  699 /Applications/Grok Bot.app/Contents/MacOS/Grok Bot"
HELPERS = """\
  902 /Applications/Grok Bot.app/Contents/Frameworks/Grok Bot Helper (GPU).app/Contents/MacOS/Grok Bot Helper (GPU) --type=gpu-process --user-data-dir=/Users/example/Library/Application Support/Grok Bot
  905 /Applications/Grok Bot.app/Contents/Frameworks/Grok Bot Helper.app/Contents/MacOS/Grok Bot Helper --type=utility --app-path=/Applications/Grok Bot.app/Contents/Resources/app.asar
  908 /Applications/Grok Bot.app/Contents/Frameworks/Grok Bot Helper (Renderer).app/Contents/MacOS/Grok Bot Helper (Renderer) --type=renderer
  963 /Applications/Grok Bot.app/Contents/Frameworks/Electron Framework.framework/Helpers/chrome_crashpad_handler --database=/Users/example/Library/Application Support/Grok Bot/Crashpad --annotation=_productName=Grok Bot
"""
LOOKALIKES = """\
 1200 /usr/bin/open -a /Applications/Grok Bot.app --args --remote-debugging-port=9333
 1201 /usr/bin/open /Applications/Grok Bot.app/Contents/MacOS/Grok Bot
 1202 /usr/bin/python3 /Users/example/artifact/scripts/watch-status.py --publish http://b:1
 1203 node /usr/local/bin/grokbot watch --json
 1204 python3 /Users/example/grok-bot-mcp/server.py
 1205 /bin/sh -c sleep 1; /Applications/Grok Bot.app/Contents/MacOS/Grok Bot
"""


class MacDetection(unittest.TestCase):
    """macOS: osascript first, ps fallback for the MAIN executable, never pgrep."""

    def setUp(self):
        self.w = load_watcher()

    def test_osascript_true_and_false_are_honored(self):
        for answer in (True, False):
            run = FakeRun(osa=answer, ps=MAIN if not answer else "")
            self.assertIs(self.w.is_grok_bot_running("darwin", {}, run), answer)
            self.assertEqual(run.tools(), ["osascript"], "osascript answered: no ps, no pgrep")
            self.assertIn('application "Grok Bot" is running', run.calls[0][-1])

    def test_never_uses_pgrep_on_macos(self):
        for run in (FakeRun(osa=True), FakeRun(osa=None, ps=MAIN), FakeRun(raise_osa=True, ps=HELPERS)):
            self.w.is_grok_bot_running("darwin", {}, run)
            self.assertNotIn("pgrep", run.tools())

    def test_ps_fallback_main_executable_is_running(self):
        run = FakeRun(osa=None, ps=HELPERS + MAIN + "\n")
        self.assertTrue(self.w.is_grok_bot_running("darwin", {}, run))
        self.assertEqual(run.tools(), ["osascript", "ps"])
        run = FakeRun(raise_osa=True, ps=MAIN + " -psn_0_12345\n")
        self.assertTrue(self.w.is_grok_bot_running("darwin", {}, run))

    def test_ps_fallback_helper_or_crashpad_only_is_not_running(self):
        for listing in (HELPERS, HELPERS.splitlines()[1] + "\n", HELPERS.splitlines()[3] + "\n",
                        LOOKALIKES, ""):
            run = FakeRun(osa=None, ps=listing)
            self.assertFalse(self.w.is_grok_bot_running("darwin", {}, run), listing)

    def test_mac_main_in_ps_unit(self):
        f = self.w.mac_main_in_ps
        self.assertTrue(f(MAIN))
        self.assertFalse(f(MAIN, exclude_pid=699))
        self.assertFalse(f(HELPERS + LOOKALIKES))
        self.assertTrue(f("  7 /Users/example/My Apps/Grok Bot.app/Contents/MacOS/Grok Bot"))
        # GROKBOT_APP bundle: exact executable only.
        self.assertTrue(f("  8 /opt/X/Grok Bot.app/Contents/MacOS/Grok Bot", "Grok Bot", "/opt/X/Grok Bot.app"))
        self.assertFalse(f(MAIN, "Grok Bot", "/opt/X/Grok Bot.app"))

    def test_grokbot_app_env_sets_name(self):
        env = {"GROKBOT_APP": "/Applications/Grok Bot Beta.app/"}
        self.assertEqual(self.w.mac_app_bundle(env), ("Grok Bot Beta", "/Applications/Grok Bot Beta.app"))
        self.assertEqual(self.w.mac_app_bundle({}), ("Grok Bot", None))
        run = FakeRun(osa=True)
        self.assertTrue(self.w.is_grok_bot_running("darwin", env, run))
        self.assertIn('application "Grok Bot Beta" is running', run.calls[0][-1])

    def test_explicit_pattern_override_still_uses_pgrep(self):
        run = FakeRun(pgrep_out="4242\n")
        self.assertTrue(self.w.is_grok_bot_running("darwin", {"GROK_BOT_APP_PROCESS_PATTERN": "tok"}, run))
        self.assertEqual(run.calls, [["pgrep", "-f", "tok"]])

    def test_linux_unchanged_uses_pgrep(self):
        run = FakeRun(pgrep_out="")
        self.assertFalse(self.w.is_grok_bot_running("linux", {}, run))
        self.assertEqual(run.calls, [["pgrep", "-f", self.w.LINUX_APP_PATTERN]])

    def test_quit_waits_until_gone(self):
        w = self.w
        states = iter([True, True, False])
        t = [0.0]
        run = FakeRun(osa=True)
        ok = w.quit_grok_bot_app(10, env={}, run=run, is_running=lambda: next(states),
                                 clock=lambda: t[0], sleep=lambda d: t.__setitem__(0, t[0] + d))
        self.assertTrue(ok)
        script = run.calls[0][-1]
        self.assertIn('tell application "Grok Bot" to quit', script)
        self.assertIn('if application "Grok Bot" is running then', script, "quit can never start the app")

    def test_quit_times_out_when_app_stays(self):
        t = [0.0]
        ok = self.w.quit_grok_bot_app(10, env={}, run=FakeRun(osa=True), is_running=lambda: True,
                                      clock=lambda: t[0], sleep=lambda d: t.__setitem__(0, t[0] + d))
        self.assertFalse(ok)
        self.assertGreaterEqual(t[0], 10)
        self.assertLess(t[0], 11)


class MacSwapQuitFirst(unittest.TestCase):
    """Swap path on macOS: quit the open app, wait, then launch; never launch if it stays."""

    NA = Relaunch.NA
    setUp = Relaunch.setUp

    def mac(self, quit_ok=True, running=True, cdp=False, payload=None):
        self.quits: list[float] = getattr(self, "quits", [])

        def quit_app():
            self.quits.append(self.t)
            return quit_ok
        return self.w.maybe_relaunch_wrong_open(
            "/x/grokbot", dict(payload or self.NA), self.guard, is_running=lambda: running,
            cdp_usable=lambda: cdp, launch=lambda b: self.launched.append(b) or True,
            quit_app=quit_app, platform="darwin", clock=lambda: self.t)

    def test_quit_then_launch(self):
        order = []
        ok = self.w.maybe_relaunch_wrong_open(
            "/x/grokbot", dict(self.NA), self.guard, is_running=lambda: True, cdp_usable=lambda: False,
            launch=lambda b: order.append("launch") or True, quit_app=lambda: order.append("quit") or True,
            platform="darwin", clock=lambda: self.t)
        self.assertTrue(ok)
        self.assertEqual(order, ["quit", "launch"])

    def test_quit_fails_no_launch_counts_and_cools_down(self):
        self.assertTrue(self.mac(quit_ok=False))
        self.assertEqual(self.launched, [])
        self.assertEqual(self.guard.attempts, 1)
        self.t += 10
        self.assertFalse(self.mac(quit_ok=False), "inside cooldown")
        self.assertEqual(len(self.quits), 1)
        self.t += 60
        self.assertTrue(self.mac(quit_ok=True))
        self.assertEqual(self.launched, ["/x/grokbot"])

    def test_no_quit_when_swap_not_allowed(self):
        self.assertFalse(self.mac(running=False))
        self.assertFalse(self.mac(cdp=True))
        self.assertFalse(self.mac(payload={"connected": True}))
        fresh = self.w.RelaunchGuard()  # already open at reporter start
        self.guard = fresh
        self.assertFalse(self.mac())
        self.assertEqual(getattr(self, "quits", []), [])
        self.assertEqual(self.launched, [])

    def test_default_quitter_only_on_darwin(self):
        w = self.w
        with mock.patch.object(w, "quit_grok_bot_app", return_value=False) as q:
            w.maybe_relaunch_wrong_open("/x/grokbot", dict(self.NA), self.guard, is_running=lambda: True,
                                        cdp_usable=lambda: False, launch=lambda b: self.launched.append(b),
                                        platform="linux", clock=lambda: self.t)
            q.assert_not_called()
            self.t += 1000
            w.maybe_relaunch_wrong_open("/x/grokbot", dict(self.NA), self.guard, is_running=lambda: True,
                                        cdp_usable=lambda: False, launch=lambda b: self.launched.append(b),
                                        platform="darwin", clock=lambda: self.t)
            q.assert_called_once()
        self.assertEqual(len(self.launched), 1, "linux launched; darwin with failed quit did not")
