#!/usr/bin/env python3
"""Shared JSON Artifact store for the platform adapter."""

from __future__ import annotations

import contextlib
import fcntl
import functools
import inspect
import json
import os
import re
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any



def resolve_store_path(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("ARTIFACT_STORE")
    if env:
        return Path(env).expanduser().resolve()
    # Default: ~/.artifact-platform/store.json (returned even if missing).
    return (Path.home() / ".artifact-platform" / "store.json").resolve()


def load_store(path: Path | None = None) -> dict[str, Any]:
    p = path or resolve_store_path()
    if not p.exists():
        return {"version": 1, "artifacts": [], "views": [], "series": [], "pages": []}
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        data = {"version": 1, "artifacts": [], "views": [], "series": []}
    data.setdefault("version", 1)
    data.setdefault("artifacts", [])
    data.setdefault("views", [])
    data.setdefault("series", [])
    data.setdefault("pages", [])
    if not isinstance(data["artifacts"], list):
        data["artifacts"] = []
    if not isinstance(data["views"], list):
        data["views"] = []
    if not isinstance(data["series"], list):
        data["series"] = []
    if not isinstance(data["pages"], list):
        data["pages"] = []
    return data


_LOCK_STATE = threading.local()


def _lock_path(p: Path) -> Path:
    return p.with_name(p.name + ".lock")


@contextlib.contextmanager
def store_lock(path: Path | None = None):
    """Exclusive cross-process/cross-thread lock on <store>.lock (fcntl.flock).

    Re-entrant within the same thread, so a locked read-modify-write can call
    save_store() without deadlocking.
    """
    p = Path(path or resolve_store_path())
    key = str(p.resolve())
    held = getattr(_LOCK_STATE, "held", None)
    if held is None:
        held = _LOCK_STATE.held = {}
    if key in held:
        held[key][1] += 1
        try:
            yield
        finally:
            held[key][1] -= 1
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(_lock_path(p)), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        held[key] = [fd, 1]
        try:
            yield
        finally:
            held.pop(key, None)
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def locked_store(fn):
    """Hold store_lock around a whole load → modify → save, so concurrent
    writers never lose each other's updates."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        bound = sig.bind_partial(*args, **kwargs)
        p = bound.arguments.get("path") or resolve_store_path()
        with store_lock(p):
            return fn(*args, **kwargs)

    return wrapper


def save_store(data: dict[str, Any], path: Path | None = None) -> Path:
    p = path or resolve_store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with store_lock(p):
        # Unique temp file per write (never a shared "<store>.tmp"), fsync, then atomic replace.
        fd, tmp_name = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            if p.exists():
                try:
                    os.chmod(tmp_name, p.stat().st_mode & 0o777)
                except OSError:
                    pass
            os.replace(tmp_name, p)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise
    return p



_SURFACE_ALIASES = {
    "dark": "dark",
    "black": "dark",
    "黑": "dark",
    "黑色": "dark",
    "黑底": "dark",
    "light": "light",
    "white": "light",
    "白": "light",
    "白色": "light",
    "白底": "light",
    "ivory": "ivory",
    "cream": "ivory",
    "offwhite": "ivory",
    "off-white": "ivory",
    "off white": "ivory",
    "米白": "ivory",
    "米白色": "ivory",
}


def normalize_surface(raw: Any) -> str:
    """Map aliases to dark|light|ivory. Unrecognized or empty → ""."""
    s = str(raw or "").strip().lower()
    if not s:
        return ""
    return _SURFACE_ALIASES.get(s, "")


def public_theme(theme: Any) -> dict[str, Any]:
    if not isinstance(theme, dict):
        return {}
    out = dict(theme)
    surface = normalize_surface(out.get("surface"))
    if surface:
        out["surface"] = surface
    elif "surface" in out:
        out.pop("surface", None)
    return out


def get_theme(path: Path | None = None) -> dict[str, Any]:
    store = load_store(path)
    raw = store.get("theme") if isinstance(store.get("theme"), dict) else {}
    return {"ok": True, "theme": public_theme(raw)}


@locked_store
def upsert_theme(
    theme: dict[str, Any] | None = None,
    surface: Any = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Merge store.theme (panel page surface). Does not touch views or artifacts.

    surface aliases normalize to dark|light|ivory. dark (or empty) drops the
    field so the panel stays on the default black page. Unrecognized surface
    values are ignored and leave the existing surface unchanged. Other theme
    keys are merged and kept.
    """
    p = path or resolve_store_path()
    store = load_store(p)
    current = dict(store.get("theme") or {}) if isinstance(store.get("theme"), dict) else {}
    incoming = dict(theme) if isinstance(theme, dict) else {}
    if surface is not None:
        incoming["surface"] = surface
    if "surface" in incoming:
        raw = incoming.get("surface")
        norm = normalize_surface(raw)
        if raw is None or str(raw).strip() == "" or norm == "dark":
            current.pop("surface", None)
        elif norm:
            current["surface"] = norm
        # unrecognized: keep existing surface
        for k, v in incoming.items():
            if k == "surface":
                continue
            current[k] = v
    else:
        current.update(incoming)
    store["theme"] = current
    save_store(store, p)
    return {"ok": True, "action": "updated", "theme": public_theme(current), "store": str(p)}


def find_by_reference(arts: list[dict[str, Any]], reference: str) -> dict[str, Any] | None:
    for a in arts:
        if a.get("reference") == reference:
            return a
    return None


def find_by_name(arts: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [a for a in arts if a.get("name") == name]


def find_by_id(arts: list[dict[str, Any]], id_: str) -> dict[str, Any] | None:
    for a in arts:
        if a.get("id") == id_:
            return a
    return None


def find_one(arts: list[dict[str, Any]], *, reference: str | None = None,
             name: str | None = None, id_: str | None = None) -> dict[str, Any] | None:
    if reference:
        return find_by_reference(arts, reference)
    if id_:
        return find_by_id(arts, id_)
    if name:
        matches = find_by_name(arts, name)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError("multiple name matches; pass reference or id")
    return None


def collect_class_names(store: dict[str, Any]) -> list[str]:
    names: set[str] = set()
    for a in store.get("artifacts") or []:
        ont = a.get("ontology") or {}
        classes = ont.get("class") or ont.get("classes")
        if classes is None:
            continue
        if isinstance(classes, list):
            for c in classes:
                if isinstance(c, str) and c.strip():
                    names.add(c.strip())
        elif isinstance(classes, str) and classes.strip():
            names.add(classes.strip())
    return sorted(names)


def class_list(art: dict[str, Any]) -> list[str]:
    ont = art.get("ontology") or {}
    classes = ont.get("class") or ont.get("classes") or []
    if isinstance(classes, str):
        return [classes] if classes.strip() else []
    if isinstance(classes, list):
        return [c for c in classes if isinstance(c, str) and c.strip()]
    return []


def signal_list(art: dict[str, Any]) -> list[str]:
    ont = art.get("ontology") or {}
    sig = ont.get("signal") or ont.get("signals")
    if sig is None:
        return []
    if isinstance(sig, str):
        return [sig] if sig.strip() else []
    if isinstance(sig, list):
        out: list[str] = []
        for s in sig:
            if isinstance(s, str) and s.strip():
                out.append(s.strip())
            elif isinstance(s, dict) and s.get("name"):
                out.append(str(s["name"]))
        return out
    if isinstance(sig, dict) and sig.get("name"):
        return [str(sig["name"])]
    return []


def _merge_ontology(ontology: dict[str, Any], key: str, value: Any) -> None:
    """One key of attach_ontology. class/signal strings append; None removes the key."""
    if value is None:
        ontology.pop(key, None)
        return
    if key in ("class", "classes") and isinstance(value, str):
        existing = ontology.get("class")
        if existing is None:
            ontology["class"] = [value]
        elif isinstance(existing, list):
            if value not in existing:
                existing.append(value)
        else:
            ontology["class"] = [existing] if existing == value else [existing, value]
    elif key in ("signal", "signals") and isinstance(value, str):
        existing = ontology.get("signal")
        if existing is None:
            ontology["signal"] = value
        elif isinstance(existing, list):
            if value not in existing:
                existing.append(value)
        elif existing != value:
            ontology["signal"] = [existing, value]
        else:
            ontology["signal"] = existing
    else:
        ontology[key] = value


@locked_store
def upsert_artifact(
    name: str,
    reference: str | None = None,
    kind: str | None = None,
    path: Path | None = None,
    ontology: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create/update Name+Reference. Optional ontology={k: v} is merged key by key
    with attach_ontology semantics (class appends; value None removes the key)."""
    if not name or not str(name).strip():
        raise ValueError("name required")
    name = str(name).strip()
    reference = (reference or "").strip() or f"art://{uuid.uuid4()}"
    p = path or resolve_store_path()
    store = load_store(p)
    arts = store["artifacts"]
    existing = find_by_reference(arts, reference)
    if existing is not None:
        existing["name"] = name
        existing["reference"] = reference
        if kind:
            existing["kind"] = kind
        art = existing
        action = "updated"
    else:
        art = {
            "id": str(uuid.uuid4()),
            "name": name,
            "reference": reference,
            "ontology": {},
        }
        if kind:
            art["kind"] = kind
        arts.append(art)
        action = "created"
    if isinstance(ontology, dict) and ontology:
        ont = art.get("ontology")
        if not isinstance(ont, dict):
            ont = {}
            art["ontology"] = ont
        for k, v in ontology.items():
            if k:
                _merge_ontology(ont, str(k), v)
    save_store(store, p)
    return {"ok": True, "action": action, "artifact": art, "store": str(p)}


@locked_store
def attach_ontology(
    key: str,
    value: Any,
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    if not key:
        raise ValueError("key required")
    p = path or resolve_store_path()
    store = load_store(p)
    art = find_one(store["artifacts"], reference=reference, name=name, id_=id_)
    if art is None:
        raise ValueError("artifact not found")
    ontology = art.setdefault("ontology", {})
    if not isinstance(ontology, dict):
        ontology = {}
        art["ontology"] = ontology
    _merge_ontology(ontology, key, value)
    save_store(store, p)
    return {"ok": True, "action": "attached", "artifact": art, "store": str(p)}


def query_artifacts(
    *,
    name: str | None = None,
    reference: str | None = None,
    class_name: str | None = None,
    key: str | None = None,
    value: Any = None,
    path: Path | None = None,
) -> dict[str, Any]:
    p = path or resolve_store_path()
    store = load_store(p)
    hits = list(store["artifacts"])
    if name:
        needle = str(name).lower()
        hits = [a for a in hits if needle in str(a.get("name", "")).lower()]
    if reference:
        needle = str(reference)
        hits = [a for a in hits if needle in str(a.get("reference", ""))]
    if class_name:
        cn = class_name
        filtered = []
        for a in hits:
            if cn in class_list(a):
                filtered.append(a)
        hits = filtered
    if key:
        filtered = []
        for a in hits:
            ont = a.get("ontology") or {}
            if key not in ont:
                continue
            if value is not None and ont.get(key) != value:
                continue
            filtered.append(a)
        hits = filtered
    return {"ok": True, "count": len(hits), "artifacts": hits, "store": str(p)}


def resolve_artifact(
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    p = path or resolve_store_path()
    store = load_store(p)
    arts = store["artifacts"]
    hits: list[dict[str, Any]] = []
    if reference:
        found = find_by_reference(arts, reference)
        if found:
            hits.append(found)
    elif name:
        hits = find_by_name(arts, name)
    elif id_:
        found = find_by_id(arts, id_)
        if found:
            hits.append(found)
    else:
        raise ValueError("provide reference, name, or id")
    return {"ok": True, "count": len(hits), "artifacts": hits, "store": str(p)}


def _store_class_entries(store: dict[str, Any]) -> list[dict[str, Any]]:
    """Read-only view of an optional store['classes'] collection (list of names or dicts)."""
    raw = store.get("classes")
    out: list[dict[str, Any]] = []
    if isinstance(raw, dict):
        raw = [dict(v, name=v.get("name") or k) if isinstance(v, dict) else {"name": k} for k, v in raw.items()]
    if not isinstance(raw, list):
        return out
    for c in raw:
        if isinstance(c, str) and c.strip():
            out.append({"name": c.strip()})
        elif isinstance(c, dict) and str(c.get("name") or "").strip():
            out.append(c)
    return out


def platform_classes(store: dict[str, Any]) -> list[dict[str, Any]]:
    """Platform classes from the store: explicit store['classes'] entries plus
    classes named on artifacts' ontology.class. Read-only; never writes."""
    by_name: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for entry in _store_class_entries(store):
        name = str(entry["name"]).strip()
        if name in by_name:
            continue
        item = {k: v for k, v in entry.items() if k not in ("instances", "status", "count")}
        item.update({
            "id": str(entry.get("id") or name),
            "name": name,
            "reference": entry.get("reference") or f"class://{name}",
            "desc": str(entry.get("desc") or entry.get("description") or ""),
            "noun": entry.get("noun") or "实例",
        })
        by_name[name] = item
        order.append(name)
    for name in collect_class_names(store):
        if name not in by_name:
            by_name[name] = {"id": name, "name": name, "reference": f"class://{name}", "desc": "", "noun": "实例"}
            order.append(name)
    for item in by_name.values():
        item["instances"] = []
        item["status"] = {}
    for a in store.get("artifacts") or []:
        st = str((a.get("ontology") or {}).get("status") or "")
        for cn in class_list(a):
            item = by_name.get(cn.strip())
            if item is None:
                continue
            item["instances"].append({"reference": a.get("reference"), "name": a.get("name"), "kind": a.get("kind")})
            if st:
                item["status"][st] = item["status"].get(st, 0) + 1
    out = []
    for name in order:
        item = by_name[name]
        item["count"] = len(item["instances"])
        out.append(item)
    return out


def list_classes(path: Path | None = None) -> dict[str, Any]:
    p = path or resolve_store_path()
    store = load_store(p)
    items = platform_classes(store)
    return {
        "ok": True,
        "classes": [c["name"] for c in items],
        "items": items,
        "store": str(p),
    }


_UTTER_PATTERNS = [
    # 把「X」建成 Artifact，挂上 Y 类
    re.compile(
        r"(?:把|将)?[「\"“]?(.+?)[」\"”]?(?:建成|创建成|建成一个|创建为|建成一个|登记为|当作)?\s*"
        r"(?:一个)?(?:Artifact|artifact|工件)?[，,\s]*(?:挂上|挂载|挂|类\s*[=＝]\s*|类是)?"
        r"[「\"“]?([^」\"”类]+?)[」\"”]?\s*类?",
        re.I,
    ),
]


def parse_utterance(text: str) -> dict[str, Any]:
    """Best-effort NL parse → {name, classes[], kind?, reference?}."""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("utterance empty")
    name: str | None = None
    classes: list[str] = []
    kind: str | None = None
    reference: str | None = None

    # explicit key=value crumbs
    m_ref = re.search(r"(?:reference|引用|ref)\s*[=：:]\s*(\S+)", raw, re.I)
    if m_ref:
        reference = m_ref.group(1).strip().rstrip("，。,.")
    m_kind = re.search(r"(虚|实)\s*(?:的)?\s*(?:Artifact|artifact)?", raw)
    if m_kind:
        kind = "virtual" if m_kind.group(1) == "虚" else "real"
    if re.search(r"虚\s*Artifact|虚拟", raw, re.I):
        kind = "virtual"

    m_class = re.search(
        r"(?:类\s*[=＝是为:：]\s*|挂上|挂载)\s*[「\"“]?([^」\"”，,。；;\n]+)[」\"”]?",
        raw,
    )
    if m_class:
        classes.append(m_class.group(1).strip().rstrip("类").strip())

    # Prefer quoted / book-title marks
    m_book = re.search(r"[《「\"“](.+?)[》」\"”]", raw)
    if m_book:
        name = m_book.group(1).strip()
    m_name = re.search(
        r"(?:把|将)\s*(?:这篇|这个|那个)?\s*[《「\"“]?(.+?)[》」\"”]?\s*(?:建成|创建|登记|当作)",
        raw,
    )
    if not name and m_name:
        name = m_name.group(1).strip()
        name = re.sub(r"^(?:这篇|这个|那个)\s*", "", name)
    if not name:
        m_name2 = re.search(
            r"[「\"“](.+?)[」\"”]\s*(?:是个|是一个|建成|创建)",
            raw,
        )
        if m_name2:
            name = m_name2.group(1).strip()
    if not name:
        # 「某某账号是个虚 Artifact，类=增长账号」
        m_name3 = re.search(
            r"^(.+?)(?:是个|是一个|当作)\s*(?:虚|实)?\s*(?:的)?\s*(?:Artifact|artifact)",
            raw,
            re.I,
        )
        if m_name3:
            name = m_name3.group(1).strip().strip("「」\"“”")
    if not name:
        # fallback: first quoted or whole short phrase before comma
        m_q = re.search(r"[「\"“](.+?)[」\"”]", raw)
        if m_q:
            name = m_q.group(1).strip()
        else:
            name = re.split(r"[，,。；;\n]", raw)[0].strip()
            name = re.sub(r"(建成|创建|登记|挂上|挂载).*$", "", name).strip()

    if not name:
        raise ValueError("could not parse name from utterance")

    # strip trailing class crumbs from name
    name = re.sub(r"[，,]\s*类.*$", "", name).strip()
    classes = [c for c in classes if c and c != name]
    return {"name": name, "classes": classes, "kind": kind, "reference": reference, "utterance": raw}


def create_from_utterance(text: str, path: Path | None = None) -> dict[str, Any]:
    parsed = parse_utterance(text)
    result = upsert_artifact(
        parsed["name"],
        reference=parsed.get("reference"),
        kind=parsed.get("kind"),
        path=path,
    )
    art = result["artifact"]
    attached = []
    for cn in parsed.get("classes") or []:
        att = attach_ontology(
            "class",
            cn,
            reference=art["reference"],
            path=path,
        )
        attached.append(cn)
        art = att["artifact"]
    return {
        "ok": True,
        "action": result["action"],
        "parsed": parsed,
        "attached_classes": attached,
        "artifact": art,
        "store": result["store"],
        "note": "NL helper; prefer upsert_artifact + attach_ontology when parsing is uncertain",
    }


def public_artifact(art: dict[str, Any]) -> dict[str, Any]:
    """UI-friendly projection."""
    return {
        "id": art.get("id"),
        "name": art.get("name"),
        "reference": art.get("reference"),
        "kind": art.get("kind"),
        "classes": class_list(art),
        "signals": signal_list(art),
        "ontology": art.get("ontology") or {},
    }


KNOWN_BRICKS = (
    "canvas", "table", "board", "gallery", "timeline", "parallel", "trend",
    "signal-state", "harness", "tree", "doc",
)


def _as_selection(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x) for x in value]
    return [str(value)]


def _clean_layout(layout: dict[str, Any]) -> dict[str, Any]:
    out = dict(layout)
    out.pop("x", None)
    out.pop("y", None)
    for key in ("order", "columns", "gap"):
        if key in out and out[key] is not None:
            try:
                out[key] = int(out[key])
            except (TypeError, ValueError):
                pass
    return out


def _public_layout(layout: dict[str, Any]) -> dict[str, Any]:
    out = {
        "region": layout.get("region") or "main",
        "order": layout.get("order") if layout.get("order") is not None else 0,
        "columns": layout.get("columns") if layout.get("columns") is not None else 1,
        "gap": layout.get("gap") if layout.get("gap") is not None else None,
    }
    return out


def public_view(view: dict[str, Any]) -> dict[str, Any]:
    """UI-friendly View projection. Must surface parts/theme/interaction/state and layout.columns/gap."""
    layout = view.get("layout") if isinstance(view.get("layout"), dict) else {}
    bind = view.get("bind") if isinstance(view.get("bind"), dict) else {}
    filters = view.get("filters") if isinstance(view.get("filters"), list) else []
    parts = view.get("parts") if isinstance(view.get("parts"), list) else []
    theme = view.get("theme") if isinstance(view.get("theme"), dict) else {}
    interaction = view.get("interaction") if isinstance(view.get("interaction"), dict) else {}
    state = view.get("state") if isinstance(view.get("state"), dict) else {}
    state_out = dict(state)
    if "selection" not in state_out:
        state_out["selection"] = []
    return {
        "id": view.get("id"),
        "name": view.get("name"),
        "reference": view.get("reference"),
        "brick": view.get("brick"),
        "bind": bind,
        "layout": _public_layout(layout),
        "parts": parts,
        "theme": theme,
        "interaction": interaction,
        "state": state_out,
        "filters": filters,
        "title": view.get("title") or view.get("name"),
        "meta": view.get("meta") if isinstance(view.get("meta"), dict) else {},
    }


@locked_store
def upsert_view(
    name: str,
    *,
    reference: str | None = None,
    brick: str | None = None,
    bind: dict[str, Any] | None = None,
    layout: dict[str, Any] | None = None,
    filters: list[Any] | None = None,
    parts: list[Any] | None = None,
    theme: dict[str, Any] | None = None,
    interaction: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    if not name or not str(name).strip():
        raise ValueError("name required")
    name = str(name).strip()
    reference_in = (reference or "").strip()
    brick_in = (brick or "").strip() if brick is not None else None
    p = path or resolve_store_path()
    store = load_store(p)
    views = store["views"]
    existing = None
    if id_:
        existing = find_by_id(views, id_)
    if existing is None and reference_in:
        existing = find_by_reference(views, reference_in)
    layout_in = _clean_layout(layout) if isinstance(layout, dict) else None
    bind_in = bind if isinstance(bind, dict) else None
    filters_in = filters if isinstance(filters, list) else None
    parts_in = parts if isinstance(parts, list) else None
    theme_in = theme if isinstance(theme, dict) else None
    interaction_in = interaction if isinstance(interaction, dict) else None
    state_in = state if isinstance(state, dict) else None

    if existing is not None:
        existing["name"] = name
        if reference_in:
            existing["reference"] = reference_in
        if brick_in:
            existing["brick"] = brick_in
        if bind_in is not None:
            existing["bind"] = bind_in
        if layout_in is not None:
            prev = existing.get("layout") if isinstance(existing.get("layout"), dict) else {}
            merged = dict(prev)
            merged.update(layout_in)
            existing["layout"] = _clean_layout(merged)
        if filters_in is not None:
            existing["filters"] = filters_in
        if parts_in is not None:
            existing["parts"] = parts_in
        if theme_in is not None:
            existing["theme"] = theme_in
        if interaction_in is not None:
            existing["interaction"] = interaction_in
        if state_in is not None:
            prev_state = existing.get("state") if isinstance(existing.get("state"), dict) else {}
            merged_state = dict(prev_state)
            merged_state.update(state_in)
            if "selection" in state_in:
                merged_state["selection"] = _as_selection(state_in.get("selection"))
            existing["state"] = merged_state
        view = existing
        action = "updated"
    else:
        layout_out = {
            "region": "main",
            "order": 0,
            "columns": 1,
        }
        if layout_in is not None:
            layout_out.update(layout_in)
            layout_out["region"] = layout_out.get("region") or "main"
            if layout_out.get("order") is None:
                layout_out["order"] = 0
            if layout_out.get("columns") is None:
                layout_out["columns"] = 1
        layout_out = _clean_layout(layout_out)
        state_out = dict(state_in) if state_in is not None else {}
        if "selection" in state_out:
            state_out["selection"] = _as_selection(state_out.get("selection"))
        else:
            state_out["selection"] = []
        view = {
            "id": str(uuid.uuid4()),
            "name": name,
            "reference": reference_in or f"view://{uuid.uuid4()}",
            "brick": brick_in or "table",
            "bind": bind_in if bind_in is not None else {},
            "layout": layout_out,
            "parts": parts_in if parts_in is not None else [],
            "theme": theme_in if theme_in is not None else {},
            "interaction": interaction_in if interaction_in is not None else {},
            "state": state_out,
            "filters": filters_in if filters_in is not None else [],
        }
        views.append(view)
        action = "created"
    save_store(store, p)
    return {"ok": True, "action": action, "view": view, "store": str(p)}


@locked_store
def update_view_state(
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    selection: Any = None,
    state: dict[str, Any] | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Write only this View's runtime state (selection). Do not rewrite parts/layout."""
    p = path or resolve_store_path()
    store = load_store(p)
    view = find_one(store.get("views") or [], reference=reference, name=name, id_=id_)
    if view is None:
        raise ValueError("view not found")
    cur = view.get("state") if isinstance(view.get("state"), dict) else {}
    new_state = dict(cur)
    if isinstance(state, dict):
        for k, v in state.items():
            if k == "selection":
                new_state["selection"] = _as_selection(v)
            else:
                new_state[k] = v
    if selection is not None:
        new_state["selection"] = _as_selection(selection)
    if "selection" not in new_state:
        new_state["selection"] = []
    view["state"] = new_state
    save_store(store, p)
    return {"ok": True, "action": "updated", "view": view, "store": str(p)}


def query_views(
    *,
    name: str | None = None,
    reference: str | None = None,
    brick: str | None = None,
    region: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    p = path or resolve_store_path()
    store = load_store(p)
    hits = list(store.get("views") or [])
    if name:
        needle = str(name).lower()
        hits = [v for v in hits if needle in str(v.get("name", "")).lower()]
    if reference:
        needle = str(reference)
        hits = [v for v in hits if needle in str(v.get("reference", ""))]
    if brick:
        hits = [v for v in hits if str(v.get("brick") or "") == brick]
    if region:
        hits = [v for v in hits if str((v.get("layout") or {}).get("region") or "main") == region]

    def sort_key(v: dict[str, Any]) -> tuple:
        layout = v.get("layout") or {}
        order = layout.get("order")
        try:
            order_n = int(order)
        except (TypeError, ValueError):
            order_n = 0
        return (order_n, str(v.get("name") or ""))

    hits.sort(key=sort_key)
    return {"ok": True, "count": len(hits), "views": hits, "store": str(p)}


def resolve_view(
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    p = path or resolve_store_path()
    store = load_store(p)
    views = store.get("views") or []
    hits: list[dict[str, Any]] = []
    if reference:
        found = find_by_reference(views, reference)
        if found:
            hits.append(found)
    elif name:
        hits = find_by_name(views, name)
    elif id_:
        found = find_by_id(views, id_)
        if found:
            hits.append(found)
    else:
        raise ValueError("provide reference, name, or id")
    return {"ok": True, "count": len(hits), "views": hits, "store": str(p)}


@locked_store
def delete_view(
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Remove one View from the same store the panel reads. Does not touch artifacts."""
    p = path or resolve_store_path()
    store = load_store(p)
    views = list(store.get("views") or [])
    found = None
    if reference:
        found = find_by_reference(views, reference)
    elif name:
        hits = find_by_name(views, name)
        if len(hits) > 1:
            raise ValueError("name matches more than one view; pass reference")
        found = hits[0] if hits else None
    elif id_:
        found = find_by_id(views, id_)
    else:
        raise ValueError("provide reference, name, or id")
    if not found:
        raise ValueError("view not found")
    fid = found.get("id")
    fref = found.get("reference")
    store["views"] = [
        v for v in views
        if not (
            (fid and v.get("id") == fid)
            or (fref and v.get("reference") == fref)
            or v is found
        )
    ]
    save_store(store, p)
    return {"ok": True, "action": "deleted", "view": public_view(found), "store": str(p)}


# ---------------------------------------------------------------------------
# Delete one Artifact (agent-board 增删卡片／工作项要用)
# ---------------------------------------------------------------------------

@locked_store
def delete_artifact(
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Remove exactly one Artifact by reference / id / unique name. Never bulk."""
    p = path or resolve_store_path()
    store = load_store(p)
    arts = store["artifacts"]
    if not (reference or name or id_):
        raise ValueError("provide reference, name, or id")
    found = find_one(arts, reference=reference, name=name, id_=id_)
    if found is None:
        raise ValueError("artifact not found")
    store["artifacts"] = [a for a in arts if a is not found]
    save_store(store, p)
    return {"ok": True, "action": "deleted", "artifact": found, "store": str(p)}


# ---------------------------------------------------------------------------
# Page（业务页）：店根 pages[]，字段与 View 同类，导航从这里动态列出
# ---------------------------------------------------------------------------

PAGE_BRICKS = ("canvas", "agent-board")


def page_href(page: dict[str, Any]) -> str:
    from urllib.parse import quote
    return "page.html?ref=" + quote(str(page.get("reference") or ""), safe="")


def public_page(page: dict[str, Any]) -> dict[str, Any]:
    layout = page.get("layout") if isinstance(page.get("layout"), dict) else {}
    state = page.get("state") if isinstance(page.get("state"), dict) else {}
    return {
        "id": page.get("id"),
        "name": page.get("name"),
        "reference": page.get("reference"),
        "brick": page.get("brick") or "",
        "bind": page.get("bind") if isinstance(page.get("bind"), dict) else {},
        "layout": {
            "order": layout.get("order") if layout.get("order") is not None else 0,
            "columns": layout.get("columns") if layout.get("columns") is not None else 1,
            "gap": layout.get("gap"),
            **{k: v for k, v in layout.items() if k not in ("order", "columns", "gap")},
        },
        "parts": page.get("parts") if isinstance(page.get("parts"), list) else [],
        "theme": page.get("theme") if isinstance(page.get("theme"), dict) else {},
        "state": dict(state),
        "filters": page.get("filters") if isinstance(page.get("filters"), list) else [],
        "href": page_href(page),
    }


def _find_page(pages: list[dict[str, Any]], *, reference: str | None = None,
               name: str | None = None, id_: str | None = None) -> dict[str, Any] | None:
    if reference:
        hit = find_by_reference(pages, reference)
        if hit is None and "://" not in reference:
            hit = find_by_reference(pages, "page://" + reference)
        return hit
    return find_one(pages, name=name, id_=id_)


def _next_page_order(pages: list[dict[str, Any]]) -> int:
    best = 0
    for pg in pages:
        try:
            best = max(best, int((pg.get("layout") or {}).get("order") or 0))
        except (TypeError, ValueError):
            continue
    return best + 1


@locked_store
def upsert_page(
    name: str | None = None,
    *,
    reference: str | None = None,
    brick: str | None = None,
    bind: dict[str, Any] | None = None,
    layout: dict[str, Any] | None = None,
    parts: list[Any] | None = None,
    theme: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
    filters: list[Any] | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Create or update one Page. Like upsert_view: omitted fields keep their value;
    layout and state merge key by key; parts/bind/theme/filters replace when passed.
    name may be omitted when updating an existing page (by reference or id)."""
    p = path or resolve_store_path()
    store = load_store(p)
    pages = store["pages"]
    ref_in = (reference or "").strip()
    if ref_in and "://" not in ref_in:
        ref_in = "page://" + ref_in
    name_in = str(name).strip() if name is not None and str(name).strip() else None
    existing = None
    if id_:
        existing = find_by_id(pages, id_)
    if existing is None and ref_in:
        existing = find_by_reference(pages, ref_in)
    if existing is None and not ref_in and not id_ and name_in:
        same = find_by_name(pages, name_in)
        if len(same) == 1:
            existing = same[0]
    layout_in = _clean_layout(layout) if isinstance(layout, dict) else None
    if existing is not None:
        if name_in:
            existing["name"] = name_in
        if brick is not None:
            existing["brick"] = str(brick).strip()
        if isinstance(bind, dict):
            existing["bind"] = bind
        if layout_in is not None:
            merged = dict(existing.get("layout") or {})
            merged.update(layout_in)
            existing["layout"] = _clean_layout(merged)
        if isinstance(parts, list):
            existing["parts"] = parts
        if isinstance(theme, dict):
            existing["theme"] = theme
        if isinstance(state, dict):
            merged_state = dict(existing.get("state") or {})
            merged_state.update(state)
            existing["state"] = merged_state
        if isinstance(filters, list):
            existing["filters"] = filters
        page = existing
        action = "updated"
    else:
        if not name_in:
            raise ValueError("name required")
        lay = {"order": _next_page_order(pages), "columns": 1}
        if layout_in:
            lay.update(layout_in)
        page = {
            "id": str(uuid.uuid4()),
            "name": name_in,
            "reference": ref_in or f"page://{uuid.uuid4()}",
            "brick": (str(brick).strip() if brick is not None else "") or "canvas",
            "bind": bind if isinstance(bind, dict) else {},
            "layout": _clean_layout(lay),
            "parts": parts if isinstance(parts, list) else [],
            "theme": theme if isinstance(theme, dict) else {},
            "state": dict(state) if isinstance(state, dict) else {},
            "filters": filters if isinstance(filters, list) else [],
        }
        pages.append(page)
        action = "created"
    save_store(store, p)
    return {"ok": True, "action": action, "page": page, "store": str(p)}


@locked_store
def update_page_state(
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    state: dict[str, Any] | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Merge only the passed state keys into page.state. parts/layout/bind untouched."""
    p = path or resolve_store_path()
    store = load_store(p)
    page = _find_page(store["pages"], reference=reference, name=name, id_=id_)
    if page is None:
        raise ValueError("page not found")
    cur = dict(page.get("state") or {})
    if isinstance(state, dict):
        cur.update(state)
    page["state"] = cur
    save_store(store, p)
    return {"ok": True, "action": "updated", "page": page, "store": str(p)}


def query_pages(
    *,
    name: str | None = None,
    reference: str | None = None,
    brick: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    p = path or resolve_store_path()
    store = load_store(p)
    hits = list(store["pages"])
    if name:
        needle = str(name).lower()
        hits = [x for x in hits if needle in str(x.get("name", "")).lower()]
    if reference:
        hits = [x for x in hits if str(reference) in str(x.get("reference", ""))]
    if brick:
        hits = [x for x in hits if str(x.get("brick") or "") == brick]

    def key(pg: dict[str, Any]) -> int:
        try:
            return int((pg.get("layout") or {}).get("order") or 0)
        except (TypeError, ValueError):
            return 0

    hits.sort(key=key)  # stable: equal order keeps creation order
    return {"ok": True, "count": len(hits), "pages": hits, "store": str(p)}


def resolve_page(
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    p = path or resolve_store_path()
    store = load_store(p)
    pages = store["pages"]
    if reference:
        hit = _find_page(pages, reference=reference)
        hits = [hit] if hit else []
    elif id_:
        hit = find_by_id(pages, id_)
        hits = [hit] if hit else []
    elif name:
        hits = find_by_name(pages, name)
    else:
        raise ValueError("provide reference, name, or id")
    return {"ok": True, "count": len(hits), "pages": hits, "store": str(p)}


@locked_store
def delete_page(
    *,
    reference: str | None = None,
    name: str | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Remove one Page. Does not delete the Artifacts or Views it binds."""
    p = path or resolve_store_path()
    store = load_store(p)
    if not (reference or name or id_):
        raise ValueError("provide reference, name, or id")
    found = _find_page(store["pages"], reference=reference, name=name, id_=id_)
    if found is None:
        raise ValueError("page not found")
    store["pages"] = [x for x in store["pages"] if x is not found]
    save_store(store, p)
    return {"ok": True, "action": "deleted", "page": public_page(found), "store": str(p)}


def _clean_points(points: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(points, list):
        return out
    for pt in points:
        if not isinstance(pt, dict):
            continue
        if "t" not in pt or "v" not in pt:
            continue
        try:
            v_num = float(pt["v"])
        except (TypeError, ValueError):
            continue
        v: Any = int(v_num) if v_num.is_integer() else v_num
        out.append({"t": str(pt["t"]), "v": v})
    return out


def public_series(item: dict[str, Any]) -> dict[str, Any]:
    bind = item.get("bind") if isinstance(item.get("bind"), dict) else {}
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "reference": item.get("reference"),
        "color": item.get("color") or "#0a84ff",
        "unit": item.get("unit") or "",
        "bind": bind,
        "points": item.get("points") if isinstance(item.get("points"), list) else [],
    }


@locked_store
def upsert_series(
    name: str,
    *,
    reference: str | None = None,
    color: str | None = None,
    unit: str | None = None,
    bind: dict[str, Any] | None = None,
    points: list[Any] | None = None,
    id_: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    if not name or not str(name).strip():
        raise ValueError("name required")
    name = str(name).strip()
    reference_in = (reference or "").strip()
    p = path or resolve_store_path()
    store = load_store(p)
    items = store["series"]
    existing = None
    if id_:
        existing = find_by_id(items, id_)
    if existing is None and reference_in:
        existing = find_by_reference(items, reference_in)
    bind_in = bind if isinstance(bind, dict) else None
    points_in = _clean_points(points) if points is not None else None

    if existing is not None:
        existing["name"] = name
        if reference_in:
            existing["reference"] = reference_in
        if color is not None and str(color).strip():
            existing["color"] = str(color).strip()
        if unit is not None:
            existing["unit"] = str(unit)
        if bind_in is not None:
            existing["bind"] = bind_in
        if points_in is not None:
            existing["points"] = points_in
        item = existing
        action = "updated"
    else:
        item = {
            "id": str(uuid.uuid4()),
            "name": name,
            "reference": reference_in or f"series://{uuid.uuid4()}",
            "color": (str(color).strip() if color else "") or "#0a84ff",
            "unit": str(unit) if unit is not None else "",
            "bind": bind_in if bind_in is not None else {},
            "points": points_in if points_in is not None else [],
        }
        items.append(item)
        action = "created"
    save_store(store, p)
    return {"ok": True, "action": action, "series": item, "store": str(p)}


def query_series(
    *,
    name: str | None = None,
    reference: str | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    p = path or resolve_store_path()
    store = load_store(p)
    hits = list(store.get("series") or [])
    if name:
        needle = str(name).lower()
        hits = [s for s in hits if needle in str(s.get("name", "")).lower()]
    if reference:
        needle = str(reference)
        hits = [s for s in hits if needle in str(s.get("reference", ""))]
    hits.sort(key=lambda s: str(s.get("name") or ""))
    return {"ok": True, "count": len(hits), "series": hits, "store": str(p)}


# --- Natural-language View upsert (pattern-based, not an LLM) ---

_VIEW_INTENT_RE = re.compile(
    r"(?:任务)?看板|趋势图|趋势|时间轴|甘特图|进度条时间线|并行图|并行|泳道图|泳道|"
    r"只要\s*.+的表|表只显示|加(?:一个|一张|张)?表|"
    r"说明页|一页说明|工作台说明|文档页|文档块|说明文档|"
    r"(?:加|做|来)(?:一个|一张|一页|一段|个|张|页|段)?(?:说明|文档)|"
    r"目录树|工作台目录|"
    r"类业务卡|类卡|卡片墙|"
    r"每行\s*(?:\d+|[一二三四五六七八九十两])\s*(?:张|个|列|栏)|"
    r"改成\s*(?:每行\s*)?(?:\d+|[一二三四五六七八九十两])\s*(?:张|个|列|栏)|"
    r"紧凑卡片|(?:类卡|卡片).{0,12}紧凑|改成紧凑|紧凑(?:类卡|卡片)|"
    r"序列表|序列做成表|做成表",
    re.I,
)

_ARTIFACT_INTENT_RE = re.compile(
    r"(?:把|将).{0,60}(?:建成|创建成|登记为|当作).{0,24}(?:Artifact|artifact|工件)"
    r"|是个\s*(?:虚|实)?\s*(?:的)?\s*(?:Artifact|artifact)"
    r"|建成\s*(?:一个)?\s*(?:虚|实)?\s*(?:的)?\s*(?:Artifact|artifact)",
    re.I,
)

_CLASS_OPTIONAL_KINDS = {"doc", "tree", "class-cards", "class-cards-compact", "series-table"}

_CLASS_CARDS_PARTS = [
    {
        "id": "card",
        "type": "card-slot",
        "slots": {
            "kicker": "summary",
            "title": "name",
            "body": "desc",
            "status": "tasks",
            "action": {"kind": "open", "href": "overview-ledger.html?id={id}"},
        },
    }
]

_CLASS_CARDS_COMPACT_PARTS = [
    {
        "id": "card",
        "type": "card-slot",
        "slots": {
            "kicker": "summary",
            "title": "name",
            "action": {"kind": "open", "href": "overview-ledger.html?id={id}"},
        },
    }
]


def looks_like_view_utterance(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    if _ARTIFACT_INTENT_RE.search(raw) and not re.search(
        r"(?:任务)?看板|趋势图|时间轴|甘特图|进度条时间线|并行图|泳道图|泳道",
        raw,
    ):
        return False
    return bool(_VIEW_INTENT_RE.search(raw))


def _strip_class_token(name: str) -> str:
    s = (name or "").strip().strip("「」\"“”《》").strip()
    s = re.sub(r"[，,。；;\s]+$", "", s)
    if s.endswith("类") and len(s) > 1:
        s = s[:-1].strip()
    return s


def _guess_class_from_text(raw: str, store: dict[str, Any] | None = None) -> str | None:
    known = collect_class_names(store) if store is not None else []
    known_sorted = sorted(known, key=len, reverse=True)
    for cn in known_sorted:
        if cn and cn in raw:
            return cn
    return None


def _extract_class_phrase(raw: str, store: dict[str, Any] | None = None) -> str | None:
    known = _guess_class_from_text(raw, store)
    patterns = [
        r"给\s*(.+?)\s*(?:类)?\s*(?:加(?:一个|一张|一条|个|张|条)?|做(?:一个|一条|一张|个|条|张)?|来(?:一个|一张|一条)?)",
        r"只要\s*(.+?)\s*(?:类)?的表",
        r"表只显示\s*(.+?)$",
        r"(?:只显示|只要)\s*(.+?)\s*(?:类)?(?:的)?(?:表|看板|时间轴|甘特图|并行图|泳道图|趋势图)",
    ]
    for pat in patterns:
        m = re.search(pat, raw)
        if m:
            phrase = _strip_class_token(m.group(1))
            if phrase:
                if known and known in phrase:
                    return known
                return phrase
    return known


_CN_NUM = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


def _parse_count_token(tok: str) -> int | None:
    if (tok or "").isdigit():
        n = int(tok)
    else:
        n = _CN_NUM.get(tok)
    if n is not None and 1 <= n <= 12:
        return n
    return None


def _extract_columns(raw: str) -> int | None:
    m = re.search(
        r"(?:每行|改成(?:\s*每行)?)\s*(\d+|[一二三四五六七八九十两])\s*(?:张|个|列|栏)",
        raw,
    )
    if not m:
        return None
    return _parse_count_token(m.group(1))


def _explicit_signal(raw: str) -> str | None:
    m = re.search(r"绑(?:定)?信号\s*[=：: ]\s*([^\s，,。；;]+)", raw)
    if m:
        return m.group(1).strip().strip("「」\"“”")
    m = re.search(r"信号\s*[=：:]\s*([^\s，,。；;]+)", raw)
    if m:
        return m.group(1).strip().strip("「」\"“”")
    return None


def _trend_bits(raw: str) -> tuple[int | None, str | None]:
    days = None
    m_days = re.search(r"(\d+)\s*日", raw)
    if m_days:
        days = int(m_days.group(1))
    elif re.search(r"七日|一周|7天|七天", raw):
        days = 7
    signal = _explicit_signal(raw)
    if not signal:
        m = re.search(
            r"(?:(?:\d+\s*)?日\s*|(?:加一个|加一张|加张|一个|一张)\s*)"
            r"([^\s，,。；;]+?)\s*趋势图",
            raw,
        )
        if m:
            sig = m.group(1).strip()
            sig = re.sub(r"^(?:的)?", "", sig)
            if sig not in ("日", "个", "一张", "一个", "7日", "七日"):
                signal = sig
    return days, signal


def _series_signal_match(series: dict[str, Any], signal: str) -> bool:
    if not signal:
        return True
    name = str(series.get("name") or "")
    bind = series.get("bind") if isinstance(series.get("bind"), dict) else {}
    bsig = str(bind.get("signal") or "")
    if signal == bsig or signal in name or signal in bsig or bsig in signal:
        return True
    aliases = {
        "曝光": ["exposure", "exposure_7d"],
        "浏览量": ["views", "浏览"],
        "关注": ["follows", "follows_7d"],
        "互动": ["engagement", "engagement_7d"],
        "点赞": ["likes", "likes_7d"],
        "收藏": ["saves", "saves_7d"],
        "涨粉": ["followers", "followers_7d"],
    }
    for key, alts in aliases.items():
        bag = [key, *alts]
        if signal in bag or any(a in signal for a in bag):
            if any(a in name or a == bsig or a in bsig for a in bag):
                return True
    return False


def _match_series_for_view(
    store: dict[str, Any],
    class_name: str | None,
    signal: str | None,
) -> list[str]:
    arts = store.get("artifacts") or []
    class_refs = set()
    if class_name:
        for a in arts:
            if class_name in class_list(a):
                ref = a.get("reference")
                if ref:
                    class_refs.add(str(ref))
    hits: list[str] = []
    for s in store.get("series") or []:
        ref = s.get("reference")
        if not ref:
            continue
        bind = s.get("bind") if isinstance(s.get("bind"), dict) else {}
        bart = str(bind.get("artifact") or "")
        name = str(s.get("name") or "")
        if class_name:
            in_class = bart in class_refs or class_name in name
            if not in_class:
                continue
        if signal and not _series_signal_match(s, signal):
            continue
        hits.append(str(ref))
    return hits


def _all_series_refs(store: dict[str, Any]) -> list[str]:
    return [str(s.get("reference")) for s in (store.get("series") or []) if s.get("reference")]


def _next_view_order(views: list[dict[str, Any]]) -> int:
    best = 0
    for v in views:
        layout = v.get("layout") if isinstance(v.get("layout"), dict) else {}
        try:
            best = max(best, int(layout.get("order") or 0))
        except (TypeError, ValueError):
            pass
    return best + 1


def _find_similar_view(
    views: list[dict[str, Any]],
    brick: str,
    bind: dict[str, Any],
    reference: str | None = None,
) -> dict[str, Any] | None:
    if reference:
        for v in views:
            if str(v.get("reference") or "") == reference:
                return v
    want_class = bind.get("class")
    want_signal = str(bind.get("signal") or "")
    want_days = bind.get("windowDays")
    want_source = bind.get("source")
    want_series = bind.get("seriesRefs")
    compact = "compact" in str(reference or "")
    for v in views:
        if str(v.get("brick") or "") != brick:
            continue
        b = v.get("bind") if isinstance(v.get("bind"), dict) else {}
        vref = str(v.get("reference") or "")
        if brick in ("doc", "tree"):
            return v
        if brick == "canvas":
            if want_source and b.get("source") != want_source:
                continue
            is_compact = "compact" in vref or "紧凑" in str(v.get("name") or "")
            if is_compact == compact:
                return v
            continue
        if brick == "table" and want_series:
            if b.get("seriesRefs"):
                return v
            continue
        if brick in ("board", "table", "timeline", "parallel"):
            if want_class and b.get("class") == want_class:
                return v
        elif brick == "trend":
            if (
                want_class
                and b.get("class") == want_class
                and str(b.get("signal") or "") == want_signal
                and str(b.get("windowDays") or "") == str(want_days or "")
            ):
                return v
    return None


def parse_view_utterance(text: str, path: Path | None = None) -> dict[str, Any] | None:
    """Best-effort parse of a View request. None if this is not a View sentence."""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("utterance empty")
    if not looks_like_view_utterance(raw):
        return None

    p = path or resolve_store_path()
    store = load_store(p)
    class_name = _extract_class_phrase(raw, store)

    brick: str | None = None
    kind: str | None = None
    window_days: int | None = None
    signal: str | None = None
    columns: int | None = None
    bind: dict[str, Any] = {}
    layout: dict[str, Any] = {}
    parts: list[Any] | None = None
    theme: dict[str, Any] | None = None
    interaction: dict[str, Any] | None = None
    name: str | None = None
    reference: str | None = None

    if re.search(r"时间轴|甘特图|进度条时间线", raw):
        brick = "timeline"
        kind = "timeline"
    elif re.search(r"并行图|并行|泳道图|泳道", raw):
        brick = "parallel"
        kind = "parallel"
    elif re.search(r"趋势图|趋势", raw):
        brick = "trend"
        kind = "trend"
        window_days, signal = _trend_bits(raw)
        if window_days is None:
            window_days = 7
    elif re.search(r"(?:任务)?看板", raw):
        brick = "board"
        kind = "board"
    elif re.search(r"说明页|一页说明|工作台说明|文档页|文档块|说明文档|(?:加|做|来)(?:一个|一张|一页|一段|个|张|页|段)?(?:说明|文档)", raw):
        brick = "doc"
        kind = "doc"
        name = "工作台说明"
        reference = "view://workspace-doc"
        theme = {"accent": "violet"}
        parts = [
            {
                "id": "doc",
                "type": "doc-block",
                "blocks": [
                    {"type": "heading", "text": "这是用文档块拼的说明页，对象仍在店里"},
                    {"type": "paragraph", "text": "工作台按 View 定义摆零件，不在网页上拖坐标。"},
                ],
            }
        ]
    elif re.search(r"目录树|工作台目录", raw):
        brick = "tree"
        kind = "tree"
        name = "工作台目录"
        reference = "view://workspace-tree"
    elif re.search(r"紧凑卡片|(?:类卡|卡片).{0,12}紧凑|改成紧凑|紧凑(?:类卡|卡片)", raw):
        brick = "canvas"
        kind = "class-cards-compact"
        name = "类业务卡（紧凑）"
        reference = "view://class-cards-compact"
        bind = {"source": "classes"}
        layout = {"region": "main", "columns": 5, "gap": 12}
        parts = list(_CLASS_CARDS_COMPACT_PARTS)
        interaction = {"click": "open", "select": "multi", "drag": "none"}
    elif re.search(
        r"类业务卡|类卡|卡片墙|每行\s*(?:\d+|[一二三四五六七八九十两])\s*(?:张|个|列|栏)|改成\s*(?:每行\s*)?(?:\d+|[一二三四五六七八九十两])\s*(?:张|个|列|栏)",
        raw,
    ):
        brick = "canvas"
        kind = "class-cards"
        name = "类业务卡"
        reference = "view://class-cards"
        bind = {"source": "classes"}
        columns = _extract_columns(raw)
        layout = {"region": "main", "gap": 16}
        if columns:
            layout["columns"] = columns
        else:
            layout["columns"] = 5
        parts = list(_CLASS_CARDS_PARTS)
        interaction = {"click": "open", "select": "multi", "drag": "none"}
    elif re.search(r"序列表|序列做成表|把这些序列做成表", raw):
        brick = "table"
        kind = "series-table"
        name = "序列表"
        reference = "view://signal-series-table"
        signal = _explicit_signal(raw)
        series_refs = _match_series_for_view(store, class_name, signal) if (class_name or signal) else _all_series_refs(store)
        if not series_refs:
            series_refs = _all_series_refs(store)
        bind = {"seriesRefs": series_refs}
        if class_name:
            bind["class"] = class_name
        if signal:
            bind["signal"] = signal
    elif re.search(r"只要\s*.+的表|表只显示|加(?:一个|一张|张)?表|做成表", raw):
        brick = "table"
        kind = "table"

    if not brick:
        return None
    if not class_name and kind not in _CLASS_OPTIONAL_KINDS:
        return {
            "ok": False,
            "incomplete": True,
            "error": "could not parse class from utterance",
            "brick": brick,
            "utterance": raw,
        }

    if kind == "trend":
        bind = {"class": class_name}
        if signal:
            bind["signal"] = signal
        if window_days:
            bind["windowDays"] = window_days
        series_refs = _match_series_for_view(store, class_name, signal)
        if series_refs:
            bind["seriesRefs"] = series_refs
    elif kind in ("board", "table", "timeline", "parallel"):
        bind = {"class": class_name}

    if not name:
        if brick == "board":
            name = f"{class_name}任务看板"
        elif brick == "trend":
            sig_part = signal or "信号"
            days_part = f"{window_days}日" if window_days else ""
            name = f"{class_name}{days_part}{sig_part}趋势"
        elif brick == "table":
            name = f"{class_name}表"
        elif brick == "timeline":
            name = f"{class_name}时间轴"
        elif brick == "parallel":
            name = f"{class_name}并行图"
        else:
            name = raw[:24] or "未命名视图"

    if not reference:
        reference = f"view://{brick}-{class_name}"
        if brick == "trend":
            tail = "-".join(str(x) for x in (signal, window_days) if x)
            if tail:
                reference = f"view://trend-{class_name}-{tail}"

    parsed: dict[str, Any] = {
        "ok": True,
        "name": name,
        "reference": reference,
        "brick": brick,
        "bind": bind,
        "class_name": class_name,
        "signal": signal,
        "windowDays": window_days,
        "utterance": raw,
        "kind": kind,
    }
    if layout:
        parsed["layout"] = layout
    if parts is not None:
        parsed["parts"] = parts
    if theme is not None:
        parsed["theme"] = theme
    if interaction is not None:
        parsed["interaction"] = interaction
    if columns:
        parsed["columns"] = columns
    return parsed


@locked_store
def create_view_from_utterance(text: str, path: Path | None = None) -> dict[str, Any]:
    """Upsert a View from a rough Chinese sentence. Misses Artifact-style sentences."""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("utterance empty")
    p = path or resolve_store_path()
    parsed = parse_view_utterance(raw, path=p)
    if parsed is None:
        return {
            "ok": True,
            "matched": False,
            "error": "not a view utterance",
            "note": "这句话不像是要一张图／看板／表；如需建 Artifact，请走 create_from_utterance",
            "store": str(p),
        }
    if not parsed.get("ok"):
        return {
            "ok": False,
            "matched": True,
            "error": parsed.get("error") or "could not parse view utterance",
            "parsed": parsed,
            "store": str(p),
        }

    store = load_store(p)
    existing = _find_similar_view(
        store.get("views") or [],
        parsed["brick"],
        parsed.get("bind") or {},
        reference=parsed.get("reference"),
    )
    reference = (existing.get("reference") if existing else None) or parsed["reference"]
    name = parsed["name"]
    if existing and existing.get("name"):
        # Keep the already-published name if we are updating a known sample.
        name = existing["name"]
    layout = dict(parsed.get("layout") or {})
    parts = None
    theme = None
    interaction = None
    if existing is None:
        if "region" not in layout:
            layout["region"] = "main"
        if "order" not in layout:
            layout["order"] = _next_view_order(store.get("views") or [])
        parts = parsed.get("parts")
        theme = parsed.get("theme")
        interaction = parsed.get("interaction")
    else:
        # Update only an explicit columns patch. Never wipe parts/theme.
        if parsed.get("columns"):
            layout = {"columns": parsed["columns"]}
        else:
            layout = None
        parts = None
        theme = None
        interaction = None

    result = upsert_view(
        name,
        reference=reference,
        brick=parsed["brick"],
        bind=parsed.get("bind"),
        layout=layout,
        parts=parts,
        theme=theme,
        interaction=interaction,
        path=p,
    )
    return {
        "ok": True,
        "matched": True,
        "action": result["action"],
        "parsed": parsed,
        "view": result["view"],
        "store": result["store"],
        "note": "NL helper; pattern-based, not an LLM. Prefer upsert_view when the definition is already clear.",
    }
