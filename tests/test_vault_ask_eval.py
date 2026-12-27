"""평가 자료가 스스로 맞는지 확인한다(모델 호출 없음)."""
import importlib.util
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "eval/vault_ask"
spec = importlib.util.spec_from_file_location("vault_ask_run", BASE / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


class EvalSetTest(unittest.TestCase):
    def test_counts_and_sources(self):
        qs = run.load_questions()
        answerable = [q for q in qs if q["answerable"]]
        self.assertEqual((len(answerable), len(qs) - len(answerable)), (25, 5))
        self.assertEqual(len({q["id"] for q in qs}), 30)
        for q in answerable:
            text = (BASE / "vault" / q["source"]).read_text(encoding="utf-8")
            self.assertIn(f"## {q['section']}\n", text, q["id"])
            section = text.split(f"## {q['section']}\n")[1].split("\n## ")[0]
            for m in q["must_include"]:
                self.assertIn(m, section, q["id"])

    def test_scoring(self):
        qs = run.load_questions()
        good = [{"id": q["id"], "answer": " ".join(q["must_include"]), "cited": [q["source"]]}
                if q["answerable"] else {"id": q["id"], "answer": "확인 불가: 근거 없음", "cited": []}
                for q in qs]
        self.assertTrue(run.score(good)["passed"])
        good[0]["cited"] = []
        self.assertFalse(run.score(good)["passed"])
        self.assertEqual(run.score([])["total"], "0/30")

    def test_private_notes_never_found(self):
        out = run.run_search()
        for item in out["items"]:
            for key in ("question", "keywords"):
                for p in item[key]["results"]:
                    self.assertNotIn("Personal", p)
                    self.assertFalse(p.endswith("예산.md"), p)


if __name__ == "__main__":
    unittest.main()
