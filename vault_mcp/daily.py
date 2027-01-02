"""Daily Note 순수 함수: 경로·템플릿 렌더링·`## 요약` 섹션 갱신. (파일 I/O 없음)

`## 요약`은 에이전트가 자동으로 써도 되는 유일한 영역이다. 그 밖의 줄은 한 글자도 바꾸지 않는다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re

from .parser import FM_RE

WEEKDAYS = "월화수목금토일"
SUMMARY = "요약"
CARRYOVER = "이월 작업"
DAY_SUMMARY = "하루 요약"
SKELETON = f"## {SUMMARY}\n\n### {CARRYOVER}\n\n### {DAY_SUMMARY}\n"
_HEAD = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]{0,3}(```+|~~~+)")


def weekday(d: dt.date) -> str:
    return WEEKDAYS[d.weekday()]


def daily_rel(d: dt.date, folder: str = "00. Daily") -> str:
    return f"{folder.strip('/')}/{d.year}/{d.isoformat()} {weekday(d)}.md"


def _fmt(d: dt.date, f: str) -> str:
    return (f.replace("YYYY", f"{d.year:04d}").replace("MM", f"{d.month:02d}")
             .replace("DD", f"{d.day:02d}").replace("ddd", weekday(d)).replace("dd", weekday(d)))


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(줄 번호, 레벨, 제목). 코드 블록 안의 # 는 제외."""
    out, fence = [], None
    for i, line in enumerate(lines):
        m = _FENCE.match(line)
        if m:
            tok = m.group(1)
            if fence is None:
                fence = tok[0]
            elif tok[0] == fence:
                fence = None
            continue
        if fence:
            continue
        h = _HEAD.match(line)
        if h:
            out.append((i, len(h.group(1)), h.group(2).strip()))
    return out


def _split_nl(text: str) -> tuple[list[str], str]:
    nl = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n").split("\n"), nl


def _join(lines: list[str], nl: str) -> str:
    while lines and lines[-1] == "":
        lines.pop()
    return nl.join(lines) + nl


def has_summary(text: str) -> bool:
    lines, _ = _split_nl(text)
    return any(lvl == 2 and t == SUMMARY for _, lvl, t in headings(lines))


def render_template(template: str, d: dt.date) -> str:
    s = template.replace("\r\n", "\n")
    m = FM_RE.match(s)
    if m:
        fm = re.sub(r"(?m)^(creation date:).*$", lambda x: f"{x.group(1)} {d.isoformat()}", m.group(0), count=1)
        s = fm + s[m.end():]
    s = s.replace("{{date}}", d.isoformat()).replace("{{title}}", f"{d.isoformat()} {weekday(d)}")
    s = re.sub(r"\{\{date:([^}]+)\}\}", lambda x: _fmt(d, x.group(1)), s)
    return s


def default_template(d: dt.date) -> str:
    return f"---\ncreation date: {d.isoformat()}\ntype: daily\ntags: \nreference:\n---\n\n"


CLOSE_MARK = "<!-- daily-close:"   # 에이전트가 쓴 하루 요약 표시. 뒤의 값으로 사용자가 고쳤는지 안다


def _digest(lines: list[str]) -> str:
    return hashlib.sha1("\n".join(x.rstrip() for x in lines).strip().encode()).hexdigest()[:12]


def summary_lines(items: list[str]) -> list[str]:
    """요약을 평범한 목록으로 만든다. 체크박스·제목·태그가 새로 생기지 않게 한다."""
    out = []
    for item in items:
        for line in str(item).splitlines():
            s = re.sub(r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+\.\s+)*(?:\[.\]\s*)?", "", line)
            s = re.sub(r"(?<![^\s(])#[^\s#(),\[\]]*[A-Za-z_가-힣][^\s#(),\[\]]*", "", s)   # 태그는 뺀다
            s = re.sub(r"\([\s,]*\)", "", s.replace("<!--", ""))
            s = re.sub(r"[ \t]{2,}", " ", s).strip()
            if s:
                out.append(f"- {s}")
    return out


def marked(body: list[str]) -> list[str]:
    return [f"{CLOSE_MARK}{_digest(body)} -->"] + body


def summary_sub(text: str, sub: str) -> list[str]:
    """`## 요약` 안 `### <sub>` 의 본문 줄(앞뒤 빈 줄 제외)."""
    lines, _ = _split_nl(text)
    hs = headings(lines)
    sec = next((i for i, lvl, t in hs if lvl == 2 and t == SUMMARY), None)
    if sec is None:
        return []
    end = next((i for i, lvl, _ in hs if i > sec and lvl <= 2), len(lines))
    start = next((i for i, lvl, t in hs if sec < i < end and lvl == 3 and t == sub), None)
    if start is None:
        return []
    stop = next((i for i, lvl, _ in hs if start < i < end and lvl <= 3), end)
    return "\n".join(lines[start + 1:stop]).strip("\n").split("\n") if any(lines[start + 1:stop]) else []


def replaceable(current: list[str]) -> bool:
    """비어 있거나, 에이전트가 쓴 그대로일 때만 바꿀 수 있다."""
    if not any(x.strip() for x in current):
        return True
    head = current[0].strip()
    return head.startswith(CLOSE_MARK) and head == f"{CLOSE_MARK}{_digest(current[1:])} -->"


def set_summary_sub(text: str, sub: str, body: list[str]) -> str:
    """`## 요약` 안의 `### <sub>` 본문만 body 로 교체한다. 섹션이 없으면 노트 맨 아래에 만든다."""
    lines, nl = _split_nl(text)
    hs = headings(lines)
    sec = next((i for i, lvl, t in hs if lvl == 2 and t == SUMMARY), None)
    if sec is None:
        while lines and lines[-1] == "":
            lines.pop()
        if lines:
            lines.append("")
        lines += SKELETON.rstrip("\n").split("\n")
        hs = headings(lines)
        sec = next(i for i, lvl, t in hs if lvl == 2 and t == SUMMARY)
    end = next((i for i, lvl, _ in hs if i > sec and lvl <= 2), len(lines))
    subs = [(i, lvl, t) for i, lvl, t in hs if sec < i < end]
    block = [""] + body + [""] if body else [""]
    sub_i = next((i for i, lvl, t in subs if lvl == 3 and t == sub), None)
    if sub_i is None:  # 섹션 끝에 새 하위 제목
        tail = end
        while tail > sec + 1 and lines[tail - 1] == "":
            tail -= 1
        lines[tail:end] = ["", f"### {sub}"] + block
    else:
        sub_end = next((i for i, lvl, _ in subs if i > sub_i and lvl <= 3), end)
        lines[sub_i + 1:sub_end] = block
    return _join(lines, nl)
