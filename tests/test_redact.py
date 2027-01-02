"""비밀값 가리기: 모델로 나가는 결과에서 값을 지운다. 아래 값은 모두 만든 예시다."""
import tempfile
import unittest
from pathlib import Path

from vault_mcp.config import Config
from vault_mcp.redact import MARK, redact, redact_text
from vault_mcp.vault import Vault, VaultError

FAKE = "Zx9!qLm2#Ab"


class RedactTextTest(unittest.TestCase):
    def test_values_are_removed(self):
        for s in [
            f"password: {FAKE}", f"PW = {FAKE}", f"- **비밀번호** : `{FAKE}`", f"ID/PW: admin / {FAKE}",
            f"MYSQL_ROOT_PASSWORD={FAKE}", f'"client_secret": "{FAKE}"', f"Secret Key : {FAKE}",
            f"Private ID : `{FAKE}`", f"git access token : {FAKE}", f"API_KEY={FAKE}", f"mysql --password {FAKE} -h db",
            f"https://user:{FAKE.replace('#', '')}@example.com/repo.git",
            "ghp_" + "a1B2" * 9, "glpat-" + "a1B2" * 5, "AKIA" + "ABCD1234" * 2,
            "-----BEGIN RSA PRIVATE KEY-----\nMIIabc123\n-----END RSA PRIVATE KEY-----",
            f"| 계정 | PW |\n| --- | --- |\n| admin | {FAKE} |",
            f"비밀번호\n```\n{FAKE}\n```", f"- admin / {FAKE}", f"`root/{FAKE}`", "- 계정 / `#abcdefg12!`",
        ]:
            out = redact_text(s)
            self.assertIn(MARK, out, s)
            for leak in (FAKE, FAKE.replace("#", ""), "abcdefg12", "a1B2a1B2", "ABCD1234", "MIIabc123"):
                self.assertNotIn(leak, out, s)
            self.assertEqual(redact_text(out), out, s)

    def test_ordinary_text_is_kept(self):
        for s in [
            "토큰: 텍스트를 나누는 단위", "password: 매 분기 변경한다", "secretName: my-tls-secret",
            "token: ${API_TOKEN}", "PASSWORD=<your password>", "max_tokens: 4096", "## 비밀번호 정책",
            "커밋 3a51732 을 푸시", "| 항목 | 값 |\n| --- | --- |\n| 포트 | 8080 |",
            "pwd 명령은 현재 위치를 보여준다", "[[비밀번호 정책]] 참고", "ssh deploy@web01 접속",
            "kubectl run web --image=nginx:1.25 --port=80", "echo $HOME1 #issue12", "v1.2.3-rc1 배포",
            "| 토큰 | 설명 |\n| --- | --- |\n| refresh_token | 갱신용 |",
            "![그림](data:image/png;base64,iVBORw0KGgo/AbC1+dEf2GhI3jKl4MnO5pQr6StU7vWx8/Yz90)",
        ]:
            self.assertEqual(redact_text(s), s)

    def test_nested_results_and_secret_keys(self):
        r = redact({"path": "a/b.md", "frontmatter": {"password": FAKE, "port": 8080},
                    "items": [f"pw: {FAKE}", 3, None]})
        self.assertEqual(r, {"path": "a/b.md", "frontmatter": {"password": MARK, "port": 8080},
                             "items": [f"pw: {MARK}", 3, None]})


class RedactVaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "vault"
        (self.root / "03. Area").mkdir(parents=True)
        self.note = self.root / "03. Area/서버 작업.md"
        self.text = "배포 서버 작업 메모. " + "가" * 30 + f" password: {FAKE}\n"
        self.note.write_text(self.text, encoding="utf-8")
        self.v = Vault(Config(vault_path=self.root, db_path=t / "data" / "i.sqlite",
                              change_store=t / "data" / "changes", writer=True, refresh_interval_sec=0))

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def test_search_snippet_is_redacted_even_when_cut(self):
        for q in ("배포", "password"):
            out = str(self.v.search(q))
            self.assertNotIn(FAKE[:4], out)

    def test_plan_cannot_write_the_mark_back(self):
        rel = "03. Area/서버 작업.md"
        with self.assertRaises(VaultError):
            self.v.plan_change([{"op": "modify", "path": rel, "content": redact_text(self.text)}])
        plan = self.v.plan_change([{"op": "modify", "path": rel, "content": self.text + "추가\n"}])
        self.assertNotIn(FAKE, str(redact(plan)))
        self.assertEqual(self.note.read_text(encoding="utf-8"), self.text)


class BareApiKeyTest(unittest.TestCase):
    def test_apikey_token_without_label(self):
        fake = "apikey_" + "0a1b2c3d" * 4 + "_" + "9f8e7d6c" * 8
        self.assertNotIn(fake, redact_text(f"x {fake} y"))
        self.assertEqual(redact_text("apikey_example"), "apikey_example")

if __name__ == "__main__":
    unittest.main()
