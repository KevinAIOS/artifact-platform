"""Generic structure API: GET /structure, POST /structure/query.

One endpoint for any user-declared tree (OKR, KPI, todo, or a custom shape).
Read-only over the existing store; never writes, never pulls live bot/harness state.

    container (level 0)  ← class C.container, grouped per role (ontology.role)
      node    (level 1+) ← class C.node, hung via ontology.parent (onto a container or another node)
        item             ← class C.item, hung via ontology[<attach>] (okr: ontology.kr); counted only

Items are never listed in the response; nodes only carry light counts (summaries).
Results are cached per (store mtime/size + normalized params) for maxAgeSec.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import store as S

# ---------- shapes ----------
# A preset only decides how nodes are interpreted (default class names / labels).
PRESETS: dict[str, dict[str, Any]] = {
    "okr": {
        "classes": {"role": "岗位", "container": "目标", "node": "KR", "item": "任务", "attach": "kr"},
        "label": "OKR 树",
        "hint": "点目标看挂在上面的事",
        "empty": "还没有目标。",
    },
    "kpi": {
        "classes": {"role": "岗位", "container": "KPI", "node": "指标", "item": "任务", "attach": "parent"},
        "label": "KPI",
        "hint": "点指标看挂在上面的事",
        "empty": "还没有这类结构（KPI）。",
    },
    "todo": {
        "classes": {"role": "岗位", "container": "待办清单", "node": "待办", "item": "任务", "attach": "parent"},
        "label": "待办",
        "hint": "点待办看挂在上面的事",
        "empty": "还没有这类结构（待办）。",
    },
    "custom": {
        "classes": {"role": "岗位", "item": None, "attach": "parent"},
        "label": None,  # → container class name
        "hint": None,  # → 点{node}看挂在上面的事
        "empty": None,
    },
}
SHAPES = tuple(PRESETS)
DEFAULT_FIELDS = ("ref", "name", "code", "short", "level", "parent", "order", "children")
SUMMARY_KEYS = ("doing", "blocked", "paused", "today", "hasItems")
DEFAULT_MAX_AGE = 60.0
CACHE_LIMIT = 64

# Same closed set as board.js STATUS_ALIAS.
STATUS_ALIAS = {
    "进行中": "doing", "doing": "doing", "in_progress": "doing", "in-progress": "doing", "active": "doing", "working": "doing",
    "阻塞": "blocked", "blocked": "blocked",
    "完成": "done", "已完成": "done", "done": "done", "completed": "done", "complete": "done",
    "暂停": "paused", "已暂停": "paused", "paused": "paused", "pause": "paused", "on_hold": "paused",
}


class StructureError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def norm_status(value: Any) -> str:
    k = str("" if value is None else value).strip()
    return STATUS_ALIAS.get(k) or STATUS_ALIAS.get(k.lower()) or "unknown"


# ---------- params ----------
def _first(v: Any) -> Any:
    if isinstance(v, list):
        return v[0] if v else None
    return v


def _str(v: Any) -> str | None:
    v = _first(v)
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _bool(v: Any, default: bool) -> bool:
    v = _first(v)
    if v is None or v == "":
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _num(v: Any, default: float) -> float:
    v = _first(v)
    if v is None or v == "":
        return default
    try:
        n = float(v)
    except (TypeError, ValueError) as e:
        raise StructureError(400, f"maxAgeSec must be a number: {v!r}") from e
    return max(0.0, n)


def _classes_arg(raw: dict[str, Any]) -> dict[str, Any]:
    """classes as object (POST) / JSON string (GET), plus flat container=/node=/item= params.

    Also accepts the page's existing bind.classes vocabulary (role/objective/kr/item).
    """
    out: dict[str, Any] = {}
    c = _first(raw.get("classes"))
    if isinstance(c, str) and c.strip():
        try:
            c = json.loads(c)
        except json.JSONDecodeError as e:
            raise StructureError(400, f"classes must be a JSON object: {e}") from e
    if c is not None and not isinstance(c, dict):
        raise StructureError(400, "classes must be an object like {container, node, item?}")
    c = dict(c or {})
    for alias, key in (("objective", "container"), ("kr", "node")):
        if alias in c and key not in c:
            c[key] = c[alias]
    # Flat params: role= is a *scope* ref, so the role class goes by roleClass=.
    flat_names = {"role": ("roleClass",), "container": ("container",), "node": ("node",),
                  "item": ("item",), "attach": ("attach", "attachField")}
    for key, names in flat_names.items():
        if key in c:
            out[key] = c[key]
        for name in names:
            flat = _str(raw.get(name))
            if flat is not None:
                out[key] = flat
                break
    for k, v in list(out.items()):
        if v is not None and not isinstance(v, str):
            raise StructureError(400, f"classes.{k} must be a string")
        if isinstance(v, str):
            out[k] = v.strip() or None
    return out


def _fields_arg(v: Any) -> list[str] | None:
    if v is None or v == "" or v == []:
        return None
    if isinstance(v, (str, list)):
        joined = v if isinstance(v, str) else ",".join(str(x) for x in v)
        items = [x.strip() for x in joined.split(",")]
    else:
        raise StructureError(400, "fields must be a list or comma-separated string")
    items = [x for x in items if x]
    return items or None


def normalize_params(raw: dict[str, Any]) -> dict[str, Any]:
    """Same parameter set for GET (query string → lists) and POST (JSON body)."""
    raw = dict(raw or {})
    scope_in = raw.get("scope")
    if isinstance(scope_in, str) and scope_in.strip().startswith("{"):
        try:
            scope_in = json.loads(scope_in)
        except json.JSONDecodeError as e:
            raise StructureError(400, f"scope must be a JSON object: {e}") from e
    scope_in = scope_in if isinstance(scope_in, dict) else {}
    scope = {}
    for k in ("page", "role", "root"):
        v = _str(scope_in.get(k)) or _str(raw.get(k))
        if v:
            scope[k] = v
    if not scope:
        raise StructureError(400, "需要范围：scope 至少给 page（如 page://agent）、role（岗位引用）或 root（树根引用）之一；不会默认返回整店。")

    shape = (_str(raw.get("shape")) or "okr").lower()
    if shape not in PRESETS:
        raise StructureError(400, f"unknown shape {shape!r}; use one of {', '.join(SHAPES)}")
    preset = PRESETS[shape]
    classes = dict(preset["classes"])
    override = _classes_arg(raw)
    classes.update({k: v for k, v in override.items() if k in ("role", "container", "node", "item", "attach")})
    if shape == "custom" and (not classes.get("container") or not classes.get("node")):
        raise StructureError(400, "shape=custom 需要 classes.container 和 classes.node")
    if not classes.get("attach"):
        classes["attach"] = preset["classes"]["attach"]

    summaries = _bool(raw.get("summaries"), True)
    fields = _fields_arg(raw.get("fields"))
    if fields is None:
        fields = list(DEFAULT_FIELDS) + (["summaries"] if summaries else [])
    elif "ref" not in fields:
        fields = ["ref"] + fields

    return {
        "scope": scope,
        "shape": shape,
        "classes": {k: classes.get(k) for k in ("role", "container", "node", "item", "attach")},
        "fields": fields,
        "summaries": summaries,
        "label": _str(raw.get("label")),
        "hint": _str(raw.get("hint")),
        "emptyText": _str(raw.get("emptyText")),
        "maxAgeSec": _num(raw.get("maxAgeSec", raw.get("max_age_sec")), DEFAULT_MAX_AGE),
        "refresh": _bool(raw.get("refresh"), False),
    }


# ---------- build ----------
def _ont(a: dict[str, Any]) -> dict[str, Any]:
    o = a.get("ontology")
    return o if isinstance(o, dict) else {}


def _order_key(rec: dict[str, Any]) -> tuple[float, str]:
    # Same as board.js byOrder: numeric order (missing → 1e9), then name.
    try:
        n = float(rec.get("order"))
        if n != n or n in (float("inf"), float("-inf")):
            raise ValueError
    except (TypeError, ValueError):
        n = 1e9
    return (n, str(rec.get("name") or ""))


def _has(a: dict[str, Any], cls: str | None) -> bool:
    return bool(cls) and cls in S.class_list(a)


def _counts(linked: list[dict[str, Any]]) -> dict[str, Any]:
    c = {"doing": 0, "blocked": 0, "paused": 0, "today": len(linked), "hasItems": bool(linked)}
    for it in linked:
        o = _ont(it)
        if o.get("end"):
            continue  # only unfinished items count as doing/blocked/paused
        st = norm_status(o.get("status"))
        if st in ("doing", "blocked", "paused"):
            c[st] += 1
    return c


def build(store: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
    C = p["classes"]
    scope = p["scope"]
    arts = [a for a in store.get("artifacts") or [] if isinstance(a, dict)]
    by_ref = {a.get("reference"): a for a in arts if a.get("reference")}

    root_art = None
    if scope.get("root"):
        root_art = by_ref.get(scope["root"])
        if root_art is None:
            raise StructureError(404, f"root not found: {scope['root']}")

    def in_scope(a: dict[str, Any]) -> bool:
        o = _ont(a)
        if scope.get("page") and o.get("board") != scope["page"]:
            return False
        if scope.get("role") and o.get("role") != scope["role"]:
            return False
        return True

    # Scoped pools (the only objects ever looked at further).
    root_role = None
    if root_art is not None and _has(root_art, C.get("role")):
        root_role = root_art.get("reference")
    pool = [a for a in arts if in_scope(a)]
    if root_role:
        pool = [a for a in pool if _ont(a).get("role") == root_role]

    containers = [a for a in pool if _has(a, C["container"])]
    nodes = [a for a in pool if _has(a, C["node"]) and not _has(a, C["container"])]
    items = [a for a in pool if C.get("item") and _has(a, C["item"])] if p["summaries"] else []

    if root_art is not None and not root_role:
        if _has(root_art, C["container"]) or _has(root_art, C["node"]):
            containers = [root_art] if in_scope(root_art) else []
        else:
            containers = []

    children_of: dict[str, list[dict[str, Any]]] = {}
    for a in nodes:
        parent = _ont(a).get("parent")
        if parent:
            children_of.setdefault(parent, []).append(a)
    attach = C.get("attach") or "kr"
    items_of: dict[str, list[dict[str, Any]]] = {}
    for a in items:
        target = _ont(a).get(attach)
        if isinstance(target, str) and target:
            items_of.setdefault(target, []).append(a)

    fields = p["fields"]
    want_children = "children" in fields
    want_summaries = p["summaries"] and "summaries" in fields

    def node_out(a: dict[str, Any], level: int, parent: str | None, role: str | None, seen: set[str]):
        o = _ont(a)
        ref = a.get("reference")
        seen = seen | {ref}
        kids = sorted(
            [k for k in children_of.get(ref, []) if k.get("reference") not in seen],
            key=lambda k: _order_key({"order": _ont(k).get("order"), "name": k.get("name")}),
        )
        built = [node_out(k, level + 1, ref, role, seen) for k in kids]
        own = [it for it in items_of.get(ref, []) if role is None or _ont(it).get("role") == role]
        sub_items = list(own)
        for _rec, sub in built:
            sub_items.extend(sub)
        full = {
            "ref": ref,
            "name": a.get("name"),
            "code": o.get("code") or "",
            "short": o.get("short") or "",
            "level": level,
            "parent": parent,
            "order": o.get("order"),
        }
        rec: dict[str, Any] = {}
        for f in fields:
            if f in full:
                rec[f] = full[f]
            elif f == "children":
                if want_children:
                    rec["children"] = [r for r, _ in built]
            elif f == "summaries":
                if want_summaries:
                    # Container counts cover its whole subtree; a node covers its own subtree.
                    rec["summaries"] = _counts(_dedupe(sub_items))
            elif f in o and f not in ("class", "classes"):
                v = o[f]
                if isinstance(v, (str, int, float, bool)) or v is None:
                    rec[f] = v
        return rec, sub_items

    groups: dict[str | None, list[dict[str, Any]]] = {}
    for a in containers:
        groups.setdefault(_ont(a).get("role") or None, []).append(a)
    if scope.get("role") and scope["role"] not in groups:
        groups.setdefault(scope["role"], [])
    if root_role and root_role not in groups:
        groups.setdefault(root_role, [])

    trees = []
    for role_ref, conts in groups.items():
        role_art = by_ref.get(role_ref) if role_ref else None
        conts = sorted(conts, key=lambda a: _order_key({"order": _ont(a).get("order"), "name": a.get("name")}))
        trees.append({
            "role": role_ref,
            "roleName": role_art.get("name") if role_art else None,
            "_order": _order_key({"order": _ont(role_art).get("order") if role_art else None,
                                  "name": (role_art or {}).get("name") or role_ref or ""}),
            "nodes": [node_out(a, 0, None, role_ref, set())[0] for a in conts],
        })
    trees.sort(key=lambda t: t.pop("_order"))

    preset = PRESETS[p["shape"]]
    label = p["label"] or preset["label"] or C["container"]
    hint = p["hint"] or preset["hint"] or f"点{C['node']}看挂在上面的事"
    empty = p.get("emptyText") or preset["empty"] or f"还没有这类结构（{C['container']}）。"
    return {
        "shapeLabel": label,
        "hint": hint,
        "emptyText": empty,
        "trees": trees,
    }


def _dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[int] = set()
    out = []
    for it in items:
        if id(it) in seen:
            continue
        seen.add(id(it))
        out.append(it)
    return out


# ---------- cache ----------
# key = (store path, (mtime_ns, size), normalized params) → (computed monotonic time, result)
_CACHE: dict[tuple[str, tuple[int, int], str], tuple[float, dict[str, Any]]] = {}
_LOCK = threading.Lock()


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def _store_sig(path: Path) -> tuple[int, int]:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, -1)


def query(raw: dict[str, Any], path: Path | None = None, *, now: float | None = None) -> dict[str, Any]:
    p = normalize_params(raw)
    store_path = path or S.resolve_store_path()
    sig = _store_sig(store_path)
    keyed = {k: v for k, v in p.items() if k not in ("refresh", "maxAgeSec")}
    key = (str(store_path), sig, json.dumps(keyed, ensure_ascii=False, sort_keys=True))
    t = time.monotonic() if now is None else now
    max_age = p["maxAgeSec"]

    if not p["refresh"] and max_age > 0:
        with _LOCK:
            hit = _CACHE.get(key)
        if hit and (t - hit[0]) < max_age:
            out = dict(hit[1])
            out["cached"] = True
            out["maxAgeSec"] = max_age
            return out

    built = build(S.load_store(store_path), p)
    C = p["classes"]
    result = {
        "ok": True,
        "shape": p["shape"],
        "shapeLabel": built["shapeLabel"],
        "hint": built["hint"],
        "emptyText": built["emptyText"],
        "scope": p["scope"],
        "classes": {k: C[k] for k in ("container", "node", "item", "role", "attach")},
        "fields": p["fields"],
        "cached": False,
        "computedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "maxAgeSec": max_age,
        "trees": built["trees"],
    }
    with _LOCK:
        # The store changed → every entry for its older versions is dead.
        for k in [k for k in _CACHE if k[0] == key[0] and k[1] != sig]:
            _CACHE.pop(k, None)
        while len(_CACHE) >= CACHE_LIMIT:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = (t, result)
    return dict(result)
