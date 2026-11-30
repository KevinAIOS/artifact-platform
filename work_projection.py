"""Work projection API — read-only, fast, scoped.

    GET /work-items   | POST /work-items/query   任务时段（正在做/最近完成/时间线/明细/事由/时长）
    GET /lamps        | POST /lamps/query        每个岗位当前灯（规则 = ui/agent/lamp.js，经 Node 直接执行）
    GET /reviews      | POST /reviews/query      审查记录 + 最近复核时间

Same conventions as /structure: query string or JSON body with the same parameter
names; a scope (page / role, work-items also kr / node) is required — never the
whole store. Never writes the store, never changes a task status, never invents a
blocker reason or a completion. No result cache: every call re-reads the store
(the store is small; the board polls every 5 s and on /grok-status/stream).

Clock: the deployment's live clock (timezone: tz param → page.state.timezone →
ARTIFACT_TZ → TZ → system zone). A page's stored state.now / state.axis /
state.dateLabel are only used when the page explicitly pins its clock with
page.state.clockPinned === true. A bare HH:MM on a task means "today at HH:MM";
nothing is ever written back.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, Callable

import store as S

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore
    ZoneInfoNotFoundError = Exception  # type: ignore

ROOT = Path(__file__).resolve().parent
# The board UI's lamp rule (single source): $ARTIFACT_LAMP_JS, else this repo's <repo>/ui/agent/lamp.js.
# Sibling-tree locations are kept only as backward-compatible fallbacks.
def _lamp_js() -> Path:
    env = (os.environ.get("ARTIFACT_LAMP_JS") or "").strip()
    if env:
        return Path(env).expanduser()
    cands = (
        ROOT / "ui" / "agent" / "lamp.js",
        ROOT.parent / "ui" / "agent" / "lamp.js",
        ROOT.parent / "artifact-ui-prototype" / "agent" / "lamp.js",
    )
    return next((p for p in cands if p.is_file()), cands[0])


LAMP_JS = _lamp_js()
LAMP_RUNNER = ROOT / "lamp_runner.js"

DEFAULT_CLASSES = {"role": "岗位", "item": "任务", "kr": "KR", "objective": "目标", "review": "审查记录"}

# Same closed set as board.js / structure.py STATUS_ALIAS.
STATUS_ALIAS = {
    "进行中": "doing", "doing": "doing", "in_progress": "doing", "in-progress": "doing", "active": "doing", "working": "doing",
    "阻塞": "blocked", "blocked": "blocked",
    "完成": "done", "已完成": "done", "done": "done", "completed": "done", "complete": "done",
    "暂停": "paused", "已暂停": "paused", "paused": "paused", "pause": "paused", "on_hold": "paused",
}
STATUS_KEYS = ("doing", "blocked", "done", "paused", "unknown")
WEEKDAYS = "一二三四五六日"
TZ_LABELS = {
    "America/New_York": "美东", "America/Toronto": "美东", "America/Chicago": "美中", "America/Denver": "美山地",
    "America/Los_Angeles": "美西", "Asia/Shanghai": "北京", "Asia/Hong_Kong": "香港", "Asia/Taipei": "台北",
    "Asia/Tokyo": "东京", "Europe/London": "伦敦", "UTC": "UTC",
}
_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")
_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


class ProjectionError(Exception):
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


def _list(v: Any) -> list[str]:
    """Comma list from a string, a JSON list, or repeated query-string values."""
    if v is None:
        return []
    vals = v if isinstance(v, list) else [v]
    out: list[str] = []
    for x in vals:
        if x is None:
            continue
        for part in str(x).split(","):
            part = part.strip()
            if part:
                out.append(part)
    return out


def _scope(raw: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    scope_in = raw.get("scope")
    if isinstance(scope_in, list):
        scope_in = _first(scope_in)
    if isinstance(scope_in, str) and scope_in.strip().startswith("{"):
        try:
            scope_in = json.loads(scope_in)
        except json.JSONDecodeError as e:
            raise ProjectionError(400, f"scope must be a JSON object: {e}") from e
    scope_in = scope_in if isinstance(scope_in, dict) else {}
    out: dict[str, Any] = {}
    for k in keys:
        if k in ("kr", "node"):
            v = _list(scope_in.get(k)) or _list(raw.get(k))
        else:
            v = _str(scope_in.get(k)) or _str(raw.get(k))
        if v:
            out[k] = v
    if not out:
        names = "、".join(keys)
        raise ProjectionError(400, f"需要范围：至少给 {names} 之一（如 page=page://agent）；不会默认返回整店。")
    return out


def _classes(raw: dict[str, Any]) -> dict[str, str]:
    C = dict(DEFAULT_CLASSES)
    c = _first(raw.get("classes"))
    if isinstance(c, str) and c.strip():
        try:
            c = json.loads(c)
        except json.JSONDecodeError as e:
            raise ProjectionError(400, f"classes must be a JSON object: {e}") from e
    if c is not None and not isinstance(c, dict):
        raise ProjectionError(400, "classes must be an object like {item, role, kr, objective, review}")
    for k, v in (c or {}).items():
        if k in C and isinstance(v, str) and v.strip():
            C[k] = v.strip()
    # Flat overrides: class= is the item class (work-items / lamps) or record class (reviews).
    for name, key in (("roleClass", "role"), ("krClass", "kr"), ("objectiveClass", "objective")):
        v = _str(raw.get(name))
        if v:
            C[key] = v
    return C


# ---------- clock ----------
def _system_zone_name() -> str | None:
    env = (os.environ.get("TZ") or "").strip().lstrip(":")
    if env:
        return env
    try:
        name = Path("/etc/timezone").read_text(encoding="utf-8").strip()
        if name:
            return name
    except OSError:
        pass
    try:
        target = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in target:
            return target.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    return None


def resolve_tz(explicit: str | None = None, page_state: dict[str, Any] | None = None) -> tuple[tzinfo, str]:
    candidates = [explicit, (page_state or {}).get("timezone"), os.environ.get("ARTIFACT_TZ"), _system_zone_name()]
    for name in candidates:
        if not isinstance(name, str) or not name.strip():
            continue
        name = name.strip()
        if ZoneInfo is None:
            break
        try:
            return ZoneInfo(name), name
        except (ZoneInfoNotFoundError, ValueError) as e:
            if name == explicit:
                raise ProjectionError(400, f"unknown timezone {name!r}") from e
            continue
    local = datetime.now().astimezone().tzinfo
    return local, str(local)  # type: ignore[return-value]


def is_hhmm(v: Any) -> bool:
    m = _HHMM.match(str(v or "").strip())
    return bool(m) and int(m.group(1)) < 24 and int(m.group(2)) < 60


def to_min(v: Any) -> int | None:
    if not is_hhmm(v):
        return None
    h, m = str(v).strip().split(":")
    return int(h) * 60 + int(m)


def from_min(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def parse_when(v: Any, today: date, tz: tzinfo) -> tuple[datetime, bool] | None:
    """(aware datetime in tz, has_explicit_date). HH:MM → today at HH:MM; ISO datetime → converted to tz."""
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    if is_hhmm(s):
        h, m = s.split(":")
        return datetime(today.year, today.month, today.day, int(h), int(m), tzinfo=tz), False
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(tz), True


class Clock:
    def __init__(self, page: dict[str, Any] | None, tz_param: str | None, now_dt: datetime | None):
        st = (page or {}).get("state") if isinstance((page or {}).get("state"), dict) else {}
        self.state = st or {}
        self.tz, self.tz_name = resolve_tz(tz_param, self.state)
        real = (now_dt or datetime.now(self.tz)).astimezone(self.tz)
        self.pinned = self.state.get("clockPinned") is True
        self.today = real.date()
        self.now_dt = real.replace(second=0, microsecond=0)
        if self.pinned:
            d = self.state.get("date")
            m = _DATE.match(str(d or "")) or _DATE.match(str(self.state.get("dateLabel") or ""))
            if m:
                try:
                    self.today = date.fromisoformat(m.group(1))
                except ValueError:
                    pass
            pinned_now = self.state.get("now")
            if is_hhmm(pinned_now):
                h, mm = str(pinned_now).strip().split(":")
                self.now_dt = datetime(self.today.year, self.today.month, self.today.day, int(h), int(mm), tzinfo=self.tz)
            else:
                self.now_dt = self.now_dt.replace(year=self.today.year, month=self.today.month, day=self.today.day)

    @property
    def now(self) -> str:
        return self.now_dt.strftime("%H:%M")

    @property
    def source(self) -> str:
        return "page" if self.pinned else "live"

    def date_label(self) -> str:
        if self.pinned and isinstance(self.state.get("dateLabel"), str) and self.state["dateLabel"].strip():
            return self.state["dateLabel"].strip()
        label = TZ_LABELS.get(self.tz_name, self.tz_name)
        return f"{self.today.isoformat()} 周{WEEKDAYS[self.today.weekday()]} · {label}"

    def pinned_axis(self) -> dict[str, str] | None:
        ax = self.state.get("axis") if self.pinned else None
        if isinstance(ax, dict) and is_hhmm(ax.get("start")) and is_hhmm(ax.get("end")):
            return {"start": str(ax["start"]).strip(), "end": str(ax["end"]).strip()}
        return None

    def meta(self) -> dict[str, Any]:
        return {
            "now": self.now,
            "nowIso": self.now_dt.isoformat(),
            "today": self.today.isoformat(),
            "timezone": self.tz_name,
            "clockPinned": self.pinned,
            "clockSource": self.source,
            "dateLabel": self.date_label(),
        }


def compute_axis(points: list[int], now_min: int) -> dict[str, str]:
    """Same algorithm as the old board.js buildModel: floor to the hour, ceil (+15 min) to the half hour."""
    lo = min(points + [now_min]) if points else now_min - 180
    hi = max(points + [now_min])
    lo = max(0, (lo // 60) * 60)
    hi = min(24 * 60, -(-(hi + 15) // 30) * 30)
    return {"start": from_min(lo), "end": from_min(hi)}


# ---------- store helpers ----------
def _ont(a: dict[str, Any]) -> dict[str, Any]:
    o = a.get("ontology")
    return o if isinstance(o, dict) else {}


def _has(a: dict[str, Any], cls: str | None) -> bool:
    return bool(cls) and cls in S.class_list(a)


def _num(v: Any, d: float = 1e9) -> float:
    try:
        n = float(v)
        return n if n == n and n not in (float("inf"), float("-inf")) else d
    except (TypeError, ValueError):
        return d


def store_sig(path: Path) -> str:
    try:
        st = path.stat()
        return f"{st.st_mtime_ns}-{st.st_size}"
    except OSError:
        return "missing"


def _find_page(store: dict[str, Any], ref: str | None) -> dict[str, Any] | None:
    if not ref:
        return None
    for p in store.get("pages") or []:
        if isinstance(p, dict) and (p.get("reference") == ref or p.get("id") == ref):
            return p
    return None


def _in_scope(a: dict[str, Any], scope: dict[str, Any]) -> bool:
    o = _ont(a)
    if scope.get("page") and o.get("board") != scope["page"]:
        return False
    if scope.get("role") and o.get("role") != scope["role"]:
        return False
    return True


def _check_page(store: dict[str, Any], scope: dict[str, Any], arts: list[dict[str, Any]]) -> dict[str, Any] | None:
    page = _find_page(store, scope.get("page"))
    if scope.get("page") and page is None and not any(_ont(a).get("board") == scope["page"] for a in arts):
        raise ProjectionError(404, f"page not found: {scope['page']}")
    return page


def role_out(a: dict[str, Any]) -> dict[str, Any]:
    o = _ont(a)
    return {
        "ref": a.get("reference"),
        "name": a.get("name"),
        "title": o.get("title") or "",
        "order": o.get("order"),
        "idleFrom": str(o["idleFrom"]).strip() if is_hhmm(o.get("idleFrom")) else None,
        "botId": o.get("botId") or "",
        "botName": o.get("botName") or "",
        "harness": o.get("harness") or "",
    }


def _roles(arts: list[dict[str, Any]], scope: dict[str, Any], C: dict[str, str], extra_refs: set[str] | None = None,
           by_ref: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Role roster in scope. A role's own ontology.role is not set, so role= scope matches the role's reference."""
    out = []
    for a in arts:
        if not _has(a, C["role"]):
            continue
        o = _ont(a)
        if scope.get("page") and o.get("board") != scope["page"]:
            continue
        if scope.get("role") and a.get("reference") != scope["role"]:
            continue
        out.append(a)
    if extra_refs and by_ref is not None and not scope.get("page") and not scope.get("role"):
        out = [by_ref[r] for r in extra_refs if r in by_ref and _has(by_ref[r], C["role"])]
    out.sort(key=lambda a: (_num(_ont(a).get("order")), str(a.get("name") or "")))
    return [role_out(a) for a in out]


