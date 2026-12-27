"""답변 수집 스크립트(모델 호출 없이 가짜 명령으로 확인)."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "eval/vault_ask"
spec = importlib.util.spec_from_file_location("vault_ask_collect", BASE / "collect.py")
collect = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collect)

# 인코딩 설정과 무관하도록 UTF-8 바이트를 직접 쓴다
FAKE = "import sys;sys.stdout.buffer.write('답입니다.\\n\\n출처\\n- a/문서.md › 절\\n'.encode('utf-8'))"


class CollectTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(collect.parse("PostgreSQL 입니다.\n\n출처\n- 02. P/개요.md › 구성\n- `b.md`"),
                         ("PostgreSQL 입니다.", ["02. P/개요.md", "b.md"]))
        self.assertEqual(collect.parse("확인 불가: 없음"), ("확인 불가: 없음", []))

    def test_strip_removes_answers(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "ask.json"
            self.assertEqual(collect.strip(BASE / "questions.json", dst), 30)
            self.assertEqual({k for q in json.loads(dst.read_text(encoding="utf-8")) for k in q},
                             {"id", "question"})

    def test_ask_saves_and_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            qs, out = Path(d) / "q.json", Path(d) / "a.json"
            qs.write_text(json.dumps([{"id": "A1", "question": "x"}, {"id": "A2", "question": "y"}]),
                          encoding="utf-8")
            cmd = [sys.executable, "-c", FAKE]
            self.assertEqual(collect.ask(qs, out, 1, cmd), [])
            self.assertEqual(collect.ask(qs, out, 0, cmd), [])
            got = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual([a["id"] for a in got], ["A1", "A2"])
            self.assertEqual(got[0]["cited"], ["a/문서.md"])
            bad = [sys.executable, "-c", "raise SystemExit(2)"]
            self.assertEqual(collect.ask(qs, Path(d) / "b.json", 0, bad), ["A1", "A2"])


if __name__ == "__main__":
    unittest.main()
