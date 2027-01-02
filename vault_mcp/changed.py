"""변경 파일 목록. 색인이 남긴 기록(file_log)을 번호(cursor) 이후로 모아 노트별로 합친다."""
from __future__ import annotations

import datetime as dt
import hashlib

from . import search as S
from .index import Index

_EMPTY = hashlib.sha1(b"").hexdigest()


def changed(idx: Index, since: int = 0, limit: int = 100, offset: int = 0, until: int = 0) -> dict:
    latest = idx.db.execute("SELECT seq FROM sqlite_sequence WHERE name='file_log'").fetchone()
    latest = latest[0] if latest else 0
    cursor = min(until, latest) if until else latest
    reset = since > latest   # 색인을 새로 만든 경우
    if reset:
        since = 0
    first: dict[str, tuple] = {}   # 경로 -> (처음 종류, 처음 이전 해시)
    last: dict[str, tuple] = {}    # 경로 -> (마지막 종류, 해시, 시각)
    for r in idx.db.execute("SELECT path,kind,sha1,old_sha1,at FROM file_log WHERE seq>? AND seq<=? ORDER BY seq",
                            (since, cursor)):
        first.setdefault(r["path"], (r["kind"], r["old_sha1"]))
        last[r["path"]] = (r["kind"], r["sha1"], r["at"])
    items: dict[str, dict] = {}
    gone: dict[str, list[str]] = {}   # 해시 -> 지워진 경로
    for p, (kind, sha, at) in last.items():
        born, before = first[p]
        if idx.policy.is_denied(p) or idx.policy.is_index_excluded(p):
            continue
        if kind == "removed":
            if born == "added" or (idx.root / p).exists():   # 잠깐 있었던 노트, 비공개 전환
                continue
            change = "removed"
            gone.setdefault(sha, []).append(p)
        else:
            if S.readable_body(idx, p) is None or idx._is_blocked(p):
                continue
            change = "added" if born == "added" else "modified"
            if change == "modified" and sha == before:   # 되돌린 경우
                continue
        items[p] = {"path": p, "change": change, "at": dt.datetime.fromtimestamp(at).isoformat(timespec="seconds")}
    for p, item in list(items.items()):   # 같은 내용이 지워지고 새로 생기면 이동
        sha = last[p][1]
        if item["change"] == "added" and sha != _EMPTY and len(gone.get(sha, [])) == 1:
            old = gone.pop(sha)[0]
            items.pop(old)
            item.update({"change": "moved", "from": old})
    out = [items[p] for p in sorted(items)]
    return {"cursor": cursor, "reset": reset, "total": len(out), "items": out[offset:offset + limit]}
