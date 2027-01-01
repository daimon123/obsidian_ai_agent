"""/brain-inbox: Inbox 노트의 PARA 위치 후보. 가상 자료만 쓴다."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.vault import Vault, VaultError

KUBE = "03. Area/Kubernetes"
MONEY = "03. Area/투자"
NEW = "01. Inbox/새 메모.md"


def w(root: Path, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def snap(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, hashlib.sha1(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


class InboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        w(self.root, f"{KUBE}/디플로이먼트.md", "쿠버네티스 디플로이먼트는 파드 복제본을 관리한다.\n")
        w(self.root, f"{KUBE}/파드.md", "쿠버네티스 파드는 컨테이너 묶음이다.\n")
        w(self.root, f"{KUBE}/00. Kubernetes MOC.md", "---\ntype: moc\n---\n쿠버네티스 파드 컨테이너 디플로이먼트\n")
        w(self.root, f"{MONEY}/적립.md", "배당 주식 적립 투자 계획 [[새 메모]]\n")
        w(self.root, NEW, "쿠버네티스 파드 컨테이너가 재시작한다.\n")
        w(self.root, "01. Inbox/빈 노트.md", "")
        w(self.root, "01. Inbox/비공개.md", "---\nai: false\n---\n쿠버네티스 비밀 내용\n")
        w(self.root, "00. Daily/2026/2026-12-01 화.md", "쿠버네티스 파드 컨테이너\n")
        w(self.root, "04. Resource/Personal/일기.md", "쿠버네티스 파드 컨테이너\n")
        self.v = Vault(Config(vault_path=self.root, db_path=t / "data" / "i.sqlite", refresh_interval_sec=0))

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def note(self, r, path):
        return next(n for n in r["notes"] if n["path"] == path)

    def test_lists_inbox_notes_and_destination_folders(self):
        r = self.v.inbox_suggest()
        self.assertEqual([n["path"] for n in r["notes"]], ["01. Inbox/빈 노트.md", NEW])
        self.assertEqual(r["total"], 2)
        self.assertEqual(r["folders"], [{"folder": KUBE, "notes": 2}, {"folder": MONEY, "notes": 1}])

    def test_candidates_come_from_similar_notes_without_moc_daily_or_private(self):
        n = self.note(self.v.inbox_suggest(), NEW)
        first = next(c for c in n["candidates"] if c["folder"] == KUBE)
        self.assertEqual(sorted(first["similar"]), [f"{KUBE}/디플로이먼트.md", f"{KUBE}/파드.md"])
        self.assertNotIn("Personal", str(n))
        self.assertNotIn("Daily", str(n))
        self.assertEqual(n["linked"], [f"{MONEY}/적립.md"])
        self.assertIn("재시작", n["excerpt"])

    def test_empty_note_has_no_candidates(self):
        n = self.note(self.v.inbox_suggest(), "01. Inbox/빈 노트.md")
        self.assertEqual((n["empty"], n["candidates"]), (True, []))

    def test_paging_and_writes_nothing(self):
        before = snap(self.root)
        r = self.v.inbox_suggest(limit=1)
        self.assertEqual(([n["path"] for n in r["notes"]], r["total"]), (["01. Inbox/빈 노트.md"], 2))
        self.assertEqual(snap(self.root), before)

    def test_note_made_private_after_indexing_is_left_out(self):
        self.v.cfg.refresh_interval_sec = 3600
        self.v.refresh(force=True)
        w(self.root, NEW, "---\nai: false\n---\n쿠버네티스\n")
        self.assertNotIn(NEW, [n["path"] for n in self.v.inbox_suggest()["notes"]])

    def test_missing_inbox_folder_is_an_error(self):
        self.v.cfg.inbox_folder = "없는 폴더"
        with self.assertRaises(VaultError):
            self.v.inbox_suggest()

    def test_evaluation_counts_only_hits(self):
        from eval.brain_inbox.run import evaluate
        r = evaluate(self.v, sample=50, seed=1)
        self.assertEqual((r["sample"], r["top1"], r["top3"]), (3, 2, 2))   # 폴더에 혼자인 노트는 맞힐 수 없어도 표본에 남긴다
        self.assertEqual(set(r), {"pool", "sample", "top1", "top3", "top5", "no_candidate"})


if __name__ == "__main__":
    unittest.main()
