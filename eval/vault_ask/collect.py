"""Hermes 에 30문항을 물어 answers.json 을 만든다. 표준 라이브러리만 쓴다.

  python collect.py strip questions.json ask.json     # 정답을 뺀 질문 파일 만들기
  python collect.py ask ask.json answers.json [--limit N]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# /vault-ask 는 Wiki 전용이라, 원문 검색 평가는 지시문에 조건을 직접 적는다.
PROMPT = ("vault 도구(search, read_note)로 원문에서 근거를 확인해 답해. 근거가 없으면 '확인 불가:'로 시작해. "
          "끝에 '출처' 줄을 두고 그 아래에 '- 원문 경로 › 절 제목' 목록을 적어. 질문: {q}")


def strip(src: Path, dst: Path) -> int:
    items = json.loads(src.read_text(encoding="utf-8"))
    dst.write_text(json.dumps([{"id": q["id"], "question": q["question"]} for q in items],
                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(items)


def parse(output: str) -> tuple[str, list[str]]:
    """답변 본문과 '출처' 아래의 경로 목록을 나눈다."""
    parts = re.split(r"(?m)^[ \t*#]*출처[ \t*:]*$", output.strip(), maxsplit=1)
    cited = []
    if len(parts) == 2:
        for m in re.finditer(r"(?m)^[ \t]*[-*•][ \t]+(.+)$", parts[1]):
            path = m.group(1).split("›")[0].strip().strip("`* ")
            if path.endswith(".md"):
                cited.append(path)
    return parts[0].strip(), cited


def ask(questions: Path, out: Path, limit: int, command: list[str], timeout: int = 300) -> list[str]:
    """이미 답이 있는 문항은 건너뛴다. 실패한 id 목록을 돌려준다."""
    done = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else []
    have = {a["id"] for a in done}
    todo = [q for q in json.loads(questions.read_text(encoding="utf-8")) if q["id"] not in have]
    failed = []
    for q in todo[:limit or None]:
        try:
            r = subprocess.run(command + [PROMPT.format(q=q["question"])], capture_output=True,
                               encoding="utf-8", errors="replace", timeout=timeout)
            code, text = r.returncode, r.stdout.strip()
        except subprocess.TimeoutExpired:
            code, text = -1, ""
        if code != 0 or not text:
            print(f"{q['id']} 실패 (종료 코드 {code})", flush=True)
            failed.append(q["id"])
            if len(failed) >= 3:   # 한도 초과·설정 오류면 더 돌리지 않는다
                break
            continue
        answer, cited = parse(text)
        done.append({"id": q["id"], "answer": answer, "cited": cited, "raw": text})
        out.write_text(json.dumps(done, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{q['id']} 완료 (출처 {len(cited)}건)", flush=True)
    return failed


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("strip"); p.add_argument("src", type=Path); p.add_argument("dst", type=Path)
    p = sub.add_parser("ask"); p.add_argument("questions", type=Path); p.add_argument("out", type=Path)
    p.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)
    if a.cmd == "strip":
        print(f"{strip(a.src, a.dst)}문항")
        return 0
    return 1 if ask(a.questions, a.out, a.limit, ["hermes", "-z"]) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
