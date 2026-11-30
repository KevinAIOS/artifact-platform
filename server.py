#!/usr/bin/env python3
"""HTTP REST API for the platform Artifact store. Default port 8770.

Platform behavior: dispatch defaulting, scan annotation, work projection,
structure. Store resolution is store.py's resolve_store_path
(explicit → $ARTIFACT_STORE → ~/.artifact-platform/store.json)."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import store as S  # noqa: E402
import harness_scan as HS  # noqa: E402
import harness_dispatch as HD  # noqa: E402
import grok_bots as GB  # noqa: E402
import status_ingest as SI  # noqa: E402
import structure as ST  # noqa: E402
import structure_propose as SP  # noqa: E402
import work_projection as WP  # noqa: E402

HOST = os.environ.get("ARTIFACT_API_HOST", "0.0.0.0")
PORT = int(os.environ.get("ARTIFACT_API_PORT", "8770"))
# 8870 / 8866 are reserved for a separate side-by-side deployment; this API never takes them.
RESERVED_PORTS = (8870, 8866)


def json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ValueError("JSON body must be an object")
    return data


class Handler(BaseHTTPRequestHandler):
    server_version = "ArtifactPlatform/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Artifact-Status-Token")

    def _send(self, code: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


    def _stream_status(self) -> None:
        """SSE of the run-state cache (local watcher file + remote ingest file). Never launches the desktop app."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self._cors()
        self.end_headers()
        last = object()
        last_hb = time.time()
        paths = (GB.SF.local_status_path(), GB.SF.remote_status_path())
        try:
            while True:
                parts = []
                for path in paths:
                    try:
                        stt = path.stat()
                        # Include coarse freshness so a dead watcher / publisher (file stops
                        # changing) still pushes one event when the cache turns stale.
                        fresh = (time.time() - stt.st_mtime) <= GB.SF.stale_after_sec()
                        parts.append((stt.st_mtime_ns, stt.st_size, fresh))
                    except OSError:
                        parts.append(None)
                sig: Any = tuple(parts)
                if sig != last:
                    last = sig
                    payload = GB.read_status()
                    chunk = "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
                now = time.time()
                if now - last_hb >= 15:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    last_hb = now
                time.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def _err(self, code: int, message: str) -> None:
        self._send(code, {"ok": False, "error": message})

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        try:
            self._handle_get()
        except Exception as e:  # noqa: BLE001
            self._err(500, str(e))

    def do_POST(self) -> None:  # noqa: N802
        try:
            self._handle_post()
        except ValueError as e:
            self._err(400, str(e))
        except Exception as e:  # noqa: BLE001
            self._err(500, str(e))

    def _handle_get(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path).rstrip("/") or "/"
        qs = parse_qs(parsed.query)

        if path in ("/", "/health"):
            self._send(
                200,
                {
                    "ok": True,
                    "service": "artifact-platform",
                    "store": str(S.resolve_store_path()),
                    "port": PORT,
                },
            )
            return

        if path == "/grok-bots":
            # Via grok-bot MCP list_bots only; no direct scan of the agents dir.
            kind = (qs.get("kind") or ["all"])[0]
            code, payload = GB.list_bots(kind)
            self._send(code, payload)
            return

        if path == "/grok-status/stream":
            self._stream_status()
            return

        if path == "/grok-status":
            self._send(200, GB.read_status())
            return


        if path == "/structure/prompt":
            self._propose(SP.get_prompt)
            return

        if path in ("/structure", "/structure/query"):
            self._structure(qs)
            return

        if self._projection(path, qs):
            return

        if path == "/artifacts":
            store = S.load_store()
            arts = [S.public_artifact(a) for a in store["artifacts"]]
            self._send(
                200,
                {
                    "ok": True,
                    "count": len(arts),
                    "artifacts": arts,
                    "store": str(S.resolve_store_path()),
                },
            )
            return

        if path == "/artifacts/query":
            name = (qs.get("name") or [None])[0]
            class_name = (qs.get("class") or [None])[0]
            reference = (qs.get("reference") or [None])[0]
            result = S.query_artifacts(name=name, class_name=class_name, reference=reference)
            result["artifacts"] = [S.public_artifact(a) for a in result["artifacts"]]
            self._send(200, result)
            return

        if path == "/classes":
            self._send(200, S.list_classes())
            return

        if path == "/harnesses":
            # Auto inventory: serve cache if fresh, else rescan local HOME.
            force = (qs.get("refresh") or qs.get("force") or ["0"])[0] in ("1", "true", "yes")
            ttl = float((qs.get("ttl") or ["10"])[0])
            cache = HS.default_cache_path(S.resolve_store_path())
            inv = dict(HS.get_inventory(force=force, ttl_seconds=ttl, cache_path=cache))
            self._send(200, _annotated_inventory(inv, force=force))
            return

        m_job = re.match(r"^/harnesses/jobs/([^/]+)$", path)
        if m_job:
            job = HD.load_job(m_job.group(1))
            if job is None:
                self._err(404, "job not found")
                return
            self._send(200, HD.public_job(job))
            return

        if path == "/series":
            result = S.query_series()
            result["series"] = [S.public_series(s) for s in result["series"]]
            self._send(200, result)
            return

        if path == "/series/query":
            name = (qs.get("name") or [None])[0]
            reference = (qs.get("reference") or [None])[0]
            result = S.query_series(name=name, reference=reference)
            result["series"] = [S.public_series(s) for s in result["series"]]
            self._send(200, result)
            return

        if path == "/theme":
            self._send(200, S.get_theme())
            return

        if path == "/pages":
            result = S.query_pages()
            result["pages"] = [S.public_page(x) for x in result["pages"]]
            result["theme"] = S.get_theme().get("theme") or {}
            self._send(200, result)
            return

        if path == "/pages/query":
            result = S.query_pages(
                name=(qs.get("name") or [None])[0],
                reference=(qs.get("reference") or [None])[0],
                brick=(qs.get("brick") or [None])[0],
            )
            result["pages"] = [S.public_page(x) for x in result["pages"]]
            self._send(200, result)
            return

        m_page = re.match(r"^/pages/(.+)$", path)
        if m_page:
            key = m_page.group(1)
            store = S.load_store()
            pages = store.get("pages") or []
            page = S.find_by_id(pages, key) or S._find_page(pages, reference=key)
            if page is None:
                matches = S.find_by_name(pages, key)
                if len(matches) == 1:
                    page = matches[0]
            if page is None:
                self._err(404, "page not found")
                return
            self._send(200, {"ok": True, "page": S.public_page(page)})
            return

        if path == "/views":
            result = S.query_views()
            result["views"] = [S.public_view(v) for v in result["views"]]
            result["theme"] = S.get_theme().get("theme") or {}
            self._send(200, result)
            return

        if path == "/views/query":
            name = (qs.get("name") or [None])[0]
            brick = (qs.get("brick") or [None])[0]
            region = (qs.get("region") or [None])[0]
            reference = (qs.get("reference") or [None])[0]
            result = S.query_views(name=name, brick=brick, region=region, reference=reference)
            result["views"] = [S.public_view(v) for v in result["views"]]
            self._send(200, result)
            return

        m_view = re.match(r"^/views/(.+)$", path)
        if m_view:
            key = m_view.group(1)
            if key in ("query", "state", "upsert", "from-utterance"):
                pass  # handled as dedicated routes
            else:
                store = S.load_store()
                views = store.get("views") or []
                view = S.find_by_id(views, key) or S.find_by_reference(views, key)
                if view is None:
                    view = S.find_by_reference(views, "view://" + key)
                if view is None:
                    matches = S.find_by_name(views, key)
                    if len(matches) == 1:
                        view = matches[0]
                if view is None:
                    self._err(404, "view not found")
                    return
                self._send(200, {"ok": True, "view": S.public_view(view)})
                return

        m = re.match(r"^/artifacts/(.+)$", path)
        if m:
            key = m.group(1)
            store = S.load_store()
            arts = store["artifacts"]
            art = S.find_by_id(arts, key) or S.find_by_reference(arts, key)
            if art is None:
                # try full art:// ref if path was split
                art = S.find_by_reference(arts, "art://" + key)
            if art is None:
                # name exact
                matches = S.find_by_name(arts, key)
                if len(matches) == 1:
                    art = matches[0]
            if art is None:
                self._err(404, "artifact not found")
                return
            self._send(200, {"ok": True, "artifact": S.public_artifact(art)})
            return

        self._err(404, f"not found: {path}")

    def _structure(self, params: dict[str, Any]) -> None:
        """GET /structure (query string) | POST /structure/query (JSON body): same params, read-only."""
        try:
            self._send(200, ST.query(params))
        except ST.StructureError as e:
            self._err(e.code, str(e))

    _PROJECTIONS = {
        "/work-items": WP.work_items, "/work-items/query": WP.work_items,
        "/lamps": WP.lamps, "/lamps/query": WP.lamps,
        "/reviews": WP.reviews, "/reviews/query": WP.reviews,
    }

    def _projection(self, path: str, params: dict[str, Any]) -> bool:
        """Work projection (read-only): /work-items, /lamps, /reviews (GET query string | POST …/query JSON)."""
        fn = self._PROJECTIONS.get(path)
        if fn is None:
            return False
        try:
            self._send(200, fn(params))
        except WP.ProjectionError as e:
            self._err(e.code, str(e))
        return True

    def _propose(self, fn, *args: Any) -> None:
        """Structure proposal path: prompt (read) / preview (no write) / apply (confirmed=true only)."""
        try:
            self._send(200, fn(*args))
        except ST.StructureError as e:
            self._err(e.code, str(e))

    def _ingest_status(self) -> None:
        """POST /grok-status: live window status from a watcher on a Grok Bot host."""
        if not SI.check_auth(self.headers):
            self._err(401, "missing or wrong status token (ARTIFACT_STATUS_TOKEN is set on this board)")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > SI.MAX_BODY_BYTES:
            self._err(413, "status payload too large")
            return
        raw = self.rfile.read(length) if length > 0 else b""
        code, payload = SI.ingest_raw(raw, peer=self.client_address[0] if self.client_address else None)
        self._send(code, payload)

    def _handle_post(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path).rstrip("/") or "/"
        if path in ("/grok-status", "/grok-status/ingest"):
            # Before json_body: ingest reads (and size-limits) its own body.
            self._ingest_status()
            return
        body = json_body(self)

        if path in ("/structure", "/structure/query"):
            self._structure(body)
            return

        if self._projection(path, body):
            return

        if path == "/structure/preview":
            self._propose(SP.preview, body)
            return

        if path == "/structure/apply":
            self._propose(SP.apply, body)
            return

        if path in ("/artifacts", "/artifacts/upsert"):
            name = body.get("name")
            if not name:
                raise ValueError("name required")
            result = S.upsert_artifact(
                name,
                reference=body.get("reference"),
                kind=body.get("kind"),
                ontology=body.get("ontology") if isinstance(body.get("ontology"), dict) else None,
            )
            result["artifact"] = S.public_artifact(result["artifact"])
            self._send(200, result)
            return

        if path == "/artifacts/delete":
            result = S.delete_artifact(
                reference=body.get("reference"),
                name=body.get("name"),
                id_=body.get("id"),
            )
            result["artifact"] = S.public_artifact(result["artifact"])
            self._send(200, result)
            return

        if path in ("/pages", "/pages/upsert"):
            result = S.upsert_page(
                body.get("name"),
                reference=body.get("reference"),
                brick=body.get("brick"),
                bind=body.get("bind"),
                layout=body.get("layout"),
                parts=body.get("parts"),
                theme=body.get("theme"),
                state=body.get("state"),
                filters=body.get("filters"),
                id_=body.get("id"),
            )
            result["page"] = S.public_page(result["page"])
            self._send(200, result)
            return

        if path == "/pages/state":
            result = S.update_page_state(
                reference=body.get("reference"),
                name=body.get("name"),
                id_=body.get("id"),
                state=body.get("state") if isinstance(body.get("state"), dict) else None,
            )
            result["page"] = S.public_page(result["page"])
            self._send(200, result)
            return

        if path == "/pages/delete":
            result = S.delete_page(
                reference=body.get("reference"),
                name=body.get("name"),
                id_=body.get("id"),
            )
            self._send(200, result)
            return

        if path == "/pages/query":
            result = S.query_pages(
                name=body.get("name"),
                reference=body.get("reference"),
                brick=body.get("brick"),
            )
            result["pages"] = [S.public_page(x) for x in result["pages"]]
            self._send(200, result)
            return

        if path == "/artifacts/attach":
            key = body.get("key")
            if "value" not in body:
                raise ValueError("value required")
            if not key:
                raise ValueError("key required")
            result = S.attach_ontology(
                key,
                body.get("value"),
                reference=body.get("reference"),
                name=body.get("name"),
                id_=body.get("id"),
            )
            result["artifact"] = S.public_artifact(result["artifact"])
            self._send(200, result)
            return

        if path == "/artifacts/from-utterance":
            text = body.get("utterance") or body.get("text") or ""
            result = S.create_from_utterance(text)
            result["artifact"] = S.public_artifact(result["artifact"])
            self._send(200, result)
            return

        if path == "/artifacts/query":
            result = S.query_artifacts(
                name=body.get("name"),
                reference=body.get("reference"),
                class_name=body.get("class"),
                key=body.get("key"),
                value=body.get("value"),
            )
            result["artifacts"] = [S.public_artifact(a) for a in result["artifacts"]]
            self._send(200, result)
            return


        if path in ("/series", "/series/upsert"):
            name = body.get("name")
            if not name:
                raise ValueError("name required")
            result = S.upsert_series(
                name,
                reference=body.get("reference"),
                color=body.get("color"),
                unit=body.get("unit"),
                bind=body.get("bind"),
                points=body.get("points"),
                id_=body.get("id"),
            )
            result["series"] = S.public_series(result["series"])
            self._send(200, result)
            return

        if path == "/series/query":
            result = S.query_series(
                name=body.get("name"),
                reference=body.get("reference"),
            )
            result["series"] = [S.public_series(s) for s in result["series"]]
            self._send(200, result)
            return

        if path in ("/theme", "/theme/upsert"):
            result = S.upsert_theme(
                theme=body.get("theme") if isinstance(body.get("theme"), dict) else None,
                surface=body.get("surface"),
            )
            self._send(200, result)
            return

        if path in ("/views", "/views/upsert"):
            name = body.get("name")
            if not name:
                raise ValueError("name required")
            result = S.upsert_view(
                name,
                reference=body.get("reference"),
                brick=body.get("brick"),
                bind=body.get("bind"),
                layout=body.get("layout"),
                filters=body.get("filters"),
                parts=body.get("parts"),
                theme=body.get("theme"),
                interaction=body.get("interaction"),
                state=body.get("state"),
                id_=body.get("id"),
            )
            result["view"] = S.public_view(result["view"])
            self._send(200, result)
            return

        if path == "/views/delete":
            result = S.delete_view(
                reference=body.get("reference"),
                name=body.get("name"),
                id_=body.get("id"),
            )
            if result.get("view"):
                result = dict(result)
                result["view"] = result["view"]  # already public
            self._send(200, result)
            return

        if path == "/views/state":
            result = S.update_view_state(
                reference=body.get("reference"),
                name=body.get("name"),
                id_=body.get("id"),
                selection=body.get("selection"),
                state=body.get("state") if isinstance(body.get("state"), dict) else None,
            )
            result["view"] = S.public_view(result["view"])
            self._send(200, result)
            return

        if path == "/views/from-utterance":
            text = body.get("utterance") or body.get("text") or ""
            result = S.create_view_from_utterance(text)
            if result.get("view"):
                result = dict(result)
                result["view"] = S.public_view(result["view"])
            self._send(200, result)
            return

        if path == "/views/query":
            result = S.query_views(
                name=body.get("name"),
                reference=body.get("reference"),
                brick=body.get("brick"),
                region=body.get("region"),
            )
            result["views"] = [S.public_view(v) for v in result["views"]]
            self._send(200, result)
            return

        if path == "/harnesses/dispatch":
            # Panel top box: no @ → first dispatchable harness on this host
            # (HD.DISPATCH_ORDER); @name overrides if dispatchable, else a clear
            # 400. Nothing dispatchable → 400 with HD.NO_DISPATCHABLE_MESSAGE.
            # Never wait on the model.
            utterance = body.get("utterance") or body.get("text") or ""
            harness_id = body.get("harnessId") or body.get("harness_id") or None
            if isinstance(harness_id, str) and not harness_id.strip():
                harness_id = None
            # Optional: the business page whose box the sentence came from
            # (page.html). Only passed to the prompt; never creates a page here.
            page_ref = body.get("pageRef") or body.get("page_ref") or None
            page_ref = page_ref.strip()[:200] if isinstance(page_ref, str) and page_ref.strip() else None
            extra = {}
            if page_ref:
                extra = {"page_ref": page_ref, "page_exists": _page_exists(page_ref)}
            try:
                job = HD.dispatch(utterance, harness_id, **extra)
            except HD.DispatchError as e:
                self._err(400, str(e))
                return
            # Connector Grok Bot unreachable / missing piece: specific error, no fallback.
            if job.get("status") == "error" and job.get("code"):
                self._send(503, HD.public_job(job))
                return
            # If the process failed to spawn, surface it immediately.
            if job.get("status") == "error" and not job.get("pid"):
                self._send(500, HD.public_job(job))
                return
            self._send(200, HD.dispatch_response(job))
            return

        if path in ("/harnesses/refresh", "/harnesses"):
            cache = HS.default_cache_path(S.resolve_store_path())
            inv = dict(HS.get_inventory(force=True, ttl_seconds=0, cache_path=cache))
            self._send(200, _annotated_inventory(inv, force=True))
            return

        self._err(404, f"not found: {path}")


