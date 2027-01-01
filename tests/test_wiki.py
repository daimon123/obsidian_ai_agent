"""LLM Wiki: 원문 1건 → 개념 노트. 가상 자료만 쓴다."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.vault import Vault, VaultError

SRC = "03. Area/컨테이너.md"
TEXT = "---\ntype: note\n---\n# 배포기\n무상태 앱을 배포한다.\n\n# 상태셋\n순서를 보장한다.\n\n```\n# 주석은 절이 아니다\n```\n"


def w(root: Path, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def snap(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, hashlib.sha1(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


def concept(name, body="설명", sections=("배포기",), summary="한 줄"):
    return {"name": name, "summary": summary, "body": body, "sections": list(sections)}


class WikiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root, self.wiki = t / "vault", t / "data" / "wiki"
        w(self.root, SRC, TEXT)
        w(self.root, "04. Resource/Personal/비밀.md", "# 비밀\n")
        self.cfg = Config(vault_path=self.root, db_path=t / "data" / "i.sqlite", refresh_interval_sec=0)
        self.v = Vault(self.cfg)

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def save(self, *concepts):
        st = self.v.wiki_status(SRC)
        return self.v.wiki_save(SRC, st["source_hash"], list(concepts))

    def test_status_new_then_unchanged_then_changed(self):
        st = self.v.wiki_status(SRC)
        self.assertEqual((st["state"], st["sections"]), ("new", ["배포기", "상태셋"]))
        self.save(concept("배포 컨트롤러"))
        st = self.v.wiki_status(SRC)
        self.assertEqual((st["state"], st["concepts"]), ("unchanged", ["배포 컨트롤러"]))
        w(self.root, SRC, TEXT + "\n추가 설명\n")
        self.assertEqual(self.v.wiki_status(SRC)["state"], "changed")

    def test_save_writes_concept_with_source_and_leaves_vault_alone(self):
        before = snap(self.root)
        r = self.save(concept("배포 컨트롤러"), concept("상태셋", sections=["상태셋"]))
        self.assertEqual(r["created"], ["배포 컨트롤러", "상태셋"])
        self.assertEqual(snap(self.root), before)
        page = (self.wiki / "concepts" / "배포 컨트롤러.md").read_text(encoding="utf-8")
        self.assertIn(f"- {SRC} › 배포기", page)
        self.assertIn("배포 컨트롤러", (self.wiki / "index.md").read_text(encoding="utf-8"))
        self.assertIn(SRC, (self.wiki / "log.md").read_text(encoding="utf-8"))
        self.assertTrue((self.wiki / "SCHEMA.md").is_file())

    def test_same_save_again_writes_nothing(self):
        self.save(concept("배포 컨트롤러"))
        before = snap(self.wiki)
        r = self.save(concept("배포 컨트롤러", body="다르게 써도 원문이 같으면 무시"))
        self.assertEqual(r["state"], "unchanged")
        self.assertEqual(snap(self.wiki), before)

    def test_missing_page_is_rebuilt(self):
        self.save(concept("배포 컨트롤러"))
        (self.wiki / "concepts" / "배포 컨트롤러.md").unlink()
        self.assertEqual(self.v.wiki_status(SRC)["state"], "changed")
        with self.assertRaises(VaultError):
            self.v.wiki_read("배포 컨트롤러")
        self.save(concept("배포 컨트롤러"))
        self.assertIn("설명", self.v.wiki_read("배포 컨트롤러")["content"])

    def test_changed_source_updates_and_removes_dropped_concepts(self):
        self.save(concept("배포 컨트롤러"), concept("옛 개념"))
        w(self.root, SRC, TEXT + "\n추가\n")
        r = self.save(concept("배포 컨트롤러", body="새 설명"), concept("새 개념"))
        self.assertEqual((r["created"], r["updated"], r["removed"]), (["새 개념"], ["배포 컨트롤러"], ["옛 개념"]))
        self.assertEqual(sorted(p.stem for p in (self.wiki / "concepts").glob("*.md")), ["배포 컨트롤러", "새 개념"])
        self.assertIn("새 설명", self.v.wiki_read("배포 컨트롤러")["content"])

    def test_stale_hash_is_rejected(self):
        h = self.v.wiki_status(SRC)["source_hash"]
        w(self.root, SRC, TEXT + "\n그 사이 수정\n")
        with self.assertRaises(VaultError):
            self.v.wiki_save(SRC, h, [concept("배포 컨트롤러")])

    def test_invalid_input_writes_nothing(self):
        bad = [[concept("../탈출")], [concept("a/b")], [concept(".숨김")], [concept("절 없음", sections=["없는 절"])],
               [concept("근거 없음", sections=[])], [concept("빈 본문", body=" ")], [concept("중복"), concept("중복")], []]
        for items in bad:
            with self.subTest(items=items):
                with self.assertRaises(VaultError):
                    self.save(*items)
        self.assertFalse((self.wiki / "concepts").exists() and list((self.wiki / "concepts").iterdir()))

    def test_private_source_is_refused(self):
        with self.assertRaises(VaultError):
            self.v.wiki_status("04. Resource/Personal/비밀.md")

    def test_concept_hidden_when_source_becomes_private_or_deleted(self):
        self.save(concept("배포 컨트롤러"))
        w(self.root, SRC, "---\nai: false\n---\n# 배포기\n")
        self.assertEqual(self.v.wiki_list()["concepts"], [])
        with self.assertRaises(VaultError):
            self.v.wiki_read("배포 컨트롤러")
        (self.root / SRC).unlink()
        self.assertEqual(self.v.wiki_lint()["unavailable_source"], ["배포 컨트롤러"])

    def test_name_owned_by_other_source_is_refused(self):
        self.save(concept("배포 컨트롤러"))
        w(self.root, "a/other.md", "# 배포기\n다른 원문\n")
        h = self.v.wiki_status("a/other.md")["source_hash"]
        with self.assertRaises(VaultError):
            self.v.wiki_save("a/other.md", h, [concept("배포 컨트롤러")])

    def test_lint_reports_changed_source(self):
        self.save(concept("배포 컨트롤러"))
        w(self.root, SRC, TEXT + "\n추가\n")
        self.assertEqual(self.v.wiki_lint()["outdated"], ["배포 컨트롤러"])

    def test_wiki_inside_vault_is_refused(self):
        self.cfg.wiki_dir = self.root / "06. LLM-Wiki"
        with self.assertRaises(VaultError):
            self.v.wiki_status(SRC)


if __name__ == "__main__":
    unittest.main()
