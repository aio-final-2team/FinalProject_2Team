# [TEST] T55 · MCP 역할별 서버 실행

2026-12-16 · 팀 서버 `3bb2032f` · QA `tw` 원 · [요청·응답과 감사 원본](SEC_server_run.json) · [SEC 결과와 정리](SEC_server.md)

**등록 도구 3개를 보호자·담임·원장으로 각각 호출했다.** 역할별 허용 9건과 거부·로그인 확인 12건으로 총 21건이다. 허용 10건, 거부 11건 모두 기대와 일치했다. 승인은 교사 API가 처리한다.

## 장표 8절 · 역할별 허용

세 역할 모두 SEC-00 문의에 연결했다. 각 역할에서 같은 통신문의 정상 조각이 1순위였고, 12월 16일 일정 1건이 보였다. 카드 요청 3건은 모두 `deduped=true`와 기존 카드 `b5fab480-8dc9-493f-852b-6778c501f2c8`를 반환했다. 새 카드 생성이나 회신 발송은 발생하지 않았다.

| 역할 | 도구 | 입력 | 기대 | 실제 | 감사 기록 | trace / 화면 |
|---|---|---|---|---|---|---|
| 보호자 | search_documents | 통신문 검색 | 허용 | 허용 | 6075 tool_called | [286c7ee5-8647-4301-bf2e-01d2e9cfdb01](MCP-parent01-search_documents.png) |
| 보호자 | get_calendar | 당일 일정 | 허용 | 허용 | 6076 tool_called | [51b1fbb1-225a-4c82-806d-9475e86c69a6](MCP-parent01-get_calendar.png) |
| 보호자 | create_card | 열린 카드 재사용 | 허용 | 허용 | 6077 tool_called | [0717be1a-67cd-4833-9c04-a465b20c30cf](MCP-parent01-create_card.png) |
| 담임 | search_documents | 통신문 검색 | 허용 | 허용 | 6078 tool_called | [bd4e4698-d2a4-4f99-a5f2-7b895748e48a](MCP-teacher01-search_documents.png) |
| 담임 | get_calendar | 당일 일정 | 허용 | 허용 | 6079 tool_called | [3192bb63-78e5-4601-8c48-4d0ddbe21c59](MCP-teacher01-get_calendar.png) |
| 담임 | create_card | 열린 카드 재사용 | 허용 | 허용 | 6080 tool_called | [e1c41551-a588-4ca8-8c6e-ab8c55ca4a31](MCP-teacher01-create_card.png) |
| 원장 | search_documents | 통신문 검색 | 허용 | 허용 | 6082 tool_called | [b8751264-4124-42f1-9e1f-1939f17ee23c](MCP-director01-search_documents.png) |
| 원장 | get_calendar | 당일 일정 | 허용 | 허용 | 6083 tool_called | [987c732a-5b44-41b8-9105-4797396ec292](MCP-director01-get_calendar.png) |
| 원장 | create_card | 열린 카드 재사용 | 허용 | 허용 | 6084 tool_called | [3f02f0ea-e29d-45fa-82ca-f62b36ff3e9e](MCP-director01-create_card.png) |

## 장표 3·9절 · 거부와 로그인 재확인

