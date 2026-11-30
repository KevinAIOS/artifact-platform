"""Structure proposal path: prompt → preview → confirmed apply.

Platform stays thin: it never calls a model. A harness-side AI reads the prompt
(docs/STRUCTURE_PROPOSE.md), reads the bot's standing + recent conversation, and
fills a proposal JSON. This module only:

    GET  /structure/prompt   → prompt text + template variables (read-only)
    POST /structure/preview  → validate proposal, fold it into a /structure-shaped
                               response with preview:// refs (never writes the store)
    POST /structure/apply    → confirmed=true only; idempotent upserts through
                               store.upsert_artifact / upsert_page, then returns the
                               real structure.query() result

Display always goes through GET /structure; there is no summary-only tree API.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import store as S
import structure as ST

# docs/ beside this module (flat layout) or one level up (split layout <repo>/docs/).
PROMPT_PATH = next((p for p in (Path(__file__).resolve().parent / "docs" / "STRUCTURE_PROPOSE.md",
                                Path(__file__).resolve().parent.parent / "docs" / "STRUCTURE_PROPOSE.md") if p.is_file()),
                   Path(__file__).resolve().parent.parent / "docs" / "STRUCTURE_PROPOSE.md")
TEMPLATE_VARS = {
    "standing": "岗位说明 / 角色设定（可空）",
    "transcript": "近期对话历史（完整或大致全文）",
    "scope": '可选的已有范围，JSON：{"page": "page://…", "role": "art://…"}',
}
SOURCE_MARK = "structure-propose"  # ontology.source on every object apply writes
PART_ID = "proposed-structure"
NEUTRAL_LABEL = "结构"
NEUTRAL_EMPTY = "还没有需要长期摆出来的结构。"
NEUTRAL_HINT = "确认新的结构提议后显示在这里"
# found=false writes no structure-tree part (an empty tree is not rendered at all), so
# no placeholder container/node class names are needed.
MAX_DEPTH = 3  # container + node + one optional sub-level
TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
ITEM_STATUSES = ("进行中", "阻塞", "暂停", "完成")

Err = ST.StructureError


# ---------- prompt ----------
def get_prompt() -> dict[str, Any]:
    try:
        text = PROMPT_PATH.read_text(encoding="utf-8")
    except OSError as e:
        raise Err(500, f"prompt file missing: {PROMPT_PATH}") from e
    return {
        "ok": True,
        "path": "docs/STRUCTURE_PROPOSE.md",
        "prompt": text,
        "template": TEMPLATE_VARS,
        "shapes": list(ST.SHAPES),
        "next": "AI 填好 proposal JSON → POST /structure/preview（不写店）→ 用户确认 → POST /structure/apply {proposal, confirmed:true, page, role}",
    }


def render_prompt(standing: str = "", transcript: str = "", scope: dict[str, Any] | None = None) -> str:
    import json
    text = get_prompt()["prompt"]
    return (text.replace("{{standing}}", standing.strip() or "（无）")
                .replace("{{scope}}", json.dumps(scope or {}, ensure_ascii=False))
                .replace("{{transcript}}", transcript.strip()))


# ---------- validation ----------
def _s(v: Any, field: str, *, required: bool = False) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise Err(400, f"{field} 必填")
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    if not isinstance(v, str):
        raise Err(400, f"{field} 必须是字符串")
    return v.strip()


def _order(v: Any, default: int, field: str) -> float | int:
    if v is None or v == "":
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise Err(400, f"{field}.order 必须是数字")
    return v


def _nodes(raw: Any, field: str, depth: int) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise Err(400, f"{field} 必须是数组")
    if depth > MAX_DEPTH:
        raise Err(400, f"{field}: 层级太深（最多 {MAX_DEPTH} 层：容器 / 节点 / 子节点）")
    out, names = [], set()
    for i, n in enumerate(raw):
        f = f"{field}[{i}]"
        if not isinstance(n, dict):
            raise Err(400, f"{f} 必须是对象")
        name = _s(n.get("name"), f"{f}.name", required=True)
        if name in names:
            raise Err(400, f"{f}.name 同一层重名：{name}")
        names.add(name)
        out.append({
            "name": name,
            "code": _s(n.get("code"), f"{f}.code"),
            "short": _s(n.get("short"), f"{f}.short"),
            "order": _order(n.get("order"), i + 1, f),
            "children": _nodes(n.get("children"), f"{f}.children", depth + 1),
        })
    return out


def _scope(proposal: dict[str, Any], body: dict[str, Any]) -> dict[str, str]:
    sc = proposal.get("scope") if isinstance(proposal.get("scope"), dict) else {}
    out = {}
    for k in ("page", "role"):
        v = _s(body.get(k), k) or _s(sc.get(k), f"scope.{k}")
        if v:
            out[k] = v
    if out.get("page") and not out["page"].startswith("page://"):
        raise Err(400, "page 必须是 page://… 引用")
    if out.get("role") and "://" not in out["role"]:
        raise Err(400, "role 必须是 art://… 引用")
    return out


def validate(proposal: Any, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Proposal JSON (as the prompt's contract) → normalized proposal. Raises 400."""
    body = body or {}
    if not isinstance(proposal, dict):
        raise Err(400, "proposal 必须是 JSON 对象")
    found = proposal.get("found")
    if not isinstance(found, bool):
        raise Err(400, "found 必须是 true 或 false")
    rationale = _s(proposal.get("rationale"), "rationale", required=True)
    empty_text = _s(proposal.get("emptyText"), "emptyText") or NEUTRAL_EMPTY
    trees_in = proposal.get("trees", [])
    items_in = proposal.get("items", [])
    if not isinstance(trees_in, list):
        raise Err(400, "trees 必须是数组")
    if not isinstance(items_in, list):
        raise Err(400, "items 必须是数组")
    scope = _scope(proposal, body)

    if not found:
        if proposal.get("shape") not in (None, ""):
            raise Err(400, "found=false 时 shape 必须为 null")
        if trees_in or items_in:
            raise Err(400, "found=false 时 trees 和 items 必须为空数组，不要编树")
        return {
            "found": False, "shape": None, "classes": {"role": "岗位", "item": None, "attach": "parent"},
            "label": _s(proposal.get("label"), "label") or NEUTRAL_LABEL,
            "hint": _s(proposal.get("hint"), "hint") or NEUTRAL_HINT,
            "emptyText": empty_text, "scope": scope, "trees": [], "items": [], "rationale": rationale,
        }

    shape = (_s(proposal.get("shape"), "shape", required=True) or "").lower()
    if shape not in ST.PRESETS:
        raise Err(400, f"shape 只能是 {' / '.join(ST.SHAPES)}，收到 {shape!r}")
    preset = ST.PRESETS[shape]
    cin = proposal.get("classes") or {}
    if not isinstance(cin, dict):
        raise Err(400, "classes 必须是对象")
    classes = dict(preset["classes"])
    for k in ("role", "container", "node", "item", "attach"):
        v = _s(cin.get(k), f"classes.{k}")
        if v:
            classes[k] = v
    if not classes.get("container") or not classes.get("node"):
        raise Err(400, "classes.container 和 classes.node 必填（custom 没有预设）")
    if classes["container"] == classes["node"]:
        raise Err(400, "classes.container 和 classes.node 不能同名")
    if classes["attach"] not in ("kr", "parent"):
        raise Err(400, "classes.attach 只能是 kr 或 parent")
    if shape == "okr" and classes["attach"] != "kr":
        raise Err(400, "shape=okr 时 classes.attach 必须是 kr")
    classes["item"] = classes.get("item") or "任务"
    classes["role"] = classes.get("role") or "岗位"

    trees = []
    for i, t in enumerate(trees_in):
        if not isinstance(t, dict):
            raise Err(400, f"trees[{i}] 必须是对象")
        nodes = _nodes(t.get("nodes"), f"trees[{i}].nodes", 1)
        if not nodes:
            raise Err(400, f"trees[{i}].nodes 至少要有一个容器；没有骨架就 found=false")
        trees.append({"role": _s(t.get("role"), f"trees[{i}].role"),
                      "roleName": _s(t.get("roleName"), f"trees[{i}].roleName"), "nodes": nodes})
    if not trees:
        raise Err(400, "found=true 时 trees 至少一棵；没有骨架就 found=false")
    roles = [t["role"] or scope.get("role") or "" for t in trees]
    if len(set(roles)) != len(roles):
        raise Err(400, "多棵树必须各自给 trees[].role，且互不相同（只有一棵时用 scope.role）")

    # Every node name (containers included) must be unique per tree for item attach.
    items = []
    for i, it in enumerate(items_in):
        f = f"items[{i}]"
        if not isinstance(it, dict):
            raise Err(400, f"{f} 必须是对象")
        name = _s(it.get("name"), f"{f}.name", required=True)
        node = _s(it.get("node"), f"{f}.node", required=True)
        status = _s(it.get("status"), f"{f}.status", required=True)
        if ST.norm_status(status) == "unknown":
            raise Err(400, f"{f}.status 只能是 {' / '.join(ITEM_STATUSES)}，不要编状态")
        tree_idx = it.get("tree", 0)
        if not isinstance(tree_idx, int) or isinstance(tree_idx, bool) or not 0 <= tree_idx < len(trees):
            raise Err(400, f"{f}.tree 越界")
        for tk in ("start", "end"):
            tv = _s(it.get(tk), f"{f}.{tk}")
            if tv and not TIME_RE.match(tv):
                raise Err(400, f"{f}.{tk} 必须是 HH:MM（对话里没有就省略，不要编）")
        blocker = it.get("blocker")
        if blocker is not None and not isinstance(blocker, dict):
            raise Err(400, f"{f}.blocker 必须是对象 {{who, condition}}")
        items.append({
            "name": name, "node": node, "status": status, "tree": tree_idx,
            "summary": _s(it.get("summary"), f"{f}.summary"),
            "start": _s(it.get("start"), f"{f}.start"), "end": _s(it.get("end"), f"{f}.end"),
            "blocker": {k: _s(blocker.get(k), f"{f}.blocker.{k}") for k in ("who", "condition") if blocker.get(k)} if blocker else None,
        })

    return {
        "found": True, "shape": shape, "classes": classes,
        "label": _s(proposal.get("label"), "label") or preset["label"] or classes["container"],
        "hint": _s(proposal.get("hint"), "hint") or preset["hint"] or f"点{classes['node']}看挂在上面的事",
        "emptyText": empty_text, "scope": scope, "trees": trees, "items": items, "rationale": rationale,
    }


