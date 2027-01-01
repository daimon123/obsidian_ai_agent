"""이미 분류된 노트의 위치를 가리고 후보 폴더를 다시 맞히는 기준선. 개수만 출력한다.

    python -m eval.brain_inbox.run --config config/vault.local.yaml

본문 유사도만 쓴다(링크·속성은 쓰지 않는다). 모델의 추천 정확도가 아니라 후보 생성의 정확도다.
"""
from __future__ import annotations

import argparse
import random

from vault_mcp import inbox as I
from vault_mcp import search as S
from vault_mcp.vault import Vault


def evaluate(vault: Vault, sample: int = 50, seed: int = 1) -> dict:
    vault.refresh(force=True)
    idx, cfg = vault.idx, vault.cfg
    dest = {d["folder"] for d in I.destinations(idx, cfg)}
    pool = [r["path"] for r in idx.db.execute("SELECT path,type FROM notes ORDER BY path")
            if I.folder_of(r["path"]) in dest and not I.is_moc(r["path"], r["type"])
            and (S.readable_body(idx, r["path"]) or "").strip()]
    picked = random.Random(seed).sample(pool, min(sample, len(pool)))
    top1 = top3 = top5 = none = 0
    for path in picked:
        found = [c["folder"] for c in I.candidates(idx, cfg, path)]
        none += not found
        top1 += found[:1] == [I.folder_of(path)]
        top3 += I.folder_of(path) in found[:3]
        top5 += I.folder_of(path) in found
    return {"pool": len(pool), "sample": len(picked), "top1": top1, "top3": top3, "top5": top5, "no_candidate": none}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--sample", type=int, default=50)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    vault = Vault.from_config(a.config)
    try:
        print(evaluate(vault, a.sample, a.seed))
    finally:
        vault.close()


if __name__ == "__main__":
    main()
