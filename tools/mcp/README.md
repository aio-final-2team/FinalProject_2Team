# 유치온 MCP 도구

원 자료 찾기·원 일정 보기·사람 카드 만들기를 앱과 같은 로그인 권한으로 외부 AI에서 불러요.

T44는 앱 안의 에이전트가 쓰는 기존 업무 함수를 MCP 도구로 연결해요. stdio로만 통신하고, 호출·오류는 `events`에 남겨요.

| 도구 | 하는 일 | 모델이 넣는 값 | 서버가 채우는 값 | 계약 위치 |
| --- | --- | --- | --- | --- |
| `search_documents` | 원 자료의 근거 조각을 찾아요 | `kindergarten_id`, `doc_type`, `query` | 로그인 기관·보호자 범위, 요청 반(지정 시), `top_k=5` | 계약표 4장·API 5.4 |
| `get_calendar` | 기간 안의 원 일정을 봐요 | `from`, `to`(YYYY-MM-DD) | 로그인 사용자의 기관·역할별 범위 | API 63번 |
| `create_card` | 담임이 확인할 카드를 만들고, 필요하면 원장 보고도 만들어요 | `request_type`, `topic_key`, `summary`(300자 이하), `urgency`, `escalate_to_director` | 요청 ID, 담임·원장, 카드 종류·상태 | 계약표 4장·API 5.4·5.5 |

레포 루트에서 API 의존성을 설치한 Python으로 실행해요. `apps/api/requirements.txt`의 `mcp==2.3.0`을 사용해요.

```bash
DATA_BACKEND=mock YUCHION_MCP_TOKEN=... python -m tools.mcp.server
docker compose exec -T -e YUCHION_MCP_TOKEN=... api python -m tools.mcp.server
```

앱에서 로그인할 때 쓰는 `POST /api/v1/auth/login`에 `{"login_id":"...","password":"..."}`를 보내고, 응답의 `access_token`을 `YUCHION_MCP_TOKEN`에 넣어요. 토큰을 명령 인자로 넘기지 말고 환경변수로 전달해요.

`YUCHION_MCP_TOKEN`을 export한 셸에서 Claude Code를 시작하고 레포 루트에서 등록해요. 아래 예시는 현재 셸의 환경변수를 실행할 서버에 그대로 전달해요. 토큰 값을 등록 명령에 적지 않아요.

```bash
claude mcp add --transport stdio yuchion -- env DATA_BACKEND=mock python -m tools.mcp.server
```

서버를 실행하는 환경에 `YUCHION_MCP_REQUEST_ID`도 넣으면 학부모 요청 하나에 묶인 세션이 돼요. 그 요청을 볼 수 있는 학부모 본인이나 담당 교직원만 시작할 수 있어요. 검색은 그 요청의 반으로 좁혀지고, `create_card`는 이 세션에서만 실행돼요. 범위를 지정하지 않고 부르면 `FORBIDDEN_SCOPE`가 나와요.

담임 카드는 `pending`(담임이 없으면 `unassigned`), 요청은 `awaiting_review`가 돼요. `escalate_to_director=true`면 담임 카드 다음에 원장 보고 카드도 만들고 요청을 `escalated`로 바꿔요. 원에 원장이 없으면 앱 안의 인계 흐름처럼 담임 카드만 만들어요. 열린 카드가 있으면 기존 ID를 돌려줘요. 학부모에게 보내는 일은 담임의 카드 결정 API에서 해요.

도구를 부를 때마다 토큰을 다시 확인해요. 로그아웃·비밀번호 변경·만료로 토큰이 무효가 되면 다시 로그인한 토큰으로 세션을 시작해요. 성공은 `ok/data/trace_id`, 실패는 `ok/error` JSON 텍스트와 MCP `isError=true`로 받아요. `SAVE_FAILED`·`UPSTREAM_UNAVAILABLE`만 다시 시도할 수 있어요.

호출 이력은 아래 SQL로 봐요. `detail`에는 도구·인자·걸린 시간·`trace_id`가 있고, 카드의 요약 글과 검색어는 원문 대신 길이(`summary_len`·`query_len`)만 남겨요.

```sql
SELECT created_at,actor_id,request_id,card_id,action,detail FROM events WHERE agent_name='mcp' ORDER BY created_at DESC LIMIT 20;
```
