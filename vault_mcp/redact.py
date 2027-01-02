"""모델로 나가는 결과에서 비밀값을 가린다. 노트 원본과 색인은 바꾸지 않는다.

패턴으로 찾으므로 전부 잡지는 못한다. 확실히 막아야 하는 문서는 denylist 나 `ai: false` 를 쓴다.
"""
from __future__ import annotations

import re

MARK = "[가림]"

# 모양만으로 알 수 있는 값
_TOKENS = re.compile(
    r"apikey_[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_\-]{16,}"
    r"|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_\-]{20,}|xox[abpr]-[A-Za-z0-9\-]{10,}"
    r"|eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
_URL_PASSWORD = re.compile(r"([a-z][a-z0-9+.\-]*://[^/\s:@]+:)(?!\[가림\])([^/\s@]+)(?=@)", re.I)

# 이름표. strong 은 비밀번호류, weak 는 일반 글에도 자주 나오는 말
_STRONG = (r"(?:password|passwd|(?<![A-Za-z])pw(?:d)?(?![A-Za-z])|비밀\s?번호|패스워드|비번"
           r"|(?:secret|private|access|api)[ _\-]?key|private[ _\-]?id(?![A-Za-z])|client[ _\-]?secret)")
_WEAK = r"(?:secret(?![A-Za-z])|token(?![A-Za-z])|토큰|암호(?!화))"
_LABEL = re.compile(
    rf"(?P<label>(?:(?P<strong>{_STRONG})|{_WEAK})[\"'`*_)\]]{{0,4}}[ \t]*(?:\([^)\n]{{0,20}}\))?[ \t]*[:=：][ \t]*)"
    r"(?P<value>[^\n]+)", re.I)
_OPTION = re.compile(r"(--(?:password|token|secret)[ =])(?![\[<$-])(\S+)", re.I)
_SECRET_NAME = re.compile(rf"{_STRONG}|{_WEAK}", re.I)
_STRONG_NAME = re.compile(_STRONG, re.I)
# 이름표 없이 적은 비밀번호("아이디 / 값"): 영문·숫자·기호가 섞인 덩어리
_CHUNK = re.compile(r"(?<![!-~])[\"'`(*]*([A-Za-z0-9!@#$%^&*_+\-]{7,64})(?=$|==|[\s\"'`),/|*])|(?<=/)([A-Za-z0-9!@#$%^&*_+\-]{7,64})(?=$|[\s\"'`),/|*])", re.M)
_QUOTES = " \t\"'`*_|"
_DATA_URI = re.compile(r"(data:[\w.+\-]+/[\w.+\-]+;base64,[A-Za-z0-9+/=\s]*)")   # 붙여 넣은 이미지


def _looks_secret(value: str, strong: bool) -> bool:
    v = value.strip(_QUOTES)
    if not v or v.startswith((MARK, "$", "<", "{", "[[")):
        return False
    first = v.split()[0].rstrip(_QUOTES + ",;")
    if strong:   # "admin / 값" 처럼 여러 칸이면 줄 안의 영문·기호 덩어리를 본다
        return bool(re.match(r"[!-~]{4,}", first) or re.search(r"/[ \t]*[!-~]{4,}", v))
    return bool(re.match(r"[!-~]{6,}", first) and (len(first) >= 16 or re.search(r"[^A-Za-z_\-]", first)))


def _label(m: re.Match) -> str:
    if not _looks_secret(m["value"], bool(m["strong"])):
        return m[0]
    return m["label"] + MARK


def _password_shape(c: str) -> bool:
    c = c.strip("*")
    if not (re.search(r"[A-Za-z]", c) and re.search(r"\d", c)):
        return False
    if len(c) >= 24 and "+" in c and re.search(r"[a-z]", c) and re.search(r"[A-Z]", c):
        return True   # base64 모양의 키
    if c.startswith("$") or re.fullmatch(r"[a-z0-9_\-]+@[a-z0-9_\-]+", c):   # 변수, 사용자@호스트
        return False
    return bool(re.search(r"[!@#$^*]", c.lstrip("#")))


def _chunk(m: re.Match) -> str:
    c = m[1] or m[2]
    return m[0].replace(c, MARK) if _password_shape(c) else m[0]


def _is_label_only(line: str) -> bool:
    s = line.strip(_QUOTES + "#->:：")
    return bool(s) and len(s) <= 30 and bool(re.search(rf"(?:{_STRONG})$", s, re.I))


def _lines(text: str) -> str:
    """표의 비밀번호 열과, 이름표만 있는 줄 다음의 값."""
    lines = text.split("\n")
    columns: list[tuple[int, bool]] = []
    pending = False
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("|"):
            cells = s.strip("|").split("|")
            if not columns:
                columns = [(k, bool(_STRONG_NAME.search(c))) for k, c in enumerate(cells)
                           if _SECRET_NAME.search(c) and len(c.strip()) <= 20]
            elif not set(s) <= set("|-: "):
                hit = False
                for k, strong in columns:   # 값 한 덩어리만 든 칸. 설명 칸은 두고
                    v = cells[k].strip(_QUOTES) if k < len(cells) else ""
                    if re.fullmatch(r"[!-~]{4,}", v) and (strong or (len(v) >= 16 and re.search(r"\d", v))):
                        cells[k], hit = f" {MARK} ", True
                if hit:
                    lines[i] = "|" + "|".join(cells) + "|" + ("\r" if line.endswith("\r") else "")
            pending = False
            continue
        columns = []
        if pending and s and not s.startswith(("```", "~~~")):
            v = s.strip(_QUOTES + "-")
            if re.fullmatch(r"[!-~]{6,}", v) and re.search(r"[^A-Za-z]", v) and "://" not in v:
                lines[i] = line.replace(v, MARK)
            pending = False
        elif _is_label_only(s):
            pending = True
    return "\n".join(lines)


def redact_text(text: str) -> str:
    parts = _DATA_URI.split(text)
    return "".join(p if i % 2 else _redact_plain(p) for i, p in enumerate(parts))


def _redact_plain(text: str) -> str:
    text = _PEM.sub(MARK, text)
    text = _TOKENS.sub(MARK, text)
    text = _URL_PASSWORD.sub(rf"\g<1>{MARK}", text)
    text = _OPTION.sub(rf"\g<1>{MARK}", text)
    text = _LABEL.sub(_label, text)
    text = _CHUNK.sub(_chunk, text)
    return _lines(text)


def redact(value):
    """도구 결과 전체(dict·list 안의 문자열까지)."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: MARK if isinstance(v, str) and v and _SECRET_NAME.fullmatch(str(k).strip().split("_")[-1])
                else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value
