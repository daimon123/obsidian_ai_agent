"""LLM Wiki 저장소: 원문에서 뽑은 개념 노트를 관리한다.

위치는 Vault 밖(wiki_dir) 또는 Vault 안의 전용 폴더(wiki_folder)다.
요약·합치기는 모델이 하고, 여기서는 변경 감지·근거 절 확인·파일 관리만 한다. 원문은 읽기만 한다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from pathlib import Path

import yaml

from .parser import words

RULES = """# LLM Wiki 작업 규칙

이 파일은 사용자가 고친다. 에이전트는 읽고 따른다.

## 진입 판정
- 통과: 다시 찾아볼 지식. 개념 문서로 정리한다.
- 참조: 잠깐 볼 자료. 관련 개념에 한두 줄과 원문 링크만 더한다.
- 모호: 사용자에게 선택지 2개로 묻는다.
- 반려: 일회성 기록·목록·할 일. 만들지 않는다.

## 쓰기
- 원문을 바탕으로 하되 원문보다 나은 문서를 목표로 한다. 틀리거나 오래된 내용은 공식 문서로 확인해 바로잡고, 보강은 확인한 것만 한다.
- 바로잡거나 보강한 곳은 `> [!note] 바로잡음` 상자에 원문 내용, 확인 결과, 공식 링크, 확인 날짜를 적는다.
- 확인할 수 없으면 원문대로 두고 `(확인 필요)`라고 표시한다. 추측으로 고치지 않는다.
- 직접 인용은 원문 하나당 3줄 이하.
- 문서 하나는 200줄 이하. 넘으면 나눈다.
- 같은 개념은 한 문서에 합친다. 원문끼리 다르면 AI가 확인해 맞는 내용으로 합치고 `바로잡음` 상자에 남긴다. 판별할 수 없을 때만 `> [!warning] 충돌` 상자에 양쪽을 적는다.
- 새 개념은 `category`에 `대분류/중분류/소분류` 3단계를 적는다. 이미 있는 분류를 먼저 쓰고, 맞는 것이 없을 때만 새로 만든다.
- 관련 개념은 `[[개념 이름]]`으로 잇는다(3개 권장). 어느 개념과도 이어지지 않은 문서가 남지 않게 `wiki_link`로 보강한다. 반대 방향 링크는 도구가 `## 관련 개념`에 더한다.
- 체크박스(할 일)를 쓰지 않는다.
- `## 내 관점`은 사용자의 말이다. 고치지 않는다.
- 짧게 줄이지 말고 원문의 설명·예시·링크·명령을 살려 정리한다.
- 제목 아래는 탭으로 중첩한 `- ` 목록(아웃라이너)으로 쓴다. 상위 주제 아래에 세부 내용을 들여 쓴다.
- 원문의 그림은 원문에서와 같은 문맥의 위치에 넣는다. 따로 모으지 않는다.
- 가운뎃점(U+00B7)은 쓰지 않는다. `, `나 ` / `로 띄어 쓴다.
- 나란히 놓이는 항목(비교, 명령, 옵션, 단계, 역할)은 표로 정리한다. 표로 만들기 어색한 설명만 목록으로 쓴다.
- 보충 설명, 근거 링크, 용어 풀이는 각주(`[^1]`)로 달고, 각주 내용은 본문 끝에 `[^1]: ...`로 적는다. 필요할 때만 쓴다.
- 출처는 문서 속성 `sources`에 도구가 적는다(최대 10개). 본문에 출처 목록을 만들지 않는다.
- `## AI 관점`(`ai_view`)은 항상 쓴다. `### 원문 핵심`과 `### 원문 밖에서 볼 점`으로 나눠 각 2~4줄로 적는다.
"""
_BAD_NAME = re.compile(r'[\\/:*?"<>|#\[\]^\x00-\x1f]')
_CHECKBOX = re.compile(r"^[ \t>]*[-*+][ \t]+\[.\]", re.M)
_OWN_HEADINGS = re.compile(r"^##[ \t]+(?:출처|내 관점|AI 관점|그림)[ \t]*$", re.M)
RESERVED = {"index", "log", "agents", "manifest"}
MAX_CONCEPTS, MAX_NAME, MAX_BODY, MAX_PERSPECTIVE = 10, 80, 8000, 1000
MAX_AI_VIEW, MAX_SOURCES = 2000, 10
MAX_CATEGORY_PART, UNSORTED = 40, "미분류/기타/기타"
RELATED = "## 관련 개념"
PREAMBLE = "(머리말)"   # 첫 제목 앞의 내용
EMPTIED = "(원문 일부를 더 이상 읽을 수 없어 본문을 비웠습니다. 남은 원문으로 다시 ingest 하세요.)"


class WikiError(Exception):
    pass


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)


def _noext(path: str) -> str:
    return path[:-3] if path.lower().endswith(".md") else path


def _plain(text: str) -> str:
    """가운뎃점을 쉼표로 바꾼다. [[링크]] 안은 원문 경로일 수 있어 그대로 둔다."""
    return "".join(p if p.startswith("[[") else re.sub(r"[ \t]*\u00b7[ \t]*", ", ", p)
                   for p in re.split(r"(!?\[\[[^\]]*\]\])", text))


def _links(sources: list[str]) -> list[str]:
    """속성 sources 값. Obsidian 에서 눌러 원문으로 갈 수 있게 링크로 적는다."""
    return [f"[[{_noext(s)}]]" for s in sources[:MAX_SOURCES]]


def _front(meta: dict) -> str:
    return "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, width=10 ** 6) + "---\n"


def split_page(text: str) -> tuple[str, str, str]:
    """(본문, 내 관점, 출처). 속성·제목·요약 줄은 뺀다."""
    text = text.replace("\r\n", "\n")
    if text.startswith("---\n"):
        text = text.partition("\n---\n")[2]
    head, mark, sources = text.rpartition("\n## 출처\n")
    if not mark:
        head, sources = text, ""
    head = head.partition("\n## AI 관점\n")[0]
    body, mark, view = head.partition("\n## 내 관점\n")
    body = re.sub(r"\A\s*# [^\n]*\n+(?:> [^\n]*(?:\n+|\Z))?", "", body)
    return body.strip(), view.strip(), sources.strip()


def ai_section(text: str) -> str:
    text = text.replace("\r\n", "\n")
    head, mark, tail = text.rpartition("\n## 출처\n")
    head = head if mark else text
    return head.partition("\n## AI 관점\n")[2].strip()


_ITEM = re.compile(r"^([ \t]*)([-*+]|\d+\.)([ \t]+.*)$")
_BLOCK = ("#", "|", ">", "![", "<", "---", "[^")


def outline(body: str) -> str:
    """본문을 탭 들여쓰기 목록으로 맞춘다. 제목·표·인용·그림·코드 블록은 그대로 둔다."""
    out: list[str] = []
    widths: list[int] = []
    fence = ""
    for line in body.split("\n"):
        s = line.strip()
        if fence:
            fence = "" if s.startswith(fence) else fence
        elif s.startswith(("```", "~~~")):
            fence = s[:3]
        elif m := _ITEM.match(line):
            width = len(m[1].replace("\t", "    "))
            while widths and width < widths[-1]:
                widths.pop()
            if not widths or width > widths[-1]:
                widths.append(width)
            line = "\t" * (len(widths) - 1) + m[2] + m[3]
        elif s.startswith("#"):
            widths = []
        elif s and not line[0] in " \t" and not s.startswith(_BLOCK):
            line, widths = "- " + s, [0]
        out.append(line)
    return "\n".join(out)


def category(value) -> str:
    """`대분류/중분류/소분류`. 폴더 이름으로 쓸 수 없으면 WikiError."""
    parts = [p.strip() for p in str(value or "").split("/")]
    if len(parts) != 3 or any(not p or len(p) > MAX_CATEGORY_PART or p.startswith(".") or p.endswith(".")
                              or _BAD_NAME.search(p) for p in parts):
        raise WikiError(f"category 는 '대분류/중분류/소분류' 3단계여야 합니다: {value!r}")
    return "/".join(parts)


def links(text: str) -> set[str]:
    """코드 블록 밖의 [[링크]] 대상(소문자). 그림 삽입은 뺀다."""
    text = re.sub(r"```.*?```|`[^`\n]*`", "", text, flags=re.S)
    return {m.split("|")[0].split("#")[0].rstrip("\\").strip().lower()
            for m in re.findall(r"(?<!!)\[\[([^\]]+)\]\]", text)}


def add_related(text: str, names: list[str]) -> str:
    """`## 관련 개념`에 링크를 더한다. 없으면 각주, 내 관점, AI 관점 앞에 만든다."""
    lines = text.split("\n")
    fence, start, end = False, None, None
    for i, line in enumerate(lines):
        if line.startswith(("```", "~~~")):
            fence = not fence
        if fence:
            continue
        stop = line.startswith(("## ", "[^"))
        if start is None:
            if line.strip() == RELATED:
                start = i
            elif line.strip() in ("## 내 관점", "## AI 관점") or re.match(r"\[\^[^\]]+\]:", line):
                end = i
                break
        elif stop:
            end = i
            break
    end = len(lines) if end is None else end
    at = end
    while at and not lines[at - 1].strip():
        at -= 1
    add = [f"- [[{n}]]" for n in names]
    if start is None:
        add = ["", RELATED, "", *add]
    elif lines[at - 1].startswith("|") or lines[at - 1].strip() == RELATED:
        add = ["", *add]
    tail = lines[end:]
    return "\n".join(lines[:at] + add + ([""] + tail if tail else [""]))


_JOSA = re.compile(r"(?<=.)(으로|에서|에게|이란|은|는|이|가|을|를|의|에|로|와|과|도|란)$")
_FILLER = {"언제", "어떻게", "어떤", "무엇", "뭐", "뭐야", "왜", "좋아", "좋은", "좋을까", "게", "거", "것", "때", "수",
           "해", "해줘", "줘", "알려줘", "설명", "설명해줘", "대해", "대해서", "관해", "쓰는", "써", "있어", "하는", "방법"}


def rank(query: str, docs: list[tuple[str, str]], limit: int) -> list[int]:
    """(제목, 본문) 목록의 순위. 개념 노트는 수가 적어 부분 문자열로 찾는다(조사·군말은 뺀다)."""
    found = words(query.lower())
    terms = [_JOSA.sub("", w) for w in found if w not in _FILLER]
    terms = list(dict.fromkeys(x for x in terms if x and x not in _FILLER)) or found
    low = [(t.lower(), b.lower()) for t, b in docs]

    def has(term: str, text: str) -> int:
        if term.isascii():
            return len(re.findall(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text))
        return text.count(term)

    scores = [0.0] * len(docs)
    for term in terms:
        hits = [(has(term, t), has(term, b)) for t, b in low]
        df = sum(1 for t, b in hits if t or b)
        if not df:
            continue
        weight = math.log(1 + len(docs) / df)
        for i, (t, b) in enumerate(hits):
            if t or b:
                scores[i] += weight * (5 * bool(t) + 1 + min(b, 4) / 4)
    order = sorted((i for i in range(len(docs)) if scores[i]), key=lambda i: (-scores[i], len(docs[i][0]), i))
    return order[:limit]


class Wiki:
    """manifest.md: {원문 경로: {"hash", "concepts": {이름: 요약}, "sections": {절: 해시},
    "used": {이름: [절]}, "dirty": [다시 써야 하는 이름]}}. Markdown 이라 Sync 로 함께 옮겨진다."""

    def __init__(self, root: Path, raw: str = ""):
        self.root = Path(root)
        self.raw = raw.strip("/")
        self.concepts = self.root / "wiki"
        self._index: dict[str, Path] = {}
        self.answers = self.root / "answers"
        self.manifest = self.root / "manifest.md"

    def load(self) -> dict:
        if self.manifest.is_file():
            text = self.manifest.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
            block = text.partition("```json\n")[2].partition("\n```")[0]
            try:
                return json.loads(block)
            except ValueError as e:
                raise WikiError("manifest.md 를 읽을 수 없습니다. 직접 고쳤다면 되돌려 주세요") from e
        old = self.root / "manifest.json"   # 이전 형식
        return json.loads(old.read_text(encoding="utf-8")) if old.is_file() else {}

    def taken_over(self) -> bool:
        """처음 쓰는 폴더에 다른 문서가 있으면 True (설정 실수로 사용자 폴더를 덮어쓰지 않는다)."""
        if not self.root.is_dir() or self.manifest.is_file() or (self.root / "manifest.json").is_file():
            return False
        return any(p.name != "AGENTS.md" for p in self.root.rglob("*.md"))

    def rules(self) -> str:
        p = self.root / "AGENTS.md"
        return p.read_text(encoding="utf-8-sig") if p.is_file() else RULES

    def page(self, name: str) -> Path:
        """`wiki/<대분류>/<중분류>/<소분류>/<이름>.md`. 사용자가 다른 폴더로 옮겨도 이름으로 찾는다."""
        low = name.lower()
        found = self._index.get(low)
        if found is None or not found.is_file():
            self._index = {}
            for p in sorted(self.concepts.rglob("*.md")):
                self._index.setdefault(p.stem.lower(), p)
            found = self._index.get(low)
        return found or self.concepts / f"{name}.md"

    def categories(self) -> list[str]:
        """지금 쓰는 분류 폴더."""
        return sorted({p.parent.relative_to(self.concepts).as_posix() for p in self.concepts.rglob("*.md")
                       if p.parent != self.concepts})

    def link(self, pairs: dict[str, list[str]]) -> int:
        """{개념: [더할 링크]}를 적는다. 더한 링크 수를 돌려준다."""
        count = 0
        for name, targets in pairs.items():
            text = self.text(name).replace("\r\n", "\n")
            have = links(text)
            todo = [t for t in dict.fromkeys(targets) if t.lower() not in have and t.lower() != name.lower()]
            if todo:
                _write(self.page(name), add_related(text, todo))
                count += len(todo)
        return count

    def backlink(self, allowed: list[str]) -> int:
        """A 가 B 를 링크하면 B 에도 A 를 더한다. allowed: 지금 읽을 수 있는 개념."""
        names = {n.lower(): n for n in allowed if self.page(n).is_file()}
        out = {low: links(self.text(n)) for low, n in names.items()}
        pairs: dict[str, list[str]] = {}
        for src, targets in out.items():
            for t in sorted(targets):
                if t in names and t != src and src not in out[t]:
                    pairs.setdefault(names[t], []).append(names[src])
        return self.link(pairs)

    def text(self, name: str) -> str:
        return self.page(name).read_text(encoding="utf-8-sig")

    def page_hash(self, name: str) -> str:
        return hashlib.sha256(self.page(name).read_bytes()).hexdigest()

    def owners(self, name: str, data: dict | None = None) -> list[str]:
        low = name.lower()   # Windows 는 대소문자를 구분하지 않는다
        data = self.load() if data is None else data
        return [src for src, e in data.items() if any(n.lower() == low for n in e["concepts"])]

    def names(self, data: dict | None = None) -> dict[str, list[str]]:
        """{개념 이름: [원문]} (manifest 순서)."""
        out: dict[str, list[str]] = {}
        for src, e in (self.load() if data is None else data).items():
            for n in e["concepts"]:
                out.setdefault(n, []).append(src)
        return out

    def used_sections(self, source: str, name: str, data: dict | None = None) -> list[str]:
        """개념이 근거로 든 절. 기록이 없으면 개념 노트의 '## 출처'에서 읽는다."""
        data = self.load() if data is None else data
        used = data.get(source, {}).get("used", {}).get(name)
        if used is not None:
            return used
        if not self.page(name).is_file():
            return []
        prefixes = (f"- {source} › ", f"- [[{_noext(source)}]] › ")
        return [line[len(p):] for line in split_page(self.text(name))[2].split("\n")
                for p in prefixes if line.startswith(p)]

    def stale(self, source: str, sections: dict[str, str]) -> list[str]:
        """다시 써야 하는 개념: 근거 절이 바뀌었거나, 알 수 없거나, 파일이 없거나, 비워진 것."""
        data = self.load()
        e = data.get(source)
        if not e:
            return []
        old, out = e.get("sections"), []
        for n in e["concepts"]:
            used = self.used_sections(source, n, data)
            if (old is None or not used or not self.page(n).is_file() or n in e.get("dirty", [])
                    or any(s not in sections or old.get(s) != sections[s] for s in used)):
                out.append(n)
        return out

    def record_sections(self, source: str, sections: dict[str, str]) -> None:
        """절 해시가 없는 옛 기록을 원문이 그대로일 때 채운다."""
        data = self.load()
        e = data[source]
        e["used"] = {n: self.used_sections(source, n, data) for n in e["concepts"]}
        e["sections"] = sections
        self._store(data)

    def record_images(self, source: str, images: dict[str, list[str]]) -> None:
        data = self.load()
        data[source]["images"] = images
        self._store(data)

    def check_images(self, source: str, images: dict[str, list[str]], items: list[dict], kept: list[str]) -> None:
        """원문의 그림이 본문에서 빠지지 않게 한다."""
        data = self.load()
        bodies = [c["body"] for c in items]
        bodies += [self.text(n) for n in kept if self.page(n).is_file()]
        bodies += [self.text(n) for n in data.get(source, {}).get("concepts", {}) if n in kept and self.page(n).is_file()]
        here = [i for c in items for s in c["sections"] for i in images.get(s, [])]
        missing = [i for i in dict.fromkeys(here) if not any(i in b for b in bodies)]
        for c in items:   # 합칠 때 다른 원문의 그림을 잃지 않는다
            name = c["name"]
            if not self.page(name).is_file():
                continue
            old = self.text(name)
            for src in self.owners(name, data):
                if src == source:
                    continue
                for s in self.used_sections(src, name, data):
                    missing += [i for i in data[src].get("images", {}).get(s, [])
                                if i in old and i not in c["body"] and i not in missing]
        if missing:
            raise WikiError("원문의 그림이 본문에 없습니다. 원문에서와 같은 문맥의 위치에 그대로 넣으세요: "
                            + " ".join(missing))

    def validate(self, source: str, sections: list[str], items: list[dict], kept: list[str],
                 taken: set[str]) -> list[dict]:
        """taken: Wiki 밖 노트 이름(소문자). 개념 이름이 겹치면 [[링크]]가 모호해진다."""
        if len(items) + len(kept) > MAX_CONCEPTS or not (items or kept):
            raise WikiError(f"개념은 1~{MAX_CONCEPTS}개여야 합니다")
        data = self.load()
        exact = {n.lower(): n for n in self.names(data)}
        mine = data.get(source, {}).get("concepts", {})
        seen, out = {n.lower() for n in kept}, []
        for c in items:
            name = _plain(str(c.get("name", "")).strip())
            body = _plain(str(c.get("body", "")).replace("\r\n", "\n").strip())
            summary = _plain(" ".join(str(c.get("summary", "")).split()))
            view = " ".join(str(c.get("perspective") or "").split())
            used = [str(s).strip() for s in c.get("sections") or []]
            name = exact.get(name.lower(), name)
            if not name or len(name) > MAX_NAME or name.startswith(".") or name.endswith(".") or _BAD_NAME.search(name):
                raise WikiError(f"개념 이름으로 쓸 수 없습니다: {name!r}")
            if name.lower() in seen:
                raise WikiError(f"개념 이름이 중복됩니다: {name}")
            if not body or len(body) > MAX_BODY or not summary:
                raise WikiError(f"{name}: summary 와 body(최대 {MAX_BODY}자)가 필요합니다")
            if len(view) > MAX_PERSPECTIVE:
                raise WikiError(f"{name}: perspective 는 {MAX_PERSPECTIVE}자까지입니다")
            if _CHECKBOX.search(body) or _OWN_HEADINGS.search(body):
                raise WikiError(f"{name}: body 에 체크박스, '## 출처', '## 내 관점'을 쓸 수 없습니다")
            others = [s for s in self.owners(name, data) if s != source]
            if name in exact.values():
                if others:   # 다른 원문과 함께 쓰는 문서는 읽고 합쳐야 한다
                    if not self.page(name).is_file() or c.get("merge_hash") != self.page_hash(name):
                        raise WikiError(f"{name}: 이미 있는 개념입니다. wiki_read 로 읽고, "
                                        "내용을 합친 body 와 그 merge_hash 를 보내세요")
            else:
                if name.lower() in RESERVED or name.lower() in taken:
                    raise WikiError(f"{name}: 이미 있는 노트나 예약된 이름입니다. 다른 이름을 쓰세요")
                if self.page(name).is_file():
                    raise WikiError(f"{name}: 기록에 없는 파일이 이미 있습니다")
            drop = bool(sections) and not used
            if drop and not (others and name in mine):
                raise WikiError(f"{name}: 근거 절(sections)이 필요합니다")
            missing = [s for s in used if s not in sections]
            if missing:
                raise WikiError(f"{name}: 원문에 없는 절입니다: {missing}")
            folder = ""
            if not self.page(name).is_file():
                folder = category(c.get("category"))
            seen.add(name.lower())
            ai = _plain(str(c.get("ai_view") or "").replace("\r\n", "\n").strip())
            if len(ai) > MAX_AI_VIEW:
                raise WikiError(f"{name}: ai_view 는 {MAX_AI_VIEW}자까지입니다")
            if _CHECKBOX.search(ai) or _OWN_HEADINGS.search(ai):
                raise WikiError(f"{name}: ai_view 에 체크박스와 '##' 관점, 출처 제목을 쓸 수 없습니다")
            out.append({"name": name, "summary": summary, "body": outline(body), "sections": used,
                        "perspective": view, "ai_view": ai, "drop": drop, "category": folder})
        for n in mine:
            if n.lower() not in seen and any(s != source for s in self.owners(n, data)):
                raise WikiError(f"{n}: 다른 원문과 함께 쓰는 개념입니다. 합친 내용을 다시 보내세요"
                                "(이 원문의 내용이 없어졌으면 빼고 sections 를 비웁니다)")
        return out

    def _store(self, data: dict) -> None:
        _write(self.manifest, "# Wiki 상태 기록\n\n도구가 관리합니다. 고치지 마세요.\n\n```json\n"
               + json.dumps(data, ensure_ascii=False, indent=1) + "\n```\n")
        (self.root / "manifest.json").unlink(missing_ok=True)
        rows: dict[str, tuple[str, list[str]]] = {}
        for src, e in data.items():
            for n, s in e["concepts"].items():
                rows.setdefault(n, (s, []))[1].append(src)
        groups: dict[str, list[str]] = {}
        for n, (s, srcs) in sorted(rows.items()):
            path = self.page(n)
            area = path.parent.relative_to(self.concepts).as_posix() if path.is_file() else UNSORTED
            groups.setdefault(area, []).append(f"- [[{n}]] — {s} (원문: {', '.join(srcs)})\n")
        _write(self.root / "index.md", "# 개념 목록\n" + "".join(
            f"\n## {a}\n\n" + "".join(groups[a]) for a in sorted(groups)))

    def _log(self, today: dt.date, line: str) -> None:
        log = self.root / "log.md"
        prev = log.read_text(encoding="utf-8") if log.is_file() else "# 변경 기록\n\n"
        _write(log, prev + f"- {today.isoformat()} {line}\n")

    def _write_page(self, name: str, summary: str, body: str, view: str, data: dict, today: dt.date,
                    ai: str = "", folder: str = "") -> None:
        srcs = self.owners(name, data)
        created = today.isoformat()
        if self.page(name).is_file():
            m = re.search(r"^creation date: '?([\d-]+)", self.text(name), re.M)
            created = m[1] if m else created
        meta = {"creation date": created, "type": "wiki", "tags": None, "summary": summary, "sources": _links(srcs)}
        mine = f"\n\n## 내 관점\n\n{view}" if view else ""
        mine += f"\n\n## AI 관점\n\n{ai}" if ai else ""
        path = self.page(name)
        if not path.is_file():
            path = self.concepts / (folder or UNSORTED) / f"{name}.md"
        _write(path, f"{_front(meta)}\n# {name}\n\n> {summary}\n\n{body}{mine}\n")

    def save(self, source: str, source_hash: str, sections: dict[str, str], items: list[dict],
             kept: list[str], today: dt.date, images: dict[str, list[str]] | None = None) -> dict:
        data = self.load()
        prev = data.get(source, {})
        old = prev.get("concepts", {})
        stay = [c for c in items if not c["drop"]]
        new = {n: old[n] for n in kept}
        used = {n: self.used_sections(source, n, data) for n in kept}
        new.update({c["name"]: c["summary"] for c in stay})
        used.update({c["name"]: c["sections"] for c in stay})
        before = self.names(data)
        created = [c["name"] for c in stay if c["name"] not in before]
        updated = [c["name"] for c in items if c["name"] in before]
        removed = [n for n in old if n not in new and before[n] == [source]]
        if not (self.root / "AGENTS.md").is_file():
            _write(self.root / "AGENTS.md", RULES)
        data[source] = {"hash": source_hash, "concepts": new, "sections": sections, "used": used,
                        "images": images or {}}
        for n in removed:
            if self.page(n).is_file():
                view = split_page(self.text(n))[1]
                if view:   # 사용자의 말은 지우지 않고 기록에 남긴다
                    self._log(today, f"삭제한 개념 {n} 의 내 관점: " + " / ".join(view.split("\n")))
                self.page(n).unlink()
        for c in items:
            name = c["name"]
            view = split_page(self.text(name))[1] if self.page(name).is_file() else ""
            if c["perspective"]:
                view = (view + "\n" if view else "") + f"- {today.isoformat()}: {c['perspective']}"
            ai = ai_section(self.text(name)) if self.page(name).is_file() else ""
            if c["ai_view"]:
                ai = outline(c["ai_view"])
            for src, e in data.items():
                if name in e["concepts"]:
                    e["concepts"][name] = c["summary"]
                    if name in e.get("dirty", []):
                        e["dirty"].remove(name)
            self._write_page(name, c["summary"], c["body"], view, data, today, ai, c["category"])
        if not new:
            del data[source]
        self._store(data)
        self._log(today, f"{source}: 생성 {len(created)}, 갱신 {len(updated)}, 삭제 {len(removed)}, 유지 {len(kept)}")
        return {"state": "saved", "created": created, "updated": updated, "removed": removed, "kept": kept}

    def move(self, old: str, new: str, today: dt.date) -> None:
        """원문 이동: 본문은 두고 출처 경로만 바꾼다."""
        data = self.load()
        data[new] = data.pop(old)
        for n, summary in data[new]["concepts"].items():
            if self.page(n).is_file():
                body, view, sources = split_page(self.text(n))
                ai = ai_section(self.text(n))
                if "used" not in data[new]:   # 옛 기록은 출처를 먼저 읽어 둔다
                    data[new]["used"] = {
                        k: [line.partition(" › ")[2] for line in split_page(self.text(k))[2].split("\n")
                            if old in line or _noext(old) in line]
                        for k in data[new]["concepts"] if self.page(k).is_file()}
                self._write_page(n, summary, body, view, data, today, ai)
        self._store(data)
        self._log(today, f"{new}: 원문 이동")

    def forget(self, sources: list[str], today: dt.date) -> list[str]:
        """원문을 읽을 수 없게 된 개념: 혼자 쓰던 것은 지우고, 함께 쓰던 것은 본문을 비운다."""
        data, removed = self.load(), []
        if not sources:
            return removed
        gone: dict[str, None] = {}
        for src in sources:
            gone.update(dict.fromkeys(data.pop(src)["concepts"]))
        for n in gone:
            if not self.owners(n, data):
                self.page(n).unlink(missing_ok=True)
                removed.append(n)
                continue
            view = split_page(self.text(n))[1] if self.page(n).is_file() else ""
            for e in data.values():
                if n in e["concepts"]:
                    e["concepts"][n] = "(다시 정리 필요)"
                    e.setdefault("dirty", []).append(n)
            self._write_page(n, "(다시 정리 필요)", EMPTIED, view, data, today)
        self._store(data)
        self._log(today, f"원문 없음: 삭제 {len(removed)}, 비움 {len(gone) - len(removed)}")
        return removed

    # ---- 저장한 답변 (개념 검색·근거에는 쓰지 않는다) ----
    def save_answer(self, title: str, body: str, sources: list[str], taken: set[str], today: dt.date) -> Path:
        title, body = title.strip(), body.replace("\r\n", "\n").strip()
        if not title or len(title) > MAX_NAME or title.startswith(".") or _BAD_NAME.search(title):
            raise WikiError(f"제목으로 쓸 수 없습니다: {title!r}")
        if not body or len(body) > MAX_BODY or not sources:
            raise WikiError(f"body(최대 {MAX_BODY}자)와 sources 가 필요합니다")
        if _CHECKBOX.search(body) or _OWN_HEADINGS.search(body):
            raise WikiError("body 에 체크박스, '## 출처', '## 내 관점'을 쓸 수 없습니다")
        p = self.answers / f"{title}.md"
        low = title.lower()
        if p.exists() or low in RESERVED or low in taken or any(n.lower() == low for n in self.names()):
            raise WikiError(f"같은 이름의 문서가 있습니다: {title}")
        if not (self.root / "AGENTS.md").is_file():
            _write(self.root / "AGENTS.md", RULES)
        if not self.manifest.is_file():
            self._store(self.load())
        meta = {"creation date": today.isoformat(), "type": "wiki-answer", "tags": None, "sources": _links(sources)}
        _write(p, f"{_front(meta)}\n# {title}\n\n{_plain(body)}\n")
        self._log(today, f"답변 저장: {title}")
        return p

    def answer_sources(self) -> dict[str, list[str]]:
        out = {}
        for p in sorted(self.answers.glob("*.md")):
            text = p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
            try:
                meta = yaml.safe_load(text.split("\n---\n")[0].removeprefix("---\n")) or {}
                paths = [str(s).removeprefix("[[").removesuffix("]]") for s in meta.get("sources") or []]
                out[p.stem] = [s if s.lower().endswith(".md") else s + ".md" for s in paths]
            except (yaml.YAMLError, AttributeError):
                out[p.stem] = []
        return out
