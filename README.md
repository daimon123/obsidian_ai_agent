# Obsidian AI Knowledge Agent

> 기록은 내가, 정리와 검색은 AI가.

Obsidian Vault에 쌓인 일상·업무·학습 기록을 **AI가 정리하고 연결하고 찾아 주는** 개인 지식관리 에이전트입니다.
[Hermes Agent](https://hermes-agent.nousresearch.com/docs)를 런타임으로, Claude 등의 모델을 사용하며 Vault 접근은 모두 Python MCP 서버(`vault-mcp`)를 거칩니다.

## 누구를 위한 에이전트인가

Obsidian에 업무·학습 기록을 꾸준히 쌓고 있지만, **쌓인 기록을 정리하고 다시 찾아 쓰는 일이 부담인 사람**을 위한 에이전트입니다.

- Vault에 문서가 수백 개 이상 쌓여 있고, 폴더만으로는 원하는 기록을 찾기 어렵다
- Daily Note + Tasks 플러그인 + PARA 폴더 구조를 이미 쓰고 있고, **그 방식을 바꾸고 싶지 않다**
- 업무 기록·개인 정보가 섞여 있어, 외부로 나가는 범위와 문서 변경은 직접 통제하고 싶다

## 대신해 주는 업무

아래는 목표하는 모습입니다. 지금 쓸 수 있는 범위는 [진행 상황](#진행-상황)을 보세요.

| 업무 | 에이전트가 하는 일 | 사용자가 하는 일 |
| --- | --- | --- |
| 하루 시작·마무리 | 오늘 Daily Note 생성, 하루 요약 작성 | 기록 |
| 흩어진 할 일 모으기 | 최근 30일 Daily에 날짜별로 복사된 미완료 작업을 중복 없이 모아 원본 링크와 함께 정리 | 완료 체크 |
| 새 메모 분류 | Inbox 메모의 PARA 위치를 근거와 함께 제안 | 승인 |
| 지식 정리·연결 | 재사용할 내용 추출, 비슷한 문서 탐지, 링크·MOC 항목 추천 | 승인 |
| Vault 점검 | 깨진 링크, 고아 노트, MOC 누락, 폴더·이름 규칙 위반 리포트 | 확인 |
| 과거 기록 찾기 | 자연어 질문에 여러 노트를 종합해 답하고 **원본 경로를 항상 표시**, 근거가 없으면 "확인 불가" | 질문 |

기록 자체는 계속 사용자가 합니다. 기존 문서를 바꾸는 작업은 항상 사용자 승인 후에만 반영됩니다.

## 진행 상황

2027-01-02 기준. 작업 순서와 완료 조건은 [`docs/WORK_PLAN.md`](docs/WORK_PLAN.md)에 있습니다.

| 명령·기능 | 상태 | 비고 |
| --- | --- | --- |
| `vault-mcp` 검색·조회 도구 | ✅ 사용 가능 | 한글 검색, 링크, 비슷한 문서, 할 일 묶음, 변경 파일 목록, 비밀값 가리기 |
| `/vault-ask` | ✅ 사용 가능 | LLM Wiki에서만 답변, 할 일 조회 |
| `/daily-start` | 🟡 모의 실행 확인 | `#task` 미완료만 이월. 실제 Vault 쓰기 전 |
| `/daily-close` | 🟡 미리보기 확인 중 | `### 하루 요약`만 작성 |
| `/llm-wiki` | ✅ 사용 가능 | 개념 노트(Vault 밖), 바뀐 절만 갱신, 별도 검색 |
| `/brain-inbox`, `/brain-review` | ✅ 사용 가능 | 제안·보고만 |
| `/para-organize` | 🟡 제안 품질 확인 중 | 제안만 |
| 변경 계획·적용·되돌리기 | 🟡 코드 완성 | 테스트 Vault에서만 검증 |
| `/brain-setup`, 서버 자동 실행, PC 전달, 텔레그램, 외부 서비스 연동 | ⬜ 예정 | |

기본값은 `writer: false`이며, 이 상태에서는 Vault에 아무것도 쓰지 않습니다.

---

## 왜 만드나

Obsidian에 기록은 많이 하지만 정리는 미루게 되고, 키워드가 기억나지 않으면 과거 기록을 다시 찾기 어렵습니다.

- 날짜마다 복사되는 미완료 할 일이 쌓여 무엇이 남았는지 알기 어렵다
- 새 메모를 어느 PARA 폴더에 둘지 매번 고민한다
- 비슷한 문서가 여러 곳에 흩어지고, 링크가 연결되지 않는다

이 에이전트는 기존 Obsidian 사용 방식(Markdown, 폴더 체계, Daily Note 템플릿, Tasks 플러그인 문법)을 바꾸지 않고, 그 위에서 정리·연결·검색을 대신합니다.

## 핵심 원칙

- **읽기는 자유, 쓰기는 승인 후** — 기존 문서의 수정·이동은 항상 `계획(Diff) → 사용자 승인 → 반영` 순서를 거칩니다. 자동으로 쓰는 곳은 Daily Note의 `## 요약` 섹션뿐입니다.
- **기록에 없는 내용은 만들지 않음** — 모든 답변과 추천에 원본 노트 경로를 붙이고, 근거가 없으면 "확인 불가"라고 답합니다.
- **민감한 폴더는 보내지 않음** — denylist 폴더와 `ai: false` 속성이 붙은 노트는 색인·검색·LLM 전송에서 제외합니다.
- **Vault 로직은 MCP 서버 하나에** — 승인 규칙·denylist·변경 기록을 한 곳에서 강제하고, 로컬(stdio)과 클라우드(HTTP)에서 같은 서버를 씁니다.

## 에이전트와 명령어

| 에이전트 | 명령어 | 하는 일 | 쓰기 |
| --- | --- | --- | --- |
| Daily Note | `/daily-start`, `/daily-close` | 오늘 노트 생성, 최근 30일 `#task` 미완료 작업을 중복 없이 원본 링크와 함께 정리, 하루 요약 | 자동 (`## 요약`만) |
| Vault Q&A | `/vault-ask` | LLM Wiki에서만 답변(직접 호출 시), 할 일 조회 | 없음 |
| PARA Knowledge | `/para-organize` | 위치 추천, 중복 탐지, 링크·MOC 추천 | 없음(제안만) |
| Second Brain Setup | `/brain-inbox`, `/brain-review`, `/brain-setup`(예정) | 구조 점검, Inbox 분류 제안, 연결 안 된 노트 보고 | 없음(제안만) |

방법론: **PARA**(Projects · Areas · Resources · Archive) + **CODE**(Capture → Organize → Distill → Express)

## 아키텍처

```mermaid
flowchart TB
    U["사용자<br/>Hermes CLI · 웹 대시보드"] --> H["Hermes Agent<br/>Skill: 작업 절차·답변 규칙"]
    H <--> L["AI 모델"]
    H -->|"MCP (stdio 또는 로컬 HTTP)"| V
    subgraph V["vault-mcp (Python)"]
        P["Parser<br/>frontmatter · 링크 · 태그 · Tasks"]
        Q["Search<br/>SQLite FTS5 · BM25"]
        G["Change store<br/>plan → apply → revert"]
        Y["Policy<br/>denylist · ai: false"]
    end
    V --> O[("Obsidian Vault<br/>Markdown")]
```

서버에서 운영할 때는 Obsidian Sync로 받은 Vault 사본을 `vault-mcp`가 읽습니다.

## 프로젝트 구조

```
├─ vault_mcp/            # Python MCP 서버와 점검용 CLI (자세한 내용은 vault_mcp/README.md)
├─ skills/
│  ├─ daily-start/  daily-close/
│  ├─ vault-ask/  llm-wiki/
│  └─ brain-inbox/  brain-review/  para-organize/
├─ config/
│  ├─ vault.example.yaml
│  └─ vault.local.yaml   # 개인 설정 (git 제외)
├─ eval/vault_ask/       # 가상 자료 30문항 평가
├─ tests/                # unittest (임시 Vault 사용)
└─ docs/WORK_PLAN.md
```

## 시작하기

### 요구 사항

- Python 3.10 이상
- Obsidian Vault (Markdown 폴더면 됩니다)
- [Hermes Agent](https://hermes-agent.nousresearch.com/docs)와 사용할 모델 계정

### 설치와 점검 (Windows PowerShell)

```powershell
git clone https://github.com/daimon123/obsidian_ai_agent.git
cd obsidian_ai_agent
python -m venv .venv
.venv\Scripts\activate
pip install -e .
copy config\vault.example.yaml config\vault.local.yaml   # vault_path 를 내 Vault 경로로 수정
python -m unittest discover -s tests -t .
python -m vault_mcp.cli stats
```

설정 항목은 [`config/vault.example.yaml`](config/vault.example.yaml)의 주석을 보세요. 모델에 보내면 안 되는 폴더나 파일은 `denylist`에 **먼저** 넣고, 노트 하나만 제외할 때는 속성에 `ai: false`를 적습니다.

### Hermes 연결

1. `vault-mcp`를 MCP 서버로 등록합니다. 로컬은 `python -m vault_mcp.server --config config/vault.local.yaml`(stdio), 서버는 `--transport streamable-http`를 붙여 실행하고 `http://127.0.0.1:8000/mcp`를 등록합니다. 등록 방법은 Hermes 문서를 따릅니다.
2. `skills/` 아래 폴더를 Hermes의 `~/.hermes/skills/`에 복사합니다.

HTTP 모드에는 인증이 없으므로 외부에 열지 마세요.

### 사용 예

```
/vault-ask 쿠버네티스 네트워크 정책 정리한 거 있어?
→ LLM Wiki에서만 찾아 답하고 출처를 표시. Wiki에 없으면 "확인 불가"

/vault-ask 남은 작업 알려줘
→ 최근 30일 Daily 의 #task 미완료 목록

쿠버네티스 네트워크 정책이 뭐야?   (스킬 없이 질문)
→ LLM Wiki와 AI 모델 지식을 합쳐, 둘을 구분해 답변

/daily-start
→ 오늘 노트를 만들고 #task 미완료를 ## 요약 > ### 이월 작업에 정리 (writer: true 필요)
```

## Vault 규칙

에이전트는 아래 규칙을 전제로 분류하고 검색합니다. (자세한 내용은 `docs/`에 정리 예정)

| 대상  | 규칙  | 예   |
| --- | --- | --- |
| 최상위 폴더 | 두 자리 번호 + PARA 순서 | `00. Daily`, `01. Inbox`, `02. Projects`, `03. Area`, `04. Resource`, `05. Archive` |
| Area 하위 폴더 | 두 자리, **앞자리 = 대분류** (1x = IT, 20 = AI …) | `11. IT-Cloud` |
| 파일  | 번호 없이 Vault 전체에서 유일한 제목 | `Helm(헬름)` |
| MOC | 폴더마다 `00. <폴더명> MOC` | `00. IT-Cloud MOC` |
| Daily Note | `YYYY/YYYY-MM-DD dd` | `2026/2026-11-10 화` |

속성(frontmatter):

```yaml
---
creation date: 2026-11-10
type: note        # note | project | book | lecture | moc | daily
status: active    # active | done | archived (Projects만)
tags: [it/cloud/k8s]
reference:
source:
ai: false         # 선택: 이 노트를 AI 처리에서 제외
---
```

## 로드맵

- [x] Vault 구조 정비 (번호 체계, 중복 파일명 제거, MOC·속성 표준화)
- [x] `vault-mcp` 읽기·검색 도구와 변경 계획·되돌리기
- [x] `/daily-start`, `/vault-ask`
- [x] LLM Wiki, 변경 추적, Wiki 검색
- [x] `/para-organize`, `/brain-inbox`, `/brain-review`, `/daily-close`
- [ ] 서버 자동 실행, PC 전달, 복구 시험
- [ ] 확장: 텔레그램, Gmail · Google Calendar · Google Drive, 임베딩 검색

### 하지 않는 것 (MVP 범위 밖)

별도 웹·모바일 앱, 벡터 DB, 복잡한 Multi-Agent, 승인 없는 수정·삭제, SaaS·결제 기능

## 성공 기준

| 항목  | 목표  |
| --- | --- |
| 승인 없는 문서 변경 | 0건  |
| 미완료 작업 누락·중복 | 0건  |
| Daily Note 정리 시간 | 50% 이상 감소 |
| PARA 분류 적합률 | 80% 이상 |
| Vault Q&A 출처 제공률 / 근거 정확성 | 100% / 90% 이상 |

## 기술 스택

Hermes Agent · Claude 등 LLM · Python · MCP (FastMCP) · SQLite FTS5 · Obsidian · Claude Code(개발)

## 참고

- [Hermes Agent 문서](https://hermes-agent.nousresearch.com/docs)
- [Model Context Protocol](https://modelcontextprotocol.io)
- [Obsidian Headless](https://obsidian.md/help/headless)
- [기획안 (Gist)](https://gist.github.com/daimon123/a5d44e17c5fd23454bd6cbf143c8cda5)

## 라이선스

TBD
