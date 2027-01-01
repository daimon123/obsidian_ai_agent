"""/brain-inbox: Inbox 노트의 PARA 위치 후보를 모은다. 아무것도 쓰지 않는다.

후보 폴더는 본문이 비슷한 노트가 있는 폴더다. 최종 추천은 모델이 후보와 본문을 보고 정한다.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from . import search as S
from .index import Index

NEIGHBORS = 15   # 후보 폴더를 고를 때 보는 비슷한 노트 수
EXCERPT = 600


def folder_of(rel: str) -> str:
    return rel.rsplit("/", 1)[0] if "/" in rel else ""


def _under(rel: str, folder: str) -> bool:
    return (rel + "/").lower().startswith(folder.lower() + "/")


def is_moc(rel: str, type_: str | None) -> bool:
    return type_ == "moc" or Path(rel).stem.upper().endswith("MOC")


def _is_evidence(idx: Index, cfg, rel: str, type_: str | None) -> bool:
    """분류 근거로 쓸 수 있는 노트: 이미 분류된 일반 노트."""
    folder = folder_of(rel)
    return bool(folder) and not (is_moc(rel, type_) or idx.policy.is_index_excluded(rel)
                                 or _under(folder, cfg.inbox_folder) or _under(folder, cfg.daily_folder))


def destinations(idx: Index, cfg) -> list[dict]:
    """옮길 수 있는 폴더와 일반 노트 수(MOC 만 있는 폴더는 0)."""
    count: Counter = Counter()
    for r in idx.db.execute("SELECT path,type FROM notes"):
        folder = folder_of(r["path"])
        if (not folder or idx.policy.is_denied(r["path"]) or idx.policy.is_index_excluded(r["path"])
                or _under(folder, cfg.inbox_folder) or _under(folder, cfg.daily_folder)):
            continue
        count[folder] += 0 if is_moc(r["path"], r["type"]) else 1
    return [{"folder": f, "notes": count[f]} for f in sorted(count)]


def candidates(idx: Index, cfg, rel: str, top: int = 5) -> list[dict]:
    """비슷한 노트의 폴더를 순위 가중치(1/순위)로 합산한다."""
    hits = S.find_similar(idx, rel, NEIGHBORS, skip=lambda p, t: not _is_evidence(idx, cfg, p, t), title=True)
    score: Counter = Counter()
    similar: dict[str, list[str]] = {}
    for rank, h in enumerate(hits, 1):
        folder = folder_of(h["path"])
        score[folder] += 1 / rank
        similar.setdefault(folder, []).append(h["path"])
    total = sum(score.values())
    return [{"folder": f, "share": round(s / total, 2), "similar": similar[f][:3]}
            for f, s in sorted(score.items(), key=lambda x: (-x[1], x[0]))[:top]]


def linked(idx: Index, cfg, rel: str) -> list[str]:
    """이 노트와 링크로 이어진, 이미 분류된 노트."""
    paths = {r[0] for r in idx.db.execute(
        "SELECT resolved FROM links WHERE src=? UNION SELECT src FROM links WHERE resolved=?", (rel, rel))}
    out = []
    for p in sorted(x for x in paths if x):
        row = idx.db.execute("SELECT type FROM notes WHERE path=?", (p,)).fetchone()
        if row and _is_evidence(idx, cfg, p, row["type"]) and S.readable_body(idx, p) is not None:
            out.append(p)
    return out


def suggest(idx: Index, cfg, limit: int = 10, offset: int = 0) -> dict:
    rows = idx.db.execute("SELECT path,title,type FROM notes WHERE path LIKE ? ESCAPE '\\' ORDER BY path",
                          (cfg.inbox_folder.replace("%", r"\%").replace("_", r"\_") + "/%",)).fetchall()
    readable = []
    for r in rows:   # 색인 뒤 비공개가 된 노트는 빼고 센다
        body = S.readable_body(idx, r["path"])
        if body is not None and not is_moc(r["path"], r["type"]) and not idx.policy.is_index_excluded(r["path"]):
            readable.append((r, body))
    notes = []
    for r, body in readable[offset:offset + limit]:
        empty = not body.strip()
        notes.append({"path": r["path"], "title": r["title"], "empty": empty,
                      "excerpt": body.strip()[:EXCERPT], "truncated": len(body.strip()) > EXCERPT,
                      "candidates": [] if empty else candidates(idx, cfg, r["path"]),
                      "linked": linked(idx, cfg, r["path"])})
    return {"total": len(readable), "notes": notes, "folders": destinations(idx, cfg)}
