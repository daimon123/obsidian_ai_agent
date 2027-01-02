---
name: daily-start
description: Obsidian 하루 시작. /daily-start 로 오늘 Daily Note 를 만들고 최근 30일 #task 미완료를 중복 없이 모아 `## 요약 > ### 이월 작업`에 원본 링크와 함께 기록한다.
---

# 하루 시작

Vault 접근은 모두 `vault-mcp` 도구로만 한다. 파일을 직접 읽거나 쓰지 않는다.

## /daily-start

1. 도구 `daily_start`를 인자 없이 호출한다(오늘 날짜, 최근 30일). 사용자가 미리보기를 요청했거나 처음 쓰는 환경이면 `dry_run=true`로 먼저 보여 주고 확인 후 실제 호출한다.
2. 한두 문장으로 보고한다: 노트를 새로 만들었는지(`created`), 바뀌었는지(`changed`), 이월 작업 개수(`carryover_total`), 숨긴 개수(`hidden`).
3. `changed: false`면 "이미 최신입니다"라고만 답한다.
4. 이월 작업의 원본을 보고 싶어 하면 `search`/`find_tasks`로 찾아 경로를 알려 준다.

## 규칙
- 쓸 수 있는 곳은 오늘 노트의 `## 요약 > ### 이월 작업`뿐이다. `### 하루 요약`과 다른 부분은 건드리지 않는다.
- 이월 대상은 `#task`(설정 `daily_task_tag`)가 붙은 미완료 작업뿐이다. 빠진 개수는 `excluded_untagged`이며, 태그를 직접 추가하거나 고치지 않는다.
- 이월 작업은 처음 적은 날짜가 최근인 것부터 나열되고, 상한을 넘으면 오래된 것이 "외 N건"으로 숨는다. 체크박스 없는 목록이므로 완료 처리는 원본 노트에서 한다.
- 도구가 `error`를 돌려주면(예: 쓰기 꺼짐 `writer: false`) 원인을 그대로 전하고, 다른 방법으로 파일을 고치지 않는다.
- 되돌리려면 `list_changes`로 `daily-start` 변경의 `plan_id`를 찾아 사용자 확인 후 `revert_change`를 호출한다.
- 도구 결과에 없는 작업은 말하지 않는다.
