# apps/api/migrations

태웅 담당 T19 마이그레이션이에요. SQLAlchemy 2.0 Core·psycopg 3·Alembic을 써요. 표 정의는 SQL에만 두고 ORM 모델은 만들지 않아요.

`sql/0001_initial.sql`은 `Docs/Step2/db_schema_draft.sql` v0.7의 적용본이에요. 머리 주석만 바꿨어요. 초기 적용은 표 27개·뷰 2개·트리거 2개·FK 57개·컬럼 266개를 만들어요. 0002는 아이별 메모 `daily_note_inputs.child_memos`와 배열 CHECK를 더해요. 0003은 AI 초안 ai_original·아이별 events.daily_note_id와 알림장 이력 네 종류를 더해요. 0004는 민원 회신 후 받은함 분류를 맞춰요. 0005는 알림 다음 발송 시각을 더해요. 0006은 요청 재전달 이력 agent_requeued를 허용해요. 0007은 상담 지연 시각·종료/대체 시간 알림과 이력을 더해요. 0008은 T46 초안 접수·확인 알림 두 종류를 더해요. 0009는 상담 지연의 당일·3시간 상한을 더해요. 0010은 [제안] T54 피드·사진 메타데이터 표 세 개와 children.photo_scope·이력 네 종류를 더해요. T56은 0023 상담 방식·화상 방과 0024 비공개 상담 기록, T60은 0025 동네 공개·0026 성장 영상·0027 좋아요와 댓글을 더해요. T50은 0028 사진 정리·얼굴 확인을 더하고 children.photo_scope를 없애요. T59는 0029 반 모임·0030 읽음·0031 통학버스를 더해요. 0032는 계정·가입, 0033은 알림장 활동 묶음을 추가하고 0034는 삭제된 자료를 정리해요.

0034 기준 표 56개·뷰 2개·트리거 2개·FK 124개·컬럼 517개예요. 0035(퇴소 시각·원 삭제 이력) → 0036(배정·보류) → 0037(검토·행사 점검) 순서예요. 0037 당시에는 표 61개·뷰 2개·트리거 2개·FK 137개·컬럼 582개였어요. 0038 상담 대본·0044 정정 후보·0039 기록·0040 요청 감사·0041 기억 감사·0046 상담 감사·0047 검토 이력 다음으로 얼굴 등록 0049를 적용해요. 설계 DDL v0.45는 표 66개·뷰 2개·트리거 4개·FK 149개·컬럼 648개예요. Alembic 관리 표와 확장 객체는 이 수에서 빼요.

0050은 `children.display_name`·`children.birth_date`·`users.display_name`·`accounts.display_name`의 기존 행을 암호화하고 생일을 date에서 text로 바꿔요. `PII_KEYS`·`PII_ACTIVE_KEY`·`PII_INDEX_KEY`가 없으면 빈 DB에서도 실패해요. `downgrade 0049`은 같은 키로 복호화해 이름과 date 생일을 복원해요. 화면의 이름·생일 타입은 그대로예요.

0051은 계정 전화·카카오 ID와 휴대폰 확인·초대의 전화를 암호화하고 컬럼별 blind index 네 개를 채워요. UNIQUE 제약 이름은 유지하고 검색 대상만 index 컬럼으로 옮겨요. 전화는 하이픈을 제거해 비교하고 카카오 ID는 대소문자를 구분해요. `downgrade 0050`은 키로 원문을 복원하고 검색 컬럼·제약을 원래대로 되돌려요. 빈 DB도 키가 필요해요.

0052는 미등록 인계자 알림의 중복키를 원문 대신 요청 ID·이름·관계의 HMAC으로 바꿔요. 기존 UNIQUE와 중복 판정은 유지해요. `downgrade 0051`은 당시 인계 이벤트에서 원본을 찾아 복원하며, 키나 원본 이력이 없으면 전체 트랜잭션을 취소해요. 다른 종류의 알림 키는 유지해요.

