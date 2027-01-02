"""읽기 전용 Vault API. MCP 서버와 CLI 가 공통으로 사용한다."""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

import datetime as dt

from . import changed as C
from . import daily as D
from . import inbox as I
from . import organize as O
from . import review as R
from . import search as S
from .change_store import ChangeError, ChangeStore
from .config import Config, load_config
from .index import Index
from .parser import INLINE_CODE_RE, TAG_RE, parse_note, split_frontmatter, strip_emphasis
from .policy import Policy, norm_rel
from .redact import MARK, redact_text
from .wiki import links, PREAMBLE, Wiki, WikiError, ai_section, rank, split_page


_EMBED = re.compile(r"!\[\[([^\]|#]+\.(?:png|jpe?g|gif|webp|svg|bmp))(?:\|[^\]]*)?\]\]|!\[[^\]]*\]\(<?([^)>]+?)>?\)", re.I)


def _images(lines: list[str]) -> list[str]:
    """원문의 그림을 Wiki 폴더에서도 보이는 삽입 문법으로. 붙여 넣은 data: 그림과 코드 블록은 제외."""
    text = re.sub(r"^[ \t]*(```|~~~).*?^[ \t]*\1", "", "\n".join(lines), flags=re.S | re.M)
    out: dict[str, None] = {}
    for wiki_name, target in _EMBED.findall(text):
        if wiki_name:
            out[f"![[{wiki_name.strip()}]]"] = None
        elif target.lower().startswith(("http://", "https://")):
            out[f"![]({target})"] = None
        elif not target.lower().startswith("data:"):
            name = unquote(target).replace("\\", "/").split("/")[-1].strip()
            if name.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp")):
                out[f"![[{name}]]"] = None
    return list(out)


class VaultError(Exception):
    pass


