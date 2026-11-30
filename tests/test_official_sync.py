"""python3 -m unittest discover -s tests -p 'test_*.py'

Official artifact-platform:
  * store.py resolve_store_path: explicit → $ARTIFACT_STORE →
    ~/.artifact-platform/store.json, never a PRODUCT_STORE constant;
    mcp/ resolves through the same store.py.
  * server.py defaults to port 8770 and serves the general board endpoints
    (/lamps, /work-items, /reviews, /structure, /grok-status).
  * no `grokbot launch`, Grok Bot connector stays paused.
Temp stores + 127.0.0.1:<ephemeral> only; never 8766/8770/8866/8870/8871; nothing spawned
except node for the lamp rule.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import harness_dispatch as HD  # noqa: E402
import store as S  # noqa: E402

LIVE_PORTS = (8766, 8770, 8866, 8870, 8871)


def _load_server(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class StoreResolution(unittest.TestCase):
    def test_official_resolution_order(self):
        with tempfile.TemporaryDirectory() as t:
            explicit = Path(t) / "x.json"
            with mock.patch.dict(os.environ, {"ARTIFACT_STORE": str(Path(t) / "env.json")}):
                self.assertEqual(S.resolve_store_path(explicit), explicit.resolve())
                self.assertEqual(S.resolve_store_path(), (Path(t) / "env.json").resolve())
        env = {k: v for k, v in os.environ.items() if k != "ARTIFACT_STORE"}
        with mock.patch.dict(os.environ, env, clear=True):
            got = S.resolve_store_path()
            self.assertEqual(got, (Path.home() / ".artifact-platform" / "store.json").resolve())

    def test_no_role_live_product_store(self):
        src = (REPO / "store.py").read_text(encoding="utf-8")
        self.assertNotIn("PRODUCT_STORE", src)
        self.assertNotIn("artifact-role-live", src)
        self.assertNotIn("/home/box/agent-data", src)
        self.assertNotIn("/Users/kevin", src)
        mcp = (REPO / "mcp" / "server.py").read_text(encoding="utf-8")
        self.assertIn("import store as S", mcp)
        self.assertNotIn("artifact-role-live", mcp)

    def test_default_store_not_created_by_resolve(self):
        with tempfile.TemporaryDirectory() as t:
            env = {k: v for k, v in os.environ.items() if k != "ARTIFACT_STORE"}
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(Path, "home", return_value=Path(t)):
                got = S.resolve_store_path()
            self.assertEqual(got, (Path(t) / ".artifact-platform" / "store.json").resolve())
            self.assertFalse(got.exists())
            self.assertFalse((Path(t) / ".artifact-platform").exists())


class ServerDefaults(unittest.TestCase):
    def test_default_port_8770_and_refuses_role_live_ports(self):
        env = {k: v for k, v in os.environ.items() if k != "ARTIFACT_API_PORT"}
        with mock.patch.dict(os.environ, env, clear=True):
            SV = _load_server("official_server_port_test")
        self.assertEqual(SV.PORT, 8770)
        self.assertIn(8870, SV.RESERVED_PORTS)
        self.assertIn(8866, SV.RESERVED_PORTS)
        self.assertNotIn(8770, SV.RESERVED_PORTS)

    def test_no_grokbot_launch_and_connector_paused(self):
        self.assertTrue(HD.GROK_CONNECTOR_PAUSED)
        for f in ("harness_dispatch.py", "server.py", "grok_bots.py", "grok_connector.py", "status_ingest.py"):
            src = (REPO / f).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\[[^\]\n]*[\"']launch[\"']", src), f)
            self.assertNotIn("GROK_BOT_HARNESS_URL", src, f) if f != "grok_connector.py" else None

    def test_linux_desktop_unavailable(self):
        if sys.platform != "darwin":
            self.assertFalse(HD.claude_desktop_available())
        self.assertEqual(HD.ensure_claude_print_argv(["/x/claude", "--", "hi"])[:2], ["/x/claude", "-p"])


class ThrowawayBoardApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name) / "store.json"
        self.store.write_text(json.dumps({"version": 1, "artifacts": [], "views": [], "series": [], "pages": []}))
        rt = Path(self.tmp.name) / "runtime"
        self.env = mock.patch.dict(os.environ, {
            "ARTIFACT_STORE": str(self.store),
            "GROK_BOT_STATUS_FILE": str(rt / "status.json"),
            "GROK_BOT_STATUS_REMOTE_FILE": str(rt / "status.remote.json"),
        })
        self.env.start()
        self.SV = _load_server("official_server_board_test")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.SV.Handler)
        self.port = self.httpd.server_address[1]
        self.assertNotIn(self.port, LIVE_PORTS)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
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
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def _route_ok(self, path):
        """Route exists: 200, or an honest 404 for the missing page in the empty temp store."""
        code, body = self._get(path)
        if code == 404:
            self.assertTrue(str(body.get("error", "")).startswith("page not found"), (path, body))
        else:
            self.assertEqual(code, 200, (path, body))

    def test_health_reports_temp_store_and_official_service(self):
        code, body = self._get("/health")
        self.assertEqual(code, 200)
        self.assertEqual(body.get("service"), "artifact-platform")
        self.assertEqual(Path(body.get("store")).resolve(), self.store.resolve())

    def test_board_endpoints_on_empty_store(self):
        before = self.store.read_bytes()
        q = "?page=" + urllib.parse.quote("page://agent")
        for p in ("/work-items" + q, "/reviews" + q, "/structure" + q):
            self._route_ok(p)
        code, body = self._get("/grok-status")
        self.assertEqual(code, 200)
        if shutil.which("node"):
            self._route_ok("/lamps" + q)
        code, body = self._get("/not-a-route")
        self.assertEqual(body.get("error"), "not found: /not-a-route")
        self.assertEqual(self.store.read_bytes(), before, "read-only endpoints must not write the store")

    def test_harnesses_has_default_fields(self):
        with mock.patch.object(HD, "cached_binaries", return_value={"claude": None, "codex": Path("/x/codex"), "opencode": None}):
            code, body = self._get("/harnesses")
        self.assertEqual(code, 200)
        self.assertIn("defaultHarness", body)
        self.assertEqual(body["defaultHarness"], "codex")  # first dispatchable, not a hardcoded Claude
        self.assertEqual(body["defaultHarnessName"], "Codex")


if __name__ == "__main__":
    unittest.main()
