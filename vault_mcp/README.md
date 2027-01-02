# Obsidian AI Agent — vault-mcp

Vault 로직을 담은 Python MCP 서버. 쓰기는 `writer: true`일 때만, 항상 `plan_change` → `apply_change`를 거친다(기본 `writer: false`).

## 도구
`vault_stats` · `list_notes` · `read_note` · `get_frontmatter` · `get_links` · `search`(BM25, 한글 2-gram) · `find_similar` · `find_tasks`(Daily 작업 중복 묶음, 태그·상태 필터)

`daily_start` — `/daily-start`용: 오늘 Daily Note 생성 + `## 요약 > ### 이월 작업` 갱신(`daily_task_tag`(기본 `task`)가 있는 미완료만, 자동 승인은 Daily 영역만, `dry_run`으로 미리보기)

`wiki_search` — 개념 노트만 따로 검색한다. 원문이 바뀌었거나 읽을 수 없는 개념은 결과에서 빠진다(`outdated_excluded`는 그중 검색어에 걸린 수).

`daily_close` — `summary` 없이 부르면 그날 기록을 모으고, `summary`를 주면 `## 요약 > ### 하루 요약`만 쓴다. 기본은 미리보기(`dry_run`)이고 사용자가 적은 요약은 바꾸지 않는다.

`changed_notes` — 마지막 확인(`since`=이전 `cursor`) 뒤 새로 생기거나(added) 바뀌거나(modified) 옮겨지거나(moved) 지워진(removed) 노트. 내용이 같으면 수정 시각만 달라도 넣지 않는다. 최근 90일 기록이며 처음 색인은 변경으로 치지 않는다. CLI: `changed --since 0`.

`plan_change` · `apply_change` · `revert_change` · `list_changes` — 변경 보관소. Vault 밖 `change_store`에 원본을 보관해 `plan_id` 단위로 되돌린다.

`inbox_suggest` — `/brain-inbox`용: Inbox(`inbox_folder`) 노트별 후보 폴더(비슷한 노트 기준)와 전체 폴더 목록. 아무것도 쓰지 않는다. 후보 정확도 기준선: `python -m eval.brain_inbox.run`(개수만 출력).

`vault_review` — `/brain-review`용: 빈 노트·끊어진 링크·연결 없는 노트·같은 제목. 아무것도 쓰지 않는다.\n\n`para_review` — `/para-organize`용: 최근 고친 노트의 비슷한 노트(겹침·링크 여부)·MOC 포함 여부·후보 폴더. 아무것도 쓰지 않는다.

`wiki_status` · `wiki_save` · `wiki_answer` · `wiki_list` · `wiki_read` · `wiki_lint` · `wiki_forget` — LLM Wiki. 원문이 바뀌면 근거 절이 바뀐 개념만 다시 쓰고, 내용이 같은 채 옮긴 원문은 출처 경로만 바꾼다. 원문은 읽기만 하며 `writer` 설정과 무관하다.

Wiki 위치: `wiki_folder`(Vault 안 전용 폴더)를 지정하면 그 폴더에만 쓰고, 비우면 Vault 밖 `wiki_dir`(기본: 색인 DB 옆 `wiki/`)을 쓴다. `wiki_folder`는 `wiki_write: true`인 기기에서만 쓸 수 있고 원문 색인·검색·`read_note`에서 빠진다. 원문 여러 개를 한 개념에 합칠 때는 `wiki_read`의 `merge_hash`가 필요하다. 상태는 `manifest.md`에 둔다. 원문이 하나라도 비공개·삭제면 개념을 숨긴다.

## 접근 정책
- `denylist`(폴더 또는 파일 경로, 기본 `04. Resource/Personal`)와 시스템 폴더(`.obsidian` 등): 색인·검색·읽기 모두 거부
- `ai: false` frontmatter 문서: 색인에서 제외, 읽기 거부
- `index_exclude`: 색인만 제외(링크 이름 해석에는 사용)

## 실행 (Windows)
저장소 루트에서 실행한다.
```
py -m venv .venv && .venv\Scripts\activate
pip install -e .
copy config\vault.example.yaml config\vault.local.yaml
python -m unittest discover -s tests -t .
python -m vault_mcp.cli stats                   # MCP 없이 점검
python -m vault_mcp.cli search "쿠버네티스 보안"
python -m vault_mcp.cli tasks --days 30 --tag task
python -m vault_mcp.cli daily-start --dry-run   # 이월 작업 미리보기 (Vault 에 쓰지 않음)
python -m vault_mcp.server                      # stdio MCP 서버
```
환경 변수: `VAULT_MCP_CONFIG`, `VAULT_MCP_VAULT`, `VAULT_MCP_DB`.

## 권한
- `writer: false`(기본)면 `apply_change`·`revert_change`·`daily_start` 실제 쓰기를 거부한다. 색인 DB 는 Vault 밖에 만든다.
- HTTP 모드(`--transport streamable-http`)는 인증이 없으므로 `127.0.0.1`에서만 사용한다.

작업 계획: [`docs/WORK_PLAN.md`](../docs/WORK_PLAN.md)

## 비밀값 가리기 (`redact.py`)

도구 결과(본문·발췌·검색·Diff·할 일)에 든 비밀번호·토큰·키를 `[가림]`으로 바꿔 모델에 보낸다. 노트 원본과 색인은 바꾸지 않는다.

- 알려진 토큰 모양, 개인 키, URL 속 비밀번호, `password:`·`토큰 =` 같은 이름표 뒤의 값, 표의 비밀번호 열, 영문·숫자·기호가 섞인 덩어리를 찾는다.
- `[가림]`이 새로 들어간 내용은 `plan_change`가 거부한다(원본 값 보호).
- 한계: 패턴에 맞지 않는 비밀값(일반 단어처럼 생긴 비밀번호 등)은 놓친다. 반대로 비밀이 아닌 문자열을 가릴 수 있다. 반드시 막아야 하는 문서는 `denylist`나 `ai: false`를 쓴다.