class Vault:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.policy = Policy(cfg)
        self.idx = Index(cfg, self.policy)
        self._last_sync = 0.0
        try:
            self.changes = ChangeStore(cfg, self.policy, self.idx)
        except Exception:
            self.idx.close()   # 생성 실패 시 DB 연결을 남기지 않는다 (Windows 파일 잠금)
            raise

    @classmethod
    def from_config(cls, path=None) -> "Vault":
        return cls(load_config(path))

    def close(self) -> None:
        self.idx.close()

    # ---- 색인 -------------------------------------------------------------
    def refresh(self, force: bool = False) -> dict | None:
        if force or time.time() - self._last_sync >= self.cfg.refresh_interval_sec:
            r = self.idx.sync()
            self._last_sync = time.time()
            return r
        return None

    # ---- 경로 검증 --------------------------------------------------------
    def _safe(self, rel: str) -> str:
        rel = norm_rel(rel)
        if not rel or ".." in rel.split("/") or Path(rel).is_absolute() or ":" in rel.split("/")[0]:
            raise VaultError("잘못된 경로입니다")
        if not rel.lower().endswith(".md"):
            rel += ".md"
        if self.policy.is_denied(rel):
            raise VaultError("접근이 제한된 경로입니다 (denylist)")
        w = self.cfg.wiki_folder.lower()
        if w and (rel.lower() + "/").startswith(w + "/"):
            raise VaultError("Wiki 문서는 wiki_read 로 읽으세요")
        ap = (self.cfg.vault_path / rel).resolve()
        if self.cfg.vault_path.resolve() not in ap.parents:
            raise VaultError("Vault 밖의 경로입니다")
        if self.idx._is_blocked(rel) or (ap.is_file() and S.readable_body(self.idx, rel) is None):
            raise VaultError("문서 단위로 제외된 문서입니다 (ai: false)")
        return rel

    # ---- 도구 -------------------------------------------------------------
    def read_note(self, path: str, max_chars: int = 20000) -> dict:
        self.refresh()
        rel = self._safe(path)
        ap = self.cfg.vault_path / rel
        if not ap.is_file():
            raise VaultError(f"문서를 찾을 수 없습니다: {rel}")
        text = ap.read_text(encoding="utf-8-sig", errors="replace")
        if parse_note(text).ai_blocked:   # 색인 이후에 ai: false 가 추가된 경우
            raise VaultError("문서 단위로 제외된 문서입니다 (ai: false)")
        fm, body = split_frontmatter(text)
        return {"path": rel, "frontmatter": fm, "content": body[:max_chars],
                "truncated": len(body) > max_chars, "chars": len(body)}

    def get_frontmatter(self, path: str) -> dict:
        r = self.read_note(path, max_chars=0)
        return {"path": r["path"], "frontmatter": r["frontmatter"]}

    def list_notes(self, folder: str = "", type_: str | None = None, limit: int = 50, offset: int = 0) -> dict:
        self.refresh()
        sql, args = "FROM notes WHERE 1=1", []
        if folder:
            folder = norm_rel(folder)
            if self.policy.is_denied(folder):
                raise VaultError("접근이 제한된 경로입니다 (denylist)")
            sql += " AND path LIKE ? ESCAPE '\\'"
            args.append(folder.replace("%", r"\%").replace("_", r"\_") + "/%")
        if type_:
            sql += " AND type=?"
            args.append(type_)
        total = self.idx.db.execute("SELECT COUNT(*) " + sql, args).fetchone()[0]
        rows = self.idx.db.execute(
            "SELECT path,title,type,status,daily_date " + sql + " ORDER BY path LIMIT ? OFFSET ?",
            args + [min(int(limit), 500), int(offset)]).fetchall()
        return {"total": total, "notes": [dict(r) for r in rows]}

    def get_links(self, path: str) -> dict:
        self.refresh()
        rel = self._safe(path)
        db = self.idx.db
        out = [dict(target=r["target"], resolved=r["resolved"] or None, embed=bool(r["embed"]))
               for r in db.execute("SELECT target,resolved,embed FROM links WHERE src=?", (rel,))]
        for o in out:
            if o["resolved"] == "__restricted__":
                o["resolved"] = None
                o["restricted"] = True
        inc = [r["src"] for r in db.execute(
            "SELECT DISTINCT src FROM links WHERE resolved=? ORDER BY src", (rel,))]
        inc = [p for p in inc if S.readable_body(self.idx, p) is not None]
        return {"path": rel, "outgoing": out, "incoming": inc,
                "unresolved": [o["target"] for o in out if not o["resolved"] and not o.get("restricted")]}

    def search(self, query: str, limit: int = 10, folder: str = "", type_: str | None = None) -> list[dict]:
        self.refresh()
        if folder and self.policy.is_denied(folder):
            raise VaultError("접근이 제한된 경로입니다 (denylist)")
        return S.search(self.idx, query, min(int(limit), 50), norm_rel(folder), type_)

    def find_similar(self, path: str, limit: int = 10) -> list[dict]:
        self.refresh()
        return S.find_similar(self.idx, self._safe(path), min(int(limit), 30))

    def changed_notes(self, since: int = 0, limit: int = 100, offset: int = 0, until: int = 0) -> dict:
        self.refresh(force=True)
        return C.changed(self.idx, max(0, int(since)), max(1, min(int(limit), 500)), max(0, int(offset)),
                         max(0, int(until)))

    def inbox_suggest(self, limit: int = 10, offset: int = 0) -> dict:
        self.refresh()
        folder = norm_rel(self.cfg.inbox_folder)
        if self.policy.is_denied(folder) or not (self.cfg.vault_path / folder).is_dir():
            raise VaultError(f"Inbox 폴더를 찾을 수 없습니다: {folder}")
        return I.suggest(self.idx, self.cfg, max(1, min(int(limit), 30)), max(0, int(offset)))

    def vault_review(self, section: str = "", limit: int = 20, offset: int = 0) -> dict:
        self.refresh()
        if section and section not in R.SECTIONS:
            raise VaultError(f"section 은 {', '.join(R.SECTIONS)} 중 하나입니다")
        found = R.report(self.idx, self.cfg)
        if not section:
            return {"counts": {k: len(v) for k, v in found.items()}}
        start = max(0, int(offset))
        return {"section": section, "total": len(found[section]),
                "items": found[section][start:start + max(1, min(int(limit), 100))]}

    def para_review(self, days: int = 14, limit: int = 5, offset: int = 0) -> dict:
        self.refresh()
        return O.review(self.idx, self.cfg, max(1, min(int(days), 365)), max(1, min(int(limit), 20)),
                        max(0, int(offset)))

    def find_tasks(self, **kw) -> list[dict]:
        self.refresh()
        # 끝 날짜의 기본값은 서버 시계(UTC 등)가 아니라 설정 시간대의 오늘
        kw["today"] = kw.get("today") or self.today().isoformat()
        return S.find_tasks(self.idx, **kw)

    # ---- LLM Wiki: 원문은 읽기만 하고 개념 노트는 Wiki 폴더에만 쓴다 (writer 설정과 무관) ----
    def _wiki(self, write: bool = False) -> Wiki:
        vault = self.cfg.vault_path.resolve()
        if self.cfg.wiki_folder:
            d = (vault / self.cfg.wiki_folder).resolve()
            if vault not in d.parents or self.policy.is_denied(self.cfg.wiki_folder):
                raise VaultError("wiki_folder 는 Vault 안의 허용된 폴더여야 합니다")
        else:
            d = Path(self.cfg.wiki_dir or Path(self.cfg.db_path).parent / "wiki").resolve()
            if d == vault or vault in d.parents:
                raise VaultError("wiki_dir 는 Vault 밖이어야 합니다 (Vault 안은 wiki_folder)")
        wiki = Wiki(d, self.cfg.raw_folder)
        if write:
            if self.cfg.wiki_folder and not self.cfg.wiki_write:
                raise VaultError("이 환경은 Wiki 읽기 전용입니다 (wiki_write: false)")
            if wiki.taken_over():
                raise VaultError("Wiki 폴더에 다른 문서가 있습니다. wiki_folder 설정을 확인하세요")
        return wiki

    def _note_names(self) -> set[str]:
        """Wiki 밖 노트 이름(소문자)."""
        w = self.cfg.wiki_folder.lower() + "/"
        out = set()
        for p in self.cfg.vault_path.rglob("*.md"):
            rel = p.relative_to(self.cfg.vault_path).as_posix()
            if not self.policy.is_system(rel) and not (self.cfg.wiki_folder and rel.lower().startswith(w)):
                out.add(p.stem.lower())
        return out

    def _source(self, path: str) -> tuple[str, str, dict[str, str], dict[str, list[str]], dict[str, list[str]]]:
        """(상대 경로, 해시, {절 제목: 절 해시}, {본문이 있는 절: 상위 절}, {절: 그림}). 접근할 수 없는 원문은 VaultError."""
        r = self.read_note(path, max_chars=10 ** 7)
        digest = hashlib.sha256((self.cfg.vault_path / r["path"]).read_bytes()).hexdigest()
        lines = r["content"].replace("\r\n", "\n").split("\n")
        heads = D.headings(lines)
        parts: dict[str, list[str]] = {}
        need: dict[str, list[str]] = {}
        intro = lines[:heads[0][0] if heads else len(lines)]   # 제목이 없으면 문서 전체
        if any(x.strip() for x in intro):
            parts[PREAMBLE], need[PREAMBLE] = intro, []
        above: list[tuple[int, str]] = []
        for k, (i, level, title) in enumerate(heads):   # 절은 하위 절을 포함한다
            end = next((j for j, lv, _ in heads[k + 1:] if lv <= level), len(lines))
            parts.setdefault(title, []).extend(lines[i + 1:end])
            above = [(lv, t) for lv, t in above if lv < level]
            own = lines[i + 1:heads[k + 1][0] if k + 1 < len(heads) else len(lines)]
            if any(x.strip() for x in own):
                need[title] = [t for _, t in above]
            above.append((level, title))
        sections = {t: hashlib.sha256("\n".join(x.rstrip() for x in body).strip().encode()).hexdigest()
                    for t, body in parts.items()}
        images = {t: found for t, body in parts.items() if (found := _images(body))}
        return r["path"], digest, sections, need, images

    @staticmethod
    def _uncovered(wiki: Wiki, rel: str, names: list[str], need: dict[str, list[str]]) -> list[str]:
        """어떤 개념도 근거로 쓰지 않은 절(상위 절을 쓴 경우는 제외)."""
        used = {s for n in names for s in wiki.used_sections(rel, n)}
        return [t for t, above in need.items() if t not in used and not used.intersection(above)]

    def _available(self, source: str) -> str | None:
        """지금 읽을 수 있는 원문의 해시. 없거나 비공개면 None."""
        try:
            return self._source(source)[1]
        except (VaultError, OSError):
            return None

    def _moved_from(self, data: dict, digest: str) -> str | None:
        """같은 내용의 옛 원문이 사라졌으면 그 경로(후보가 하나일 때만)."""
        gone = [s for s, e in data.items() if e["hash"] == digest and not (self.cfg.vault_path / s).exists()]
        return gone[0] if len(gone) == 1 else None

    def wiki_status(self, path: str) -> dict:
        wiki = self._wiki()
        rel, digest, sections, need, images = self._source(path)
        data = wiki.load()
        e = data.get(rel)
        res = {"source": rel, "source_hash": digest, "sections": list(sections),
               "concepts": list(e["concepts"]) if e else [], "categories": wiki.categories(), "rules": wiki.rules()}
        shared = [n for n in res["concepts"] if len(wiki.owners(n, data)) > 1]
        if shared:
            res["shared"] = shared
        if not e:
            old = self._moved_from(data, digest)
            if old:
                return {**res, "state": "moved", "moved_from": old, "concepts": list(data[old]["concepts"])}
            return {**res, "state": "new"}
        if e["hash"] == digest and not e.get("dirty") and all(wiki.page(n).is_file() for n in e["concepts"]):
            if "sections" not in e and (not self.cfg.wiki_folder or self.cfg.wiki_write):
                wiki.record_sections(rel, sections)
            if "images" not in e and (not self.cfg.wiki_folder or self.cfg.wiki_write):
                wiki.record_images(rel, images)
            return {**res, "state": "unchanged", "uncovered": self._uncovered(wiki, rel, res["concepts"], need)}
        stale, before = wiki.stale(rel, sections), e.get("sections") or {}
        return {**res, "state": "changed", "stale": stale, "keep": [n for n in e["concepts"] if n not in stale],
                "changed_sections": [t for t, h in sections.items() if before.get(t) != h]}

    def wiki_save(self, path: str, source_hash: str, concepts: list[dict]) -> dict:
        wiki = self._wiki(write=True)
        try:
            st = self.wiki_status(path)
            if source_hash != st["source_hash"]:
                raise VaultError("원문이 그 사이 바뀌었습니다. wiki_status 부터 다시 하세요")
            if st["state"] == "moved":
                wiki.move(st["moved_from"], st["source"], self.today())
                return {"state": "moved", "created": [], "updated": [], "removed": []}
            rel, digest, sections, need, images = self._source(path)
            unchanged = st["state"] == "unchanged"
            kept = st["concepts"] if unchanged else st.get("keep", [])
            # 읽은 문서의 merge_hash 를 보내면 근거 절이 그대로여도 다시 쓴다(검토·바로잡기)
            sent = {str(c.get("name", "")).strip().lower(): c["merge_hash"] for c in concepts if c.get("merge_hash")}
            redo = [n for n in kept if n.lower() in sent]
            for n in redo:
                if not wiki.page(n).is_file() or sent[n.lower()] != wiki.page_hash(n):
                    raise VaultError(f"{n}: 문서가 바뀌었습니다. wiki_read 부터 다시 하세요")
            kept = [n for n in kept if n not in redo]
            low = {n.lower() for n in kept}   # 그 밖의 개념은 다시 받아도 쓰지 않는다
            concepts = [c for c in concepts if str(c.get("name", "")).strip().lower() not in low]
            if unchanged:   # 빠진 절을 채우는 개념만 추가한다
                todo = set(st["uncovered"])
                again = {n.lower() for n in redo}
                concepts = [c for c in concepts if str(c.get("name", "")).strip().lower() in again
                            or todo.intersection(str(s).strip() for s in c.get("sections") or [])]
                if not concepts:
                    return {"state": "unchanged", "created": [], "updated": [], "removed": [],
                            "uncovered": st["uncovered"]}
            items = wiki.validate(rel, list(sections), concepts, kept, self._note_names())
            wiki.check_images(rel, images, items, kept)
            r = wiki.save(rel, digest, sections, items, kept, self.today(), images)
        except WikiError as e:
            raise VaultError(str(e)) from e
        names = list(wiki.load().get(rel, {}).get("concepts", {}))
        return {**r, **self._relink(wiki, names), "uncovered": self._uncovered(wiki, rel, names, need)}

    def _relink(self, wiki: Wiki, names: list[str]) -> dict:
        """반대 방향 링크를 채우고, names 중 아직 아무 개념과도 이어지지 않은 것을 알려준다."""
        allowed = [c["name"] for c in self.wiki_list()["concepts"]]
        added = wiki.backlink(allowed)
        known = {n.lower() for n in allowed}
        unlinked = [n for n in names if n in allowed and wiki.page(n).is_file()
                    and not (links(wiki.text(n)) - {n.lower()}) & known]
        return {"backlinks_added": added, "unlinked": unlinked if len(allowed) > 1 else []}

    def wiki_link(self, name: str, related: list[str]) -> dict:
        """개념끼리 링크를 잇는다(양방향)."""
        wiki = self._wiki(write=True)
        known = {c["name"] for c in self.wiki_list()["concepts"]}
        bad = [n for n in [name, *(related or [])] if n not in known or not wiki.page(n).is_file()]
        if bad or not related:
            raise VaultError(f"읽을 수 있는 개념 이름이 필요합니다: {bad}")
        added = wiki.link({name: list(related)})
        res = self._relink(wiki, [name, *related])
        return {**res, "links_added": added + res.pop("backlinks_added")}

    def wiki_answer(self, title: str, body: str, sources: list[str]) -> dict:
        """저장을 요청한 비교·종합 답변."""
        wiki = self._wiki(write=True)
        paths = list(dict.fromkeys(self._source(s)[0] for s in sources or []))
        try:
            p = wiki.save_answer(title, body, paths, self._note_names(), self.today())
        except WikiError as e:
            raise VaultError(str(e)) from e
        base = self.cfg.vault_path.resolve() if self.cfg.wiki_folder else wiki.root
        return {"path": p.relative_to(base).as_posix(), "sources": paths}

    def _lost_answers(self, wiki: Wiki) -> list[str]:
        return [t for t, srcs in wiki.answer_sources().items()
                if not srcs or any(self._available(s) is None for s in srcs)]

    def wiki_forget(self) -> dict:
        """원문이 없거나 비공개가 된 개념·답변을 지운다(파생 자료만)."""
        if not self.cfg.vault_path.is_dir():
            raise VaultError("Vault 폴더를 찾을 수 없어 아무것도 지우지 않았습니다")
        wiki = self._wiki(write=True)
        gone = [s for s in wiki.load() if self._available(s) is None]
        removed = wiki.forget(gone, self.today())
        answers = self._lost_answers(wiki)
        for t in answers:
            (wiki.answers / f"{t}.md").unlink()
        return {"removed": removed, "removed_answers": answers}

    def wiki_list(self) -> dict:
        """원문을 모두 읽을 수 있는 개념만. 하나라도 비공개·삭제면 숨긴다."""
        wiki = self._wiki()
        data = wiki.load()
        digests = {s: self._available(s) for s in data}
        out = []
        for name, srcs in wiki.names(data).items():
            if any(digests[s] is None for s in srcs):
                continue
            out.append({"name": name, "summary": data[srcs[0]]["concepts"][name], "source": srcs[0], "sources": srcs,
                        "outdated": any(digests[s] != data[s]["hash"] or name in data[s].get("dirty", [])
                                        for s in srcs)})
        return {"concepts": out, "categories": wiki.categories()}

    def wiki_search(self, query: str, limit: int = 5) -> dict:
        """원문이 지금도 같고 읽을 수 있는 개념만 검색한다."""
        wiki, listed = self._wiki(), self.wiki_list()["concepts"]
        data = wiki.load()
        live = [c for c in listed if not c["outdated"] and wiki.page(c["name"]).is_file()]
        docs = []
        for c in live:
            body, view, _ = split_page(wiki.text(c["name"]))
            docs.append((c["name"], f"{c['summary']}\n{body}\n{view}\n{ai_section(wiki.text(c['name']))}"))
        stale = [c for c in listed if c["outdated"]]
        skipped = rank(query, [(c["name"], c["summary"]) for c in stale], len(stale))
        results = []
        for i in rank(query, docs, max(1, min(int(limit), 20))):
            c = live[i]
            refs = [{"source": s, "sections": wiki.used_sections(s, c["name"], data)} for s in c["sources"]]
            hit = {"name": c["name"], "summary": c["summary"], "source": c["source"],
                   "sections": refs[0]["sections"], "sources": refs}
            if len(results) < 3:   # 조회 한 번으로 답할 수 있게 상위 문서는 본문까지
                body, view, _ = split_page(wiki.text(c["name"]))
                ai = ai_section(wiki.text(c["name"]))
                hit["content"] = (body + (f"\n\n## 내 관점\n\n{view}" if view else "")
                                  + (f"\n\n## AI 관점\n\n{ai}" if ai else ""))
            results.append(hit)
        return {"results": results, "outdated_excluded": len(skipped)}

    def wiki_read(self, name: str) -> dict:
        wiki = self._wiki()
        found = next((c for c in self.wiki_list()["concepts"] if c["name"] == name), None)
        if not found or not wiki.page(name).is_file():
            raise VaultError("개념 노트가 없거나 원문을 읽을 수 없습니다")
        return {**found, "content": wiki.text(name), "merge_hash": wiki.page_hash(name)}

    def wiki_lint(self) -> dict:
        wiki = self._wiki()
        data, res = wiki.load(), {"outdated": [], "unavailable_source": [], "missing_page": [],
                                  "orphans": [], "conflicts": []}
        listed = {c["name"]: c for c in self.wiki_list()["concepts"]}
        linked: set[str] = set()
        for name in wiki.names(data):
            c = listed.get(name)
            if c is None:
                res["unavailable_source"].append(name)
            elif c["outdated"]:
                res["outdated"].append(name)
            if not wiki.page(name).is_file():
                res["missing_page"].append(name)
            elif c is not None:
                body = split_page(wiki.text(name))[0]
                linked.update(m.split("|")[0].split("#")[0].strip().lower()
                              for m in re.findall(r"\[\[([^\]]+)\]\]", body)
                              if m.split("|")[0].strip().lower() != name.lower())
                if "[!warning] 충돌" in body:
                    res["conflicts"].append(name)
        res["orphans"] = [n for n in listed if n.lower() not in linked]
        res["answers_unavailable"] = self._lost_answers(wiki)
        raw = norm_rel(self.cfg.raw_folder)
        res["unprocessed_raw"] = []
        if raw and not self.policy.is_denied(raw):
            for p in sorted((self.cfg.vault_path / raw).rglob("*.md")):
                rel = p.relative_to(self.cfg.vault_path).as_posix()
                if rel not in data and self._available(rel) is not None:
                    res["unprocessed_raw"].append(rel)
        return res

    def vault_stats(self, sample: int = 20) -> dict:
        self.refresh()
        db = self.idx.db
        total = db.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
        by_type = {(r[0] or "(없음)"): r[1] for r in db.execute("SELECT type,COUNT(*) FROM notes GROUP BY type")}
        by_top = Counter(r[0].split("/")[0] for r in db.execute("SELECT path FROM notes"))
        empty = [r[0] for r in db.execute("SELECT path FROM notes WHERE size=0 LIMIT ?", (sample,))]
        n_empty = db.execute("SELECT COUNT(*) FROM notes WHERE size=0").fetchone()[0]
        broken = db.execute(
            "SELECT src,target FROM links WHERE (resolved IS NULL OR resolved='')").fetchall()
        orphans = db.execute(
            "SELECT path FROM notes n WHERE daily_date IS NULL AND COALESCE(type,'')!='moc' "
            "AND NOT EXISTS (SELECT 1 FROM links l WHERE l.resolved=n.path) ORDER BY path").fetchall()
        open_tasks = db.execute(
            "SELECT COUNT(*) FROM tasks WHERE status='open' AND daily_date IS NOT NULL").fetchone()[0]
        return {
            "notes": total, "by_type": by_type, "by_top_folder": dict(by_top),
            "ai_blocked_notes": db.execute("SELECT COUNT(*) FROM blocked").fetchone()[0],
            "empty_notes": {"count": n_empty, "sample": empty},
            "broken_links": {"count": len(broken), "sample": [dict(src=b["src"], target=b["target"]) for b in broken[:sample]]},
            "orphan_notes": {"count": len(orphans), "sample": [o[0] for o in orphans[:sample]]},
            "daily_open_task_rows": open_tasks,
        }

    # ---- 변경 (쓰기는 항상 plan -> apply, config writer: true 일 때만) -----------
    def plan_change(self, ops: list[dict], command: str = "", summary: str = "") -> dict:
        self.refresh(force=True)
        for op in ops:   # 가려진 결과를 그대로 되쓰면 원본 값이 사라진다
            content = op.get("content") or ""
            if MARK in content:
                rel = self._safe(str(op.get("path", "")))
                ap = self.cfg.vault_path / rel
                old = ap.read_text(encoding="utf-8-sig", errors="replace") if ap.is_file() else ""
                if content.count(MARK) > old.count(MARK):
                    raise VaultError(f"{rel}: '{MARK}' 가 든 내용은 쓸 수 없습니다 (원본의 비밀값이 사라집니다)")
        return self.changes.plan_change(ops, command, summary)

    def apply_change(self, plan_id: str, approval: str = "manual") -> dict:
        r = self.changes.apply_change(plan_id, approval)
        self.refresh(force=True)
        return r

    def revert_change(self, plan_id: str) -> dict:
        r = self.changes.revert_change(plan_id)
        self.refresh(force=True)
        return r

    def list_changes(self, limit: int = 20, since: str | None = None) -> list[dict]:
        return self.changes.list_changes(limit, since)

    # ---- Daily Note: /daily-close ------------------------------------------
    def daily_close(self, date: str | None = None, summary: list[str] | None = None, dry_run: bool = True) -> dict:
        """summary 없이 부르면 그날 기록을 모아 준다. summary 를 주면 `## 요약 > ### 하루 요약`만 쓴다."""
        d = dt.date.fromisoformat(date) if date else self.today()
        self.refresh(force=True)
        rel = self._daily_path(d)
        if not (self.cfg.vault_path / rel).is_file():
            raise VaultError(f"{d.isoformat()} Daily Note 가 없습니다 (/daily-start 로 만듭니다)")
        self._safe(rel)
        text = (self.cfg.vault_path / rel).read_text(encoding="utf-8-sig", errors="replace")
        note = parse_note(text)
        if note.ai_blocked:
            raise VaultError("문서 단위로 제외된 문서입니다 (ai: false)")
        current = D.summary_sub(text, D.DAY_SUMMARY)
        if not summary:
            body = redact_text(note.body)   # 자르기 전에 가린다
            daily = self.cfg.daily_folder.rstrip("/") + "/"
            touched = [r["path"] for r in self.idx.db.execute("SELECT path,mtime FROM notes ORDER BY path")
                       if dt.date.fromtimestamp(r["mtime"]) == d and not r["path"].startswith(daily)
                       and S.readable_body(self.idx, r["path"]) is not None]
            return {"date": d.isoformat(), "path": rel,
                    "done": [t.text for t in note.tasks if t.status == "done"],
                    "open": [t.text for t in note.tasks if t.status == "open"],
                    "content": body[:8000], "truncated": len(body) > 8000,
                    "notes_modified": touched[:30], "notes_modified_total": len(touched),
                    "day_summary": current, "writable": D.replaceable(current)}
        lines = D.summary_lines(summary)[:20]
        if not lines:
            raise VaultError("요약 내용이 비어 있습니다")
        if not D.replaceable(current):
            raise VaultError("`### 하루 요약`에 직접 적은 내용이 있어 바꾸지 않습니다")
        new = D.set_summary_sub(text, D.DAY_SUMMARY, D.marked(lines))
        res = {"date": d.isoformat(), "path": rel, "changed": new != text, "dry_run": dry_run, "plan_id": None}
        if dry_run:
            res["preview"] = lines
            return res
        if not res["changed"]:
            return res
        plan = self.changes.plan_change([{"op": "modify", "path": rel, "content": new}],
                                        command="daily-close", summary=f"daily-close {d.isoformat()}")
        self.changes.apply_change(plan["plan_id"], approval="auto")
        self.refresh(force=True)
        res["plan_id"] = plan["plan_id"]
        return res

    # ---- Daily Note: /daily-start ------------------------------------------
    def today(self) -> dt.date:
        try:
            from zoneinfo import ZoneInfo
            return dt.datetime.now(ZoneInfo(self.cfg.timezone)).date()
        except Exception:   # tzdata 가 없는 환경: 시스템 로컬 날짜
            return dt.date.today()

    def _daily_path(self, d: dt.date) -> str:
        r = self.idx.db.execute("SELECT path FROM notes WHERE daily_date=? ORDER BY path LIMIT 1",
                                (d.isoformat(),)).fetchone()
        return r["path"] if r else D.daily_rel(d, self.cfg.daily_folder)

    def _template_text(self, d: dt.date) -> str:
        tp = Path(self.cfg.vault_path) / self.cfg.daily_template
        raw = tp.read_text(encoding="utf-8-sig", errors="replace") if tp.is_file() else D.default_template(d)
        return D.render_template(raw, d)

    def daily_start(self, date: str | None = None, days: int = 30, max_items: int | None = None,
                    dry_run: bool = False) -> dict:
        """오늘 Daily Note 를 만들고(없으면) `## 요약 > ### 이월 작업`만 갱신한다.

        이월 작업 = 최근 `days`일 Daily 에서 가장 최근 등장분이 미완료인 작업(날짜별 복사본은 하나로 묶음)
        중 `daily_task_tag`(기본 #task)가 있고, 오늘 노트에 이미 없는 작업(템플릿의 정기 항목 포함). 체크박스 없는 목록이라
        Tasks 플러그인 쿼리와 `find_tasks`에 다시 잡히지 않으므로 몇 번을 실행해도 결과가 같다.
        """
        d = dt.date.fromisoformat(date) if date else self.today()
        self.refresh(force=True)
        cap = self.cfg.daily_carryover_max if max_items is None else int(max_items)
        rel = self._daily_path(d)
        ap = Path(self.cfg.vault_path) / rel
        existed = ap.is_file()
        old = ap.read_text(encoding="utf-8-sig", errors="replace") if existed else None
        base = old if existed else self._template_text(d)
        if existed and parse_note(base).ai_blocked:
            raise VaultError("문서 단위로 제외된 문서입니다 (ai: false)")

        present = {t.norm for t in parse_note(base).tasks if t.status == "open"}
        groups = S.find_tasks(self.idx, until=d.isoformat(), days=days, status="open")
        fresh = [g for g in groups if g["norm"] not in present]
        # 태그는 가장 최근 기록(g["text"]) 기준. 인라인 코드 안의 #task 는 태그가 아니다.
        tag = self.cfg.daily_task_tag.lower()
        items = [g for g in fresh if not tag or tag in
                 (t.lower() for t in TAG_RE.findall(INLINE_CODE_RE.sub(" ", g["text"])))]
        # 최근에 처음 적은 작업부터. 같은 날은 노트에 적힌 순서(줄 번호는 숫자로 비교)
        items.sort(key=lambda g: (g["origin"].rsplit(":", 1)[0], int(g["origin"].rsplit(":", 1)[1])))
        items.sort(key=lambda g: g["first_seen"], reverse=True)
        shown, hidden = items[:cap], max(0, len(items) - cap)
        lines = []
        for g in shown:
            title = Path(g["origin"].rsplit(":", 1)[0]).stem
            more = f" ({g['count']}회 이월)" if g["count"] > 1 else ""
            lines.append(f"- {strip_emphasis(g['text'])} — [[{title}]]{more}")
        if hidden:
            lines.append(f"- 외 {hidden}건 (`find_tasks`로 전체 조회)")
        new = D.set_summary_sub(base, D.CARRYOVER, lines)

        res = {"date": d.isoformat(), "path": rel, "created": not existed, "changed": (new != old),
               "carryover_total": len(items), "shown": len(shown), "hidden": hidden,
               "excluded_already_in_note": len(groups) - len(fresh),
               "excluded_untagged": len(fresh) - len(items), "dry_run": dry_run, "plan_id": None}
        if dry_run:
            res["preview"] = lines
            return res
        if not res["changed"]:
            return res
        op = ({"op": "create", "path": rel, "content": new} if not existed
              else {"op": "modify", "path": rel, "content": new})
        plan = self.changes.plan_change([op], command="daily-start", summary=f"daily-start {d.isoformat()}")
        self.changes.apply_change(plan["plan_id"], approval="auto")
        self.refresh(force=True)
        res["plan_id"] = plan["plan_id"]
        return res
