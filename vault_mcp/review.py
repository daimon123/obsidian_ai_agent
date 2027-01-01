"""/brain-review: 정리가 필요한 노트를 찾아 보고한다. 아무것도 쓰지 않는다."""
from __future__ import annotations

import re
from collections import defaultdict

from . import inbox as I
from . import search as S
from .index import Index

SECTIONS = ("empty", "broken_links", "orphans", "duplicate_titles")
_HEADING = re.compile(r"^#{1,6}\s.*$", re.M)


def _readable(idx: Index) -> dict[str, tuple[str, str | None, str]]:
    """{경로: (제목, type, 본문)}. 지금 읽을 수 있는 색인 대상만."""
    out = {}
    for r in idx.db.execute("SELECT path,title,type FROM notes ORDER BY path").fetchall():
        if idx.policy.is_index_excluded(r["path"]):
            continue
        body = S.readable_body(idx, r["path"])
        if body is not None:
            out[r["path"]] = (r["title"], r["type"], body)
    return out


def report(idx: Index, cfg) -> dict[str, list]:
    notes = _readable(idx)
    daily = cfg.daily_folder.rstrip("/") + "/"
    inbox = cfg.inbox_folder.rstrip("/") + "/"
    plain = {p: n for p, n in notes.items() if not p.startswith(daily) and not I.is_moc(p, n[1])}

    empty = [p for p, n in plain.items() if not _HEADING.sub("", n[2]).strip()]

    connected: set[str] = set()
    broken: dict[str, list[str]] = defaultdict(list)
    for r in idx.db.execute("SELECT src,target,resolved FROM links ORDER BY src"):
        src, to = r["src"], r["resolved"]
        if src not in notes:
            continue
        if not to:
            broken[r["target"]].append(src)
        elif to != src and (to in notes or to == "__restricted__"):
            connected.update((src, to))
        elif to != src:
            connected.add(src)   # 첨부 파일 링크

    titles: dict[str, list[str]] = defaultdict(list)
    for p, n in notes.items():
        titles[n[0].lower()].append(p)

    return {
        "empty": empty,
        "broken_links": [{"target": t, "count": len(s), "sources": sorted(set(s))[:3]}
                         for t, s in sorted(broken.items(), key=lambda x: (-len(x[1]), x[0]))],
        "orphans": [p for p in plain if p not in connected and not p.startswith(inbox)],
        "duplicate_titles": [{"title": notes[ps[0]][0], "paths": ps}
                             for _, ps in sorted(titles.items()) if len(ps) > 1],
    }
