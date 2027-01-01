"""LLM Wiki 저장소: 원문 1건에서 뽑은 개념 노트를 Vault 밖에 관리한다.

요약은 모델이 하고, 여기서는 변경 감지·근거 절 확인·파일 관리만 한다. 원문은 읽기만 한다.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

SCHEMA = """# LLM Wiki 규칙

- `concepts/<개념>.md`: 개념 하나당 파일 하나. 원문 노트 하나에서 만든다.
- 모든 개념 노트에는 원문 경로와 절이 있다. 원문에 없는 내용은 적지 않는다.
- 이 폴더는 파생 자료다. 직접 고치지 않는다. 원문이 바뀌면 다시 만든다.
- `index.md`(목록), `log.md`(변경 기록), `manifest.json`(원문 해시)은 도구가 관리한다.
"""
_BAD_NAME = re.compile(r'[\\/:*?"<>|#\[\]^\x00-\x1f]')
MAX_CONCEPTS, MAX_NAME, MAX_BODY = 10, 80, 8000


class WikiError(Exception):
    pass


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)


class Wiki:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.concepts = self.root / "concepts"
        self.manifest = self.root / "manifest.json"

    def load(self) -> dict:
        """{원문 경로: {"hash": str, "concepts": {이름: 요약}}}"""
        if not self.manifest.is_file():
            return {}
        return json.loads(self.manifest.read_text(encoding="utf-8"))

    def page(self, name: str) -> Path:
        return self.concepts / f"{name}.md"

    def owner(self, name: str) -> str | None:
        low = name.lower()   # Windows 는 대소문자를 구분하지 않는다
        return next((src for src, e in self.load().items() if any(n.lower() == low for n in e["concepts"])), None)

    def validate(self, source: str, sections: list[str], items: list[dict]) -> list[dict]:
        if not items or len(items) > MAX_CONCEPTS:
            raise WikiError(f"개념은 1~{MAX_CONCEPTS}개여야 합니다")
        seen, out = set(), []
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

    def save(self, source: str, source_hash: str, items: list[dict], today: dt.date) -> dict:
        data = self.load()
        old = data.get(source, {}).get("concepts", {})
        new = {c["name"]: c["summary"] for c in items}
        created = [n for n in new if n not in old]
        updated = [n for n in new if n in old]
        removed = [n for n in old if n not in new]
        if not (self.root / "SCHEMA.md").is_file():
            _write(self.root / "SCHEMA.md", SCHEMA)
        for n in removed:
            self.page(n).unlink(missing_ok=True)
        for c in items:
            src = "\n".join(f"- {source} › {s}" for s in c["sections"]) or f"- {source}"
            _write(self.page(c["name"]), f"# {c['name']}\n\n> {c['summary']}\n\n{c['body']}\n\n## 출처\n{src}\n")
        data[source] = {"hash": source_hash, "concepts": new}
        _write(self.manifest, json.dumps(data, ensure_ascii=False, indent=2))
        rows = sorted((n, s, src) for src, e in data.items() for n, s in e["concepts"].items())
        _write(self.root / "index.md", "# 개념 목록\n\n" + "".join(
            f"- [[{n}]] — {s} (원문: {src})\n" for n, s, src in rows))
        log = self.root / "log.md"
        prev = log.read_text(encoding="utf-8") if log.is_file() else "# 변경 기록\n\n"
        _write(log, prev + f"- {today.isoformat()} {source}: 생성 {len(created)}, 갱신 {len(updated)}, 삭제 {len(removed)}\n")
        return {"state": "saved", "created": created, "updated": updated, "removed": removed}
