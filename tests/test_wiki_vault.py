"""Vault 안 Wiki: 원문 여러 개 합침, 내 관점, 답변 저장, 접근 차단. 가상 자료만 쓴다."""
import tempfile
import unittest
from pathlib import Path

from tests.test_wiki import SRC, TEXT, concept, snap, w
from vault_mcp.config import Config
from vault_mcp.redact import redact
from vault_mcp.vault import Vault, VaultError

OTHER = "06. RAW/기사.md"
OTHER_TEXT = "# 배포기\n배포기는 점진 교체를 한다.\n"
WIKI = "07. LLM-Wiki"


class VaultWikiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root, self.wiki = t / "vault", t / "vault" / WIKI
        w(self.root, SRC, TEXT)
        w(self.root, OTHER, OTHER_TEXT)
        w(self.root, "03. Area/이미 있는 노트.md", "# x\n")
        self.cfg = Config(vault_path=self.root, db_path=t / "data" / "i.sqlite", refresh_interval_sec=0,
                          wiki_folder=WIKI, wiki_write=True)
        self.v = Vault(self.cfg)

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def save(self, src, *concepts):
        st = self.v.wiki_status(src)
        return self.v.wiki_save(src, st["source_hash"], list(concepts))

    def merge(self, body="합친 설명", **kw):
        self.save(SRC, concept("배포 전략"))
        page = self.v.wiki_read("배포 전략")
        return self.save(OTHER, {**concept("배포 전략", body=body), "merge_hash": page["merge_hash"], **kw})

    def test_writes_only_inside_wiki_folder(self):
        before = snap(self.root)
        self.save(SRC, concept("배포 전략"))
        after = snap(self.root)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith(WIKI + "/")}, before)
        for f in ("manifest.md", "index.md", "log.md", "AGENTS.md", "wiki/Area/배포/기본/배포 전략.md"):
            self.assertTrue((self.wiki / f).is_file(), f)
        page = (self.wiki / "wiki/Area/배포/기본/배포 전략.md").read_text(encoding="utf-8")
        self.assertTrue(page.startswith("---\n"))
        self.assertIn("type: wiki", page)
        self.assertIn("- '[[03. Area/컨테이너]]'", page)
        self.assertIn("rules", self.v.wiki_status(SRC))

    def test_review_rewrites_unchanged_concept_after_reading_it(self):
        self.save(SRC, concept("배포 전략"))
        self.assertEqual(self.save(SRC, concept("배포 전략", body="고친 설명"))["updated"], [])
        page = self.v.wiki_read("배포 전략")
        with self.assertRaises(VaultError):
            self.save(SRC, {**concept("배포 전략", body="고친 설명"), "merge_hash": "x"})
        r = self.save(SRC, {**concept("배포 전략", body="고친 설명"), "merge_hash": page["merge_hash"]})
        self.assertEqual(r["updated"], ["배포 전략"])
        self.assertIn("고친 설명", self.v.wiki_read("배포 전략")["content"])

    def test_page_format_sources_property_footnote_and_ai_view(self):
        dot = chr(0xb7)
        self.save(SRC, {**concept("배포 전략", body=f"## 표\n| a | b |\n| - | - |\n| 중단{dot}복구 | 1[^1] |\n\n[^1]: 각주"),
                        "ai_view": "### 원문 핵심\n- 하나\n### 원문 밖에서 볼 점\n- 둘"})
        page = (self.wiki / "wiki/Area/배포/기본/배포 전략.md").read_text(encoding="utf-8")
        self.assertIn("[[03. Area/컨테이너]]", page.split("\n---\n")[0])
        self.assertNotIn("## 출처", page)
        self.assertIn("중단, 복구", page)
        self.assertIn("\n[^1]: 각주", page)
        self.assertIn("### 원문 밖에서 볼 점\n- 둘", page)
        self.assertIn("## AI 관점", self.v.wiki_search("배포")["results"][0]["content"])

    def test_write_is_refused_without_wiki_write(self):
        self.cfg.wiki_write = False
        with self.assertRaises(VaultError):
            self.save(SRC, concept("배포 전략"))
        self.assertFalse(self.wiki.exists())

    def test_folder_with_user_notes_is_not_taken_over(self):
        self.cfg.wiki_folder = "03. Area"
        v = Vault(self.cfg)
        try:
            with self.assertRaises(VaultError):
                st = v.wiki_status(OTHER)
                v.wiki_save(OTHER, st["source_hash"], [concept("새 개념")])
        finally:
            v.close()
        self.assertFalse((self.root / "03. Area/index.md").exists())

    def test_wiki_pages_are_not_notes(self):
        self.save(SRC, concept("배포 전략", body="고유낱말zzz"))
        self.assertEqual(self.v.search("고유낱말zzz"), [])
        self.assertFalse([n for n in self.v.list_notes()["notes"] if n["path"].startswith(WIKI)])
        with self.assertRaises(VaultError):
            self.v.read_note(f"{WIKI}/wiki/Area/배포/기본/배포 전략.md")

    def test_second_source_merges_into_concept(self):
        r = self.merge()
        self.assertEqual(r["updated"], ["배포 전략"])
        c = self.v.wiki_list()["concepts"]
        self.assertEqual((len(c), c[0]["sources"], c[0]["outdated"]), (1, [SRC, OTHER], False))
        page = self.v.wiki_read("배포 전략")["content"]
        for line in ("합친 설명", "[[03. Area/컨테이너]]", "[[06. RAW/기사]]"):
            self.assertIn(line, page)
        self.assertEqual(self.v.wiki_status(SRC)["state"], "unchanged")

    def test_merge_requires_reading_the_page_first(self):
        self.save(SRC, concept("배포 전략"))
        for extra in ({}, {"merge_hash": "0" * 64}):
            with self.assertRaises(VaultError):
                self.save(OTHER, {**concept("배포 전략"), **extra})

    def test_shared_concept_must_be_resent_when_source_changes(self):
        self.merge()
        w(self.root, OTHER, OTHER_TEXT.replace("점진", "단계"))
        with self.assertRaises(VaultError):
            self.save(OTHER)
        page = self.v.wiki_read("배포 전략")
        r = self.save(OTHER, {**concept("배포 전략", body="원문 하나만", sections=()), "merge_hash": page["merge_hash"]})
        self.assertEqual(r["removed"], [])
        self.assertEqual(self.v.wiki_list()["concepts"][0]["sources"], [SRC])
        self.assertNotIn("06. RAW/기사", self.v.wiki_read("배포 전략")["content"])

    def test_private_source_hides_shared_concept_and_forget_empties_it(self):
        self.merge(perspective="내가 남긴 말")
        w(self.root, OTHER, "---\nai: false\n---\n" + OTHER_TEXT)
        self.assertEqual(self.v.wiki_list()["concepts"], [])
        self.assertEqual(self.v.wiki_search("배포")["results"], [])
        self.v.wiki_forget()
        text = (self.wiki / "wiki/Area/배포/기본/배포 전략.md").read_text(encoding="utf-8")
        self.assertNotIn("합친 설명", text)
        self.assertNotIn("기사", text)
        self.assertIn("내가 남긴 말", text)
        st = self.v.wiki_status(SRC)
        self.assertEqual((st["state"], st["stale"]), ("changed", ["배포 전략"]))
        self.save(SRC, concept("배포 전략", body="다시 씀"))
        self.assertEqual(self.v.wiki_status(SRC)["state"], "unchanged")

    def test_moving_one_source_of_shared_concept_keeps_the_other(self):
        self.merge(body="> [!warning] 충돌\n> 둘이 다르다", perspective="내 말")
        (self.root / "a").mkdir()
        (self.root / OTHER).rename(self.root / "a/옮김.md")
        st = self.v.wiki_status("a/옮김.md")
        self.v.wiki_save("a/옮김.md", st["source_hash"], [])
        page = self.v.wiki_read("배포 전략")
        self.assertEqual(sorted(page["sources"]), sorted([SRC, "a/옮김.md"]))
        for line in ("[[a/옮김]]", "[[03. Area/컨테이너]]", "[!warning] 충돌", "내 말"):
            self.assertIn(line, page["content"])
        self.assertNotIn("06. RAW", page["content"])
        self.assertFalse(page["outdated"])

    IMG_SRC = ("# 배포기\n![[화면 1.png]]\n![설명](../999.Attached/화면%202.jpg)\n"
               "![](data:image/png;base64,AAAA)\n```\n![[코드.png]]\n```\n"
               "# 상태셋\n![](https://example.com/a.png)\n![[다른 노트]]\n")

    def test_images_must_be_placed_in_the_body(self):
        w(self.root, SRC, self.IMG_SRC)
        with self.assertRaises(VaultError) as e:
            self.save(SRC, concept("배포 전략", body="- 설명\n![[화면 1.png]]"))
        self.assertIn("![[화면 2.jpg]]", str(e.exception))
        self.assertNotIn("코드.png", str(e.exception))
        self.save(SRC, concept("배포 전략", body="- 설명\n![[화면 1.png]]\n- 다음\n\t![[화면 2.jpg]]"))
        page = self.v.wiki_read("배포 전략")["content"]
        self.assertNotIn("## 그림", page)
        self.assertLess(page.index("화면 1.png"), page.index("- 다음"))

    def test_images_of_other_sources_are_kept_when_merging(self):
        w(self.root, SRC, "# 배포기\n![[화면.png]]\n")
        self.save(SRC, concept("배포 전략", body="- 설명\n![[화면.png]]"))
        page = self.v.wiki_read("배포 전략")
        with self.assertRaises(VaultError):
            self.save(OTHER, {**concept("배포 전략", body="- 합친 설명"), "merge_hash": page["merge_hash"]})
        self.save(OTHER, {**concept("배포 전략", body="- 합친 설명\n![[화면.png]]"), "merge_hash": page["merge_hash"]})

    def test_body_is_written_as_tab_outline(self):
        self.save(SRC, concept("배포 전략", body="첫 문장\n## 제목\n- 상위\n  - 하위\n    - 더 하위\n"
                                                "| a |\n| - |\n```\n  코드 그대로\n```\n> 인용"))
        page = self.v.wiki_read("배포 전략")["content"]
        self.assertIn("\n- 첫 문장\n## 제목\n- 상위\n\t- 하위\n\t\t- 더 하위\n| a |\n| - |\n```\n  코드 그대로\n```\n> 인용\n", page)

    def test_ai_view_is_kept_apart_from_user_view(self):
        self.save(SRC, {**concept("배포 전략"), "ai_view": "점진 교체를 먼저 볼 만하다"})
        page = self.v.wiki_read("배포 전략")["content"]
        self.assertIn("## AI 관점\n\n- 점진 교체를 먼저 볼 만하다", page)
        self.assertNotIn("## 내 관점", page)
        w(self.root, SRC, TEXT.replace("무상태", "상태 없는"))
        self.save(SRC, {**concept("배포 전략"), "ai_view": "새 관점", "perspective": "내 말"})
        page = self.v.wiki_read("배포 전략")["content"]
        self.assertNotIn("점진 교체를", page)
        self.assertLess(page.index("## 내 관점"), page.index("## AI 관점"))
        w(self.root, SRC, TEXT)
        self.save(SRC, concept("배포 전략"))
        self.assertIn("새 관점", self.v.wiki_read("배포 전략")["content"])

    def test_concepts_are_filed_by_three_level_category(self):
        w(self.root, "06. RAW/공식.md", TEXT)
        with self.assertRaises(VaultError):
            self.save(SRC, {**concept("서브에이전트"), "category": "AI/에이전트"})
        self.save(SRC, {**concept("서브에이전트"), "category": "AI/에이전트/서브에이전트"})
        self.assertTrue((self.wiki / "wiki/AI/에이전트/서브에이전트/서브에이전트.md").is_file())
        self.assertIn("AI/에이전트/서브에이전트", self.v.wiki_status(SRC)["categories"])
        self.assertIn("## AI/에이전트/서브에이전트", (self.wiki / "index.md").read_text(encoding="utf-8"))
        self.save("06. RAW/공식.md", concept("외부 개념"))
        moved = self.wiki / "wiki/옮긴 곳/외부 개념.md"   # 사용자가 옮긴 위치를 유지한다
        moved.parent.mkdir()
        (self.wiki / "wiki/Area/배포/기본/외부 개념.md").rename(moved)
        w(self.root, "06. RAW/공식.md", TEXT.replace("무상태", "상태 없는"))
        self.save("06. RAW/공식.md", concept("외부 개념", body="새 설명"))
        self.assertIn("새 설명", moved.read_text(encoding="utf-8"))
        self.assertEqual(len(list((self.wiki / "wiki").rglob("외부 개념.md"))), 1)

    def test_links_are_made_both_ways_and_kept(self):
        r = self.save(SRC, concept("배포 전략", body="| 항목 |\n| --- |\n| 값 |\n\n[^1]: 각주"),
                      concept("롤백", body="## 관련 개념\n\n- [[배포 전략]]"), concept("외톨이"))
        self.assertEqual((r["backlinks_added"], r["unlinked"]), (1, ["외톨이"]))
        page = self.v.wiki_read("배포 전략")["content"]
        self.assertLess(page.index("[[롤백]]"), page.index("[^1]: 각주"))
        self.assertEqual(self.v.wiki_link("외톨이", ["배포 전략"])["links_added"], 2)
        self.assertEqual(self.v.wiki_lint()["orphans"], [])
        self.assertEqual(self.v.wiki_read("배포 전략")["content"].count("## 관련 개념"), 1)
        w(self.root, SRC, TEXT.replace("무상태", "상태 없는"))   # 다시 써도 들어오는 링크는 되살린다
        self.save(SRC, concept("배포 전략", body="새 설명"), concept("롤백", body="[[배포 전략]]"), concept("외톨이"))
        self.assertIn("[[롤백]]", self.v.wiki_read("배포 전략")["content"])
        with self.assertRaises(VaultError):
            self.v.wiki_link("배포 전략", ["없는 개념"])

    def test_natural_question_finds_concept_and_returns_content(self):
        self.save(SRC, concept("에이전트 팀 판단 기준", body="에이전트끼리 대화가 필요한가"),
                  concept("유용한 MCP 서버", body="언제 쓰는 게 좋아 보이는 서버 목록"),
                  concept("배포 전략", body="점진 교체"))
        found = self.v.wiki_search("에이전트 팀은 언제 쓰는 게 좋아?")["results"]
        self.assertEqual(found[0]["name"], "에이전트 팀 판단 기준")
        self.assertIn("대화가 필요한가", found[0]["content"])
        self.assertNotIn("creation date", found[0]["content"])

    def test_note_without_headings_can_be_ingested(self):
        w(self.root, SRC, "제목 없이 적은 메모\n![[그림.png]]\n")
        st = self.v.wiki_status(SRC)
        self.assertEqual(st["sections"], ["(머리말)"])
        r = self.save(SRC, {**concept("메모 정리", body="- 메모\n![[그림.png]]"), "sections": ["(머리말)"]})
        self.assertEqual((r["created"], r["uncovered"]), (["메모 정리"], []))

    def test_perspective_survives_rewrite(self):
        self.save(SRC, {**concept("배포 전략"), "perspective": "면접 대비용"})
        w(self.root, SRC, TEXT.replace("무상태", "상태 없는"))
        self.save(SRC, concept("배포 전략", body="새 설명"))
        page = self.v.wiki_read("배포 전략")["content"]
        self.assertIn("면접 대비용", page)
        self.assertIn("새 설명", page)

    def test_name_of_existing_note_and_reserved_names_are_refused(self):
        for name in ("이미 있는 노트", "컨테이너", "index", "AGENTS"):
            with self.subTest(name=name), self.assertRaises(VaultError):
                self.save(SRC, concept(name))

    def test_checkbox_and_reserved_headings_are_refused(self):
        for body in ("- [ ] 할 일", "## 출처\n- x", "## 내 관점\n가짜"):
            with self.subTest(body=body), self.assertRaises(VaultError):
                self.save(SRC, concept("배포 전략", body=body))

    def test_answer_is_saved_with_sources_and_removed_when_source_goes(self):
        before = self.v.wiki_search("비교")
        r = self.v.wiki_answer("배포 비교", "두 방식의 비교 답", [SRC, OTHER])
        self.assertEqual(r["path"], f"{WIKI}/answers/배포 비교.md")
        self.assertEqual(self.v.wiki_search("비교"), before)
        with self.assertRaises(VaultError):
            self.v.wiki_answer("배포 비교", "덮어쓰기", [SRC])
        with self.assertRaises(VaultError):
            self.v.wiki_answer("근거 없음", "답", [])
        (self.root / OTHER).unlink()
        self.assertEqual(self.v.wiki_lint()["answers_unavailable"], ["배포 비교"])
        self.v.wiki_forget()
        self.assertFalse((self.wiki / "answers/배포 비교.md").exists())

    def test_lint_reports_raw_orphans_and_conflicts(self):
        self.save(SRC, concept("배포 전략", body="> [!warning] 충돌\n> 둘이 다르다"), concept("순서", sections=["상태셋"]))
        r = self.v.wiki_lint()
        self.assertEqual(r["unprocessed_raw"], [OTHER])
        self.assertEqual(r["conflicts"], ["배포 전략"])
        self.assertEqual(sorted(r["orphans"]), ["배포 전략", "순서"])

    def test_hashes_survive_redaction(self):
        self.save(SRC, concept("배포 전략"))
        for value in (self.v.wiki_status(SRC), self.v.wiki_read("배포 전략")):
            key = "source_hash" if "source_hash" in value else "merge_hash"
            self.assertEqual(redact(value)[key], value[key])


if __name__ == "__main__":
    unittest.main()
