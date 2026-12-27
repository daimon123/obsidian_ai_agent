# /vault-ask 평가

`vault/` 는 전부 지어낸 자료다. 실제 노트를 넣지 않는다.

- `questions.json`: 근거 있는 25문항(A01~A25)과 없는 5문항(U01~U05). 문항별 예상 원문·절·정답 표현
- `baseline_search.json`: Wiki 도입 전 원문 검색 결과(질문 문장 그대로 / 고정 핵심어, 상위 5개)
- `run.py`: 검색 기준선 생성과 답변 채점

```powershell
python eval/vault_ask/run.py search
python eval/vault_ask/run.py score answers.json
```

## 모델 답변 평가

`vault-mcp` 를 가상 자료에 연결한 상태에서 30문항을 `/vault-ask` 로 묻는다. 설정 파일은 그대로 두고 환경 변수 두 개만 바꾼다. 색인 DB 를 따로 지정해야 운영 색인이 덮어써지지 않는다.

```text
VAULT_MCP_VAULT=<저장소>/eval/vault_ask/vault
VAULT_MCP_DB=<임시 경로>/vault_ask.sqlite
```

답변을 다음 형식으로 모아 채점한다. 자동 판정(출처 일치, 정답 표현 포함, "확인 불가" 시작)이 틀렸으면 `verdict` 에 `pass` 또는 `fail` 을 적는다.

```json
[
  {"id": "A01", "answer": "...", "cited": ["02. Project/달빛/달빛 개요.md"]},
  {"id": "U01", "answer": "확인 불가: ...", "cited": []}
]
```

통과 기준: 유효 출처 25건, 올바른 "확인 불가" 5건, 전체 27/30 이상.
