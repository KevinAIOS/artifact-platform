"""python3 -m unittest tests.test_journey_gaps_dispatch

2026-11-24 journey gaps (API side):
  - dispatch prompt: a vague first sentence is NOT told to build page://agent /
    seven roles / O-KR / tasks / demo data; a clear page intent is told to
    upsert_page + write the named content; seven roles only on explicit ask.
  - page.html compose can pass pageRef; the server says (read-only) whether that
    page exists and passes it to the prompt. The server never creates the page.
  - nothing dispatchable → GET /harnesses carries copyable installSteps for the
    wired CLIs (they run on the API host), next to the locked defaultReason.
No CLI is spawned (start_job mocked), temp store + random port, live stores untouched.
"""
from __future__ import annotations

import hashlib
import importlib.util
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

REPO = Path(__file__).resolve().parent.parent
# Isolated tree keeps the API in api/; the official tree has it at the repo root.
API = REPO / "api" if (REPO / "api" / "harness_dispatch.py").is_file() else REPO
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

import harness_dispatch as HD  # noqa: E402

LIVE = [p for p in (REPO / "store.json", REPO / "store-empty.json") if p.exists()]
_before: dict[Path, str] = {}

NONE = {"claude": None, "codex": None, "opencode": None}
CLAUDE_ONLY = {"claude": Path("/x/claude"), "codex": None, "opencode": None}


def setUpModule() -> None:  # noqa: N802
    for p in LIVE:
        _before[p] = hashlib.sha256(p.read_bytes()).hexdigest()


def tearDownModule() -> None:  # noqa: N802
    for p, h in _before.items():
        assert hashlib.sha256(p.read_bytes()).hexdigest() == h, f"{p.name} was modified by tests"


class Prompt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "store.json"
        self.store.write_text("{}")

    def tearDown(self):
        self.tmp.cleanup()

    def prompt(self, text, **kw):
        return HD.build_prompt(text, platform_dir=API, store_path=self.store, **kw)

    def test_vague_sentence_rule_is_explicit(self):
        p = self.prompt("把进展放到这块看板上")
        self.assertIn("把进展放到这块看板上", p)
        self.assertIn("不要建 page://agent", p)
        self.assertIn("不要编岗位（七岗）、目标／KR、任务或示例数据", p)
        self.assertIn("不要照搬", p)
        self.assertIn("只有用户明确要七岗目标活动看板时，才按 SKILL.md 建 page://agent", p)

    def test_clear_intent_rule_uses_upsert_page_generic_ref(self):
        p = self.prompt("做一页周报看板，把本周三件事放上去")
        self.assertIn("upsert_page", p)
        self.assertIn("page://<简短英文 slug>", p)
        self.assertIn("ontology.board=该页 reference", p)

    def test_prompt_never_tells_vague_sentence_to_build_seven_roles(self):
        p = self.prompt("把进展放到这块看板上")
        for line in p.splitlines():
            if "page://agent" in line and "七岗" in line:
                self.assertTrue("不要" in line or "只有用户明确" in line, line)

    def test_page_context(self):
        self.assertNotIn("业务页 page://", self.prompt("hi"))
        missing = self.prompt("把这一页建成任务看板", page_ref="page://weekly", page_exists=False)
        self.assertIn("page://weekly", missing)
        self.assertIn("不在店里", missing)
        self.assertIn("不要因此套用任何固定模板", missing)
        there = self.prompt("加一块", page_ref="page://weekly", page_exists=True)
        self.assertIn("说「这一页」指的就是它", there)
        self.assertNotIn("不在店里", there)

    def test_argv_builders_carry_page_context(self):
        for hid in ("codex", "claude", "opencode"):
            work = Path(self.tmp.name) / ("j-" + hid)
            with mock.patch.dict(os.environ, {"HOME": self.tmp.name}):
                argv = HD.build_argv({"id": hid, "binary": "/x/" + hid}, utterance="建这一页", job_dir=work,
                                     store_path=self.store, page_ref="page://p1", page_exists=False)
            joined = "\n".join(argv)
            self.assertIn("page://p1", joined, hid)
            self.assertIn("不要建 page://agent", joined, hid)



