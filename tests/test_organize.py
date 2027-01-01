"""/para-organize: 최근 고친 노트의 겹침·연결·위치 후보. 가상 자료만 쓴다."""
import hashlib
import os
import tempfile
import time
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.vault import Vault

K = "03. Area/Kubernetes"
TEXT = "쿠버네티스 파드는 컨테이너 묶음이며 같은 네트워크와 볼륨을 공유한다.\n"


def w(root: Path, rel: str, text: str, age_days: float = 0):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    t = time.time() - age_days * 86400
    os.utime(p, (t, t))


def snap(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, hashlib.sha1(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


class OrganizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        w(self.root, f"{K}/파드 새 정리.md", TEXT, 1)
        w(self.root, f"{K}/파드.md", TEXT + "[[서비스]]\n", 40)
        w(self.root, f"{K}/서비스.md", "쿠버네티스 서비스는 파드에 고정 주소를 준다.\n", 40)
        w(self.root, f"{K}/00. Kubernetes MOC.md", "---\ntype: moc\n---\n[[파드]] [[서비스]]\n", 1)
        w(self.root, "01. Inbox/메모.md", TEXT, 1)
        w(self.root, f"{K}/빈.md", "", 1)
        w(self.root, f"{K}/비공개.md", "---\nai: false\n---\n" + TEXT, 1)
        w(self.root, "04. Resource/Personal/일기.md", TEXT, 1)
        w(self.root, "00. Daily/2026/2026-12-01 화.md", TEXT, 2)
        w(self.root, "00. Daily/2026/2026-01-01 목.md", TEXT, 100)
        self.v = Vault(Config(vault_path=self.root, db_path=t / "data" / "i.sqlite", refresh_interval_sec=0))

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def test_only_recently_changed_organized_notes_are_targets(self):
        r = self.v.para_review(days=14)
        self.assertEqual([n["path"] for n in r["notes"]], [f"{K}/파드 새 정리.md"])
        self.assertEqual((r["total"], r["daily"]), (1, ["00. Daily/2026/2026-12-01 화.md"]))
        self.assertEqual(self.v.para_review(days=60)["total"], 3)

    def test_overlap_links_and_moc(self):
        n = self.v.para_review(days=14)["notes"][0]
        first = n["similar"][0]
        self.assertEqual((first["path"], first["overlap"], first["linked"]), (f"{K}/파드.md", "high", False))
        self.assertFalse(n["in_moc"])
        self.assertNotIn("Personal", str(n))
        self.assertNotIn("Daily", str(n))
        old = self.v.para_review(days=60)["notes"]
        pod = next(x for x in old if x["path"] == f"{K}/파드.md")
        self.assertTrue(pod["in_moc"])
        self.assertTrue(next(s for s in pod["similar"] if s["path"] == f"{K}/서비스.md")["linked"])

    def test_paging_and_writes_nothing(self):
        before = snap(self.root)
        r = self.v.para_review(days=60, limit=1, offset=1)
        self.assertEqual((len(r["notes"]), r["total"]), (1, 3))
        self.assertEqual(snap(self.root), before)

    def test_note_made_private_after_indexing_is_left_out(self):
        self.v.cfg.refresh_interval_sec = 3600
        self.v.refresh(force=True)
        w(self.root, f"{K}/파드.md", "---\nai: false\n---\n" + TEXT, 40)
        self.assertNotIn(f"{K}/파드.md", str(self.v.para_review(days=60)))


if __name__ == "__main__":
    unittest.main()
