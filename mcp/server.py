#!/usr/bin/env python3
"""Stdlib MCP stdio server for platform Artifact store (panel-synced).

Points at ARTIFACT_STORE or the default from store.resolve_store_path()
(~/.artifact-platform/store.json).
Tools: upsert_artifact, resolve_artifact, attach_ontology, query_artifacts,
       list_classes, create_from_utterance,
       upsert_view, query_views, resolve_view, update_view_state,
       upsert_series, query_series,
       create_view_from_utterance,
       get_theme, upsert_theme,
       delete_artifact, upsert_page, query_pages, resolve_page,
       update_page_state, delete_page
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import store as S  # noqa: E402

SERVER_NAME = "artifact-platform"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "upsert_artifact",
        "description": (
            "Create or update an Artifact (Name+Reference) in the platform store "
            "(same data the control panel shows). Omit reference to generate art://<uuid>. "
            "For natural language like「把X建成Artifact，挂上Y类」: call this then attach_ontology."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "How people/AI call it"},
                "reference": {"type": "string", "description": "Stable pointer; omit → art://uuid"},
                "kind": {"type": "string", "description": "Optional real|virtual"},
                "ontology": {
                    "type": "object",
                    "description": (
                        "Optional {key: value} merged in one call (same rules as attach_ontology: "
                        "class appends, null removes a key). Handy for agent-board objects, e.g. "
                        "{class:'工作项', board:'page://agent', role:'art://agent-role-avery', status:'doing'}."
                    ),
                },
            },
            "required": ["name"],
        },
    },
    {
        "name": "resolve_artifact",
        "description": "Resolve an Artifact by reference, name, or id from the platform store.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
            },
        },
    },
    {
        "name": "attach_ontology",
        "description": (
            "Attach or update ontology on an Artifact (key=class|signal|…). "
            "After upsert, attach class with key=class and value=类名. value=null removes the key."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
                "key": {"type": "string"},
                "value": {},
            },
            "required": ["key", "value"],
        },
    },
    {
        "name": "query_artifacts",
        "description": "Query platform artifacts by name, reference, class, or ontology key.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "reference": {"type": "string"},
                "class": {"type": "string"},
                "key": {"type": "string"},
                "value": {},
            },
        },
    },
    {
        "name": "list_classes",
        "description": "Short class-name list from the platform store (for harness inject / panel).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "create_from_utterance",
        "description": (
            "Optional NL helper: parse rough Chinese/English utterance into name + classes[], "
            "then upsert + attach. Prefer upsert_artifact + attach_ontology when uncertain."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "utterance": {"type": "string"},
                "text": {"type": "string"},
            },
        },
    },
    {
        "name": "upsert_view",
        "description": (
            "Create or update a View definition. "
            "brick ∈ {canvas, table, board, gallery, timeline, parallel, trend, signal-state, harness, tree, doc}. "
            "bind={source, class, signal, refs, seriesRefs|series, windowDays}; "
            "layout={region, order, columns, gap} (no free x/y). "
            "Optional parts/theme/interaction/state. Omitted fields are kept on update."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "reference": {"type": "string"},
                "brick": {"type": "string"},
                "bind": {"type": "object"},
                "layout": {"type": "object"},
                "filters": {"type": "array"},
                "parts": {"type": "array"},
                "theme": {"type": "object"},
                "interaction": {"type": "object"},
                "state": {"type": "object"},
                "id": {"type": "string"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "update_view_state",
        "description": (
            "Write a View's runtime state only (selection and other state keys such as expanded and hiddenSeries). "
            "Does not rewrite parts, layout, or bind. "
            "Pass {reference, selection} and/or {reference, state}. "
            "state may include selection, expanded (an array of currently open tree folder ids), "
            "and hiddenSeries (an array of hidden trend series references). "
            "Sending state.expanded or state.hiddenSeries does not clear the other keys."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
                "selection": {"type": "array"},
                "state": {"type": "object"},
            },
        },
    },
    {
        "name": "query_views",
        "description": "Query View definitions by name, reference, brick, or layout.region. Sorted by layout.order.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "reference": {"type": "string"},
                "brick": {"type": "string"},
                "region": {"type": "string"},
            },
        },
    },
    {
        "name": "resolve_view",
        "description": "Resolve a View by reference, name, or id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
            },
        },
    },
    {
        "name": "delete_view",
        "description": (
            "Delete one View from the same store the panel reads, by reference, name, or id. "
            "Does not delete Artifacts or other Views. Prefer query_views or resolve_view first "
            "when the name may be ambiguous."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
            },
        },
    },
    {
        "name": "upsert_series",
        "description": (
            "Create or update a reusable data series in the platform store. "
            "Points are fixed {t, v} values stored in the shop (no frontend random). "
            "Omit reference to generate series://<uuid>. "
            "Bind optionally {artifact, signal}. Color/unit optional."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "reference": {"type": "string"},
                "color": {"type": "string"},
                "unit": {"type": "string"},
                "bind": {"type": "object"},
                "points": {"type": "array"},
                "id": {"type": "string"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "create_view_from_utterance",
        "description": (
            "Optional NL helper: parse a rough Chinese sentence into a View definition "
            "and upsert it into the same platform store the panel reads. "
            "Handles board / trend / table / timeline (甘特图／进度条时间线) / "
            "parallel (泳道图／泳道) bound to a class, "
            "plus 说明页／说明文档／文档, 目录树, 类业务卡／卡片墙（每行 N 张、每行四张、每行4个 or 紧凑）, and 序列表. "
            "(e.g. 「给增长账号加一个任务看板」「只要小红书帖子的表」「给增长账号做一条甘特图」"
            "「加一段说明页」「把类卡改成每行四张」「把这些序列做成表」). "
            "Class is optional for doc / tree / class-cards / series table. "
            "Pattern-based, not an LLM. "
            "If the sentence is about creating an Artifact, this returns matched=false; "
            "use create_from_utterance instead."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "utterance": {"type": "string"},
                "text": {"type": "string"},
            },
        },
    },

    {
        "name": "get_theme",
        "description": "Read the panel page theme (store.theme), including surface (dark/light/ivory).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "upsert_theme",
        "description": (
            "Update the panel's whole-page theme (store.theme). "
            "Use surface=dark|light|ivory (aliases 黑/白/米白, black/white/cream). "
            "This changes the page background, top bar, and surrounding chrome — "
            "not a single View's paper (that is view.theme.surface via upsert_view). "
            "Merges with existing theme keys. dark or empty restores the default black page."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "surface": {"type": "string"},
                "theme": {"type": "object"},
            },
        },
    },
    {
        "name": "query_series",
        "description": "Query reusable series by name or reference.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "reference": {"type": "string"},
            },
        },
    },
    {
        "name": "delete_artifact",
        "description": (
            "Delete exactly one Artifact by reference (preferred), id, or unique name. "
            "Used for removing an agent-board card / work item / review record. "
            "Never delete objects the user did not ask to remove."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
            },
        },
    },
    {
        "name": "upsert_page",
        "description": (
            "Create or update a business Page (业务页). Pages are listed in the panel top nav, "
            "unlimited, ordered by layout.order (new pages append). Omit reference → page://<uuid>. "
            "brick: 'canvas' (default; parts = [{type:'view', ref:'view://…'} | {type:'text-card', title, body}]) "
            "or 'agent-board' (七岗看板; bind.board defaults to the page reference; objects are Artifacts "
            "with ontology.board=<page ref> and class 岗位/目标/KR/工作项/审查记录; parts = sections "
            "agent-overview / agent-roles (sub parts okr-tree, gantt, items) / agent-review; "
            "state = {now, dateLabel, axis:{start,end}, manager}). "
            "Omitted fields keep their value; layout and state merge key by key. No free x/y."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "reference": {"type": "string"},
                "brick": {"type": "string"},
                "bind": {"type": "object"},
                "layout": {"type": "object"},
                "parts": {"type": "array"},
                "theme": {"type": "object"},
                "state": {"type": "object"},
                "filters": {"type": "array"},
                "id": {"type": "string"},
            },
        },
    },
    {
        "name": "query_pages",
        "description": "List/query Pages by name (substring), reference, or brick. Sorted by layout.order (= nav order).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "reference": {"type": "string"},
                "brick": {"type": "string"},
            },
        },
    },
    {
        "name": "resolve_page",
        "description": "Resolve one Page by reference (page://… or bare slug), id, or exact name.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
            },
        },
    },
    {
        "name": "update_page_state",
        "description": "Merge keys into a Page's state only (e.g. agent-board now/dateLabel/axis/manager). parts/layout untouched.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
                "state": {"type": "object"},
            },
        },
    },
    {
        "name": "delete_page",
        "description": "Delete one Page (drops it from the nav). Does not delete the Artifacts or Views it binds.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference": {"type": "string"},
                "name": {"type": "string"},
                "id": {"type": "string"},
            },
        },
    },
]


def ok_result(id_: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def err_result(id_: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def tool_upsert(args: dict[str, Any]) -> dict[str, Any]:
    ont = args.get("ontology") if isinstance(args.get("ontology"), dict) else None
    return S.upsert_artifact(
        args.get("name", ""), reference=args.get("reference"), kind=args.get("kind"), ontology=ont
    )


def _ref_args(args: dict[str, Any]) -> dict[str, Any]:
    return {"reference": args.get("reference"), "name": args.get("name"), "id_": args.get("id")}


def tool_delete_artifact(args: dict[str, Any]) -> dict[str, Any]:
    return S.delete_artifact(**_ref_args(args))


def tool_upsert_page(args: dict[str, Any]) -> dict[str, Any]:
    return S.upsert_page(
        args.get("name"),
        reference=args.get("reference"),
        brick=args.get("brick"),
        bind=args.get("bind"),
        layout=args.get("layout"),
        parts=args.get("parts"),
        theme=args.get("theme"),
        state=args.get("state"),
        filters=args.get("filters"),
        id_=args.get("id"),
    )


def tool_query_pages(args: dict[str, Any]) -> dict[str, Any]:
    return S.query_pages(name=args.get("name"), reference=args.get("reference"), brick=args.get("brick"))


def tool_resolve_page(args: dict[str, Any]) -> dict[str, Any]:
    return S.resolve_page(**_ref_args(args))


def tool_update_page_state(args: dict[str, Any]) -> dict[str, Any]:
    st = args.get("state") if isinstance(args.get("state"), dict) else None
    return S.update_page_state(state=st, **_ref_args(args))


def tool_delete_page(args: dict[str, Any]) -> dict[str, Any]:
    return S.delete_page(**_ref_args(args))


def tool_resolve(args: dict[str, Any]) -> dict[str, Any]:
    return S.resolve_artifact(reference=args.get("reference"), name=args.get("name"), id_=args.get("id"))


def tool_attach(args: dict[str, Any]) -> dict[str, Any]:
    return S.attach_ontology(
        args.get("key", ""),
        args.get("value"),
        reference=args.get("reference"),
        name=args.get("name"),
        id_=args.get("id"),
    )


def tool_query(args: dict[str, Any]) -> dict[str, Any]:
    return S.query_artifacts(
        name=args.get("name"),
        reference=args.get("reference"),
        class_name=args.get("class"),
        key=args.get("key"),
        value=args.get("value"),
    )


def tool_list_classes(_: dict[str, Any]) -> dict[str, Any]:
    return S.list_classes()


def tool_from_utterance(args: dict[str, Any]) -> dict[str, Any]:
    text = args.get("utterance") or args.get("text") or ""
    return S.create_from_utterance(text)


def tool_upsert_view(args: dict[str, Any]) -> dict[str, Any]:
    return S.upsert_view(
        args.get("name", ""),
        reference=args.get("reference"),
        brick=args.get("brick"),
        bind=args.get("bind"),
        layout=args.get("layout"),
        filters=args.get("filters"),
        parts=args.get("parts"),
        theme=args.get("theme"),
        interaction=args.get("interaction"),
        state=args.get("state"),
        id_=args.get("id"),
    )


def tool_update_view_state(args: dict[str, Any]) -> dict[str, Any]:
    return S.update_view_state(
        reference=args.get("reference"),
        name=args.get("name"),
        id_=args.get("id"),
        selection=args.get("selection"),
        state=args.get("state") if isinstance(args.get("state"), dict) else None,
    )


def tool_query_views(args: dict[str, Any]) -> dict[str, Any]:
    return S.query_views(
        name=args.get("name"),
        reference=args.get("reference"),
        brick=args.get("brick"),
        region=args.get("region"),
    )


def tool_resolve_view(args: dict[str, Any]) -> dict[str, Any]:
    return S.resolve_view(
        reference=args.get("reference"),
        name=args.get("name"),
        id_=args.get("id"),
    )


def tool_delete_view(args: dict[str, Any]) -> dict[str, Any]:
    return S.delete_view(
        reference=args.get("reference"),
        name=args.get("name"),
        id_=args.get("id"),
    )


def tool_upsert_series(args: dict[str, Any]) -> dict[str, Any]:
    return S.upsert_series(
        args.get("name", ""),
        reference=args.get("reference"),
        color=args.get("color"),
        unit=args.get("unit"),
        bind=args.get("bind"),
        points=args.get("points"),
        id_=args.get("id"),
    )



def tool_create_view_from_utterance(args: dict[str, Any]) -> dict[str, Any]:
    text = args.get("utterance") or args.get("text") or ""
    return S.create_view_from_utterance(text)


def tool_query_series(args: dict[str, Any]) -> dict[str, Any]:
    return S.query_series(
        name=args.get("name"),
        reference=args.get("reference"),
    )



def tool_get_theme(_: dict[str, Any]) -> dict[str, Any]:
    return S.get_theme()


def tool_upsert_theme(args: dict[str, Any]) -> dict[str, Any]:
    return S.upsert_theme(
        theme=args.get("theme") if isinstance(args.get("theme"), dict) else None,
        surface=args.get("surface"),
    )


DISPATCH = {
    "upsert_artifact": tool_upsert,
    "resolve_artifact": tool_resolve,
    "attach_ontology": tool_attach,
    "query_artifacts": tool_query,
    "list_classes": tool_list_classes,
    "create_from_utterance": tool_from_utterance,
    "upsert_view": tool_upsert_view,
    "update_view_state": tool_update_view_state,
    "query_views": tool_query_views,
    "resolve_view": tool_resolve_view,
    "delete_view": tool_delete_view,
    "upsert_series": tool_upsert_series,
    "query_series": tool_query_series,
    "create_view_from_utterance": tool_create_view_from_utterance,
    "get_theme": tool_get_theme,
    "upsert_theme": tool_upsert_theme,
    "delete_artifact": tool_delete_artifact,
    "upsert_page": tool_upsert_page,
    "query_pages": tool_query_pages,
    "resolve_page": tool_resolve_page,
    "update_page_state": tool_update_page_state,
    "delete_page": tool_delete_page,
}


def handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    id_ = msg.get("id", None)
    method = msg.get("method") or ""
    params = msg.get("params") or {}
    is_notification = "id" not in msg

    if method in ("initialize",):
        return ok_result(
            id_,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        )
    if method in ("notifications/initialized", "initialized"):
        return None if is_notification else ok_result(id_, {})
    if method in ("ping",):
        return ok_result(id_, {})
    if method in ("tools/list", "list_tools"):
        return ok_result(id_, {"tools": TOOLS})
    if method in ("tools/call", "call_tool"):
        name = params.get("name")
        arguments = params.get("arguments") or params.get("args") or {}
        if name not in DISPATCH:
            return err_result(id_, -32601, f"unknown tool: {name}")
        try:
            result = DISPATCH[name](arguments)
            return ok_result(
                id_,
                {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "structuredContent": result,
                },
            )
        except Exception as e:  # noqa: BLE001
            return err_result(id_, -32000, str(e))
    if method in DISPATCH:
        try:
            return ok_result(id_, DISPATCH[method](params if isinstance(params, dict) else {}))
        except Exception as e:  # noqa: BLE001
            return err_result(id_, -32000, str(e))
    if is_notification:
        return None
    return err_result(id_, -32601, f"method not found: {method}")


def write_message(msg: dict[str, Any], *, framed: bool) -> None:
    body = json.dumps(msg, ensure_ascii=False)
    if framed:
        data = body.encode("utf-8")
        sys.stdout.write(f"Content-Length: {len(data)}\r\n\r\n")
        sys.stdout.flush()
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    else:
        sys.stdout.write(body + "\n")
        sys.stdout.flush()


def iter_messages() -> Iterator[tuple[dict[str, Any], bool]]:
    buf = b""
    while True:
        chunk = sys.stdin.buffer.read(1)
        if not chunk:
            if buf.strip():
                try:
                    yield json.loads(buf.decode("utf-8")), False
                except json.JSONDecodeError:
                    pass
            return
        buf += chunk
        if buf.startswith(b"Content-Length:") or buf.lower().startswith(b"content-length:"):
            while b"\r\n\r\n" not in buf and b"\n\n" not in buf:
                more = sys.stdin.buffer.read(1)
                if not more:
                    return
                buf += more
            if b"\r\n\r\n" in buf:
                header, rest = buf.split(b"\r\n\r\n", 1)
            else:
                header, rest = buf.split(b"\n\n", 1)
            length = None
            for line in header.split(b"\n"):
                line = line.strip(b"\r")
                if line.lower().startswith(b"content-length:"):
                    try:
                        length = int(line.split(b":", 1)[1].strip())
                    except ValueError:
                        length = None
            if length is None:
                buf = rest
                continue
            body = rest
            while len(body) < length:
                more = sys.stdin.buffer.read(length - len(body))
                if not more:
                    return
                body += more
            payload = body[:length]
            buf = body[length:]
            try:
                yield json.loads(payload.decode("utf-8")), True
            except json.JSONDecodeError as e:
                write_message(err_result(None, -32700, f"parse error: {e}"), framed=True)
            continue

        if chunk == b"\n":
            line = buf.decode("utf-8", errors="replace").strip()
            buf = b""
            if not line:
                continue
            try:
                yield json.loads(line), False
            except json.JSONDecodeError as e:
                write_message(err_result(None, -32700, f"parse error: {e}"), framed=False)


def main() -> None:
    path = S.resolve_store_path()
    if not path.exists():
        S.save_store({"version": 1, "artifacts": [], "views": [], "series": [], "pages": []}, path)
    for msg, framed in iter_messages():
        if not isinstance(msg, dict):
            write_message(err_result(None, -32600, "invalid request"), framed=framed)
            continue
        out = handle(msg)
        if out is not None:
            write_message(out, framed=framed)


if __name__ == "__main__":
    main()
