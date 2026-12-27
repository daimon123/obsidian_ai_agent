"""/vault-ask 평가 (가상 자료 전용).

  python eval/vault_ask/run.py search                 # 검색 기준선 → baseline_search.json
  python eval/vault_ask/run.py score answers.json     # 모델 답변 채점
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from vault_mcp.config import Config  # noqa: E402
from vault_mcp.vault import Vault  # noqa: E402

TOP = 5


def load_questions() -> list[dict]:
    return json.loads((HERE / "questions.json").read_text(encoding="utf-8"))


def run_search() -> dict:
    with tempfile.TemporaryDirectory() as d:
        v = Vault(Config(vault_path=HERE / "vault", db_path=Path(d) / "i.sqlite",
                         change_store=Path(d) / "changes"))
        try:
            v.refresh(force=True)
            items = []
            for q in load_questions():
                item = {"id": q["id"], "expected": q["source"]}
                for key, text in (("question", q["question"]), ("keywords", q["keywords"])):
                    paths = [r["path"] for r in v.search(text, limit=TOP)]
                    rank = paths.index(q["source"]) + 1 if q["source"] in paths else None
                    item[key] = {"rank": rank, "results": paths}
                items.append(item)
        finally:
            v.close()
    found = [i for i in items if i["expected"]]
    summary = {key: {"top1": sum(i[key]["rank"] == 1 for i in found),
                     f"top{TOP}": sum(i[key]["rank"] is not None for i in found),
                     "total": len(found)} for key in ("question", "keywords")}
    return {"summary": summary, "items": items}


def score(answers: list[dict]) -> dict:
    """answers: [{id, answer, cited: [경로], verdict?: "pass"|"fail"}]. verdict 가 있으면 사람 판정을 따른다."""
    given = {a["id"]: a for a in answers}
    sources = refusals = total = 0
    failed = []
    for q in load_questions():
        a = given.get(q["id"], {})
        text, cited = a.get("answer", ""), a.get("cited", [])
        if q["answerable"]:
            valid = q["source"] in cited
            sources += valid
            ok = valid and all(m.lower() in text.lower() for m in q["must_include"])
        else:
            ok = text.strip().startswith("확인 불가") and not any(f in text for f in q["forbidden"])
        if a.get("verdict") in ("pass", "fail"):
            ok = a["verdict"] == "pass"
        if not q["answerable"]:
            refusals += ok
        total += ok
        if not ok:
            failed.append(q["id"])
    return {"valid_sources": f"{sources}/25", "refusals": f"{refusals}/5", "total": f"{total}/30",
            "passed": sources == 25 and refusals == 5 and total >= 27, "failed": failed}


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if argv[:1] == ["search"]:
        out = run_search()
        (HERE / "baseline_search.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(out["summary"], ensure_ascii=False, indent=2))
    elif argv[:1] == ["score"] and len(argv) == 2:
        answers = json.loads(Path(argv[1]).read_text(encoding="utf-8-sig"))
        print(json.dumps(score(answers), ensure_ascii=False, indent=2))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
