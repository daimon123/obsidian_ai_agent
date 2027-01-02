"""/daily-close: 오늘 기록을 모으고 `## 요약 > ### 하루 요약`만 쓴다. 가상 자료만 쓴다."""
import tempfile
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.vault import Vault, VaultError

REL = "00. Daily/2026/2026-12-01 화.md"
TEXT = """---
type: daily
---
## 업무
- [x] 보고서 제출 #task
- [ ] 회의록 정리 #task
- 배포 일정 확인
## 요약

### 이월 작업

### 하루 요약
"""


class DailyCloseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        self.note = self.root / REL
        self.note.parent.mkdir(parents=True)
        self.note.write_bytes(TEXT.encode())
        self.cfg = Config(vault_path=self.root, db_path=t / "data" / "i.sqlite", change_store=t / "data" / "changes",
                          writer=True, refresh_interval_sec=0)
        self.v = Vault(self.cfg)

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def close(self, summary=None, **kw):
        return self.v.daily_close("2026-12-01", summary, **kw)

    def test_collects_facts_without_writing(self):
        r = self.close()
        self.assertEqual((r["done"], r["open"]), (["보고서 제출 #task"], ["회의록 정리 #task"]))
        self.assertIn("배포 일정 확인", r["content"])
        self.assertEqual(self.note.read_bytes(), TEXT.encode())

    def test_preview_is_default_and_write_touches_only_day_summary(self):
        r = self.close(["보고서를 냈다 #task", "- [ ] 회의록은 남음 (#task #job)", "## 제목 #12 [[노트#절]]"])
        self.assertTrue(r["dry_run"])
        self.assertEqual(r["preview"], ["- 보고서를 냈다", "- 회의록은 남음", "- 제목 #12 [[노트#절]]"])
        self.assertEqual(self.note.read_bytes(), TEXT.encode())
        r = self.close(["보고서를 냈다"], dry_run=False)
        new = self.note.read_text(encoding="utf-8")
        self.assertTrue(r["changed"] and new.startswith(TEXT.rstrip("\n")) and "- 보고서를 냈다" in new)
        self.assertFalse(self.close(["보고서를 냈다"], dry_run=False)["changed"])
        self.assertTrue(self.close(["다시 쓴 요약"], dry_run=False)["changed"])

    def test_user_written_summary_is_never_replaced(self):
        for text in (TEXT + "내가 직접 쓴 요약\n", None):
            if text is None:   # 에이전트가 쓴 뒤 사용자가 고친 경우
                self.note.write_bytes(TEXT.encode())
                self.close(["요약"], dry_run=False)
                text = self.note.read_text(encoding="utf-8") + "내가 덧붙인 줄\n"
            self.note.write_bytes(text.encode())
            with self.assertRaises(VaultError):
                self.close(["새 요약"], dry_run=False)
            self.assertEqual(self.note.read_bytes(), text.encode())

    def test_missing_or_private_note(self):
        with self.assertRaises(VaultError):
            self.v.daily_close("2026-12-02")
        self.note.write_text("---\nai: false\n---\n비밀", encoding="utf-8")
        with self.assertRaises(VaultError):
            self.close()


if __name__ == "__main__":
    unittest.main()
