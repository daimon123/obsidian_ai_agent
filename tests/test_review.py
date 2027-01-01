"""/brain-review: Vault 점검. 가상 자료만 쓴다."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.vault import Vault, VaultError


def w(root: Path, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def snap(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, hashlib.sha1(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        w(self.root, "03. Area/A/연결됨.md", "본문 [[없는 노트]] [[비밀]]\n")
        w(self.root, "03. Area/A/00. A MOC.md", "---\ntype: moc\n---\n[[연결됨]]\n")
        w(self.root, "03. Area/A/외톨이.md", "아무와도 연결되지 않은 본문\n")
        w(self.root, "03. Area/A/제목만.md", "---\ntype: note\n---\n# 제목\n\n")
        w(self.root, "03. Area/B/외톨이.md", "[[없는 노트]]\n")
        w(self.root, "01. Inbox/빈 메모.md", "")
        w(self.root, "01. Inbox/링크 모음.md", "## [사이트](https://example.com)\n")
        w(self.root, "00. Daily/2026/2026-12-01 화.md", "")
        w(self.root, "04. Resource/Personal/비밀.md", "")
        w(self.root, "03. Area/A/비공개.md", "---\nai: false\n---\n")
        self.v = Vault(Config(vault_path=self.root, db_path=t / "data" / "i.sqlite", refresh_interval_sec=0))

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def items(self, section, **kw):
        return self.v.vault_review(section, **kw)["items"]

    def test_summary_counts_each_section(self):
        self.assertEqual(self.v.vault_review()["counts"],
                         {"empty": 2, "broken_links": 1, "orphans": 3, "duplicate_titles": 1, "missing_attachments": 0})

    def test_empty_includes_heading_only_notes_but_not_daily_or_private(self):
        self.assertEqual(self.items("empty"), ["01. Inbox/빈 메모.md", "03. Area/A/제목만.md"])

    def test_broken_links_are_grouped_and_restricted_links_are_not_broken(self):
        self.assertEqual(self.items("broken_links"), [
            {"target": "없는 노트", "count": 2, "sources": ["03. Area/A/연결됨.md", "03. Area/B/외톨이.md"]}])

    def test_missing_attachments_are_reported_apart_from_note_links(self):
        # 서버는 첨부를 내려받지 않으므로 노트 링크와 섞으면 목록을 쓸 수 없다
        w(self.root, "03. Area/A/연결됨.md", "![[Pasted image 1.png]] [[없는 노트]] [[v1.2 계획]]\n")
        self.assertEqual([x["target"] for x in self.items("broken_links")], ["없는 노트", "v1.2 계획"])
        self.assertEqual([x["target"] for x in self.items("missing_attachments")], ["Pasted image 1.png"])

    def test_attachment_only_note_is_an_orphan_with_or_without_the_file(self):
        w(self.root, "03. Area/A/외톨이.md", "![[그림.png]]\n")
        before = self.items("orphans")
        (self.root / "999.Attached").mkdir()
        (self.root / "999.Attached" / "그림.png").write_bytes(b"x")
        self.v.refresh(force=True)
        self.assertIn("03. Area/A/외톨이.md", before)
        self.assertEqual(self.items("orphans"), before)

    def test_orphans_and_duplicate_titles(self):
        # 끊어진 링크만 있는 노트도 연결 없는 노트다. Inbox 는 /brain-inbox 가 본다
        self.assertEqual(self.items("orphans"),
                         ["03. Area/A/외톨이.md", "03. Area/A/제목만.md", "03. Area/B/외톨이.md"])
        self.assertEqual(self.items("duplicate_titles"),
                         [{"title": "외톨이", "paths": ["03. Area/A/외톨이.md", "03. Area/B/외톨이.md"]}])

    def test_paging_unknown_section_and_no_writes(self):
        before = snap(self.root)
        r = self.v.vault_review("orphans", limit=1, offset=1)
        self.assertEqual((r["total"], r["items"]), (3, ["03. Area/A/제목만.md"]))
        with self.assertRaises(VaultError):
            self.v.vault_review("nope")
        self.assertEqual(snap(self.root), before)

    def test_note_made_private_after_indexing_is_left_out(self):
        self.v.cfg.refresh_interval_sec = 3600
        self.v.refresh(force=True)
        w(self.root, "03. Area/B/외톨이.md", "---\nai: false\n---\n[[없는 노트]]\n")
        self.assertNotIn("03. Area/B/", str([self.v.vault_review(s) for s in
                                             ("empty", "broken_links", "orphans", "duplicate_titles")]))


if __name__ == "__main__":
    unittest.main()
