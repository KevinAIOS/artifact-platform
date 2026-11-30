#!/usr/bin/env python3
"""Unit tests for harness dispatch. Never call a real paid model."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import harness_dispatch as HD  # noqa: E402


def bins(**paths: str | None) -> dict[str, Path | None]:
    out = {"codex": None, "claude": None, "opencode": None}
    for key, val in paths.items():
        out[key] = Path(val) if val else None
    return out


class ResolveHarnessTests(unittest.TestCase):
    def test_default_prefers_claude_when_both_present(self):
        got = HD.resolve_harness(
            binaries=bins(claude="/tmp/fake-claude", codex="/tmp/fake-codex")
        )
        self.assertEqual(got["id"], "claude")
        self.assertEqual(got["name"], "Claude")
        self.assertEqual(got["binary"], "/tmp/fake-claude")

    def test_default_falls_back_to_codex_if_claude_missing(self):
        got = HD.resolve_harness(binaries=bins(codex="/tmp/fake-codex"))
        self.assertEqual(got["id"], "codex")
        self.assertEqual(got["name"], "Codex")

    def test_default_errors_if_neither_present(self):
        with self.assertRaises(HD.DispatchError) as ctx:
            HD.resolve_harness(binaries=bins())
        # Locked sentence (2026-11-23): nothing dispatchable → install a harness; never re-routed.
        self.assertEqual(str(ctx.exception), HD.NO_DISPATCHABLE_MESSAGE)
        self.assertIn("没有改发给别的助手", str(ctx.exception))

    def test_mention_codex_even_when_claude_present(self):
        got = HD.resolve_harness(
            "@Codex",
            binaries=bins(claude="/tmp/fake-claude", codex="/tmp/fake-codex"),
        )
        self.assertEqual(got["id"], "codex")

    def test_mention_claude(self):
        got = HD.resolve_harness(
            "claude",
            binaries=bins(claude="/tmp/fake-claude", codex="/tmp/fake-codex"),
        )
        self.assertEqual(got["id"], "claude")

    def test_mention_undispatchable_does_not_fallback(self):
        with self.assertRaises(HD.DispatchError) as ctx:
            HD.resolve_harness(
                "@Cursor",
                binaries=bins(claude="/tmp/fake-claude", codex="/tmp/fake-codex"),
            )
        msg = str(ctx.exception)
        self.assertIn("Cursor", msg)
        self.assertIn("api_only", msg)
        # Must not silently switch to Claude/Codex
        self.assertNotIn("已改用", msg)

    def test_mention_opencode_wired_when_binary_found(self):
        # OpenCode is wired (job-local opencode.json); dispatchable iff the CLI exists.
        got = HD.resolve_harness(
            "opencode",
            binaries=bins(claude="/tmp/fake-claude", opencode="/tmp/fake-opencode"),
        )
        self.assertEqual(got["id"], "opencode")

    def test_mention_opencode_missing_errors_clearly(self):
        with self.assertRaises(HD.DispatchError) as ctx:
            HD.resolve_harness("@OpenCode", binaries=bins(claude="/tmp/fake-claude"))
        self.assertIn("OpenCode", str(ctx.exception))
        self.assertNotIn("已改用", str(ctx.exception))

    def test_mention_claude_missing_does_not_fallback(self):
        with self.assertRaises(HD.DispatchError) as ctx:
            HD.resolve_harness("@Claude", binaries=bins(codex="/tmp/fake-codex"))
        self.assertIn("Claude", str(ctx.exception))
        self.assertIn("找不到", str(ctx.exception))

    def test_unknown_harness_errors(self):
        with self.assertRaises(HD.DispatchError) as ctx:
            HD.resolve_harness("not-a-harness", binaries=bins(claude="/tmp/fake-claude"))
        self.assertIn("不认识", str(ctx.exception))


class ArgvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = self.root / "store.json"
        self.store.write_text('{"version":1,"artifacts":[],"views":[],"series":[]}\n')
        self.job = self.root / "job"
        self.job.mkdir()
        self.plat = ROOT
        self.mcp = ROOT / "mcp" / "server.py"

    def tearDown(self):
        self.tmp.cleanup()

    def test_codex_argv_injects_mcp_and_store_without_config_toml(self):
        argv = HD.build_codex_argv(
            binary="/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
            utterance="给增长账号加一个任务看板",
            job_dir=self.job,
            store_path=self.store,
            platform_dir=self.plat,
            mcp_server=self.mcp,
            python="python3",
        )
        joined = " ".join(argv)
        self.assertEqual(argv[0].endswith("codex"), True)
        self.assertIn("exec", argv)
        self.assertIn("--skip-git-repo-check", argv)
        self.assertIn("--json", argv)
        self.assertIn("-o", argv)
        self.assertIn(str((self.job / "last.txt").resolve()), argv or [str(self.job / "last.txt")])
        # path may not be resolve-equal if job wasn't resolved; check suffix
        self.assertTrue(any(a.endswith("last.txt") for a in argv))
        self.assertIn("-C", argv)
        self.assertIn(str(self.plat), argv)
        self.assertIn("--add-dir", argv)
        self.assertIn(str(self.store.parent.resolve()), argv)
        self.assertIn("--approve-for-me", argv)
        self.assertNotIn("-s", argv)
        self.assertNotIn("workspace-write", argv)
        self.assertIn("mcp_servers.artifact-platform.command=\"python3\"", joined)
        self.assertIn(str(self.mcp.resolve()), joined)
        self.assertIn(
            "mcp_servers.artifact-platform.env.ARTIFACT_STORE=" + json.dumps(str(self.store.resolve())),
            # TOML string uses escaped quotes, compare more loosely:
            joined.replace('\\"', '"') if False else joined,
        )
        self.assertIn(str(self.store.resolve()), joined)
        self.assertIn("default_tools_approval_mode", joined)
        self.assertIn("给增长账号加一个任务看板", joined)
        self.assertIn("upsert_view", joined)
        self.assertNotIn("config.toml", joined)
        self.assertNotIn("--profile", argv)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", argv)
        # -c is key=value, not a file path
        dash_c_vals = [argv[i + 1] for i, a in enumerate(argv) if a == "-c"]
        self.assertTrue(dash_c_vals)
        for val in dash_c_vals:
            self.assertIn("=", val)
            self.assertFalse(val.endswith("config.toml"))

    def test_claude_argv_uses_job_mcp_json_and_auto_permissions(self):
        argv = HD.build_claude_argv(
            binary="/tmp/fake-claude",
            utterance="给增长账号加一个任务看板",
            job_dir=self.job,
            store_path=self.store,
            platform_dir=self.plat,
            mcp_server=self.mcp,
            python="python3",
        )
        joined = " ".join(argv)
        self.assertEqual(argv[0], "/tmp/fake-claude")
        self.assertNotIn("--bg", argv)
        self.assertNotIn("-p", argv)
        self.assertNotIn("--print", argv)
        self.assertNotIn("--session-id", argv)
        self.assertIn("--", argv)
        self.assertEqual(argv[-1].count("给增长账号加一个任务看板"), 1)
        self.assertEqual(argv[argv.index("--") + 1], argv[-1])
        self.assertIn("--mcp-config", argv)
        mcp_json = self.job / "mcp.json"
        self.assertTrue(mcp_json.is_file())
        self.assertIn(str(mcp_json), argv)
        cfg = json.loads(mcp_json.read_text(encoding="utf-8"))
        server = cfg["mcpServers"]["artifact-platform"]
        self.assertEqual(server["command"], "python3")
        self.assertEqual(server["args"], [str(self.mcp.resolve())])
        self.assertEqual(server["env"]["ARTIFACT_STORE"], str(self.store.resolve()))
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("--permission-mode", argv)
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "auto")
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertNotIn("bypassPermissions", joined)
        self.assertIn("--allowedTools", argv)
        self.assertIn("mcp__artifact-platform__upsert_view", argv)
        self.assertIn("给增长账号加一个任务看板", joined)
        self.assertTrue((self.job / "prompt.txt").is_file())
        self.assertIn("给增长账号加一个任务看板", (self.job / "prompt.txt").read_text(encoding="utf-8"))
        self.assertNotIn("config.toml", joined)


    @mock.patch.object(HD, "claude_desktop_available", return_value=True)
    def test_interactive_claude_opens_window_instead_of_popen(self, _desk):
        seen = {}

        def fake_open(*, argv, cwd, job_dir):
            seen["argv"] = argv
            seen["cwd"] = Path(cwd)
            seen["job_dir"] = Path(job_dir)
            prompt = HD.prompt_for_claude_window(argv, job_dir)
            seen["url"] = HD.build_claude_desktop_code_url(prompt=prompt, folder=cwd)
            return True, "opened"

        window_plat = self.root / "plat"
        window_plat.mkdir()
        real_mcp = (self.plat / ".mcp.json").read_bytes() if (self.plat / ".mcp.json").exists() else None
        job = HD.start_job(
            "只回复：派发成功",
            {"id": "claude", "name": "Claude Code", "binary": "/tmp/fake-claude"},
            store_path=self.store,
            argv=HD.build_claude_argv(
                binary="/tmp/fake-claude",
                utterance="只回复：派发成功",
                job_dir=self.job,
                store_path=self.store,
                platform_dir=self.plat,
                mcp_server=self.mcp,
                python="python3",
            ),
            # Temp folder for the window's project .mcp.json: never rewrite the
            # real checkout's .mcp.json (self.plat is the live platform dir).
            platform_dir=window_plat,
            window_opener=fake_open,
        )
        self.assertEqual(job["status"], "done")
        self.assertTrue(job.get("windowOpened"))
        self.assertIn("你现在的 Claude 窗口", job.get("message") or "")
        self.assertNotIn("--bg", seen["argv"])
        from urllib.parse import unquote
        self.assertIn("claude://code/new?", seen["url"])
        self.assertIn("folder=", seen["url"])
        self.assertIn("只回复", unquote(seen["url"]))
        self.assertTrue((window_plat / ".mcp.json").is_file())
        self.assertEqual(seen["cwd"], window_plat)
        now_mcp = (self.plat / ".mcp.json").read_bytes() if (self.plat / ".mcp.json").exists() else None
        self.assertEqual(now_mcp, real_mcp, "the real checkout's .mcp.json must not be rewritten")

    def test_desktop_code_url_uses_code_new_and_folder(self):
        url = HD.build_claude_desktop_code_url(
            prompt="帮我看看这个类有哪些界面",
            folder="/tmp/example-artifact-platform",
        )
        self.assertTrue(url.startswith("claude://code/new?"))
        self.assertIn("folder=", url)
        self.assertIn("artifact-platform", url)
        self.assertIn("q=", url)
        self.assertNotIn("Terminal", url)


class BgIdTests(unittest.TestCase):

    def test_parse_bg_short_id(self):
        text = "backgrounded · e079c1dc (idle — send a prompt to start)"
        self.assertEqual(HD.parse_bg_short_id(text), "e079c1dc")
        self.assertIsNone(HD.parse_bg_short_id("nothing"))

    def test_blocked_idle_is_waiting_not_done(self):
        item = {"sessionId": "e079c1dc-750b-4f17-a9ac-685bcfec31fc", "status": "idle", "state": "blocked"}
        self.assertTrue(HD.claude_agent_waiting_for_prompt(item))
        self.assertFalse(HD.claude_agent_is_done(item))
        item2 = {"sessionId": "e079c1dc-750b-4f17-a9ac-685bcfec31fc", "status": "idle"}
        self.assertFalse(HD.claude_agent_waiting_for_prompt(item2))
        self.assertTrue(HD.claude_agent_is_done(item2))


class JobLifecycleTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = self.root / "platform.json"
        self.store.write_text('{"version":1,"artifacts":[],"views":[],"series":[]}\n')
        # Generic job lifecycle: a non-claude CLI so argv is spawned as given
        # (the claude path adds `-p` off macOS — see test_linux_claude_falls_back_to_print).
        self.harness = {"id": "codex", "name": "Codex", "binary": "/tmp/fake-codex"}

    def tearDown(self):
        self.tmp.cleanup()

    @mock.patch.object(HD, "claude_desktop_available", return_value=False)
    def test_linux_claude_falls_back_to_print(self, _desk):
        seen = {}

        class FakeProc:
            pid = 4242
            returncode = 0

            def __init__(self, argv, **kw):
                seen["argv"] = list(argv)

            def wait(self, timeout=None):
                return 0

            def poll(self):
                return 0

            def communicate(self, *a, **k):
                return ("", "")

        with mock.patch.object(HD.subprocess, "Popen", FakeProc):
            HD.start_job(
                "只回复：派发成功",
                {"id": "claude", "name": "Claude", "binary": "/tmp/fake-claude"},
                store_path=self.store,
                argv=["/tmp/fake-claude", "--", "只回复：派发成功"],
            )
            time.sleep(0.3)
        self.assertEqual(seen["argv"][:2], ["/tmp/fake-claude", "-p"])
        self.assertFalse(HD.claude_desktop_available())

    def _wait(self, job_id: str, timeout: float = 8.0) -> dict:
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = HD.load_job(job_id, self.store)
            if last and last.get("status") in ("done", "error"):
                return last
            time.sleep(0.05)
        self.fail(f"job {job_id} did not finish: {last}")

    def test_fake_command_writes_last_txt_and_reaches_done(self):
        def factory(work: Path):
            last = work / "last.txt"
            code = (
                "from pathlib import Path\n"
                f"Path({str(last)!r}).write_text('已写回「测试对象」art://test\\n', encoding='utf-8')\n"
            )
            return [sys.executable, "-c", code]

        job = HD.start_job(
            "把测试对象建成 Artifact",
            self.harness,
            store_path=self.store,
            argv_factory=factory,
        )
        self.assertEqual(job["status"], "running")
        self.assertTrue(job.get("jobId"))
        job_path = HD.job_json_path(job["jobId"], self.store)
        self.assertTrue(job_path.is_file())
        # Jobs live under the store's parent dir, not ~/.codex
        self.assertEqual(job_path.parent, self.store.parent / "harness-jobs")

        finished = self._wait(job["jobId"])
        self.assertEqual(finished["status"], "done")
        self.assertIn("测试对象", finished.get("message") or "")
        self.assertIsNotNone(finished.get("endedAt"))
        public = HD.public_job(finished)
        self.assertTrue(public["ok"])
        self.assertEqual(public["status"], "done")
        self.assertIn("测试对象", public["message"])

    def test_fake_command_nonzero_exit_is_error(self):
        job = HD.start_job(
            "这会失败",
            self.harness,
            store_path=self.store,
            argv=[sys.executable, "-c", "import sys; sys.exit(2)"],
        )
        finished = self._wait(job["jobId"])
        self.assertEqual(finished["status"], "error")
        self.assertIn("2", finished.get("error") or "")
        public = HD.public_job(finished)
        self.assertFalse(public["ok"])

    @mock.patch.object(HD, "claude_desktop_available", return_value=False)
    def test_print_job_still_feeds_prompt_on_stdin(self, _desk):
        def factory(work: Path):
            last = work / "last.txt"
            code = (
                "import sys\n"
                "from pathlib import Path\n"
                "text = sys.stdin.read()\n"
                "Path(%r).write_text('stdin:' + text, encoding='utf-8')\n"
            ) % str(last)
            # start_job looks for -p anywhere in argv to decide stdin.
            return [sys.executable, "-c", code, "-p"]

        job = HD.start_job(
            "帮我删掉增长任务看板",
            {"id": "claude", "name": "Claude", "binary": "/tmp/fake-claude"},
            store_path=self.store,
            argv_factory=factory,
        )
        finished = self._wait(job["jobId"])
        self.assertEqual(finished["status"], "done", finished)
        msg = finished.get("message") or ""
        self.assertIn("stdin:", msg)
        self.assertIn("帮我删掉增长任务看板", msg)

    def test_finish_claude_bg_opens_desktop(self):
        sid = "11111111-1111-1111-1111-111111111111"
        calls = []

        def runner(argv, **kwargs):
            calls.append(list(argv))
            class P:
                def __init__(self, returncode, stdout, stderr=""):
                    self.returncode = returncode
                    self.stdout = stdout
                    self.stderr = stderr
            if len(argv) >= 2 and argv[1] == "agents":
                return P(0, json.dumps([{
                    "sessionId": sid,
                    "status": "idle",
                    "kind": "background",
                }]))
            if len(argv) >= 2 and argv[1] == "stop":
                return P(0, "stopped")
            if "--desktop" in argv:
                self.assertEqual(argv[argv.index("--resume") + 1], sid)
                return P(0, "Opening session in Claude Desktop")
            if len(argv) >= 2 and argv[1] == "logs":
                return P(0, "已写回「测试看板」view://x")
            return P(1, "", "unexpected")

        job = {
            "jobId": "hj-test",
            "ok": True,
            "argv": ["/tmp/fake-claude", "--bg", "--session-id", sid, "hello"],
            "status": "running",
        }
        work = self.root / "work"
        work.mkdir()
        (work / "session-id.txt").write_text(sid)
        log = self.root / "job.log"
        log.write_text("backgrounded · 11111111 (idle — send a prompt to start)\n")
        finished = HD.finish_claude_bg_job(
            job,
            self.store,
            work,
            log,
            cwd=self.root,
            runner=runner,
            sleeper=lambda _s: None,
            timeout_sec=1,
        )
        self.assertEqual(finished["status"], "done")
        self.assertTrue(finished.get("desktopOpened"))
        self.assertIn("桌面端", finished.get("message") or "")
        self.assertTrue(any("--desktop" in c for c in calls))
        self.assertTrue(any(c[1] == "stop" for c in calls if len(c) > 1))

    def test_start_job_does_not_write_codex_config(self):
        home = self.root / "home"
        home.mkdir()
        dummy = home / ".codex"
        dummy.mkdir()
        config = dummy / "config.toml"
        # Do not create config.toml; assert it stays absent.
        env = os.environ.copy()
        env["HOME"] = str(home)
        job = HD.start_job(
            "只跑假命令",
            self.harness,
            store_path=self.store,
            argv=[sys.executable, "-c", "print('ok')"],
            env=env,
        )
        self._wait(job["jobId"])
        self.assertFalse(config.exists())
        self.assertEqual(list(dummy.iterdir()), [])


class NormalizeTests(unittest.TestCase):
    def test_aliases(self):
        self.assertEqual(HD.normalize_harness_id("@Claude"), "claude")
        self.assertEqual(HD.normalize_harness_id("Codex"), "codex")
        self.assertEqual(HD.normalize_harness_id("claude-code"), "claude")
        self.assertEqual(HD.normalize_harness_id("Grok Bot"), "grok-bot-box")


if __name__ == "__main__":
    unittest.main()
