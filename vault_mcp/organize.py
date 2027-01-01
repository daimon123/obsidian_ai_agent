"""/para-organize: 최근 고친 노트의 겹침·연결·위치 후보를 모은다. 아무것도 쓰지 않는다."""
from __future__ import annotations

import datetime as dt
import time

from . import inbox as I
from . import search as S
from .index import Index
from .parser import index_tokens

EXCERPT = 600
HIGH, SOME = 0.5, 0.25   # 낱말 조각 집합의 자카드 겹침 기준


def _overlap(a: set[str], b: set[str]) -> str:
    j = len(a & b) / len(a | b) if a and b else 0.0
    return "high" if j >= HIGH else "some" if j >= SOME else "low"


def _similar(idx: Index, cfg, rel: str, body: str) -> list[dict]:
    hits = S.find_similar(idx, rel, 5, skip=lambda p, t: not I._is_evidence(idx, cfg, p, t), title=True)
    mine = set(index_tokens(body).split())
    linked = set(I.linked(idx, cfg, rel))
    out = [{"path": h["path"], "overlap": _overlap(mine, set(index_tokens(S.readable_body(idx, h["path"]) or "").split())),
            "linked": h["path"] in linked} for h in hits]
    out.sort(key=lambda x: ("high", "some", "low").index(x["overlap"]))   # 같은 등급은 검색 순위대로
    return out[:3]


def _in_moc(idx: Index, rel: str) -> bool:
    return any(I.is_moc(r["src"], r["type"]) for r in idx.db.execute(
        "SELECT l.src, n.type FROM links l JOIN notes n ON n.path=l.src WHERE l.resolved=?", (rel,)))


def review(idx: Index, cfg, days: int, limit: int, offset: int) -> dict:
    since = time.time() - days * 86400
    daily_prefix = cfg.daily_folder.rstrip("/") + "/"
    targets, daily = [], []
    for r in idx.db.execute("SELECT path,type,mtime FROM notes WHERE mtime>=? ORDER BY mtime DESC, path",
                            (since,)).fetchall():
        p = r["path"]
        is_daily = p.startswith(daily_prefix)
        if not is_daily and not I._is_evidence(idx, cfg, p, r["type"]):
            continue
        body = S.readable_body(idx, p)
        if body is None or not body.strip():
            continue
        if is_daily:
            daily.append(p)
        else:
            targets.append((p, r["mtime"], body))
    notes = [{"path": p, "modified": dt.date.fromtimestamp(m).isoformat(),
              "excerpt": body.strip()[:EXCERPT], "truncated": len(body.strip()) > EXCERPT,
              "similar": _similar(idx, cfg, p, body), "in_moc": _in_moc(idx, p),
              "folder_candidates": [c["folder"] for c in I.candidates(idx, cfg, p, top=3)]}
             for p, m, body in targets[offset:offset + limit]]
    return {"days": days, "total": len(targets), "notes": notes, "daily": sorted(daily, reverse=True)[:14]}
