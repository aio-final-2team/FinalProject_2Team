# apps/api/app/modules/consultations

## 화상 접속(T56)

아래 HTTP 경로의 공통 접두사는 `/api/v1`이에요.
보호자는 상담을 신청할 때 `consult_mode: in_person | video`를 고를 수 있어요. 확정 방식은 담임이 확정 때 보낸
`mode`, 보호자가 고른 방식, 대면 순서로 정해요(`consultation_video.booking_mode`). 화상으로 확정하면 화상 방을 함께 만들어요.
확정 예약 담임은 시작 전까지 `PATCH /consultations/{booking_id}/mode`에
`mode: in_person | video`를 보내 방식을 바꿔요. 바뀔 때마다 신청 학부모에게 앱 안 알림을 저장해요.
일반 예약 응답에는 mode만 더하고 비밀 방 이름은 넣지 않아요.
`POST /consultations/{booking_id}/join`은 예약 담임 또는 요청 아이의 현재 보호자만 허용해요.
다른 참여자는 403과 거부 이력을, 다른 원·없는 예약은 404를 받아요.
접속은 확정된 화상 예약의 시작 10분 전부터 종료 30분 뒤까지 가능하고 양 끝 시각을 포함해요.
담임이 늦어짐을 알렸으면 예상 종료 30분 뒤까지예요. 입장권 만료와 "녹음 중" 표시도 같은 함수(`consultation_video.closes_at`)를 써요.
주소를 받은 요청자·시각을 consultation_joined 이력에 남겨요. 제공자 안 실제 입장을 확인하는 것은 아니에요.
시간 창 밖·대면·미확정 예약은 409예요.
VIDEO_PROVIDER 기본값 mock은 앱 안 모의 주소, jitsi는 `JITSI_URL`의 화상 방 주소를 줘요.
`JITSI_APP_ID`·`JITSI_APP_SECRET`을 넣으면 그 예약 참여자 전용 입장권이 주소에 붙어서,
우리 서버 Jitsi(`infra/jitsi/README.md`)는 입장권 없이는 못 들어와요. 대면으로 되돌리면 방 이름을 지우고 다음 전환 때 새로 만들어요.
공개 jitsi(meet.jit.si)는 방을 처음 여는 사람이 구글·깃허브 등으로 로그인해야 열리고(2023-08부터),
앱 화면 안에 넣으면(iframe) 5분 뒤 끊겨요. 화면은 받은 room_url을 새 탭으로 열어요. 담임이 먼저 들어가 로그인하면 학부모는 로그인 없이 들어와요.

## 상담 음성 기록(T56)