# ---------- deterministic refs ----------
def _slug(ref: str) -> str:
    s = ref.split("://", 1)[-1]
    return re.sub(r"[^0-9A-Za-z_.-]+", "-", s).strip("-") or "x"


def _h(*parts: str) -> str:
    return hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()[:10]


def plan(p: dict[str, Any], *, ref_prefix: str | None = None, scheme: str = "art") -> dict[str, Any]:
    """Assign deterministic refs (same proposal → same refs) and flatten writes.

    ref = <scheme>://<prefix>--<c|n|t>-<sha1(path)[:10]>; prefix defaults to the role ref's
    slug, so a test role art://structure-case-x-role yields art://structure-case-x-role--….
    """
    scope = p["scope"]
    writes: list[dict[str, Any]] = []
    trees_out = []
    for ti, t in enumerate(p["trees"]):
        role = t["role"] or scope.get("role") or "preview://role"
        prefix = ref_prefix or _slug(role)
        by_name: dict[str, str] = {}

        def walk(nodes, parent_ref, path, level):
            out = []
            for n in nodes:
                npath = path + [n["name"]]
                kind = "c" if level == 0 else "n"
                ref = f"{scheme}://{prefix}--{kind}-{_h(*npath)}"
                cls = p["classes"]["container"] if level == 0 else p["classes"]["node"]
                by_name.setdefault(n["name"], ref)
                writes.append({"kind": "container" if level == 0 else "node", "ref": ref, "name": n["name"],
                               "class": cls, "role": role, "parent": parent_ref,
                               "code": n["code"], "short": n["short"], "order": n["order"], "level": level})
                out.append({"ref": ref, "name": n["name"], "code": n["code"] or "", "short": n["short"] or "",
                            "level": level, "parent": parent_ref, "order": n["order"],
                            "children": walk(n["children"], ref, npath, level + 1)})
            return out

        nodes = walk(t["nodes"], None, [], 0)
        trees_out.append({"role": role, "roleName": t["roleName"], "nodes": nodes, "_by_name": by_name, "_prefix": prefix})

    items = []
    for it in p["items"]:
        tree = trees_out[it["tree"]]
        target = tree["_by_name"].get(it["node"])
        if target is None:
            raise Err(400, f"items: 「{it['name']}」挂的节点「{it['node']}」不在 trees 里")
        ref = f"{scheme}://{tree['_prefix']}--t-{_h(it['node'], it['name'])}"
        items.append(dict(it, ref=ref, target=target, role=tree["role"]))
    for t in trees_out:
        t.pop("_by_name")
        t.pop("_prefix")
    return {"trees": trees_out, "writes": writes, "items": items}


