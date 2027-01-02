"""변경 파일 목록: 마지막 확인 뒤 새로 생기거나 바뀌거나 옮겨지거나 지워진 노트. 가상 자료만 쓴다."""
import os
import tempfile
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.vault import Vault


class ChangedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        for rel, text in [("03. Area/a.md", "가"), ("03. Area/b.md", "나"), ("03. Area/c.md", "다")]:
            self.w(rel, text)
        self.cfg = Config(vault_path=self.root, db_path=t / "data" / "i.sqlite", refresh_interval_sec=0)
        self.v = Vault(self.cfg)
        self.start = self.v.changed_notes()["cursor"]

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def w(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def changes(self, since=None):
        r = self.v.changed_notes(self.start if since is None else since)
        return {i["path"]: i["change"] for i in r["items"]}, r

    def test_first_index_is_not_a_change(self):
        self.assertEqual(self.changes(0)[0], {})

    def test_added_modified_removed_and_cursor(self):
        self.w("03. Area/new.md", "라")
        self.w("03. Area/a.md", "가 수정")
        (self.root / "03. Area/b.md").unlink()
        os.utime(self.root / "03. Area/c.md", (1, 1))   # 내용이 같으면 변경이 아니다
        got, r = self.changes()
        self.assertEqual(got, {"03. Area/new.md": "added", "03. Area/a.md": "modified", "03. Area/b.md": "removed"})
        self.assertEqual(self.changes(r["cursor"])[0], {})

    def test_move_and_short_lived_notes(self):
        (self.root / "02. Projects").mkdir()
        (self.root / "03. Area/a.md").rename(self.root / "02. Projects/a.md")
        self.w("03. Area/temp.md", "임시")
        self.v.refresh(force=True)
        (self.root / "03. Area/temp.md").unlink()
        got, r = self.changes()
        self.assertEqual(got, {"02. Projects/a.md": "moved"})
        self.assertEqual(r["items"][0]["from"], "03. Area/a.md")

    def test_private_notes_are_not_listed(self):
        self.w("04. Resource/Personal/x.md", "비밀")
        self.w("03. Area/p.md", "---\nai: false\n---\n비밀")
        self.w("03. Area/a.md", "---\nai: false\n---\n가")
        self.assertEqual(self.changes()[0], {})

    def test_paging_and_reset(self):
        for i in range(3):
            self.w(f"03. Area/n{i}.md", str(i))
        r = self.v.changed_notes(self.start, limit=2)
        rest = self.v.changed_notes(self.start, limit=2, offset=2, until=r["cursor"])
        self.assertEqual((r["total"], len(r["items"]), len(rest["items"])), (3, 2, 1))
        self.assertTrue(self.v.changed_notes(10 ** 6)["reset"])


if __name__ == "__main__":
    unittest.main()