키 회전은 앱 쓰기를 멈추고 `python -m app.maintenance.pii_rotate`로 실행해요. `--reindex`는 검색값도 다시 계산해요. 검색키까지 바꿀 때는 `--previous-index-key-file`로 권한 600인 이전 검색키(base64) 파일을 전달해요. 회전 완료·검증 전까지 옛 암호화 키를 보존해요. DB 바이트는 이 도구, 미디어 파일은 별도 E3 도구 `pii_media rotate`가 맡아요.

0036·0037은 기존 행을 복사하거나 갱신하지 않아요. 0037에서 상담 기록의 원을 함께 확인할 수 있도록 `consultation_notes(id, org_id)`에 유일키를 더해요. `downgrade 0036`은 행사 점검·검토와 이 유일키를, 이어서 `downgrade 0035`는 보류·배정을 지워요. 다시 올려도 새 표의 데이터는 복구되지 않아요.

## 마이그레이션 사슬

현재 단일 사슬은 `0001 → … → 0031 → 0032 → 0033 → 0034 → 0035 → 0036 → 0037 → 0038 → 0044 → 0039 → 0040 → 0041 → 0046 → 0047 → 0049`예요. 번호 사이를 추측해서 채우지 않고 각 파일의 `down_revision`을 따라요.

배정·검토·감사 사슬의 머리 0047 뒤에 얼굴 등록 0049가 이어져요. 0044는 0038과 0039 사이에 있으며, 0047 번호는 그대로예요.

| revision | down_revision | 바뀌는 것 |
|---|---|---|
| 0032 | 0031 | 가입·계정·초대·원 명부와 관련 제약·이력을 더해요. |
| 0033 | 0032 | 알림장 활동 배열과 활동 제안 이력을 더해요. |
| 0034 | 0033 | 이미 지운 본문·사진 연결과 미확정 얼굴 특징값을 정리해요. |
| 0035 | 0034 | 퇴소 시각·원 삭제 장부·아이 기록 삭제 이력을 더해요. |
| 0036 | 0035 | 배정·보류를 더해요. |
| 0037 | 0036 | 검토·행사 점검과 상담 기록의 원별 유일키를 더해요. |
| 0038 | 0037 | 상담 대본의 배정 참조와 삭제 규칙을 더해요. |
| 0044 | 0038 | 비공개 알림장 정정 후보를 더해요. |
| 0039 | 0044 | 호출·접근·발송본·평가 기록을 더해요. |
| 0040 | 0039 | 요청 감사 이력과 위험 칸을 맞춰요. |
| 0041 | 0040 | 기억 감사 이력을 더해요. |
| 0046 | 0041 | 상담 감사 이력과 행사 점검 해결자를 더해요. |
| 0047 | 0046 | 배정 회수·검토 재초안 이력을 더해요. |
| 0049 (head) | 0047 | 갤러리 source에 enrollment, 등록 상태 조회 인덱스, 동의 철회·보호자 연결 삭제 트리거를 더해요. |

0049에서 `0047`로 내리면 보호자 등록분만 지우고 source 제약을 `profile·side·confirmed`로 되돌려요. 등록 조회 인덱스·동의 철회와 연결 삭제 트리거·함수도 지우며 기존 교사 갤러리는 유지해요. 다시 올려도 지운 등록분은 복원하지 않아요. 새 표·열은 없어요.

저장소 루트에서 실행해요. `DATABASE_URL`은 **앱 전용 DB** 주소를 넣어요. 중앙 automation DB에서는 실행하지 않아요.

```bash
uv pip install --python .venv/bin/python -r apps/api/requirements-dev.txt
export PATH="$PWD/.venv/bin:$PATH"
export DATABASE_URL='postgresql+psycopg://계정:비밀번호@localhost:앱전용포트/앱DB'
python -m alembic -c apps/api/alembic.ini upgrade head
PYTHONPATH=apps/api python -m db.seeds.demo
```