def _page_exists(ref: str) -> bool:
    """Read-only: is this page (reference / id / unique name) in the store?"""
    try:
        pages = S.load_store().get("pages") or []
    except Exception:  # noqa: BLE001 - informational for the prompt only
        return False
    if S.find_by_id(pages, ref) or S._find_page(pages, reference=ref):
        return True
    return len(S.find_by_name(pages, ref)) == 1


def _annotated_inventory(inv: dict, *, force: bool = False) -> dict:
    """Inventory + per-harness ``dispatchable`` + server-chosen ``defaultHarness``.

    The default is the first dispatchable harness in HD.DISPATCH_ORDER (or None
    with ``defaultReason``). ``connector`` is informational only (the Grok Bot
    connector path is paused) and never drives the default.
    """
    if force:
        HD._BIN_CACHE["bins"] = None
    out = HD.annotate_inventory(inv, HD.cached_binaries())
    try:
        cap = dict(HD.GC.capabilities(store_path=S.resolve_store_path()))
    except Exception as e:  # informational only; never break /harnesses
        cap = {"gap": "capabilities_failed", "error": str(e)}
    cap["paused"] = bool(HD.GROK_CONNECTOR_PAUSED)
    out["connector"] = cap
    return out


def main() -> None:
    if PORT in RESERVED_PORTS:
        sys.exit(f"Refusing to start on {PORT} (reserved port).")
    # Ensure store file exists
    path = S.resolve_store_path()
    if not path.exists():
        S.save_store({"version": 1, "artifacts": [], "views": [], "series": [], "pages": []}, path)
    ThreadingHTTPServer.request_queue_size = 128  # default 5 resets bursts of concurrent writes
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(
        json.dumps(
            {
                "ok": True,
                "listening": f"http://{HOST}:{PORT}",
                "store": str(path),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down", flush=True)
        httpd.server_close()


if __name__ == "__main__":
    main()
