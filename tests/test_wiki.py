"""LLM Wiki: 원문 1건 → 개념 노트. 가상 자료만 쓴다."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.vault import Vault, VaultError
from vault_mcp.wiki import Wiki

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
    return {"name": name, "summary": summary, "body": body, "sections": list(sections), "category": "Area/배포/기본"}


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

    def test_search_finds_concepts_and_skips_outdated_or_private(self):
        self.save(concept("무상태 배포", body="앱을 여러 개 띄운다"),
                  concept("순서 보장", body="차례대로 시작한다", sections=("상태셋",)))
        r = self.v.wiki_search("배포")
        self.assertEqual([c["name"] for c in r["results"]], ["무상태 배포"])
        self.assertEqual((r["results"][0]["source"], r["results"][0]["sections"]), (SRC, ["배포기"]))
        w(self.root, SRC, TEXT + "추가 설명\n")   # 원문이 바뀌면 갱신 전 개념은 결과에서 뺀다
        r = self.v.wiki_search("배포")
        self.assertEqual((r["results"], r["outdated_excluded"]), ([], 1))
        w(self.root, SRC, "---\nai: false\n---\n" + TEXT)
        self.assertEqual(self.v.wiki_search("배포"), {"results": [], "outdated_excluded": 0})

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
        page = (self.wiki / "wiki" / "Area" / "배포" / "기본" / "배포 컨트롤러.md").read_text(encoding="utf-8")
        self.assertIn(f"- '[[{SRC[:-3]}]]'", page)
        self.assertIn("배포 컨트롤러", (self.wiki / "index.md").read_text(encoding="utf-8"))
        self.assertIn(SRC, (self.wiki / "log.md").read_text(encoding="utf-8"))
        self.assertTrue((self.wiki / "AGENTS.md").is_file())

    def test_same_save_again_writes_nothing(self):
        self.save(concept("배포 컨트롤러"))
        before = snap(self.wiki)
        r = self.save(concept("배포 컨트롤러", body="다르게 써도 원문이 같으면 무시"))
        self.assertEqual(r["state"], "unchanged")
        self.assertEqual(snap(self.wiki), before)

    def test_missing_page_is_rebuilt(self):
        self.save(concept("배포 컨트롤러"))
        (self.wiki / "wiki" / "Area" / "배포" / "기본" / "배포 컨트롤러.md").unlink()
        self.assertEqual(self.v.wiki_status(SRC)["state"], "changed")
        with self.assertRaises(VaultError):
            self.v.wiki_read("배포 컨트롤러")
        self.save(concept("배포 컨트롤러"))
        self.assertIn("설명", self.v.wiki_read("배포 컨트롤러")["content"])

    def test_changed_source_updates_and_removes_dropped_concepts(self):
        self.save(concept("배포 컨트롤러"), concept("옛 개념"))
        w(self.root, SRC, TEXT.replace("무상태 앱을", "상태 없는 앱을"))
        r = self.save(concept("배포 컨트롤러", body="새 설명"), concept("새 개념"))
        self.assertEqual((r["created"], r["updated"], r["removed"]), (["새 개념"], ["배포 컨트롤러"], ["옛 개념"]))
        self.assertEqual(sorted(p.stem for p in (self.wiki / "wiki").rglob("*.md")), ["배포 컨트롤러", "새 개념"])
        self.assertIn("새 설명", self.v.wiki_read("배포 컨트롤러")["content"])

    def two(self):
        self.save(concept("배포 컨트롤러"), concept("상태 컨트롤러", sections=["상태셋"]))

    def page(self, name):
        p = self.wiki / "wiki" / "Area" / "배포" / "기본" / f"{name}.md"
        return p.stat().st_mtime_ns, p.read_text(encoding="utf-8")

    def test_only_concepts_of_changed_sections_are_rewritten(self):
        self.two()
        kept = self.page("배포 컨트롤러")
        w(self.root, SRC, TEXT + "\n추가\n")
        st = self.v.wiki_status(SRC)
        self.assertEqual((st["changed_sections"], st["stale"], st["keep"]),
                         (["상태셋"], ["상태 컨트롤러"], ["배포 컨트롤러"]))
        r = self.save(concept("배포 컨트롤러", body="무시"), concept("상태 컨트롤러", body="새", sections=["상태셋"]))
        self.assertEqual((r["updated"], r["kept"], r["removed"]), (["상태 컨트롤러"], ["배포 컨트롤러"], []))
        self.assertEqual(self.page("배포 컨트롤러"), kept)
        self.assertEqual(self.v.wiki_status(SRC)["state"], "unchanged")

    def test_kept_concepts_need_not_be_resent(self):
        self.two()
        w(self.root, SRC, TEXT + "\n# 새 절\n내용\n")
        self.assertEqual(self.v.wiki_status(SRC)["stale"], [])
        r = self.save()
        self.assertEqual((r["updated"], r["removed"], len(r["kept"])), ([], [], 2))
        self.assertEqual(self.v.wiki_status(SRC)["state"], "unchanged")

    def test_concept_of_removed_section_is_removed_when_not_resent(self):
        self.two()
        w(self.root, SRC, TEXT.split("# 상태셋")[0])
        self.assertEqual(self.save()["removed"], ["상태 컨트롤러"])

    def test_preamble_is_a_section(self):
        w(self.root, SRC, "요약표\n\n" + TEXT.split("---\n", 2)[2])
        self.assertEqual(self.v.wiki_status(SRC)["sections"][0], "(머리말)")
        self.save(concept("요약", sections=["(머리말)"]), concept("배포 컨트롤러"))
        w(self.root, SRC, "바뀐 요약표\n\n" + TEXT.split("---\n", 2)[2])
        self.assertEqual(self.v.wiki_status(SRC)["stale"], ["요약"])

    def test_manifest_without_section_hashes_is_backfilled(self):
        self.two()
        d = Wiki(self.wiki).load()
        for n, secs in d[SRC]["used"].items():   # 옛 문서는 본문 끝 '## 출처'에 근거 절이 있다
            p = Wiki(self.wiki).page(n)
            p.write_text(p.read_text(encoding="utf-8") + "\n## 출처\n"
                         + "".join(f"- [[{SRC[:-3]}]] › {s}\n" for s in secs), encoding="utf-8")
        del d[SRC]["sections"], d[SRC]["used"]
        (self.wiki / "manifest.md").unlink()
        (self.wiki / "manifest.json").write_text(json.dumps(d), encoding="utf-8")
        self.assertEqual(self.v.wiki_status(SRC)["state"], "unchanged")
        w(self.root, SRC, TEXT + "\n추가\n")
        self.assertEqual(self.v.wiki_status(SRC)["stale"], ["상태 컨트롤러"])

    def test_moved_source_is_relinked_without_rewriting(self):
        self.two()
        (self.root / "a").mkdir()
        (self.root / SRC).rename(self.root / "a/moved.md")
        st = self.v.wiki_status("a/moved.md")
        self.assertEqual((st["state"], st["moved_from"]), ("moved", SRC))
        self.assertEqual(self.v.wiki_save("a/moved.md", st["source_hash"], [])["state"], "moved")
        page = self.v.wiki_read("배포 컨트롤러")
        self.assertEqual(page["source"], "a/moved.md")
        self.assertIn("- '[[a/moved]]'", page["content"])
        self.assertNotIn(SRC[:-3], page["content"] + (self.wiki / "index.md").read_text(encoding="utf-8"))
        self.assertEqual(self.v.wiki_status("a/moved.md")["state"], "unchanged")

    def test_copy_of_existing_source_is_not_a_move(self):
        self.two()
        w(self.root, "a/copy.md", TEXT)
        self.assertEqual(self.v.wiki_status("a/copy.md")["state"], "new")

    def test_forget_removes_only_unavailable_sources(self):
        self.two()
        w(self.root, "a/other.md", "# 다른\n내용\n")
        h = self.v.wiki_status("a/other.md")["source_hash"]
        self.v.wiki_save("a/other.md", h, [concept("남는 개념", sections=["다른"])])
        self.assertEqual(self.v.wiki_forget()["removed"], [])
        w(self.root, SRC, "---\nai: false\n---\n# 배포기\n")
        self.assertEqual(sorted(self.v.wiki_forget()["removed"]), ["배포 컨트롤러", "상태 컨트롤러"])
        self.assertEqual([p.stem for p in (self.wiki / "wiki").rglob("*.md")], ["남는 개념"])
        self.assertNotIn("배포 컨트롤러", (self.wiki / "index.md").read_text(encoding="utf-8"))

    def test_uncovered_sections_are_reported(self):
        self.assertEqual(self.save(concept("배포 컨트롤러"))["uncovered"], ["상태셋"])
        self.assertEqual(self.v.wiki_status(SRC)["uncovered"], ["상태셋"])

    def test_concept_for_uncovered_section_can_be_added_while_unchanged(self):
        self.save(concept("배포 컨트롤러"))
        kept = self.page("배포 컨트롤러")
        r = self.save(concept("배포 컨트롤러", body="무시"), concept("상태 컨트롤러", sections=["상태셋"]),
                      concept("중복 개념"))
        self.assertEqual((r["created"], r["updated"], r["removed"], r["uncovered"]), (["상태 컨트롤러"], [], [], []))
        self.assertEqual(self.page("배포 컨트롤러"), kept)
        self.assertEqual(self.v.wiki_status(SRC)["state"], "unchanged")

    def test_parent_and_child_sections_cover_each_other_sensibly(self):
        w(self.root, SRC, "# 노출\n## 포트\n설명\n# 묶음\n## 하위\n설명\n# 빈 절\n")
        r = self.save(concept("노출", sections=["노출"]), concept("하위", sections=["하위"]))
        self.assertEqual(r["uncovered"], [])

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
        self.assertFalse((self.wiki / "wiki").exists() and list((self.wiki / "wiki").iterdir()))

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

    def test_name_owned_by_other_source_needs_merge(self):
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