def kr_label(ref: Any, by_ref: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """Readable KR label like the board's krLabel: "O-code O-short · KR-code KR-short"."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    kr = by_ref.get(ref)
    if kr is None:
        return {"ref": ref, "label": None, "missing": True}
    ko = _ont(kr)
    obj = by_ref.get(ko.get("parent")) if isinstance(ko.get("parent"), str) else None
    result = " ".join(x for x in (ko.get("code") or "", ko.get("short") or kr.get("name") or "") if x)
    if obj is not None:
        oo = _ont(obj)
        objective = " ".join(x for x in (oo.get("code") or "", oo.get("short") or "") if x) or (obj.get("name") or "")
        label = f"{objective} · {result}" if objective else result
    else:
        label = result
    return {"ref": ref, "label": label or None, "missing": False}


# ---------- items ----------
def item_out(a: dict[str, Any], clock: Clock, by_ref: dict[str, dict[str, Any]], attach: str,
             role_names: dict[str, str]) -> dict[str, Any]:
    o = _ont(a)
    status = norm_status(o.get("status"))
    raw_start = o.get("start") if o.get("start") not in (None, "") else o.get("time")
    s = parse_when(raw_start, clock.today, clock.tz)
    e = parse_when(o.get("end"), clock.today, clock.tz)
    start_dt = s[0] if s else None
    end_dt = e[0] if e else None
    dur = None
    if start_dt is not None:
        delta = (end_dt or clock.now_dt) - start_dt
        mins = int(delta.total_seconds() // 60)
        dur = mins if mins >= 0 else None
    blocker = None
    if status == "blocked":
        b = o.get("blocker")
        if isinstance(b, dict):
            who, cond = str(b.get("who") or ""), str(b.get("condition") or "")
        elif isinstance(b, str):
            who, cond = "", b
        else:
            who, cond = "", ""
        blocker = {"who": who, "condition": cond or str(o.get("阻塞事由") or "")}
    pause = ""
    if status == "paused":
        pause = str(o.get("pauseReason") or o.get("reason") or o.get("暂停原因") or "")
    role_ref = o.get("role")
    return {
        "ref": a.get("reference"),
        "id": a.get("id"),
        "title": a.get("name"),
        "name": a.get("name"),
        "classes": S.class_list(a),
        "role": role_ref,
        "roleName": role_names.get(role_ref) if isinstance(role_ref, str) else None,
        "status": status,
        "statusRaw": o.get("status"),
        "start": str(raw_start).strip() if s else None,
        "end": str(o.get("end")).strip() if e else None,
        "startClock": start_dt.strftime("%H:%M") if start_dt else None,
        "endClock": end_dt.strftime("%H:%M") if end_dt else None,
        "startDate": start_dt.date().isoformat() if s and s[1] else None,
        "endDate": end_dt.date().isoformat() if e and e[1] else None,
        "open": e is None,
        "durationMin": dur,
        "kr": kr_label(o.get(attach), by_ref),
        "summary": o.get("summary") or o.get("description") or o.get("一句话描述") or "",
        "result": o.get("result") or o.get("结果") or "",
        "nextStep": o.get("next_step") or o.get("nextStep") or o.get("下一步") or "",
        "blocker": blocker,
        "pauseReason": pause,
        "order": o.get("order"),
        "_start": start_dt,
        "_end": end_dt,
    }


def _today_like(dt: datetime | None, explicit: bool, clock: Clock) -> bool:
    return dt is not None and (not explicit or dt.date() == clock.today)


def summarize(items: list[dict[str, Any]], clock: Clock) -> dict[str, int]:
    c = {"total": len(items), "open": 0, "doing": 0, "blocked": 0, "paused": 0, "unknown": 0, "done": 0, "doneToday": 0}
    for it in items:
        st = it["status"]
        if st == "done":
            c["done"] += 1
            if it["_end"] is not None and _today_like(it["_end"], it["endDate"] is not None, clock):
                c["doneToday"] += 1
        if it["open"]:
            c["open"] += 1
            if st in ("doing", "blocked", "paused", "unknown"):
                c[st] += 1
    return c


def _public(it: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in it.items() if not k.startswith("_")}


def _parse_bound(v: str | None, clock: Clock, name: str) -> datetime | None:
    if not v:
        return None
    if v == "today":
        return None
    p = parse_when(v, clock.today, clock.tz)
    if p is None:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            d = date.fromisoformat(v)
            return datetime(d.year, d.month, d.day, tzinfo=clock.tz) if name == "from" else \
                datetime(d.year, d.month, d.day, tzinfo=clock.tz) + timedelta(days=1)
        raise ProjectionError(400, f"{name} must be HH:MM, YYYY-MM-DD or an ISO datetime: {v!r}")
    return p[0]


def work_items(raw: dict[str, Any], path: Path | None = None, *, now_dt: datetime | None = None) -> dict[str, Any]:
    raw = dict(raw or {})
    scope = _scope(raw, ("page", "role", "kr", "node"))
    C = _classes(raw)
    item_class = _str(raw.get("class")) or C["item"]
    attach = _str(raw.get("attach")) or "kr"
    statuses = []
    for s in _list(raw.get("status")):
        n = norm_status(s)
        if n == "unknown" and s.lower() != "unknown":
            raise ProjectionError(400, f"unknown status {s!r}; use doing/blocked/done/paused/unknown (or 进行中/阻塞/完成/暂停)")
        statuses.append(n)
    only_open = _bool(raw.get("open"), False)
    want_summaries = _bool(raw.get("summaries"), True)
    summary_only = _bool(raw.get("summaryOnly", raw.get("summary_only")), False)

    store_path = path or S.resolve_store_path()
    store = S.load_store(store_path)
    arts = [a for a in store.get("artifacts") or [] if isinstance(a, dict)]
    by_ref = {a.get("reference"): a for a in arts if a.get("reference")}
    page = _check_page(store, scope, arts)
    clock = Clock(page, _str(raw.get("tz")), now_dt)
    t_from = _parse_bound(_str(raw.get("from") or raw.get("since")), clock, "from")
    t_to = _parse_bound(_str(raw.get("to") or raw.get("until")), clock, "to")
    if _str(raw.get("date")) == "today" or _str(raw.get("from")) == "today":
        t_from = datetime(clock.today.year, clock.today.month, clock.today.day, tzinfo=clock.tz)
        t_to = t_from + timedelta(days=1)

    kr_set: set[str] = set(scope.get("kr") or [])
    if scope.get("node"):
        # node= : the node(s) and every descendant hung via ontology.parent.
        children: dict[str, list[str]] = {}
        for a in arts:
            p = _ont(a).get("parent")
            if isinstance(p, str) and a.get("reference"):
                children.setdefault(p, []).append(a["reference"])
        stack = list(scope["node"])
        while stack:
            r = stack.pop()
            if r in kr_set:
                continue
            kr_set.add(r)
            stack.extend(children.get(r, []))

    role_names = {a.get("reference"): a.get("name") for a in arts if _has(a, C["role"])}
    picked = []
    for a in arts:
        if not _has(a, item_class) or not _in_scope(a, scope):
            continue
        o = _ont(a)
        if kr_set and o.get(attach) not in kr_set:
            continue
        picked.append(item_out(a, clock, by_ref, attach, role_names))

    def keep(it: dict[str, Any]) -> bool:
        if statuses and it["status"] not in statuses:
            return False
        if only_open and not it["open"]:
            return False
        if t_from or t_to:
            s = it["_start"] or clock.now_dt
            e = it["_end"] or clock.now_dt
            if t_from and e < t_from:
                return False
            if t_to and s >= t_to:
                return False
        return True

    items = [it for it in picked if keep(it)]
    items.sort(key=lambda it: (it["_start"] or clock.now_dt, _num(it["order"]), str(it["title"] or "")))

    roles = _roles(arts, scope, C, {it["role"] for it in items if it["role"]}, by_ref)
    if want_summaries:
        for r in roles:
            r["summaries"] = summarize([it for it in items if it["role"] == r["ref"]], clock)

    axis = clock.pinned_axis()
    axis_source = "page" if axis else "computed"
    if axis is None:
        pts: list[int] = []
        for it in items:
            for dt, explicit in ((it["_start"], it["startDate"] is not None), (it["_end"], it["endDate"] is not None)):
                if _today_like(dt, explicit, clock):
                    pts.append(dt.hour * 60 + dt.minute)
        for r in roles:
            m = to_min(r.get("idleFrom"))
            if m is not None:
                pts.append(m)
        axis = compute_axis(pts, clock.now_dt.hour * 60 + clock.now_dt.minute)

    out: dict[str, Any] = {
        "ok": True,
        "scope": scope,
        "class": item_class,
        "filters": {"status": statuses, "open": only_open, "kr": sorted(kr_set),
                    "from": t_from.isoformat() if t_from else None, "to": t_to.isoformat() if t_to else None},
        **clock.meta(),
        "axis": axis,
        "axisSource": axis_source,
        "manager": clock.state.get("manager") or "",
        "storeSig": store_sig(store_path),
        "roles": roles,
        "count": len(items),
    }
    if want_summaries:
        out["summaries"] = summarize(items, clock)
    if not summary_only:
        out["items"] = [_public(it) for it in items]
    return out


# ---------- lamps ----------
class LampRunner:
    """Runs ui/agent/lamp.js under Node — the one rule source; no Python copy of the branches."""

    def __init__(self, node: str | None = None):
        self.node = node or os.environ.get("ARTIFACT_NODE") or shutil.which("node")

    def __call__(self, payload: dict[str, Any], roles: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not self.node:
            raise ProjectionError(503, "灯接口需要 Node 来执行 ui/agent/lamp.js（找不到 node；可设 ARTIFACT_NODE）")
        data = json.dumps({"lampJs": str(LAMP_JS), "payload": payload, "roles": roles}, ensure_ascii=False)
        try:
            proc = subprocess.run([self.node, str(LAMP_RUNNER)], input=data.encode("utf-8"),
                                  capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ProjectionError(503, f"执行 lamp.js 失败：{e}") from e
        if proc.returncode != 0:
            raise ProjectionError(500, f"lamp.js 运行出错：{proc.stderr.decode('utf-8', 'replace').strip()[:500]}")
        try:
            res = json.loads(proc.stdout.decode("utf-8"))
        except json.JSONDecodeError as e:
            raise ProjectionError(500, f"lamp.js 输出不是 JSON：{e}") from e
        return res["roles"]


def _status_payload(bots_fn: Callable[[], tuple[int, dict[str, Any]]]) -> dict[str, Any]:
    try:
        code, data = bots_fn()
    except Exception as e:  # noqa: BLE001
        code, data = 502, {"ok": False, "error": str(e), "bots": []}
    if code != 200 or not isinstance(data, dict) or not data.get("ok"):
        err = (data or {}).get("error") if isinstance(data, dict) else None
        return {"ok": False, "bots": [], "statusConnected": False, "statusKind": "unreachable",
                "statusNote": err or f"/grok-bots HTTP {code}"}
    return data


def _default_bots() -> tuple[int, dict[str, Any]]:
    import grok_bots as GB  # lazy: tests can run without the grok-bot MCP

    return GB.list_bots("all")


STATUS_META = ("ok", "statusConnected", "statusKind", "statusNote", "statusVia", "statusOrigin", "statusOriginHost",
               "statusAt", "statusHeartbeatAt", "statusAgeSec", "statusStaleAfterSec", "statusWatcherLive", "error")


def lamps(raw: dict[str, Any], path: Path | None = None, *, bots_fn: Callable[[], tuple[int, dict[str, Any]]] | None = None,
          runner: Callable[[dict[str, Any], list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
          now_dt: datetime | None = None) -> dict[str, Any]:
    raw = dict(raw or {})
    scope = _scope(raw, ("page", "role"))
    C = _classes(raw)
    item_class = _str(raw.get("class")) or C["item"]
    store_path = path or S.resolve_store_path()
    store = S.load_store(store_path)
    arts = [a for a in store.get("artifacts") or [] if isinstance(a, dict)]
    page = _check_page(store, scope, arts)
    clock = Clock(page, _str(raw.get("tz")), now_dt)
    by_ref = {a.get("reference"): a for a in arts if a.get("reference")}
    roles = _roles(arts, scope, C)
    role_names = {r["ref"]: r["name"] for r in roles}
    items_by_role: dict[str, list[dict[str, Any]]] = {r["ref"]: [] for r in roles}
    for a in arts:
        if not _has(a, item_class) or not _in_scope(a, scope):
            continue
        rr = _ont(a).get("role")
        if rr in items_by_role:
            items_by_role[rr].append(item_out(a, clock, by_ref, "kr", role_names))
    for lst in items_by_role.values():
        lst.sort(key=lambda it: (it["_start"] or clock.now_dt, _num(it["order"]), str(it["title"] or "")))

    payload = _status_payload(bots_fn or _default_bots)
    by_id = {str(b.get("id")): b for b in payload.get("bots") or [] if isinstance(b, dict) and b.get("id")}
    lean = {k: payload.get(k) for k in ("ok", "statusConnected", "statusKind")}
    jobs = []
    for r in roles:
        bot = by_id.get(r["botId"]) if r["botId"] else None
        jobs.append({
            "items": [{"ref": it["ref"], "title": it["title"], "status": it["status"], "end": it["end"],
                       "blocker": it["blocker"], "pauseReason": it["pauseReason"]} for it in items_by_role[r["ref"]]],
            "bot": {"id": bot.get("id"), "runState": bot.get("runState")} if bot else None,
        })
    results = (runner or LampRunner())(lean, jobs) if jobs else []

    counts = {"green": 0, "yellow": 0, "red": 0, "paused": 0}
    out_roles = []
    for r, job, res in zip(roles, jobs, results):
        bot = by_id.get(r["botId"]) if r["botId"] else None
        rs = res.get("runState") or ""
        lamp = res.get("lamp")
        if lamp in counts:
            counts[lamp] += 1
        basis = ("task_blocked" if lamp == "yellow" else "task_paused" if lamp == "paused"
                 else "window" if rs else "task_fallback")
        live = bool(rs)
        rec = dict(r)
        rec.update({
            "lamp": lamp,
            "runState": rs,
            "basis": basis,
            "botLive": bot is not None,
            "botLiveName": (bot or {}).get("name") or "",
            "lastActivity": ((bot or {}).get("lastActivity") or "") if live else "",
            "unread": (bot or {}).get("unread") if live else None,
            "open": res.get("open") or {"doing": [], "blocked": [], "paused": []},
        })
        out_roles.append(rec)
    return {
        "ok": True,
        "scope": scope,
        "class": item_class,
        "rule": "ui/agent/lamp.js",
        "now": clock.now,
        "status": {k: payload.get(k) for k in STATUS_META if k in payload},
        "counts": counts,
        "roles": out_roles,
    }


# ---------- reviews ----------
def reviews(raw: dict[str, Any], path: Path | None = None, *, now_dt: datetime | None = None) -> dict[str, Any]:
    raw = dict(raw or {})
    scope = _scope(raw, ("page", "role"))
    C = _classes(raw)
    rec_class = _str(raw.get("class")) or C["review"]
    store_path = path or S.resolve_store_path()
    store = S.load_store(store_path)
    arts = [a for a in store.get("artifacts") or [] if isinstance(a, dict)]
    page = _check_page(store, scope, arts)
    clock = Clock(page, _str(raw.get("tz")), now_dt)
    roles = _roles(arts, scope, C)
    role_names = {r["ref"]: r["name"] for r in roles}
    by_ref_names = {a.get("reference"): a.get("name") for a in arts if _has(a, C["role"])}

    recs = []
    for a in arts:
        if not _has(a, rec_class) or not _in_scope(a, scope):
            continue
        o = _ont(a)
        at = parse_when(o.get("at"), clock.today, clock.tz)
        role_ref = o.get("role")
        recs.append({
            "ref": a.get("reference"),
            "name": a.get("name"),
            "at": str(o.get("at")).strip() if o.get("at") not in (None, "") else "",
            "atClock": at[0].strftime("%H:%M") if at else None,
            "atDate": at[0].date().isoformat() if at and at[1] else None,
            "role": role_ref,
            "roleName": role_names.get(role_ref) or by_ref_names.get(role_ref),
            "from": o.get("from") or None,
            "to": o.get("to") or None,
            "basis": o.get("basis") or a.get("name") or "",
            "reviewer": o.get("reviewer") or "",
            "_at": at[0] if at else None,
        })
    floor = datetime(1970, 1, 1, tzinfo=clock.tz)
    recs.sort(key=lambda r: (r["_at"] or floor, str(r["ref"] or "")))
    latest: dict[str, dict[str, Any]] = {}
    for r in recs:
        if r["role"]:
            latest[r["role"]] = r
    timed = [r for r in recs if r["_at"] is not None]
    last = timed[-1] if timed else None
    return {
        "ok": True,
        "scope": scope,
        "class": rec_class,
        "order": "desc",
        "roles": [{"ref": r["ref"], "name": r["name"], "title": r["title"], "order": r["order"]} for r in roles],
        "count": len(recs),
        "records": [_public(r) for r in reversed(recs)],
        "latestByRole": {k: _public(v) for k, v in latest.items()},
        "lastReviewAt": last["at"] if last else "",
        "lastReviewClock": last["atClock"] if last else "",
    }