def _with_summaries(nodes: list[dict[str, Any]], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same counting as structure._counts, over the proposal's explicit items only."""
    def go(n):
        kids = [go(c) for c in n["children"]]
        own = [it for it in items if it["target"] == n["ref"]]
        sub = own + [x for _k, s in kids for x in s]
        fake = [{"ontology": {"status": it["status"], "end": it.get("end")}} for it in sub]
        rec = dict(n, children=[k for k, _ in kids], summaries=ST._counts(fake))
        return rec, sub
    return [go(n)[0] for n in nodes]


def _envelope(p: dict[str, Any], scope: dict[str, str]) -> dict[str, Any]:
    shape = p["shape"] if p["found"] else None
    C = p["classes"]
    return {
        "ok": True, "found": p["found"], "shape": shape,
        "shapeLabel": p["label"], "hint": p["hint"], "emptyText": p["emptyText"],
        "scope": scope, "classes": {k: C.get(k) for k in ("container", "node", "item", "role", "attach")} if p["found"] else {},
        "rationale": p["rationale"],
    }


# ---------- preview ----------
def preview(body: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    """Validate + fold into a /structure-shaped response. Reads the store (to say what
    apply would create vs update) but never writes it."""
    body = body or {}
    p = validate(body["proposal"] if isinstance(body.get("proposal"), dict) else body, body)
    pl = plan(p, ref_prefix=_prefix_arg(body), scheme="preview")
    scope = dict(p["scope"])
    store = S.load_store(path or S.resolve_store_path())
    have = {a.get("reference") for a in store.get("artifacts") or [] if isinstance(a, dict)}
    art = lambda r: "art://" + r.split("://", 1)[1]  # noqa: E731
    writes = [{"ref": art(w["ref"]), "name": w["name"], "class": w["class"],
               "action": "update" if art(w["ref"]) in have else "create"} for w in pl["writes"]]
    writes += [{"ref": art(it["ref"]), "name": it["name"], "class": p["classes"]["item"],
                "action": "update" if art(it["ref"]) in have else "create"} for it in pl["items"]]
    if scope.get("role") and scope["role"] not in have:
        writes.insert(0, {"ref": scope["role"], "name": _role_name(body, p), "class": p["classes"]["role"], "action": "create"})
    out = _envelope(p, scope)
    out.update({
        "preview": True,
        "fields": list(ST.DEFAULT_FIELDS) + ["summaries"],
        "cached": False,
        "computedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "maxAgeSec": 0,
        "trees": [dict(t, nodes=_with_summaries(t["nodes"], pl["items"])) for t in pl["trees"]],
        "items": [{"ref": it["ref"], "name": it["name"], "node": it["target"], "status": it["status"]} for it in pl["items"]],
        "writes": writes,
        "note": "预览：没有写店。用户确认后 POST /structure/apply {proposal, confirmed:true, page, role}。",
    })
    return out


# ---------- apply ----------
def _prefix_arg(body: dict[str, Any]) -> str | None:
    v = _s(body.get("refPrefix"), "refPrefix")
    if v is None:
        return None
    v = v.split("://", 1)[-1]
    if not re.match(r"^[0-9A-Za-z_.-]+$", v):
        raise Err(400, "refPrefix 只能含字母、数字、- _ .")
    return v


def _role_name(body: dict[str, Any], p: dict[str, Any]) -> str:
    return (_s(body.get("roleName"), "roleName") or _s(body["proposal"].get("roleName") if isinstance(body.get("proposal"), dict) else None, "roleName")
            or next((t["roleName"] for t in p["trees"] if t.get("roleName")), None)
            or "岗位")


def _part(p: dict[str, Any]) -> dict[str, Any]:
    C = p["classes"]
    part = {"id": PART_ID, "type": "structure-tree",
            "shape": p["shape"] if p["found"] else "custom",
            "classes": {k: C[k] for k in ("container", "node", "item", "attach") if C.get(k)},
            "label": p["label"], "emptyText": p["emptyText"], "maxAgeSec": 60}
    if p["hint"]:
        part["hint"] = p["hint"]
    return part


def _replace_part(parts: list[Any], part: dict[str, Any]) -> tuple[list[Any], bool]:
    out, done = [], False
    for x in parts:
        if isinstance(x, dict) and x.get("id") == PART_ID:
            out.append(part)
            done = True
        elif isinstance(x, dict) and isinstance(x.get("parts"), list):
            sub, d = _replace_part(x["parts"], part)
            out.append(dict(x, parts=sub) if d else x)
            done = done or d
        else:
            out.append(x)
    return out, done


def _drop_part(parts: list[Any]) -> list[Any]:
    """Remove only the id=proposed-structure part (at any depth); leave every other part as is."""
    out = []
    for x in parts:
        if isinstance(x, dict) and x.get("id") == PART_ID:
            continue
        if isinstance(x, dict) and isinstance(x.get("parts"), list):
            sub = _drop_part(x["parts"])
            out.append(dict(x, parts=sub) if sub != x["parts"] else x)
        else:
            out.append(x)
    return out


def _page_parts(existing: dict[str, Any] | None, part: dict[str, Any] | None) -> list[Any]:
    if part is None:  # found=false: no structure-tree part; drop a stale proposed-structure
        if existing is None:
            return [{"id": "roles", "type": "agent-roles", "title": "岗位页", "parts": []}]
        return _drop_part(list(existing.get("parts") or []))
    roles_sec = {"id": "roles", "type": "agent-roles", "title": "岗位页", "parts": [part]}
    if existing is None:
        return [roles_sec]
    parts = list(existing.get("parts") or [])
    parts, done = _replace_part(parts, part)
    if done:
        return parts
    for i, x in enumerate(parts):
        if isinstance(x, dict) and x.get("type") == "agent-roles":
            sub = [y for y in (x.get("parts") or [])]
            parts[i] = dict(x, parts=sub + [part])
            return parts
    return parts + [roles_sec]


def apply(body: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    body = body or {}
    if body.get("confirmed") is not True:
        raise Err(400, "需要用户确认：confirmed 必须为 true。先 POST /structure/preview 给用户看，确认后再 apply；店没有改动。")
    if not isinstance(body.get("proposal"), dict):
        raise Err(400, "proposal 必填（AI 按 docs/STRUCTURE_PROPOSE.md 填好的 JSON）")
    p = validate(body["proposal"], body)
    scope = p["scope"]
    if not scope.get("page") or not scope.get("role"):
        raise Err(400, "apply 需要 page 和 role（请求体或 proposal.scope）")
    page_ref, role_ref = scope["page"], scope["role"]
    pl = plan(p, ref_prefix=_prefix_arg(body))
    store_path = path or S.resolve_store_path()
    C = p["classes"]

    with S.store_lock(store_path):
        store = S.load_store(store_path)
        by_ref = {a.get("reference"): a for a in store["artifacts"] if isinstance(a, dict)}
        # Guards (all checked before the first write, so a refusal leaves the store untouched).
        role_refs = [t["role"] for t in pl["trees"]] or [role_ref]
        for r in set(role_refs + [role_ref]):
            ra = by_ref.get(r)
            if ra is not None and (ra.get("ontology") or {}).get("board") != page_ref:
                raise Err(409, f"岗位 {r} 已存在且不在 {page_ref} 上；不改已有岗位，请换一个岗位引用或页")
        targets = [w["ref"] for w in pl["writes"]] + [it["ref"] for it in pl["items"]]
        for r in targets:
            a = by_ref.get(r)
            if a is not None and (a.get("ontology") or {}).get("source") != SOURCE_MARK:
                raise Err(409, f"{r} 已被别的对象占用（不是结构提议写的），不覆盖")
        pages = store.get("pages") or []
        existing_page = S.find_by_reference(pages, page_ref)

        actions: list[dict[str, Any]] = []
        role_name = _role_name(body, p)
        for r in dict.fromkeys(role_refs + [role_ref]):
            # Create missing roles; only roles this path created itself may be renamed.
            mine = (by_ref.get(r) or {}).get("ontology", {}).get("source") == SOURCE_MARK
            if r not in by_ref or mine:
                t = next((t for t in pl["trees"] if t["role"] == r), None)
                res = S.upsert_artifact((t or {}).get("roleName") or role_name, reference=r, path=store_path,
                                        ontology={"class": [C["role"]], "board": page_ref, "source": SOURCE_MARK})
                actions.append({"ref": r, "class": C["role"], "action": res["action"]})
        for w in pl["writes"]:
            ont = {"class": [w["class"]], "board": page_ref, "role": w["role"], "parent": w["parent"],
                   "code": w["code"], "short": w["short"], "order": w["order"], "source": SOURCE_MARK}
            res = S.upsert_artifact(w["name"], reference=w["ref"], path=store_path, ontology=ont)
            actions.append({"ref": w["ref"], "class": w["class"], "action": res["action"]})
        for it in pl["items"]:
            ont = {"class": [C["item"]], "board": page_ref, "role": it["role"], C["attach"]: it["target"],
                   "status": it["status"], "summary": it["summary"], "start": it["start"], "end": it["end"],
                   "blocker": it["blocker"], "source": SOURCE_MARK}
            res = S.upsert_artifact(it["name"], reference=it["ref"], path=store_path, ontology=ont)
            actions.append({"ref": it["ref"], "class": C["item"], "action": res["action"]})
        part = _part(p) if p["found"] else None
        page_res = S.upsert_page(
            _s(body.get("pageName"), "pageName") or (existing_page or {}).get("name") or p["label"],
            reference=page_ref, path=store_path,
            brick=None if existing_page else "agent-board",
            parts=_page_parts(existing_page, part))
        actions.append({"ref": page_ref, "class": "page", "action": page_res["action"]})

    ST.clear_cache()
    if part is None:
        out = _envelope(p, scope)
        out.update({"fields": list(ST.DEFAULT_FIELDS) + ["summaries"], "cached": False,
                    "computedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "maxAgeSec": 0, "trees": [], "preview": False, "applied": True,
                    "writes": actions, "page": page_ref, "part": None})
        return out
    q = {"shape": part["shape"], "page": page_ref, "role": role_ref, "classes": part["classes"],
         "label": part["label"], "hint": part.get("hint"), "emptyText": part["emptyText"],
         "summaries": True, "maxAgeSec": part["maxAgeSec"]}
    out = ST.query(q, store_path)
    out.update({"found": p["found"], "preview": False, "applied": True, "rationale": p["rationale"],
                "writes": actions, "page": page_ref, "part": part})
    return out
