"""install-status-reporter.py: login/respawn unit files; the installer never launches Grok Bot.

The watcher (not the unit file, not the installer) may swap an already-open,
unattached Grok Bot via its guarded maybe_relaunch_wrong_open → run_launch.
"""
from __future__ import annotations

import importlib.util
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
INSTALLER = REPO / "scripts" / "install-status-reporter.py"
WATCHER = REPO / "scripts" / "watch-status.py"


def load_installer():
    spec = importlib.util.spec_from_file_location("install_status_reporter_under_test", INSTALLER)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


def generated_never_launches(text: str) -> bool:
    """Generated unit/plist must not invoke `grokbot launch`."""
    if "grokbot launch" in text:
        return False
    # Program arguments / ExecStart should never pass "launch" as a token.
    for token in text.replace("=", " ").replace('"', " ").replace("'", " ").split():
        if token == "launch":
            return False
    return True


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        # A sibling store must survive uninstall.
        self.store = self.home / ".artifact-platform" / "store.json"
        self.store.parent.mkdir(parents=True)
        self.store.write_text('{"artifacts":[]}\n', encoding="utf-8")
        self.store_hash = self.store.read_bytes()
        self.fake_grokbot = Path(self.tmp.name) / "grokbot"
        self.fake_grokbot.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.fake_grokbot.chmod(0o755)
        self.mod = load_installer()

    def tearDown(self):
        self.tmp.cleanup()

    def run_install(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        e = {**os.environ, "HOME": str(self.home)}
        e.pop("ARTIFACT_API", None)
        e.pop("GROK_BOT_STATUS_PUBLISH", None)
        e.pop("ARTIFACT_STATUS_TOKEN", None)
        e.pop("GROK_BOT_BIN", None)
        if env:
            e.update(env)
        return subprocess.run(
            [sys.executable, str(INSTALLER), "--home", str(self.home), *args],
            env=e, capture_output=True, text=True, timeout=20,
        )

    def test_dry_run_stdout_no_files(self):
        r = self.run_install(
            "--dry-run", "--os", "both",
            "--publish", "http://board:8770",
            "--publish", "http://board:8870",
            "--grokbot", str(self.fake_grokbot),
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("RunAtLoad", r.stdout)
        self.assertIn("KeepAlive", r.stdout)
        self.assertIn("Restart=always", r.stdout)
        self.assertIn("com.aios.artifact-status-reporter", r.stdout)
        self.assertTrue(generated_never_launches(r.stdout))
        self.assertFalse((self.home / "Library" / "LaunchAgents").exists())
        self.assertFalse((self.home / ".config" / "systemd").exists())
        # dry-run without writing must not create the reporter dir either
        self.assertFalse((self.home / ".artifact-platform" / "status-reporter").exists())
        self.assertEqual(self.store.read_bytes(), self.store_hash)

    def test_macos_plist_keepalive_and_publish(self):
        r = self.run_install(
            "--no-start", "--os", "macos",
            "--publish", "http://board:8770",
            "--publish", "http://board:8870",
            "--grokbot", str(self.fake_grokbot),
            "--token", "tok-1",
        )
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        plist_p = self.home / "Library" / "LaunchAgents" / "com.aios.artifact-status-reporter.plist"
        self.assertTrue(plist_p.is_file())
        data = plistlib.loads(plist_p.read_bytes())
        self.assertEqual(data["Label"], "com.aios.artifact-status-reporter")
        self.assertTrue(data["RunAtLoad"])
        self.assertTrue(data["KeepAlive"])
        self.assertIs(data["AbandonProcessGroup"], True, "restart must not kill the swapped app")
        args = data["ProgramArguments"]
        self.assertIn("--publish", args)
        self.assertIn("http://board:8770/grok-status", args)
        self.assertIn("http://board:8870/grok-status", args)
        self.assertNotIn("launch", args)
        env = data["EnvironmentVariables"]
        self.assertEqual(env["GROK_BOT_BIN"], str(self.fake_grokbot))
        self.assertEqual(env["ARTIFACT_STATUS_TOKEN"], "tok-1")
        self.assertIn("GROK_BOT_STATUS_FILE", env)
        self.assertTrue(env["PATH"])
        text = plist_p.read_bytes().decode("utf-8", "replace")
        self.assertTrue(generated_never_launches(text))
        # watcher copied; log path set
        self.assertTrue((self.home / ".artifact-platform" / "status-reporter" / "watch-status.py").is_file())
        self.assertIn("reporter.log", data["StandardOutPath"])
        self.assertEqual(self.store.read_bytes(), self.store_hash)

    def test_linux_unit_restart_always(self):
        r = self.run_install(
            "--no-start", "--os", "linux",
            "--publish", "http://board:8770,http://board:8870",
            "--grokbot", str(self.fake_grokbot),
        )
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        unit = self.home / ".config" / "systemd" / "user" / "artifact-status-reporter.service"
        self.assertTrue(unit.is_file())
        text = unit.read_text(encoding="utf-8")
        self.assertIn("Restart=always", text)
        self.assertIn("RestartSec=", text)
        # 2026-11-24: never give up respawning after a burst of quick exits.
        unit_sec = text.split("[Service]")[0]
        self.assertIn("StartLimitIntervalSec=0", unit_sec)
        self.assertIn("WantedBy=default.target", text)
        # A Grok Bot the reporter swapped must not die with the unit's cgroup.
        self.assertIn("KillMode=process", text)
        self.assertIn("http://board:8770/grok-status", text)
        self.assertIn("http://board:8870/grok-status", text)
        self.assertIn(f"GROK_BOT_BIN={self.fake_grokbot}", text)
        self.assertTrue(generated_never_launches(text))
        self.assertEqual(self.store.read_bytes(), self.store_hash)

    def test_uninstall_removes_units_keeps_store(self):
        r = self.run_install(
            "--no-start", "--os", "both",
            "--publish", "http://board:8770",
            "--grokbot", str(self.fake_grokbot),
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        plist_p = self.home / "Library" / "LaunchAgents" / "com.aios.artifact-status-reporter.plist"
        unit = self.home / ".config" / "systemd" / "user" / "artifact-status-reporter.service"
        self.assertTrue(plist_p.exists())
        self.assertTrue(unit.exists())
        u = self.run_install("--uninstall", "--no-start", "--os", "both")
        self.assertEqual(u.returncode, 0, u.stderr + u.stdout)
        self.assertFalse(plist_p.exists())
        self.assertFalse(unit.exists())
        self.assertTrue(self.store.is_file())
        self.assertEqual(self.store.read_bytes(), self.store_hash)
        # data dir kept without --purge
        self.assertTrue((self.home / ".artifact-platform" / "status-reporter").exists())

    def test_uninstall_purge_still_keeps_sibling_store(self):
        self.run_install("--no-start", "--os", "linux", "--publish", "http://board:1")
        u = self.run_install("--uninstall", "--purge", "--no-start", "--os", "linux")
        self.assertEqual(u.returncode, 0, u.stderr)
        self.assertFalse((self.home / ".artifact-platform" / "status-reporter").exists())
        self.assertTrue(self.store.is_file())
        self.assertEqual(self.store.read_bytes(), self.store_hash)

    def test_missing_publish_fails(self):
        r = self.run_install("--no-start", "--os", "linux")
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.home / ".config" / "systemd" / "user" / "artifact-status-reporter.service").exists())

    def test_installer_module_does_not_call_launch(self):
        src = INSTALLER.read_text(encoding="utf-8")
        # No argv / subprocess token that would start the app (comments and
        # docstrings may describe the watcher's guarded swap; code may not run it).
        self.assertNotIn('"launch"', src)
        self.assertNotIn("'launch'", src)
        self.assertNotIn("run_launch", src)
        self.assertNotIn("maybe_relaunch", src)
        # ProgramArguments are only --publish plus the watcher; no subcommand "launch".
        mod = self.mod
        blob = mod.render_plist("/usr/bin/python3", Path("/tmp/watch-status.py"),
                                ["http://board:8770/grok-status"],
                                {"PATH": "/usr/bin"}, Path("/tmp/r.log"), Path("/tmp"))
        args = plistlib.loads(blob)["ProgramArguments"]
        self.assertNotIn("launch", args)
        unit = mod.render_systemd("/usr/bin/python3", Path("/tmp/watch-status.py"),
                                  ["http://board:8770/grok-status"],
                                  {"PATH": "/usr/bin"}, Path("/tmp/r.log"), Path("/tmp"))
        self.assertTrue(generated_never_launches(unit))
        self.assertTrue(generated_never_launches(blob.decode("utf-8", "replace")))

    def test_installer_run_never_spawns_launch(self):
        """Running install (no-start) never spawns `grokbot launch` or any app."""
        import subprocess as sp
        spawned: list = []
        real_run = sp.run

        def spy(argv, *a, **k):
            spawned.append(list(argv))
            return real_run(["true"], *a, **k)

        with mock.patch.object(sp, "run", side_effect=spy), \
                mock.patch.object(sp, "Popen", side_effect=AssertionError("no Popen")):
            rc = self.mod.main(["--home", str(self.home), "--no-start", "--os", "both",
                                "--publish", "http://board:8770", "--grokbot", str(self.fake_grokbot)])
        self.assertEqual(rc, 0)
        self.assertFalse(any("launch" in argv for argv in spawned), spawned)
        self.assertEqual(self.store.read_bytes(), self.store_hash)

    def test_relaunch_lives_in_watcher_not_unit(self):
        mod = self.mod
        w = mod._load_watcher()
        # The watcher's generic runner still refuses `launch`.
        self.assertNotIn("launch", w.ALLOWED_SUBCOMMANDS)
        with self.assertRaises(RuntimeError):
            w.run_json("/bin/true", ["launch"])
        # The guarded swap is a watcher function…
        self.assertTrue(callable(w.maybe_relaunch_wrong_open))
        self.assertTrue(callable(w.run_launch))
        # …while the generated units only start watch-status.py (+ --publish).
        blob = mod.render_plist("/usr/bin/python3", Path("/tmp/watch-status.py"),
                                ["http://board:8770/grok-status"], {"PATH": "/usr/bin"},
                                Path("/tmp/r.log"), Path("/tmp"))
        args = plistlib.loads(blob)["ProgramArguments"]
        self.assertEqual(args[:2], ["/usr/bin/python3", "/tmp/watch-status.py"])
        self.assertEqual(args[2:], ["--publish", "http://board:8770/grok-status"])
        unit = mod.render_systemd("/usr/bin/python3", Path("/tmp/watch-status.py"),
                                  ["http://board:8770/grok-status"], {"PATH": "/usr/bin"},
                                  Path("/tmp/r.log"), Path("/tmp"))
        exec_start = [l for l in unit.splitlines() if l.startswith("ExecStart=")]
        self.assertEqual(exec_start, ["ExecStart=/usr/bin/python3 /tmp/watch-status.py --publish http://board:8770/grok-status"])


if __name__ == "__main__":
    unittest.main()
