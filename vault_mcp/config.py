"""설정 로드. 환경 변수 VAULT_MCP_CONFIG / VAULT_MCP_VAULT / VAULT_MCP_DB 로 덮어쓸 수 있다."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_EXCLUDE = [
    "100.Canvas", "200.Excalidraw", "998.Template", "999.Attached",
    ".restructure-log", ".obsidian", "sortspec.md",
]


@dataclass
class Config:
    vault_path: Path
    denylist: list[str] = field(default_factory=lambda: ["04. Resource/Personal"])
    index_exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    db_path: Path = Path("data/index.sqlite")
    change_store: Path = Path("data/changes")
    writer: bool = False
    refresh_interval_sec: float = 30.0
    timezone: str = "Asia/Seoul"
    daily_folder: str = "00. Daily"
    inbox_folder: str = "01. Inbox"
    daily_template: str = "998.Template/Daily 템플릿.md"
    daily_carryover_max: int = 40
    wiki_dir: Path | None = None  # LLM Wiki 위치 (Vault 밖). None 이면 색인 DB 옆 wiki/
    daily_task_tag: str = "task"  # 이 태그가 있는 할 일만 이월. "" 이면 전부
    wiki_folder: str = ""  # Vault 안 Wiki 전용 폴더. 비우면 wiki_dir 사용
    wiki_write: bool = False  # wiki_folder 에 쓰기 허용 (writer 와 별개)
    raw_folder: str = "06. RAW"  # 외부 자료 원문 (점검에서 미처리 목록)

    def __post_init__(self):
        self.wiki_folder = self.wiki_folder.replace("\\", "/").strip("/")
        if self.wiki_folder and self.wiki_folder not in self.index_exclude:   # Wiki 는 원문 색인에 넣지 않는다
            self.index_exclude = [*self.index_exclude, self.wiki_folder]


def load_config(path: str | os.PathLike | None = None) -> Config:
    path = Path(path or os.environ.get("VAULT_MCP_CONFIG") or "config/vault.local.yaml").resolve()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    root = path.parent.parent  # config/ 의 상위 = 저장소 루트

    def rel(p: str) -> Path:
        p = Path(p)
        return p if p.is_absolute() else (root / p)

    vault = os.environ.get("VAULT_MCP_VAULT") or raw.get("vault_path")
    if not vault:
        raise ValueError("vault_path 가 설정되지 않았습니다")
    db = os.environ.get("VAULT_MCP_DB") or raw.get("index_db", "data/index.sqlite")
    return Config(
        vault_path=Path(vault),
        denylist=list(raw.get("denylist", ["04. Resource/Personal"])),
        index_exclude=list(raw.get("index_exclude", DEFAULT_EXCLUDE)),
        db_path=rel(db),
        change_store=rel(raw.get("change_store", "data/changes")),
        writer=bool(raw.get("writer", False)),
        refresh_interval_sec=float(raw.get("refresh_interval_sec", 30)),
        timezone=str(raw.get("timezone", "Asia/Seoul")),
        daily_folder=str(raw.get("daily_folder", "00. Daily")),
        inbox_folder=str(raw.get("inbox_folder", "01. Inbox")),
        daily_template=str(raw.get("daily_template", "998.Template/Daily 템플릿.md")),
        daily_carryover_max=int(raw.get("daily_carryover_max", 40)),
        wiki_dir=rel(raw["wiki_dir"]) if raw.get("wiki_dir") else None,
        daily_task_tag=str(raw.get("daily_task_tag", "task") or "").lstrip("#"),
        wiki_folder=str(raw.get("wiki_folder") or ""),
        wiki_write=bool(raw.get("wiki_write", False)),
        raw_folder=str(raw.get("raw_folder", "06. RAW")),
    )