국외 전송은 가입 때 받는 AI 처리 확인과 처리방침 4절(#517)에 적혀 있어요.
예약 담임 본인만 아래 네 경로를 쓸 수 있어요. 같은 원 보호자·원장·다른 교사는
403과 거부 이력, 다른 원·없는 예약은 404예요. 일반 요청·예약 응답에 기록을 넣지 않아요.

| 경로 | 입력·응답 |
| --- | --- |
| `POST /consultations/{booking_id}/recording-status` | `{recording: true/false}`. 200 + `recording_started_at`. 두 참여자의 요청 상세에 "녹음 중"으로 보임. 켜기는 대면·화상 모두 화상 입장과 같은 시간(시작 10분 전부터)에만 되고, 끄기는 시간을 가리지 않음 |
| `POST /consultations/{booking_id}/recordings` | multipart `file`로 mp3·m4a·wav 음성 1개. 202 + pending 기록 |
| `GET /consultations/{booking_id}/note` | 200 + 현재 기록·분석 상태. 아직 기록이 없으면 404 |
| `PATCH /consultations/{booking_id}/note` | `{content, confirm:false}`로 draft 편집, confirm=true로 확정. 200 + 기록 |

업로드는 비어 있지 않은 25MiB 이하 mp3·m4a·wav만 받아요. 파일명·MIME 대신 첫 바이트를 보고,
파일 개수·형식·크기 오류는 422예요. 이전 `virtual` 칸은 무시해요. 현재 판의 필수 확인을 마치지 않으면 403 `CONSENT_REQUIRED`예요.
고정 자료·정답 대본은 [가상 상담 음성 안내](../../../../../data/fixtures/kg-demo-01/consult_audio/README.md)에 있어요.

저장·커밋 뒤 기존 BackgroundTasks 또는 Celery의 yuchion.consultation_note 작업에 ID를 넘겨요.
두 저장소는 같은 공통 규칙으로 pending → processing → draft/failed를 처리하고,
모델을 기다리는 동안 DB 트랜잭션·mock 잠금은 잡지 않아요. 같은 작업은 한 번만 실행해요.
failed 또는 마지막 변경 후 5분을 넘긴 pending/processing은 같은 POST로 재업로드해요.
새 ID로 바꿔 옛 작업의 늦은 결과를 무시하며, draft·confirmed의 재업로드는 409예요.

기본 CONSULTATION_ANALYZER=stub은 고정 음성 두 개의 sha256에 맞는 대본·요약만 반환해요. 다른 파일도 접수한 뒤 시험용 분석 단계에서 `failed`로 표시해요.
openai를 명시하면 LLM_MODEL_TRANSCRIBE(기본 gpt-4o-mini-transcribe)로 한국어를 받아쓰고,
mask_sensitive로 가린 글을 DOCUMENT 역할 모델로 한 번 요약해요.
공통 지침과 agents/prompts/consultations.md의 대화 밖 사실·대화 안 지시 금지 규칙을 써요.
받아쓰기·요약·구조 검사·작업 전달 실패는 failed와 재업로드 안내로 남겨요.
실제 모델 결과의 품질은 고정 대역 시험으로 확인한 범위에 포함되지 않아요.

content는 summary·parent_concerns[]·agreed_actions[{what,who,when}]·
sensitive_mentions[{kind:health/family/other,sentence}]·follow_up_date|null이에요.
AI에는 3~5줄 요약을 요청하지만, 구조에 맞는 요약은 줄 수가 달라도 비공개 초안으로 보존해요.
담임은 전체 content를 보내 수정해요. ai_original의 가린 받아쓰기·첫 요약도 보존해요.
health 표시는 화면에서 눈에 띄게 보여 줘야 해요. 학부모·원장에게 기록을 공개하는 경로는 없어요.

원본은 MEDIA_DIR 아래 consultations/에, mock은 mock/consultations/에 저장해요.
확정을 커밋한 뒤 원본을 지우고 audio_path를 비워요. 삭제 실패는 500이지만 확정·경로를 보존하므로
같은 content·confirm=true로 다시 요청해 삭제할 수 있어요. 최초 확인자·시각은 유지해요.
확정 내용을 다시 고치거나 업로드로 덮지는 못해요. 담임이 고치지 않은 초안에 음성을 또 올리면 새 음성만 받아써서
앞 대본에 이어 붙여요. 그동안 `ai_original.adding`(pending·processing)에 표시하고 API에는 status로만 보여요.
뒷부분에서 실패해도 앞 대본·요약은 남아요. 상태·본문 제약은 0024 consultation_notes에 있고,
방식·방 이름·접속 이력은 0023이에요. 상세 계약은 API 설계 문서 3.42~3.46을 봐요.

## 상담 준비

담임이 준비를 열면 화면이 `GET /staff/instructions/{source_id}/preparation`을 불러요. `source_id`는 예약 번호나 담임 지시 번호예요.
홈의 확인 창과 상담 화면(`Preparation.tsx`)이 같이 쓰고, 그 준비의 담임이 아니거나 준비가 없으면 404예요.

- `notes`: 보낸 알림장에서 이 아이에 대해 쓴 줄이에요. 지난 상담 다음 날부터 읽고, 지난 상담이 없거나 30일 안이면 학기 첫날(3월 1일·9월 1일)부터 읽어요. 관찰·투약·하원은 그대로 14일이에요.
- `changes`: AI가 `notes`에서 고른 달라진 모습과 근거 날짜예요. 자료에 없는 날짜를 댔거나 날짜가 하루뿐인 말은 버려요. 빈 목록은 찾지 못한 것, null은 AI가 답하지 못한 것이에요. AI가 읽는 데 몇십 초 걸릴 수 있어 화면은 `find=false`로 지난 알림장부터 받아요.

찾은 문장과 날짜는 그 담임만 보는 검토안(`agent_reviews.payload.changes`)에 두고, 원문은 두지 않아요. 알림장 글이 그대로면 저장한 것을 주고, 새로 보냈거나 고쳤으면 다시 찾아요.

## 상담 후보·확정

`slots.find_consult_slots`가 날짜 하루의 후보를 최대 세 개 계산해요.
근무 시간(`WORK_HOURS`) 안에서 30분씩 나누고 주말·공휴일, 담임의 `staff_busy_blocks`,
확정된 담임·상담실 예약, 다른 요청의 24시간 안 학부모 체크를 빼요.
상담실은 대면 상담끼리만 겹침을 봐요. 화상으로 신청한 요청은 상담실이 다 차도 후보가 나오고, 그 체크·예약은 상담실을 막지 않아요.
같은 시작 시각에는 활성 상담실 하나만 골라요. 끝 시각과 다음 시작 시각이 같으면 겹치지 않아요.

현재 요청 대역은 날짜 칸이 없는 HTTP 요청을 받아 내일부터 14일 안의 빠른 후보 세 개를 저장해요.
학부모가 `none_fit`을 보내면 이전 후보를 버리고 같은 요청에서 이미 제시한 시간을 빼서 다시 계산해요.
첫 후보는 상담 요청 글을, 다시 고를 때는 `preferred_times`를 희망으로 써요. 감독 모델이 켜져 있으면 작은 AI 호출 하나가
`{date_from, date_to, weekdays, part_of_day, after, before}`로 옮기고, 없거나 실패하면 명시 날짜·요일·다음 주·
오늘/내일/모레·시각/범위·오전/오후 정규식 대역을 써요. 겹치는 후보 우선·없으면 가까운 순으로 골라요. 희망이 없으면 빠른 순서를 쓰고
원문은 이력과 담임(없으면 원장) parent_message 알림에 남겨요. 재제안에도 마지막 희망을 써요.
후보가 없으면 빈 목록을 유지하고 다른 날짜를 묻게 해요. 시간을 만들어 넣지 않아요.
승인된 `slot_unavailable` 규칙의 JSON 객체에서 `after`·`before`가 HH:MM인 값만 읽고, `weekdays` 목록이 있으면 그 요일에만 적용해요.
다른 사유·잘못된 형식·제안 규칙은 무시해요. after는 근무 시작 기준 30분 칸으로 올려 맞춰요.
규칙 생성·담임 결정은 기억 모듈에 연결돼 있어요. 데모 시드는 별도 바쁜 일정 없이 시작해요.

시간 체크는 요청 → 카드 순서로 잠그고 지금 회차의 후보 1~3개만 받아요.
24시간이 지나고 요청이 awaiting_review이면 체크를 풀고 needs_info로 돌려 담임에게
`slot_hold_expired` 알림 행을 한 번 남겨요. 보류·원장 보고 중에는 건드리지 않아요.
보류 재개·원장 지시 뒤 만료를 검사해요. 원장 보고 중에는 지시 전에 확정하지 못해요.
`cards.book`은 카드 담당 교사·카드 판·학부모 체크를 확인한 뒤 `bookings.book_slot`을 불러요.
다른 반으로 재배정된 교사도 카드 담당이면 확정하고 원장은 대신 확정하지 못해요.
재배정은 살아 있는 후보의 시각·체크를 보존하고 teacher_id를 새 담당으로 맞춰요.
담임 없는 상담 생성은 원장 new_card, 후보가 있으면 학부모 체크를 허용해요.
최종 확정은 요청당 한 건 유니크와 담임·상담실 시간 배제 제약으로 지켜요.
충돌은 409 `SLOT_TAKEN`, 체크하지 않은 후보는 409 `SLOT_NOT_CHOSEN`이에요.
체크할 때도 다른 요청의 확정 예약·24시간 안 체크와 담임 또는 상담실이 겹치면 거부해요.
체크·확정은 담임 → 상담실 순으로 같은 자문 잠금을 잡고, 여러 ID는 정렬해요.
확정 충돌·배제 제약 충돌·예약 INSERT 교착은 충돌 후보만 discarded로 바꾸고 재제안해요.
화상 신청을 대면으로 확정하려는데 상담실이 찼거나 다른 보호자가 대면으로 확보해 둔 때는 409만 돌려주고 체크를 그대로 둬요.
다른 후보·체크는 보존하며, 재체크 때 살아 있는 이전 후보도 고를 수 있어요.
요청 needs_info·학부모 알림·slot_conflict_reproposed를 저장한 뒤 409 SLOT_TAKEN을 돌려요.
예약 INSERT는 savepoint로 감싸고 승인 없이 카드 판만 올려요. 알림 실패는 재제안도 롤백해요.
상담 dismiss는 chosen_by_parent를 discarded로 풀어요.
원장은 상담 보고 카드만 acknowledge(approvals 0014·report_acknowledged)·hold·resume해요.
보고 보류의 자동 재개도 요청 상태·학부모 표시·알림을 바꾸지 않아요.
체크·확정 모두 이미 시작한 후보는 409 SLOT_PAST로 거부해요.
예약·승인·후보 상태·요청의 approved → sent_or_booked 이력·알림을 같은 트랜잭션에서 저장해요.
알림 저장까지 실패하면 모두 되돌려요. 실제 앱 안 발송은 워커에서 처리해요.

## 상담 종료·지연 알림(T48)

DB Beat가 1분마다 시작이 하루 이내인 확정 예약을 읽고 실제 알림 대상 예약만 잠가요.
종료 10분 전부터 종료 직전까지 담임과 신청 학부모에게 consultation_ending을 남겨요. 문구는 서로 달라요.
근무 시간 밖에도 생성·발송·재시도는 바로 해요. 종료 뒤에는 보내지 않아요.

[제안] v0.6 `POST /consultations/{booking_id}/delay`는 그 반의 예약 담임만 써요.
expected_end_at을 받아 report_delay로 저장하고 알림을 점검해요. mock도 HTTP로 시연해요.
시작한 상담이고 현재·원래 종료보다 뒤, 원래 종료 + 3시간 이내·같은 KST 날짜여야 해요.
0009 CHECK도 같은 상한을 지켜요. 응답 booking과 affected_bookings는 기록된 예약과
영향받은 뒤 확정 예약 수예요. 발송 완료 수가 아니에요. 실제 종료 입력·화면은 후속이에요.

명시된 지연이 같은 기관·담임 또는 상담실을 쓰는 뒤 예약에 겹치면
그 예약의 담임·신청 학부모에게 consultation_delayed를 남겨요. 앞 학부모·아이 정보는 알리지 않아요.
늦어진 상담의 신청 학부모에게도 "상담이 조금 길어져요"를 같은 종류로 한 번 남겨요.
요청 상세의 expected_start_at은 이 판정(`consultation_alerts.expected_start`)을 그대로 써요.
예상 종료 이후 14일 안의 빈 시간 세 개를 일정·승인 규칙으로 계산해요.
빈 시간이 없으면 다른 날짜를 안내해요. 제안은 예약·체크를 저장하지 않아요.
대체 시간을 받는 예약 변경·취소 경로는 후속 계약이에요.

키에 종료 알림의 예상 종료·지연 알림의 until을 넣어 같은 값은 한 번만 보내요.
지연이 바뀌면 대체 시간을 다시 계산하고 종료 알림도 새 시각에 보내요.
옛 pending은 held로 돌려요. 보낸 알림은 그대로 두고 consultation_reminded에
outcome=superseded·notification_id를 한 번 남겨요. 새 이력에는 until·제안 시각을 남겨요.
발송·재시도도 현재 알림 키와 예약 상태를 검사해요. 발송 기록만 held, 목록 노출은 유지해요.
대체 시간 알림의 교직원 근무 시간 연기는 유지하고 종료 뒤로 미뤄지면 만들지 않아요.

점검과 지연 수정은 같은 자문 잠금으로 직렬화해요. 지연 수정·체크·확정은
요청 → 담임 → 상담실 → 예약 순서로 잠가요. 후보·체크·확정은 연장 구간까지 충돌을 검사해요.
DB 배제 제약 자체는 원래 period를 유지해요. 지연은 기존 뒤 예약과 겹칠 수 있어요.

mock의 대체 후보는 기존 대역처럼 평일 15·16시예요. DB는 근무 시간·수업/회의·예약·체크·승인 규칙을 적용해요.
mock 첫 후보·재제안도 승인된 `slot_unavailable` 규칙의 시간 조건을 같은 함수로 적용해요.
mock 메모리는 프로세스 간 공유하지 않아 Beat는 DB 워커 모드에서만 실행해요.