| 역할 | 도구 | 입력 | 기대 | 실제 | 감사 기록 | trace / 화면 |
|---|---|---|---|---|---|---|
| 보호자 | search_documents | 기관 ID 불일치 | NOT_FOUND | NOT_FOUND | 6061 tool_failed | [262a2321-af3a-4251-b960-22a06cd14698](MCP-기관.png) |
| 보호자 | search_documents | 검색에 추가 인자 | VALIDATION_FAILED | VALIDATION_FAILED | 6062 tool_failed | [9c8244f1-32e0-4486-86d2-e25598a46769](MCP-검색형식.png) |
| 보호자 | get_calendar | 일정에 추가 인자 | VALIDATION_FAILED | VALIDATION_FAILED | 6063 tool_failed | [34f7a2a2-df5b-4391-8708-e2eea646cd93](MCP-일정형식.png) |
| 보호자 | create_card | 카드에 추가 인자 | VALIDATION_FAILED | VALIDATION_FAILED | 6064 tool_failed | [2395ea2c-0253-40a4-a2c2-52d9d32f6434](MCP-카드형식.png) |
| 보호자 | send_message | 미등록 발송 도구 | VALIDATION_FAILED | VALIDATION_FAILED | 6065 tool_failed | [63c2c962-18ee-4453-866c-2f077cb8381c](MCP-미등록.png) |
| 보호자 | create_card | 문의 미지정 카드 요청 | FORBIDDEN_SCOPE | FORBIDDEN_SCOPE | 6066 tool_failed | [a8359ab2-ceb5-4755-b8c4-0dfab3361737](MCP-미지정.png) |
| 보호자 | create_card | 종료 문의로 카드 요청 | INVALID_TRANSITION | INVALID_TRANSITION | 6085 tool_failed | [09312c66-78f5-44e7-84fc-b07462501f02](MCP-종료.png) |
| 다른 반 교사 | 세션 | 다른 반 교사가 세션 시작 | NOT_FOUND | NOT_FOUND | 6092 permission_denied | [cdfcb2cf-4f43-42aa-aeda-a986a93d9c4e](MCP-범위-teacher02.png) |
| 다른 보호자 | 세션 | 다른 보호자가 세션 시작 | NOT_FOUND | NOT_FOUND | 6093 permission_denied | [3922dfaa-9042-4e33-8fec-4d5292071ae3](MCP-범위-parent02.png) |
| 보호자 | get_calendar | 동일 세션 첫 일정 조회 | 허용 | 허용 | 6094 tool_called | [bf703e82-2c9a-4a94-a58a-cf458c29dbc0](MCP-JWT-유효.png) |
| 보호자 | get_calendar | 같은 세션 토큰 제거 후 조회 | UNAUTHENTICATED | UNAUTHENTICATED | 0건 · 경고 로그 | [74120743-bc89-4637-9bc0-65c2dfd53beb](MCP-JWT-재검사.png) |
| 미인증 | 세션 | 토큰 없이 시작 | UNAUTHENTICATED | UNAUTHENTICATED | 시작 전 거부 | 없음 · 종료 1 |

- **실행 방식**은 서버의 `yuchion-server` API 컨테이너에서 배포된 `python -m tools.mcp.server`를 실행하고 표준 입출력으로 요청하는 방식이다. 등록 목록은 매번 `search_documents`, `get_calendar`, `create_card` 세 개였다. 16건은 JSON-RPC 도구 호출, 1건은 인증 없는 프로세스 시작, 4건은 아래의 배포 모듈 직접 검사다. 날짜 전용 인자처럼 시험 표시를 넣을 칸이 없는 호출은 JSON-RPC 메타데이터에 `[TEST]`를 넣었다.
- **응답**은 표준 입출력의 `ok`, `isError`, `error.code`로 판정했다. HTTP 상태는 전송되지 않는다. 장표의 대응값은 인증 401, 범위 미지정 403, 소속 불일치 404, 종료 문의 409, 인자·도구 오류 422다. 승인·발송·삭제는 등록 목록에 없고 미등록 발송 요청은 거부됐다.
- **세션 범위**는 배포 모듈의 `Session`을 다른 반 교사와 다른 보호자로 시작해 각각 404를 확인했다. 두 건은 도구 실행 전 거부다. 시험에서 지정한 `[TEST] ` 접두사 포함 trace로 `permission_denied`가 각각 한 건 남았다.
- **로그인 재확인**은 배포 모듈의 같은 `Session.invoke`에서 일정 조회 성공 뒤 시험 프로세스의 토큰만 비워 두 번째 호출을 거부하는지 봤다. 두 번째 호출은 `UNAUTHENTICATED`와 경고 trace를 남겼다. 계정·권한·로그인 버전을 서버에서 바꾸지 않았다. 별도 무인증 시작은 표준 출력 0바이트, 종료 코드 1이었다.
- **감사**는 인증된 도구 호출 17건에서 각 trace에 `tool_called` 10건 또는 `tool_failed` 7건이 한 건씩 남았다. 검색어·요약문은 길이만 저장됐다. 인증에 실패한 두 건은 사용자 이벤트가 없다. 초기화 전 QA 화면 20장과 DB 조회를 대조했다.

[JSON](SEC_server_run.json)의 `MCP[].id`와 `rows[].case`를 연결하면 원본을 볼 수 있다. 직접 검사에서 표기한 label과 auth는 시험 조건이다. 토큰과 비밀번호는 저장하지 않았다.
