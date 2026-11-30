"""python3 -m unittest discover -s tests -p 'test_*.py'   (official artifact-platform)

Runs against the API modules at the repo root and the UI in ui/.

Locked rule (2026-11-23): an un-@ panel send goes to the FIRST harness that is
actually dispatchable on this host, in the stable inventory order
(harness_scan.HARNESS_REGISTRY → harness_dispatch.DISPATCH_ORDER). Grok Bot,
api_only harnesses and wired CLIs without a binary (Claude/Codex/OpenCode) are skipped; @name overrides only when
dispatchable; non-dispatchable @ errors clearly; nothing dispatchable → honest
failure. No real CLI is ever started: binaries are fakes, spawned argv is
/bin/true, and the throwaway API (temp store, random port) only gets GET
/harnesses and POSTs that fail at resolve time. Live stores must be untouched.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent  # repo root
API = REPO
UI = REPO / "ui"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

import harness_dispatch as HD  # noqa: E402
import harness_scan as HS  # noqa: E402

# Never written by these tests (temp stores only): any local store files inside this repo.
LIVE = [REPO / "store.json", REPO / "store-empty.json"]
_before: dict[Path, tuple] = {}

NONE = {"claude": None, "codex": None, "opencode": None}
BOTH = {"claude": Path("/x/claude"), "codex": Path("/x/codex"), "opencode": None}
CODEX_ONLY = {"claude": None, "codex": Path("/x/codex"), "opencode": None}
OPENCODE_ONLY = {"claude": None, "codex": None, "opencode": Path("/x/opencode")}
ALL_CLI = {"claude": Path("/x/claude"), "codex": Path("/x/codex"), "opencode": Path("/x/opencode")}


def _fp(p: Path) -> tuple:
    st = p.stat()
    return st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()


def setUpModule() -> None:  # noqa: N802
    for p in LIVE:
        if p.exists():
            _before[p] = _fp(p)


def tearDownModule() -> None:  # noqa: N802
    for p, fp in _before.items():
        assert _fp(p) == fp, f"{p.name} was modified by tests"


class Order(unittest.TestCase):
    def test_order_is_inventory_order_and_stable(self):
        self.assertEqual(HD.DISPATCH_ORDER, tuple(e["id"] for e in HS.HARNESS_REGISTRY))
        self.assertEqual(HD.DISPATCH_ORDER, ("claude", "codex", "cursor", "opencode", "grok-bot-box"))
        for _ in range(5):
            self.assertEqual(HD.default_harness_id(BOTH), "claude")

    def test_registry_no_longer_marks_grok_default(self):
        grok = [e for e in HS.HARNESS_REGISTRY if e["id"] == "grok-bot-box"][0]
        self.assertFalse(grok.get("default"))
        self.assertNotIn("GROK_BOT_HARNESS_URL", grok["notes"])
        self.assertNotIn("默认派发对象", grok["notes"])


class DefaultPick(unittest.TestCase):
    def test_first_dispatchable_wins(self):
        h = HD.resolve_harness(None, binaries=BOTH)
        self.assertEqual((h["id"], h["binary"], h["defaulted"]), ("claude", "/x/claude", True))

    def test_skips_missing_binary(self):
        h = HD.resolve_harness(None, binaries=CODEX_ONLY)
        self.assertEqual((h["id"], h["binary"]), ("codex", "/x/codex"))

    def test_wired_opencode_is_default_when_only_binary(self):
        h = HD.resolve_harness(None, binaries=OPENCODE_ONLY)
        self.assertEqual((h["id"], h["binary"], h["defaulted"]), ("opencode", "/x/opencode", True))

    def test_opencode_not_default_when_earlier_harness_dispatchable(self):
        self.assertEqual(HD.resolve_harness(None, binaries=ALL_CLI)["id"], "claude")

    def test_nothing_dispatchable_fails_honestly(self):
        with self.assertRaises(HD.DispatchError) as cm:
            HD.resolve_harness(None, binaries=NONE)
        msg = str(cm.exception)
        self.assertEqual(msg, HD.NO_DISPATCHABLE_MESSAGE)
        self.assertEqual(
            msg,
            "这台跑面板接口的机器上还没有可派发的助手。请先在这台机器上安装 harness，再发送。没有改发给别的助手。",
        )
        for part in ("安装 harness", "跑面板接口的机器", "没有改发给别的助手"):
            self.assertIn(part, msg)
        self.assertNotIn("Grok Bot", msg)
        self.assertNotIn("Claude Code／Codex", msg)

    def test_grok_is_not_default_and_not_dispatchable(self):
        st = {r["id"]: r for r in HD.dispatch_status(ALL_CLI)}
        self.assertFalse(st["grok-bot-box"]["dispatchable"])
        self.assertFalse(st["cursor"]["dispatchable"])
        self.assertTrue(st["opencode"]["dispatchable"])  # wired + binary
        self.assertTrue(st["claude"]["dispatchable"] and st["codex"]["dispatchable"])
        st = {r["id"]: r for r in HD.dispatch_status(BOTH)}  # opencode=None
        self.assertFalse(st["opencode"]["dispatchable"])
        self.assertIn("找不到 OpenCode 的本机 CLI", st["opencode"]["dispatchError"])
        self.assertFalse(st["grok-bot-box"]["dispatchable"])

    def test_opencode_is_wired(self):
        self.assertIn("opencode", HD.WIRED_CLI_IDS)
        self.assertNotIn("opencode", HD.UNWIRED_IDS)


class Overrides(unittest.TestCase):
    def test_at_overrides_when_dispatchable(self):
        self.assertEqual(HD.resolve_harness("@Codex", binaries=BOTH)["id"], "codex")
        self.assertEqual(HD.resolve_harness("Claude", binaries=BOTH)["id"], "claude")

    def test_non_dispatchable_at_errors_no_fallback(self):
        cases = {
            "@OpenCode": "OpenCode", "cursor": "Cursor", "@Grok Bot": "Grok Bot",
            "@Claude": "Claude",  # missing binary in CODEX_ONLY
        }
        for raw, name in cases.items():
            with self.assertRaises(HD.DispatchError, msg=raw) as cm:
                HD.resolve_harness(raw, binaries=CODEX_ONLY)
            self.assertIn(name, str(cm.exception))
        with self.assertRaises(HD.DispatchError) as cm:
            HD.resolve_harness("@OpenCode", binaries=BOTH)  # opencode=None
        self.assertIn("找不到 OpenCode 的本机 CLI", str(cm.exception))

    def test_at_opencode_with_binary_succeeds(self):
        for bins in (OPENCODE_ONLY, ALL_CLI):
            h = HD.resolve_harness("@OpenCode", binaries=bins)
            self.assertEqual((h["id"], h["binary"], h["defaulted"]), ("opencode", "/x/opencode", False))

    def test_unknown_name_errors(self):
        with self.assertRaises(HD.DispatchError):
            HD.resolve_harness("@nosuch", binaries=BOTH)


class Annotate(unittest.TestCase):
    def test_inventory_marks_dispatchable_and_default(self):
        with tempfile.TemporaryDirectory() as home:
            inv = HD.annotate_inventory(HS.scan_harnesses(home=Path(home)), CODEX_ONLY)
        self.assertEqual(inv["defaultHarness"], "codex")
        self.assertEqual(inv["defaultHarnessName"], "Codex")
        self.assertEqual(inv["dispatchOrder"], list(HD.DISPATCH_ORDER))
        rows = {h["id"]: h for h in inv["harnesses"]}
        self.assertEqual([h["id"] for h in inv["harnesses"]], list(HD.DISPATCH_ORDER))
        self.assertTrue(rows["codex"]["dispatchable"])
        for hid in ("claude", "cursor", "opencode", "grok-bot-box"):
            self.assertFalse(rows[hid]["dispatchable"], hid)
            self.assertTrue(rows[hid]["dispatchError"], hid)
        self.assertNotIn("default", rows["grok-bot-box"])
        self.assertNotIn("defaultReason", inv)

    def test_inventory_opencode_with_and_without_binary(self):
        with tempfile.TemporaryDirectory() as home:
            scan = HS.scan_harnesses(home=Path(home))
            only = HD.annotate_inventory(scan, OPENCODE_ONLY)
            both = HD.annotate_inventory(scan, BOTH)
            allc = HD.annotate_inventory(scan, ALL_CLI)
        self.assertTrue({h["id"]: h for h in only["harnesses"]}["opencode"]["dispatchable"])
        self.assertEqual(only["defaultHarness"], "opencode")
        self.assertEqual(only["defaultHarnessName"], "OpenCode")
        self.assertFalse({h["id"]: h for h in both["harnesses"]}["opencode"]["dispatchable"])
        self.assertEqual(both["defaultHarness"], "claude")
        self.assertTrue({h["id"]: h for h in allc["harnesses"]}["opencode"]["dispatchable"])
        self.assertEqual(allc["defaultHarness"], "claude")

    def test_scan_notes_say_opencode_wired(self):
        oc = [e for e in HS.HARNESS_REGISTRY if e["id"] == "opencode"][0]
        self.assertIn("已接上", oc["notes"])
        self.assertNotIn("尚未接上", oc["notes"])

    def test_none_dispatchable_has_null_default_and_reason(self):
        with tempfile.TemporaryDirectory() as home:
            inv = HD.annotate_inventory(HS.scan_harnesses(home=Path(home)), NONE)
        self.assertIsNone(inv["defaultHarness"])
        self.assertEqual(inv["defaultReason"], HD.NO_DISPATCHABLE_MESSAGE)


class DispatchSpawn(unittest.TestCase):
    """HD.dispatch with a fake binary and argv=/bin/true: nothing real runs."""

    def test_no_mention_spawns_first_dispatchable_only(self):
        with tempfile.TemporaryDirectory() as d:
            store = Path(d) / "store.json"
            store.write_text("{}")
            before = store.read_bytes()
            with mock.patch.object(HD, "start_grok_job", side_effect=AssertionError("connector reached")):
                job = HD.dispatch("hi", None, store_path=store, binaries=CODEX_ONLY,
                                  use_login_shell=False, argv=["/bin/true"])
            self.assertEqual(job["harness"]["id"], "codex")
            self.assertTrue(job["defaulted"])
            # Let the reaper thread finish writing the job file before cleanup.
            import time
            for _ in range(100):
                saved = HD.load_job(job["jobId"], store) or {}
                if saved.get("status") not in (None, "running"):
                    break
                time.sleep(0.05)
            time.sleep(0.1)
            self.assertEqual(store.read_bytes(), before)


class ThrowawayApi(unittest.TestCase):
    """api/server.Handler on 127.0.0.1:<random> with a temp store; binaries mocked."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "store.json"
        self.store.write_text(json.dumps({"version": 1, "artifacts": [], "views": [], "series": [], "pages": []}))
        self.env = mock.patch.dict(os.environ, {"ARTIFACT_STORE": str(self.store)})
        self.env.start()
        import importlib.util
        spec = importlib.util.spec_from_file_location("artifact_api_server_dd_test", API / "server.py")
        SV = importlib.util.module_from_spec(spec)  # api/server.py (grok-bot-mcp also has a server.py)
        spec.loader.exec_module(SV)
        self.SV = SV
        HD._BIN_CACHE["bins"] = None
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), SV.Handler)
        self.port = self.httpd.server_address[1]
        self.assertNotIn(self.port, SV.RESERVED_PORTS)
        self.assertNotIn(self.port, (8766, 8770, 8866, 8870, 8871))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        # Never spawn anything; never contact the connector.
        self.patches = [
            mock.patch.object(HD, "start_job", side_effect=AssertionError("would spawn a CLI")),
            mock.patch.object(HD, "start_grok_job", side_effect=AssertionError("connector reached")),
            mock.patch.object(HD.GC, "capabilities", return_value={"gap": "test"}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.env.stop()
        HD._BIN_CACHE["bins"] = None
        self.tmp.cleanup()

    def _get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as r:
            return r.status, json.loads(r.read())

    def _post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_get_harnesses_reports_first_dispatchable(self):
        with mock.patch.object(HD, "find_binaries", return_value=dict(CODEX_ONLY)):
            code, inv = self._get("/harnesses?refresh=1")
        self.assertEqual(code, 200)
        self.assertEqual(inv["defaultHarness"], "codex")
        self.assertTrue(inv["connector"]["paused"])
        self.assertNotEqual(inv["defaultHarness"], "grok-bot-box")

    def test_nothing_dispatchable_400_specific_error(self):
        with mock.patch.object(HD, "find_binaries", return_value=dict(NONE)):
            code, inv = self._get("/harnesses?refresh=1")
            self.assertIsNone(inv["defaultHarness"])
            code, res = self._post("/harnesses/dispatch", {"utterance": "hi"})
        self.assertEqual(code, 400)
        self.assertEqual(res["error"], HD.NO_DISPATCHABLE_MESSAGE)

    def test_non_dispatchable_at_400_no_fallback(self):
        for bins in (BOTH, NONE):  # opencode=None in both
            with mock.patch.object(HD, "find_binaries", return_value=dict(bins)):
                for hid in ("opencode", "cursor", "grok-bot-box"):
                    code, res = self._post("/harnesses/dispatch", {"utterance": "hi", "harnessId": hid})
                    self.assertEqual(code, 400, hid)
                    self.assertIn(HD.harness_name(hid), res["error"])

    def test_at_opencode_with_binary_is_accepted(self):
        calls = []

        def fake_start(utterance, harness, **kw):
            calls.append(harness)
            return {"ok": True, "jobId": "hj-fake", "status": "running", "harness": {
                "id": harness["id"], "name": harness["name"], "binary": harness["binary"]}}

        with mock.patch.object(HD, "find_binaries", return_value=dict(OPENCODE_ONLY)), \
                mock.patch.object(HD, "start_job", side_effect=fake_start):
            code, inv = self._get("/harnesses?refresh=1")
            self.assertEqual(inv["defaultHarness"], "opencode")
            for body in ({"utterance": "hi", "harnessId": "opencode"}, {"utterance": "@OpenCode hi"}):
                code, res = self._post("/harnesses/dispatch", body)
                self.assertEqual(code, 200, (body, res))
        self.assertGreaterEqual(len(calls), 1)
        self.assertTrue(all(h["id"] == "opencode" for h in calls))


class OpenCodeArgv(unittest.TestCase):
    """build_opencode_argv / build_argv: fake binary, temp job dir, fake HOME."""

    def test_argv_and_job_local_config(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            home = root / "home"
            home.mkdir()
            job_dir = root / "jobs" / "hj-x"
            store = root / "store.json"
            store.write_text("{}")
            plat = root / "plat"
            plat.mkdir()
            with mock.patch.dict(os.environ, {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")}):
                argv = HD.build_argv(
                    {"id": "opencode", "binary": "/x/opencode"},
                    utterance="做个板", job_dir=job_dir, store_path=store, platform_dir=plat,
                    python="/x/python3",
                )
            self.assertEqual(argv[0], "/x/opencode")
            self.assertEqual(argv[1:5], ["run", "--auto", "--format", "json"])
            self.assertNotIn("dangerously", " ".join(argv[:-1]).lower())
            prompt = HD.build_prompt("做个板", platform_dir=plat, store_path=store)
            self.assertEqual(argv[-1], prompt)
            self.assertIn("class 为「任务」的 Artifact", prompt)  # task declaration ships by default
            self.assertEqual((job_dir / "prompt.txt").read_text(encoding="utf-8"), prompt)
            cfg = json.loads((job_dir / "opencode.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["$schema"], "https://opencode.ai/config.json")
            srv = cfg["mcp"]["servers"]["artifact-platform"]
            self.assertEqual(srv["type"], "local")
            self.assertEqual(srv["command"], ["/x/python3", str(HD.MCP_SERVER.resolve())])
            self.assertEqual(srv["environment"]["ARTIFACT_STORE"], str(store.resolve()))
            self.assertIs(srv["codemode"], False)
            self.assertEqual(cfg["instructions"], [str(HD.SKILL_PATH.resolve())])
            self.assertTrue(cfg["instructions"][0].endswith("SKILL.md"))
            # Nothing written outside the job dir: not HOME, not ~/.config/opencode, not platform_dir.
            self.assertEqual(list(home.rglob("*")), [])
            self.assertFalse((home / ".config" / "opencode").exists())
            self.assertFalse((home / ".opencode").exists())
            self.assertEqual(list(plat.iterdir()), [])
            env = HD.opencode_env(job_dir, {"PATH": "/usr/bin"})
            self.assertEqual(env["OPENCODE_CONFIG"], str((job_dir / "opencode.json").resolve()))
            self.assertEqual(env["PATH"], "/usr/bin")

    def test_start_job_sets_env_and_cwd_for_opencode(self):
        seen = {}

        class FakeProc:
            pid = 4242

            def wait(self):
                return 0

        def fake_popen(argv, **kw):
            seen["argv"], seen["kw"] = argv, kw
            return FakeProc()

        with tempfile.TemporaryDirectory() as d:
            store = Path(d) / "store.json"
            store.write_text("{}")
            before = store.read_bytes()
            plat = Path(d) / "plat"
            plat.mkdir()
            with mock.patch.object(HD.subprocess, "Popen", side_effect=fake_popen), \
                    mock.patch.object(HD, "_watch_job"):
                job = HD.start_job("做个板", {"id": "opencode", "name": "OpenCode", "binary": "/x/opencode"},
                                   store_path=store, platform_dir=plat)
            work = Path(job["workDir"])
            self.assertEqual(seen["argv"][:3], ["/x/opencode", "run", "--auto"])
            env = seen["kw"]["env"]
            self.assertEqual(env["OPENCODE_CONFIG"], str((work / "opencode.json").resolve()))
            self.assertEqual(env.get("PATH"), os.environ.get("PATH"))
            self.assertEqual(seen["kw"]["cwd"], str(work))
            self.assertNotIn("stdin", seen["kw"])
            self.assertTrue((work / "opencode.json").is_file())
            self.assertTrue((work / "prompt.txt").is_file())
            self.assertEqual(list(plat.iterdir()), [])
            self.assertNotIn("OPENCODE_CONFIG", os.environ)
            self.assertEqual(store.read_bytes(), before)

    def test_this_box_opencode_matches_real_scan(self):
        bins = HD.find_binaries(use_login_shell=False)
        st = {r["id"]: r for r in HD.dispatch_status(bins)}
        self.assertEqual(st["opencode"]["dispatchable"], bool(bins.get("opencode")))
        if not bins.get("opencode"):
            self.assertNotEqual(HD.default_harness_id(bins), "opencode")


class StaticChecks(unittest.TestCase):
    def test_no_grok_harness_url_in_dispatch_or_ui(self):
        for f in (API / "harness_dispatch.py", API / "server.py", UI / "classes-empty.js", UI / "app.js"):
            self.assertNotIn("GROK_BOT_HARNESS_URL", f.read_text(encoding="utf-8"), f.name)

    def test_ui_copy_does_not_claim_fixed_default(self):
        for f in (UI / "classes-empty.js", UI / "app.js"):
            src = f.read_text(encoding="utf-8")
            for bad in ("默认交给 Grok Bot", "默认发给本面板专属的平台对接 Grok Bot", '"Grok Bot"); // 不 @',
                        "默认交给 Claude", "默认发给 Claude"):
                self.assertNotIn(bad, src, f"{f.name}: {bad}")


if __name__ == "__main__":
    unittest.main()
