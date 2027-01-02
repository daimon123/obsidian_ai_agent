"""LLM Wiki 저장소: 원문 1건에서 뽑은 개념 노트를 Vault 밖에 관리한다.

요약은 모델이 하고, 여기서는 변경 감지·근거 절 확인·파일 관리만 한다. 원문은 읽기만 한다.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from pathlib import Path

from .parser import index_tokens, query_terms

SCHEMA = """# LLM Wiki 규칙

- `concepts/<개념>.md`: 개념 하나당 파일 하나. 원문 노트 하나에서 만든다.
- 모든 개념 노트에는 원문 경로와 절이 있다. 원문에 없는 내용은 적지 않는다.
- 이 폴더는 파생 자료다. 직접 고치지 않는다. 원문이 바뀌면 다시 만든다.
- `index.md`(목록), `log.md`(변경 기록), `manifest.json`(원문 해시)은 도구가 관리한다.
"""
_BAD_NAME = re.compile(r'[\\/:*?"<>|#\[\]^\x00-\x1f]')
MAX_CONCEPTS, MAX_NAME, MAX_BODY = 10, 80, 8000
PREAMBLE = "(머리말)"   # 첫 제목 앞의 내용


class WikiError(Exception):
    pass


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)


def rank(query: str, docs: list[tuple[str, str]], limit: int) -> list[int]:
    """(제목, 본문) 목록을 원문 색인과 분리된 임시 색인으로 검색해 순위대로 번호를 돌려준다."""
    terms = query_terms(query)
    if not terms or not docs:
        return []
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE VIRTUAL TABLE f USING fts5(title, body)")
        db.executemany("INSERT INTO f(rowid,title,body) VALUES(?,?,?)",
                       [(i, index_tokens(t), index_tokens(b)) for i, (t, b) in enumerate(docs)])
        sql = "SELECT rowid FROM f WHERE f MATCH ? ORDER BY bm25(f, 5.0, 1.0), rowid LIMIT ?"
        found = db.execute(sql, (" ".join(terms), limit)).fetchall()
        if not found and len(terms) > 1:
            found = db.execute(sql, (" OR ".join(terms), limit)).fetchall()
        return [r[0] for r in found]
    finally:
        db.close()


class Wiki:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.concepts = self.root / "concepts"
        self.manifest = self.root / "manifest.json"

    def load(self) -> dict:
        """{원문 경로: {"hash": str, "concepts": {이름: 요약}, "sections": {절: 해시}, "used": {이름: [절]}}}"""
        if not self.manifest.is_file():
            return {}
        return json.loads(self.manifest.read_text(encoding="utf-8"))

    def page(self, name: str) -> Path:
        return self.concepts / f"{name}.md"

    def owner(self, name: str) -> str | None:
        low = name.lower()   # Windows 는 대소문자를 구분하지 않는다
        return next((src for src, e in self.load().items() if any(n.lower() == low for n in e["concepts"])), None)

    def used_sections(self, source: str, name: str) -> list[str]:
        """개념이 근거로 든 절. 기록이 없으면 개념 노트의 '## 출처'에서 읽는다."""
        used = self.load().get(source, {}).get("used", {}).get(name)
        if used is not None:
            return used
        if not self.page(name).is_file():
            return []
        tail = self.page(name).read_text(encoding="utf-8").rpartition("\n## 출처\n")[2]
        prefix = f"- {source} › "
        return [line[len(prefix):] for line in tail.split("\n") if line.startswith(prefix)]

    def stale(self, source: str, sections: dict[str, str]) -> list[str]:
        """다시 써야 하는 개념: 근거 절이 바뀌었거나, 알 수 없거나, 파일이 없는 것."""
        e = self.load().get(source)
        if not e:
            return []
        old, out = e.get("sections"), []
        for n in e["concepts"]:
            used = self.used_sections(source, n)
            if (old is None or not used or not self.page(n).is_file()
                    or any(s not in sections or old.get(s) != sections[s] for s in used)):
                out.append(n)
        return out

    def record_sections(self, source: str, sections: dict[str, str]) -> None:
        """절 해시가 없는 옛 기록을 원문이 그대로일 때 채운다."""
        data = self.load()
        e = data[source]
        e["used"] = {n: self.used_sections(source, n) for n in e["concepts"]}
        e["sections"] = sections
        self._store(data)

    def validate(self, source: str, sections: list[str], items: list[dict], kept: list[str]) -> list[dict]:
        if len(items) + len(kept) > MAX_CONCEPTS or not (items or kept):
            raise WikiError(f"개념은 1~{MAX_CONCEPTS}개여야 합니다")
        seen, out = {n.lower() for n in kept}, []
        for c in items:
            name = str(c.get("name", "")).strip()
            body = str(c.get("body", "")).replace("\r\n", "\n").strip()
            summary = " ".join(str(c.get("summary", "")).split())
            used = [str(s).strip() for s in c.get("sections") or []]
            if not name or len(name) > MAX_NAME or name.startswith(".") or name.endswith(".") or _BAD_NAME.search(name):
                raise WikiError(f"개념 이름으로 쓸 수 없습니다: {name!r}")
            if name.lower() in seen:
                raise WikiError(f"개념 이름이 중복됩니다: {name}")
            if not body or len(body) > MAX_BODY or not summary:
                raise WikiError(f"{name}: summary 와 body(최대 {MAX_BODY}자)가 필요합니다")
            if sections and not used:
                raise WikiError(f"{name}: 근거 절(sections)이 필요합니다")
            missing = [s for s in used if s not in sections]
            if missing:
                raise WikiError(f"{name}: 원문에 없는 절입니다: {missing}")
            owner = self.owner(name)
            if owner and owner != source:
                raise WikiError(f"{name}: 다른 원문에서 만든 개념 이름입니다. 다른 이름을 쓰세요")
            seen.add(name.lower())
            out.append({"name": name, "summary": summary, "body": body, "sections": used})
        return out

    def _store(self, data: dict) -> None:
        _write(self.manifest, json.dumps(data, ensure_ascii=False, indent=2))
        rows = sorted((n, s, src) for src, e in data.items() for n, s in e["concepts"].items())
        _write(self.root / "index.md", "# 개념 목록\n\n" + "".join(
            f"- [[{n}]] — {s} (원문: {src})\n" for n, s, src in rows))

    def _log(self, today: dt.date, line: str) -> None:
        log = self.root / "log.md"
        prev = log.read_text(encoding="utf-8") if log.is_file() else "# 변경 기록\n\n"
        _write(log, prev + f"- {today.isoformat()} {line}\n")

    def save(self, source: str, source_hash: str, sections: dict[str, str], items: list[dict],
             kept: list[str], today: dt.date) -> dict:
        data = self.load()
        old = data.get(source, {}).get("concepts", {})
        new = {n: old[n] for n in kept}
        used = {n: self.used_sections(source, n) for n in kept}
        new.update({c["name"]: c["summary"] for c in items})
        used.update({c["name"]: c["sections"] for c in items})
        created = [n for n in new if n not in old]
        updated = [c["name"] for c in items if c["name"] in old]
        removed = [n for n in old if n not in new]
        if not (self.root / "SCHEMA.md").is_file():
            _write(self.root / "SCHEMA.md", SCHEMA)
        for n in removed:
            self.page(n).unlink(missing_ok=True)
        for c in items:
            src = "\n".join(f"- {source} › {s}" for s in c["sections"]) or f"- {source}"
            _write(self.page(c["name"]), f"# {c['name']}\n\n> {c['summary']}\n\n{c['body']}\n\n## 출처\n{src}\n")
        data[source] = {"hash": source_hash, "concepts": new, "sections": sections, "used": used}
        self._store(data)
        self._log(today, f"{source}: 생성 {len(created)}, 갱신 {len(updated)}, 삭제 {len(removed)}, 유지 {len(kept)}")
        return {"state": "saved", "created": created, "updated": updated, "removed": removed, "kept": kept}

    def move(self, old: str, new: str, today: dt.date) -> None:
        """원문 이동: 본문은 두고 출처 경로만 바꾼다."""
        data = self.load()
        for n in data[old]["concepts"]:
            if self.page(n).is_file():
                head, mark, tail = self.page(n).read_text(encoding="utf-8").rpartition("\n## 출처\n")
                tail = "".join(f"- {new}" + line[len(old) + 2:] if line.startswith(f"- {old}") else line
                               for line in tail.splitlines(keepends=True))
                _write(self.page(n), head + mark + tail)
        data[new] = data.pop(old)
        self._store(data)
        self._log(today, f"{new}: 원문 이동")

    def forget(self, sources: list[str], today: dt.date) -> list[str]:
        data, removed = self.load(), []
        for src in sources:
            names = list(data.pop(src)["concepts"])
            for n in names:
                self.page(n).unlink(missing_ok=True)
            removed += names
        if sources:
            self._store(data)
            self._log(today, f"원문 없음: 삭제 {len(removed)}")
        return removed
