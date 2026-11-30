#!/usr/bin/env python3
"""From a blank store, recreate the 七岗目标活动看板 Page + bound Artifacts.

Always point ARTIFACT_STORE (or --store) at a temp file. Refuses the default
live store path unless you pass --force.

Example:
  ARTIFACT_STORE=/tmp/blank-agent-store.json python3 scripts/recreate_agent_page.py
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import store as S  # noqa: E402

LIVE_HINTS = (
    Path.home() / ".artifact-platform" / "store.json",
)

DEFAULT_PARTS = [
    {"id": "overview", "type": "agent-overview", "title": "总览"},
    {
        "id": "roles",
        "type": "agent-roles",
        "title": "岗位页",
        "parts": [{"type": "okr-tree"}, {"type": "gantt"}, {"type": "items"}],
    },
    {"id": "review", "type": "agent-review", "title": "审查台"},
]

BOARD = "page://agent"
ROLE = "art://agent-agent-role-avery"
OBJ = "art://agent-agent-obj-o1"
KR = "art://agent-agent-kr-kr1"
ITEM = "art://agent-agent-item-draft"
REVIEW = "art://agent-agent-review-1"


def recreate(path: Path, *, sample: bool = True) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        S.save_store(
            {"version": 1, "artifacts": [], "views": [], "series": [], "pages": []},
            path,
        )
    page = S.upsert_page(
        "七岗目标活动看板",
        reference=BOARD,
        brick="agent-board",
        parts=DEFAULT_PARTS,
        state={"now": "11:20", "dateLabel": "今天", "manager": ""},
        path=path,
    )
    arts = []
    if sample:
        arts.append(S.upsert_artifact(
            "Avery", reference=ROLE,
            ontology={"class": "岗位", "board": BOARD, "title": "产品", "order": 1},
            path=path,
        ))
        arts.append(S.upsert_artifact(
            "把第一批产品交到真实用户手里", reference=OBJ,
            ontology={"class": "目标", "board": BOARD, "role": ROLE, "code": "O1", "order": 1},
            path=path,
        ))
        arts.append(S.upsert_artifact(
            "面板可编辑的业务页跑通", reference=KR,
            ontology={"class": "KR", "board": BOARD, "role": ROLE, "parent": OBJ, "order": 1},
            path=path,
        ))
        arts.append(S.upsert_artifact(
            "补齐业务页宿主", reference=ITEM,
            ontology={
                "class": "工作项", "board": BOARD, "role": ROLE, "kr": KR,
                "status": "doing", "start": "10:00", "summary": "page.js 宿主",
                "result": "进行中",
            },
            path=path,
        ))
        arts.append(S.upsert_artifact(
            "绿灯：在做", reference=REVIEW,
            ontology={
                "class": "审查记录", "board": BOARD, "role": ROLE,
                "at": "10:30", "to": "green", "basis": "宿主脚本已补上", "reviewer": "负责人",
            },
            path=path,
        ))
    resolved = S.resolve_page(reference=BOARD, path=path)
    bound = S.query_artifacts(path=path)
    mine = [a for a in bound["artifacts"] if (a.get("ontology") or {}).get("board") == BOARD]
    return {
        "ok": True,
        "store": str(path),
        "page": S.public_page(page["page"]),
        "action": page["action"],
        "bound": len(mine),
        "resolved": bool(resolved.get("pages")),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Recreate page://agent on a store (temp only by default).")
    ap.add_argument("--store", default=os.environ.get("ARTIFACT_STORE") or "")
    ap.add_argument("--force", action="store_true", help="Allow writing a live-looking store path.")
    ap.add_argument("--no-sample", action="store_true", help="Only create the empty board page, no demo objects.")
    args = ap.parse_args()
    if not args.store:
        print("Set ARTIFACT_STORE or --store to a temp path. Refusing to guess the live store.", file=sys.stderr)
        return 2
    path = Path(args.store).expanduser().resolve()
    if (not args.force) and any(path == h.expanduser().resolve() for h in LIVE_HINTS if h):
        print(f"Refusing to write live store {path}. Pass --force if you really mean it.", file=sys.stderr)
        return 2
    result = recreate(path, sample=not args.no_sample)
    print(
        "ok action={action} ref={ref} bound={bound} store={store}".format(
            action=result["action"],
            ref=result["page"]["reference"],
            bound=result["bound"],
            store=result["store"],
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