# 2026-11-30 (t494u): every panel dispatch carries the existing task-declaration
# convention by default — shipped in the product, no hook-standing, any user.
DECL_POINTS = (
    "任务申报",
    "class 为「任务」的 Artifact",
    "进行中 / 阻塞 / 暂停 / 完成（只用这四个）",
    "在开始、阻塞、暂停、完成时，必须当时先 query 再 upsert／attach",
    "不要事后补记",
    "阻塞写清事由，暂停写清原因",
    "窗口运行状态（在跑／等输入／空闲）只做核对，不得据此把任务标完成，也不得发明阻塞事由",
)


class TaskDeclaration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "store.json"
        self.store.write_text("{}")

    def tearDown(self):
        self.tmp.cleanup()

    def assert_decl(self, text, label=""):
        for point in DECL_POINTS:
            self.assertIn(point, text, f"{label}: {point}")

    def test_build_prompt_carries_convention_for_any_sentence(self):
        for text in ("把周报整理好发给团队", "把进展放到这块看板上", "做一页周报看板"):
            self.assert_decl(HD.build_prompt(text, platform_dir=API, store_path=self.store), text)
        self.assert_decl(HD.build_prompt("加一块", platform_dir=API, store_path=self.store,
                                         page_ref="page://p", page_exists=True), "page")

    def test_convention_is_shipped_not_host_local_and_needs_no_hook_standing(self):
        decl = HD.TASK_DECLARATION
        self.assertNotIn("/home/", decl)
        self.assertNotIn("Kevin", decl)
        self.assertIn("不用先问或运行 hook-standing", decl)
        self.assertIn("query_artifacts", decl)
        self.assertIn("upsert_artifact", decl)
        # Not a reason to invent seven roles / page://agent; vague rule still intact.
        self.assertIn("不要因此建 page://agent、七岗或示例数据", decl)
        p = HD.build_prompt("把进展放到这块看板上", platform_dir=API, store_path=self.store)
        self.assertIn("不要编岗位（七岗）、目标／KR、任务或示例数据", p)

    def test_every_argv_builder_hands_convention_to_the_assistant(self):
        for hid in ("codex", "claude", "opencode"):
            work = Path(self.tmp.name) / ("j-" + hid)
            with mock.patch.dict(os.environ, {"HOME": self.tmp.name}):
                argv = HD.build_argv({"id": hid, "binary": "/x/" + hid}, utterance="把周报整理好",
                                     job_dir=work, store_path=self.store)
            self.assert_decl(argv[-1], hid)
            if hid != "codex":
                self.assert_decl((work / "prompt.txt").read_text(encoding="utf-8"), hid + " prompt.txt")

    def test_start_job_prompt_written_for_job_carries_convention(self):
        class FakeProc:
            pid = 4242

            def wait(self):
                return 0

        seen = {}

        def fake_popen(argv, **kw):
            seen["argv"] = argv
            return FakeProc()

        before = self.store.read_bytes()
        with mock.patch.object(HD.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(HD, "_watch_job"), \
                mock.patch.dict(os.environ, {"HOME": self.tmp.name}):
            job = HD.start_job("把周报整理好", {"id": "codex", "name": "Codex", "binary": "/x/codex"},
                               store_path=self.store)
        self.assert_decl((Path(job["workDir"]) / "prompt.txt").read_text(encoding="utf-8"), "job prompt.txt")
        self.assert_decl("\n".join(seen["argv"]), "job argv")
        self.assertEqual(self.store.read_bytes(), before)

class InstallSteps(unittest.TestCase):
    def test_steps_only_when_nothing_dispatchable(self):
        none = HD.annotate_inventory({"harnesses": []}, dict(NONE))
        self.assertEqual(none["defaultReason"], HD.NO_DISPATCHABLE_MESSAGE)
        ids = [s["id"] for s in none["installSteps"]]
        self.assertEqual(ids, [h for h in HD.DISPATCH_ORDER if h in HD.WIRED_CLI_IDS])
        for s in none["installSteps"]:
            self.assertTrue(s["command"].strip())
            self.assertNotIn("--global", s["command"].replace("-g ", ""))  # no global MCP config
            self.assertNotIn("mcp add", s["command"])
        some = HD.annotate_inventory({"harnesses": [], "installSteps": ["stale"]}, dict(CLAUDE_ONLY))
        self.assertEqual(some["defaultHarness"], "claude")
        self.assertNotIn("installSteps", some)
        self.assertNotIn("defaultReason", some)


class ThrowawayApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "store.json"
        self.store.write_text(json.dumps({"version": 1, "artifacts": [], "views": [], "series": [], "pages": [
            {"id": "p-1", "name": "周报", "reference": "page://weekly", "brick": "canvas", "parts": []}]}))
        self.env = mock.patch.dict(os.environ, {"ARTIFACT_STORE": str(self.store)})
        self.env.start()
        spec = importlib.util.spec_from_file_location("artifact_api_server_jg_test", API / "server.py")
        SV = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(SV)
        HD._BIN_CACHE["bins"] = None
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), SV.Handler)
        self.port = self.httpd.server_address[1]
        self.assertNotIn(self.port, SV.RESERVED_PORTS)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.calls = []

        def fake_start(utterance, harness, **kw):
            self.calls.append(kw)
            return {"ok": True, "jobId": "hj-fake", "status": "running", "pid": 1,
                    "harness": {"id": harness["id"], "name": harness["name"]}}

        self.patches = [
            mock.patch.object(HD, "find_binaries", return_value=dict(CLAUDE_ONLY)),
            mock.patch.object(HD, "start_job", side_effect=fake_start),
            mock.patch.object(HD, "start_grok_job", side_effect=AssertionError("connector reached")),
            mock.patch.object(HD.GC, "capabilities", return_value={"gap": "test"}),
        ]
        for p in self.patches:
            p.start()
        self.before = self.store.read_bytes()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.env.stop()
        HD._BIN_CACHE["bins"] = None
        self.tmp.cleanup()

    def _req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                     headers={"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_page_ref_passed_with_existence_and_store_untouched(self):
        code, _ = self._req("POST", "/harnesses/dispatch", {"utterance": "建这一页", "pageRef": "page://agent"})
        self.assertEqual(code, 200)
        code, _ = self._req("POST", "/harnesses/dispatch", {"utterance": "加一块", "pageRef": "page://weekly"})
        self.assertEqual(code, 200)
        code, _ = self._req("POST", "/harnesses/dispatch", {"utterance": "做个板"})
        self.assertEqual(code, 200)
        pick = lambda kw: {k: kw[k] for k in ("page_ref", "page_exists") if k in kw}  # noqa: E731
        self.assertEqual(pick(self.calls[0]), {"page_ref": "page://agent", "page_exists": False})
        self.assertEqual(pick(self.calls[1]), {"page_ref": "page://weekly", "page_exists": True})
        self.assertEqual(pick(self.calls[2]), {})
        self.assertEqual(self.store.read_bytes(), self.before, "dispatch never writes the store itself")
        code, res = self._req("GET", "/pages/page%3A%2F%2Fagent")
        self.assertEqual(code, 404, "page://agent was not auto-inserted")

    def test_harnesses_install_steps_when_none(self):
        with mock.patch.object(HD, "find_binaries", return_value=dict(NONE)):
            code, inv = self._req("GET", "/harnesses?refresh=1")
        self.assertEqual(code, 200)
        self.assertIsNone(inv["defaultHarness"])
        self.assertEqual(inv["defaultReason"], HD.NO_DISPATCHABLE_MESSAGE)
        self.assertEqual([s["id"] for s in inv["installSteps"]], ["claude", "codex", "opencode"])


if __name__ == "__main__":
    unittest.main()