시드는 모의 API와 같은 UUID·로그인 ID·`demo1234`를 씁니다. 가상 원 1개, 2026학년도 반 2개, 계정 21개, 아이 21명(만 4세 별빛반 20명·만 5세 햇님반 1명), 보호자 연결 19개, 담임 배정 2개, 상담실 1개예요. 반·교사 표시 이름은 develop의 모의 시드와 같아요. 별빛반의 새 아이 18명은 PR #262 `roster_c4.json`의 이름·순서로 `C4-NN` → `demo_id("54NN")`을 써요. PR #269 `guardian_requests.json`의 요청 20개는 접수 시각·본문을 그대로 옮겨요. 요청이 있는 16명에게 `demo_id("44NN")`·`parent-c4-NN` 보호자를 연결해요. 관계는 원본 값을 쓰되, C4-15만 GR-04의 mother·GR-16의 father가 달라 먼저 나온 mother를 유지해요. 전체 요청은 기존 두 개를 합쳐 22개이고 자료·조각은 각각 3개예요. 비밀번호는 argon2id 해시로 저장합니다. `ON CONFLICT DO NOTHING`이라 다시 실행해도 기존 행·해시·토큰 판·요청 접수 시각을 덮어쓰지 않습니다. 카드는 채우지 않아요.

Compose의 DB 모드는 엔트리포인트가 설정 검사 → `alembic upgrade head` → 시드 → uvicorn을 실행해요. 이미지에 Alembic 설정·마이그레이션·시드를 함께 넣어요. mock 모드는 DB 초기화를 건너뛰어요. DB 로그인·권한·알림장은 연결됐고, 나머지 진행표는 `apps/api/README.md`를 봐요. 초기화는 API 프로세스 하나에서만 실행해요.

## 새 마이그레이션을 더할 때

공유 DB에 이미 적용한 마이그레이션은 고치지 않아요. 바꿀 표·컬럼이 생기면 다음 번호의 revision에 ALTER를 더하고 되돌리는 SQL도 함께 써요. ORM 자동 생성은 쓰지 않아요. 다음 revision 번호는 관리자에게 배정받아요. 공유 작업에서는 예약한 번호와 down_revision을 담당자와 먼저 맞춰요.

```bash
python -m alembic -c apps/api/alembic.ini revision --rev-id NNNN -m '변경 이유'
# 새 versions 파일의 upgrade()·downgrade()를 작성한 뒤
python -m alembic -c apps/api/alembic.ini upgrade head
```

`Docs/Step2/db_schema_draft.sql`도 변경 후 모양으로 고치고 버전을 올려요. `DB_스키마_설계서.md`의 변경 이력에 한 줄을 더해요. 새 revision에서 바로 앞 번호로 내렸다 올리는 시험과 base까지 내렸다 올리는 시험을 함께 확인해요. SQL 작성은 `versions/0002_daily_note_child_memos.py` 구조를 참고해요.

`downgrade base`는 초기 적용이 만든 표·뷰·함수·확장을 모두 지웁니다. 데이터도 사라져요. `downgrade 0002`는 ai_original·알림장 연결 열과 새 이력 네 종류를 지워요. 기존 알림장 행은 남아요. 기존 행을 0003으로 올릴 때 ai_original은 그때 content로 채우므로, 적용 전 사라진 원본은 복원할 수 없어요. `downgrade 0001`은 추가로 아이별 메모 컬럼과 배열 CHECK만 지우고, 기존 입력의 다른 칸은 유지해요. 이때 저장한 메모는 사라지고 다시 0002로 올리면 `[]`로 채워요. 앱 전용 DB에서만 실행해요. 새 revision을 추가하면 up/down 시험의 revision·카탈로그 기대값도 그 변경에 맞춥니다.

## 시험

```bash
PATH="$PWD/.venv/bin:$PATH" python -m pytest -q
tools/test_db.sh
```

