"""scripts/install.sh end-to-end on a temp HOME/--prefix and non-live ports.

Never uses 8766/8770/8866/8870/8871. Every process started here is stopped in
tearDown via `install.sh --uninstall` (pid files under <prefix>/.artifact-platform/run/).
"""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO / "scripts" / "install.sh"
LIVE_PORTS = {8766, 8770, 8866, 8870, 8871}


def load_mod():
    spec = importlib.util.spec_from_file_location("install_platform_under_test", REPO / "scripts" / "install_platform.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


def free(port: int) -> bool:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def pick_ui_port() -> int:
    # UI port X, API port X+4 (the UI's own default mapping), both free, none live.
    for x in range(18766, 19766, 10):
        if x in LIVE_PORTS or x + 4 in LIVE_PORTS:
            continue
        if free(x) and free(x + 4):
            return x
    raise unittest.SkipTest("no free test port pair")


def get(url: str):
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status, r.read()
    except Exception:
        return None, b""


class InstallE2E(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve() / "home"
        self.home.mkdir()
        self.ui = pick_ui_port()
        self.api = self.ui + 4
        self.data = self.home / ".artifact-platform"
        self.store = self.data / "store.json"
        self.env = {k: v for k, v in os.environ.items() if k != "ARTIFACT_STORE"}
        self.env["HOME"] = str(self.home)
        self.env["ARTIFACT_INSTALL_HEALTH_TIMEOUT"] = "20"

    def tearDown(self):
        self.run_install("--uninstall")
        self.tmp.cleanup()

    def run_install(self, *extra: str, env: dict | None = None) -> subprocess.CompletedProcess:
        argv = ["bash", str(INSTALL_SH), "--prefix", str(self.home), "--ui-port", str(self.ui),
                "--api-port", str(self.api), "--service", "background", *extra]
        return subprocess.run(argv, capture_output=True, text=True, env=env or self.env, timeout=120)

    def test_install_reinstall_uninstall(self):
        # Pre-existing assistant configs with other servers must be kept.
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "k": 1}))
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "config.toml").write_text('[mcp_servers.other]\ncommand = "x"\n\n[profile]\nmodel = "m"\n')

        r = self.run_install("--no-reporter")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.data.is_dir())
        self.assertEqual(json.loads(self.store.read_text()), json.loads((REPO / "examples" / "empty-store.json").read_text()))

        code, body = get(f"http://127.0.0.1:{self.api}/health")
        self.assertEqual(code, 200)
        health = json.loads(body)
        self.assertEqual(health["service"], "artifact-platform")
        self.assertEqual(Path(health["store"]).resolve(), self.store.resolve())
        code, _ = get(f"http://127.0.0.1:{self.ui}/")
        self.assertEqual(code, 200)
        self.assertIn(f"http://127.0.0.1:{self.ui}/", r.stdout)

        claude = json.loads((self.home / ".claude.json").read_text())
        self.assertIn("other", claude["mcpServers"])
        self.assertEqual(claude["k"], 1)
        ap = claude["mcpServers"]["artifact-platform"]
        self.assertEqual(ap["args"], [str(REPO / "mcp" / "server.py")])
        self.assertEqual(ap["env"]["ARTIFACT_STORE"], str(self.store))
        codex = (self.home / ".codex" / "config.toml").read_text()
        self.assertIn("[mcp_servers.other]", codex)
        self.assertIn('model = "m"', codex)
        self.assertEqual(codex.count("[mcp_servers.artifact-platform]"), 1)
        for d in (self.home / ".claude" / "skills" / "artifact-platform", self.home / ".agents" / "skills" / "artifact-platform"):
            self.assertTrue((d / "SKILL.md").is_file())
            self.assertTrue((d / "harness" / "INSTALL.md").is_file())

        # Existing store is never overwritten; re-run is a no-op success with services left running.
        sentinel = '{"version":1,"artifacts":[{"name":"SENTINEL-do-not-touch"}],"views":[],"series":[],"pages":[]}\n'
        self.store.write_text(sentinel)
        api_pid = json.loads((self.data / "run" / "api.pid").read_text())["pid"]
        r2 = self.run_install("--no-reporter")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertEqual(self.store.read_text(), sentinel)
        self.assertIn("kept existing", r2.stdout)
        self.assertIn("already running", r2.stdout)
        self.assertEqual(json.loads((self.data / "run" / "api.pid").read_text())["pid"], api_pid)
        self.assertEqual((self.home / ".codex" / "config.toml").read_text().count("[mcp_servers.artifact-platform]"), 1)

        # Uninstall stops our processes and keeps the store.
        r3 = self.run_install("--uninstall")
        self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
        self.assertEqual(get(f"http://127.0.0.1:{self.api}/health")[0], None)
        self.assertEqual(get(f"http://127.0.0.1:{self.ui}/")[0], None)
        self.assertEqual(self.store.read_text(), sentinel)

    def test_foreign_process_on_port_is_left_alone(self):
        squatter = socket.socket()
        squatter.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        squatter.bind(("127.0.0.1", self.api))
        squatter.listen(5)
        try:
            r = self.run_install("--no-reporter", "--no-mcp", "--no-skill")
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            self.assertIn(f"port {self.api}", r.stderr)
            self.assertIn("in use by another process", r.stderr)
            self.assertFalse((self.data / "run" / "api.pid").exists())
            self.assertFalse((self.data / "run" / "ui.pid").exists())
            # still ours to accept on: nothing killed or closed it
            c = socket.create_connection(("127.0.0.1", self.api), timeout=2)
            c.close()
        finally:
            squatter.close()

    def test_reporter_only_when_grokbot_present_and_never_launches(self):
        bindir = Path(self.tmp.name) / "bin"
        bindir.mkdir()
        marker = Path(self.tmp.name) / "grokbot-called"
        gb = bindir / "grokbot"
        gb.write_text(f'#!/bin/sh\necho "$@" >> "{marker}"\nexit 0\n')
        gb.chmod(0o755)
        env = dict(self.env)
        env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
        r = self.run_install("--no-start", "--no-mcp", "--no-skill", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("status reporter installed", r.stdout)
        cfg = json.loads((self.data / "status-reporter" / "config.json").read_text())
        self.assertIn(f"http://127.0.0.1:{self.api}", json.dumps(cfg))
        calls = marker.read_text() if marker.exists() else ""
        self.assertNotIn("launch", calls)

        env["PATH"] = "/usr/bin:/bin"
        r = self.run_install("--no-start", "--no-mcp", "--no-skill", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Grok Bot not found", r.stdout)


class Units(unittest.TestCase):
    def test_codex_merge_replaces_only_our_table(self):
        mod = load_mod()
        old = ('a = 1\n[mcp_servers.artifact-platform]\ncommand = "old"\n'
               '[mcp_servers.artifact-platform.env]\nX = "1"\n[mcp_servers.z]\ncommand = "z"\n')
        new = mod.merge_codex_toml(old, '[mcp_servers.artifact-platform]\ncommand = "new"\n')
        self.assertIn('command = "new"', new)
        self.assertNotIn('"old"', new)
        self.assertNotIn('X = "1"', new)
        self.assertIn("[mcp_servers.z]", new)
        self.assertTrue(new.startswith("a = 1\n"))

    def test_port_defaults_follow_ui_rule(self):
        mod = load_mod()
        self.assertEqual(mod.resolve_ports(None, None), (8770, 8766))
        self.assertEqual(mod.resolve_ports(None, 18766), (18770, 18766))
        self.assertEqual(mod.resolve_ports(18770, None), (18770, 18766))

    def test_reserved_ports_refused(self):
        mod = load_mod()
        lay = mod.Layout(Path(tempfile.gettempdir()), 8870, 8866)
        with self.assertRaises(mod.InstallError) as cm:
            mod.preflight_ports(lay)
        self.assertEqual(cm.exception.code, mod.EXIT_PORT)


if __name__ == "__main__":
    unittest.main()
