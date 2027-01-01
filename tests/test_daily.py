import datetime as dt
import hashlib
import tempfile
import unittest
from pathlib import Path

from vault_mcp import daily as D
from vault_mcp.change_store import ChangeError
from vault_mcp.config import Config
from vault_mcp.vault import Vault

TEMPLATE = """---
creation date: 2024-01-05
tags: 
reference:
type: daily
---

## 할일

```tasks
tags include job
not done
```

### 정기적으로 확인 필요 항목
- [/] 주간회의 준비
- [ ] 월간 점검 보고

## 완료

```tasks
done in today - 14 days
```
"""


def w(root: Path, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def snap(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha1(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


class DailyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        w(self.root, "998.Template/Daily 템플릿.md", TEMPLATE)
        recurring = "- [/] 주간회의 준비\n- [ ] 월간 점검 보고\n"
        # 11-02: 신규 할 일 2개 + 정기 항목 / 11-03: 하나 완료 / 11-04: 나머지 계속
        w(self.root, "00. Daily/2026/2026-11-02 월.md", recurring + "- [ ] 보고서 작성 #job\n- [ ] 운동 계획 세우기 #private\n- [ ] 예전에 끝낸 일\n")
        w(self.root, "00. Daily/2026/2026-11-03 화.md", recurring + "- [ ] 보고서 작성 #job\n- [x] 운동 계획 세우기 #private\n- [x] 예전에 끝낸 일\n")
        w(self.root, "00. Daily/2026/2026-11-04 수.md", recurring + "- [ ] 보고서 작성 #job\n- [ ] 오늘 새로 생긴 일\n")
        w(self.root, "00. Daily/2025/2025-01-01 수.md", "- [ ] 너무 오래된 일\n")   # 30일 밖
        w(self.root, "04. Resource/Personal/비밀.md", "- [ ] 비밀 작업\n")
        self.cfg = Config(vault_path=self.root, db_path=t / "i.sqlite", change_store=t / "store",
                          writer=True, refresh_interval_sec=0,
                          daily_task_tag="")   # 태그 필터는 아래 전용 테스트에서
        self.v = Vault(self.cfg)
        self.v.refresh(force=True)
        self.today = "2026-11-05"

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def note(self, rel="00. Daily/2026/2026-11-05 목.md") -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    # --- 순수 함수 ----------------------------------------------------------
    def test_path_and_template(self):
        self.assertEqual(D.daily_rel(dt.date(2026, 11, 5)), "00. Daily/2026/2026-11-05 목.md")
        r = D.render_template(TEMPLATE, dt.date(2026, 11, 5))
        self.assertIn("creation date: 2026-11-05", r)
        self.assertNotIn("2024-01-05", r)

    def test_heading_in_code_fence_is_ignored(self):
        text = "## 할일\n```\n## 요약\n```\n"
        out = D.set_summary_sub(text, D.CARRYOVER, ["- x"])
        self.assertEqual(out.count("## 요약"), 2)   # 코드 블록 안 + 새로 만든 것
        self.assertTrue(out.startswith(text.rstrip("\n")))

    def test_only_target_sub_changes(self):
        base = "머리\n\n## 요약\n\n### 이월 작업\n\n- 옛것\n\n### 하루 요약\n\n내가 쓴 요약\n\n## 다음 섹션\n본문\n"
        out = D.set_summary_sub(base, D.CARRYOVER, ["- 새것"])
        self.assertIn("내가 쓴 요약", out)
        self.assertIn("## 다음 섹션\n본문", out)
        self.assertNotIn("옛것", out)
        self.assertEqual(D.set_summary_sub(out, D.CARRYOVER, ["- 새것"]), out)

    def test_crlf_preserved(self):
        base = "머리\r\n\r\n## 요약\r\n\r\n### 이월 작업\r\n\r\n"
        out = D.set_summary_sub(base, D.CARRYOVER, ["- a"])
        self.assertNotIn("\n", out.replace("\r\n", ""))

    # --- /daily-start -------------------------------------------------------
    def test_creates_note_with_carryover(self):
        r = self.v.daily_start(self.today)
        self.assertTrue(r["created"] and r["changed"])
        text = self.note()
        self.assertIn("creation date: 2026-11-05", text)
        self.assertIn("## 요약", text.split("## 완료")[1])        # 맨 아래
        body = text.split("### 이월 작업")[1]
        self.assertIn("- 보고서 작성 #job — [[2026-11-02 월]] (3회 이월)", body)
        self.assertIn("오늘 새로 생긴 일 — [[2026-11-04 수]]", body)
        self.assertNotIn("주간회의 준비", body)      # 템플릿 정기 항목은 오늘 노트에 이미 있음
        self.assertNotIn("월간 점검 보고", body)
        self.assertNotIn("운동 계획", body)          # 완료됨
        self.assertNotIn("예전에 끝낸 일", body)
        self.assertNotIn("너무 오래된 일", body)     # 30일 밖
        self.assertNotIn("비밀", body)               # denylist
        self.assertEqual(r["carryover_total"], 2)

    def test_idempotent_twice(self):
        self.v.daily_start(self.today)
        before = snap(self.root)
        n_changes = len(self.v.list_changes())
        r = self.v.daily_start(self.today)
        self.assertFalse(r["changed"])
        self.assertEqual(snap(self.root), before)
        self.assertEqual(len(self.v.list_changes()), n_changes)   # 두 번째 실행은 변경 기록도 없다

    def test_existing_note_only_summary_touched(self):
        rel = "00. Daily/2026/2026-11-05 목.md"
        original = D.render_template(TEMPLATE, dt.date(2026, 11, 5)) + "\n내가 쓴 메모\n"
        w(self.root, rel, original)
        self.v.refresh(force=True)
        r = self.v.daily_start(self.today)
        self.assertFalse(r["created"])
        self.assertTrue(r["changed"])
        new = self.note()
        self.assertTrue(new.startswith(original.rstrip("\n")))     # 위쪽은 한 글자도 안 바뀜
        self.assertIn("내가 쓴 메모", new)

    def test_user_summary_survives_rerun(self):
        self.v.daily_start(self.today)
        rel = "00. Daily/2026/2026-11-05 목.md"
        edited = self.note().replace("### 하루 요약\n", "### 하루 요약\n\n오늘 한 일 정리\n")
        w(self.root, rel, edited)
        w(self.root, "00. Daily/2026/2026-11-04 수.md",
          "- [x] 보고서 작성 #job\n- [ ] 오늘 새로 생긴 일\n")     # 보고서 작업 해결됨
        self.v.refresh(force=True)
        self.v.daily_start(self.today)
        text = self.note()
        self.assertIn("오늘 한 일 정리", text)
        self.assertNotIn("보고서 작성", text.split("### 이월 작업")[1].split("### 하루 요약")[0])

    def test_dry_run_writes_nothing_even_when_writer_off(self):
        self.cfg.writer = False
        before = snap(self.root)
        r = self.v.daily_start(self.today, dry_run=True)
        self.assertEqual(snap(self.root), before)
        self.assertEqual(len(r["preview"]), 2)
        with self.assertRaises(ChangeError):
            self.v.daily_start(self.today)               # writer off 면 실제 쓰기는 거부
        self.assertEqual(snap(self.root), before)

    def test_recorded_as_auto_and_revertible(self):
        before = snap(self.root)
        r = self.v.daily_start(self.today)
        ch = self.v.list_changes()[0]
        self.assertEqual((ch["command"], ch["approval"]), ("daily-start", "auto"))
        self.v.revert_change(r["plan_id"])
        self.assertEqual(snap(self.root), before)

    def test_cap_and_hidden_count(self):
        many = "".join(f"- [ ] 할 일 {i:02d}\n" for i in range(5))
        w(self.root, "00. Daily/2026/2026-11-04 수.md", many)
        self.v.refresh(force=True)
        r = self.v.daily_start(self.today, max_items=3, dry_run=True)
        self.assertEqual((r["shown"], r["hidden"]), (3, r["carryover_total"] - 3))
        self.assertIn("외 ", r["preview"][-1])

    def test_ai_false_today_note_is_refused(self):
        w(self.root, "00. Daily/2026/2026-11-05 목.md", "---\nai: false\n---\n본문\n")
        self.v.refresh(force=True)
        with self.assertRaises(Exception):
            self.v.daily_start(self.today)

    # --- 강조 서식·인라인 코드 ----------------------------------------------
    def _only(self, *days):
        """11-02~04 의 노트를 days 의 (파일명, 본문)으로 바꾼다."""
        for p in (self.root / "00. Daily/2026").glob("*.md"):
            p.unlink()
        for name, text in days:
            w(self.root, f"00. Daily/2026/{name}.md", text)
        self.v.refresh(force=True)

    def test_emphasis_merges_into_one_plain_line(self):
        self._only(("2026-11-02 월", "- [ ] ==주간== **보고서** 작성 #job\n"),
                   ("2026-11-03 화", "- [ ] 주간 보고서 작성 #job\n"))
        r = self.v.daily_start(self.today, dry_run=True)
        self.assertEqual(r["preview"], ["- 주간 보고서 작성 #job — [[2026-11-02 월]] (2회 이월)"])

    def test_markup_removed_from_latest_text(self):
        self._only(("2026-11-02 월", "- [ ] ==**긴급** 점검==을 하기 [[서버 목록]]\n"))
        r = self.v.daily_start(self.today, dry_run=True)
        self.assertEqual(r["preview"], ["- 긴급 점검을 하기 [[서버 목록]] — [[2026-11-02 월]]"])

    def test_emphasis_done_or_already_in_today_note(self):
        self._only(("2026-11-02 월", "- [ ] ==주간== 보고\n"),
                   ("2026-11-03 화", "- [x] 주간 보고\n"))
        self.assertEqual(self.v.daily_start(self.today, dry_run=True)["preview"], [])
        self._only(("2026-11-02 월", "- [ ] ==주간== 보고\n"),
                   ("2026-11-05 목", "- [ ] 주간 보고\n"))
        self.assertEqual(self.v.daily_start(self.today, dry_run=True)["preview"], [])

    def test_code_and_comparisons_are_preserved(self):
        self._only(("2026-11-02 월", "- [ ] `a == b` 와 `**kwargs` 확인\n- [ ] x==1 그리고 y==2 검토\n"
                                    "- [ ] 2**10 과 3**2 계산\n- [ ] `kubectl get pods`\n"))
        lines = self.v.daily_start(self.today, dry_run=True)["preview"]
        body = [x.split(" — ")[0] for x in lines]
        self.assertEqual(body, ["- `a == b` 와 `**kwargs` 확인", "- x==1 그리고 y==2 검토",
                                "- 2**10 과 3**2 계산", "- `kubectl get pods`"])

    def test_different_inline_code_is_not_merged(self):
        self._only(("2026-11-02 월", "- [ ] `nginx` 재시작\n- [ ] `redis` 재시작\n"))
        self.assertEqual(self.v.daily_start(self.today, dry_run=True)["carryover_total"], 2)

    def test_newest_first_and_cap_keeps_recent(self):
        early = "- [ ] 오래된 일\n"
        late = "".join(f"- [ ] 최근 일 {i:02d}\n" for i in range(1, 12))
        self._only(("2026-11-02 월", early), ("2026-11-04 수", early + late))
        r = self.v.daily_start(self.today, max_items=11, dry_run=True)
        body = [x.split(" — ")[0] for x in r["preview"][:-1]]
        self.assertEqual(body, [f"- 최근 일 {i:02d}" for i in range(1, 12)])   # 같은 날은 적은 순서
        self.assertEqual(r["hidden"], 1)                                        # 밀리는 것은 오래된 일

    # --- #task 필터 ----------------------------------------------------------
    def test_only_task_tag_is_carried(self):
        self.cfg.daily_task_tag = "task"
        self._only(("2026-11-02 월", "- [ ] 대상 작업 #task #job\n- [ ] 태그 없는 일\n- [ ] 다른 태그 #job\n"
                                    "- [ ] 비슷한 태그 #tasks\n- [ ] 코드 안 `#task` 설명\n"))
        r = self.v.daily_start(self.today, dry_run=True)
        self.assertEqual(r["preview"], ["- 대상 작업 #task #job — [[2026-11-02 월]]"])
        self.assertEqual((r["carryover_total"], r["excluded_untagged"], r["excluded_already_in_note"]), (1, 4, 0))

    def test_task_tag_latest_record_decides(self):
        self.cfg.daily_task_tag = "task"
        self._only(("2026-11-02 월", "- [ ] 끝낸 일 #task\n- [ ] 나중에 태그 붙인 일\n"),
                   ("2026-11-03 화", "- [x] 끝낸 일\n- [ ] 나중에 태그 붙인 일 #task\n"))
        r = self.v.daily_start(self.today, dry_run=True)
        self.assertEqual(r["preview"], ["- 나중에 태그 붙인 일 #task — [[2026-11-02 월]] (2회 이월)"])

    def test_task_tag_is_default(self):
        self.assertEqual(Config(vault_path=self.root).daily_task_tag, "task")

    def test_old_index_is_rebuilt_once(self):
        self._only(("2026-11-02 월", "- [ ] ==주간== 보고\n"))
        self.v.idx.db.execute("UPDATE tasks SET norm='==주간== 보고'")   # 이전 파서가 남긴 값
        self.v.idx.db.execute("DELETE FROM meta WHERE k='parser_version'")
        self.v.idx.db.commit()
        self.assertGreater(self.v.idx.sync()["updated"], 0)
        self.assertEqual([r[0] for r in self.v.idx.db.execute("SELECT norm FROM tasks WHERE daily_date >= '2026-01-01'")],
                         ["주간 보고"])
        self.assertEqual(self.v.idx.sync()["updated"], 0)


if __name__ == "__main__":
    unittest.main()
