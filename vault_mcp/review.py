"""/brain-review: 정리가 필요한 노트를 찾아 보고한다. 아무것도 쓰지 않는다."""
from __future__ import annotations

import re
from collections import defaultdict

from . import inbox as I
from . import search as S
from .index import Index

SECTIONS = ("empty", "broken_links", "orphans", "duplicate_titles", "missing_attachments")
_ATTACHMENT = re.compile(r"\.(png|jpe?g|gif|webp|svg|bmp|heic|pdf|mp4|mov|webm|mp3|m4a|wav|zip|7z|docx?|xlsx?|pptx?|hwpx?)$", re.I)
_LINK = re.compile(r"\[\[|\]\(|https?://")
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

    # 링크가 걸린 제목은 내용으로 본다
    empty = [p for p, n in plain.items()
             if not _HEADING.sub(lambda m: m.group(0) if _LINK.search(m.group(0)) else "", n[2]).strip()]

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
        elif to != src and to.lower().endswith(".md"):
            connected.add(src)   # 색인에서 뺀 노트로 가는 링크. 첨부는 서버에 없을 수 있어 세지 않는다

    titles: dict[str, list[str]] = defaultdict(list)
    for p, n in notes.items():
        titles[n[0].lower()].append(p)

    missing = [{"target": t, "count": len(s), "sources": sorted(set(s))[:3]}
               for t, s in sorted(broken.items(), key=lambda x: (-len(x[1]), x[0]))]
    return {
        "empty": empty,
        "broken_links": [x for x in missing if not _ATTACHMENT.search(x["target"])],
        "missing_attachments": [x for x in missing if _ATTACHMENT.search(x["target"])],
        "orphans": [p for p in plain if p not in connected and not p.startswith(inbox)],
        "duplicate_titles": [{"title": notes[ps[0]][0], "paths": ps}
                             for _, ps in sorted(titles.items()) if len(ps) > 1],
    }
