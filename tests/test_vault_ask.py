"""/vault-ask 가 쓰는 도구: 색인 뒤에 비공개로 바뀐 자료를 돌려주지 않는지 확인한다."""
import datetime as dt
import tempfile
import time
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.vault import Vault, VaultError


def w(root: Path, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class StaleIndexPolicyTest(unittest.TestCase):
    """색인 갱신 간격 안에서 파일이 바뀐 상황."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        w(self.root, "a/first.md", "달빛서비스 달빛서비스 점검 주기 [[target]]\n")
        w(self.root, "a/second.md", "달빛서비스 보조 설명 [[target]]\n")
        w(self.root, "a/target.md", "대상 문서\n")
        self.cfg = Config(vault_path=self.root, db_path=t / "i.sqlite", refresh_interval_sec=3600)
        self.v = Vault(self.cfg)
        self.v.refresh(force=True)

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def found(self, **kw):
        return [r["path"] for r in self.v.search("달빛서비스", **kw)]

    def make_private(self, rel):
        w(self.root, rel, "---\nai: false\n---\n달빛서비스 비밀 [[target]]\n")

    def test_search_drops_note_made_private_after_index(self):
        self.make_private("a/first.md")
        self.assertEqual(self.found(), ["a/second.md"])

    def test_search_fills_limit_from_next_candidate(self):
        top = self.found(limit=1)[0]
        other = ({"a/first.md", "a/second.md"} - {top}).pop()
        self.make_private(top)
        self.assertEqual(self.found(limit=1), [other])

    def test_search_drops_deleted_note(self):
        (self.root / "a/first.md").unlink()
        self.assertEqual(self.found(), ["a/second.md"])

    def test_search_applies_new_denylist_before_next_sync(self):
        self.v.close()
        self.cfg.denylist = ["a/first.md"]
        self.v = Vault(self.cfg)
        self.v._last_sync = time.time()   # 아직 다시 색인하지 않은 상태
        self.assertEqual(self.found(), ["a/second.md"])

    def test_links_hide_private_sources(self):
        self.make_private("a/first.md")
        self.assertEqual(self.v.get_links("a/target.md")["incoming"], ["a/second.md"])
        with self.assertRaises(VaultError):
            self.v.get_links("a/first.md")

    def test_similar_hides_private_note(self):
        self.make_private("a/first.md")
        self.assertNotIn("a/first.md", [r["path"] for r in self.v.find_similar("a/second.md")])


class FindTasksTest(unittest.TestCase):
    """할 일 질문에 쓰는 find_tasks: 비공개 전환 자료와 시간대."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        w(self.root, "00. Daily/2026/2026-11-02 월.md", "- [ ] 공개 작업 #task\n")
        w(self.root, "00. Daily/2026/2026-11-03 화.md", "- [ ] 가릴 작업 #task\n")
        self.cfg = Config(vault_path=self.root, db_path=t / "i.sqlite", refresh_interval_sec=3600)
        self.v = Vault(self.cfg)
        self.v.refresh(force=True)
        self.v.today = lambda: dt.date(2026, 11, 3)   # 설정 시간대의 오늘

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def texts(self, **kw):
        return [g["text"] for g in self.v.find_tasks(**kw)]

    def test_default_end_date_uses_configured_timezone(self):
        self.assertEqual(self.texts(days=30), ["공개 작업 #task", "가릴 작업 #task"])

    def test_drops_note_made_private_after_index(self):
        w(self.root, "00. Daily/2026/2026-11-03 화.md", "---\nai: false\n---\n- [ ] 가릴 작업 #task\n")
        self.assertEqual(self.texts(days=30), ["공개 작업 #task"])


if __name__ == "__main__":
    unittest.main()