첫 명령은 기존 mock 시험과 전환 시험을 돌립니다. `TEST_DATABASE_URL`이 없으면 DB 시험을 건너뛰고, `-rs`를 붙이면 이유를 볼 수 있습니다. 두 번째 명령은 `pgvector/pgvector:pg16`을 빈 호스트 포트에 띄웁니다. 이름은 `yuchion-test-pg-<랜덤>`이며 성공·실패·인터럽트 뒤 자기가 만든 컨테이너만 지웁니다. Docker가 필요하고 로그의 각 줄에는 `[TEST]`가 붙습니다.

DB 시험은 upgrade → downgrade → upgrade의 카탈로그 수와 `pg_dump --schema-only`를 비교해요. pg_dump가 매번 만드는 `\restrict`·`\unrestrict` 보호 키만 비교에서 빼요. head와 설계 DDL v0.45의 스키마도 비교해요. 기존 0001 입력을 0002로 올릴 때 빈 배열이 채워지는지, 메모 배열 원문이 보존되는지, 배열이 아닌 JSON과 SQL NULL을 거부하는지, 0001로 되돌린 뒤 다시 올려도 다른 입력 칸이 같은지 확인해요. 시드 CLI 두 번 실행 뒤 모든 기본 행·비밀번호 해시와 모의 시드의 계정·반·아이 명단·보호자 연결이 같은지, 트랜잭션 커밋과 롤백도 확인해요. 인증·알림장 HTTP 시험은 mock·DB 두 모드로 돌아요. 새로 DB에 연결하는 영역도 같은 방식으로 더해요.

직접 전용 시험 DB를 쓸 때는 `TEST_DATABASE_URL`을 넣고 `python -m pytest -q -rs tests/integration/db`를 실행합니다. 이 시험은 스키마를 지우므로 데이터를 남길 DB를 쓰면 안 됩니다. 직접 실행에는 호스트의 호환 버전 `pg_dump`가 필요합니다. 로컬 기본 포트 5432는 시험 fixture가 거부합니다.

0005는 알림의 `next_attempt_at`을 더해요. 기존 알림도 적용 시각으로 채워요.
재시도 예약은 이 칸에 저장하고 최초 `deliver_after`·읽은 시각·발송 성공 시각은 유지해요.
0004로 내리면 다음 시도 시각만 사라지고 기존 알림 행은 남아요.

0006은 events.action CHECK에 agent_requeued를 더해요. 0005로 내리면 이 종류의 이력만 지우고 이전 CHECK를 복구해요. 요청·카드·다른 이력은 유지해요.

0007은 consultation_bookings.expected_end_at과 알림 종류 두 개·이력 두 개를 더해요. 기존 예약은 NULL이고 지연을 추측하지 않아요. 0006으로 내리면 이 기능의 새 알림·이력·시각만 지우고 예약과 기존 알림·이력은 남겨요. 다시 올려도 지연 시각은 복원되지 않아요.

0008을 0007로 내리면 care_requested·care_confirmed 알림만 지워요. 요청·확인/완료 이력·completed 알림은 남겨요. 다시 올려도 지운 알림은 복원하지 않아요.


0009는 상담 예상 종료에 당일(KST 예약 시작 날짜)·원래 종료 + 3시간 상한 CHECK를 더해요.
0008로 내려도 시각은 보존해요. 기존 상한 밖 값이 있으면 upgrade는 실패하므로
적용 전에 해당 예약을 확인하고 담임의 실제 예상 종료로 정리해요. 임의로 자르지 않아요.

0010은 기존 아이를 family로 채워요. 0009 왕복·기관 FK·공개 범위 CHECK와 재시드 보존을 시험해요. downgrade는 파일 볼륨을 정리하지 않아요.

0049는 보호자 연결을 지울 때 그 아이의 `enrollment`만 지워요. 다른 동의 보호자가 남아 있어도 탈퇴 전에 등록한 값이 남지 않으며 `profile`·`side`·`confirmed`는 이 트리거로 지우지 않아요.
