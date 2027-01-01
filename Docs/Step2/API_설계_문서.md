# 유치온 API 설계 문서 (T13)

보호자 돌봄 메모는 다음에도 같은 설명을 반복하지 않도록 돕는 맞춤 정보예요. 확인 전에는 작성·검사 입력에 쓰지 않고, 확인 뒤에도 사실 근거와 분리해요.

| 항목 | 내용 |
| --- | --- |
| 작업 | T13 API 설계 문서(FastAPI·Function Calling 도구 계약)·모의 API (#170) |
| 작성 · 검토 | 태웅 · 인혜 |
| 계약을 쓰는 쪽 | 화면 T12·T32(성주), 알림장 그래프 T32(프롬프트 검토 영민), 요청 처리 에이전트·자료·근거 검색 T29·T20·T33(영민) |
| 판 | v0.22.76 · 2027-01-01 (판마다 바뀐 내용은 맨 끝 변경 이력 참고. 계약을 바꾸면 예시·모의 응답·시험도 함께 고친다) |
| 2차 검토 링크 | `develop` 브랜치의 [API 설계 문서](https://github.com/aio-final-2team/FinalProject_2Team/blob/develop/Docs/Step2/API_설계_문서.md). 기존 API 상태(2장)는 develop `24258f2` 코드로 판정했고, 새 API 136은 알림장 사진 0033의 로컬 mock·DB 시험으로, 137은 로그인 유지 로컬 mock·DB 시험으로 확인했다. develop 커밋은 기존 상태 칸의 기준이고, 시연에 쓰는 커밋은 다음 줄에 따로 적는다 |
| 시연 코드 기준 커밋 | 레포 [README](../../README.md#2차-검토-문서)의 '시연 코드 기준 커밋' 한 줄을 본다(11/24 밤 기준 develop `641591f`, 흐름 고치기 #338까지 팀 서버에 배포). 팀 서버를 다시 배포하면 README 그 한 줄만 고친다 |
| 함께 보는 문서 | 아래 기준 판 표의 문서들, T04 흐름·권한 명세 |

| 함께 맞춘 문서 | 기준 판 |
| --- | --- |
| [기획서](../Step1/기획서.md) | 11/23 develop 판(`8f45d51`, #319). 3장 기능 요구사항(FR)과 4장 비기능 요구사항(NFR)의 번호를 쓴다 |
| [입출력 계약표](입출력_계약표_초안.md) | v0.22 · 2026-11-30, T56 추가 부분은 팀 확인 전 |
| [DB 스키마 설계서](DB_스키마_설계서.md) | v0.66 · 2027-01-01, 0079까지 반영 |
| OpenAPI 생성물 `contracts/openapi.yaml` | 기본 모드 health 포함 176개를 담아요. `test_contract_matches_application`은 기본 모드와 대조해요. 팀 서버는 `AGENT_DESIGN=a`라 교직원 검토 3개가 더해 179개예요. 두 모드의 공개 경로 차이는 이 문서의 2027-01-01 경로 수 절을 보세요 |

**1차 검토 뒤 보완.** 1차 검토 뒤에 바뀐 내용과 그 내용을 지키는 시험을 표 하나에 모았다. 시험은 모두 시연 코드 기준 커밋에서 다시 돌려 통과했다. DB 시험과 공유 HTTP 시험은 `tools/test_db.sh`로, 계약 시험은 `tests/integration/api/test_openapi.py`로 돌렸다. 표의 시험 파일은 모두 `tests/integration/`(DB는 `db/`, HTTP는 `api/`) 아래에 있고, `api/` 시험 가운데 `test_openapi.py`를 뺀 나머지는 모의·시험 PG 두 모드에서 모두 돈다. 반영 커밋 칸에는 develop에 합쳐진 커밋을 적었다.

| 바뀐 내용 | 고친 절 | 지키는 시험(파일::함수) | 반영 커밋 |
| --- | --- | --- | --- |
| **접근 차단.** 지금 연결된 아이가 없는 보호자(퇴소 등)는 원 칸 피드에서도 목록·상세·앨범·사진 파일·글 올리기에 모두 403을 받는다. 다른 기관 사용자는 404를, 다른 반 보호자는 반 칸에서 403을 받는다 | [3.29](#329-제안-피드앨범) ⑤, DB 설계서 [4.4](DB_스키마_설계서.md#44-차단-시험) | `api/test_feed.py::test_org_lane_closes_for_guardian_without_linked_child`, `db/test_scope_cases.py::test_unlinked_guardian_loses_child_notes_requests_and_all_feed_photos`, `db/test_scope_cases.py::test_other_class_guardian_is_blocked_on_read_update_and_file`, `db/test_scope_cases.py::test_other_org_user_gets_404_for_document_and_feed_files_with_denial` | [`bf75f8f`](https://github.com/aio-final-2team/FinalProject_2Team/commit/bf75f8f)(코드), [`c80ee67`](https://github.com/aio-final-2team/FinalProject_2Team/commit/c80ee67)(문서) |
| **사진 정리.** 퇴소한 아이의 사진·태그·기억 정리, 파일 삭제가 실패해 남은 파일 정리, 백업 복원 뒤 지운 자료(글·댓글·기억·관찰 기록·퇴소·탈퇴)를 다시 지우는 일은 관리 작업으로 한다. API 계약은 바뀌지 않았다 | DB 설계서 [사진·기억의 보존과 삭제](DB_스키마_설계서.md#사진기억의-보존과-삭제) | `api/test_feed.py::test_disk_delete_failure_leaves_only_orphan_file_after_commit`, `db/test_maintenance.py::test_withdraw_dry_run_changes_nothing_then_apply_follows_four_steps`, `db/test_maintenance.py::test_sweep_lists_only_orphans_and_deletes_them_only_with_apply`, `db/test_backup_restore.py::test_dump_restore_revives_later_deletions_until_after_restore_applies_them` | [`bf75f8f`](https://github.com/aio-final-2team/FinalProject_2Team/commit/bf75f8f), [`1d2c228`](https://github.com/aio-final-2team/FinalProject_2Team/commit/1d2c228) |
| **초안 실패 뒤 처리 — 알림장.** 작업 전체가 실패하면 `draft_status = failed`와 `error`로 알리고, 아이 한 명만 실패하면 그 아이에게만 확인 항목 `draft_failed`를 단다. 어느 쪽이든 반 발송은 막힌다. 다시 만들기까지의 복구 이력은 DB 설계서 2.6에 있다 | [3.19.1](#3191-접수부터-결과-조회까지-한-번에-따라가기), [3.26](#326-알림장-다시-만들기--post-apiv1daily-notesdraftsinput_idregenerate), DB 설계서 [2.6](DB_스키마_설계서.md#26-알림장알림평가) | `api/test_daily_notes.py::test_failed_writer_job_is_queryable_without_partial_notes`, `db/test_daily_notes_runner.py::test_one_child_failure_keeps_other_children_and_blocks_batch`, `db/test_daily_note_recovery.py::test_timeout_then_regenerate_is_one_recovered_incident_with_times`, `db/test_daily_note_recovery.py::test_failed_retry_is_handed_off_then_partial_template_is_fallback` | [`c80ee67`](https://github.com/aio-final-2team/FinalProject_2Team/commit/c80ee67), [`bf75f8f`](https://github.com/aio-final-2team/FinalProject_2Team/commit/bf75f8f) |
| **초안 실패 뒤 처리 — 요청 처리 3분 마감.** 3분이 지나면 초안 없는 사람 카드로 넘기고(`ai_timeout`), 처리 중에 예외가 나면 `ai_failed`로 넘긴다. 코드 규칙으로 위험·주제를 다시 저장하고 유효한 담임에게 배정한다. 긴급·판단 필요면 원장 보고와 담임·원장 위험 알림도 남긴다. 모델 응답을 기다리는 동안에는 요청 행 잠금도 DB 연결도 잡지 않는다. 늦게 끝난 결과는 저장 직전에 다시 확인해서, 아무도 손대지 않은 빈 카드일 때만 채우고 그 밖에는 버린다 | [6.1](#61-타임아웃), [6.3](#63-202로-접수하는-작업의-상태-조회) | `db/test_request_lock_timeout.py::test_answer_models_run_outside_request_row_lock`, `db/test_request_lock_timeout.py::test_ai_timeout_hands_off_empty_card_then_fills_untouched_card_with_late_draft`, `db/test_request_lock_timeout.py::test_timeout_error_raised_by_agent_is_ai_failed` | [`ab58b7c`](https://github.com/aio-final-2team/FinalProject_2Team/commit/ab58b7c) |
| **초안 실패 뒤 처리 — 거절 뒤 재초안.** 담임이 회신 초안을 거절하면 새 회신 카드에는 초안 문장도 검사 결과도 없다. 그래서 그대로 승인하면 409가 나고, 담임이 직접 쓴 글(`edit_approve`)만 나간다 | [3.3](#33-카드-결정--post-apiv1cardscard_iddecisions) '결정마다 바뀌는 것' | `api/test_cards.py::test_reject_redraft_has_no_text_and_needs_teacher_text` | [`ab58b7c`](https://github.com/aio-final-2team/FinalProject_2Team/commit/ab58b7c) |
| 첫 시연 순서, API 목록의 상태 칸(DB 연결·모의만·제안. 보완 당시 52개, 지금 기본 API 175개(health 제외·QA 4개 포함)) | [2](#2-api-목록), [2.1](#21-첫-시연-흐름의-연결표와-실제-연결-범위) | `api/test_openapi.py::test_all_documented_endpoints_exist`(목록 행이 앱 경로와 같은지) | [`c80ee67`](https://github.com/aio-final-2team/FinalProject_2Team/commit/c80ee67) |
| 요청은 접수됐지만 인계 카드 저장에 실패한 경우 | [5.5.3](#553-사람-인계-카드--create_card), [6.7](#67-대표-사례-대조--화면apidb가-같은-상태로-보이는지) | `db/test_requests.py::test_agent_failure_preserves_request_and_hands_off_without_private_error`, `db/test_requests.py::test_sweep_exact_age_states_card_exclusion_and_concurrent_idempotency` | [`c80ee67`](https://github.com/aio-final-2team/FinalProject_2Team/commit/c80ee67) |
| 기획서·계약표·DB 설계서와 맞춘 기준 판, 생성물이 앱 계약과 같은지 | 위 기준 판 표 | `api/test_openapi.py::test_contract_matches_application` | [`c80ee67`](https://github.com/aio-final-2team/FinalProject_2Team/commit/c80ee67) |

**2차 검토 뒤 보완.** 기준은 `taewoong-fb020-2nd`의 이 PR 최종 HEAD다. 커밋 값은 `git rev-parse HEAD`로 확인하고, 병합 뒤 develop의 시연 커밋으로 맞춘다. 시험 수치의 날짜·범위·명령은 2.2와 DB 설계서 9.2에 적는다.

| 강사 의견 번호 | 바뀐 내용 | 고친 절 | 지키는 시험(또는 확인 기록) | 반영 커밋 |
| --- | --- | --- | --- | --- |
| API 1 | 실제 모델로 알림장 한 반을 담임 입력부터 학부모 수신까지 돌리고 커밋·모델·아이 수·시간·실패 수를 남긴다 | API 3.19.1 ④ 실제 모델 실측 | 팀 서버 2026-11-24 14:45 KST, `tools/rehearse_daily_note.py --remote-ok`(#320). 20명·초안 17초·실패 0 | 이 PR |
| API 2 | 접수·담당 배정 대기·담임 전달 표시를 나누고, 장애 결과는 자동 복구와 사람에게 넘김으로 나눈다 | API 3.2·6.3·6.7·6.8 | `api/test_requests.py::test_unassigned_request_label_changes_after_director_reassign`, `::test_received_request_label_before_agent_runs`, API 6.8의 기존 장애 시험 | 이 PR |
| API 3 | 실제 OpenAPI·목록·계약표·모의 응답을 같은 코드에서 대조하고 MVP·팀 확인 남음을 표시한다 | API 2장·2.2 | `api/test_openapi.py`와 API 2.2 대조표 | 이 PR |
| DB 1 | 백업 뒤 삭제·공개 제한을 재적용하고 공개 전에 목록·앨범·파일을 확인한다 | DB '복원 뒤 서비스 열기 전 확인' | `db/test_backup_restore.py::test_dump_restore_revives_later_deletions_until_after_restore_applies_them` | 이 PR |
| DB 2 | 검사를 통과한 아이별 초안만 복구 성공으로 세고, 사람에게 넘김·재시도 진입 실패를 따로 센다 | DB 2.6 'T58 복구 집계 기준' | `db/test_daily_note_recovery.py`의 현재 집계와 T58 기준 차이 기록, `daily_note_drafted` 저장 코드·0001/0003 DDL 확인 | 이 PR |
| DB 3 | 시험 수치마다 커밋·날짜·alembic 판·범위·명령을 붙이고 권한·마이그레이션을 다시 확인한다 | API 2.2, DB 4.4·6.2·9.2 | `db/test_scope.py`, `db/test_scope_cases.py`, `db/test_migrations.py`, `db/test_feed_migration.py`, `db/test_request_risk_types.py` | 이 PR |

이 문서는 유치온 기본 API 175개(health 제외·QA 4개 포함)(`/health` 제외, 메서드·전체 경로 쌍 기준)와 에이전트 도구 15개의 계약을 담는다. 1~6장은 강사님 'API 설계 문서 작성법'에 나온 '문서에 들어가는 여섯 가지'의 순서를 따르고, 7장에는 API 필드와 DB 컬럼의 대응을, 8장에는 설정값을 적었다. 필드·권한·오류는 입출력 계약표와 같아야 한다. 두 문서가 어긋나면 계약표를 먼저 고친 뒤 두 문서의 판을 함께 올린다. 구현(FastAPI의 `/docs`)과 달라졌을 때도 둘을 대조해 판을 올린다. 모의 API와 생성물 `contracts/openapi.yaml`도 이 문서와 함께 둔다. 모의 API를 쓰는 법과 데모 계정은 [모의 API 안내](../../contracts/mock_api/README.md)에 있다. 제목에 [제안]이 붙은 절은 팀이 아직 계약을 확인하지 않은 내용으로, 투약·귀가(3.27), 상담 지연 입력(3.28), 확정 상담 취소·다시 잡기(3.70), 피드·앨범(3.29), 보낸 알림장 정정(3.30), 필수 동의(3.31), 바쁜 시간(3.32), 하루 중 기록(3.33), 알림장 답장·준비물 확인(3.34), 원 일정(3.35), 개인 알림 시간(3.36), 교직원 AI 질문(3.37), 재배정할 선생님 목록(3.38), 아이 프로필·급식 참고 사진(3.41), 화상 접속·상담 음성 기록(3.42~3.46), 동네 공개(3.47), 성장 영상(3.48), 좋아요·댓글(3.49·3.50), 교사 사진과 얼굴 확인(3.51·3.52), 반 모임·놓친 얘기·통학버스(3.53~3.55), 회원가입·초대·카카오·탈퇴(3.56~3.64), 보호자 얼굴 등록(3.68), 상담 녹음 상태(3.69), 휴대폰 알림 기기(3.72)가 여기에 해당한다. [QA 전용] 알림장 다시 시험하기(3.39)와 사람별 QA 원 도구(3.40)는 QA 서버에서만 켠다. API별로 지금 어디까지 동작하는지는 2장 표의 상태 칸에 적었다.

**목차.** 1. 공통 정보와 인증 · 2. API 목록 · 3. 엔드포인트 상세 명세 · 4. 검증과 권한 규칙 · 5. Tool 정의와 호출 흐름 · 6. 실행 규칙 · 7. API 필드와 DB 컬럼 대응 · 8. 설정값 · 부록 A. 예시 ID · 부록 B. 강사 가이드 체크리스트 대조 · 변경 이력

## 1. 공통 정보와 인증

### 1.1 서버 주소와 자동 문서

| 항목 | 값 |
| --- | --- |
| 개발 서버 | `http://localhost:8000/api/v1` (`compose.yaml`의 `api` 서비스) |
| 배포 서버 | `https://<배포 도메인>/api/v1` (AWS EC2) |
| 자동 문서 | `http://localhost:8000/docs`, `http://localhost:8000/openapi.json`(버전 접두어 없이 앱 최상위 경로에 있음). 저장소에는 `/openapi.json`에서 뽑아낸 `contracts/openapi.yaml`을 생성물로 둔다 |
| 상태 확인 | `GET /health` (인증 없음, 버전 접두어 없음) |
| 모의 API | 기본 API 175개(health 제외·QA 4개 포함) 경로를 제공한다. 원 전체 초기화(72)는 404이며, 모의 업무 데이터는 다시 켜면 초기화된다. 실행 방법·계정·흐름은 [모의 API 안내](../../contracts/mock_api/README.md) 참고 |

### 1.2 인증

| 항목 | 내용 |
| --- | --- |
| 발급 | `POST /api/v1/auth/login`에 `login_id`·`password`를 보내면 소속 JWT(기본 12시간)를 발급한다. 휴대폰 로그인은 계정 토큰(1시간)도 주고 소속이 없으면 access_token=null이다. Supabase Auth는 쓰지 않는다(DB 설계서 5.1·5.2) |
| 전달 | `Authorization: Bearer <access_token>` 헤더로 보낸다. Android 앱과 웹이 같은 API를 쓰기 때문에 쿠키는 쓰지 않는다 |
| 검증 | 먼저 서명(`JWT_SECRET`), 만료, 토큰 판(`users.token_version`과 같은지), 소속 사용 여부(`users.is_active`)를 확인한다. 그다음 역할·기관·반을 기준으로 권한을 검사한다(4장) |
| 오류 | 401 `UNAUTHENTICATED`: 토큰이 없거나 만료됐거나, 서명이 틀렸거나, 토큰 판이 낮음 / 403 `FORBIDDEN_ROLE`: 누구인지는 확인됐지만 역할상 할 수 없는 일 / 404 `NOT_FOUND`: 다른 기관·다른 반의 자료(자료가 있다는 사실도 알리지 않음) |

소속 토큰에는 `sub`(소속 ID, users.id), `org`(기관 ID), `role`(`parent`·`teacher`·`director`), `ver`(토큰 판), `iat`(발급 시각), `exp`(만료)만 넣는다. 반 소속과 아이 관계는 토큰에 넣지 않고, 요청이 올 때마다 DB에서 확인한다. 그래야 소속이 바뀌어도 토큰을 다시 받지 않아도 된다.

계정 토큰은 `{sub:accounts.id,kind:"account",ver,iat,exp}`이며 1시간이에요. 번호 확인·카카오 연결은 각각 `kind=phone`·`kind=kakao_link`의 15분 토큰이에요. 계정 토큰은 소속 업무 API에서 401이고, 소속 전환·원 찾기·카카오 관리·탈퇴에는 계정과 연결된 소속 토큰도 쓸 수 있어요. 원 개설·초대 사용은 계정 토큰만 받아요. 시연 계정 로그인은 account_token=null을 유지해요.

로그인·소속 전환·연결된 카카오 로그인은 `refresh_token`·`refresh_expires_at`도 돌려줘요. 재발급 토큰은 기본 30일이며, `POST /api/v1/auth/refresh`로 새 출입·계정·재발급 토큰을 받으면 그때부터 다시 30일이에요.
화면은 출입 토큰이 401이면 `/auth/refresh`를 한 번 부르고 원래 요청을 다시 시도해요. 재발급도 401이면 저장한 토큰을 지우고 로그인 화면으로 보내요.
재발급 토큰은 앱을 껐다 켜도 남는 곳(웹 localStorage, 안드로이드 Preferences)에 둬요. 새 응답을 받을 때마다 교체하고, 앱을 다시 열 때도 이 토큰으로 세션을 복원해요.
로그아웃은 기기에 저장한 토큰만 지워요. 재발급 토큰은 한 번 쓰면 새 토큰으로 바뀌고(회전), 쓴 토큰을 60초 뒤에 다시 보내면 로그인 묶음이 끊겨요. 이어받은 토큰이 아직 안 쓰였다면 언제 다시 와도 같은 새 토큰을 내줘요. 탈퇴·관리자 비활성으로 토큰 판이 바뀌면 모든 기기의 재발급도 무효가 돼요(비밀번호 바꾸기 API는 아직 없어요).

### 1.3 공통 헤더

| 헤더 | 방향 | 내용 |
| --- | --- | --- |
| `Authorization` | 요청 | `Bearer <access_token>`. 공개 인증 경로(로그인·번호 확인·가입·카카오 인가/로그인)와 `/health`를 뺀 요청에 필수. 토큰 종류는 각 절을 따름 |
| `X-Request-ID` | 요청·응답 | 화면이 요청마다 만들어 보내고, 없으면 서버가 만든다. 서버는 이 값을 응답 헤더로 그대로 돌려주고, 오류의 `trace_id`, 도구 호출, 이력(`events.detail.trace_id`)에도 같은 값으로 남긴다 |
| `Content-Type` | 요청 | `application/json`. 자료와 피드 사진을 올릴 때는 `multipart/form-data` |

가이드 예시에서 추적 ID로 쓰는 `request_id`를 이 서비스에서는 `trace_id`라고 부른다. 이 서비스에서는 `request_id`가 이미 학부모 요청(`requests.id`)을 뜻하기 때문에, 추적 ID까지 같은 이름을 쓰면 둘이 헷갈린다.

### 1.4 공통 오류 형식

모든 API는 아래 한 가지 형식으로 오류를 돌려주며, 오류를 상태 코드 200에 담아 보내지 않는다.

```json
{
  "error": {
    "code": "CARD_VERSION_CONFLICT",
    "message": "다른 사람이 먼저 카드를 처리했어요. 새로고침해 주세요.",
    "trace_id": "6b0f1c2e-9a7d-4c1e-8f3a-2d5b7e9c1a40",
    "details": { "current_version": 3 }
  }
}
```

| HTTP | `code` | 언제 | 누가 검사 |
| --- | --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 | 인증 의존성 |
| 403 | `FORBIDDEN_ROLE` | 역할상 할 수 없는 일(학부모가 카드를 결정하거나 담임이 원장 보고 카드를 결정하는 경우) | 서버 권한 검사 |
| 403 | `FORBIDDEN` | 피드·앨범에서 칸 권한, 사진 범위 변경, 삭제, 숨김이 거부됨(3.29) | 서버 권한 검사 |
| 404 | `NOT_FOUND` | 자료가 없거나, 다른 기관·다른 반·남의 자료임 | 서버 범위 검사 |
| 409 | `CARD_VERSION_CONFLICT` | 화면이 본 카드 판이 현재 판과 다름(`details.current_version`) | 서버 |
| 409 | `ALREADY_DECIDED` | 같은 카드 판에 이미 결정이 있음 | 서버 + DB 유니크 |
| 409 | `INVALID_TRANSITION` | T04 전이 규칙에 없는 상태 변경(예: 회신 전에 처리 완료, 보류 상태가 아닌 카드를 재개) | 서버 |
| 409 | `REASON_REQUIRED` | 학부모가 확인하지 않은 민원을 이유 없이 처리 완료함 | 서버 + DB 트리거 |
| 409 | `SLOT_TAKEN` | 같은 상담실이나 같은 담임에게 겹치는 시간이 이미 확정됐거나, 다른 보호자가 체크 중 | 서버 + DB 배제 제약 |
| 409 | `SLOT_PAST` | 시작 시각이 현재 시각 이하인 후보를 체크하거나 확정함 | 서버 |
| 409 | `SLOT_NOT_CHOSEN` | 학부모가 체크하지 않은 후보로 확정함 | 서버 |
| 409 | `EVENT_CHANGED` | 화면이 본 뒤 원 일정이 바뀌었거나 없어짐(3.35). details.current에 지금 값(없어졌으면 null) | 서버 |
| 409 | `NOTE_BATCH_BLOCKED` | 반에 아직 확인하지 않은 알림장이 있음(`details.blocked[]`) | 서버 |
| 422 | `VALIDATION_FAILED` | 입력 형식·허용 값·길이가 맞지 않거나, 함께 와야 하는 칸끼리 어긋남(`details.fields[]`) | Pydantic |
| 403 | `CONSENT_REQUIRED` | [제안] 현재 약관 판의 필수 동의를 마치지 않고 지정 쓰기 경로를 호출함(3.31) | 서버 |
| 422 | `CONSENT_INCOMPLETE` | [제안] 필수 항목 누락, `details.missing_items[]` | 서버 |
| 422 | `ACTIVITY_UNCONFIRMED` | 확인하지 않은 활동 묶음: "확인 안 한 활동이 있어요. 확인하거나 빼 주세요."(3.19) | 서버 |
| 503 | `AI_UNAVAILABLE` | 사진 활동 글 제안 실패: "지금은 활동 글을 제안하지 못해요. 직접 적어 주세요."(3.65) | 서버 |
| 409 | `CONSENT_VERSION_MISMATCH` | [제안] 현재 약관 판과 다름, `details.terms_version`에 현재 판 | 서버 |
| 500 | `INTERNAL_ERROR` | 서버 내부 오류. 내부 내용은 응답에 넣지 않고 로그에만 남김 | — |
| 503 | `UPSTREAM_UNAVAILABLE` | 모델·외부 API 장애. 요청은 저장해 두고 나중에 다시 처리 | 서버 |

400은 쓰지 않는다. 필수 정보가 빠진 요청도 오류로 돌려보내지 않고, 정상 응답에 요청 상태 `needs_info`로 담는다. 투약은 교직원이 확인하므로, 빠진 정보를 `received` 상태에서 `missing_fields`로 표시한다(3.27).

FastAPI가 기본으로 내는 422 응답은 예외 처리기에서 위 형식으로 바꿔 돌려준다. `message`는 서버가 넣는 기본 한국어 문장이고, 화면에 띄울 문구는 화면이 `code`별로 따로 정한다.

### 1.5 공통 규칙

| 항목 | 규칙 |
| --- | --- |
| 경로 | 모두 `/api/v1`로 시작한다. 자원 이름은 복수 명사로 쓰고, 실행은 하위 경로에 `POST`로 보낸다(예: `/cards/{card_id}/decisions`). 경로에는 소문자와 하이픈만 쓴다 |
| 목록 | `?page=1&size=20&sort=-created_at` → `{ "items": [...], "total": 37, "page": 1, "size": 20 }`. `size`는 기본 20, 최대 100 |
| 시각 | ISO 8601 형식에 한국 시간 오프셋을 붙인다(`2026-12-01T15:00:00+09:00`). 날짜만 쓸 때는 `YYYY-MM-DD` |
| ID | DB 설계서 2.0의 ID 형식 표를 따른다. 기관·반·계정·아이·요청·카드·문서·상담실·상담 예약·자동 규칙·원에 남은 답·알림장은 UUID 문자열이고, 대화 메시지·문서 조각·결정 기록·이력·상담 후보(`slot_id`)·알림은 정수다 |
| 시간 구간 | DB의 `tstzrange`는 API에서 `{ "start": "...", "end": "..." }`로 주고받는다 |
| 성공 코드 | 조회 200 · AI 처리 접수 202 · 그 밖의 생성 201 · 결정·확정 같은 실행 200 · 삭제 204 |

## 2. API 목록

첫 시연은 알림장 흐름으로 고정한다. 담임이 반 활동과 아이별 메모를 입력하면 AI가 초안을 만들고, 담임이 이를 확인·수정한 뒤 반 전체에 보낸다(기획서 2.3, 결정 D02). 이때 화면은 로그인·내 정보(3.8), 반 아이 목록(3.24), 초안 만들기·진행 상태(3.19), 알림장 보기(3.20), 고치기·확인(3.21), 반 알림장 보내기(3.6) 순서로 API를 부른다. 초안을 만들지 못했거나 다시 써야 하면 다시 만들기(3.26)를 부른다. 알림장을 보내면 학부모는 알림 목록(3.11)에서 `note_sent` 알림을 받고, 알림장 보기(3.20)에서 자기 아이 알림장을 연다.

아래 표에 기본 API 175개(health 제외·QA 4개 포함)(`/health` 제외, 메서드·전체 경로 쌍 기준)를 모았다. 인증·역할 열의 '자기 것'·'우리 반'은 4.2의 범위 규칙을 뜻한다. 상세 열에는 각 API를 자세히 설명한 3장의 절 번호를 적었다. 기존 49개 상태 칸은 develop 코드를 DB 모드(`DATA_BACKEND=db`)로 띄워 호출한 기록이며, 취소·수정 2개는 임시 DB 공용 HTTP 시험으로 확인한다.

| 상태 | 뜻 | 개수 |
| --- | --- | --- |
| DB 연결 | DB 모드에서 표를 읽고 써요. DB 전용 경로의 모의 모드 응답은 상세 절을 따라요 | 52 |
| 모의만 | 모의 API에만 있고, DB 모드에서는 501 `NOT_IMPLEMENTED`를 돌려준다 | 0 |
| 제안 | 모의·DB 구현 범위는 상세 절을 따르며, 계약을 팀이 확인하기 전이다(QA 전용 포함, A 전용 3개는 별도) | 123 |

설계서를 실제 동작으로 잇는 단계는 네 가지다(A 화면 계약·B 저장·C 외부 연동·D 모델). 'DB 연결'은 이 가운데 B 저장 경로가 구현돼 있다는 뜻이에요. 화면과 모델까지 실제로 동작하는지는 첫 시연 흐름을 기준으로 2.1에 따로 적었다. 지금 '모의만' 상태인 API는 없다. 자료 올리기(27)와 자료 상세(29)도 DB에 연결돼 있다. 기존 '제안' 세 절은 모두 기획서의 최종(반드시) 범위에 들어 있지만, 12/08 MVP에는 들어 있지 않다. 아래 표에 기존 세 절과 필수 동의 절의 상태를 적었다.

| 절 | 기획서 요구사항 | MVP(12/08) | 팀 확정 | 구현 |
| --- | --- | --- | --- | --- |
| 3.27 투약·귀가(API 34~36·50~51) | FR-16·AC-09, 최종·중요 | 들어 있지 않음 | 기능은 기획서 2.2에서 확정했고, API 계약은 팀 확인 전이다 | 모의·DB 모두 구현 |
| 3.28 상담 지연 입력(API 37) | FR-17, 최종·중요 | 들어 있지 않음 | 위와 같음 | 모의·DB 모두 구현. 예약 변경과 실제 종료 입력은 후속 |
| 3.29 피드·앨범(API 38~47) | FR-22·AC-06, 최종·중요 | 들어 있지 않음 | 위와 같음 | 모의·DB 모두 구현. DB는 마이그레이션 0010이 필요하다 |
| 3.31 [제안] 필수 동의(API 53~55) | 로그인한 사람의 역할별 전 항목 필수 동의 | 화면 연결 후 확인 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 0016 필요 |
| 3.33 [제안] 하루 중 기록(API 56~58) | FR-10 아이별 관찰과 알림장 메모 | 화면 연결 후 확인 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 0018 필요 |
| 3.32 [제안] 바쁜 시간(API 59~61) | FR-05 상담 후보의 시간 충돌 방지 | 상담 예약의 일정 관리 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 기존 표 사용 |
| 3.34 [제안] 알림장 답장·준비물 확인(API 62·68) | FR-14 학부모 홈 | 최종·중요 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 0019 필요 |
| 3.38 [제안] 재배정할 선생님 목록(API 70) | FR-09·FR-19 원장 재배정 | 화면 연결 후 확인 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 기존 표 사용 |
| 3.39 [QA 전용] 알림장 다시 시험하기(API 71) | QA 반복 시험 도구 | QA 서버 전용 | 운영 사용 금지 | 모의·DB 구현 |
| 3.40 [QA 전용] 사람별 QA 원(API 72~74) | 독립된 QA·오류 진단 | QA 서버 전용 | 운영 사용 금지 | 초기화 DB 전용, 이력·정보 모의·DB 구현 |
| 3.42~3.46 [제안] 화상 접속·상담 음성 기록(API 78~82) | FR-18, T56 | 최종·선택 | API 계약·화면은 팀 확인 전이다 | 모의·DB 모두 구현, 0023·0024 필요. 녹음은 예약 담임만 접수 |
| 3.47 [제안] 동네 공개(API 83~84) | FR-28 동네 보호자 글 나누기 | 화면 연결 후 확인 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 0025 필요 |
| 3.48 [제안] 성장 영상(API 85~87) | FR-29 우리 아이 앨범 영상 | 화면 연결 후 확인 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 0026 필요 |
| 3.49~3.50 [제안] 좋아요·댓글(API 88~92) | FR-22·FR-28 피드 반응 | 화면 연결 후 확인 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 0027 필요 |
| 3.51·3.52 [제안] 사진 정리·얼굴 확인(API 93~100) | FR-15·FR-22·FR-23·NFR-11 | 알림장 MVP와 별도 | API 계약·화면 연결 확인 전이다 | 모의·DB 모두 구현, 0028 필요. 교사 사진은 승인 뒤 공개 |
| 3.53~3.55 [제안] 반 모임·놓친 얘기·통학버스(API 101~112) | FR-24·FR-25, 최종 선택 | MVP 밖, 성주 화면 연결 후 확인 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 0029~0031 필요 |
| 3.56~3.64 [제안] 회원가입(API 113~135) | Y-179·FR-01 | 화면 연결 후 확인 | API·화면 연결 확인 전이다 | 모의·DB 구현, 0032 필요. 실제 문자는 후속 |
| 3.65 알림장 사진 활동 글 제안(API 136) | Y-183·FR-10·FR-15 | 화면 연결 후 확인 | 12/01 성주 사진 선택 흐름으로 개발 결정 | 모의·DB 구현, 0033 필요. 현재 담임·원장의 필수 확인 검사 |
| 3.67 [제안] 교직원 검토함(API 139·140) | FR-09 | MVP와 별도 | API 계약은 팀 확인 전이다 | 모의·DB 모두 구현, 0037 필요 |
| 3.68 [제안] 보호자 얼굴 등록(API 141~144) | FR-15·FR-23 | MVP와 별도 | 보호자 화면은 이 계약으로 연결, 담임 화면은 연결 전 | 모의·DB 모두 구현, 0049 필요 |
| 3.69 [제안] 상담 녹음 상태(API 145) | FR-18 | 최종·선택 | 화면은 성주 연결 전 | 모의·DB 모두 구현, 0050 필요 |

| # | 메서드 | 경로 | 인증·역할 | 설명 | 성공 | 요구사항 | 상세 | 상태 | 알림장 MVP | 팀 확인 남음 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | POST | `/api/v1/auth/login` | 없음 | 로그인, 토큰 발급 | 200 | FR-01 | 3.8 | DB 연결 | ○ | — |
| 2 | GET | `/api/v1/me` | JWT | 내 정보·내 아이(학부모)·담당 반(교직원) | 200 | FR-01 | 3.8 | DB 연결 | — | — |
| 3 | POST | `/api/v1/requests` | 학부모 | 요청 만들기(AI 처리 접수) | 202 | FR-02, FR-03 | 3.1 | DB 연결 | — | 영민·성주: 요청 AI·T43 |
| 4 | GET | `/api/v1/requests` | 학부모(자기 것)·담임(우리 반)·원장(기관 전체) | 요청 목록·답변 주체 조회 | 200 | FR-02 | 3.9 | DB 연결 | — | — |
| 5 | GET | `/api/v1/requests/{request_id}` | 학부모(자기 것) · 교직원(우리 반) | 요청 상세·대화·진행 기록 | 200 | FR-02, FR-11 | 3.2, 3.7 | DB 연결 | — | 영민·성주: 요청 AI·T43 |
| 6 | GET | `/api/v1/requests/{request_id}/stream` | 학부모(자기 것) | AI 진행 스트림(SSE) | 200 | NFR-10 | 3.2 | DB 연결 | — | 영민·성주: 요청 AI·T43 |
| 7 | POST | `/api/v1/requests/{request_id}/messages` | 학부모(자기 것) | 대화 이어 쓰기 | 201 | FR-02 | 3.10 | DB 연결 | — | — |
| 8 | POST | `/api/v1/requests/{request_id}/slot-choices` | 학부모(자기 것) | 상담 가능 시간 체크 | 200 | FR-05 | 3.4 | DB 연결 | — | — |
| 9 | POST | `/api/v1/requests/{request_id}/confirm` | 학부모(자기 민원) | 민원 회신 '확인했어요' | 200 | FR-07 | 3.5 | DB 연결 | — | — |
| 10 | GET | `/api/v1/notifications` | JWT(자기 것) | 알림 목록 | 200 | FR-12 | 3.11 | DB 연결 | ○ | 성주: 화면 연결 |
| 11 | POST | `/api/v1/notifications/{notification_id}/read` | JWT(자기 것) | 알림 읽음 | 200 | FR-12 | 3.11 | DB 연결 | — | — |
| 12 | GET | `/api/v1/cards` | 담임·원장 | 받은함(필터 6개·종류 필터·필터별 건수) | 200 | FR-09 | 3.12, 3.7 | DB 연결 | ○ | 영민·성주: 요청 AI·T43 |
| 13 | GET | `/api/v1/cards/{card_id}` | 담임(우리 반)·원장 | 카드 상세(초안·근거·반복 수·이력) | 200 | FR-04, FR-07, FR-09, FR-11 | 3.13, 3.7 | DB 연결 | — | 영민·성주: 요청 AI·T43 |
| 14 | GET | `/api/v1/cards/{card_id}/stream` | 담임(우리 반)·원장 | 카드 AI 진행 스트림(초안 글자 포함) | 200 | NFR-10 | 3.13 | DB 연결 | — | 영민·성주: 요청 AI·T43 |
| 15 | POST | `/api/v1/cards/{card_id}/decisions` | 담임(우리 반)·원장 | 카드 결정(승인·거절·보류·재개·반려·처리 완료·원장님께 올리기) | 200 | FR-05~FR-09 | 3.3 | DB 연결 | — | — |
| 16 | POST | `/api/v1/cards/{card_id}/reclassify` | 담임(우리 반)·원장 | 문의·민원 위험 등급 다시 분류 | 200 | FR-03, FR-07 | 3.14 | DB 연결 | — | — |
| 17 | POST | `/api/v1/cards/{card_id}/bookings` | 담임(우리 반) | 상담 확정 | 200 | FR-05 | 3.4 | DB 연결 | — | — |
| 18 | POST | `/api/v1/cards/{card_id}/instructions` | 원장·원감 | 원장 보고 지시·담임에게 말 남기기 | 200 | FR-07 | 3.15 | DB 연결 | — | — |
| 19 | POST | `/api/v1/cards/{card_id}/reassign` | 원장·원감 | 담당 재배정 | 200 | FR-09, FR-19 | 3.16 | DB 연결 | — | — |
| 20 | POST | `/api/v1/memory-rules/{rule_id}/decision` | 규칙 주인 | 개인 규칙 제안 켜기·거절 | 200 | FR-06 | 3.17 | DB 연결 | — | — |
| 21 | GET | `/api/v1/overview` | 원장·원감 | 원장 현황(미배정·대기·지연·완료·학부모 미확인 완료) | 200 | FR-09, FR-19 | 3.18 | DB 연결 | — | — |
| 22 | POST | `/api/v1/daily-notes/drafts` | 담임 | 알림장 초안 만들기(AI 처리 접수) | 202 | FR-10 | 3.19 | DB 연결 | ○ | 성주: 화면 연결 |
| 23 | GET | `/api/v1/daily-notes/drafts/{input_id}` | 담임(우리 반) | 알림장 초안 진행 상태 | 200 | FR-10 | 3.19 | DB 연결 | ○ | 성주: 화면 연결 |
| 24 | GET | `/api/v1/daily-notes` | 학부모(내 아이, 보낸 것) · 담임(우리 반) · 원장(같은 기관) | 알림장 보기 | 200 | FR-10 | 3.20, 3.7 | DB 연결 | ○ | 성주: 화면 연결 |
| 25 | PATCH | `/api/v1/daily-notes/{note_id}` | 담임(우리 반) | 알림장 고치기·확인 | 200 | FR-10 | 3.21 | DB 연결 | ○ | 성주: 화면 연결 |
| 26 | POST | `/api/v1/daily-notes/send` | 담임(우리 반) | 반 알림장 한 번에 보내기 | 200 | FR-10 | 3.6 | DB 연결 | ○ | 성주: 화면 연결 |
| 27 | POST | `/api/v1/documents` | 원장·담임 | 자료 올리기(적재 접수) | 202 | FR-13 | 3.22 | DB 연결 | — | — |
| 28 | GET | `/api/v1/documents` | 교직원, 학부모(통신문·식단표만, 상세와 같은 범위) | 자료 목록 | 200 | FR-13 | 3.23 | DB 연결 | — | — |
| 29 | GET | `/api/v1/documents/{document_id}` | 교직원, 학부모(원 일정 출처: 보호자용 사용 중 자료 중 원 전체·아이 반 것) | 자료 상세·적재 상태 | 200 | FR-13 | 3.23 | DB 연결 | — | — |
| 30 | GET | `/api/v1/classrooms/{classroom_id}/children` | 담임(우리 반)·원장(같은 기관) | 반 아이 목록(이름순) | 200 | FR-10 | 3.24 | DB 연결 | ○ | 성주: 화면 연결 |
| 31 | GET | `/api/v1/memories` | 학부모·담임·원장(본인·자기 아이) | 내 AI 기억 보기 | 200 | FR-06 | 3.25 | DB 연결 | — | — |
| 32 | DELETE | `/api/v1/memories/{memory_id}` | 학부모·담임·원장(본인·자기 아이) | 내 AI 기억 지우기 | 204 | FR-06 | 3.25 | DB 연결 | — | — |
| 33 | POST | `/api/v1/daily-notes/drafts/{input_id}/regenerate` | 담임(우리 반) | 미확인 알림장 다시 만들기 | 202 | FR-10 | 3.26 | DB 연결 | — | 성주: 화면 연결 |
| 34 | GET | `/api/v1/children/{child_id}/pickup-guardians` | 자기 아이 보호자·담임·원장 | 등록된 인계자 목록 | 200 | FR-16 | 3.27 | 제안 | — | 팀: 제안 계약 |
| 35 | GET | `/api/v1/care-requests` | 담임·원장 | 교직원용 투약·귀가 요청 목록 | 200 | FR-16 | 3.27 | 제안 | — | 팀: 제안 계약 |
| 36 | POST | `/api/v1/requests/{request_id}/care-decisions` | 담임·원장 | 투약·인계를 실제로 확인·완료·반려 | 200 | FR-16 | 3.27 | 제안 | — | 팀: 제안 계약 |
| 37 | POST | `/api/v1/consultations/{booking_id}/delay` | 그 반 예약 담임 | 상담 예상 종료 기록 | 200 | FR-17 | 3.28 | 제안 | — | 팀: 제안 계약 |
| 38 | GET | `/api/v1/classrooms/{classroom_id}/posts` | 그 반 아이 보호자 | 반 칸 글 목록 | 200 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 39 | POST | `/api/v1/classrooms/{classroom_id}/posts` | 그 반 아이 보호자 | 반 칸 글·사진 올리기 | 201 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 40 | GET | `/api/v1/organizations/{org_id}/posts` | 그 기관 교직원·연결된 아이가 있는 보호자 | 원 칸 글 목록 | 200 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 41 | POST | `/api/v1/organizations/{org_id}/posts` | 그 기관 교직원·연결된 아이가 있는 보호자 | 원 칸 글·사진 올리기 | 201 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 42 | GET | `/api/v1/posts/{post_id}` | 칸 권한 | 글 상세와 볼 수 있는 사진 | 200 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 43 | DELETE | `/api/v1/posts/{post_id}` | 같은 기관 작성자(반 이동·퇴소 뒤에도) | 글·사진 파일 지우기 | 204 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 44 | PATCH | `/api/v1/posts/{post_id}` | 그 기관 원장·원 칸 | 원 칸 글 숨기기 | 200 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 45 | GET | `/api/v1/classrooms/{classroom_id}/albums` | 그 반 아이 보호자 | 반 칸 앨범 | 200 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 46 | GET | `/api/v1/organizations/{org_id}/albums` | 그 기관 교직원·연결된 아이가 있는 보호자 | 원 칸 앨범 | 200 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 47 | GET | `/api/v1/photos/{photo_id}/file` | 칸·사진 권한 | 사진 파일 받기(인증 필요) | 200 | FR-22·AC-06 | 3.29 | 제안 | — | 팀: 제안 계약 |
| 50 | POST | `/api/v1/requests/{request_id}/cancel` | 학부모(자기 것) | 투약·귀가 요청 취소 | 200 | FR-16 | 3.27 | 제안 | — | 팀: 제안 계약 |
| 51 | PATCH | `/api/v1/requests/{request_id}/care` | 학부모(자기 것) | 투약·귀가 입력 수정 | 200 | FR-16 | 3.27 | 제안 | — | 팀: 제안 계약 |
| 52 | POST | `/api/v1/daily-notes/{note_id}/correct` | 현재 담당 반 담임·같은 기관 원장 | 보낸 알림장 정정 | 200 | FR-10 | 3.30 | 제안 | — | 팀: 제안 계약 |
| 53 | GET | `/api/v1/consents` | 로그인한 사용자 | [제안] 내 확인·동의 조회 | 200 | FR-01 | 3.31 | 제안 | — | 팀: 제안 계약 |
| 54 | POST | `/api/v1/consents` | 로그인한 사용자 | [제안] 확인·동의 저장(전 항목 필수) | 200 | FR-01 | 3.31 | 제안 | — | 팀: 제안 계약 |
| 55 | GET | `/api/v1/classrooms/{classroom_id}/consents` | 같은 기관 원장·현재 담당 반 담임 | [제안] 반 아이별 보호자 동의 현황 | 200 | FR-01 | 3.31 | 제안 | — | 팀: 제안 계약 |
| 56 | GET | `/api/v1/classrooms/{classroom_id}/records` | 그 반 담임·같은 기관 원장 | [제안] 하루 중 기록 조회 | 200 | FR-10 | 3.33 | 제안 | — | 팀: 제안 계약 |
| 57 | POST | `/api/v1/classrooms/{classroom_id}/records` | 그 반 담임 | [제안] 하루 중 기록 등록 | 201 | FR-10 | 3.33 | 제안 | — | 팀: 제안 계약 |
| 58 | DELETE | `/api/v1/records/{record_id}` | 작성 교사·그 반 담임 | [제안] 하루 중 기록 삭제 | 204 | FR-10 | 3.33 | 제안 | — | 팀: 제안 계약 |
| 59 | GET | `/api/v1/staff/busy-blocks` | 본인 교직원·같은 기관 원장 | [제안] 바쁜 시간 조회 | 200 | FR-05 | 3.32 | 제안 | — | 팀: 제안 계약 |
| 60 | POST | `/api/v1/staff/busy-blocks` | 교직원 본인 | [제안] 바쁜 시간 등록 | 201 | FR-05 | 3.32 | 제안 | — | 팀: 제안 계약 |
| 61 | DELETE | `/api/v1/staff/busy-blocks/{id}` | 교직원 본인 | [제안] 바쁜 시간 삭제 | 204 | FR-05 | 3.32 | 제안 | — | 팀: 제안 계약 |
| 62 | POST | `/api/v1/daily-notes/{note_id}/replies` | 그 아이 보호자(보낸 알림장) | [제안] 알림장 답장을 새 문의로 접수 | 202 | FR-14 | 3.34 | 제안 | — | 팀: 제안 계약 |
| 63 | GET | `/api/v1/calendar` | 학부모·담임·원장(자기 기관·볼 수 있는 반) | [제안] 원 일정 조회 | 200 | FR-21 | 3.35 | 제안 | — | 팀: 제안 계약 |
| 64 | GET | `/api/v1/me/notification-settings` | 담임·원장 본인 | [제안] 개인 알림 시간 조회 | 200 | FR-21 | 3.36 | 제안 | — | 팀: 제안 계약 |
| 65 | PATCH | `/api/v1/me/notification-settings` | 담임·원장 본인 | [제안] 개인 알림 시간 저장·해제 | 200 | FR-21 | 3.36 | 제안 | — | 팀: 제안 계약 |
| 66 | POST | `/api/v1/staff/ask` | 담임·원장 | [제안] 원 자료로 교직원 질문에 답변(모델 장애: 503 UPSTREAM_UNAVAILABLE) | 200 | FR-21 | 3.37 | 제안 | — | 팀: 제안 계약 |
| 67 | POST | `/api/v1/memories/{memory_id}/confirm` | 그 아이 보호자 | 돌봄 메모 기억·버림 | 200 | FR-20 | 3.25 | DB 연결 | — | 화면 연결 필요 |
| 68 | POST | `/api/v1/daily-notes/{note_id}/supplies-check` | 그 아이 보호자(보낸 알림장) | [제안] 준비물 '챙겼어요' 확인 | 200 | FR-14 | 3.34 | 제안 | — | 팀: 제안 계약 |
| 69 | PATCH | `/api/v1/saved-answers/{answer_id}` | 승인한 담임·같은 기관 원장 | 승인 답 끄기·켜기 | 200 | FR-20 | 3.25 | DB 연결 | — | 화면 연결 필요 |
| 70 | GET | `/api/v1/staff/teachers` | 원장·원감 | [제안] 재배정할 때 고를 같은 기관 선생님 목록(이름·지금 맡은 반) | 200 | FR-09, FR-19 | 3.38 | 제안 | — | 성주: 재배정 화면 연결 |
| 71 | POST | `/api/v1/qa/daily-notes/reset` | 그 반 담임·원장 (QA 서버만) | [QA 전용] 한 반·날짜 알림장을 초기화해 같은 날 다시 시험 | 200 | QA 도구 | 3.39 | 제안 | QA | QA 서버만 켬 |
| 72 | POST | `/api/v1/qa/sandbox/reset` | 자기 QA 원 사용자 | [QA 전용] 내 원 전체 초기화 | 200 | QA 도구 | 3.40 | 제안 | QA | QA 서버만 켬 |
| 73 | GET | `/api/v1/qa/traces/{trace_id}` | JWT | [QA 전용] 자기 원 요청 이력·500 오류 조회 | 200 | QA 도구 | 3.40 | 제안 | QA | QA 서버만 켬 |
| 74 | GET | `/api/v1/qa/info` | 없음 | [QA 전용] 배포 판·켜진 기능·원 목록 조회 | 200 | QA 도구 | 3.40 | 제안 | QA | QA 서버만 켬 |
| 75 | GET | `/api/v1/children/{child_id}/profile-photo` | 학부모(내 아이)·담임(우리 반)·원장(같은 기관) | [제안] 아이 프로필 사진 파일 | 200 | FR-10, FR-23 | 3.41 | 제안 | — | 화면: 아이 동그라미 |
| 76 | GET | `/api/v1/meal-photos` | JWT(같은 기관) | [제안] 기간 안 급식 참고 사진 목록 | 200 | FR-11 | 3.41 | 제안 | — | 화면: 식단 사진 |
| 77 | GET | `/api/v1/meal-photos/{meal_date}/file` | JWT(같은 기관) | [제안] 급식 참고 사진 파일 | 200 | FR-11 | 3.41 | 제안 | — | 화면: 식단 사진 |
| 78 | PATCH | `/api/v1/consultations/{booking_id}/mode` | 예약 담임 본인 | [제안] 확정 상담의 대면·화상 전환 | 200 | FR-18 | 3.42 | 제안 | — | 성주: 방식 변경 화면 |
| 79 | POST | `/api/v1/consultations/{booking_id}/join` | 예약 담임·그 아이의 현재 보호자 | [제안] 허용 시간 안에 화상 주소 받기 | 200 | FR-18 | 3.43 | 제안 | — | 성주: 접속 버튼 |
| 80 | POST | `/api/v1/consultations/{booking_id}/recordings` | 예약 담임 본인 | [제안] 상담 음성 분석 접수 | 202 | FR-18 | 3.44 | 제안 | — | 성주: 상담 음성 업로드 |
| 81 | GET | `/api/v1/consultations/{booking_id}/note` | 예약 담임 본인 | [제안] 비공개 상담 기록·분석 상태 조회 | 200 | FR-18 | 3.45 | 제안 | — | 성주: 분석 대기·실패·초안 |
| 82 | PATCH | `/api/v1/consultations/{booking_id}/note` | 예약 담임 본인 | [제안] 상담 기록 수정·확정 | 200 | FR-18 | 3.46 | 제안 | — | 성주: 민감 발언 표시·확정 |
| 83 | GET | `/api/v1/feed/neighborhood` | 연결된 아이가 있는 보호자 | [제안] 같은 동네 다른 원의 공개 글 목록 | 200 | FR-28 | 3.47 | 제안 | — | 화면: 동네 칸 |
| 84 | PATCH | `/api/v1/posts/{post_id}/neighborhood` | 원 칸 글을 쓴 보호자 본인 | [제안] 동네 공개 켜기·끄기 | 200 | FR-28 | 3.47 | 제안 | — | 화면: 내 글 공개 설정 |
| 85 | POST | `/api/v1/children/{child_id}/growth-videos` | 그 아이 보호자 | [제안] 아이 앨범 성장 영상 접수·진행 중 작업 재사용 | 202 | FR-29 | 3.48 | 제안 | — | 화면: 영상 만들기 |
| 172 | GET | `/api/v1/children/{child_id}/growth-videos` | 그 아이 보호자 | [제안] 이 아이의 가장 최근 성장 영상(없으면 빈 목록). 화면을 나갔다 와도 만든 영상을 다시 열어요 | 200 | FR-29 | 3.48 | 제안 | — | 화면: 성장 영상 탭 |
| 173 | PUT | `/api/v1/organization/phone` | 원장 | [제안] 원 대표 전화번호 적기 | 200 | FR-01 | 3.59 | 제안 | — | 원 준비 화면(원장)·보호자 '원에 전화하기' |
| 86 | GET | `/api/v1/growth-videos/{video_id}` | 그 아이 보호자 | [제안] 성장 영상 상태 조회 | 200 | FR-29 | 3.48 | 제안 | — | 화면: 영상 진행·완료·다시 만들기 |
| 87 | GET | `/api/v1/growth-videos/{video_id}/file` | 그 아이 보호자 | [제안] 완성된 성장 영상 파일 받기 | 200 | FR-29 | 3.48 | 제안 | — | 화면: 영상 보기·받기 |
| 88 | PUT | `/api/v1/posts/{post_id}/like` | 글을 볼 수 있는 사람 | [제안] 좋아요 누르기(한 사람 한 번) | 200 | FR-22·FR-28 | 3.49 | 제안 | — | 화면: 좋아요 버튼 |
| 89 | DELETE | `/api/v1/posts/{post_id}/like` | 글을 볼 수 있는 사람 | [제안] 내 좋아요 취소 | 200 | FR-22·FR-28 | 3.49 | 제안 | — | 화면: 좋아요 버튼 |
| 90 | GET | `/api/v1/posts/{post_id}/comments` | 글을 볼 수 있는 사람 | [제안] 댓글 목록(오래된 순) | 200 | FR-22·FR-28 | 3.50 | 제안 | — | 화면: 댓글 목록 |
| 91 | POST | `/api/v1/posts/{post_id}/comments` | 글을 볼 수 있는 사람 | [제안] 댓글 쓰기·글쓴이 알림 | 201 | FR-22·FR-28 | 3.50 | 제안 | — | 화면: 댓글 입력 |
| 92 | DELETE | `/api/v1/comments/{comment_id}` | 댓글 본인·글이 속한 원 원장 | [제안] 댓글 지우기 | 204 | FR-22·FR-28 | 3.50 | 제안 | — | 화면: 댓글 삭제 |
| 175 | PUT | `/api/v1/comments/{comment_id}/like` | 글을 볼 수 있는 사람 | [제안] 댓글·답글 좋아요 | 200 | FR-22·FR-28 | 3.50 | 제안 | — | 화면 연결됨 |
| 174 | DELETE | `/api/v1/comments/{comment_id}/like` | 글을 볼 수 있는 사람 | [제안] 댓글·답글 좋아요 취소 | 200 | FR-22·FR-28 | 3.50 | 제안 | — | 화면 연결됨 |
| 93 | POST | `/api/v1/classrooms/{classroom_id}/class-photos` | 현재 그 반 담임·같은 기관 원장 | [제안] 사진 1~20장 접수·정리 시작 | 201 | FR-15·FR-23 | 3.51 | 제안 | — | 화면: 반·날짜·사진 올리기 |
| 94 | GET | `/api/v1/classrooms/{classroom_id}/class-photos` | 현재 그 반 담임·같은 기관 원장 | [제안] 하루 사진·아이별 묶음·확인할 얼굴 | 200 | FR-15·FR-23 | 3.51 | 제안 | — | 화면: 하루 정리 |
| 95 | PATCH | `/api/v1/class-photos/{photo_id}/faces/{face_id}` | 현재 그 반 담임·같은 기관 원장 | [제안] 아이 정하기·자동 표시 수정·해제 | 200 | FR-23·AC-08 | 3.51 | 제안 | — | 화면: 이 아이 맞아요·모름 |
| 96 | POST | `/api/v1/classrooms/{classroom_id}/class-photos/publish` | 현재 그 반 담임·같은 기관 원장 | [제안] 고른 사진을 붙은 아이 가정에 공개 | 200 | NFR-11 | 3.51 | 제안 | — | 화면: 선택한 사진 공개 |
| 97 | GET | `/api/v1/class-photos` | 학부모(현재 내 아이) | [제안] 내 아이가 붙은 공개 사진 | 200 | FR-23·NFR-11 | 3.51 | 제안 | — | 화면: 내 아이 사진 |
| 98 | GET | `/api/v1/class-photos/{photo_id}/file` | 그 반 담임·원장·공개 사진의 아이 보호자 | [제안] 교직원·가정에 원본 파일 | 200 | NFR-11 | 3.51 | 제안 | — | 화면: 인증해서 사진 열기 |
| 99 | GET | `/api/v1/photos/{photo_id}/faces` | 피드 칸·사진 권한 | [제안] 본인 아이가 현재 1등 후보인 얼굴 | 200 | FR-22·FR-23 | 3.52 | 제안 | — | 화면: 우리 아이 얼굴 확인 |
| 100 | PATCH | `/api/v1/photos/{photo_id}/faces/{face_id}` | 현재 1등 후보 아이의 보호자 | [제안] 맞아요·아니에요 | 200 | FR-22·FR-23 | 3.52 | 제안 | — | 화면: 알림에서 확인 |
| 101 | GET | `/api/v1/classrooms/{classroom_id}/meetups` | 그 반 아이 보호자 | [제안] 반 모임 목록 | 200 | FR-24 | 3.53 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 102 | POST | `/api/v1/classrooms/{classroom_id}/meetups` | 그 반 아이 보호자 | [제안] 시간 후보를 받아 반 모임 열기 | 201 | FR-24 | 3.53 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 103 | PUT | `/api/v1/class-meetups/{meetup_id}/rsvp` | 그 반 아이 보호자 | [제안] 모임 참석·불참 답변 | 200 | FR-24 | 3.53 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 104 | POST | `/api/v1/class-meetups/{meetup_id}/fix` | 모임을 연 보호자 | [제안] 후보 시간 확정 | 200 | FR-24 | 3.53 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 105 | POST | `/api/v1/class-meetups/{meetup_id}/cancel` | 모임을 연 보호자 | [제안] 모임 취소 | 200 | FR-24 | 3.53 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 106 | GET | `/api/v1/classrooms/{classroom_id}/missed` | 그 반 아이 보호자 | [제안] 못 본 글 세 줄·원 일정과 겹친 모임 | 200 | FR-24 | 3.54 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 107 | POST | `/api/v1/classrooms/{classroom_id}/missed/read` | 그 반 아이 보호자 | [제안] 반 칸 읽음 표시 | 200 | FR-24 | 3.54 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 108 | GET | `/api/v1/bus/routes` | 같은 기관 교직원 | [제안] 가상 노선·정류장 목록 | 200 | FR-25 | 3.55 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 109 | POST | `/api/v1/bus/routes/{route_id}/runs` | 같은 기관 교직원 | [제안] 버스 운행 시작 | 201 | FR-25 | 3.55 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 110 | POST | `/api/v1/bus/runs/{run_id}/positions` | 운행을 연 교직원 | [제안] 운행 중 위치 보내기 | 200 | FR-25 | 3.55 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 111 | POST | `/api/v1/bus/runs/{run_id}/end` | 운행을 연 교직원 | [제안] 운행 종료·위치 기록 삭제 | 200 | FR-25 | 3.55 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 112 | GET | `/api/v1/children/{child_id}/bus` | 그 아이 보호자 | [제안] 우리 정류장 도착 안내 | 200 | FR-25 | 3.55 | 제안 | — | 성주: 화면 연결·팀 계약 확인 |
| 113 | POST | `/api/v1/auth/phone/start` | 없음 | [제안] 휴대폰 코드 발급 | 202 | Y-179·FR-01 | 3.56 | 제안 | — | 성주: 가입 화면 연결 |
| 114 | POST | `/api/v1/auth/phone/verify` | 없음 | [제안] 휴대폰 번호 확인 | 200 | Y-179·FR-01 | 3.56 | 제안 | — | 성주: 가입 화면 연결 |
| 115 | POST | `/api/v1/auth/signup` | 본문 번호 확인 토큰 | [제안] 사람 계정 만들기 | 201 | Y-179·FR-01 | 3.56 | 제안 | — | 성주: 가입 화면 연결 |
| 116 | POST | `/api/v1/auth/switch` | 계정·연결된 소속 | [제안] 내 소속 바꾸기 | 200 | Y-179·FR-01 | 3.57 | 제안 | — | 성주: 가입 화면 연결 |
| 117 | GET | `/api/v1/directory/orgs` | 계정·연결된 소속 | [제안] 원 명단 검색 | 200 | Y-179·FR-01 | 3.58 | 제안 | — | 성주: 가입 화면 연결 |
| 118 | POST | `/api/v1/signup/director` | 계정 | [제안] 원장 확인·원 개설 | 201 | Y-179·FR-01 | 3.58 | 제안 | — | 성주: 가입 화면 연결 |
| 119 | POST | `/api/v1/classrooms` | 원장 | [제안] 반 만들기 | 201 | Y-179·FR-01 | 3.59 | 제안 | — | 성주: 가입 화면 연결 |
| 120 | PUT | `/api/v1/classrooms/{classroom_id}/staff/{user_id}` | 원장 | [제안] 선생님 반 배정 | 200 | Y-179·FR-01 | 3.59 | 제안 | — | 성주: 가입 화면 연결 |
| 121 | DELETE | `/api/v1/classrooms/{classroom_id}/staff/{user_id}` | 원장 | [제안] 반 배정 해제 | 204 | Y-179·FR-01 | 3.59 | 제안 | — | 원 준비 화면(원장) '반에서 빼기'에 연결(v0.22.46) |
| 122 | POST | `/api/v1/children` | 원장·현재 담임 | [제안] 원아 등록 | 201 | Y-179·FR-01 | 3.59 | 제안 | — | 성주: 가입 화면 연결 |
| 123 | PATCH | `/api/v1/children/{child_id}` | 원장·현재 담임 | [제안] 원아 명단 고치기 | 200 | Y-179·FR-01 | 3.59 | 제안 | — | 원 준비 화면(원장) 아이 '고치기'(이름·생년월일·반 옮기기)에 연결(v0.22.46) |
| 124 | POST | `/api/v1/invites` | 원장·현재 담임 | [제안] 선생님·보호자 초대 | 201 | Y-179·FR-01 | 3.60 | 제안 | — | 성주: 가입 화면 연결 |
| 125 | GET | `/api/v1/invites` | 만든 교직원·원장 | [제안] 초대 목록 | 200 | Y-179·FR-01 | 3.60 | 제안 | — | 성주: 가입 화면 연결 |
| 126 | DELETE | `/api/v1/invites/{invite_id}` | 만든 교직원·원장 | [제안] 초대 취소 | 204 | Y-179·FR-01 | 3.60 | 제안 | — | 성주: 가입 화면 연결 |
| 127 | POST | `/api/v1/signup/join` | 계정 | [제안] 선생님 가입·보호자 요청 | 201·202 | Y-179·FR-01 | 3.61 | 제안 | — | 성주: 가입 화면 연결 |
| 128 | GET | `/api/v1/join-requests` | 원장·현재 담임 | [제안] 대기 보호자 요청 목록 | 200 | Y-179·FR-01 | 3.62 | 제안 | — | 성주: 가입 화면 연결 |
| 129 | POST | `/api/v1/join-requests/{request_id}/approve` | 원장·현재 담임 | [제안] 보호자 연결 승인 | 200 | Y-179·FR-01 | 3.62 | 제안 | — | 성주: 가입 화면 연결 |
| 130 | POST | `/api/v1/join-requests/{request_id}/reject` | 원장·현재 담임 | [제안] 보호자 연결 거절 | 200 | Y-179·FR-01 | 3.62 | 제안 | — | 성주: 가입 화면 연결 |
| 131 | GET | `/api/v1/auth/kakao/authorize-url` | 없음 | [제안] 카카오 인가 주소·state | 200 | Y-179·FR-01 | 3.63 | 제안 | — | 성주: 가입 화면 연결 |
| 132 | POST | `/api/v1/auth/kakao` | 없음 | [제안] 카카오 로그인·연결 준비 | 200 | Y-179·FR-01 | 3.63 | 제안 | — | 성주: 가입 화면 연결 |
| 133 | POST | `/api/v1/me/kakao` | 계정·연결된 소속 | [제안] 카카오 연결 | 204 | Y-179·FR-01 | 3.63 | 제안 | — | 성주: 가입 화면 연결 |
| 134 | DELETE | `/api/v1/me/kakao` | 계정·연결된 소속 | [제안] 카카오 연결 해제 | 204 | Y-179·FR-01 | 3.63 | 제안 | — | 성주: 가입 화면 연결 |
| 135 | DELETE | `/api/v1/me` | 계정·소속 | [제안] 모든 소속 탈퇴 | 204 | Y-179·FR-01 | 3.64 | 제안 | — | 성주: 가입 화면 연결 |
| 136 | POST | `/api/v1/classrooms/{classroom_id}/note-activities/suggest` | 현재 담임·원장 | 사진으로 활동 글 제안 | 200 | Y-183·FR-10·FR-15 | 3.65 | DB 연결 | — | 성주: 사진 선택·후보 확인 화면 연결 |
| 137 | POST | `/api/v1/auth/refresh` | 본문 재발급 토큰 | [제안] 로그인 유지·토큰 재발급 | 200 | Y-204·FR-01 | 3.66 | 제안 | — | 성주: 401 재시도·앱 재시작 복원 |
| 138 | PUT | `/api/v1/class-photos/{photo_id}/no-children` | 현재 그 반 담임 | [제안] 얼굴이 없는 사진에 아이가 없음을 확인·취소. 답은 하루 사진 조회의 `no_children`으로 돌아와요 | 204 | FR-15·FR-23 | 3.51 | 제안 | — | 화면: 사진 '아이가 있나요?' |
| 164 | PUT | `/api/v1/class-photos/{photo_id}/children` | 현재 그 반 담임 | [제안] 반 아이를 찾지 못한 사진에 선생님이 고른 아이를 붙이거나 빈 목록으로 떼요. 붙인 아이 집에 보낼 수 있어요 | 204 | FR-15·FR-23 | 3.51 | 제안 | — | 화면: 사진 '있어요' → 아이 고르기 |
| 139 | GET | `/api/v1/staff/reviews` | 담임(우리 반)·원장 | [제안] 확인할 검토 목록 | 200 | FR-09 | 3.67 | 제안 | — | 화면 연결됨 |
| 140 | POST | `/api/v1/staff/reviews/{id}/decisions` | 담당 담임·원장 | [제안] 검토 확인·다시 점검·후속 요청 | 200 | FR-09 | 3.67 | 제안 | — | 화면 연결됨 |
| 141 | GET | `/api/v1/children/{child_id}/face-enrollment` | 연결된 보호자·얼굴 동의 | [제안] 아이 얼굴 등록 상태 | 200 | FR-15·FR-23 | 3.68 | 제안 | — | 화면 연결됨 |
| 142 | POST | `/api/v1/children/{child_id}/face-enrollment` | 연결된 보호자·얼굴 동의 | [제안] 얼굴 사진 30장 등록·다시 등록 | 202 | FR-15·FR-23 | 3.68 | 제안 | — | 화면 연결됨 |
| 143 | DELETE | `/api/v1/children/{child_id}/face-enrollment` | 연결된 보호자·얼굴 동의 | [제안] 등록한 얼굴 지우기 | 204 | FR-15·FR-23 | 3.68 | 제안 | — | 화면 연결됨 |
| 144 | GET | `/api/v1/classrooms/{classroom_id}/face-enrollments` | 현재 그 반 담임 | [제안] 반 아이들의 얼굴 등록 상태 | 200 | FR-15·FR-23 | 3.68 | 제안 | — | 성주: 담임 화면 연결 |
| 145 | POST | `/api/v1/consultations/{booking_id}/recording-status` | 예약 담임 본인 | [제안] 상담 녹음 시작·멈춤 알림 | 200 | FR-18 | 3.69 | 제안 | — | 성주: 녹음 중 표시 |
| 146 | POST | `/api/v1/consultations/{booking_id}/cancel` | 그 예약 담임·그 아이의 현재 보호자 | [제안] 확정한 상담 취소·다시 잡기 | 200 | FR-17 | 3.70 | 제안 | — | 성주: 화면 연결 |
| 147 | DELETE | `/api/v1/class-photos/{photo_id}` | 현재 그 반 담임·같은 기관 원장 | [제안] 보낸 사진 한 장 내리기 | 204 | NFR-11 | 3.51 | 제안 | — | 화면 연결 전 |
| 148 | GET | `/api/v1/documents/{document_id}/audience` | 교직원(담임은 자기 반 자료, 원 전체 자료는 원장) | [제안] 안내문 문장별 대상 보기 | 200 | FR-04 | 3.71 | 제안 | — | 화면 연결됨 |
| 149 | POST | `/api/v1/documents/{document_id}/audience/suggestions` | 같음 | [제안] AI에게 문장별 대상 제안받기 | 200 | FR-04 | 3.71 | 제안 | — | 화면 연결됨 |
| 150 | PUT | `/api/v1/documents/{document_id}/audience` | 같음 | [제안] 문장별 대상 확인·고치기·확인 풀기 | 200 | FR-04 | 3.71 | 제안 | — | 화면 연결됨 |
| 151 | PUT | `/api/v1/push/devices` | JWT(학부모·담임·원장) | [제안] 이 기기로 휴대폰 알림 받기(FCM 토큰 등록·옮기기) | 204 | FR-12 | 3.72 | 제안 | — | 성주: 앱 시작·로그인 뒤 |
| 152 | POST | `/api/v1/push/devices/remove` | JWT(자기 것) | [제안] 이 기기로 휴대폰 알림 그만 받기 | 204 | FR-12 | 3.72 | 제안 | — | 성주: 로그아웃 전 |
| 153 | POST | `/api/v1/calendar/events` | 담임·원장(그 자료를 볼 수 있는 사람). 날짜 고치기는 원장 또는 자기 반 자료의 담임, 쉬는 날은 원장만 | [제안] 자료를 보고 원 일정 확인하기(쉬는 날 표시) | 201 | FR-21 | 3.35 | 제안 | — | 화면 연결됨 |
| 154 | DELETE | `/api/v1/calendar/events/{event_id}` | 원장만(그 자료를 볼 수 있는 사람) | [제안] 확인한 원 일정 취소 | 204 | FR-21 | 3.35 | 제안 | — | 화면 연결됨 |
| 155 | PATCH | `/api/v1/documents/{document_id}` | 교직원(담임은 자기 반 자료, 원 전체 자료는 원장) | [제안] 자료 공통 제목 고치기 | 200 | FR-13 | 3.23 | 제안 | — | 화면 연결됨 |
| 156 | GET | `/api/v1/meals` | 보호자·담임·원장 | 날짜별 식단과 확인 중인 끼니 | 200 | FR-11 | 3.23.1 | DB 연결 | — | 식단표 |
| 157 | PUT | `/api/v1/documents/{document_id}/menu` | 올린 담임·원장 | 식단 원문 대조와 확인 | 200 | FR-13 | 3.23.1 | DB 연결 | — | 자료 올리기 |
| 158 | PUT | `/api/v1/documents/{document_id}/menu/allergies` | 올린 담임·원장 | 번호로 알 수 없는 알레르기 물음에 답하기 | 200 | FR-13 | 3.23.1 | DB 연결 | — | 올린 자료 확인 |
| 159 | POST | `/api/v1/documents/{document_id}/conflicts/{check_id}` | 원장, 반 자료끼리면 겹치는 반 담임 | [제안] 다르게 적힌 곳에서 맞는 쪽 고르기 | 200 | FR-13 | 3.23.2 | DB 연결 | — | 자료 올리기·자료 상세 |
| 160 | POST | `/api/v1/documents/{document_id}/comparison` | 교직원(담임은 볼 수 있는 자료) | [제안] 맞춰 보지 못한 자료 다시 맞춰 보기 | 202 | FR-13 | 3.23.2 | DB 연결 | — | 자료 상세 |
| 161 | GET | `/api/v1/documents/{document_id}/reading/{line_id}/image` | 원장·자료 담당 담임 | 가린 그림 조각 | 200 | 화면-91 | 3.23.4 | DB 연결 | — | 사본만·개인용 캐시 |
| 162 | POST | `/api/v1/documents/{document_id}/reading/{line_id}` | 원장·자료 담당 담임 | 옮긴 글 확인·고치기 | 200 | 화면-91 | 3.23.4 | DB 연결 | — | 중복 처리409 |
| 163 | GET | `/api/v1/children/{child_id}/supplies` | 연결된 보호자 | [제안] 앞날에 가져갈 준비물이 적힌 통신문·일정표 줄 찾기 | 200 | FR-13 | 3장 끝 '앞날 준비물' | DB 연결 | — | 묻고 전하기 |
| 165 | GET | `/api/v1/daily-notes/drafts/{input_id}/delivery` | 해당 반 담임 | 알림장 앱 안 알림 발송 결과 | 200 | FR-12 | 3.73 | DB 연결 | — | — |
| 166 | POST | `/api/v1/daily-notes/drafts/{input_id}/delivery/retry` | 해당 반 담임 | 실패한 앱 안 알림 다시 전달 | 200 | FR-12 | 3.73 | DB 연결 | — | — |
| 167 | POST | `/api/v1/daily-notes/close` | 해당 반 담임·DB 모드 | A 빈 마감 신호 | 202·200 | FR-10 | 3.74 | DB 연결 | — | — |
| 168 | POST | `/api/v1/daily-notes/revisions` | 해당 반 담임·DB 모드 | A 활동 접수·비공개 정정 후보 | 202·200 | FR-10 | 3.75 | DB 연결 | — | — |
| 169 | GET | `/api/v1/daily-notes/revisions/{review_id}` | 해당 반 담당 교사·DB 모드 | 비공개 정정 후보 조회 | 200 | FR-10 | 3.75 | DB 연결 | — | — |
| 170 | GET | `/api/v1/staff/insights/edits` | 같은 기관 원장 | 교사 수정량과 반응 통계 | 200 | FR-19 | 3.76 | DB 연결 | — | — |
| 171 | POST | `/api/v1/parent/ask` | 연결된 아이 보호자 | 묻고 전하기의 조회·전송 계획 | 200 | FR-13 | 3.77 | 제안 | — | — |
| 176 | DELETE | `/api/v1/documents/{document_id}` | 원장·그 반 담임(쉬는 날은 원장) | 자료 내리기 | 204 | FR-13 | 3장 끝 '올린 자료 내리기' | DB 연결 | — | 자료 상세 |
| 177 | PUT | `/api/v1/children/{child_id}/allergies` | 연결된 아이 보호자 | 알레르기 확인·수정 | 200 | FR-11 | 3장 끝 '보호자 알레르기' | DB 연결 | — | 아이 정보 |
| A-01 | POST | `/api/v1/staff/instructions` | 담임·원장, A 전용 | 교직원 검토 요청 | 200 | FR-19 | 3장 끝 'A 교직원 검토' | 제안 | — | AI에게 묻기 |
| A-02 | GET | `/api/v1/staff/instructions/{source_id}/preparation` | 담임, A 전용 | 상담 준비 메모 | 200 | FR-17 | 3장 끝 'A 교직원 검토' | 제안 | — | 상담 준비 |
| A-03 | GET | `/api/v1/staff/instructions/{source_id}/summary` | 담임, A 전용·선택 기능 | 상담 요약 초안 | 200 | FR-18 | 3장 끝 'A 교직원 검토' | 제안 | — | 상담 요약 |



알림장 MVP의 ○는 `origin/taewoong-fb020-rehearsal:tools/rehearse_daily_note.py`의 실제 호출이다. `/me`·알림 읽음·다시 만들기는 그 리허설이 부르지 않아 ○를 붙이지 않는다. 팀 확인 남음은 코드 기본값(`LLM_MODEL_SUPERVISOR` 비움, `ANSWER_WRITER=stub`, `DAILY_NOTE_WRITER=app.modules.daily_notes.stub_writer:write`)과 WBS T43(할일), 2.1의 화면 미확인 범위를 뜻한다. 권한 밖 문의의 고정 안내는 DB·모의 두 모드에서 학부모 대화에 바로 남긴다(3.1·5.7). 이 표시가 API 미구현이나 팀 서버의 현재 스위치 값을 뜻하지는 않는다.

SSE 두 개(6번·14번)는 실시간 진행 화면(NFR-10)에서 쓴다. 투약·귀가 요청의 SSE는 AI 단계를 거치지 않고 현재 상태 done으로 바로 끝난다(3.27).

### 2.1 첫 시연 흐름의 연결표와 실제 연결 범위

알림장 흐름 하나를 요구사항부터 시험까지 한 줄로 이었다. 화면은 T12 화면 지도의 웹 경로다. 시험 이름 뒤에 (DB)가 붙으면 DB 모드에서만, (모의)가 붙으면 모의 모드에서만 돌고, 아무 표시가 없으면 두 모드에서 모두 돈다.

| 단계 | 요구사항 | 화면 | API | 도구 | DB | 시험 |
| --- | --- | --- | --- | --- | --- | --- |
| 반 입력·초안 | FR-10, AC-04 | `/teacher/notes` | 3.24, 3.19 | 5.5.1, 5.5.2 | `daily_note_inputs`, `daily_notes`, 이력 `daily_note_drafted` | `test_draft_preserves_inputs_requests_sources_and_duplicate`, `test_classroom_children_sorted_complete_and_director_allowed`(모의), `test_one_child_failure_keeps_other_children_and_blocks_batch`(DB) |
| 확인·수정 | FR-10, FR-08 | `/teacher/notes/:noteId` | 3.20, 3.21 | — | `daily_notes.status`·`open_checks`·`confirmed_at`, 이력 `daily_note_edited`·`daily_note_confirmed` | `test_first_original_survives_edits_confirm_send_and_events_link_only_the_note`, `test_empty_patch_unconfirms_ready_note`(모의) |
| 발송 잠금·보내기 | FR-10, FR-12, AC-04 | `/teacher/notes` | 3.6 | — | `daily_notes.sent_at`, `notifications`(`note_sent`), 이력 `daily_note_sent` | `test_batch_atomic_patch_and_parent_visibility`, `test_unfinished_batch_cannot_send` |
| 다시 만들기 | FR-10 | 웹에 아직 없음 | 3.26 | 5.5.1, 5.5.2 | `daily_notes.ai_original`, 반 묶음 카드 `draft.regenerated_by` | `test_regenerate_preserves_edited_notes_and_ready_including_check_ids`, `test_regenerate_recovers_failed_or_stopped_input` |
| 학부모 보기 | FR-10, FR-12 | `/parent/home`(알림 목록 화면은 아직 없음) | 3.20, 3.11 | — | `daily_notes`(`sent`만), `notifications` | `test_batch_atomic_patch_and_parent_visibility` |

어느 부품까지 실제로 연결했는지는 아래와 같다.

| 단계 | 연결할 것 | 지금 상태 | 근거 |
| --- | --- | --- | --- |
| A 화면 계약 | 웹 화면 ↔ API | 화면으로 확인함(11/27). 확인·고치기·발송 잠금·반 발송·학부모 홈을 웹 화면에서 끝까지 눌러 봤다. 초안 만들기는 메모 17개를 손으로 넣지 않으려고 같은 API로 보내서, 화면의 진행 표시와 '관찰 기록'은 아직 화면으로 보지 않았다 | FB-021-1(`49edbe5`, 별빛반 20명, 담임 `teacher01`·학부모 `parent01`) |
| B 저장 | API ↔ 시험 DB | 실제로 확인함 | 49개를 DB 모드로 불러 501이 없음, `tools/test_db.sh`의 DB 시험 290개 통과(과거 기준: 2026-11-23, `24258f2`, 0010, `tools/test_db.sh`; 이번 결과는 2.2) |
| C 외부 연동 | 외부 API | 해당 없음. 알림장 흐름은 외부 API를 부르지 않는다 | — |
| D 모델 | 그래프 ↔ 모델 ↔ 저장 | 실제 연동 확인함(11/27). 팀 서버 `DAILY_NOTE_WRITER=graph`·`RUN_IN=worker`, gpt-6-luna로 20명 초안 16초, 확인 필요 4명(민감 3·다른 아이 1). 코드 기본 작성기는 여전히 모델을 부르지 않는 대역이다 | FB-021-1(`49edbe5`). 단위 시험: `tests/unit/test_daily_note_graph.py` 27개 통과(과거 기준: 2026-11-23, `24258f2`, 0010 호환·DB 미사용, `python -m pytest tests/unit/test_daily_note_graph.py`; 이번 결과는 2.2) |

**재현과 증빙.** 검토자는 아래 조건으로 같은 결과를 다시 볼 수 있다.

| 칸 | 내용 |
| --- | --- |
| 기준 커밋 | develop `24258f2` |
| 환경 | 시험용 PostgreSQL 16 + pgvector(`pgvector/pgvector:pg16`)에 마이그레이션 0001~0010과 데모 시드를 넣고 `DATA_BACKEND=db`로 띄운다. 작성기는 기본값(대역)이다. 모의 모드는 `DATA_BACKEND=mock`이다 |
| 실행 명령 | `tools/test_db.sh`(시험용 DB를 띄워 DB 시험과 모의 HTTP 시험을 돌린 뒤 컨테이너를 지운다), `python -m pytest tests/unit/test_daily_note_graph.py tests/integration/api/test_openapi.py` |
| 결과 | 과거 기록(2026-11-23, `24258f2`, 0010; 위 명령·범위): DB 290개, 모의 HTTP 670개, 그래프 단위 27개, OpenAPI 2개 통과. 이번 판의 결과는 2.2 |
| 화면 링크 | 아직 없다. 첫 시연 점검 때 붙인다 |

| 남은 일 | 담당 | 다음 확인 |
| --- | --- | --- |
| 웹 화면에서 세 상태(진행 중·완료·실패)와 발송 잠금 표시 확인(A) | T32 성주 | T32 일정(11/30~12/02) |
| 실제 모델로 알림장 초안 만들기(D) | T32 성주, 프롬프트 검토 영민 | T32 일정 |
| 모의 API가 진행 중(`queued`·`running`) 응답을 내게 하기. 지금은 접수하면서 바로 끝나서 진행 중 화면은 DB 모드에서만 볼 수 있다 | T13 태웅 | 화면 점검 전 |
| 웹의 다시 만들기 버튼과 학부모 알림 목록 화면 | T32 성주 | T32 일정 |

### 2.2 2차 계약 대조와 시험 기준

아래 표는 2026-11-24 당시 검증 기록이며, 회원가입 0032의 최종 검증은 2.3을 본다. 당시 기준은 이 PR 최종 HEAD(`taewoong-fb020-2nd`), alembic head `0011` 기준이다. 팀 서버의 배포 커밋은 README를 따르며, 이 로컬 검증과 섞지 않는다. 모의 시험에서 DB 사례가 건너뛰어지는 것은 전용 PG 주소가 없기 때문이다. 두 모드의 공유 HTTP 시험은 `tools/test_db.sh`에서 모두 실행한다. 아래 명령은 레포 루트에서 실행한다. 로컬 기록이며 CI 실행 URL은 없다.

| 대조 대상·범위 | 명령·시험 | 결과 |
| --- | --- | --- |
| 실제 `/openapi.json` ↔ `app.openapi()` ↔ `contracts/openapi.yaml`, 2장 목록 | `DATA_BACKEND=mock .venv/bin/python -m pytest -q tests/integration/api/test_openapi.py -p no:cacheprovider` | 2개 통과 |
| 계약표 v0.20 ↔ API v0.11 ↔ 모의·DB 공유 HTTP | `tools/test_db.sh -p no:cacheprovider` | 343개 통과; 공유 HTTP 726개 통과(mock·시험 PG 두 모드) |
| 모의 전체(단위·HTTP·계약, 실제 모델·외부 API 미사용) | `DATA_BACKEND=mock .venv/bin/python -m pytest -q tests -p no:cacheprovider` | 810개 통과·702개 건너뜀(전용 PG 미지정) |
| 가짜 모델 알림장 그래프 단위 시험 | `DATA_BACKEND=mock .venv/bin/python -m pytest -q tests/unit/test_daily_note_graph.py -p no:cacheprovider` | 27개 통과 |
| 코드 정적 검사 | `.venv/bin/python -m ruff check apps agents tests tools` | 오류 없음 |

| 1차 표 뒤 대표 응답 변경 | 문서·계약표 | 지키는 시험 |
| --- | --- | --- |
| #324: 메시지 `sender_role`(학부모 글·교사 답 구분) | API 3.2·3.10·7장, 계약표 2.1(v0.19.1부터) | `api/test_requests.py::test_additional_message_is_stored_with_trace_without_leaking_draft`, `api/test_cards.py::test_reply_approval_confirmation_completion_and_event_order` |
| #326: 문의·상담 `risk_level`·`risk_category`(학부모 응답에서는 숨김) | API 3.14·5.7·6.5·6.6, DB 0011, 계약표 4.1(v0.19부터) | `db/test_request_risk_types.py::test_risky_inquiry_skips_answer_model_and_saves_risk`; 공유 HTTP는 `api/test_complaints.py` |
| 이 PR: 요청 표시가 담당 유무를 반영함. JSON 키·타입은 같음 | API 3.2·6.7, 계약표 2.1(v0.20) | `api/test_requests.py::test_unassigned_request_label_changes_after_director_reassign`, `::test_received_request_label_before_agent_runs`, `::test_parent_labels_follow_assignment_and_keep_type_branches` |

자동 대조 범위는 OpenAPI와 API 목록, HTTP 응답 스키마다. 계약표는 2.1·2.2·4.1을 코드와 직접 대조했다. `sender_role`과 위험 등급 확대는 이미 현재 브랜치에 들어 있어 대표 응답을 다시 고칠 필요가 없고, 이번 표시 규칙만 v0.20에 더한다. 실제 모델·웹 화면·팀 서버 복원은 이 시험의 증명 범위에 들지 않는다.

### 2.3 회원가입 최종 검증 (2026-12-01)

기준은 `taewoong-signup`의 회원가입 6번 커밋(커밋 값은 `git rev-parse HEAD`), alembic head `0032`예요. 전체 DB 시험을 한 번 실행하고, 0032 생년월일 열을 빠뜨린 기존 시험 기대값 한 곳을 보완해 해당 시험을 다시 확인했어요. 실제 문자·국세청·카카오·모델·웹 화면·팀 서버 배포는 이 시험에 포함하지 않아요.

| 범위 | 명령 | 결과 |
| --- | --- | --- |
| 전체 DB·마이그레이션 왕복·설계 SQL | `bash tools/test_db.sh` | 595개 통과·1개 실패. 0009에서 head로 올린 아이의 새 birth_date=NULL을 기존 기대값에 빠뜨린 시험 한 곳이에요 |
| 보완한 시험·관련 DB | `bash tools/test_db.sh -k 'feed_revision_backfill or api'`의 DB 단계 | 7개 통과·589개 선택 제외. 최초 실패 시험의 이후 FK·CHECK·downgrade 검사도 끝까지 통과해요 |
| 공유 HTTP 전체(mock·DB) | 같은 명령의 HTTP 단계. api 디렉터리의 모든 사례가 선택돼요 | 1,525개 통과·2개 건너뜀. DB 모델 대역 전용 1개·mock에 없는 비동기 대기 1개예요 |
| 최초 mock 전체 | `bash tools/check.sh -rs` | 1,615개 통과·4개 실패·1,343개 건너뜀. birth_date·join_requested 기대값 두 곳과 mock 시작의 DB 모듈 로딩 경계 두 사례를 발견했어요 |
| 보완한 mock 회귀 | `DATA_BACKEND=mock .venv/bin/python -m pytest -q tests/unit/test_backend.py tests/integration/api/test_flows.py tests/integration/api/test_note_v04.py tests/integration/api/test_signup_invites.py -rs` | 112개 통과·27개 DB 사례 건너뜀. 기존 백엔드 분리 검증을 유지하고 DB 입구를 실제 조회 때 불러요 |
| DB 입구 지연 로딩 뒤 인증·조회 | `bash tools/test_db.sh -k 'users or auth or read_resources or staff_teachers or signup_accounts'` | DB 10개·HTTP 215개 통과. 소속·로그인·아이·선생님 조회와 계정 가입을 확인해요 |
| 최종 mock 전체·정적 검사 | `bash tools/check.sh -rs` | 1,619개 통과·1,343개 건너뜀, ruff 통과. 전용 PG가 필요한 사례는 앞선 DB 실행에서 확인해요 |

전체 DB의 최초 실행 결과와 보완 뒤 관련 재검증 결과를 나눠 기록했어요. 시험 DB는 `tools/test_db.sh`가 만든 일회용 PG이며 중앙 DB(5432)는 쓰지 않아요.

### 2.4 알림장 사진 최종 검증 (2026-12-01)

앱·시험 코드 기준은 `taewoong-note-photos`의 `6310511`이고, 이 바퀴에서 QA 정보 시험의 마이그레이션 기대값 한 줄을 0033으로 맞췄어요. 문서·환경 예시·Compose·OpenAPI도 이 바퀴에서 맞췄어요. 실제 OpenAI·외부 연동은 부르지 않고 mock·가짜 클라이언트와 임시 PostgreSQL 16을 썼어요.

| 범위 | 레포 루트 명령 | 이번 결과 |
| --- | --- | --- |
| 전체 DB | `bash tools/test_db.sh`의 첫 단계 | 598개 통과(22분 50초). 0033·base 왕복·설계 DDL pg_dump 대조 포함 |
| 공유 HTTP 전체(mock·DB) | 같은 전체 실행의 둘째 단계 | 1,679개 통과·1개 기대값 실패·2개 건너뜀(33분 10초). QA info는 실제 head 0033을 반환했지만 시험이 0032를 기대해서 전체 스크립트 종료 코드는 1 |
| 0033·QA 정보 집중 재검증 | `bash tools/test_db.sh -k 'info_is_public_allowlisted_and_reports_deployment or note_activity_0033_backfill_constraints_and_round_trip'` | 기대값 보완 뒤 DB 1개·HTTP 1개 통과, 종료 코드 0 |
| 독립 mock API 전체 | `DATA_BACKEND=mock .venv/bin/python -m pytest -q -rs tests/integration/api` | 925개 통과·850개 DB/모드별 비적용 건너뜀(2분 36초), 종료 코드 0 |
| 정적 검사 | `.venv/bin/ruff check .`·`git diff --check` | 통과. API 목록 134개(DB 연결 36·제안 98), Compose api·worker·beat의 기본값/지정값 전달 대조 통과 |

공유 HTTP의 건너뜀은 DB 모델 대역을 별도 DB 시험으로 확인하는 한 사례와 동기 mock에 대기 중 runner가 없는 한 사례예요. 전체 DB 스크립트는 한 번만 실행했으며, 최초 전체 실행의 실패와 수정 뒤 집중 통과를 구분해요. 독립 mock의 건너뜀은 전용 TEST_DATABASE_URL이 없거나 모드에 적용되지 않는 사례예요. 각 임시 DB 컨테이너는 실행이 끝나면 지웠어요.

## 3. 엔드포인트 상세 명세

기본 API 175개(health 제외·QA 4개 포함)를 가이드의 여덟 칸으로 쓴다. 필드 표의 '빈값'은 그 필드가 `""`이나 `null`을 받아도 되는지를 뜻한다. 예시의 고정 ID는 부록 A의 데모 ID이고, 3.8 이후 예시는 주요 응답 필드와 목록 첫 항목만 남겨 줄여 보인다. 토큰과 새로 발급한 ID도 `…`로 줄인다. 경로의 `{card_id}`·`{input_id}`·`{note_id}`에는 앞선 응답에서 받은 값을 넣는다.

### 3.1 요청 만들기 — `POST /api/v1/requests`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 학부모가 안내 문의·상담·민원을 보낸다. 서버는 요청을 저장하고 바로 202를 돌려준다. 감독 AI 분류부터 카드 생성까지는 그 뒤에 따로 처리한다(FR-02, FR-03) |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json` |
| ③ 경로·쿼리 | 없음 |
| ④ 요청 본문 | 아래 필드 표 |
| ⑤ 검증·권한 | 형식은 Pydantic이 검사한다(422). 역할이 학부모가 아니면 403, `child_id`가 내 아이(`child_guardians`)가 아니면 404다. `previous_request_id`는 내 요청이면서 끝난 상태(`completed`·`rejected`)여야 한다. 내 요청이 아니면 404, 아직 끝나지 않았으면 409 `INVALID_TRANSITION`이다 |
| ⑥ 정상 응답 | 202 + 요청 ID·상태·스트림 주소. 같은 `client_request_id`로 다시 보내면 200 + 처음 만든 요청 |
| ⑦ 오류 응답 | 아래 오류 표 |
| ⑧ 실행 규칙 | 요청을 저장만 하고 바로 답한다(10초 안). 같은 제출이 두 번 오면 `(requester_id, client_request_id)` DB 유니크 제약이 막는다. AI 처리가 실패해도 요청은 남고, 재시도 뒤에도 실패하면 사람 카드로 넘긴다(6.3). 투약·귀가는 AI를 실행하지 않고 교직원 목록에 남긴다(3.27). 위험하지 않은 권한 밖 문의는 고정 안내 메시지를 남기고 카드 없이 `sent_or_booked`로 바뀐다. 아이 안전·갈등·건강 주제나 우리 아이에 관한 글은 담임 흐름을 유지한다(5.7) |

**요청 본문 필드**

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `client_request_id` | 본문 | string | 필수 | 불가 | 8~64자, 화면이 만든 UUID 권장 | 같은 제출을 두 번 받지 않기 위한 키 |
| `type` | 본문 | string | 필수 | 불가 | `inquiry`·`consultation`·`complaint`·`medication`·`pickup` | 요청 유형. 투약·귀가는 3.27 |
| `body` | 본문 | string | 필수 | 불가 | 1~2,000자 | 질문·요청 내용 |
| `child_id` | 본문 | string(UUID) | 필수 | 불가 | 내 아이 | 대상 아이. 반은 서버가 아이 정보로 정한다 |
| `previous_request_id` | 본문 | string(UUID) | 선택 | `null` 가능 | 내 요청, 끝난 상태 | 끝난 요청을 다시 열 때 넣는 이전 요청 |
| `pickup_guardian_id` | 본문 | string(UUID) | 선택 | null 가능 | pickup만, 같은 아이의 등록된 활성 보호자 | 미등록 인계자일 때는 생략한다(3.27) |
| `pickup_name`·`pickup_relation` | 본문 | string | 선택 | null·빈값 가능 | pickup만, 각 100자 이하 | 미등록 인계자의 이름·관계다. 추측해서 채우지 않는다. |
| `pickup_time` | 본문 | string | 선택 | null·생략 가능 | pickup만, `HH:MM`(24시간, `00:00`~`23:59`), 두 자리씩 | 보호자가 선택한 희망 귀가 시각. 원문에서 추출하거나 추측하지 않는다. |
| `medication_name`·`medication_dose`·`medication_time` | 본문 | string | 선택 | null·빈값 가능 | medication만, 각 100자 이하 | 약 이름·용량·시간이다. 빠진 항목은 missing_fields로 표시한다. |
| `consult_mode` | 본문 | string | 선택 | null·생략 가능 | consultation만, `in_person`·`video` | 보호자가 바라는 상담 방식. 다른 유형에 보내면 422다 |

```http
POST /api/v1/requests
Authorization: Bearer <JWT>
X-Request-ID: 6b0f1c2e-9a7d-4c1e-8f3a-2d5b7e9c1a40
Content-Type: application/json

{
  "client_request_id": "c1a7e0d2-5b3f-4e8a-9c61-0f2d4b6a8e10",
  "type": "complaint",
  "body": "등원 버스가 이번 주에만 세 번 20분씩 늦었어요.",
  "child_id": "00000000-0000-4000-8000-000000000501",
  "previous_request_id": null
}
```

```http
HTTP/1.1 202 Accepted
X-Request-ID: 6b0f1c2e-9a7d-4c1e-8f3a-2d5b7e9c1a40

{
  "request": {
    "id": "00000000-0000-4000-8000-000000000702",
    "status": "received",
    "stream_url": "/api/v1/requests/00000000-0000-4000-8000-000000000702/stream"
  }
}
```

**정상 응답 필드**

| 필드 | 타입 | 항상 | 설명 |
| --- | --- | --- | --- |
| `request.id` | string(UUID) | 예 | 요청 ID |
| `request.status` | string | 예 | 처음엔 `received`. 같은 키로 다시 보냈다면(200) 지금 상태 |
| `request.stream_url` | string | 예 | AI 진행 스트림 주소(3.2) |

**오류**

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 문제 |
| 403 | `FORBIDDEN_ROLE` | 교직원이 호출 |
| 404 | `NOT_FOUND` | `child_id`가 내 아이가 아님, `previous_request_id`가 내 요청이 아님 |
| 409 | `INVALID_TRANSITION` | `previous_request_id`가 아직 끝나지 않은 요청 |
| 422 | `VALIDATION_FAILED` | 허용 밖 `type`, `body` 길이 초과, 필수 칸 없음 |

### 3.2 요청 상세·스트림 — `GET /api/v1/requests/{request_id}`, `GET …/stream`

요청 목록·상세와 돌봄 목록에서 현재 상태가 rejected이면 `resolution`은 취소(cancelled) 또는 거절(rejected)이에요. 다시 예약하는 중에는 취소 이력이 있어도 이 칸이 없어요. 상세 `timeline[].stage`는 received·review·answered·closed예요. 표시 이름과 시각은 label·at에 있어요. 교직원에게만 실제 안내 메시지에 `messages[].scope_notice_kind`를 더해요. 값은 fee, payment, others_privacy, other_family, other_teacher, harmful_request 중 하나예요. 안내 이력과 메시지를 연결할 수 없으면 생략해요.

투약·귀가 요청도 다른 요청처럼 자기 요청 목록·상세·대화·스트림에서 읽는다. 다만 실제 확인·완료와 등록 인계자 계약은 3.27에 따로 있고, 투약·귀가 요청에 민원용 confirm을 부르면 409다.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 학부모가 자기 요청의 상태·대화·진행 기록·상담 후보를 본다. 교직원도 카드 화면에서 같은 요청을 본다(FR-02, FR-11). AI 처리 단계는 스트림으로 실시간 확인한다(NFR-10) |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`. 스트림 요청에는 `Accept: text/event-stream`을 붙인다. 토큰을 헤더로 보내야 해서 `EventSource` 대신 `fetch` 스트림으로 읽는다 |
| ③ 경로·쿼리 | `request_id`(경로, UUID, 필수) |
| ④ 요청 본문 | 없음 |
| ⑤ 검증·권한 | 학부모는 자기 요청만, 담임은 우리 반 요청(대체 담임은 기간 안)과 재배정받은 카드의 요청만, 원장은 원 전체를 본다. 범위 밖이면 404 |
| ⑥ 정상 응답 | 200. 학부모 응답에는 위험 등급·보류 이유·도구 호출·처리한 교직원을 넣지 않고, 처리 이력도 학부모용 요약만 준다. 반려 이유와 답변 출처는 학부모에게도 준다(3.7) |
| ⑦ 오류 응답 | 401, 404, 422(UUID 형식이 아님) |
| ⑧ 실행 규칙 | 조회라서 재시도해도 된다. 스트림이 끊기면 상세를 다시 불러 상태를 맞추고 나서 다시 연결한다 |

```json
{
  "request": {
    "id": "00000000-0000-4000-8000-000000000701",
    "type": "consultation",
    "title": "아이 친구 관계 상담",
    "status": "needs_info",
    "status_label": "시간을 골라 주세요",
    "missing_fields": [],
    "hold_until": null,
    "parent_confirmed_at": null,
    "created_at": "2026-12-01T09:10:00+09:00",
    "updated_at": "2026-12-01T09:10:20+09:00",
    "child_id": "00000000-0000-4000-8000-000000000301",
    "child_name": "김하늘"
  },
  "messages": [
    { "id": 41, "sender_type": "user", "sender_role": "parent", "body": "아이 친구 관계로 상담하고 싶어요.", "created_at": "2026-12-01T09:10:00+09:00" }
  ],
  "timeline": [
    { "label": "접수됨", "at": "2026-12-01T09:10:00+09:00" },
    { "label": "시간을 골라 주세요", "at": "2026-12-01T09:10:20+09:00" }
  ],
  "consultation": {
    "slots": [
      { "id": 9001, "period": { "start": "2026-12-02T15:00:00+09:00", "end": "2026-12-02T15:30:00+09:00" }, "room": "상담실", "status": "proposed" },
      { "id": 9002, "period": { "start": "2026-12-02T16:00:00+09:00", "end": "2026-12-02T16:30:00+09:00" }, "room": "상담실", "status": "proposed" },
      { "id": 9003, "period": { "start": "2026-12-03T15:00:00+09:00", "end": "2026-12-03T15:30:00+09:00" }, "room": "상담실", "status": "proposed" }
    ],
    "booking": null
  }
}
```

| 필드 | 타입 | 항상 | 설명 |
| --- | --- | --- | --- |
| `request.status` | string | 예 | 기획서 6장 공통 상태 11개 중 하나 |
| `request.status_label` | string | 예 | 서버가 역할·상태·담당 유무를 반영한 표시 이름을 준다. 화면은 이 값을 쓴다 |
| `request.missing_fields[]` | string[] | 예 | `needs_info`일 때 학부모에게 물어볼 항목이다. 투약은 received 상태에서도 빠진 약 이름·용량·시간을 표시한다(3.27). 없으면 빈 목록이다. |
| `request.hold_until` | date | 아니오 | 보류 예정일. 보류 이유는 학부모에게 주지 않음 |
| `request.parent_confirmed_at` | datetime | 아니오 | 민원 '확인했어요' 시각 |
| `request.child_id`·`request.child_name` | UUID·string | 아니오 | 어느 아이의 요청인지. 아이가 둘 이상인 가정에서 나눠 보여요 |
| `messages[]` | 목록 | 예 | 대화. `sender_type`은 `user`(사람)·`agent`(AI)·`system`. 권한 밖 고정 안내는 `agent`·`sender_role=null`이며 담임이 승인한 답과 구분한다(5.7) |
| `messages[].sender_role` | string | 아니오 | 메시지를 쓴 사람의 역할(`parent`·`teacher`·`director`). AI나 시스템이 쓴 글이면 null이다. 학부모 글과 담임이 승인해 보낸 답은 `sender_type`이 둘 다 `user`여서, 화면에서는 이 값으로 말풍선을 나눈다 |
| `timeline[]` | 목록 | 예 | 학부모용은 상태가 바뀐 단계만 표시 이름으로 보임 |
| `consultation` | 객체 | 아니오 | 상담 요청일 때만. 후보 최대 3개와 확정 예약, 취소 이력 `cancellations[]`(3.70) |

**학부모 표시와 담당 배정.** 화면은 서버 `status_label`을 쓰며 상태 이름만으로 문구를 만들지 않는다. 요청 목록·상세·타임라인은 현재 요청의 `assignee_id`를 같은 기준으로 읽는다. 담당자 ID는 학부모 응답에 더하지 않는다. 타임라인 문구도 현재 담당에 맞춰 계산하므로 과거 담당자 배정의 감사 기록으로 쓰지 않는다.

| 요청 상태·조건 | 학부모 표시 |
| --- | --- |
| `received` | 접수됨 |
| `classified` | 접수됨 |
| `assigned`(담임 배정 뒤) | 선생님께 전달됨 |
| `assigned`·`awaiting_review`·`on_hold`, `assignee_id`가 비어 있음 | 담당 선생님 배정 중 |
| `awaiting_review`, 담당 있음 | 선생님 확인 중 |
| `on_hold`, 담당 있음 | 확인이 늦어지고 있어요 |
| 민원 `sent_or_booked`, `parent_confirmed_at` 있음 | 확인함 · 선생님이 마무리하고 있어요 |

민원의 확인 여부는 목록·상세·타임라인에 함께 반영한다. 요청 상태는 `sent_or_booked` 그대로이며, 담임이 처리 완료하면 "완료"로 표시한다. 타임라인의 회신 단계도 현재 확인 여부를 읽는다.

투약·귀가의 '선생님 확인 대기/완료'와 '투약/인계 완료', 상담의 '시간을 골라 주세요/예약 확정' 분기는 그대로다. 단, A 설계에서 고를 시간 후보가 없으면(담임이 다른 날짜를 되물은 상담) 상담도 '정보가 더 필요해요'로 표시하고 목록·상세·알림이 같은 말을 쓴다. 원장 재배정 뒤 요청에 담당자가 생기면 원래 상태의 표시로 돌아간다. 공용 HTTP 시험 `test_unassigned_request_label_changes_after_director_reassign`은 담임 없는 반→카드 `unassigned`→목록·상세의 배정 대기→원장 재배정→선생님 확인 중을 두 모드에서 확인한다. 접수 직후는 `test_received_request_label_before_agent_runs`, 유형별 문구는 `test_parent_labels_follow_assignment_and_keep_type_branches`로 확인한다(실행 기준 2.2).

**스트림 이벤트**: `stage`(`classifying`·`searching`·`drafting`·`checking`) · `done`(`request_status`) · `error`(1.4 형식). 학부모 스트림에는 답변 글자(`token`)와 카드(`card`)를 보내지 않는다. 담임이 승인하기 전의 초안이 학부모에게 나가면 안 되기 때문이다.

```text
event: stage
data: {"stage": "classifying", "at": "2026-12-01T09:10:01+09:00"}

event: done
data: {"request_status": "needs_info"}
```

### 3.3 카드 결정 — `POST /api/v1/cards/{card_id}/decisions`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 담임·원장이 받은함 카드에 결정을 내린다. AI가 만든 초안은 이 결정을 거쳐야만 학부모에게 나간다(FR-05~FR-09, NFR-03) |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json` |
| ③ 경로·쿼리 | `card_id`(경로, UUID, 필수) |
| ④ 요청 본문 | 아래 필드 표. 화면에서 본 카드의 `version`을 꼭 함께 보낸다 |
| ⑤ 검증·권한 | 형식과 함께 와야 하는 칸은 Pydantic이 본다(422). 역할·범위·카드 종류(403·404)와 판·전이·학부모 확인(409)은 서버가 본다 |
| ⑥ 정상 응답 | 200 + 바뀐 카드·요청 상태. 다음 카드가 생기면 `next_card_id` |
| ⑦ 오류 응답 | 아래 오류 표 |
| ⑧ 실행 규칙 | 카드 판 하나에는 결정이 하나만 저장된다(`approvals (card_id, card_version)` 유니크). 그래서 같은 판으로 다시 보내면 409 `ALREADY_DECIDED`가 나고, 두 번 처리되지 않는다. 결정·다음 카드 생성은 커밋하고 바로 응답하며, 승인·거절·반려·완료 뒤 그래프 재개는 응답 후 백그라운드에서 실행한다. 재개 실패는 기존 주기 점검이 다시 전달한다. 응답이 끊겼다면 카드 상세로 상태를 확인한 뒤 다시 보낸다 |

**요청 본문 필드**

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `version` | 본문 | integer | 필수 | 불가 | 1 이상 | 화면에서 본 카드 판 |
| `decision` | 본문 | string | 필수 | 불가 | `approve`·`edit_approve`·`reject`·`hold`·`resume`·`dismiss`·`complete`·`escalate`·`acknowledge` | 결정. 원장 지시(`instruct`)는 18번 API |
| `reason_code` | 본문 | string | `reject`·`dismiss`면 필수 | 불가 | 이유 코드 8개(4.1) | 거절·반려 이유 |
| `reason_text` | 본문 | string | `hold`·`reason_code = other`면 필수, `complete`이고 학부모가 아직 확인하지 않았으면 필수(예약을 확정한 상담에 이어 쓴 글은 선택) | 불가 | 1~500자 | 보류 이유·기타 이유·마무리한 방법 |
| `hold_until` | 본문 | date | `hold`면 필수 | 불가 | 내일부터(오늘 날짜는 422) | 보류 예정일 |
| `edited_content` | 본문 | object | `edit_approve`면 필수 | 불가 | 초안과 같은 모양 | 담임이 고친 내용 |

```http
POST /api/v1/cards/00000000-0000-4000-8000-000000000802/decisions
Authorization: Bearer <JWT>
X-Request-ID: 0e7d4a51-2c3b-4f6e-9a18-5b7c9d0e1f23

{
  "version": 2,
  "decision": "complete",
  "reason_text": "전화로 설명드리고 마무리함"
}
```

```json
{
  "card": { "id": "00000000-0000-4000-8000-000000000802", "status": "done", "version": 3 },
  "request": { "id": "00000000-0000-4000-8000-000000000702", "status": "completed" },
  "next_card_id": null
}
```

**결정마다 바뀌는 것**

| `decision` | 카드 | 요청 | 이력(`events.action`) | 알림 |
| --- | --- | --- | --- | --- |
| `approve`·`edit_approve` | `approved` → 발송 뒤 `done` | `approved` → `sent_or_booked` | `approved`, `sent` | 학부모 `sent_or_booked` |
| `reject` | `rejected`, 같은 요청에 새 초안 카드가 생김. 회신 카드(`reply_draft`)를 거절했다면 새 카드에는 초안 문장도 검사 결과도 없다. 그래서 그대로 `approve`하면 409 `INVALID_TRANSITION`이 나고, 담임이 직접 쓴 글을 `edit_approve`로 보내야 한다. 검사 AI를 못 넘은 초안(`check_result.passed=false`)도 글이 남아 있지만 그대로 `approve`하면 같은 409이고, 담임이 지적을 보고 고친 글만 `edit_approve`로 나간다. 글을 고치지 않은 `edit_approve`(`edited_content.text`가 초안 글과 같음, 앞뒤 공백 무시)도 같은 409다 | `awaiting_review` → `assigned`, 새 초안이 나오면 다시 `awaiting_review` | `rejected` | 없음(이유는 기억 AI의 재료로 씀) |
| `hold` | `on_hold` + `hold_until` | `on_hold`(상담 원장 보고는 그대로) | `held` | 학부모 `on_hold`(예정일만; 상담 원장 보고는 없음) |
| `resume` | `pending` | `on_hold` → `awaiting_review`(상담 원장 보고는 그대로) | `resumed` | 없음 |
| `dismiss` | `rejected`, 상담이면 체크한 후보도 `discarded` | `rejected` | `dismissed` | 학부모 `rejected` |
| `complete` | `done` | `sent_or_booked` → `completed`(민원만) | `completed` | 학부모 `completed` |
| `approve`·`edit_approve`·`complete`(예약을 확정한 상담에 보호자가 이어 쓴 글의 `reply_draft`, `card.after_booking`이 참) | `done` | 그대로(`sent_or_booked`, 다시 잡는 중이면 `needs_info`·`awaiting_review`) | `approved`·`sent` 또는 `completed` | 답하면 학부모 `sent_or_booked`, `complete`는 알림 없음 |
| `escalate` | 원장 보고 카드(`director_report`)가 새로 생김 | `escalated` | `escalated` | 원장 `director_report` |

상담 원장 보고 카드에서는 원장만 `acknowledge`(확인)·`hold`·`resume`를 쓴다. 확인은 `pending`·`in_review`·`on_hold` 카드만 `done`으로 닫고 `report_acknowledged` 이력을 남긴다. 보류·수동 재개·자동 재개도 그 카드만 바꾸고 요청 상태·학부모 표시·알림·체크는 그대로 둔다. 이 결정들도 `approvals`에 저장한다(`acknowledge`는 0014 마이그레이션). 다른 종류 카드의 `acknowledge`는 409 `INVALID_TRANSITION`이다.

**오류**

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 403 | `FORBIDDEN_ROLE` | 학부모가 호출, 담임이 원장 보고 카드에 결정 |
| 404 | `NOT_FOUND` | 다른 기관·다른 반 카드 |
| 409 | `CARD_VERSION_CONFLICT` | `version`이 지금 판과 다름(`details.current_version`) |
| 409 | `ALREADY_DECIDED` | 같은 판에 이미 결정이 있음 |
| 409 | `INVALID_TRANSITION` | 민원이 아닌데 `complete`, 회신 전 `complete`, 보류가 아닌데 `resume` |
| 409 | `REASON_REQUIRED` | 학부모가 '확인했어요'를 안 눌렀는데 `reason_text` 없이 `complete` |
| 422 | `VALIDATION_FAILED` | 허용 밖 `decision`·`reason_code`, `reject`인데 `reason_code` 없음, `hold`인데 `hold_until` 없음 |

`REASON_REQUIRED`는 422가 아니라 409다. 학부모가 확인했는지는 DB를 봐야 알 수 있는 조건이어서, 본문 형식만 보는 Pydantic 검사(422)와 섞지 않는다.

### 3.4 상담 시간 체크·확정 — `POST …/requests/{request_id}/slot-choices`, `POST …/cards/{card_id}/bookings`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 학부모가 후보 1~3개 중 가능한 시간을 체크하면(`slot-choices`), 담임이 그중 하나로 확정한다(`bookings`). 확정하기 전에는 예약이 아니다(FR-05) |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장) |
| ③ 경로·쿼리 | `request_id` 또는 `card_id`(경로, UUID, 필수) |
| ④ 요청 본문 | 아래 필드 표 |
| ⑤ 검증·권한 | 체크는 요청한 학부모만, 확정은 그 상담 후보 카드의 담당 교사만 할 수 있다(다른 반에서 재배정받은 교사도 가능, 원장은 대신 확정하지 않음). 범위 밖이면 404, 역할이 다르면 403 |
| ⑥ 정상 응답 | 체크: 200 + 후보 상태, 요청은 `awaiting_review`. 확정: 200 + 예약 |
| ⑦ 오류 응답 | 아래 오류 표 |
| ⑧ 실행 규칙 | 체크한 시간은 다른 요청의 확정 예약·유효 체크와 겹치면 안 된다. 이미 시작한 후보는 체크하든 확정하든 409 `SLOT_PAST`다. 체크 만료와 보류·원장 지시 때의 처리는 아래 규칙을 따른다 |

체크할 때 상담실이나 담임의 시간이 다른 요청의 확정 예약 또는 24시간 안의 체크와 겹치면 409 `SLOT_TAKEN`이다.
확정 방식은 담임이 보낸 `mode`, 보호자가 신청 때 고른 방식(`consult_mode`), 대면 순서로 정한다. 화상으로 확정하면 화상 방을 함께 만든다.
상담실은 대면 상담끼리만 겹침을 본다. 화상으로 신청한 요청은 상담실이 다 차 있어도 후보가 나오고, 그 체크와 예약은 상담실을 막지 않는다. 담임 시간은 방식과 관계없이 겹치면 안 된다.
화상으로 신청한 시간을 담임이 대면으로 확정하려는데 상담실이 찼거나 다른 보호자가 대면으로 확보해 뒀으면 409 `SLOT_TAKEN`만 돌려주고 보호자의 체크는 그대로 둔다. 화상으로는 바로 확정할 수 있다.
24시간이 지난 체크는 요청이 `awaiting_review`일 때만 풀고 `needs_info`로 돌린다. 이때 담임에게 `slot_hold_expired` 알림을 남긴다.
보류나 원장 보고 중에는 체크와 요청 상태를 그대로 두고, 재개되거나 원장이 지시한 뒤에 만료를 검사한다.
긴급·판단 필요 상담에는 원장 보고 카드가 함께 생기지만 요청은 `escalated`가 되지 않는다(5.7). 원장은 별도 `acknowledge`로 보고만 확인할 수 있고(3.3), 지시는 `escalated`인 요청만 받는다. 담임이 예약을 확정하거나 상담을 반려(`dismiss`)할 때 같은 요청의 열린 원장 보고 카드도 함께 닫는다. 이때 알림을 더 보내지는 않는다. 판단 필요(`uncertain`)로 결정을 막는 규칙은 재분류로 풀 수 있는 문의·민원에만 쓰고, 상담은 판단 필요여도 담임이 그대로 확정·반려한다.
`escalated`에서는 원장이 지시하기 전에 확정할 수 없다. 원장이 지시하면 보고 카드를 닫고 상담 후보 카드로 돌려보낸다.
최종 확정은 담임 → 상담실 순서로 거는 자문 잠금과 DB 배제 제약으로 한 건만 받는다(DB 설계서 9.1 F1-7).
확정하면 학부모에게 `consultation_booked` 알림을 한 번 남긴다. 제목은 "상담 예약 확정", 본문은 예약한 한국 날짜·요일·시간과 방식(`12월 26일 (토) 15:00~15:30 · 화상 상담`)이다. 문의·민원 회신 알림은 기존 `sent_or_booked`("답변 도착")를 쓴다. 예약 확정도 커밋한 뒤 바로 응답하고 그래프 재개는 응답 후 백그라운드에서 실행한다.

`none_fit`은 기존 후보를 버리고 희망 시간과 겹치는 빈 후보를 먼저, 겹침이 없으면 시간 거리가 가까운 순으로 최대 3개 다시 제안한다. `preferred_times`(첫 후보는 상담 요청 글)는 후보를 만들 때 작은 AI 호출(감독 모델)이 `{date_from, date_to, weekdays, part_of_day, after, before, except_dates, others[]}` 구조값으로 옮기고, 코드는 값이 계약 안에 있는지만 본다. 해석 입력에는 오늘부터 상담 가능 상한일까지 날짜·요일 달력을 함께 준다. 달력은 날짜를 찾는 데만 쓰도록 안내한다. 글에 시각이 있는데 after·before가 모두 비었으면 희망 시각인지 지난 일·안 되는 시각인지 AI에게 한 번 다시 묻는다. 날짜·요일 재확인과 합쳐 최대 두 번만 부른다. 두 번째도 시각이 비어 있으면 그대로 받고, 두 번째 호출·형식 오류는 유효한 첫 답을 쓴다. 첫 답부터 날짜·요일이 어긋나고 재확인도 실패하면 기존처럼 invalid_date로 처리한다. 하루를 고른 날짜와 요일이 어긋나면 같은 달력으로 한 번 다시 묻고, 풀리지 않으면 후보를 내지 않고 기존의 다른 날짜 확인 흐름으로 넘긴다. 원문은 담임에게 그대로 보인다. `except_dates`는 보호자가 안 된다고 한 날이라 후보에서 뺀다. 감독 모델이 없거나 실패하면 명시 날짜·오늘/내일/모레·다음 주·요일·시각·범위·이후/이전·오전/오후 정규식 대역을 쓴다. 희망이 없으면 확인된 보호자 선호의 시각·요일을, 그것도 없으면 빠른 시간 순서를 쓰고, 원문은 이력에 보존한다. 담임(없으면 원장)에게 원문을 담은 `parent_message` 알림을 남긴다. 다음 재제안·재배정에도 마지막 희망 시간을 반영한다.

바란 때가 원 상담 시간 안인지는 코드가 정한다. AI가 옮긴 날·시각을 원이 여는 시간(`school_work_hours`)과 쉬는 날(주말·공휴일·휴원·방학)에 견준다. '저녁'처럼 숫자 없이 말한 때는 AI가 그 말이 보통 가리키는 시각으로 적는다. 요일마다 바라는 시각이 다르면 나머지를 `others[]`에 같은 모양으로 적고, 하나라도 상담 시간 안이면 그 때로 후보를 찾는다. AI가 적은 날짜가 쉬는 평일뿐이면 그 날짜를 말한 것인지 요일만 말한 것인지 한 번 다시 묻는다(위의 다시 묻기와 합쳐 최대 두 번).

바란 때가 모두 상담 시간 밖이면 처음 한 번은 가까운 후보를 주고 요청 상세의 `consultation.outside_hours`를 true로 준다. 시간 밖의 때를 또 말했거나 줄 후보가 없으면 후보 대신 담임에게 답장 카드를 만든다. 보호자가 `none_fit`과 `ask_teacher`를 함께 보내도 같다. 요청은 `awaiting_review`가 되고, 담임 카드에는 바란 때와 방식이 적힌다. 담임이 쓴 답은 보호자 대화에 그대로 간다. 원 상담 시간 밖의 예약과 화상 방은 만들 수 없다.
담임 없는 반은 `unassigned` 상담 카드의 생성 때 원장에게 `new_card`를 보낸다. 후보가 있으면 학부모 체크를 허용하고, 후보가 없으면 원장 재배정으로 새 담당 기준 후보를 계산한다.
확정 순간 충돌은 해당 후보만 `discarded`, 나머지 후보·체크는 보존하고 새 회차 후보를 최대 3개 더 만든다. 카드 판을 1 올리고 요청을 `needs_info`로 돌려 `slot_conflict_reproposed`(detail.slot_id·new_slot_ids)와 학부모 `needs_info` 알림을 같은 트랜잭션에 저장한다. 그 뒤 409 `SLOT_TAKEN`을 반환하므로 요청·카드를 새로 읽고 다시 선택한다. 충돌 때 승인·예약은 만들지 않는다. 재체크는 살아 있는 이전 후보도 받으며 최종 체크 목록을 교체한다. 알림 저장 실패는 재제안도 함께 롤백한다.

**필드**

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `slot_ids[]` | 체크 본문 | integer[] | `none_fit`이 아니면 필수 | 불가 | 1~3개, 그 카드의 살아 있는 후보(충돌 뒤 보존된 후보 포함) | 가능한 시간 |
| `none_fit` | 체크 본문 | boolean | 선택 | — | 기본 `false` | 맞는 시간이 없음 → 후보를 다시 계산 |
| `preferred_times` | 체크 본문 | string | `none_fit`이면 필수(`ask_teacher`면 선택) | 불가 | 1~200자 | 원하는 시간 설명 |
| `ask_teacher` | 체크 본문 | boolean | 선택 | — | 기본 `false`, `none_fit`과 함께만 | 후보를 다시 찾지 않고 선생님께 여쭤봄. `preferred_times`가 없으면 마지막으로 읽은 때를 전함 |
| `version` | 확정 본문 | integer | 필수 | 불가 | 1 이상 | 상담 후보 카드 판 |
| `slot_id` | 확정 본문 | integer | 필수 | 불가 | 학부모가 체크한 후보 | 확정할 시간 |
| `booking.id` | 확정 응답 | string(UUID) | 항상 | 불가 | — | 예약 ID |
| `booking.room` | 확정 응답 | string | 항상 | 불가 | — | 상담실 이름 |
| `booking.period` | 확정 응답 | object | 항상 | 불가 | `start` < `end` | 상담 시간 |
| `mode` | 확정 본문 | string | 선택 | null 가능 | `in_person`·`video` | 확정할 방식. 생략하면 보호자가 고른 방식, 그것도 없으면 대면 |
| `booking.mode` | 확정 응답 | string | 항상 | 불가 | `in_person`·`video` | 확정된 방식. 뒤에 예약 담임이 3.42에서 변경 |
| `booking.expected_end_at`·`expected_start_at`·`recording_started_at` | 확정 응답 | string 또는 null | 항상 | null 가능 | ISO 8601 | 요청 상세(3.7)의 같은 칸과 값·뜻이 같음 |

```http
POST /api/v1/requests/00000000-0000-4000-8000-000000000701/slot-choices
{ "slot_ids": [9001, 9003] }

HTTP/1.1 200 OK
{ "slots": [ { "id": 9001, "status": "chosen_by_parent" }, { "id": 9003, "status": "chosen_by_parent" } ],
  "request": { "id": "00000000-0000-4000-8000-000000000701", "status": "awaiting_review" } }
```

```http
POST /api/v1/cards/00000000-0000-4000-8000-000000000801/bookings
{ "version": 1, "slot_id": 9001 }

HTTP/1.1 200 OK
{ "booking": { "id": "00000000-0000-4000-8000-000000000901", "room": "상담실",
               "period": { "start": "2026-12-02T15:00:00+09:00", "end": "2026-12-02T15:30:00+09:00" } },
  "request": { "id": "00000000-0000-4000-8000-000000000701", "status": "sent_or_booked" } }
```

**오류**

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 403 | `FORBIDDEN_ROLE` | 교직원이 체크, 학부모·원장·카드 담당이 아닌 교사가 확정 |
| 404 | `NOT_FOUND` | 남의 요청, 다른 반 카드, 그 요청의 후보가 아닌 `slot_id` |
| 409 | `INVALID_TRANSITION` | 시간을 고를 단계(`needs_info`)가 아닌데 체크, 원장 보고 중 지시 전에 확정, 옛 방식(legacy)으로 접수한 상담에 `ask_teacher` |
| 409 | `SLOT_NOT_CHOSEN` | 학부모가 체크하지 않은 후보로 확정 |
| 409 | `SLOT_TAKEN` | 체크 때 다른 확정·유효 체크와 겹침. 확정 때 예약과 겹치면 충돌 후보만 버리고 재제안·알림까지 저장한 뒤 409. 화상 신청을 대면으로 확정하려다 막힌 때는 아무것도 바꾸지 않음 |
| 409 | `SLOT_PAST` | 시작 시각이 현재 시각 이하인 후보를 체크·확정 |
| 409 | `CARD_VERSION_CONFLICT` | 확정할 때 카드 판이 다름 |
| 422 | `VALIDATION_FAILED` | `slot_ids` 0개·4개 이상, `none_fit`인데 `preferred_times` 없음 |

### 3.5 민원 '확인했어요' — `POST /api/v1/requests/{request_id}/confirm`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 학부모가 민원 회신을 읽고 '확인했어요'를 누른다. 그러면 담임 받은함의 '확인 필요'로 올라가고, 이제 담임이 처리 완료를 누를 차례가 된다(FR-07) |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장) |
| ③ 경로·쿼리 | `request_id`(경로, UUID, 필수) |
| ④ 요청 본문 | 없음 |
| ⑤ 검증·권한 | 요청한 학부모만 누를 수 있다. 민원이 아니거나 아직 회신 전(`sent_or_booked`가 아님)이면 409 |
| ⑥ 정상 응답 | 200 + `request { status, parent_confirmed_at }`. 상태는 `sent_or_booked` 그대로 |
| ⑦ 오류 응답 | 401, 403(교직원), 404(남의 요청), 409 `INVALID_TRANSITION`(민원 아님·회신 전) |
| ⑧ 실행 규칙 | 다시 눌러도 처음 시각을 그대로 두고 200을 돌려준다(멱등). 담임에게 가는 `parent_confirmed` 알림도 한 번만 보낸다(`dedupe_key`) |

```json
{ "request": { "id": "00000000-0000-4000-8000-000000000702", "status": "sent_or_booked",
               "parent_confirmed_at": "2026-12-01T19:02:00+09:00" } }
```

### 3.6 알림장 보내기 — `POST /api/v1/daily-notes/send`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 담임이 그날 반 알림장을 한 번에 보낸다. 아이 한 명이라도 확인이 안 끝났으면 아무것도 보내지 않는다(FR-10) |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json` |
| ③ 경로·쿼리 | 없음 |
| ④ 요청 본문 | `classroom_id`(UUID, 필수, 우리 반), `note_date`(date, 필수, 오늘 또는 지난날) |
| ⑤ 검증·권한 | 그 반 담임만 보낼 수 있다(대체 담임은 기간 안). 원장은 보내지 않는다 |
| ⑥ 정상 응답 | 200 + `sent_count`. 아이마다 `daily_notes.status = sent`가 되고, 학부모에게 `note_sent` 알림이 간다 |
| ⑦ 오류 응답 | 403, 404, 409 `NOTE_BATCH_BLOCKED`(`details.blocked[] { note_id, child_id, open_checks[] }`), 422. 초안 작업이 queued·running·failed 상태여도 409 `NOTE_BATCH_BLOCKED`이고, 이때는 `details.blocked=[]`다. |
| ⑧ 실행 규칙 | 한 트랜잭션 안에서 반 전체를 잠그고 확인한 뒤 보낸다. 이미 보낸 알림장은 다시 보내지 않고, `sent_count`에서도 뺀다 |

```json
{ "error": { "code": "NOTE_BATCH_BLOCKED", "message": "확인이 안 끝난 알림장이 있어요.",
             "trace_id": "…", "details": { "blocked": [ { "note_id": "…", "child_id": "00000000-0000-4000-8000-000000000502",
             "open_checks": [ { "id": "c1", "item_key": "supplies", "kind": "date_check", "problem": "준비물 날짜가 식단표와 달라요", "sentence": "내일 실내화" } ] } ] } } }
```

초안 뒤 반에 들어온 아이처럼 알림장 자체가 없는 아이도 발송을 막는다. 이때 `details.blocked[]`의 해당 항목은 `{ note_id: null, child_id, status: "missing", open_checks: [] }`다. 기존 알림장 미확인 항목은 기존 `{ note_id, child_id, open_checks }` 모양을 유지한다. 반의 모든 아이 알림장이 `sent`이면 묶음 카드를 `done`으로 닫고, 같은 발송을 반복해도 카드 판·학부모 알림을 늘리지 않는다.

### 3.7 화면이 쓰는 조회 응답 칸

T12 화면 지도에 나온 화면들이 조회 응답에서 쓰는 칸을 여기에 모았다. 계약표 2장에도 같은 이름으로 실려 있다. 모두 서버가 조회할 때 채우는 칸이라 DB에 새로 더하는 칸은 없다.

**로그인·내 정보** (`POST /auth/login`, `GET /me`)

| 필드 | 타입 | 누구 | 설명 | DB |
| --- | --- | --- | --- | --- |
| `user.classroom_ids[]` | `string[](UUID)` | 담임 | 오늘 볼 수 있는 반. 대체 담임은 기간 안에 드는 반만, 원장·원감·학부모는 빈 목록 | `classroom_staff`(`valid_from`~`valid_to`) |
| `children[] { id, display_name, classroom_id }` | 목록 | 학부모 | 내 아이 | `child_guardians` → `children` |

**받은함 목록** (`GET /api/v1/cards`)

쿼리 파라미터는 아래 표와 같다. 화면의 종류 필터(전체·민원·상담·문의)는 카드 종류(`kind`)가 아니라 요청 유형(`request_type`)으로 받고, 상태 필터와 함께 적용한다. 긴급 건은 따로 필터를 두지 않고 '확인 필요' 맨 위에 올린다. `risk_level=urgent`는 API 조회 조건으로만 남긴다. `kind`는 `reply_draft`·`director_report` 같은 카드 종류를 가리켜서 화면에서 말하는 '종류'와 뜻이 다르기 때문이다.

| 파라미터 | 타입 | 필수 | 값 | 설명 |
| --- | --- | --- | --- | --- |
| `filter` | string | 선택 | `unassigned`·`needs_review`·`uncertain`·`on_hold`·`in_progress`·`done` | 받은함 필터 6개(분류 규칙은 3.12). 주지 않으면 끝나지 않은 카드 전부 |
| `request_type` | string | 선택 | `complaint`·`consultation`·`inquiry`·`all` | 종류 필터의 '민원·상담·문의'. `all`이거나 주지 않으면 '전체' |
| `risk_level` | string | 선택 | `urgent` | 긴급 카드만 조회. 화면 종류 필터에는 없음 |
| `kind` | string | 선택 | 카드 종류 6개 | 카드 종류로 거를 때(원장 보고만 보기 등) |
| `assignee` | string | 선택 | `me` | 내 담당만 |
| `page`·`size` | integer | 선택 | 기본 1·20, `size` 최대 100 | 목록 규칙(1.5) |

응답에는 건수를 두 가지 함께 준다. 상태 필터와 종류 필터가 한 화면(T12 T-01)에 같이 걸려서, 칩마다 숫자를 붙이려면 둘 다 있어야 하기 때문이다. `counts {}`는 상태 필터 6개의 건수로, `request_type`·`risk_level`을 주면 그 조건 안에서 센다. 반대로 `type_counts { all, complaint, consultation, inquiry }`는 종류별 건수이고, `filter`를 주면 그 상태 필터 안에서 센다. 필터와 건수는 모두 서버가 계산한다.

| 화면용 필드(`items[]`) | 타입 | 언제 | 설명 | DB |
| --- | --- | --- | --- | --- |
| `request_id` | string(UUID) | 요청이 있는 카드 | 알림장 묶음·규칙 제안 카드는 `null` | `cards.request_id` |
| `child_id`·`child_name`·`requester_name` | UUID·string·string 또는 null | 요청이 있는 카드 | 요청의 아이·보호자 현재 표시 이름이에요. 요청이 없으면 세 칸 모두 null, 아이가 없으면 아이 두 칸은 null이에요. 목록은 조인해서 한꺼번에 읽어요 | `requests.child_id` → `children.display_name`, `requests.requester_id` → `users.display_name` |
| `risk_category` | string | 긴급 요청만 | 긴급 사유 4가지(`child_safety`·`staff_attack`·`legal_external`·`privacy_leak`) | `requests.risk_category` |
| `repeat_count` | integer | 민원만 | 같은 반에서 최근 30일 안에 들어온 같은 주제 민원 수. `topic_key = other`면 `null` | 조회 때 셈(`requests_repeat_idx`) |
| `check { passed, issue_count }` | 객체 | 검사가 끝난 카드 | 검사 AI 결과 요약. 검사를 못 했으면 `null` | `cards.check_result` |
| `note_batch { input_id, draft_status, children[] }` | 객체 또는 null | 알림장 묶음 카드 | 현재 반 아이 전체와 `missing`을 포함한 상태 | `daily_note_inputs`·`children`·`daily_notes` 조회 |
| `parent_choice_count` | integer | 상담 후보 카드 | 학부모가 체크한 시간 수(지금 회차) | `consultation_slots`(`status = chosen_by_parent`) 개수 |
| `classroom { id, name }` | 객체 | 항상 | 반 이름. 원장 화면에서 반을 구분하려고 준다. 반이 없는 규칙 제안 카드는 null이다 | `requests.classroom_id` → `classrooms.name` |

알림장 묶음 카드(`daily_note_batch`)는 목록의 `items[].note_batch`와 상세의 `card.note_batch`에 `{ input_id, draft_status, children[] }`를 준다. `children[]`은 현재 같은 기관·반의 아이마다 `{ child_id, display_name, note_id, status }`다. 알림장이 없는 아이도 `note_id = null`, `status = "missing"`으로 포함한다. 실제 알림장 상태는 `draft`·`needs_check`·`ready`·`sent`이고, 다른 종류 카드는 `note_batch = null`이다. 초안 뒤에 들어온 아이를 숨기지 않기 위한 조회 값이며, 가짜 알림장 행을 저장하지 않는다.

목록의 `status_label`과 알림장 상세의 `card.status_label`은 초안 작업이 `queued`·`running`이면 "만드는 중", `failed`면 "만들기 실패 · 다시 만들기", 전원 템플릿(`all_children_template`)인 미완료 카드는 "AI가 못 만들었어요 · 직접 쓰거나 다시 만들기", 그 밖에 성공한 미완료 카드는 "확인 필요", 발송 완료 카드는 "완료"다. 다른 종류 카드의 상세 `card.status_label`은 null이다. 작업의 원래 상태는 `note_batch.draft_status`로도 구분한다.

**카드 상세** (`GET /api/v1/cards/{card_id}`)

| 화면용 필드 | 타입 | 언제 | 설명 | DB |
| --- | --- | --- | --- | --- |
| `request.child_id`·`request.child_name`·`request.requester_name` | UUID·string·string 또는 null | 요청이 있는 카드 | 목록과 같은 아이·보호자 이름이에요. `StaffRequest`를 쓰는 재분류 응답에도 함께 나가요. 요청이 없으면 request 자체가 null이에요 | 위 목록 규칙과 같음 |
| `messages[] { id, sender_type, sender_role, body, created_at }` | 목록 | 항상(요청 없으면 빈 목록) | 해당 요청의 전체 대화를 메시지 ID 오름차순으로 준다. 사람의 역할은 `parent`·`teacher`·`director`, AI·시스템 역할은 null이다. 카드의 기관·반·담당 권한을 먼저 검사한다 | `request_messages` → `users.role` |
| `card.note_batch`·`card.status_label` | 객체·string 또는 null | 알림장 묶음 카드 | 목록과 같은 반 아이별 상태·초안 진행/실패 표시 | 위 목록 규칙과 같음 |
| `card.after_booking` | boolean | 항상 | 상담 시간을 확정한 뒤 보호자가 이어 쓴 글의 답장 카드나 원장 보고 카드면 참이에요. 시간을 다시 잡는 동안에도 참이고, 상담이 끝났거나 취소됐으면 거짓이에요. 참이면 답장 카드는 답하기와 `complete`만 받고 원장 보고 카드는 지시를 받아요. 예약과 요청 상태는 바뀌지 않아요 | `consultation_bookings`·`cards` |
| `card.passed_over`·`card.next_card_id` | boolean·UUID 또는 null | 항상 | 보호자가 이어 써서 새 카드가 맡은 답장 카드면 참이고, 그 새 카드의 ID를 줘요. 참이면 `complete`가 409라서 화면은 마무리 단추 대신 새 카드로 가는 길을 보여요. 새 카드가 아직 없으면 ID는 null이에요 | `agent_dispatch.input_version`과 마지막 보호자 글 |
| `card.summary` | string | AI가 만든 카드 | AI 요약(`create_card`의 `summary`) | `cards.draft->>'summary'` |
| `card.draft.risk_reason` | string 또는 없음 | 긴급·판단 필요 요청의 카드 | 감독 AI가 쓴 긴급·판단 필요 이유 한 줄(최대 80자, 민감정보 가림). 화면은 값이 없으면 기본 문구를 쓴다. 마이그레이션 없이 회신·원장 보고·상담 후보 카드 초안에 남긴다 | `cards.draft->>'risk_reason'` |
| `card.check_result { passed, issues, attempt }` | 객체 또는 null | 검사 결과가 있을 때 | passed는 boolean, attempt는 검사 횟수(integer), issues는 아래 모양의 목록이며 없으면 []. 요청 백엔드는 그래프가 준 검사 결과와 부가 칸(memory_unavailable 등)을 그대로 저장한다 | `cards.check_result` |
| `card.check_result.issues[] { field, problem }` | object[] | 검사 지적이 있을 때 | field는 검사 항목(string: 출처·날짜·대상·누락·민감정보), problem은 사람이 읽는 설명(string). 예: `[{"field":"출처","problem":"자료 답변을 확인하지 못했어요."}]` | `cards.check_result->'issues'` |
| `evidence[].is_current` | boolean | 근거가 있을 때 | 근거 문서가 지금 판이면 참. 옛 판(`superseded`)이거나 충돌 확인 대기(`conflict_pending`)이거나 적용 기간이 지난 문서면 거짓. 초안 근거의 같은 chunk_id는 저장 전에 첫 인용·점수만 남기고 순서대로 rank를 매긴다 | `documents.status`·`effective_to` |
| `evidence[].source_kind` | string | 근거가 있을 때 | `document`(원 자료 인용) 또는 `director_instruction`(선생님에게만 보이는 원장님 지시). 화면은 `document`만 세어 "원 자료 N개"라고 적어요 |
| `warnings[]` | string[] | 항상(없으면 빈 목록) | 화면 경고. `stale_evidence`(옛 판 근거가 있음) · `no_evidence`(근거 없음) · `law_unchecked`(법령 확인 못 함) · `check_unavailable`(검사 못 함) · `notify_failed`(교직원 알림을 못 만듦) | `evidence[].is_current`, 자료 AI 결과(`cards.draft`), `cards.check_result` |
| `parent_choices[] { slot_id, period, room, chosen_at, hold_expires_at }` | 목록 | 상담 후보 카드 | 학부모가 체크한 시간. `hold_expires_at` = `chosen_at` + 24시간 | `consultation_slots`(`chosen_by_parent`) |
| `rule { id, reason_code, rule_text, status }` | 객체 | `kind = rule_proposal` | 개인 규칙 제안 내용. 켜기·거절은 20번 API | `cards.subject_id` → `memory_rules` |
| `escalation_note { text, by, at }` | 객체 또는 null | 교직원 카드 상세 | 같은 업무에서 마지막으로 원장님께 물은 말·작성자(id, display_name)·시각. 입력은 결정 API의 선택 reason_text(최대 500자), 비웠으면 null. 앞 승인은 보존하고 보호자 응답·AI 입력·근거에는 넣지 않아요 | 같은 요청·같은 배정의 `approvals`(`decision = escalate`) |
| `director_instruction { text, by, at }` | 객체 | 원장 지시가 있는 원장 보고·담임 카드 상세 | 원장 지시 메모 | 같은 요청에 딸린 원장 보고 카드에 남은 `approvals`(`decision = instruct`)의 `reason_text`·`decided_by`·`created_at` |

**요청 상세(학부모)** (`GET /api/v1/requests/{request_id}`, 3.2 응답의 칸)

| 화면용 필드 | 타입 | 언제 | 설명 | DB |
| --- | --- | --- | --- | --- |
| `consultation.slots[] { id, period, room, status }` | 목록 | 상담 요청 | 후보 시각과 상담실(3.2와 같음). 방식은 후보가 아닌 확정 예약의 칸이다 | `consultation_slots`, `rooms.name` |
| `consultation.cancellations[] { id, booking_id, period, mode, reason, cancelled_by, cancelled_at, rescheduled }` | 목록 | 상담 요청 | 취소한 상담을 오래된 순으로. 없으면 빈 목록. 화면이 대화와 시각순으로 섞어 보여줘요(3.70) | `events`(`action = cancelled`), `consultation_bookings` |
| `consultation.booking { id, room, period, mode, expected_end_at, expected_start_at, recording_started_at }` | 객체 또는 null | 상담 예약 확정 뒤 | `mode`는 `in_person`(대면)·`video`(화상), 기본 대면. 비밀 방 이름·접속 주소는 넣지 않으며, 주소는 참여자가 3.43에서 받는다. `expected_end_at`은 담임이 알린 이 상담의 예상 종료, `expected_start_at`은 앞 상담이 늦어질 때 이 상담의 예상 시작, `recording_started_at`은 녹음 중일 때 켠 시각(3.69)이다. 해당하지 않으면 셋 다 null이고, 앞 상담이 누구의 것인지는 주지 않는다 | `consultation_bookings`, `rooms.name` |
| `consultation.requested_mode` | string 또는 null | 상담 요청 | 보호자가 신청 때 고른 방식(`in_person`·`video`). 고르지 않았거나 다른 글에서 이어진 상담이면 null. 담임 카드 상세에는 최상위 `requested_mode`로 준다 | `requests.consult_mode` |
| `consultation.open_hours { opens, closes }` | 객체 또는 null | 상담 요청 | 원이 상담을 받는 시간(쉬는 날이 아닌 평일). 예: `09:00`·`18:00` | 원 설정 |
| `consultation.outside_hours` | boolean | 상담 요청 | 마지막으로 후보를 찾을 때 바란 때가 모두 상담 시간 밖이면 true. 화면이 까닭과 '선생님께 여쭤보기'를 보여 준다 | `events.detail` |
| `consultation.asked_teacher` | boolean | 상담 요청 | 선생님께 여쭤보고 답을 기다리는 중이면 true | `cards`(열린 `reply_draft`) |
| `consultation.question` | string 또는 null | 상담 요청 | 고를 시간이 없을 때 보호자에게 묻는 말. 물을 것이 없으면 null | `cards.draft` |
| `consultation.wishes[] { text, at }` | 목록 | 상담 요청 | 후보가 맞지 않아 보호자가 다시 알린 때, 보낸 순서대로 | `events.detail` |
| `request.hold_until` | date | 보류 중 | 보류 예정일(3.2와 같음). 이유는 주지 않음 | `cards.hold_until` |
| `rejection { reason_code, reason_text }` | 객체 | 반려된 요청 | 반려 이유. T04 2장의 학부모 표시 문구 '처리할 수 없는 요청이에요 (이유)'에 들어간다. 담임이 반려할 때는 이 글이 학부모에게 보인다는 안내를 담임 화면에 띄워야 한다 | `approvals`(`decision = dismiss`) |
| `sources[] { document_title, location, effective_from }` | 목록 | 회신이 나간 문의·민원 | 답변 출처. 학부모에게 공개된 문서(`visibility`가 `parents`·`all`)만. 법령(`doc_type = law`) 근거는 담임이 승인한 답변 글에 그 법령 이름이 실제로 들어 있을 때만 나간다(담임 카드에는 항상 보임) | 승인된 카드의 `card_evidence` → `document_chunks` → `documents` |

**알림장** (`GET /api/v1/daily-notes`의 `content`, `open_checks[]`)

목록의 각 알림장은 `input_id`(UUID, 필수)를 함께 준다. 원래 담임 입력 묶음(`daily_note_inputs.id`)이므로 화면은 별도 POST 없이 작업 상태 조회·재생성 주소에 쓸 수 있다. 같은 묶음의 아이들은 같은 input_id를 가지며 날짜·반이 다른 묶음과는 구분된다. 이 칸은 목록에만 추가하며 알림장 PATCH 응답은 기존 모양을 유지한다.

`daily_notes.content`(`jsonb`)의 모양을 정한다. 줄마다 값과 출처가 따로 들어 있어서 화면은 둘을 함께 보여 줄 수 있다.

```json
{
  "items": [
    { "key": "day", "label": "오늘 하루", "value": "블록 놀이와 바깥 산책을 했어요.", "source": { "type": "teacher_input" } },
    { "key": "meal", "label": "식사", "value": "점심 카레라이스를 다 먹었어요.",
      "source": { "type": "document", "document_id": "…", "document_title": "12월 식단표" } },
    { "key": "supplies", "label": "준비물", "value": "내일 실내화", "source": { "type": "teacher_input" } }
  ]
}
```

| 필드 | 값 | 설명 |
| --- | --- | --- |
| `items[].key` | `day`·`meal`·`medication`·`pickup`·`supplies`·`child`·`inquiry` | 줄 종류. `child`는 아이별 메모를 풀어 쓴 줄로 출처는 `teacher_input` 또는 `photo`(UUID `photo_id` 필수)이며, 메모가 없거나 공백뿐이면 이 줄도 없다. 투약·귀가는 `medication`·`pickup` 줄로 잇고, 이 줄들의 출처는 `request`다. 문의는 #406부터 알림장에 넣지 않고 받은함에서만 다루므로 새 초안에는 `inquiry` 줄이 생기지 않는다. `inquiry`는 그 전에 저장한 알림장을 고칠 수 있게 남긴 값이다. 투약·귀가를 실제로 확인하는 일은 3.27에서 다루고, 현재 상태는 응답의 request_status로 보여 준다 |
| `items[].source.type` | `teacher_input`·`document`·`request`·`photo` | 순서대로 담임 입력(`daily_note_inputs`), 원 자료(식단·일정), 학부모 투약·귀가 요청, 아이별 사진 근거(`photo_id` 필수) |
| `items[].source.document_id`·`document_title` | — | `document`일 때 |
| `items[].source.request_id` | — | `request`일 때 |
| `open_checks[] { id, item_key, kind, problem, action?, sentence, request_id? }` | — | 확인할 항목. `id`·`item_key`·`kind`·`problem`은 필수이고, 그중 `problem`은 무엇이 문제인지 한 줄로, 화면 제목으로 그대로 보인다. `action`은 선생님이 할 일 한 줄(선택, 없으면 null)이다. 둘 다 검사 AI가 자기 말로 쓰고, 코드가 만드는 확인은 코드 문구를 쓴다. `sentence`는 문제가 걸린 초안 문장이며 없으면 null이다. `request_id`는 선택 칸(UUID)이라 생략하거나 null로 둘 수 있고, 보호자 요청 누락일 때 해당 요청 ID를 넣는다. `resolved_checks[]`에는 `id`만 보낸다 |
| `open_checks[].kind` | `not_in_memo`·`sensitive`·`other_child`·`date_check`·`absent`·`draft_failed`·`check_failed`·`request_missed`·`return_limit` | 화면에 띄울 행동 버튼 종류. 순서대로 메모에 없음·보내기 전 선생님 확인(일반)·다른 아이·날짜 확인·결석·아이 초안 실패·검사 실패·보호자 요청 누락·AI 수정 한도 초과. 무엇이 문제인지는 `problem`이 말한다 |

`return_limit`의 `problem` 예시는 "AI가 두 번 고쳐도 남은 문제가 있어요", `action`은 "직접 확인해 주세요"다. 다른 확인 항목과 함께 해결해야 `ready`로 확인하고 발송할 수 있다. 그래프가 백엔드에서 아직 지원하지 않는 문자열 종류를 주면 백엔드는 초안을 보존하고 그 항목의 `kind`만 일반 확인인 `sensitive`로 바꾼다. `problem`·`action`은 그대로 살리고, 원래 종류 이름은 로그에만 남긴다. 나머지 형식·출처 검증은 그대로 적용하며 `end`·`handoff_reason`은 저장하지 않는다.

학부모가 받는 알림장(`sent`)의 `open_checks`는 늘 빈 목록이다(DB 제약).

### 3.8 로그인·내 정보 — `POST /api/v1/auth/login`, `GET /api/v1/me`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 아이디·휴대폰 로그인으로 토큰을 받고, 내 정보에서 현재 소속·담당 반·아이·활성 소속 목록을 확인한다(FR-01). |
| ② 요청 헤더 | 로그인은 `Content-Type: application/json`, 내 정보는 `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | 없음. |
| ④ 요청 본문 | 로그인만 `login_id`·`password`를 받고, 내 정보는 본문이 없다. |
| ⑤ 검증·권한 | 휴대폰 로그인은 accounts의 비밀번호·사용 여부를, 시연 아이디는 기존 users의 비밀번호·사용 여부를, 내 정보는 JWT 서명·만료·토큰 판·기관·역할·사용 여부를 확인한다. |
| ⑥ 정상 응답 | 200. 로그인은 `access_token`·`token_type`·`user`·`children`·`account_token`·`account`·`memberships`·`refresh_token`·`refresh_expires_at`, 내 정보는 `user`·`children`·`memberships`. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | JWT는 HS256을 쓰고 기본 수명은 12시간이며, `iat`도 넣는다. 반·아이 관계는 조회할 때 다시 구한다. 휴대폰 로그인은 활성 소속 중 마지막 사용(없으면 첫 소속)을 고른다. 소속이 없으면 access_token·user는 null, children·memberships는 빈 배열이다. 계정 토큰은 1시간이며, 시연 아이디는 account_token·account=null, memberships=[현재 소속]이다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `login_id` | 로그인 본문 | string | 필수 | 불가 | 1~64자 | 휴대폰 번호 또는 기존 시연·QA 아이디 |
| `password` | 로그인 본문 | string | 필수 | 불가 | 1~128자 | 데모 전용 비밀번호는 `demo1234` |
| `access_token`·`token_type` | 로그인 응답 | string/null·string | 항상 | 토큰 null 가능 | JWT·`bearer` | 소속이 없으면 토큰 null |
| `refresh_token` | 로그인·소속 전환·카카오 로그인·재발급 응답 | string/null | 항상 | 정상 로그인은 값 있음 | kind=refresh JWT | 소속이 없어도 계정 기준 발급 |
| `refresh_expires_at` | 로그인·소속 전환·카카오 로그인·재발급 응답 | datetime/null | 항상 | 정상 로그인은 값 있음 | ISO 8601 UTC | 기본 30일, 재발급 시 연장 |
| `user` | 응답 | object/null | 항상 | 로그인에서만 null 가능 | `id`·`role`·`display_name`·`org_id`·`classroom_ids[]` | 역할은 `parent`·`teacher`·`director` |
| `user.consents_complete` | 응답 | boolean | 항상 | 불가 | 현재 약관 판의 전 항목 완료 여부 | [제안] 동의 화면 진입 판단, 로그인·내 정보 모두 포함 |
| `user.classroom_ids[]`·`children[]` | 응답 | 목록 | 항상 | 빈 목록 가능 | 역할별 값·아이 객체 모양은 3.7 참고 | 담임은 반, 학부모는 아이; 나머지는 빈 목록 |
| `user.classrooms[]` | 로그인·내 정보 응답 | object[] | 항상 | 빈 목록 가능 | `{id: UUID, name: string}`, `classroom_ids`와 같은 반들 | 담임만 현재 담당 반의 ID·이름. 대체 담임은 배정 기간 안인 반만, 학부모·원장은 빈 목록 |

| `account_token`·`account` | 로그인 응답 | string/null·object/null | 항상 | 시연 아이디는 null | 계정은 `id,phone,display_name` | 소속 없는 사람도 계정 토큰을 받아요 |
| `memberships[]` | 로그인·내 정보 응답 | 목록 | 항상 | 빈 목록 가능 | `user_id,org_id,org_name,role` | 활성 소속, 최근 사용 순 |
| `children[].birth_date` | 로그인·내 정보 응답 | date/null | 항상 | 과거 명단은 null 가능 | YYYY-MM-DD | 원아의 가상 생년월일도 시드해요 |

```http
POST /api/v1/auth/login
{"login_id": "parent01", "password": "demo1234"}
HTTP/1.1 200 OK
{"user": {"id": "00000000-0000-4000-8000-000000000401", "role": "parent", "display_name": "하늘이 보호자", "org_id": "00000000-0000-4000-8000-000000000001", "classroom_ids": [], "classrooms": [], "consents_complete": true}, "children": [{"id": "00000000-0000-4000-8000-000000000501", "display_name": "하늘", "classroom_id": "00000000-0000-4000-8000-000000000101", "birth_date": "2022-01-01", "profile_photo": null}], "access_token": "…", "refresh_token": "…", "refresh_expires_at": "2027-01-01T03:00:00Z", "token_type": "bearer", "memberships": [{"user_id": "00000000-0000-4000-8000-000000000401", "org_id": "00000000-0000-4000-8000-000000000001", "org_name": "가상 햇살유치원", "role": "parent"}], "account_token": null, "account": null}
GET /api/v1/me
HTTP/1.1 200 OK
{"user": {"id": "00000000-0000-4000-8000-000000000401", "role": "parent", "display_name": "하늘이 보호자", "org_id": "00000000-0000-4000-8000-000000000001", "classroom_ids": [], "classrooms": [], "consents_complete": true}, "children": [{"id": "00000000-0000-4000-8000-000000000501", "display_name": "하늘", "classroom_id": "00000000-0000-4000-8000-000000000101", "birth_date": "2022-01-01", "profile_photo": null}], "memberships": [{"user_id": "00000000-0000-4000-8000-000000000401", "org_id": "00000000-0000-4000-8000-000000000001", "org_name": "가상 햇살유치원", "role": "parent"}]}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 로그인 실패·비활성 계정, 내 정보의 토큰 문제 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.9 요청 목록 — `GET /api/v1/requests`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 학부모는 자기 요청과 다음 할 일을, 교직원은 담당 범위의 모든 유형 요청과 답변 주체를 봐요(FR-02). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | 아래 쿼리 필드. |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | 학부모는 같은 기관의 본인 요청을 봐요. 담임은 오늘 유효한 classroom_staff의 반 요청과 재배정받은 카드의 요청(상세 5번과 같은 예외), 원장은 같은 기관 전체를 봐요. 범위 밖 classroom_id는 404예요. |
| ⑥ 정상 응답 | 200 + `items[]`·`total`·`page`·`size`. 해당 요청이 없으면 빈 목록. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 조회할 때 보류 만료와 상담 시간 만료를 반영하고, 정렬한 뒤 쪽을 나눈다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `status` | 쿼리 | string | 선택 | 생략 가능 | 3.2의 요청 상태 11개 | 생략하면 모든 상태 |
| `page`·`size` | 쿼리 | integer | 선택 | 불가 | 기본 1·20, page ≥ 1, size 1~100 | 쪽 나누기 |
| `sort` | 쿼리 | string | 선택 | 불가 | `-created_at`(기본)·`created_at`·`-updated_at`·`updated_at` | 생성·변경 시각 순 |
| `answered_by`·`classroom_id`·`type` | 쿼리 | string·UUID·string | 선택 | 생략 가능 | agent·staff / 담당 범위 반 / 등록 유형 5개 | 교직원 필터예요. 학부모는 유효한 값을 보내도 무시하고, 잘못된 타입·허용 값은 422로 막아요. |
| `items[].id`·`type`·`title`·`status`·`status_label`·`updated_at` | 응답 | UUID·string·datetime | 항상 | title은 null 가능 | 등록 유형 5개·상태 11개 | 본인 요청의 요약 |
| `items[].next_action` | 응답 | string | 항상 | null 가능 | 정보 보완·시간 선택·민원 회신 확인 | needs_info면 보완 또는 시간 선택, 확인하지 않은 민원 회신이 있으면 확인 안내 |
| `items[].hold_until` | 응답 | date | 항상 | null 가능 | 보류 카드의 예정일 | 할 일이나 보류가 없으면 해당 칸은 null |
| `items[].child_id`·`child_name` | 응답 | UUID·string | 항상 | null 가능 | 요청한 아이 | 아이가 둘 이상인 가정에서 투약·귀가를 아이별로 나눠 보여요. 상세의 `request`에도 같은 칸이 있어요 |
| `total`·`page`·`size` | 응답 | integer | 항상 | 불가 | 전체 건수·요청한 쪽·크기 | 목록 공통 칸 |

학부모는 기존 `RequestList` 모양을 그대로 받아요. 교직원은 `StaffRequestList`로 같은 요약 칸에 `classroom_id`·`requester_name`·`answered_by`·`intent`를 더 받아요. `intent`는 감독 AI가 분류 때 정한 알림(notice)/부탁(ask)이고, 투약·귀가는 늘 ask, 분류 전·모델 실패 인계는 null이에요. 카드 목록 항목과 카드 상세 request에도 같은 칸이 있고, 학부모 응답에는 넣지 않아요. 반·아이가 없는 요청도 원장은 볼 수 있고 classroom_id·아이 두 칸은 null이 될 수 있어요. 이름은 현재 표시 이름이에요. 교직원 `status_label`은 `staff_label`을 써요. `next_action`은 투약·귀가의 received면 confirm, assigned면 complete, 나머지는 null이에요. `hold_until`은 기존 보류 예정일이에요.

`answered_by=agent`는 `out_of_scope_answered` 이력이 있는 요청이에요. 서비스가 할 수 없는 질문에 정해진 문구로 바로 안내한 건이고 AI가 쓴 답은 아니에요(화면에는 '바로 안내'처럼 보여 줘요). 그 밖에 현재 상태나 이력이 `sent_or_booked`·`completed`까지 간 요청은 staff, 아직 답하지 않았으면 null이에요. 답변 뒤 대화가 이어져도 이력을 유지해요. AI 바로 안내는 카드 없이도 이 목록에서 찾아요.

A 설계는 권한 밖 안내를 `checked` 이력의 `scope_notice_kind`로 남기고 요청 상태를 원장 보고(`escalated`)로 둬요. 그래서 `answered_by`를 아래처럼 정해요.

| A 설계에서 안내가 나간 요청 | `answered_by` |
| --- | --- |
| 안내만 나갔고 담임이 처리할 카드가 없음(원장 보고 카드는 있어도 됨) | agent |
| 담임이 처리할 카드가 있고 아직 답하지 않음(다른 문의가 섞인 글, 다른 선생님 상담, 안내 뒤 이어 쓴 글) | null |
| 안내 뒤에 교직원이 답을 보냄 | staff |

A 설계의 원비·환불 글은 H7 자동 안내로 끝내지 않아요. 문의·민원에는 원장 담당의 빈 회신 카드와 고정 안내를 만들고, 상담 항목은 담임 시간 제안을 유지하면서 원장 보고 카드와 고정 안내를 더해요. `scope_notice_kind='fee'`로 안내를 한 번만 기록하며 활동 중인 원장이 없으면 약속 안내를 보내지 않아요. 다른 권한 밖 종류의 기존 동작은 그대로예요.

```http
GET /api/v1/requests?status=needs_info
HTTP/1.1 200 OK
{"total": 1, "page": 1, "size": 20, "items": [{"id": "00000000-0000-4000-8000-000000000701", "type": "consultation", "title": "아이 친구 관계 상담", "status": "needs_info", "status_label": "시간을 골라 주세요", "updated_at": "2026-11-18T10:00:00+09:00", "next_action": "시간을 골라 주세요", "hold_until": null, "child_id": "00000000-0000-4000-8000-000000000301", "child_name": "김하늘"}]}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 교직원이 담당 범위 밖 classroom_id를 보냄 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.10 대화 이어 쓰기 — `POST /api/v1/requests/{request_id}/messages`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 학부모가 진행 중인 요청에 설명을 더한다(FR-02). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json`. |
| ③ 경로·쿼리 | `request_id`(UUID, 필수). |
| ④ 요청 본문 | `body`(아래 표). |
| ⑤ 검증·권한 | 본인 요청에만 쓸 수 있고, `completed`·`rejected`인 요청은 409로 막는다. |
| ⑥ 정상 응답 | 201 + `message`. 다음 상태는 요청 상세(3.2)에서 확인한다. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 추가 글은 `message_added` 이력으로 남긴다. 문의·민원 회신 뒤(`sent_or_booked`)의 추가 글은 아래 규칙으로 회신 카드를 다시 열고 `awaiting_review`로 돌린다. 다른 상태에서는 AI를 다시 실행하지 않고 상태별 담당자 알림을 만든다. 투약·귀가는 입력 판을 올리고 확인을 풀어 `received`로 돌리며 `care_requested` 알림을 보낸다. 해당 요청 줄이 있는 미발송 알림장에는 `sensitive` 확인을 다시 만들고 `needs_check`로 돌린다. "보호자가 요청에 글을 더 남겼어요 / 새 글을 읽고 이 줄이 맞는지 확인해 주세요"로 안내하며, 새 글에서 수치·인계자를 추출하지 않고 기존 구조화 입력으로 줄을 만든다. 확인 항목을 풀기 전에는 일반 확인·발송이 409이고, 이미 보낸 알림장은 유지한다. |

| 글을 더한 당시 상태 | 문의·민원·상담의 처리 |
| --- | --- |
| `received`·`classified`·`assigned` | 추가 알림 없음. AI가 만든 카드 상세의 `messages[]`에서 대화를 읽는다. |
| `awaiting_review`·`on_hold`·`escalated`·상담 아닌 `needs_info` | 같은 요청의 열린 카드(`done`·`rejected` 제외) 담당자마다 `parent_message` 알림을 하나씩 보낸다. 담당자가 없으면 원장에게 보낸다. 상태는 그대로다. 에이전트가 나눠 처리한 요청이 `on_hold`면 보류한 카드를 닫고 `received`로 돌린다. 보류한 질문과 새 글은 새 카드로 나온다. |
| 상담 `needs_info`·`sent_or_booked` | 담임(없으면 원장)에게 `parent_message`만 보낸다. 상담 후보·예약과 카드 상태는 그대로다. 에이전트가 나눠 처리한 요청이 `sent_or_booked`면 예약은 두고 담임이 답할 빈 `reply_draft`를 하나 만든다. |
| 문의·민원 `sent_or_booked` | 최신 `reply_draft`를 다시 열어 판을 1 올리고 닫힌 시각·보류 예정일을 지운다. `draft.text`는 빈 문자열, `check_result`는 null, 직전 발송 글은 `draft.previous_text`로 남긴다. 커밋 뒤 처음 초안과 같은 일꾼이 새 글까지 넣은 대화로 답변 AI 초안을 다시 써 `draft.text`·`check_result`·근거를 채우고 판을 1 더 올린다(답변 AI가 꺼져 있거나 그새 담임이 손댄 카드는 손대지 않는다. 처음 초안과 같은 규칙(5.7)이라 충돌·실패면 빈 초안 그대로, 근거 없음은 검사 AI를 통과한 솔직한 답만 싣고 아니면 빈 초안이다. 글을 싣지 못하면 판은 그대로 두고 `check_result`와 AI 메모 `draft.teacher_note`만 바꾼다). 카드가 없으면 현재 유효한 담임에게 초안 없는 회신 카드를 새로 만들고, 담임이 없으면 `unassigned`다. 학부모 확인을 지우고 요청을 `awaiting_review`로 돌려 `new_card` 알림을 보낸다(담당 없으면 원장). |

`parent_message` 제목은 “학부모가 글을 더 남겼어요”다. 다시 연 카드의 빈 초안을 그대로 `approve`하면 기존 규칙대로 409 `INVALID_TRANSITION`이다. 담임은 `edit_approve`에 직접 쓴 `edited_content.text`를 넣어야 보낼 수 있다. 이전 발송 글은 요청 대화에도 그대로 남는다.

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `request_id` | 경로 | string(UUID) | 필수 | 불가 | 본인 요청 | 대화를 이을 요청 |
| `body` | 본문 | string | 필수 | 불가 | 1~2,000자 | 추가 설명; 공백만 있는 글은 422로 거절해요 |
| `message.id` | 응답 | integer | 항상 | 불가 | 서버 발급 | 메시지 ID |
| `message.sender_type`·`body`·`created_at` | 응답 | string·datetime | 항상 | 불가 | sender_type은 `user` | 저장한 글과 시각 |
| `message.sender_role` | 응답 | string | 항상 | 불가 | `parent` | 메시지를 쓴 사람의 역할. 이 API는 학부모만 부르므로 항상 `parent`다 |

```http
POST /api/v1/requests/00000000-0000-4000-8000-000000000702/messages
{"body": "버스 도착 시각을 더 알려드릴게요."}
HTTP/1.1 201 Created
{"message": {"id": 1071, "sender_type": "user", "sender_role": "parent", "body": "버스 도착 시각을 더 알려드릴게요.", "created_at": "2026-11-18T10:00:00+09:00"}}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 409 | `INVALID_TRANSITION` | 끝난 요청에 글을 더함 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.11 알림 목록·읽음 — `GET /api/v1/notifications`, `POST /api/v1/notifications/{notification_id}/read`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 내 알림을 보고, 읽은 시각을 남긴다(FR-12). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | 목록은 page·size·sort, 읽음은 정수 notification_id. |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | 로그인한 모든 역할이 쓴다. 같은 기관의 본인 알림 가운데 deliver_after가 지난 것만 보이고, 읽음도 이 범위 안에서 찾는다. |
| ⑥ 정상 응답 | 목록 200 + 쪽 나눈 items[], 읽음 200 + notification. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 모의 발송기는 조회할 때 pending 알림을 sent로 바꾼다. 읽음을 여러 번 보내도 read_at은 처음 값을 유지한다. 예약된 알림은 정한 시각이 오기 전까지 목록과 읽음 양쪽에서 뺀다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `page`·`size` | 쿼리 | integer | 선택 | 불가 | 기본 1·20, page ≥ 1, size 1~100 | 쪽 나누기 |
| `sort` | 쿼리 | string | 선택 | 불가 | `-created_at`(기본)·`created_at` | 내림차순·오름차순 |
| `notification_id` | 읽음 경로 | integer | 필수 | 불가 | 목록에서 받은 ID | 0 이하도 형식상 정수로 보고, 해당 알림이 없으면 404 |
| `items[].id`·`kind`·`title` | 목록 응답 | integer·string | 항상 | 불가 | kind에 parent_message(“학부모가 글을 더 남겼어요”)를 포함하며, 상담 알림 consultation_ending·consultation_delayed, 투약·귀가 알림 care_requested·care_confirmed·care_rejected·cancelled도 포함하며, note_corrected("알림장이 고쳐졌어요", 3.30) 정정 알림도 준다. 문의·상담 위험에도 urgent_complaint·uncertain_complaint라는 이름을 그대로 쓴다. 제목만 '긴급 문의'·'분류 확인이 필요한 상담'처럼 요청 유형에 맞춘다 | 알림 종류와 제목 |
| `items[].body`·`request_id`·`subject_type`·`subject_id` | 목록 응답 | string·UUID | 항상 | null 가능 | 알림장 알림은 subject_type=`daily_note`, 얼굴 확인 알림은 `feed_photo`·사진 UUID(3.52) | 내용과 연결 대상 |
| `items[].child_name` | 목록 응답 | string | 항상 | null 가능 | 요청·알림장·아이 사진에 매인 알림이면 그 아이 이름, 아니면 null. 받는 사람이 지금 그 요청이나 아이를 볼 수 없으면 null이다. 앱 안 목록에만 있고 폰 푸시 글(제목·본문)에는 넣지 않는다 | 아이가 둘 이상인 집에서 어느 아이 소식인지 |
| `items[].request_type`·`request_title` | 목록 응답 | string | 항상 | null 가능 | 요청에 매인 알림이면 그 요청 종류(inquiry 등)와 보호자 글 첫 줄(요청 제목), 아니면 null. 받는 사람이 지금 그 요청을 볼 수 없으면(담임 기간이 끝나고 카드도 넘긴 선생님) null이다. 앱 안 목록에만 있고 폰 푸시 글에는 넣지 않는다 | 알림만 보고도 어느 글의 일인지 |
| `items[].photo_date` | 목록 응답 | string(date) | class_photo_failed만 | 생략 가능 | 정리하지 못한 사진의 활동 날짜(YYYY-MM-DD). 알림을 만든 이력에서 읽고, 이력을 찾지 못하면 생략한다. 읽음 응답에는 없다 | 그날 사진 화면으로 바로 연다 |
| `items[].read_at`·`deliver_after` | 목록 응답 | datetime | 항상 | read_at만 null 가능 | 한국 시간 포함 | 읽은 시각과 노출 시각; 읽음 응답의 notification도 같은 모양 |
| `total`·`page`·`size` | 응답 | integer | 항상 | 불가 | 전체 건수·요청한 쪽·크기 | 목록 공통 칸 |

보호자 연결 요청은 `join_requested`("보호자 연결 요청이 왔어요")이며 본문은 "아이 이름 보호자 연결 요청이 왔어요."예요. 현재 담임들(없으면 활성 원장들)이 3.62의 대기 목록을 확인해요.

사진 얼굴 확인은 `photo_face_candidate`("혹시 우리 아이인가요?")로 현재 1등 후보 아이 보호자에게만 알린다. 3.52의 확인 목록·버튼으로 연결한다. 실패 사진은 `class_photo_failed`("사진을 다시 올려 주세요")로 알린다. 예: "11월 30일 사진 2장을 정리하지 못했어요. 사진을 다시 올려 주세요." 받는 사람은 현재 담임들이고, 담임이 없으면 원장이다. 상담 확정은 `consultation_booked`("상담 예약 확정", 본문은 한국 날짜·시간), 재배정은 새 담당에게 `reassigned`("요청이 배정됐어요")로 알린다. 반려(`dismiss`)의 `rejected` 알림 본문은 6장 사유 코드의 표시 이름과 선택한 `reason_text`를 ` · `로 잇는다. 예를 들어 `policy`만 있으면 "원 방침과 다름", `other`와 이유 글이 있으면 "기타 · 이유 글"이다. 원문 사유 코드는 본문에 쓰지 않는다.

[제안] 앱을 닫아 둔 사람도 제때 움직일 수 있게 네 가지 알림을 더해요. 제목·본문에 아이 이름·약 이름·사유는 넣지 않아요.

| kind | 제목 | 받는 사람 · 언제 |
| --- | --- | --- |
| `consultation_starting` | 곧 상담이 시작돼요 | 확정 상담 시작 10분 전, 담임과 신청 보호자(그보다 늦게 잡히면 바로 한 번). 본문은 "HH:MM에 상담이 시작돼요." 시작 전에 취소되면 안 가고, 시간이 바뀌면 새 시각으로 다시 가요(6.6.2) |
| `class_photo_published` | 우리 아이 사진이 왔어요 | 담임이 반 사진을 가정에 보내면(3.51) 그 사진을 받을 수 있는 보호자에게만. 숨긴 아이·동의 안 한 아이 집에는 가지 않고, 아이마다 하루 한 줄(`subject_type="child"`, `subject_id`=아이). 이미 보낸 사진만 다시 보내면 안 가요 |
| `join_approved` | 아이와 연결됐어요 | 담임·원장이 보호자 연결을 승인하면(3.62) 그 보호자에게. 거절은 원의 사용자가 아직 없어 알림이 없어요 |
| `care_handled` | 원장님이 요청을 처리했어요 | 담임이 아닌 사람이 투약·귀가를 확인·완료·반려하면 원래 담당 교사(없으면 담임)에게 바로 |

[제안] 선생님이 투약·귀가 완료를 되돌리면(`care-decisions`의 `undo`, 이유 `reason_text` 필수) 요청한 보호자에게 `care_undone`("선생님이 완료를 되돌렸어요")이 가요. 완료 알림을 받은 보호자가 약을 먹었거나 아이가 인계된 줄 알지 않게 하려는 거예요. 본문은 "선생님이 투약 완료를 되돌렸어요. 아직 투약 전이에요. 이유: (선생님이 적은 이유)"이고, 귀가면 '투약' 자리가 '하원'이에요. `request_id`가 그 요청이라 누르면 요청 화면이 열려요. 보내는 때는 같은 요청의 다른 투약·귀가 알림과 같아요(6.6).

[제안] 원 소식을 올리며 '보호자에게 알림 보내기'를 켜면 원의 보호자에게 `org_post`가 가고, 끄면 알림을 만들지 않아요(DB 0077).

```http
GET /api/v1/notifications?size=1
HTTP/1.1 200 OK
{"total": 2, "page": 1, "size": 1, "items": [{"id": 1013, "kind": "needs_info", "title": "정보가 더 필요해요", "body": "시간을 골라 주세요", "request_id": "00000000-0000-4000-8000-000000000701", "subject_type": null, "subject_id": null, "read_at": null, "deliver_after": "2026-11-18T10:00:00+09:00"}]}
POST /api/v1/notifications/1013/read
HTTP/1.1 200 OK
{"notification": {"id": 1013, "kind": "needs_info", "read_at": "2026-11-18T10:00:00+09:00", "deliver_after": "2026-11-18T10:00:00+09:00"}}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |


### 3.12 받은함 — `GET /api/v1/cards`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 담임·원장이 받은함 카드와 필터별 건수를 본다(FR-09). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | 파라미터와 화면용으로 더한 칸은 3.7 참고. sort는 받지 않는다. |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | 담임은 현재 담당 반 카드나 본인에게 배정된 카드를, 원장은 같은 기관 전체를 본다. |
| ⑥ 정상 응답 | 200 + items[]·counts·type_counts·total·page·size. filter를 생략하면 done을 뺀다. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 만료를 반영한 뒤 긴급 우선 → due_at이 있는 카드 우선 → due_at 오름차순 → 카드 UUID 문자열 순으로 정렬한다. [제안] `filter=done`만 `finished_at`이 최근인 것부터(같으면 카드 UUID 문자열 순) 준다. 방금 보낸 답이 맨 위에 있어야 잘 갔는지 바로 볼 수 있어서다. 완료된 카드라도 기한이 지났으면 is_delayed 값 자체는 참일 수 있다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `filter`·`request_type`·`risk_level`·`kind`·`assignee`·`page`·`size` | 쿼리 | 3.7 참고 | 선택 | 생략 가능 | 3.7 참고 | 기본 size=20, 최대 100 |
| `items[].id`·`kind`·`status`·`version`·`title` | 응답 | UUID·string·integer | 항상 | 불가 | 카드 종류 6개, version ≥ 1 | status는 카드 내부 값 |
| `items[].status_label`·`request_type`·`urgency`·`is_urgent` | 응답 | string·boolean | 항상 | request_type은 `inquiry`·`consultation`·`complaint`·`medication`·`pickup`(투약·귀가는 원장 보고 카드), request_type·urgency는 null 가능 | is_urgent는 요청의 risk_level이 urgent인지 여부. 위험 등급이 없는 투약·귀가는 urgency로 봄 | 표시 이름은 요청 상태 기준 |
| `items[].assignee`·`due_at`·`is_delayed`·`hold_until` | 응답 | object·datetime·boolean·date | 항상 | is_delayed 외 null 가능 | assignee={id, display_name, role}; role은 teacher 또는 director; due_at < 현재면 지연 | 화면용 더한 칸은 3.7 참고 |
| `items[].received_at`·`finished_at` | 응답 | datetime | 항상 | finished_at은 null 가능 | [제안] received_at = 이 글이 받은함에 들어온 시각(카드를 만든 때). finished_at = `done`에 들어간 시각: 카드를 끝냈거나 거절했으면 카드가 닫힌 때, 아니면 요청이 완료·반려된 때. `done`이 아닌 칸의 글은 null | 화면이 '받은 시각'·'끝난 시각'을 보일 때 써요 |
| `counts` | 응답 | object(integer) | 항상 | 불가 | 필터 6개를 모두 넣고 없으면 0 | 역할·risk_level·kind·assignee·request_type 조건 안에서, filter를 적용하기 전에 카드 수를 셈 |
| `type_counts` | 응답 | object(integer) | 항상 | 불가 | all·complaint·consultation·inquiry | 역할·risk_level·kind·assignee·filter 조건 안에서, request_type을 적용하기 전에 셈 |
| `total`·`page`·`size` | 응답 | integer | 항상 | 불가 | 전체 건수·요청한 쪽·크기 | 목록 공통 칸 |

카드마다 아래 순서로 따져서 처음 맞는 필터 하나에만 넣는다. ① 끝난 카드·요청은 `done`(단, 회신한 민원의 reply_draft 중 거절되지 않은 것은 처리 완료 전까지 예외) ② 카드나 요청이 보류 중이면 `on_hold` ③ 담당이 없으면 `unassigned` ④ 요청이 `escalated`인 `reply_draft`는 위험 등급에 관계없이 `in_progress` ⑤ 위험 등급이 uncertain이면 `uncertain` ⑥ awaiting_review·escalated, 학부모가 확인한 회신 민원, 요청 없는 카드, 투약·귀가 요청의 원장 보고는 `needs_review` ⑦ 나머지는 `in_progress`. 원장 대기 중인 회신 카드는 목록과 상세의 `request.status_label`에 "원장 확인 중"을 표시하며, 원장 보고 카드는 기존 표시·필터를 유지한다. 원장 지시나 원장의 일반 재분류로 `awaiting_review`가 되면 회신 카드는 기존 위험 등급에 맞는 필터로 돌아간다. DB 뷰는 0013 마이그레이션으로 바꾼다.
종류 건수도 요청 수가 아니라 카드 수다. `type_counts.all`은 요청 없는 카드까지 세므로 세 유형 건수를 더한 값보다 클 수 있다. 완료 카드는 counts에는 들어가지만, type_counts에서는 filter가 없을 때 빠진다.

```http
GET /api/v1/cards?filter=needs_review&request_type=complaint&page=3&size=1
HTTP/1.1 200 OK
{"items": [{"id": "00000000-0000-4000-8000-000000000802", "kind": "reply_draft", "version": 1, "request_type": "complaint", "is_urgent": false}], "counts": {"unassigned": 0, "needs_review": 3, "uncertain": 2, "on_hold": 1, "in_progress": 0, "done": 0}, "type_counts": {"complaint": 3, "consultation": 0, "inquiry": 0, "all": 4}, "total": 3, "page": 3, "size": 1}
```


| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.13 카드 상세·교직원 스트림 — `GET /api/v1/cards/{card_id}`, `GET …/stream`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 교직원이 초안·근거·위험·전체 이력을 보고, 스트림으로 단계·초안 글자·카드를 받는다(FR-04·07·09·11, NFR-10). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). 스트림은 `Accept: text/event-stream`을 보내고 fetch 스트림으로 읽는다. |
| ③ 경로·쿼리 | card_id(UUID, 필수). |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | 담임은 담당 반 카드나 본인에게 배정된 카드를, 원장은 같은 기관 전체를 본다. 학부모는 403, 범위 밖은 404. |
| ⑥ 정상 응답 | 상세는 200 + 아래 칸. 스트림은 200 text/event-stream, Cache-Control: no-cache. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 조회할 때 해당 요청의 만료를 반영한다. 모의 스트림은 classifying→searching→drafting→checking 단계, text를 12자씩 나눈 token, card, done 순으로 재생한다. text가 없으면 token을 보내지 않고, 요청 없는 카드면 done.request_status가 null이다. 이벤트 간격은 기본 300ms이고, 연결할 때마다 다시 재생한다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `card_id` | 경로 | string(UUID) | 필수 | 불가 | 권한 범위 안 | 상세·스트림 공통 |
| `card.id`·`kind`·`status`·`version`·`summary`·`draft`·`check_result`·`check_attempts` | 응답 | UUID·string·integer·object | 항상 | check_result만 null 가능 | draft는 객체, check_attempts는 검사 횟수 | summary 등 화면용 칸은 3.7 참고 |
| `request` | 응답 | object | 항상 | null 가능 | 3.2 요약 + body·risk_level·risk_category·repeat_count·classroom_id | 요청 없는 카드면 null |
| `messages[]` | 응답 | object[] | 항상 | 빈 목록 가능 | id·sender_type·sender_role·body·created_at(3.2와 같음) | 요청의 전체 대화. 요청 없는 카드면 빈 목록 |
| `evidence[]`·`warnings[]`·`parent_choices[]`·`rule`·`director_instruction` | 응답 | 목록·object | 항상 | rule·director_instruction은 null 가능 | 3.7 참고 | 근거·경고·선택 시간·규칙·원장 지시 |
| `cancellations[]`·`parent_wish`·`previous_request` | 응답 | 목록·object | 항상 | 빈 목록·null 가능 | 상담 카드가 앞뒤 사정을 알게 하는 칸. `cancellations[]`는 이 상담의 취소·시간 바꾸기 기록(요청 상세의 `consultation.cancellations`와 같은 모양: 원래 시간·이유·누가·다시 잡기 여부), `parent_wish {text, at}`은 보호자가 '맞는 시간이 없어요'로 마지막에 적은 글, `previous_request {id, type, title, body, status, created_at, cancellations[]}`는 끝난 요청을 이어서 새로 보냈을 때의 앞 요청(같은 반일 때만) | 취소·바꾸기 기록·희망 글·앞 요청 |
| `timeline[]` | 응답 | object[] | 항상 | 빈 목록 가능 | id·action·request_id·card_id·agent_name·actor_type·actor_id·from_status·to_status·detail·created_at | 같은 요청의 이력 또는 해당 카드의 이력을 저장 순서대로 |
| `stage`·`token`·`card`·`done` | SSE data | object | 이벤트별 | request_status는 null 가능 | {stage, at}·{text}·{id, status, version}·{request_status} | token·card는 교직원만 받음 |

```http
GET /api/v1/cards/00000000-0000-4000-8000-000000000802
HTTP/1.1 200 OK
{"card": {"id": "00000000-0000-4000-8000-000000000802", "kind": "reply_draft", "status": "pending", "version": 1, "summary": "등원 버스가 늦었어요", "draft": {"summary": "등원 버스가 늦었어요", "text": "(모의 초안) 말씀해 주셔서 감사합니다. 확인해서 다시 안내드릴게요.", "no_evidence": false}}, "messages": [{"id": 1001, "sender_type": "user", "sender_role": "parent", "body": "등원 버스가 늦었어요", "created_at": "2026-11-18T09:00:00+09:00"}], "warnings": [], "parent_choices": [], "rule": null, "director_instruction": null}
GET /api/v1/cards/00000000-0000-4000-8000-000000000802/stream
HTTP/1.1 200 OK
Content-Type: text/event-stream
event: token
data: {"text": "(모의 초안) 말씀해 "}

event: card
data: {"id": "00000000-0000-4000-8000-000000000802", "status": "pending", "version": 1}

event: done
data: {"request_status": "awaiting_review"}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.14 위험 등급 다시 분류 — `POST /api/v1/cards/{card_id}/reclassify`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 교직원이 문의·민원의 위험 등급을 일반 또는 긴급으로 다시 정한다(FR-03·07). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json`. |
| ③ 경로·쿼리 | card_id(UUID, 필수). |
| ④ 요청 본문 | 아래 필드 표. |
| ⑤ 검증·권한 | 담임·원장만 호출할 수 있고, 원장 보고 카드는 원장만 다룬다. 요청은 문의·민원이면서 awaiting_review·escalated 상태여야 하고, 판도 확인한다. 다만 대상을 uncertain으로만 좁히지는 않는다. 상담은 담임이 시간을 확정하는 흐름이라 재분류하지 않는다. 상담을 재분류하려는 요청에는 409를 돌려준다. |
| ⑥ 정상 응답 | 200 + 교직원용 request. 응답에 card가 없으니 새 판은 카드 상세에서 받는다. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 일반으로 바꾸면 risk_category를 지운다. 열린 원장 보고 카드가 있을 때 담임이 호출하면 위험 등급만 바꾸고 escalated는 그대로 둔다. 담임 혼자 원장 단계를 건너뛰고 발송하는 일을 막기 위해서다(#284). 원장이 일반으로 내리면 열린 원장 보고 카드를 done으로 닫고, risk_reclassified 이력에 그 카드 ID를 남긴 뒤 요청을 awaiting_review로 바꾼다. 이렇게 escalated에서 담임 회신 단계로 돌아오는 경우에는 회신 카드 담당자에게 그 회신 카드로 이어지는 new_card 알림을 한 번 남긴다. 열린 보고 카드가 없으면 일반은 awaiting_review로 바꾸고, 긴급은 원장 보고 카드를 확보한 뒤 escalated로 바꾼다. 공통으로 같은 요청 카드의 due_at을 접수 시각 기준으로 다시 계산하고, 호출한 카드와 이번에 닫은 보고 카드의 판을 각각 1 올린다. 일반·판단 필요에서 긴급으로 올리면 열린 reply_draft의 text를 비우고 check_result를 null로 지우며 그 회신 카드의 판도 1 올린다(호출 대상이면 한 번만). 완료·반려한 옛 회신은 보존한다. 초안은 새로 만들지 않으며, 그 밖의 재분류에서는 new_card 알림을 만들지 않는다. 사람이 올린 escalated 이력의 detail.reason은 manual이고, risk_reclassified.detail.reason에는 사람이 적은 이유를 그대로 남긴다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `card_id` | 경로 | string(UUID) | 필수 | 불가 | 권한 범위 안 | 위험 등급을 바꿀 카드 |
| `version` | 본문 | integer | 필수 | 불가 | 1 이상 | 화면이 본 카드 판 |
| `risk_level` | 본문 | string | 필수 | 불가 | `normal`·`urgent` | 새 등급 |
| `risk_category` | 본문 | string | 긴급이면 필수 | 일반은 null 가능 | `child_safety`·`staff_attack`·`legal_external`·`privacy_leak` | 일반이면 보내도 저장하지 않음 |
| `reason` | 본문 | string | 필수 | 불가 | 1~500자, 공백만 불가 | 처리 이유 |
| `request` | 응답 | object | 항상 | 불가 | 3.13 교직원 요청과 같은 모양 | risk_level·risk_category·status 등을 돌려줌 |

```http
POST /api/v1/cards/00000000-0000-4000-8000-000000000802/reclassify
{"version": 1, "risk_level": "normal", "reason": "일반 민원으로 확인함"}
HTTP/1.1 200 OK
{"request": {"id": "00000000-0000-4000-8000-000000000702", "risk_level": "normal", "risk_category": null, "status": "awaiting_review", "status_label": "확인 필요"}}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 409 | `CARD_VERSION_CONFLICT`·`INVALID_TRANSITION` | 판 불일치(details.current_version)·민원 아님·상태가 맞지 않음 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.15 원장 보고 지시 — `POST /api/v1/cards/{card_id}/instructions`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 원장이 끝나지 않은 글에 담임에게 할 말을 남긴다. 담임이 올린 보고 카드라면 그 말이 지시가 되어 담임에게 처리를 넘긴다(FR-07). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json`. |
| ③ 경로·쿼리 | card_id(UUID, 같은 기관의 끝나지 않은 카드). |
| ④ 요청 본문 | version·instruction. |
| ⑤ 검증·권한 | 역할은 director만. 카드는 같은 기관의 director_report이면서 pending·in_review 상태여야 하고, 요청은 escalated여야 한다. 상담 시간을 확정한 뒤 이어 쓴 글의 보고(`card.after_booking`이 참)는 요청 상태와 상관없이 받고, 요청 상태를 바꾸지 않는다. 담임이 이미 답했으면 그 답장 카드를 비워 다시 연다. 판과 함께, 같은 판에 이미 내린 결정이 있는지도 확인한다. |
| ⑥ 정상 응답 | 200 + done 카드(판 +1)·awaiting_review 요청·next_card_id=null. 회신 담당이 없으면 next_action="reassign"과 재배정 안내 message, 담당이 있으면 두 칸은 null. |
| ⑤ 검증·권한 | 역할은 director만. 카드와 요청이 끝나지 않았으면 종류·담당·보류와 관계없이 남길 수 있다. 끝난 글, 급한지 아직 정하지 않은 보고, 원장 보고가 열려 있는 글의 답장 카드는 409로 막고 message에 까닭과 다음에 할 일을 적는다. 판과 함께, 같은 판에 이미 내린 결정이 있는지도 확인한다. |
| ⑥ 정상 응답 | 보고 카드에 지시하면 200 + done 카드(판 +1)·awaiting_review 요청·next_card_id=null. 그 밖의 글이면 카드 판만 +1이고 카드·요청 상태는 그대로다. 보고 카드의 회신 담당이 없으면 next_action="reassign"과 재배정 안내 message, 담당이 있으면 두 칸은 null. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 결정은 instruct로, 지시 내용은 reason_text로 기록한다. 같은 요청의 원장 보고 카드와 회신 카드 상세 director_instruction에 최신 지시의 본문·작성자·시각을 함께 제공한다. 목록은 기존 요약 계약을 유지하고 지시 본문은 상세에서 조회한다. pending·in_review뿐 아니라 unassigned 회신 카드에도 지시를 붙인다. 회신 카드는 미배정 상태·담당 없음 그대로 두고, 응답의 next_action="reassign"과 message="지시를 남겼어요. 회신 카드를 담당 선생님에게 재배정해 주세요."로 다음 행동을 안내한다. 회신 카드의 판과 초안은 바꾸지 않고, 승인·발송은 따로 한다. 보고가 아닌 글에 남긴 말은 상태·담당·초안·멈춘 까닭을 바꾸지 않는다. 담당 선생님에게 new_card 알림을 보내고 말의 내용은 알림·이력·보호자 화면·AI 입력에 싣지 않는다. 그 전에 글을 열어 둔 담임이 결정을 보내면 409 `CARD_VERSION_CONFLICT`와 함께 `details.director_instruction=true`를 준다. 지시를 마친 보고 카드는 같은 글의 답장 카드가 이어받으므로 카드 목록과 현황의 done_today에서 뺀다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `card_id` | 경로 | string(UUID) | 필수 | 불가 | 끝나지 않은 카드 | 받은함에서 받은 ID |
| `version` | 본문 | integer | 필수 | 불가 | 1 이상 | 화면이 본 카드 판 |
| `instruction` | 본문 | string | 필수 | 불가 | 1~500자, 공백만 불가 | 원장 지시 |
| `card.id`·`status`·`version` | 응답 | UUID·string·integer | 항상 | 불가 | 보고 카드는 status=`done`, 그 밖은 원래 상태 | 카드와 새 판 |
| `request`·`next_card_id` | 응답 | object·UUID | 항상 | next_card_id는 null | request={id, status, parent_confirmed_at} | 보고에 지시하면 awaiting_review, 그 밖은 원래 상태 |
| `next_action`·`message` | 응답 | string | 항상 | 담당 있으면 null | next_action은 reassign 또는 null | 미배정 회신은 재배정 안내 문구를 함께 돌려줌 |

```http
POST /api/v1/cards/{card_id}/instructions
{"version": 1, "instruction": "운행 시각을 확인하고 보호자에게 안내해 주세요."}
HTTP/1.1 200 OK
{"card": {"id": "…", "status": "done", "version": 2}, "request": {"id": "00000000-0000-4000-8000-000000000702", "status": "awaiting_review", "parent_confirmed_at": null}, "next_card_id": null, "next_action": null, "message": null}
```


| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 409 | `ALREADY_DECIDED`·`CARD_VERSION_CONFLICT`·`INVALID_TRANSITION` | 같은 판의 기존 결정·판 불일치·끝난 글이거나 다른 자리에서 지시할 글(message에 까닭) |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.16 담당 재배정 — `POST /api/v1/cards/{card_id}/reassign`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 원장이 카드 담당자를 바꾸고 이유를 남긴다(FR-09·19). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json`. |
| ③ 경로·쿼리 | card_id(UUID, 필수). |
| ④ 요청 본문 | assignee_id·reason. version은 받지 않는다. |
| ⑤ 검증·권한 | director만. 배정 대상은 같은 기관의 활성 teacher여야 한다(고를 목록은 API 70, 3.38). director_report 카드나 done·rejected 카드는 재배정하지 못한다. |
| ⑥ 정상 응답 | 200 + card { assignee { id, display_name, role }, version }. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 카드의 담당과 연결된 요청의 담당을 함께 바꾸고 카드 판을 1 올린다. unassigned 카드는 pending으로 바꾼다. 새 담당에게 reassigned("요청이 배정됐어요") 알림을 남긴다. 예약 확정 전 상담의 proposed·chosen_by_parent 후보는 새 담당의 바쁜 시간·확정 예약(지연 종료 시각 포함)과 다시 비교해 겹치는 것만 discarded로 버리고, 남은 후보의 teacher_id를 바꾼 뒤 버린 수만큼 다음 회차에서 가능한 후보를 채운다. 겹치지 않는 시각·체크는 보존하되, 학부모 체크를 버렸으면 남은 체크도 풀고 요청을 needs_info로 돌려 기존 needs_info 알림으로 다시 선택을 안내한다. 열린 후보가 없던 상담은 최대 세 개를 새로 계산하고 같은 안내를 남긴다. 그 밖의 요청 상태와 기한도 그대로 둔다. 다른 반 교사에게도 배정할 수 있고, 이력에는 from·to·reason을 남긴다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `card_id` | 경로 | string(UUID) | 필수 | 불가 | 처리 가능한 카드 | 배정할 카드 |
| `assignee_id` | 본문 | string(UUID) | 필수 | 불가 | 같은 기관의 활성 teacher | 새 담당자 |
| `reason` | 본문 | string | 필수 | 불가 | 1~500자, 공백만 불가 | 처리 이유 |
| `card.assignee` | 응답 | object | 항상 | 불가 | id(UUID)·display_name(string)·role(teacher 또는 director) | 새 담당자 |
| `card.version` | 응답 | integer | 항상 | 불가 | 이전 판 +1 | 다음 결정에 쓸 판 |

```http
POST /api/v1/cards/00000000-0000-4000-8000-000000000802/reassign
{"assignee_id": "00000000-0000-4000-8000-000000000202", "reason": "담당자 부재로 재배정함"}
HTTP/1.1 200 OK
{"card": {"assignee": {"id": "00000000-0000-4000-8000-000000000202", "display_name": "햇님반 선생님"}, "version": 3}}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 카드 범위 밖·대상 없음·다른 기관·비활성·교사 아님 |
| 409 | `INVALID_TRANSITION` | 원장 보고·개인 규칙 제안·끝난 카드 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.17 개인 규칙 제안 켜기·거절 — `POST /api/v1/memory-rules/{rule_id}/decision`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 규칙 주인이 제안을 켜거나 거절한다(FR-06). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json`. |
| ③ 경로·쿼리 | rule_id(UUID, 필수). |
| ④ 요청 본문 | decision. |
| ⑤ 검증·권한 | 로그인한 규칙 주인만. 같은 기관인지, 규칙 주인인지는 검사하지만 역할이 다르다는 이유만으로 403을 내지는 않는다. activate·decline은 proposed 규칙만, off는 active 규칙만 받는다. 그 밖은 409 INVALID_TRANSITION. |
| ⑥ 정상 응답 | 200 + rule { id, status }. activate는 active, decline은 declined, off는 off. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 연결된 제안 카드를 done으로 바꾸고 판을 1 올린다. 켜면 approve, 거절하면 reject로 결정과 이력을 남긴다. 같은 규칙을 다시 요청하면 409다. 모의 상담 후보에는 규칙을 적용하지 않는다. |

DB 모드도 같은 결정 계약을 쓴다. 카드를 거절하거나 반려한 이유는 결정한 담임의 기억에 저장하는데, 이때 출처 요청이 속한 반의 아이 이름을 가린다. 반이 없으면 같은 기관 전체의 아이 이름을 본다. 이름은 앞에 한글이 없고 뒤에 글 끝·공백·문장부호나 조사·호칭이 올 때만 가리며, 다른 낱말 안에 섞인 글자는 그대로 둔다. 지우지 않은 기억 가운데 최근 90일 안에 같은 코드가 세 건 이상이면 제안 카드 하나를 만든다(90일이 지난 거절은 세지 않는다). 같은 주인·같은 코드에 decline 결정이 있었다면, 마지막 decline 뒤로 최근 90일 안의 새 기억이 세 건 쌓여야 다시 제안한다. 개인 규칙 제안은 재배정하지 않고, 주인에게 근무 시간을 기준으로 new_card 알림을 남긴다. 세 건이 쌓이면 기억 AI가 그 거절 글들을 읽고 공통된 바람이 있을 때만 규칙 문장과 `rule_json`(상담 시간 조건 `after`·`before`·`weekdays`)을 제안한다. `other`도 AI가 같은 바람인지 판단한다. 코드는 규칙 문장의 길이·아이 이름·민감정보와 `rule_json` 형식만 검사한다. 거절 이유나 규칙 문장에 건강·가정사 단서가 있으면 그 문장만 기억 안전 확인에 다시 묻고, 개인 사실이 남았거나 확인하지 못한 문장은 기억하거나 제안하지 않는다(거절 이유는 거절이 저장된 뒤에 확인한다). 기억 모델이 없거나 실패하면 규칙을 제안하지 않는다. 상담 계산은 `active` 상태인 `slot_unavailable` 규칙의 시간 조건만 읽고, `weekdays`가 있으면 그 요일에만 적용한다.

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `rule_id` | 경로 | string(UUID) | 필수 | 불가 | 본인 규칙 | 카드 상세 rule.id |
| `decision` | 본문 | string | 필수 | 불가 | `activate`·`decline`·`off` | 켜기·거절·켜 둔 규칙 끄기(FR-20) |
| `rule.id` | 응답 | string(UUID) | 항상 | 불가 | 요청한 규칙 ID | 결정 대상 |
| `rule.status` | 응답 | string | 항상 | 불가 | `active`·`declined` | 저장한 상태 |

```http
POST /api/v1/memory-rules/00000000-0000-4000-8000-000000000d01/decision
{"decision": "activate"}
HTTP/1.1 200 OK
{"rule": {"id": "00000000-0000-4000-8000-000000000d01", "status": "active"}}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 409 | `INVALID_TRANSITION` | proposed가 아닌 규칙, 같은 결정의 반복 포함 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

### 3.18 원장 현황 — `GET /api/v1/overview`

식단 할 일(`menu_tasks`)을 더해요. 확인이 필요한 자료(`documents`, 자료 id와 title)와 금요일부터 다음 주 등원일 중 끼니가 빈 날짜(`missing`), 답을 기다리는 알레르기 물음이 있는 자료(`questions`, id·title과 품목 수 `count`)예요. 해당 없는 자료에는 할 일을 만들지 않아요. 다른 자료와 다르게 적힌 곳과 맞춰 보지 못한 자료는 `document_tasks`에 있어요(3.23.2).

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 원장이 기관 전체의 대기·지연·처리 결과와 재배정 이력을 본다(FR-09·19). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | 없음. |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | director만. 모든 집계는 같은 기관 안에서 한다. |
| ⑥ 정상 응답 | 200 + 아래 숫자 5개·reassignments[]·eval[]. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 집계하기 전에 만료를 먼저 반영한다. 숫자는 카드 단위로 세지만 completed_unconfirmed만은 다르다. 최근 30일 안에 닫힌 done 카드의 요청 ID를 중복 없이 모은 뒤, 그중 민원이면서 completed이고 학부모가 아직 확인하지 않은 요청을 센다. 모의 eval은 빈 목록이다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `unassigned` | 응답 | integer | 항상 | 불가 | 받은함 필터 unassigned인 카드 수 | 미배정 |
| `waiting`·`delayed` | 응답 | integer | 항상 | 불가 | pending·in_review·on_hold 수 / 그중 due_at이 지난 수 | 대기·지연 |
| `done_today` | 응답 | integer | 항상 | 불가 | status=done이고 closed_at의 한국 날짜가 오늘 | 오늘 닫은 카드 수; 요청 완료 수와 다름 |
| `completed_unconfirmed` | 응답 | integer | 항상 | 불가 | 위 실행 규칙; 최근 30일 | 학부모 미확인 완료 요청 수 |
| `reassignments[]` | 응답 | object[] | 항상 | 빈 목록 가능 | card_id·from(null 가능)·to·reason·at | 기관의 전체 재배정 이력, 저장 순서 |
| `eval[]` | 응답 | object[] | 항상 | 빈 목록 가능 | suite·requested_model·returned_model(null 가능)·passed·total·started_at | 평가 결과; 모의 값은 [] |

```http
GET /api/v1/overview
HTTP/1.1 200 OK
{"unassigned": 1, "waiting": 8, "delayed": 0, "done_today": 1, "completed_unconfirmed": 0, "reassignments": [], "eval": []}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |

### 3.19 알림장 초안 만들기·진행 상태 — `POST /api/v1/daily-notes/drafts`, `GET …/drafts/{input_id}`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 담임이 반 전체 알림장 초안을 만들고 작업 상태를 확인한다(FR-10). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json`; 상태 조회는 본문 없음. |
| ③ 경로·쿼리 | 상태 조회에만 input_id(UUID, 필수). |
| ④ 요청 본문 | 생성할 때 classroom_id·note_date·supplies를 보내고, activities 또는 activity_items[] 중 하나 이상을 보낸다. child_memos[]는 선택이다. 둘 다 보내면 activity_items의 글(`text`)만 줄바꿈으로 이은 글을 activities에 저장한다. |
| ⑤ 검증·권한 | teacher만, 현재 담당 반에 대해서만 호출할 수 있다. note_date는 오늘이나 지난날이어야 한다. 같은 반·날짜의 작업이 이미 있으면 입력 내용이 달라도 기존 작업을 돌려준다. |
| ⑥ 정상 응답 | 생성은 202, 중복은 200, 상태 조회는 200이고, 셋 다 input_id·draft_status·error를 담는다. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 202를 받은 뒤 작업 상태는 GET /daily-notes/drafts/{input_id}로, 아이별 결과는 GET /daily-notes?classroom_id=&date=(3.20)로 확인한다. 모의 생성은 바로 succeeded가 되지만, activities에 [실패]가 들어 있으면 failed가 된다. 실패한 경우에도 작업과 확인 카드는 남는다. 첫 생성 실패에는 아이별 알림장이 없고, 다시 만들기 실패에는 기존 알림장을 보존한다. 워커 큐 등록(`publish`)이 실패해도 입력을 `queued`에 남기지 않고 `failed`로 바꾸며 반 카드에 `tool_failed` 이력과 `detail.detected_failure = "queue_error"`를 남긴다. 담임이 다시 만들기로 재접수한다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `input_id` | 조회 경로·응답 | string(UUID) | 조회·응답 필수 | 불가 | 접수 응답에서 받은 값 | 상태 조회 키 |
| `classroom_id` | 생성 본문 | string(UUID) | 필수 | 불가 | 현재 담당 반 | 초안을 만들 반 |
| `note_date` | 생성 본문 | date | 필수 | 불가 | YYYY-MM-DD, 오늘 또는 지난날 | 알림 날짜 |
| `activities` | 생성 본문 | string 또는 null | activity_items가 비면 필수 | 생략·null 가능, 단독 사용 때 공백뿐인 글 불가 | 직접 보낸 글은 1~2,000자 | activity_items가 있으면 그 묶음으로 만든 글을 우선 저장 |
| `activity_items[]` | 생성 본문 | object[] | 선택 | 빈 목록 가능 | 최대 6개, 생략하면 [] | 확인한 활동 묶음. activities와 이 목록이 모두 비면 422 |
| `activity_items[].title`·`text` | 생성 본문 | string | 항목마다 필수 | 공백뿐인 글 불가 | 제목 1~50자, 글 1~500자 | 저장 글은 항목 순서대로 글(`text`)만 줄바꿈으로 이음(제목은 넣지 않음, v0.22.3) |
| `activity_items[].sources` | 생성 본문 | string[] | 항목마다 필수 | 빈 목록 가능 | teacher_text·daily_record·photo·teacher만 허용 | 선생님이 후보를 직접 확인하면 화면이 teacher를 더함 |
| `activity_items[].confirmed` | 생성 본문 | boolean | 항목마다 필수 | 불가 | 전부 true여야 함 | false가 하나라도 있으면 422 ACTIVITY_UNCONFIRMED |
| `activity_items[].cover_photo_id` | 생성 본문 | UUID 또는 null | 선택 | 생략·null 가능 | 같은 원·반·날짜의 removed 아닌 class_photos, 서로 다른 대표 사진 최대 3장 | 입력의 모든 아이 알림장에 공통으로 붙음. 같은 사진을 재사용하면 첫 활동 제목이 caption |
| `activity_items[].photo_ids` | 생성 본문 | UUID[] | 선택 | 빈 목록 가능 | 생략하면 [] | 후보 사진 연결 정보로 저장, 대표 사진·파일 권한은 cover_photo_id로 결정 |
| `supplies` | 생성 본문 | string | 필수 | 빈 문자열 가능 | 최대 2,000자 | 준비물이 없어도 칸은 보냄. 비우면 다음 등원일 가정통신문에서 찾고, "없음"이면 줄을 만들지 않음. 쓴 글은 통신문과 어긋나도 줄에 그대로 남고 `open_checks`에 `date_check`가 붙음 |
| `child_memos[]` | 생성 본문 | object[] | 선택 | 빈 목록 가능 | 생략하면 [] | 아이별 메모 |
| `child_memos[].child_id` | 생성 본문 | string(UUID) | 항목마다 필수 | 불가 | 그 반 아이, 중복 불가 | 다른 반·다른 기관 아이거나 없는 아이면 422이고, details.child_id에 그 ID가 온다 |
| `child_memos[].memo` | 생성 본문 | string | 항목마다 필수 | 빈 문자열 불가 | 1~500자 | 모의 생성은 원문을 그대로 child 줄에 넣고, 공백뿐이면 줄을 만들지 않는다 |
| `draft_status`·`error` | 응답 | string·object | 항상 | error는 null 가능 | queued·running·succeeded·failed; 오류는 {code, message} | 실패 조회도 200, 모의 오류 코드는 UPSTREAM_UNAVAILABLE |

초안을 만드는 입구 함수의 전체 입력은 `{ input_id, note_date, classroom, activities, activity_items, supplies, children, roster_names, menu }`이고, 이 중 `menu`는 `{ document_id, title, text }` 또는 null이다. `roster_names`는 반 전체 아이 이름이며, 부분 재생성으로 `children`을 걸러도 유지한다(3.26). 아이별 입력은 `{ child_id, display_name, memo, requests: [{ request_id, type, text, result_line, care }] }`다. `requests`는 클라이언트가 보내지 않고 서버가 모은다. 같은 기관·반·아이의 보호자가 보낸 `medication`·`pickup` 요청 가운데 `created_at`의 한국 날짜가 `note_date`인 것을 모으며, 해당 요청이 없으면 빈 목록이다. 문의·상담·민원은 답이 있어야 끝나는 일이라 알림장에 넣지 않고 받은함에서만 다룬다(알림장은 아이의 하루·식사·투약·귀가·준비물, 기획서 FR-14). 각 항목의 `text`에는 보호자 요청 본문이 들어간다. DB 모드의 실행기(runner)도 이 입구를 같은 모양으로 부른다.

0033의 activity_items는 JSON 배열로 저장한다. runner와 mock 작성기 입력에는 제목·글·sources·confirmed만 남기고 사진 ID·얼굴 태그는 넘기지 않는다. 작성 AI에는 activities 글을 쓰고, 검사 AI에는 activity_items도 함께 보내 알림장 문장이 근거에 이어지는지 대조한다. 작성·검사 프롬프트 모두 사진만으로 확인되지 않은 활동·감정을 쓰지 않도록 지시한다. 영민이 활동 글의 날짜를 추출하는 경로도 같은 activities를 쓴다.

모의·DB 초안의 투약·귀가 줄은 코드가 `care_view()`의 구조화 입력과 완료 기록으로 만들고, `key`·`label: 보호자 요청`·`source: { type: request, request_id }`는 유지한다. 쓰기·검사 AI에는 돌봄 요청과 그 줄을 보내지 않는다(11/28 멘토링의 투약 오기 위험 반영). 투약 완료 기록이 없으면 요청임을 밝히며 완료 사실을 쓰지 않고, 완료했으면 저장된 결과 한 줄을 붙인다. 약 이름·양·시간이 빠졌으면 보호자 원문을 그대로 쓴다. 투약은 완료 여부와 관계없이 `sensitive` 확인이 남으며, 미완료이면 요청에서 완료 표시를 안내하고, 완료하면 미발송 알림장의 해당 줄에 결과를 동기화해 다시 확인하게 한다(3.27). 귀가는 인계자 이름·관계와 완료 결과를 옮기고, 미등록 인계자의 기존 확인 규칙은 유지한다. 취소·거절된 요청은 제외한다. 고정 귀가 요청을 일부러 빼던 누락 시연은 없앴다. 초안 뒤 새 돌봄 요청도 안 보낸 알림장에는 같은 코드 줄과 문장 포함 확인을 즉시 넣으며, 입력 수정·추가 글·완료·취소·반려는 해당 줄과 확인에 함께 반영한다(3.26·3.27).

```http
POST /api/v1/daily-notes/drafts
{"classroom_id": "00000000-0000-4000-8000-000000000101", "note_date": "2026-11-18", "activities": "블록 놀이와 산책을 했어요.", "supplies": "내일 실내화", "child_memos": [{"child_id": "00000000-0000-4000-8000-000000000501", "memo": "블록으로 높은 탑을 쌓음"}]}
HTTP/1.1 202 Accepted
{"input_id": "…", "draft_status": "succeeded", "error": null}
GET /api/v1/daily-notes/drafts/{input_id}
HTTP/1.1 200 OK
{"input_id": "…", "draft_status": "succeeded", "error": null}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·길이, 중복 child_id, 그 반 아이가 아닌 메모(details.child_id), 대표 사진 4장·다른 반/날짜·removed 사진(details.photo_id) |
| 422 | `ACTIVITY_UNCONFIRMED` | activity_items에 confirmed=false가 하나라도 있음 |

#### 3.19.1 접수부터 결과 조회까지 한 번에 따라가기

아래 응답은 2026-11-23 develop 코드에서 받은 JSON을 간추린 것이다. 모드를 따로 적지 않은 예시는 모의 모드에서 받았고, 새로 만든 ID는 `…`로 줄였다. 화면 연결은 첫 시연 때 점검한다.

**① 접수.** 담임이 반 입력을 보내면 202 응답과 입력 ID(`input_id`)를 받는다. 모의 모드에서는 접수와 동시에 초안을 다 만들기 때문에 상태가 처음부터 `succeeded`다. DB 모드에서는 `queued`로 응답한 뒤 백그라운드에서 처리하므로, 조회해 보면 상태가 `running`을 거쳐 `succeeded`로 바뀐다.

```http
POST /api/v1/daily-notes/drafts
{"classroom_id": "00000000-0000-4000-8000-000000000101", "note_date": "2026-11-23", "activities": "블록 놀이와 산책을 했어요.", "supplies": "내일 실내화", "child_memos": [{"child_id": "00000000-0000-4000-8000-000000000501", "memo": "블록으로 높은 탑을 쌓음"}]}
HTTP/1.1 202 Accepted
{"input_id": "…", "draft_status": "succeeded", "error": null}
```

같은 반·같은 날짜로 다시 보내면 내용이 달라도 새 작업을 만들지 않고, 200과 함께 처음 받은 `input_id`와 지금 상태를 돌려준다.

**② 진행 상태 조회.** 202는 접수했다는 뜻이고, 조회 응답의 200은 조회에 성공했다는 뜻이다. 초안이 잘 만들어졌는지는 상태 코드가 아니라 `GET /api/v1/daily-notes/drafts/{input_id}`가 돌려주는 `draft_status`로 판단한다. 가이드의 `job_id`는 우리 `input_id`이고, `status`는 `draft_status`다. 가이드는 결과를 `result`에 담지만, 우리는 아이별 알림장을 ③의 3.20으로 따로 받는다. 완료 시각 칸은 없다.

| 응답 | 뜻 | 화면이 할 일 |
| --- | --- | --- |
| 202 · `draft_status=queued`(모의는 바로 `succeeded`나 `failed`) | 처리 요청을 접수함 | 접수를 표시하고 진행 상태를 조회한다 |
| 200 · `queued`·`running` | 조회는 성공했고 아직 만드는 중 | 결과를 성공처럼 보여 주지 않고 다시 조회한다 |
| 200 · `succeeded` | 작업이 끝났고 아이별 초안이 저장됨 | ③에서 아이별 초안을 받아 보여 준다 |
| 200 · `failed` + `error` | 조회는 성공했지만 작업이 실패함 | `error.message`를 보여 주고 다시 만들기(3.26)를 안내한다 |
| 404 `NOT_FOUND` | 없는 입력 ID이거나 다른 반·다른 기관의 입력 | 자료가 있다는 사실도 알리지 않는다(1.2) |

다시 조회와 새로 실행은 다르다. 다시 조회는 같은 `GET …/drafts/{input_id}`를 부르는 것이라 아무것도 바꾸지 않는다. 새로 실행하는 것은 다시 만들기(3.26 `POST …/drafts/{input_id}/regenerate`)뿐이다. 같은 반·같은 날짜로 `POST /daily-notes/drafts`를 다시 보내도 새로 실행되지 않고, 이미 접수된 작업이 돌아온다. 그래서 접수 응답이 끊겼을 때 같은 값으로 다시 보내도 작업이 둘로 늘지 않는다. 진행 중 화면은 DB 모드에서 확인한다. 모의 모드는 접수하면서 결과를 다 만들기 때문에 진행 중 응답을 낼 수 없다.

**③ 아이별 초안 받기.** 작업이 완료되면 `GET /api/v1/daily-notes?classroom_id=…&date=…`(3.20)에서 아이마다 알림장을 하나씩 받는다. 확인할 항목이 있는 알림장은 `needs_check`이고, 없으면 `draft`다.

```http
GET /api/v1/daily-notes?classroom_id=00000000-0000-4000-8000-000000000101&date=2026-11-23&size=3&sort=created_at
HTTP/1.1 200 OK
{"total": 20, "page": 1, "size": 3, "items": [{"id": "…", "child_id": "00000000-0000-4000-8000-000000000501", "note_date": "2026-11-23", "status": "needs_check",
  "content": {"items": [{"key": "day", "label": "오늘 하루", "value": "블록 놀이와 산책을 했어요."}, …, {"key": "child", "label": "아이 메모", "value": "블록으로 높은 탑을 쌓음"}, …]},
  "open_checks": [{"id": "c1", "item_key": "supplies", "kind": "date_check", "problem": "준비물 날짜를 확인해 주세요", "sentence": "내일 실내화"}],
  "confirmed_at": null, "sent_at": null}, …]}
```

**작업 전체가 실패한 경우.** 큐 등록·작성기 입구 함수 실행·결과 저장에서 작업 전체가 실패하면 `draft_status=failed`로 끝난다. 첫 생성에서는 아이별 알림장이 없고, 다시 만들기에서는 기존 알림장을 보존한다. 이때 화면은 `error.message`와 다시 만들기 버튼을 보여 준다. 그래프 안의 아이별 모델 호출 실패는 아래의 `draft_failed` 확인 항목으로 남긴다. 모의 모드에서는 `activities`에 `[실패]`를 넣어 작업 전체 실패를 재현한다.

```http
GET /api/v1/daily-notes/drafts/{input_id}
HTTP/1.1 200 OK
{"input_id": "…", "draft_status": "failed", "error": {"code": "UPSTREAM_UNAVAILABLE", "message": "모델 응답이 없어 초안을 만들지 못했어요."}}
GET /api/v1/daily-notes?classroom_id=00000000-0000-4000-8000-000000000101&date=2026-11-22
HTTP/1.1 200 OK
{"total": 0, "page": 1, "size": 20, "items": []}
```

**모든 아이가 템플릿인 경우.** 아이별 알림장을 담임이 직접 고칠 수 있어 입력은 `succeeded`지만, `drafted.detail.validation_result=all_children_template`를 실패 incident로 집계한다. 반 카드 목록·상세의 `status_label`은 "AI가 못 만들었어요 · 직접 쓰거나 다시 만들기"이며, 아이별 `draft_failed`를 해결하기 전에는 발송할 수 없다.

**아이 한 명만 실패한 경우.** 작업은 `succeeded`로 끝나지만, 실패한 아이의 알림장에만 `draft_failed` 확인 항목이 남는다. 그 알림장에는 반 공통 줄만 있고 아이 메모 줄은 없다. 화면은 그 아이 알림장에 확인 항목을 띄우고, 담임은 알림장을 직접 써서 항목을 해결하거나 다시 만들기를 부른다. 모의 모드에는 이 경로가 없어서, 아래 응답은 DB 모드에서 아이 한 명의 초안 작성을 일부러 실패시켜 받았다. 응답에 나온 문장은 기본 작성기인 대역이 쓴 것이고, 그래프 작성기는 `problem`에 5.5.1의 문장을 쓴다.

```json
{"id": "…", "child_id": "00000000-0000-4000-8000-000000000501", "status": "needs_check",
 "open_checks": [{"id": "…", "item_key": "child", "kind": "draft_failed", "problem": "아이 메모 초안을 만들지 못했어요. 직접 확인해 주세요", "sentence": null, "request_id": null}]}
```

**발송을 막는 조건.** 아래 조건 가운데 하나라도 걸리면 반 알림장 보내기(3.6)는 알림장을 하나도 보내지 않는다. 시험은 `tests/integration/api/test_daily_notes.py`와 `tests/integration/db/test_daily_notes_runner.py`에 있다. 표에 적은 앞 파일의 시험은 모의·DB 두 모드에서 모두 돈다.

| 조건 | 응답 | 시험 |
| --- | --- | --- |
| 초안 작업이 `queued`·`running`·`failed`임 | 409 `NOTE_BATCH_BLOCKED`, `details.blocked = []` | `test_unfinished_batch_cannot_send`, `test_failed_writer_job_is_queryable_without_partial_notes` |
| 확인하지 않은 알림장(`ready`가 아님)이 있음 | 409 `NOTE_BATCH_BLOCKED`. 확인 항목이 없어도 확인하지 않은 알림장은 모두 `blocked[]`에 들어간다 | `test_batch_atomic_patch_and_parent_visibility` |
| 해결하지 않은 확인 항목이 있음 | 항목이 남아 있으면 확인(3.21의 `confirm`)부터 409 `INVALID_TRANSITION`이라 `ready`가 될 수 없다. 그래서 발송도 위 조건으로 막히고, 남은 항목은 `blocked[].open_checks`에 보인다 | `test_batch_atomic_patch_and_parent_visibility` |
| 아이 한 명의 초안이 실패함 | 그 아이의 `draft_failed` 항목 때문에 위 조건으로 막힌다 | `test_one_child_failure_keeps_other_children_and_blocks_batch`(DB) |
| 이미 보낸 알림장 | 막지 않는다. 다시 보내지 않고 `sent_count`에서도 뺀다. 같은 반을 한 번 더 보내면 200 `{"sent_count": 0}`이다 | `test_batch_atomic_patch_and_parent_visibility` |

```json
{"error": {"code": "NOTE_BATCH_BLOCKED", "message": "확인이 안 끝난 알림장이 있어요.", "trace_id": "…",
  "details": {"blocked": [{"note_id": "…", "child_id": "00000000-0000-4000-8000-000000000501", "open_checks": [{"id": "c1", "item_key": "supplies", "kind": "date_check", "problem": "준비물 날짜를 확인해 주세요", "sentence": "내일 실내화"}]},
                          {"note_id": "…", "child_id": "00000000-0000-4000-8000-000000000503", "open_checks": [{"id": "request-00000000-0000-4000-8000-00000000070a", "item_key": "pickup", "kind": "request_missed", "problem": "보호자 요청을 초안에 반영해 주세요", "sentence": null, "request_id": "00000000-0000-4000-8000-00000000070a"}]},
                          {"note_id": "…", "child_id": "00000000-0000-4000-8000-000000005401", "open_checks": []}, …]}}}
```


**④ 실제 모델 실측 (강사 2차 의견 API 1).** 팀 서버에서 실제 모델로 한 반을 처음부터 끝까지 돌렸다. 순서는 [알림장 시연 리허설](알림장_시연_리허설.md)과 같고, `tools/rehearse_daily_note.py`가 담임 입력 → 진행 조회 → 아이별 초안 → 담임 수정·확인 → 반 발송 → 학부모 조회를 차례로 부른다. 실행 전에 `python -m db.seeds.demo --refresh-note-requests`로 보호자 요청을 그날로 옮겼다.

| 항목 | 값 |
| --- | --- |
| 실행 | 2026-11-24 14:45:56~14:46:17 KST, 팀 서버 접속 주소, `--remote-ok` |
| 시연 커밋 | develop `97fda0b`(alembic `0011`). 시연 전에 다시 배포하면 같은 명령으로 다시 돌려 이 줄을 고친다 |
| 모델 | `DAILY_NOTE_WRITER=graph`, 자료 AI·검사 AI 모두 `LLM_MODEL_DEFAULT=gpt-6-luna`(역할별 값 비움), 작성기 제한 300초 |
| 아이 수 | 별빛반 20명(메모 있는 아이 17명) |
| 소요 시간 | 초안 작업 17초(작업자 `daily_note_drafts` 16.8초), 담임 입력부터 학부모 수신까지 21초 |
| 실패 | 작업 실패 0, 사람에게 넘김(`draft_failed`·`check_failed`) 0 |
| 확인 항목 | 5명 `needs_check`: 하늘 `date_check`·`sensitive`, 아라 `sensitive`, 윤슬 `sensitive`, 지아 `sensitive` 2개(1개는 투약 요청 코드 검사), 지안 `other_child`. 15명 `draft` |
| 발송 막힘 | 지아를 확인하기 전 반 발송은 409 `NOTE_BATCH_BLOCKED`(`blocked`에 지아만). 지아의 항목을 모두 풀어도 확인 전이면 409. 확인 뒤 200 `sent_count=20`, 확인 카드 `done` |
| 학부모 쪽 | `parent01`이 하늘 알림장(`sent`)을 받았고, 담임이 고친 줄이 그대로 보였다. 알림 1건 |

초안 저장 뒤 같은 기관·반·아이의 당일 보호자 투약·귀가가 새로 접수되면 코드가 `care_lines()`로 해당 요청 줄을 즉시 넣는다(같은 `request_id` 줄은 교체, 중복 없음). `sensitive` 확인 항목에는 `item_key`=요청 종류, 해당 `request_id`, `sentence`=넣은 문장, `problem`="초안 뒤에 온 보호자 요청을 줄로 넣었어요.", `action`="넣은 줄이 요청과 맞는지 확인해 주세요."를 남긴다. `ai_original`은 보존한다. `draft`·`needs_check`는 `needs_check`가 되고, `ready`도 확인자·확인 시각을 비우고 `needs_check`로 돌아간다. 이미 `sent`면 내용·확인 항목·상태는 유지한다. 두 경우 모두 반 카드 담당자에게 기존 `new_card` 알림을 보내며 `subject_type=daily_note`·`subject_id=아이 알림장 ID`로 알림장 화면에 연결하고, 같은 요청 재전송에는 확인·알림을 늘리지 않는다. 본문과 알림 제목에 보호자 원문을 복사하지 않는다. 다른 날짜·다른 반과 문의·상담·민원은 이 처리에서 제외한다. 작성기가 입력을 읽은 뒤 저장하기 전 접수·수정·취소된 돌봄 요청도 저장 직전 다시 읽어 같은 줄·확인 규칙으로 맞춘다. 다시 만들기는 이미 코드가 넣거나 고친 줄과 확인 항목도 기존 보존 규칙으로 유지한다. 돌봄 외 요청에는 `request_missed` 경로를 유지한다.

### 3.20 알림장 보기 — `GET /api/v1/daily-notes`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 날짜를 정해 아이별 알림장을 본다. 담임은 반 전체의 초안과 확인 상태를, 학부모는 이미 보낸 내 아이 알림장을 받는다(FR-10). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | date(필수), days(선택, 기본 1·최대 31), classroom_id(담임 필수), page·size·sort. |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | 학부모는 내 아이의 sent 알림장만, 담임은 현재 담당 반만 본다. director는 기관 전체를 읽으며 반을 고를 수도 있다. |
| ⑥ 정상 응답 | 200 + 쪽 나눈 items[]. 조건에 맞는 알림장이 없으면 빈 목록. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 학부모가 classroom_id를 보내더라도 내 아이·sent 조건을 먼저 적용한다. created_at으로 정렬한 다음 쪽을 나눈다. 모의 초안은 day·supplies·meal 줄에 아이 메모와 그날의 보호자 요청 줄을 더하고, 첫 아이의 준비물 확인 c1과 노을의 고정 귀가 요청이 빠졌다는 확인을 남긴다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `date` | 쿼리 | date | 필수 | 불가 | YYYY-MM-DD, 미래 날짜 조회도 허용 | 알림 날짜 |
| `days` | 쿼리 | integer | 선택 | 불가 | 1~31, 기본 1 | date를 마지막 날로 포함한 기간. 생략하면 기존 하루 조회 |
| `previous_note_dates` | 응답 | object(UUID → date) | days > 1일 때 | 빈 객체 가능 | 같은 기관·반·열람 권한과 sent 조건 적용 | 기간 시작 전 마지막 알림장 날짜를 아이별로 반환. 항목이 없는 아이는 더 이전 기록이 없음 |
| `classroom_id` | 쿼리 | string(UUID) | 담임 필수 | 생략 가능 | 담임은 현재 담당 반 | 학부모·원장은 선택 |
| `page`·`size` | 쿼리 | integer | 선택 | 불가 | 기본 1·20, page ≥ 1, size 1~100 | 쪽 나누기 |
| `sort` | 쿼리 | string | 선택 | 불가 | `-created_at`(기본)·`created_at` | 내림차순·오름차순 |
| `items[].id`·`child_id`·`note_date`·`status` | 응답 | UUID·date·string | 항상 | 불가 | draft·needs_check·ready·sent | 아이별 알림장; 보낸 것만 학부모에게 노출 |
| `items[].input_id` | 응답 | UUID | 항상 | 불가 | 해당 알림장의 daily_note_inputs.id | 담임 입력 묶음 ID. 별도 제출 없이 작업 상태 조회·재생성에 사용 |
| `items[].photos[]` | 응답 | object[] | 항상 | 사진이 없으면 [] | 입력 activity_items의 대표 사진, 중복 제거·활동 순서 유지·removed 제외 | 교직원 목록·상세·수정 응답에 공통. 학부모는 발송된 자기 아이 알림장에서만 받음 |
| `items[].photos[].photo_id`·`file_url`·`caption` | 응답 | UUID·string·string | 사진마다 필수 | 불가 | file_url은 `/api/v1/class-photos/{photo_id}/file`, caption은 처음 연결된 활동 제목 | 원본 파일 요청에도 Bearer 필수. 가정 공개 여부와 독립된 알림장 대표 사진 권한(3.51) |
| `items[].content`·`open_checks[]` | 응답 | object·object[] | 항상 | 빈 목록 가능 | 줄·출처·확인 항목 모양은 3.7 참고 | items는 key·label·value·source를 가짐 |
| `items[].open_checks[].kind` | 응답 | string | 항목마다 | 불가 | not_in_memo·sensitive·other_child·date_check·absent·draft_failed·check_failed·request_missed·return_limit | `return_limit`은 AI 수정 한도 초과로 담임 확인이 필요함 |
| `items[].confirmed_at`·`sent_at` | 응답 | datetime | 항상 | null 가능 | 확인·발송 뒤 시각 | 아직 실행하지 않았으면 null |
| `items[].version` | 응답 | integer | 항상 | 불가 | 1 이상, 기본 1 | 정정용 판. 3.30 정정 성공마다 1 증가하며, 발송 전 수정·확인·재생성·발송에서는 유지 |
| `items[].corrected_at` | 응답 | datetime | 항상 | null 가능 | 마지막 정정 시각 | 아직 정정하지 않았으면 null. 학부모 응답에도 포함 |
| `total`·`page`·`size` | 응답 | integer | 항상 | 불가 | 전체 건수·요청한 쪽·크기 | 목록 공통 칸 |

보호자 홈은 `date=어제&days=14&size=100`으로 최근 2주를 한 번에 읽어요. 이후 선택한 아이의 `previous_note_dates[child_id]`를 마지막 날로 `days=31`을 조회해 한 달씩 이어 붙여요. 방학처럼 빈 기간은 날짜 안내로 바로 건너뛰며, 날짜 안내가 없으면 “더 지난 알림장은 없어요”를 보여요. 각 기간 안의 쪽은 `total`만큼 모두 읽고 가족 전체를 날짜별 알림장 캐시에 넣어요. 주별 묶음은 날짜 내림차순을 유지하고 형제를 바꾸면 그 아이의 기록과 이전 날짜를 사용해요. `days`가 1이거나 생략되면 `previous_note_dates`를 보내지 않아요. 담임·원장의 기존 하루 조회와 응답은 그대로예요.

```http
GET /api/v1/daily-notes?classroom_id=00000000-0000-4000-8000-000000000101&date=2026-11-18
HTTP/1.1 200 OK
{"items": [{"input_id": "00000000-0000-4000-8000-000000000a01", "child_id": "00000000-0000-4000-8000-000000000503", "note_date": "2026-11-18", "status": "draft", "content": {"items": [{"key": "day", "label": "오늘 하루", "value": "블록 놀이와 산책을 했어요.", "source": {"type": "teacher_input", "document_id": null, "document_title": null, "request_id": null}}, {"key": "supplies", "label": "준비물", "value": "내일 실내화", "source": {"type": "teacher_input", "document_id": null, "document_title": null, "request_id": null}}, {"key": "meal", "label": "식사", "value": "점심: 카레라이스, 채소와 과일", "source": {"type": "document", "document_id": "00000000-0000-4000-8000-000000000b01", "document_title": "가상 식단표", "request_id": null}}]}, "open_checks": [], "confirmed_at": null, "sent_at": null}], "total": 20, "page": 1, "size": 20}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 422 | `VALIDATION_FAILED` | date 누락·날짜/UUID/쪽 형식 오류·담임의 classroom_id 누락 |

대표 사진은 입력 묶음에 속한 모든 아이 알림장에서 같다. 발송 전 학부모 목록에는 그 알림장 자체가 없고 파일도 알림장 대표 사진 권한으로 열 수 없다. 발송 뒤 현재 연결된 자기 아이의 대표 사진이면 원본을 볼 수 있다. 기존 가정 공개 사진 권한도 유지한다. 다른 아이 알림장에만 붙은 사진은 404이고, removed 사진은 photos·파일 모두에서 빠진다. 선택 기능을 꺼도 보낸 알림장의 대표 사진 파일은 그 반 교직원·현재 연결된 해당 아이 보호자에게 같은 주소로 제공한다.

### 3.21 알림장 고치기·확인 — `PATCH /api/v1/daily-notes/{note_id}`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 담임이 아이별 알림장을 고치고 확인 항목을 해결한 뒤 발송 준비를 마친다(FR-10). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: application/json`. |
| ③ 경로·쿼리 | note_id(UUID, 필수). |
| ④ 요청 본문 | content·resolved_checks·confirm·version, 모두 선택. |
| ⑤ 검증·권한 | teacher만, 현재 담당 반 알림장만 고칠 수 있다. 출처인 문서와 요청도 범위를 검사해서, 요청의 child_id가 알림장의 아이와 다르거나 문서 visibility가 parents·all이 아니면 422 VALIDATION_FAILED다. sent 알림장은 이 PATCH로 수정할 수 없다. 보낸 뒤에는 이유와 판을 받는 정정 API(3.30)를 쓴다. 없는 확인 ID를 보내거나 미해결 항목을 남긴 채 confirm하는 경우는 저장된 확인 항목과 대조해야 알 수 있으므로 서버가 409로 막는다(4.1). |
| ⑥ 정상 응답 | 200 + note. confirm=true이고 미해결 항목이 0개면 ready로 바꾸고 confirmed_at을 남긴다. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | content를 보내면 내용 전체를 새로 바꾸고 note.version을 1 올려요. 판 비교와 저장은 같은 행 잠금 안에서 해요. 내용 없는 PATCH·확인·발송·재생성은 판을 올리지 않아요. 저장·확인·반 발송 모두 빈 items와 공백뿐인 줄은 422 VALIDATION_FAILED로 막아요. confirm=false(기본)이면 기존 확인을 지우고, 미해결 항목 유무에 따라 needs_check나 draft로 되돌린다. 빈 본문을 보내도 기존 확인은 풀린다. 오류가 나면 아무것도 수정하지 않는다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `note_id` | 경로 | string(UUID) | 필수 | 불가 | 현재 담당 반 알림장 | 3.20 응답에서 받은 ID |
| `content` | 본문 | object | 선택 | null 가능 | items[]의 key·label·value·source는 3.7; 한 줄 이상 필요 | 생략·null이면 내용 유지 |
| `content.items[].key` | 본문 | string | 줄마다 필수 | 불가 | day·meal·medication·pickup·supplies·child·inquiry | 줄 종류. child의 출처는 teacher_input, inquiry는 request만 허용(#406 전에 저장한 알림장용. 새 초안에는 없음) |
| `content.items[].label`·`value` | 본문 | string | 줄마다 필수 | 공백만 불가 | label·value는 1자 이상, value 최대 길이 제한 없음 | 줄 이름과 내용 |
| `content.items[].source` | 본문 | object | 줄마다 필수 | 불가 | document면 document_id·document_title, request면 request_id 필수 | 출처 종류는 teacher_input·document·request |
| `note.open_checks[].kind` | 응답 | string | 항목마다 | 불가 | not_in_memo·sensitive·other_child·date_check·absent·draft_failed·check_failed·request_missed·return_limit | `return_limit`도 남아 있으면 `confirm=true`는 409 |
| `resolved_checks[]` | 본문 | string[] | 선택 | 빈 목록 가능 | 기본 [], 현재 open_checks의 id만 | 해결한 확인 항목 |
| `confirm` | 본문 | boolean | 선택 | 불가 | 기본 false | 미해결 항목이 없어야 true 가능 |
| `version` | 본문 | integer | 선택 | null 가능 | 1 이상, 조회한 note.version | 생략·null이면 기존처럼 저장해요. 보내면 현재 판과 다를 때 409 CARD_VERSION_CONFLICT와 details.current_version을 줘요 |
| `note` | 응답 | object | 항상 | 불가 | 3.20 items[]와 같은 모양 | status·open_checks·confirmed_at 포함 |

```http
PATCH /api/v1/daily-notes/{note_id}
{"resolved_checks": ["c1"], "confirm": true}
HTTP/1.1 200 OK
{"note": {"child_id": "00000000-0000-4000-8000-000000000501", "status": "ready", "open_checks": [], "confirmed_at": "2026-11-18T10:00:00+09:00"}}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 409 | `INVALID_TRANSITION` | sent 수정, 없는 resolved_checks ID, confirm인데 미해결 항목 있음(details.open_checks) |
| 409 | `CARD_VERSION_CONFLICT` | 선택 version을 보냈고 현재 판과 달라요(details.current_version) |
| 422 | `VALIDATION_FAILED` | 빈 items·빈 줄·공백뿐인 줄, 문자열의 NUL, 형식·출처 필수 칸, 다른 아이·아이 없는 요청 출처, visibility가 staff인 문서 출처 |

### 3.22 자료 올리기 — `POST /api/v1/documents`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 교직원이 자료 파일과 적용 범위를 올리고 적재 결과를 확인한다(FR-13). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장), `Content-Type: multipart/form-data; boundary=…`. |
| ③ 경로·쿼리 | 없음. |
| ④ 요청 본문 | 아래 multipart/form-data 필드 표. classroom_ids[]는 같은 이름으로 여러 번 보낸다. |
| ⑤ 검증·권한 | teacher·director만 호출할 수 있다. 대상 반과 이전 문서가 범위 안에 있는지 검사하고, 새 판으로 올릴 때 이전 문서는 active여야 한다. 원 전체 자료는 원장만 올리고 바꾼다. 담임이 대상 반을 비우거나 원 전체 자료를 이전 문서로 지정하면 403 FORBIDDEN_ROLE이다. |
| ⑥ 정상 응답 | 새 자료면 202 + document, 같은 기관에 바이트까지 같은 자료가 이미 있으면 200 + 기존 document를 돌려준다. 다만 DB 모드에서 그 기존 자료가 이번 변경 전부터 남아 있던 적재 실패 행이라면, 같은 ID로 다시 적재하고 202를 돌려준다(새 업로드가 실패하면 행을 남기지 않으므로 이 경우는 예전 실패 행에만 생긴다). |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 두 모드 모두 접수 요청 안에서 적재를 끝내므로, 202 응답의 ingest_status는 succeeded나 failed다. failed이면 오류는 이 응답의 error로 알리고 자료 행·대상 반 연결·조각은 남기지 않는다. 실패 이력(tool_failed)은 보존하지만 자료 목록에는 없고 해당 ID의 GET /documents/{document_id}(3.23)는 404다. 같은 파일을 다시 올리면 새 자료로 접수한다. 이전 자료는 새 판이 적재에 성공했을 때만 superseded로 바꾼다. 새 판의 적재가 실패하면 옛 판을 그대로 쓰고 supersedes_id도 비운다. 두 모드가 같은 함수로 파일의 글을 추출한다. 모의 적재는 추출한 글을 500자씩 나눈다(빈 UTF-8 글 파일도 1조각). 파일명에 [실패]가 들어 있으면 ingest_status=failed·chunk_count=0으로 끝난다. DB 모드는 추출 뒤 기존 파싱·충돌 검사·임베딩 흐름을 따른다. 그 결과는 아래 'DB 모드 적재 결과' 표에 있다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `file` | 폼 | binary | 필수 | 접수는 빈 파일 허용 | 2MiB(2,097,152바이트) 이하. DOCX·HWPX는 압축 해제 총량도 같은 상한 | title은 파일명, 파일명이 없으면 자료. .md·.markdown·.txt(UTF-8)·.pdf·.docx·.hwpx·.hwp(한글 5.0 뒤)의 글을 추출한다. 한글 97 같은 옛 .hwp·암호 걸린 .hwp·글 없는 DOCX·HWPX·미지원 형식은 failed가 된다. .jpg·.jpeg·.png·.webp도 받으며 공지·일정·식단·규정의 스캔 PDF와 찍은 서류는 그림에서 글을 옮긴다 |
| `doc_type` | 폼 | string | 필수 | 불가 | notice·schedule·menu·policy·consult_timetable·law·public_data | 자료 유형 |
| `visibility` | 폼 | string | 필수 | 불가 | staff·parents·all | 공개 범위 |
| `classroom_ids[]` | 폼 | `string[](UUID)` | 선택 | 생략 가능 | 기본 [], 담임은 현재 담당 반 | 비우면 원 전체 |
| `effective_from` | 폼 | date | 필수 | 불가 | YYYY-MM-DD, 미래 날짜 허용 | 적용 시작일 |
| `replaces_document_id` | 폼 | string(UUID) | 선택 | 생략 가능 | 범위 안의 active 문서 | 이전 판 |
| `display_title` | 폼 | string | 선택 | 비우면 파일 이름에서 확장자를 뺀 글 | 앞뒤 공백을 빼고 60자까지 | [제안] 모든 화면에 보일 공통 제목. 파일 이름에서 가져올 때는 60자에서 자른다. 같은 파일이 이미 있으면(200) 기존 자료의 제목을 바꾸지 않는다 |
| `document` | 응답 | object | 항상 | 불가 | 전체 칸은 3.23 참고 | ID·적재 상태·조각 수·error |

아래 예시는 200을 돌려준다. 올린 파일이 시드 식단표와 바이트가 같기 때문이다. 중복 여부는 같은 기관 안에서 파일 바이트의 SHA-256만 비교해 판단하므로, 이름·유형·공개 범위가 달라도 기존 자료를 돌려준다. 다만 담임이 올린 파일이 담임에게 안 보이는 다른 반 자료와 같으면, 그 자료가 있다고 알리지 않고 우리 반 자료로 따로 받는다(202). 두 모드 모두 대상 반·이전 자료·기존 자료의 접근 범위를 먼저 확인한 뒤, 같은 바이트인 기존 자료를 200으로 돌려주는 검사를 이전 판의 active 상태 검사보다 먼저 한다. 따라서 이미 superseded·conflict_pending인 이전 판을 지정해도 같은 바이트면 200이며, 다른 바이트로 새 판을 만들 때는 409 INVALID_TRANSITION이다. DB에서 failed 자료를 다시 적재하는 경우는 앞의 202 예외이며 이때는 이전 판이 active여야 한다. 예시의 multipart 각 부분은 이름·값을 줄여 적었다.

```http
POST /api/v1/documents
Content-Type: multipart/form-data; boundary=demo
[file: filename="식단표.txt", Content-Type: text/plain, 내용="점심: 카레라이스, 채소와 과일"]
[doc_type=menu, visibility=all, effective_from=2026-11-18]
HTTP/1.1 200 OK
{"document": {"id": "00000000-0000-4000-8000-000000000b01", "title": "가상 식단표", "ingest_status": "succeeded", "effective_from": "2026-11-08", "chunk_count": 1}}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 409 | `INVALID_TRANSITION` | 이전 문서가 active가 아님 |
| 413 | `VALIDATION_FAILED` | 파일이 2MiB를 넘음 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

**DB 모드 적재 결과.** DB 모드는 글을 `## ` 제목 단위로 나누고, 그 제목을 근거 위치(location)로 쓴다. 제목이 없는 글은 본문 전체가 한 조각이 되고, 위치는 '본문'이다. 적재에 실패하면 이유와 상관없이 error.code는 `UPSTREAM_UNAVAILABLE`이다. 실패 이유는 error.message로 구분한다. 기존 동작은 2026-11-23 develop `24258f2`의 직접 업로드로 확인했고, PDF·DOCX·HWPX 확장은 표에 적은 mock·DB 통합 시험으로 확인한다.

| 올린 파일 | 결과 | error.message와 남는 값 | 시험 |
| --- | --- | --- | --- |
| .pdf·.docx·.hwpx·.hwp(대소문자 무관) | 202 · succeeded | 문단은 줄로, **표는 칸 그대로 마크다운 표로** 읽는다(칸 안 줄바꿈은 `<br>`, 칸 글의 `\|`는 `\\|`, 합친 칸은 처음 칸에만 글). PDF는 pdfplumber로 선을 그은 표를 찾고 그 밖의 글은 위에서 아래 순서로, DOCX는 python-docx로 문단·표를 순서대로, HWPX는 표준 zipfile·XML로 Contents/sectionN.xml의 문단과 표(행·칸 주소)를 번호 순으로 읽는다. .hwp(한글 5.0 뒤)는 olefile로 BodyText(배포용 문서는 ViewText를 풀어서)의 문단·표를 읽어 HWPX와 같은 모양으로 낸다(v0.22.44). 표 칸에 걸린 머리말·꼬리말은 표 뒤에 둔다. 글 뽑기는 `core/document_text.to_markdown` 한 곳이다(v0.22.42). 추출 뒤 DB 파싱·충돌 검사·임베딩 흐름은 그대로다 | `test_document_upload_formats_store_text_and_dedupe`, `test_document_upload_formats_reuse_conflict_parsing`, `test_document_tables.py` |
| .jpg·.jpeg·.png·.webp, 스캔 PDF (notice·schedule·menu·policy) | 202 · succeeded 또는 failed | 그림 한 장은 한 쪽이다. 그림 파일은 실제 JPEG·PNG·WebP인지 검사하고 EXIF 방향 → RGB → 긴 변 2400 이하(확대 안 함) → JPEG95로 저장한다. 웹도 전송 전에 2400·JPEG95로 바꾸고 2MiB 초과일 때만 85→75로 낮춘다. 스캔 PDF는 200dpi 그대로 읽는다. 스캔·글자 PDF 모두 12쪽까지 그림으로 읽고 쪽마다 최대 12개를 동시에 읽는다. 그림 생성부터 45초, 화면 업로드 60초 제한은 유지한다. 글자가 없는 스캔 PDF가 13쪽 이상이면 “스캔한 서류는 한 번에 12쪽까지 읽어요. 나눠서 올려 주세요.”로 안내한다. 안내 숫자는 MAX_DOCUMENT_IMAGE_PAGES를 따른다. 글자가 있는 13쪽 이상 PDF는 기존 글 추출로 읽는다. 못 읽은 쪽은 unread_pages에 남고 실제 추출 글을 쓴 쪽만 ‘글자만 읽었어요’로 표시한다. 전부 못 읽거나 그림을 읽지 않는 자료 종류는 "서류를 읽지 못했어요. 글씨가 또렷하게 보이게 다시 올려 주세요.". 모의 모드는 그림 AI를 부르지 않아 같은 실패 안내를 준다 | `test_document_scans.py`, `test_document_scans_upload.py`, `document-scans.test.mjs` |
| 추출한 글이 없는 DOCX·HWPX·HWP | 202 · failed · chunk_count 0 | "한글에서 hwpx나 PDF로 저장해 올려 주세요". 모의 모드도 같은 안내 | `test_document_upload_formats_failure_events` |
| 한글 97이나 그 전 형식의 .hwp | 202 · failed · chunk_count 0 | "한글 97이나 그 전 형식이라 읽지 못했어요. 한글에서 hwpx나 PDF로 저장해 올려 주세요" | `test_document_hwp.py` |
| 암호·보안(DRM)이 걸린 .hwp | 202 · failed · chunk_count 0 | "암호가 걸린 한글 파일이라 읽지 못했어요. 암호를 풀어 다시 올려 주세요" | `test_document_hwp.py` |
| 깨진 .hwp | 202 · failed · chunk_count 0 | "한글 파일이 깨져서 읽지 못했어요. 한글에서 다시 저장해 올려 주세요" | `test_upload_unreadable_file_fails_with_message`, `test_document_upload_formats_failure_events` |
| 지원하지 않는 다른 확장자 | 202 · failed · chunk_count 0 | "PDF·한글·워드·글 파일이나 찍은 서류를 올릴 수 있어요" | `test_document_upload_formats_failure_events` |
| 깨진 PDF·DOCX·HWPX | 202 · failed · chunk_count 0 | "자료를 읽지 못했어요." | `test_document_upload_formats_failure_events` |
| DOCX·HWPX의 모든 ZIP 항목 압축 해제 크기 합계, HWP 본문을 푼 크기가 2MiB 초과 | 202 · failed · chunk_count 0 | "자료 파일은 2MiB 이하여야 해요." 글을 읽기 전(HWP는 푸는 중)에 거절하며 모의 모드도 같다 | `test_document_upload_formats_archive_total_limit` |
| UTF-8로 읽히지 않는 글 | 202 · failed, 행 제거 | "UTF-8 글 파일이 아니에요". 목록 제외·상세 404, 옛 판 유지·정상 재업로드 가능 | `test_unreadable_upload_leaves_no_rows_and_retry_can_succeed`(mock·DB 공유) |
| 빈 파일, 공백·빈 줄만 있는 파일 | 202 · failed | "읽을 내용이 없어요". 모의 모드에서는 1조각으로 succeeded가 된다 | 직접 호출로만 확인 |
| 맨 앞이 `---`로 시작함 | 머리말로 읽어 본문과 떼어 낸다 | 필수 키 6개(title·doc_type·kindergarten_id·effective_from·visibility·source)가 빠지거나 값이 허용 범위 밖이면 failed가 된다("머리말에 필수 값이 없습니다: …", "머리말이 닫히지 않았습니다" 등). 통과해도 자료 이름·유형·공개 범위·적용일은 폼 값을 쓴다 | `test_upload_disagreeing_notice_is_used_at_once_and_waits_for_comparison`, `test_bad_front_matter_is_rejected`(단위 시험) |
| 사용 중인 다른 자료와 다르게 적힌 곳이 있음 | 202 · succeeded · active | 자료는 바로 쓰고 새 판 바꾸기도 바로 적용한다. 다른 자료와 맞춰 보는 일은 응답 뒤에 돌고(comparison=waiting), 찾은 곳은 상세의 conflicts[]에 담긴다(3.23.2) | `test_upload_disagreeing_notice_is_used_at_once_and_waits_for_comparison` |
| 새 판(replaces_document_id) | 202 · succeeded · active | supersedes_id에 옛 판 ID가 들어가고, 옛 판은 superseded가 된다 | `test_upload_plain_text_new_version_supersedes_old` |
| 같은 기관에 바이트가 같은 자료가 있음 | 200 · 기존 자료 | 접근 범위 확인 뒤 이전 판 상태 검사보다 먼저 돌려준다. 새 행·조각·메타데이터를 만들거나 바꾸지 않으며 기존 자료나 지정 이전 판이 superseded·conflict_pending이어도 같다 | `test_upload_disagreeing_notice_is_used_at_once_and_waits_for_comparison`, `test_document_duplicate_precedes_replacement_state_check` |
| 예전부터 남아 있던 실패 자료와 바이트가 같음 | 202 · 같은 ID로 다시 적재 | 새 업로드 실패는 행을 지우므로 다시 올리면 새 ID다. 예전 failed 행만 title을 새 파일명으로 바꾼다. 두 요청이 겹치면 한쪽만 적재하고, 늦은 쪽은 200을 받는다 | `test_upload_unreadable_file_fails_with_message`, `test_failed_reupload_runs_once_when_two_requests_race` |
| 2MiB를 넘음 | 413 · `VALIDATION_FAILED` | "자료 파일은 2MiB 이하여야 해요." 자료 행을 만들지 않는다 | `test_upload_duplicate_class_and_size_limit` |

충돌은 모델을 부르지 않고 규칙으로 찾는다. 목록 줄과 표 줄에 적힌 날짜, 그리고 목록 줄에서 ℃·원·분·명이 붙은 숫자를 항목 이름별로 모은다. 비교 대상은 같은 기관에서 사용 중(active)이고 적재가 끝난 다른 자료다. 새 판이 대신할 옛 판은 여기서 뺀다. 항목 이름이 같고 대상 반이 겹치는데 값이 다르면 충돌로 본다. 다만 식단표·상담 시간표(menu·consult_timetable)는 날짜를 비교하지 않는다. 충돌 항목 하나는 아래와 같은 모양이다(DB 모드, 시드 '겨울방학 안내'와 날짜가 다른 글을 올림).

```json
{"label": "겨울방학", "kind": "date", "value": "2026-12-26~2027-01-03", "location": "1쪽 겨울방학 기간",
 "other_document_id": "…", "other_document_title": "겨울방학 안내", "other_location": "1쪽 겨울방학 기간", "other_value": "2026-12-24~2027-01-03"}
```

### 3.23 자료 목록·상세 — `GET /api/v1/documents`, `GET /api/v1/documents/{document_id}`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 교직원이 자료 목록과 자료별 적재 상태·오류를 본다(FR-13). 학부모는 통신문·식단표를 찾아 연다(v0.22.41). |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | 목록은 page·size·sort, 상세는 document_id(UUID). |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | 목록·상세 모두 teacher·director·parent가 볼 수 있다. 학부모는 보호자용(visibility가 parents·all) 사용 중(status=active) 자료 중 원 전체·아이 반 것만 열리고, 목록에는 그 가운데 통신문·식단표(doc_type notice·menu)이면서 적재가 끝난(ingest_status=succeeded) 것만 나온다. 목록에 나온 자료는 모두 상세로 열린다. 교직원은 같은 기관 안에서 원 전체 자료와 현재 담당 반이 대상인 자료를 보며, 원장은 반 제한 없이 본다. visibility 값은 교직원 조회를 막지 않는다. |
| ⑥ 정상 응답 | 목록은 200 + items[]·total·page·size, 상세는 200 + document. 이번 업로드에서 실패한 자료는 행을 지우므로 목록에 없고 상세는 404다. 예전부터 남아 있던 실패 자료는 조회할 수 있다. 학부모 목록·상세 응답도 칸 모양은 같지만 conflicts는 [], error는 null이다. 충돌 목록은 올릴 때 원의 모든 자료와 견준 것이라 교직원 전용 자료의 제목·값·위치가 들어 있을 수 있어서다. |
| ⑦ 오류 응답 | 아래 오류 표. |
| ⑧ 실행 규칙 | 목록은 생성 시각으로 정렬한 뒤 쪽을 나눈다. 두 모드 모두 superseded 자료도 목록에 남긴다. 예전 실패 자료의 status와 ingest_status는 서로 따로 바뀌므로 status=active일 수 있다. 새 실패 자료는 행을 제거한다. 모의 구현에서 conflicts는 늘 []다. DB 모드는 충돌 항목(3.22)을 상세에만 담고, 목록 items[]의 conflicts는 []로 둔다. 두 모드 모두 목록·상세의 error는 현재 ingest_status가 failed일 때만 가장 최근 실패의 {code, message}를 주고 queued·running·succeeded일 때는 null이다. 실패 뒤 다시 적재해 성공하면 과거 실패 이력은 보존하되 현재 error는 null이다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `document_id` | 상세 경로 | string(UUID) | 필수 | 불가 | 조회 범위 안 | 접수 응답의 document.id |
| `page`·`size` | 쿼리 | integer | 선택 | 불가 | 기본 1·20, page ≥ 1, size 1~100 | 쪽 나누기 |
| `sort` | 쿼리 | string | 선택 | 불가 | `-created_at`(기본)·`created_at` | 내림차순·오름차순 |
| `document.id`·`title`·`doc_type`·`visibility`·`classroom_ids[]` | 상세 응답 | UUID·string·UUID[] | 항상 | 빈 classroom_ids 가능 | 목록 items[]도 같은 모양 | 자료 이름·종류·공개 범위·대상 반 |
| `document.display_title` | 목록·상세·올리기 응답 | string 또는 null | 항상 | 0072 전에 올린 자료는 null | 60자까지 | [제안] 교직원·학부모가 같이 보는 공통 제목. title은 그대로다(교직원은 파일 이름, 학부모는 목록·상세 모두 종류·날짜). 화면은 display_title이 없을 때만 title을 쓴다 |
| `document.effective_from`·`effective_to`·`supersedes_id` | 상세 응답 | date·UUID | 항상 | effective_to·supersedes_id는 null 가능 | 새 판에만 이전 문서 ID | 적용 기간·판 연결 |
| `document.status`·`ingest_status` | 상세 응답 | string | 항상 | 불가 | status는 active·superseded이고, conflict_pending은 0075 전에 세워 둔 자료에만 남아 있다. ingest_status는 queued·running·succeeded·failed | 사용 상태·적재 진행 |
| `document.chunk_count`·`conflicts[]`·`error` | 상세 응답 | integer·object[]·object | 항상 | error는 null 가능 | 조각 수, 오류는 {code, message}, conflicts[]는 다른 자료와 다르게 적힌 곳(3.23.2) | 실패면 code는 UPSTREAM_UNAVAILABLE이고 이유는 message에 있다(3.22 DB 모드 적재 결과). 맞춰 보기는 모의 구현에 없음 |
| `document.chunks[]` | GET 상세 응답만 | object[] | 항상 | 조각이 없으면 [] | index 오름차순. 목록·업로드 응답에는 없음 | 교직원이 읽을 원문 조각. 검색에서 제외하는 의심 조각도 숨기지 않음 |
| `document.chunks[] { index, location, content, suspicious }` | GET 상세 응답만 | integer·string·string·boolean | 항상 | location은 null 가능 | index는 0부터인 조각 순번, location은 근거 위치, content는 저장된 원문 | suspicious는 `agents.guardrails.injection.suspicious_chunk(content)` 판정. true면 모델 지시로 의심되는 문단이 든 조각이다. 검색과 답변에서는 그 문단만 `(시키는 말처럼 보여 뺀 문단)`으로 바꾸고 나머지는 쓴다. 답의 재료로 쓰인 조각에 뺀 문단이 있으면 담임 메모(teacher_note)에 적는다 |
| `total`·`page`·`size` | 응답 | integer | 항상 | 불가 | 전체 건수·요청한 쪽·크기 | 목록 공통 칸 |

```http
GET /api/v1/documents?size=1
HTTP/1.1 200 OK
{"items": [{"id": "00000000-0000-4000-8000-000000000b01", "title": "가상 식단표", "status": "active", "ingest_status": "succeeded"}], "total": 3, "page": 1, "size": 1}
GET /api/v1/documents/00000000-0000-4000-8000-000000000b01
HTTP/1.1 200 OK
{"document": {"id": "00000000-0000-4000-8000-000000000b01", "title": "가상 식단표", "doc_type": "menu", "visibility": "all", "classroom_ids": [], "effective_from": "2026-11-08", "effective_to": null, "status": "active", "ingest_status": "succeeded", "supersedes_id": null, "conflicts": [], "chunk_count": 1, "error": null, "chunks": [{"index": 0, "location": "1쪽", "content": "가상 식단 안내", "suspicious": false}]}}
```

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` | 토큰 없음·만료·무효 |
| 403 | `FORBIDDEN_ROLE` | 허용하지 않은 역할 |
| 404 | `NOT_FOUND` | 없거나 기관·반·소유 범위 밖 |
| 422 | `VALIDATION_FAILED` | 필수 칸·타입·허용 값·길이가 맞지 않음 |

**공통 제목 고치기 — `PATCH /api/v1/documents/{document_id}` [제안].** 본문은 `{"display_title": "재롱잔치 안내"}` 하나이고 앞뒤 공백을 빼고 1~60자다. 200과 고친 document(조각 없음)를 돌려준다. 파일 이름(title)·본문·판 상태는 바뀌지 않는다. 고칠 수 있는 사람은 문장별 대상 확인(3.71)과 같다. 담임은 자기 반 자료만, 원 전체 자료는 원장만이다.

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 403 | `FORBIDDEN_ROLE` | 학부모, 원 전체 자료를 고치려는 담임 |
| 404 | `NOT_FOUND` | 없는 자료, 다른 반 자료를 고치려는 담임 |
| 409 | `INVALID_TRANSITION` | 적재가 끝나지 않은 자료 |
| 422 | `VALIDATION_FAILED` | 빈 제목·60자 넘음 |

#### 3.23.1 날짜별 식단과 자료 확인

- 올리기(3.22)와 교직원 상세(3.23)에 `document.menu_review`를 더해요. 한 판에 스케줄 담당의 읽기 작업(`menu_read`) 하나를 등록하고 올리기 응답을 먼저 줘요. 상태(`state`)가 `reading`이면 상세를 다시 읽어요. `empty`이면 해당 없음, `ready`이면 끼니와 확인할 칸(`rows`), 편집 권한(`editable`), 같은 범위의 다른 식단(`alternatives`)을 받아요. 보호자에게 이 검토 정보는 주지 않아요.
- 날짜 조회(`GET /api/v1/meals?from=2026-12-14&to=2026-12-18`)는 양끝 포함 최대 32일이에요. 보호자는 선택한 자녀(`child_id`), 담임은 담당 반(`classroom_id`)을 줘요. 원장은 반을 생략하면 원 전체 자료를 봐요. `items`의 각 등원일에 `date`, `meals`, 확인 중인 끼니 이름(`missing`)이 있어요. 끼니(`meal`)마다 음식(`dishes`)의 이름(`name`), 원문 표시(`marks`), 번호(`numbers`), 풀이(`names`), 불명 여부(`uncertain`)를 줘요. 교직원은 검사 통과 뒤 확인 전(`pending`)과 확인함(`confirmed`)을 구분해요. 번호를 확인할 때는 그 번호의 뜻만 비워요. 오늘부터의 끼니에는 `allergy`가 있을 수 있어요. 주의 품목(`item`)마다 들어간 음식(`answer: yes`)과 아직 확인하지 못한 음식(`unknown`)의 이름(`foods`)이에요. 안 들어간 것이 확인된 음식은 싣지 않아요. 보호자는 선택한 자녀의 품목만, 교직원은 보고 있는 반의 품목을 누구 것인지 없이 받아요.
- 옛 관찰 기록 화면은 조회한 오늘 날짜의 점심 중 `status=confirmed`인 `dishes[].name`을 순서대로 모두 선택지로 써요. 음식 이름을 쉼표로 다시 나누거나 끝 글자로 걸러 내지 않아요. 오늘 점심이 없거나 확인 중이면 음식 선택지를 만들지 않아요. `unread`는 원문을 읽지 못한 장부 상태라 음식 조회에 실리지 않아요.
- 원문 확인(`PUT /api/v1/documents/{document_id}/menu`)은 자료의 현재 줄 id 목록(`version`)과 날짜별 줄(`rows`), 번호와 뜻의 짝(`legend`), 선택으로 대체하는 다른 줄 id 목록(`replace`)을 받아요. 각 줄에 날짜(`day`)·끼니(`meal`)와 각각의 원문(`when`, `label`), 음식명과 표시 문자열의 짝 목록(`foods`)을 줘요. 남길 식단이나 풀이가 없으면 `no_menu`를 명시해요. 이미 바뀐 자료는 409, 원문과 맞지 않는 값은 422예요. 응답은 새 `menu_review`예요. 새 주소의 모의 모드는 조회 시 빈 목록, 확인 시 404예요.
- 식단 읽기 지시문(`menu_book` v4)은 자료 전체를 순서대로 옮겨요. 긴 글은 300줄·12,000자씩 나누고 원문 줄 번호를 유지해요. 답의 꼴이 어긋나거나 원문과 다르게 옮긴 음식이 있으면 그 칸을 알려 한 번 더 물어요. DB를 반납하고 호출하며, 연결이 끊기면 두 번까지 다시 불러요. 실패하면 원 자료에 확인할 일로 남겨요. [선택 근거](../Step4/결정_근거_원_장부.md)
- 알레르기 물음은 `menu_review.questions`로 와요. 자료를 올린 교직원과 원장에게만 싣고, 다른 교직원에게는 빈 목록이에요. 품목(`item`)마다 앞으로 남은 날짜의 음식(`foods`의 `day`·`meal`·`name`·`answer`)과 추천 음식 이름(`suggested`)이 있어요. 품목 글과 음식만 있고 어느 아이의 것인지는 없어요. `null`이면 추천을 고르는 중이니 상세를 다시 읽어요. 물음은 저장하지 않고 지금 식단과 지금 확인된 메모로 셈해서, 새 메모가 확인되면 더해지고 지난 날짜는 빠져요.
- 음식마다의 `absent`는 이름으로 보면 들어 있을 만한데 적히지 않은 번호예요(예: `난류 번호(①)`). 번호로는 알 수 없는 품목이나 번호를 안 쓴 끼니면 null이에요.
- 답하기(`PUT /api/v1/documents/{document_id}/menu/allergies`)는 `answers`에 품목(`item`)과 화면에 보인 음식마다의 답(`foods[].answer`: `yes`·`no`·`unknown`)을 한 번에 받아요. 화면은 누르지 않은 음식을 `unknown`(아직 모름)으로 보내고, `unknown`이 남은 물음은 현황의 `menu_tasks.questions`에 그대로 남아요. 답은 날짜·끼니·음식 이름에 묶여서, 식단이 바뀌면 바뀐 음식만 다시 물어요. 물음이 사라졌거나 음식이 모두 바뀌었으면 409, 올린 교직원과 원장이 아니면 403이에요. 응답은 새 `menu_review`예요.
- 그날 대조는 코드가 해요. 음식에 붙은 번호의 이름이 품목과 같으면 담임에게 알려요. 번호가 없으면 안 든 것으로 봐요. 번호로 알 수 없을 때(19가지 밖의 품목, 풀이에 없는 이름, 번호를 하나도 안 쓴 끼니, 뜻을 모르는 번호, 이름으로 보면 들어 있을 만한데 번호가 없는 음식)는 올린 사람의 답을 봐요. `yes`면 알리고 `no`면 지나가고, 답이 없거나 `unknown`이면 담임이 확인해요.
- AI는 두 가지 일에만 써요. 보호자가 적은 품목을 19가지 이름과 음식 이름에 나오는 말에 잇는 일(`menu_allergy` v5, 품목 하나에 한 번이고 모든 원이 같이 써요)과 물음 화면의 추천(`menu_question` v1, 물음마다 한 번)이에요. 품목을 잇지 못하면 번호로 알 수 없는 것으로 보고 물어요.

#### 3.23.2 다른 자료와 다르게 적힌 곳 [제안]

담임이 "재롱잔치는 12월 17일이에요"라고 올렸는데 먼저 올린 통신문에는 18일이라고 적혀 있으면, 자료를 세우지 않고 그 줄만 사람에게 물어요. 무엇이 같은 이야기인지는 스케줄 담당 AI가 두 원문을 같이 보고 정하고, 서버는 그 값이 원문에 그대로 있는지와 달력으로 같은 날인지만 봐요.

- 올리기(3.22)와 교직원 상세(3.23)의 `document.comparison`은 맞춰 보는 중 `waiting`, 끝남 `done`, 못 맞춰 봤거나 못 맞춰 본 곳이 있음 `failed`예요. `failed`여도 찾은 곳은 `conflicts[]`에 있어요. 이 기능 전에 올린 자료는 null이에요. `waiting`이면 상세를 다시 읽어요.
- `document.conflicts[]`에는 `id`, 무엇이 다른지 `label`, `kind`(date·text), 이 자료의 `value`·`location`, 다른 자료의 `other_document_id`·`other_document_title`·`other_location`·`other_value`가 있어요. 여기에 이 자료가 어느 쪽인지 `side`(new는 나중에 올린 자료, old는 먼저 올린 자료), 쉬는 날 이야기인지 `closed`, 고른 쪽 `choice`(안 골랐으면 null), 지금 이 사람이 고를 수 있는지 `can_choose`, 양쪽 원문 줄 `lines[]`를 더해요. 담임에게는 원 전체 자료와 담당 반 자료의 줄만 줘요.
- 목록과 상세의 `open_conflicts`는 아직 안 고른 곳의 수예요.
- 학부모에게는 `conflicts`가 늘 비어 있어요. 대신 원에서 확인 중인 이 자료의 줄만 `checking[]`(조각 `index`, 줄 `line`, 값 `value`)으로 줘요. 고른 뒤에는 맞지 않다고 정한 줄만 `changed=true`로 남아서 그 값 옆에 '바뀌었어요'라고 보여요. 다른 자료의 제목이나 값은 가지 않아요.
- 학부모 질문의 답을 쓰는 AI에는 검색된 조각에 `open_lines[{text,value,state,now,now_chunk_id}]`를 붙여 보내요. `state`는 고르기 전이면 "원에 확인 중", 고른 뒤 맞지 않는 줄이면 "바뀜"이고, `now`는 맞다고 정한 줄, `now_chunk_id`는 그 줄이 적힌 조각이에요. AI가 `now`를 글자 그대로 인용하면 카드의 근거에는 그 줄이 적힌 자료가 남아요. 질문한 보호자가 볼 수 없는 자료의 줄이면 둘 다 비워요. 답 초안은 걸린 값만 확인 중이라고 쓰고 나머지는 평소처럼 답해요. 새로 올린 자료는 맞춰 보기가 끝날 때까지 답에 쓰지 않아요('바꾸기'로 올린 자료는 바로 써요).
- 원장 현황(3.18)의 `document_tasks[]`는 쉬는 날로 정할지 물을 날(`closed`, `date`·`end_date`), 원장이 골라야 하는 곳(`choose`), 날짜를 확인할 일정이 있는 자료(`events`), 읽거나 맞춰 보지 못한 자료(`retry`)예요. 쉬는 날은 여러 자료에 적혀 있어도 날마다 한 번만 물어요. 담임이 고르거나 확인할 수 있는 반 자료는 담임에게 알림이 가고 여기에는 없어요.

**맞는 쪽 고르기 — `POST /api/v1/documents/{document_id}/conflicts/{check_id}`.** 본문은 `{"choice": "new"}` 하나예요. `both`는 서로 다른 행사라 둘 다 맞다는 뜻이고, 두 자료 모두 그대로 써요. 200과 고친 document(조각 없음)를 돌려줘요. 두 자료가 모두 반 자료이고 쉬는 날 이야기가 아니면 겹치는 반의 담임도 고르고, 그 밖에는 원장만 골라요.

고른 뒤 진 값이 보호자에게 보인 자료나 확인한 일정에 있었으면 해당 반마다 정정 검토를 만들어요. `correction.md` v1으로 행사·항목 이름과 앞뒤 값을 받아 글을 쓰고, 원문 숫자 대조 뒤 기존 '답 검사'가 `{"answer":true}`로 뒤 값이 맞는 뜻인지 확인해요. 확인 실패 때는 입력 값만 채운 한 줄을 써요. 첫 초안은 `event_checks.conflicts[0].notice`에 남겨 모든 반이 같은 글을 검토하며 자동으로 발송하지 않아요. API 주소·응답 칸은 같아요.

**다시 맞춰 보기 — `POST /api/v1/documents/{document_id}/comparison`.** 본문은 없어요. `failed`인 자료만 202로 받고 document를 돌려줘요. 일정 읽기부터 실패했으면 읽기와 맞춰 보기를 이어서 다시 해요.

| HTTP | `code` | 조건 |
| --- | --- | --- |
| 403 | `FORBIDDEN_ROLE` | 학부모, 원장이 골라야 하는 곳을 담임이 고름 |
| 404 | `NOT_FOUND` | 없는 자료·다른 반 자료, 이 자료와 상관없는 `check_id` |
| 409 | `INVALID_TRANSITION` | 다른 사람이 먼저 골랐거나 한쪽 자료가 바뀜, 실패하지 않은 자료를 다시 맞춰 봄 |
| 422 | `VALIDATION_FAILED` | `choice`가 셋 중 하나가 아님 |

#### 3.23.3 자료에서 옮긴 일정 [제안]

통신문에 "재롱잔치 12/18(금)", 규정집에 "개원기념일은 쉬어요"라고 적혀 있으면 자료를 올리자마자 원 일정의 확인 전 줄로 옮겨 원문 줄과 나란히 보여요. 무엇이 행사이고 쉬는 날인지는 스케줄 담당 AI가 읽고, 서버는 이름과 날짜 글자가 그 줄에 그대로 있는지, 숫자와 요일이 달력과 맞는지만 봐요.

일정 읽기 지시문(`event_book` v9)은 원에서 아이·보호자에게 일이 있는 날만 옮기고, 자료가 나온 날·다른 곳에 실리는 날·지난 일을 돌아보는 날짜는 제외해요. 교육 주제 자체는 빼되 방학과 그 안의 돌봄 운영·미운영 기간은 겹쳐도 각각 옮겨요. 모이는 일은 event, 이어지는 상태·기한은 period, 돌봄까지 아무도 오지 않는 날만 closed예요. 여러 날 쉬고 다시 시작하는 첫날만 챙길 날로 적고, 하루 쉰 뒤 평소대로 나오는 날과 쉬지 않고 평소대로 운영하는 날은 일정에서 빼요. 이 날짜들은 date_refs에서 other_dates로 답해요. 기간 안에서 날·나이·반별로 하는 일이 다르면 이름에 차이가 남도록 나눠요. 이름은 보호자가 알아볼 수 있게 원문에 있는 말로 짧게 쓰되 글자·순서는 달라도 돼요. 원문에 없는 사실을 더하지 않고 기한은 무엇을 내거나 신청하는 마감인지 드러내요. 표에 나뉜 칸은 이어서 이름으로 써요. 한 문장에 따로 챙길 날이 둘이면 각각 적어요. 달력 표에 날 숫자만 있으면 제목과 적용 시작일·끝일이 같은 연월을 가리킬 때만 원문·달력 대조를 통과하고, 연월이 여러 개면 사람이 확인해요.
PDF·찍은 서류 자료(notice·schedule·menu·policy)는 AI가 켜져 있으면 쪽 그림에서 글을 먼저 옮겨요. 글자가 있는 PDF는 이름·연락처·얼굴을 덮은 200dpi 그림, 글자 20자 미만인 스캔 쪽은 덮지 않은 200dpi 그림, 그림 파일은 방향을 세운 긴 변 2400 이하 JPEG95예요. 스캔·찍은 서류 속 이름·얼굴·번호는 가리지 못한 채 OpenAI·TypeSafe로 전송돼요. 옮긴 글과 의심 줄은 저장 전에 같은 민감정보 가림 함수를 줄별로 써요(`page_read` v2). 쪽마다 나란히 옮기고 Jev에 전체 차이와 줄을 묻되(물음에서만 제목 표시 `## `를 빼고 3초 제한), 차이 점수가 0.3 이상이면 0.5 미만인 줄 1~8개는 가린 200dpi 그림에서 가로 전체·위아래 3% 여백으로 잘라 두 배로 키워 나란히 다시 옮겨요(`page_line` v1). 새 줄의 대조 점수가 0.5 이상일 때만 그 줄을 바꾸고, 실패한 줄은 원래 글과 의심 표시를 남겨요. 낮은 줄이 없거나 8개를 넘으면 쪽 전체를 한 번 다시 옮겨요. 다시 옮겨도 차이 점수가 0.3 이상인데 0.5 미만인 줄이 없으면 줄을 짚지 않고 ‘○쪽은 빠지거나 다르게 옮긴 곳이 있을 수 있어요’만 알려요. Jev에 주는 그림만 기존 JPEG 변환으로 긴 변 1,568px 이하로 맞추며 옮기기 그림은 200dpi를 유지해요. 옮기기와 대조는 합쳐 45초 안이며 DB 연결을 놓고 기다려요. 45초에 끝나지 않은 쪽은 그 쪽에서 뽑은 글을 이어 쓰고 표시를 남겨요. 저장된 조각·검색·식단·일정·인용은 옮긴 글을 쓰고, 일정의 첫 읽기·매주 물음은 그림 없이 #820의 글·줄 번호로 읽어요. 마지막 이름·날짜·쉬는 날 확인만 같은 그림으로 전체 요약→줄별 점수→쉬는 날을 확인해요. 줄별 점수가 0.5 미만인 일정은 전체 요약이나 다시 물은 답이 맞다고 해도 사람이 확인해요. 긴 자료를 나눠 읽을 때 같은 날 같은 일을 두 묶음이 다 적었으면 반 이름까지 적은 줄을 남겨요. 실패하고 그 쪽에 실제 추출 글이 있으면 ‘글자만 읽었어요’를, Jev만 실패하면 ‘그림과 맞춰 보지 못했어요’를 가린 그림의 비공개 zip 안에 남겨요. 의심 줄의 box는 ‘이 근처’ 표시이며 정답을 보증하지 않아요. 상담 시간표는 기존 글 추출을 유지해요. DB 없는 재기 입구 `page_read.read(filename, data, names, reasoning_effort="low")`는 옮기기에만 기본 low와 그림 detail high를 써요. 생각하는 정도는 명시한 다른 값이나 None(모델 기본값)으로 비교할 수 있고, 다른 AI 부름의 기본 설정은 그대로예요.


이름 글자가 원문과 다르면 오류로 돌려보내지 않고 이름과 날짜의 짝을 확인해요(`event_pair` v4). 가린 이름·연락처를 유지한 묶음 전체 원문을 공통 lines로 한 번 보내고, 물음에는 이름·날짜·끝날·원문 줄 번호·종류를 담고, 매주 하는 일은 요일도 담아요. 기한은 내거나 신청하는 마지막 날로 확인해요. 같은 id의 여러 날짜·기간도 이름이 맞고 각 날·기간에 해당하는지 한 물음으로 확인하며, 쉬거나 하지 않는 기간도 포함해요. 미루는 날·바뀌기 전 날짜는 각각 있는 일이 아니에요. 기존 짝 확인과 자료 묶음당 한 부름으로 묻고, 예인 일만 날짜별 다른 key로 남겨요. 아니오·무응답·실패는 사람이 확인해요. 같은 날짜 번호에 다른 답이 오면 재질문하고 같은 답의 반복은 허용해요. 짝 확인에서 같은 번호의 예·아니오가 함께 오면 사람이 확인해요. 매주 하는 일의 요일이 기간에 한 번도 없으면 “요일과 기간이 맞지 않아요”로 남겨요. 확인하지 못한 짝은 “이름과 날짜의 짝을 확인해 주세요”로 보여요. 날짜 글자·원문 줄·끝날·달력 검사는 유지해요. 날짜와 끝날의 원문 글자는 해당 줄과 바로 다음 줄을 이은 글에서 공백만 빼고 대조해요. 시작 날짜의 첫 숫자는 지정한 원문 줄에서 시작해야 하고, 표 행 경계는 잇지 않아요. 다음 줄의 요일도 달력과 대조해요. 날 숫자만 있는 달력 칸은 원래 줄의 공백 경계로 숫자를 대조해요. 자료 묶음은 제목 포함 80줄까지예요. 묶음의 뒤쪽 절반에 새 제목이 있으면 그 앞에서 끊어서, 반 이름이 적힌 머리와 그 아래 날짜를 함께 읽어요. 상담 제안은 읽힌 장부 이름을 원문에서 다시 찾지 않고 그 날짜·자료의 원문 인용으로 연결해요. 인용은 300자까지 보관하며, 실제 자료에 포함되는지 계속 대조해요. 같은 날 같은 일의 중복은 한 줄이에요. 두 자리 연도는 `YY.MM.DD`의 세 칸이 모두 두 자리이고 적용 시작 연도의 ±1년일 때만 대조해요. 식단 날짜 형식은 그대로예요. 월~금이 모두 든 기간은 하루씩 펼치지 않아요.

- 올리기(3.22)와 교직원 상세(3.23)의 `document.event_review`는 `state`와 `rows[]`예요. 옮기는 중 `reading`, 읽지 못함 `failed`, 앞으로 할 일정 없음 `empty`, 확인할 수 있음 `ready`예요. 학부모와 이 기능 전에 올린 자료는 null이에요. 지난 일정은 묻지 않아요.
- `rows[]`는 `id`, `title`, `date`, `end_date`, `kind`(event·period), `closed`, 원문 줄 `quote`와 위치 `location`이에요. 매주 하는 일은 한 줄이고 `weekdays`에 요일, `date`에 첫 회, `last_date`에 마지막 회가 있어요.
- `status`는 옮겼고 확인 전 `pending`, 날짜를 사람이 확인해야 함 `unread`, 확인함 `confirmed`예요. `unread`는 까닭 `reason`("날짜와 요일이 달력과 맞지 않아요")이 있고, 확인할 때까지 달력·답·알림 어디에도 쓰지 않아요.
- 새 판으로 바꾼 자료면 앞 판에서 확인한 일정과 견줘요. 날이 바뀌었으면 `before`에 확인했던 날이, 새 판에 없으면 `missing=true`가 와요. 다른 자료와 날짜가 다르면 `conflict=true`이고 `conflicts[]`에서 맞는 쪽을 골라요(3.23.2).
- 확인·고치기는 원 일정의 `POST /api/v1/calendar/events`(3.35)에 `replaces`로 이 줄(`before`가 있으면 그 값)을 보내고, 일정이 아니면 `DELETE /api/v1/calendar/events/{id}`를 불러요.
- AI는 자료 묶음마다 일정 읽기 한 번(어긋난 칸은 한 번 더)과 필요한 짝 확인 한 번을 불러요. 같은 행사 묶기에서는 이름이 같은데 다르다고 한 짝과, 이름이 다른데 같다고 한 짝을 한 부름에 다시 봐요(`event_match` v2). 처음부터 이름이 같고 같은 행사라고 한 짝은 다시 묻지 않아요. 이름이 다른 짝에서 답이 갈리거나 재확인이 실패하면 행사 번호를 합치지 않고 같은 날짜여도 기존 고르기(choose)에 두 원문을 남겨요. 이 재확인의 형식이 틀리면 추가 부름 없이 고르기로 가요. 기존 확인 일정의 원문 위치가 없어 고를 수 없으면 맞춰 보기 실패로 남겨요. 아이 이름과 연락처는 가려서 보내요.

### 3.24 반 아이 목록 — `GET /api/v1/classrooms/{classroom_id}/children`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 알림장 메모를 쓸 아이를 이름순으로 고른다(FR-10). 아이마다 보호자가 확인한 돌봄 메모를 같이 본다. |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | 경로 classroom_id(UUID, 필수)만 받는다. 페이지 쿼리는 없다. |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | 현재 배정 기간 안에 있는 담임과 같은 기관 원장만 볼 수 있다. 학부모가 부르면 403 FORBIDDEN_ROLE, 없는 반이나 범위 밖 반이면 404 NOT_FOUND다. |
| ⑥ 정상 응답 | 200 + `{ items: [{ id, display_name, classroom_id, profile_photo, care_notes }] }`. 이름 오름차순이고, 아이가 없으면 items는 []다. profile_photo는 사진이 없으면 null이다(3.41). |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE, 404 NOT_FOUND, UUID 형식이 틀리면 422 VALIDATION_FAILED. |
| ⑧ 실행 규칙 | 요청할 때마다 담임 배정 기간과 기관을 확인한다. 보호자·계정 정보는 보내지 않는다. 돌봄 메모는 이 화면 응답에만 싣고 알림장·답변 AI에는 보내지 않는다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `classroom_id` | 경로 | string(UUID) | 필수 | 불가 | 볼 수 있는 반 | 목록을 받을 반 |
| `items[]` | 응답 | object[] | 항상 | 빈 목록 가능 | display_name 오름차순 | 해당 반 아이 전부 |
| `items[].id`·`classroom_id` | 응답 | string(UUID) | 항상 | 불가 | 아이 ID·반 ID | id는 child_memos의 child_id로 보냄 |
| `items[].display_name` | 응답 | string | 항상 | 불가 | 아이 표시 이름 | 목록에 보여 줄 이름 |
| `items[].profile_photo` | 응답 | object 또는 null | 항상 | null 가능 | `{file_url}` | 아이 프로필 사진(API 75 주소). 내 정보·로그인의 `children[]`에도 같은 필드가 있다 |
| `items[].care_notes[]` | 응답 | object[] | 항상 | 빈 목록 가능 | 새것부터 | 보호자가 확인한, 지금 유효한 돌봄 메모. `{ id, category, content, confirmed_at }`. 확인 전·지운 메모·바뀐 옛 메모는 없음. category는 3.25와 같고 없으면 null |
| `children[].classroom_name` | 응답(내 정보·로그인) | string | 학부모만 | 칸 자체가 빠짐 | 반 이름 | 학부모 화면 머리에 아이 옆 반 이름을 써요 |

```http
GET /api/v1/classrooms/00000000-0000-4000-8000-000000000102/children
HTTP/1.1 200 OK
{"items": [{"id": "00000000-0000-4000-8000-000000000502", "display_name": "바다", "classroom_id": "00000000-0000-4000-8000-000000000102", "profile_photo": {"file_url": "/api/v1/children/00000000-0000-4000-8000-000000000502/profile-photo"}}]}
```

### 3.25 내 AI 기억 보기·지우기 — `GET /api/v1/memories`, `DELETE …/memories/{memory_id}`

내가 알려 준 내용을 직접 보고 지워 다음 처리부터 쓰지 않게 하는 API예요. 세 역할이 자기 기억을 보고, 학부모는 자기 선호와 현재 보호자 관계가 있는 아이의 돌봄 메모(pending 포함)를 본다. 담임은 본인 기억과 본인이 승인한 답·본인 규칙을 본다. 원장은 본인 기억만 본다. 다른 가정·기관의 기억과 삭제한 기억은 보이지 않으며, 범위 밖 삭제·확인은 404와 거부 이력을 남긴다.

| 필드 | 위치 | 타입·규칙 | 뜻 |
| --- | --- | --- | --- |
| `kind` | 쿼리, 선택 | rejection_reason·preference·tone·care_note·saved_answer·rule | 생략하면 볼 수 있는 모든 종류 |
| `page`·`size`·`sort` | 쿼리 | 공통 목록 규칙, created_at·-created_at | 종류를 합친 뒤 쪽 나누기 |
| `items[].id` | 응답 | 기억은 양의 정수, 승인 답·규칙은 UUID | 원 항목 ID 유지 |
| `items[].kind`·`title`·`content`·`reason_code`·`structured`·`created_at` | 응답 | 종류·한 줄 제목·내용·이유 코드(null 가능)·구조화 값·생성 시각 | 기존 칸에 title만 추가 |
| `items[].title_generated` | 응답, 기본 false | boolean | 서버가 붙인 공통 규칙 제목일 때만 true예요. 화면은 이때 내용 미리보기를 제목으로 써요. |
| `items[].structured.reason_generated` | 응답, 선택 | boolean | 사유가 비어 서버가 대신 넣은 문장일 때 true예요. 이때만 본문을 접어요. 칸이 없는 옛 행과 false인 직접 쓴 제목·본문은 그대로 보여요. |
| `items[].structured.category` | 응답, 선택 | 투약·알레르기·귀가·건강 중 하나 | 기억 AI가 분류한 `care_note`에만 있다. 확인한 알레르기 메모는 그날 식단과 맞춰 담임 확인을 만드는 데 쓴다. 돌봄 메모는 분류와 상관없이 알림장·문의 답변 AI에 보내지 않는다. |
| `items[].structured.items` | 응답, 선택 | 문자열 배열 또는 null | 기억 지시문 t14-v0.12가 정한 알레르기 주의 음식이에요. 메모에서 대조한 품목만 담고 미정이면 null이에요. 분류가 없는 옛 메모도 분류 전까지 미정으로 다뤄요. 일반 돌봄으로 확인한 경우 category는 null이고 category_checked가 true예요. |
| `items[].structured.replaces` | 응답, 선택 | 정수 | 보호자가 새 돌봄 메모를 확인하면 사용을 끝낼 옛 메모 번호 |
| `items[].structured.superseded_by` · `superseded_at` | 응답, 선택 | 정수 · ISO 8601 시각 | 옛 기억을 대신하는 새 번호와 사용을 끝낸 시각. 옛 내용과 각 요청 번호(`request_id`)는 목록에 남는다. |
| `items[].child_id`·`child_name` | 응답 | UUID·string 또는 null | 돌봄 메모의 아이 |
| `items[].confirm_status`·`confirmed_at` | 응답 | pending·confirmed·discarded, date-time 또는 null | 보호자가 기억해 달라고 한 시각 |
| `items[].source` | 응답 | memory·saved_answer·rule | 원 종류 |
| `saved_answers[]` | 응답 | id·question·answer·status·approved_at | 담임 본인이 승인한 답, 다른 역할은 빈 목록 |
| `rules[]` | 응답 | id·reason_code·rule_text·status | 담임 본인의 proposed·active·off·declined 규칙, 다른 역할은 빈 목록 |
| `total`·`page`·`size` | 응답 | 정수 | 범위·종류로 거른 뒤 쪽 나누기 |

DELETE는 본인 기억과 학부모의 자기 아이 돌봄 메모만 지우며 성공은 204다. content와 structured를 비우고 deleted_at을 남겨 이후 모든 작성 입력에서 제외한다. 승인 답과 규칙의 UUID는 이 삭제 주소에 보내지 않는다. 화면은 `items[].source`로 버튼 주소를 고른다.

| `source` | 화면 버튼 | 주소 |
| --- | --- | --- |
| `memory` | 지우기 | `DELETE /memories/{id}` (정수 id). 돌봄 메모 pending은 API 67로 기억·버리기 |
| `saved_answer` | 끄기·다시 켜기 | API 69 `PATCH /saved-answers/{id}` `{status:"off"\|"active"}` |
| `rule` | 끄기 | 3.17 `POST /memory-rules/{id}/decision` `{decision:"off"}`. 끈 규칙은 목록에 status off로 남고, 같은 이유 거절이 끈 뒤로 최근 90일 안에 3번 더 쌓이면 새 제안 카드로 다시 묻는다(FR-20). 끈 규칙을 그대로 다시 켜는 주소는 없다 |

보호자 기억 후보(선호·돌봄 메모)는 보호자의 현재 약관 판 동의를 다시 확인한 뒤 만든다. `ai_processing`이 없으면 기억 추출 모델에 글을 보내지 않고, 돌봄 메모는 `child_info`·`child_health`까지 있어야 저장한다. 동의가 있으면 낱말과 상관없이 기억 AI에 묻고, 반복 선호인지·돌봄인지·일회성인지는 AI가 정한다(0개도 가능). 병명과 가정사 표현은 입력에서 가려요. 병원·해열제처럼 진료와 약에 쓰는 말은 부탁의 조건일 수 있어 가리지 않아요. 원문에서 따로 떼어 쓸 수 있는 부탁만 복사해요. 의료·가정사 단서가 있는 문장의 후보는 기억 안전 확인(v4)에 가린 원문과 함께 한 건씩 물어요. 개인의 병명·진료·약·치료 사실이나 다른 아이 정보가 남거나, 언제·무엇에 대한 부탁인지가 빠졌거나, 재확인에 실패하면 그 후보는 저장하지 않아요. 연락·상담 선호의 시각과 요일은 기억 AI가 풀고 코드는 HH:MM과 요일 범위만 봐요. 모양이 틀린 칸이나 정하지 않은 칸은 그 칸만 빼고 구절은 남겨요. 돌봄 내용이 의심되는 선호는 연락 방법만 담겼는지 재확인해요. 모델이 없거나 실패한 대역도 재확인이 필요한 후보는 저장하지 않아요.

기억 AI는 이름·민감정보를 가린 기존 기억(`existing`, 최근 10건) 중 계속 바꿀 대상만 `replaces`로 고른다. 한 번뿐인 예외는 후보에서 빼고 불분명하면 null로 둔다. 같은 원·주인·종류인지 확인하고 돌봄은 아이까지 대조한다. 선호는 저장 즉시, 돌봄은 remember 때 옛 기억을 이후 AI 입력·상담·중복 비교에서 뺀다. 버린 후보는 기존 메모에 영향을 주지 않는다.

API 67 `POST /memories/{memory_id}/confirm`은 `{decision:"remember"|"discard"}`를 받는다. 그 아이 보호자만 pending 후보를 결정하며 다른 상태는 409 INVALID_TRANSITION이다. remember는 confirmed와 confirmed_at, discard는 discarded와 빈 content·structured를 남긴다. 응답은 `{id,confirm_status,confirmed_at}`다. 학부모 요청 상세 `GET /requests/{id}`의 `memory_candidates:[{id,child_name,content}]`에는 그 요청에서 생긴 유효한 pending만 들어간다(없거나 교직원이면 빈 목록). 이미 대체된 후보는 확인할 수 없다(409). 생성 후 14일간 답이 없는 돌봄 후보는 주기 작업에서 discard와 같이 비운다. memory_candidate 앱 알림은 후보마다 한 번이고 원문은 알림에 싣지 않는다.

API 69 `PATCH /saved-answers/{answer_id}`는 `{status:"off"|"active"}`를 받는다. 승인한 담임 본인과 같은 기관 원장만 가능하다. 응답은 `{saved_answer:{id,question,answer,status,approved_at}}`다. off 답은 재사용하지 않아서 다음 문의도 새 근거와 카드로 확인한다. invalidated 답은 다시 켤 수 없고 409 INVALID_TRANSITION이다.

담임의 회신 카드 `edit_approve`가 커밋되면 API 백그라운드에서 원 초안·발송문을 비교한다. `LLM_MODEL_MEMORY`가 켜져 있을 때만 tone 후보 0~2개를 검사해 저장하며(80자 이하 한 문장, 이름 가림, 민감정보 형식·숫자 제외), 본인 tone은 최대 12개이고 같은 문장은 중복 저장하지 않는다. structured는 `{source: edit_approve, card_version: 승인 전 판}`이다. 실패는 memory/tool_failed 이력만 남기고 승인·발송 응답은 성공한다. 다음 문의·알림장 작성에 같은 원·담임의 최신 tone 8개를 표현 지침으로만 넘기며 목록·삭제 계약은 같다.

문의 approve·edit_approve 뒤 `EMBEDDING_MODEL`이 켜져 있으면 질문(아이 이름·민감정보 형식 가림)·실제 발송 답·승인자·요청 반·질문 벡터와 근거 문서를 saved_answers·saved_answer_sources에 저장한다. no_evidence·conflict·근거 0개는 직접 쓴 답도 저장하지 않는다. 같은 원의 원 전체 또는 같은 반 답 중 active이고 모든 근거 문서가 현재 유효·공개·반 허용인 답만 코사인 유사도 0.80 이상 상위 하나를 작성 AI의 prior_answer로 넘긴다. 표현 참고용이고 사실·검사는 새 chunks 인용만 따른다. 기존 문서 변경 트리거로 off 답까지 무효화하며 GET /memories에서 본인이 승인한 답의 상태를 본다.

접수 AI나 자료 찾는 AI가 알림장을 고르면, 현재 보호자 관계가 맞는 아이의 고른 날 sent 알림장도 chunks 후보로 찾는다. 미발송·다른 아이·고르지 않은 날은 제외한다. 후보는 `{chunk_id:null,source:"daily_note",note_id,note_date,title:"M월 D일 알림장",quote}`이며 작성 입력에는 content·score도 있다. 인용은 note_id와 원문을 대조하고 검사 AI도 받는다. 개인 기억과 달리 실제 보낸 알림장은 사실 근거다. card_evidence.chunk_id는 NOT NULL이라 카드 상세의 `card.draft.note_evidence[]`에 이 목록을 보이고, 문서 evidence[]는 기존 모양을 유지한다. 수정 승인 뒤에도 목록을 유지한다. 일반 원 자료 질문은 기존 검색 그대로다. 아이 알림장이 들어간 답은 saved_answers에 저장하지 않는다.

관찰 기록을 고르면 같은 보호자 확인으로 고른 날의 담임 관찰 기록(daily_records, 삭제 제외, 날마다 최근 3개)도 후보로 넣는다. 날짜는 AI가 앞 대화와 글을 받은 날로 정하고, 서버는 달력에 있는 날인지와 조회 범위만 본다. 후보는 `{chunk_id:null,source:"daily_record",record_id,record_date,title:"M월 D일 관찰 기록",quote}`(민감정보 형식 가림)이고 카드 상세의 `card.draft.record_evidence[]`에 같은 방식으로 보인다. 관찰 기록은 보호자에게 바로 보이지 않는 메모라 담임 검토 초안에만 쓰고, 학부모 sources에는 넣지 않으며 saved_answers에도 저장하지 않는다.

근거 후보는 `ANSWER_GATHER`로 모은다. 기본 `agent`이면 서버가 질문 문장으로 문서 4종을 고정 검색하는 대신, 자료 찾는 AI(`agents/graphs/gather.py`, 지침 `agents/prompts/gather.md`)가 범위가 정해진 도구를 골라 불러 모은다. 도구는 `documents(doc_type, query)`(위 문서 검색과 같은 원·반 범위, top_k 8, 민원도 네 종류)와, 아이를 정한 문의에만 여는 `child_records(date, until)`(그날 관찰 기록)·`daily_notes(date, until)`(그날 보낸 알림장)·`care(date, until)`(그날 접수한 투약·귀가 요청과 처리 상태)·`photo_activities(date, until)`(확인한 사진의 반 활동), 문의의 `forecast(date)`다. 아이 도구의 날짜는 묻고 전하기와 같은 지난 366일 안에서 하루나 이어진 여러 날(한 번에 31일까지)을 받는다. 접수 AI가 고른 기간이 31일을 넘으면 최근 31일을 열고 나머지 기간은 읽지 못한 자료로 담임 메모와 작성·검사 AI에 알린다. 접수 AI가 원 자료 검색만 골랐으면 그 결과를 자료 찾는 AI의 found에 넣고 이어서 찾는다. 도구 인자에 기관·아이·보호자는 없다. 범위는 요청 행(기관·반·아이·요청한 보호자의 보호자 관계)에서만 온다. care 후보는 `{chunk_id:null,source:"care_request",request_id,request_date,title:"M월 D일 투약 요청|귀가 요청",quote}`(민감정보 형식·다른 아이 이름 가림, content에 처리 상태)이고 카드 상세의 `card.draft.care_evidence[]`에 관찰 기록과 같은 방식으로 보이며 학부모 sources·saved_answers에는 넣지 않는다. 한 차례에 도구 4개, 최대 3차례 부르고 후보는 원 자료 12개, 아이 기록 62개(31일마다 알림장과 관찰 하나씩)까지다. 후보는 호출마다 1등부터 번갈아 채운다(검색어가 다른 점수끼리는 비교하지 않아, 넓게 찾은 호출이 뒤 차례에 좁혀 찾은 근거를 밀어내지 않음). care 후보는 작성·검사 AI에 보내지 않고 서버가 상태 문장을 써서 답에 붙인다. 감독 AI가 민감한 질문(`child_info`)으로 고른 문의는 작성 AI를 부르지 않는다. 그 밖의 작성·검사·인용 대조·카드 저장은 그대로이고, 자료 찾는 AI가 실패하거나 후보가 하나도 없으면 고정 검색으로 돌아간다. 고정 검색은 원 자료만 찾고 아이의 알림장·관찰 기록은 열지 않는다. 받은함 기본 경로·협업 그래프 검색 노드·AI에게 묻기(documents 도구만)가 같은 방식이다.

### 3.26 알림장 다시 만들기 — `POST /api/v1/daily-notes/drafts/{input_id}/regenerate`

| 항목 | 내용 |
| --- | --- |
| ① 호출 목적 | 저장해 둔 반 입력으로 아직 확인하지 않은 초안만 다시 만든다. 실패하거나 중단된 입력도 이 API로 다시 시도한다. |
| ② 권한 | teacher가 현재 담당 반(대체 담임 배정 기간 포함)에 대해서만 호출한다. 다른 반·다른 기관의 입력이나 없는 입력은 404, 원장·학부모는 403이다. |
| ③ 경로·본문 | input_id는 UUID이고 본문은 없다. activities·activity_items·supplies·child_memos는 저장된 입력을 그대로 쓰고, 보호자 요청과 식단은 실행할 때 다시 모은다. |
| ④ 정상 응답 | 202 + RegenerateResponse `{input_id, draft_status, error, kept_edited}`. kept_edited는 접수할 때 교사가 고쳐서 보존한 미확인 알림장 수(0 이상 정수)다. DB는 queued를 거쳐 running→succeeded 또는 failed로 가고, 모의는 결과를 바로 만든다. 진행과 결과는 API 23·24와 똑같이 조회하며, 기존 DraftResponse에는 kept_edited를 더하지 않는다. |
| ⑤ 차단 | 입력에 sent 알림장이 하나라도 있으면 409 INVALID_TRANSITION이다. 잠금은 발송과 같은 입력 잠금을 쓴다. |
| ⑥ 보존 | ready 알림장은 내용·확인자·시각·검사 항목을 그대로 둔다. draft·needs_check 알림장은 담임이 고친 이력(daily_note_edited)이 있으면 보존한다. 보호자 요청 줄이 코드로 붙어 content가 달라진 것만으로는 보존하지 않는다. 나머지는 새 초안, 새 확인 ID, 새 ai_original로 갱신하되 기존 알림장 ID는 유지한다. 실행하는 동안 생긴 수정·확인은 저장 직전에 다시 검사하고, 초안이 아직 없는 아이는 새로 저장한다. 전입 아이는 카드 목록·상세의 `note_batch.children[].status = missing`으로 먼저 보이며, 기존 아이가 모두 ready라면 보존 규칙에 따라 전입 아이만 새로 생성한다. |
| ⑦ 복구·동시성 | failed면 다시 접수한다. queued·running은 시작한 지 DAILY_NOTE_WRITER_TIMEOUT(기본 300초)이 지나지 않았으면 현재 상태만 돌려주고 작성기를 다시 부르지 않는다. 시작 시점은 반 묶음 카드의 draft.draft_started_at으로 판단하며, 대기 중이면 접수 시각, 실행 중이면 실행 시각이 담긴다. 이 기록이 없는 옛 입력은 created_at을 쓴다. 제한을 넘겼으면 다시 접수하고, 이전 실행이 늦게 낸 성공·실패는 버린다. 재생성 도중에 생긴 교사 수정·확인도 보존한다. |
| ⑧ 이력 | 이력은 아이별 events.daily_note_id에 연결한다. 처음 저장과 재생성 저장은 daily_note_drafted, 내용이 실제로 바뀐 PATCH만 daily_note_edited, 확인은 daily_note_confirmed, 보내기는 daily_note_sent다. 빈 PATCH나 확인 항목 해소만으로는 edited 이력을 남기지 않는다. 확인을 취소하면 기존 returned로 ready→draft를 남기고, 검사가 해소되어 needs_check→draft가 되면 기존 checked로 상태 변화를 남긴다. 재생성을 요청한 사람은 반 묶음 카드의 draft.regenerated_by와 새 drafted 이력의 detail.regenerated_by에 저장하며, 이 저장은 상태 변경과 같은 트랜잭션에서 한다. |

`daily_notes.ai_original`은 선생님이 마지막으로 받은 AI 초안이다. 선생님이 PATCH·확인·발송을 해도 바뀌지 않고, 수정하지 않은 미확인 알림장을 재생성해 저장할 때 새 초안으로 갱신된다. 기존 공개 NoteView에는 이 칸을 추가하지 않는다. 0003 이전 행은 마이그레이션 시점의 content로 채운다. 그 전에 사라진 초안까지 복원했다는 뜻은 아니다. 말투 규칙은 기억 AI가 이 원본과 수정 결과를 이용해 뽑고, 백엔드는 저장·조회·이력만 제공한다.

DB 그래프 실행은 writer·checker를 부르기 직전마다 입력 행의 `xmin`이 실행 토큰과 같은지 확인한다. 다시 만들기로 토큰이 바뀌면 옛 실행은 `Superseded`로 중단하고 작업 실패 이력을 남기지 않는다. 이미 시작한 모델 호출은 끝날 수 있지만 다음 그래프 모델 호출은 막으며, 저장 직전 토큰 검사도 유지한다. 대역 writer의 `write(payload)` 계약은 그대로다. 입력의 `roster_names`에는 보존할 아이를 포함한 현재 반 전체 이름을 넣고, `children`에는 이번에 쓸 아이만 넣는다. 대역은 전체 이름으로 다른 아이 이름을 검사한다. 그래프의 이름 검사에서 `roster_names`를 우선 읽는 연결은 그래프 담당 후속 작업이다. 반 공통 줄은 대역도 그래프의 같은 함수로 만들며, day(오늘 하루)·supplies(준비물)·meal(식사) 순서, 준비물 없음 생략, 해당 날짜 식단 추출을 공유한다. 실행 이력의 `trigger`·자동 재시도 횟수·큐 대기·아이별 복구 집계는 DB 설계서 2.6을 따른다.

### 3.27 [제안] 투약·귀가 요청

교직원 돌봄 목록의 `sort_minute`는 현재 시각 칸이 온전히 시계 표기일 때만 한국 시각 자정부터 센 분(0~1439)이에요. 시각을 정할 수 없으면 null이에요. 원문 표시는 medication_time·pickup_time을 유지해요.

이 절은 투약·귀가 요청(3번의 투약·귀가 칸과 API 34~36·50~51)을 다룬다. FR-16·AC-09에 맞춰 미등록 인계자와 투약 필수값 누락을 표시한다. 투약 용량·시간과 인계자는 AI가 추측하지 않으며, 보호자 원문과 추가 대화를 그대로 보존한다.

| API | 입력 | 응답·권한 |
| --- | --- | --- |
| 기존 3 `POST /requests` | type에 medication·pickup도 받는다. body·child_id·client_request_id는 기존과 같다. pickup이면 pickup_guardian_id 또는 pickup_name·pickup_relation과 희망 귀가 시각 pickup_time을, medication이면 medication_name·medication_dose·medication_time을 선택으로 보낸다. pickup_time은 HH:MM(24시간)이고, 나머지 문자열은 각각 100자 이하다. | 202 received. 같은 키로 다시 보내면 기존 요청과 현재 상태를 200으로 돌려준다. 자기 아이의 보호자만 등록할 수 있다. |
| 34 `GET /children/{child_id}/pickup-guardians` | 아이 UUID | 200 `{items:[{id,display_name,relation}]}`, 이름순이다. relation은 아이와의 관계(mother·father·grandparent·other)이고 이름이 같은 인계자를 가를 때 쓴다. 자기 아이의 보호자, 배정 기간 안의 담임, 같은 기관 원장만 읽을 수 있다. 연락처·로그인 ID는 보내지 않는다. |
| 35 `GET /care-requests` | classroom_id·status(received·assigned·completed·rejected)는 선택이다. page=1·size=20(최대 100)이고, sort는 -created_at(기본)·created_at·-updated_at·updated_at이다. | CareRequestList. 기존 RequestList 항목에 child_id(UUID)·child_name(string)·created_at(접수 시각, date-time)·version·unregistered_pickup·missing_fields·medication_time·pickup_time·completed_at·result_line·intent를 더한다. 투약·귀가의 intent는 늘 ask다. child_name은 children.display_name의 현재 이름이며 두 아이를 구분할 때 쓴다. 담임은 현재 반, 원장은 기관 전체를 본다. next_action은 confirm·complete·null 중 하나다. `last_word`는 접수 뒤 보호자가 이어 쓴 마지막 글 `{message_id,body,sent_at,differs,edited_after[]}`이고 없으면 null이다. differs는 AI가 읽은 값으로 true면 칸과 어긋남, false면 어긋나지 않음, null이면 아직 못 읽음이며, 화면은 false가 아니면 칸보다 먼저 보여 준다. edited_after는 그 글 뒤에 보호자가 고친 칸 이름이다. `field_edits[]`는 보호자가 칸을 고친 때와 칸 이름 `{at,fields[]}`이고 오래된 것부터다. |
| 36 `POST /requests/{request_id}/care-decisions` | `{decision:"confirm"|"complete"|"reject", version:1, pickup_guardian_id?:UUID, reason_text?:string, result_line?:string}` 형식이다. version은 필수이며 양의 정수다. result_line(200자 이하)은 complete에만 받는다. | 200 `{request:{id,status},care:CareOut}`. 배정 기간 안의 담임과 같은 기관 원장만 실제 확인을 기록할 수 있다. |
| 50 `POST /requests/{request_id}/cancel` | 본문 없이 호출한다. | 200 `{request:{id,status},care:CareOut}`. 자기 투약·귀가 요청만 가능하며 completed·rejected면 409다. |
| 51 `PATCH /requests/{request_id}/care` | version(양의 정수)과 고칠 투약/인계자/희망 귀가 시각(pickup_time) 칸을 하나 이상 보낸다. 생략한 칸은 유지하고 null은 비운다. 할 날(`care_date`)도 고칠 수 있다. 오늘~31일 뒤만 받고 비울 수 없다. 함께 접수한 다른 날과 같은 날이면 422다(같은 약이 두 번 가지 않게). | 200 `{request:{id,status},care:CareOut}`. 자기 요청의 received·assigned에서만 가능하다. |

`GET /care-requests`의 `items[].medication_time`은 상세 `CareOut.medication_time`과 같은 string 또는 null이며, 투약 시간이 없거나 귀가 요청이면 null이다.

`pickup_time`은 보호자가 선택한 희망 귀가 시각이다. `HH:MM` 문자열(24시간, `00:00`~`23:59`, 두 자리씩, 정규식 `^([01]\d|2[0-3]):[0-5]\d$`) 또는 null이며, 생략·null은 허용하고 빈 문자열·"4시"·"24:00"·"9:5"는 422다. 생성 시 귀가 이외의 유형에 값을 보내거나, 투약 요청 수정에 이 칸을 보내면 기존 인계자 칸과 같은 422다. `requests.care_detail`(jsonb)에 저장하며 마이그레이션은 없다. 기존 행에 칸이 없으면 null로 읽고, 보호자 본문에서 추출하지 않는다. 다만 다른 부탁과 한 글에 적혀 따로 접수된 귀가는, 글을 나눈 AI가 인용한 시각이 "오후 4시"처럼 또렷할 때만 이 칸에 옮긴다. `GET /requests/{request_id}`의 `care.pickup_time`과 결정·수정 응답 `CareOut.pickup_time`, 교사 목록 `items[].pickup_time`은 같은 값이고, 투약 요청에는 null이다. PATCH에서 생략하면 유지하고 null은 지운다. 시각만 바꿔도 version이 1 증가하고 confirmed_at이 비워져 교사가 다시 확인해야 한다.

교사 목록의 `items[].completed_at`은 상세 `CareOut.completed_at`과 같은 datetime 또는 null이다. **완료 처리 시각(선생님이 완료를 누른 시각). 실제 인계 시각과 다를 수 있어요.** 완료 전에는 null이며, 희망 귀가 시각과 구분해서 보여 준다.

등록 인계자는 같은 기관·같은 아이의 child_guardians에 연결된 활성 학부모 계정이다. 요청에 UUID를 명시했으면 접수할 때와 새로 confirm할 때 검사하고, 틀린 UUID는 422 VALIDATION_FAILED다. 등록 인계자로 확인하면 확인 당시의 UUID·이름·관계를 이력에 보존하므로, 그 뒤 계정이 비활성되거나 아이 연결이 해제되어도 complete를 막지 않는다. 등록 인계자의 confirm·complete에는 같은 pickup_guardian_id를 다시 보내고, 미등록이면 생략한다. reject는 인계자 UUID를 다시 요구하지 않는다. 현장 신원 확인은 교직원이 맡는다.

UUID 없이 이름·관계만 적은 요청도 접수·확인·완료할 수 있고, 기존 '오늘 할머니가 데리러 가요' 시드도 마찬가지다. 이때 상세 care와 교직원 목록의 unregistered_pickup은 true다. 이름·관계마저 없으면 null로 두고 원문을 보여 준다. 교직원이 confirm하는 것 자체가 명시 확인이다. 그래서 confirm하면 별도 checked 이력에 '미등록 인계자 확인'·실제 actor·version을 남기고, 원장에게 알림 1건을 만든다. 원장 경고는 같은 요청에서 인계자 이름·관계가 같으면 정정 후 다시 확인해도 한 번만 만들고, 이름이나 관계가 달라진 인계자는 새 경고 대상으로 본다.

투약 요청에 약 이름·용량·시간이 없거나 공백이어도 요청을 막지 않는다. 대신 medication_name·medication_dose·medication_time 중 빠진 칸을 missing_fields에 넣어 상세 request·care와 교직원 목록에 표시한다. 보호자 본문에서 수치를 뽑아 채우지는 않는다. 요청은 received와 확인 할 일을 그대로 유지하고, 교직원이 대화 전체와 누락을 확인한 뒤 결정한다. 원문만 있는 기존 시드는 투약 세 칸을 모두 누락으로 표시한다. 다른 유형에 투약·인계자 칸을 보내면 422다. **글로만 적은 요청은 AI가 읽어 빈 칸을 채운다(v0.22.6).** 화면 양식 없이 본문에만 "점심 먹고 시럽 2.5ml"처럼 적은 투약·귀가 요청은 접수 직후(놓치면 주기 점검에서) 감독 AI가 본문을 읽어 비어 있는 칸(투약 세 칸, 귀가는 pickup_name·pickup_relation)에 옮기고 missing_fields를 다시 계산한다. AI가 옮긴 값은 본문에 글자 그대로 있을 때만 저장하고(숫자 한가운데를 자른 인용·민감정보 형식·100자 초과는 버림), 본문에 없는 칸은 빈 채로 둬 missing_fields에 남는다. 사람이 넣은 값은 덮지 않고, 그새 보호자가 수정했으면 저장하지 않는다. 숫자에 붙은 단위를 뗀 값(원문 `2.5ml`에 `2.5`)도 버린다. 한 요청은 한 번만 읽으며 `requests.care_detail.ai_read_fields`(AI가 채운 칸 이름 목록, 응답에는 나가지 않음)에 표시한다. 이력(events)과 DB 판은 바뀌지 않는다. 입력 판(version)·알림·등록 안 된 인계자 확인은 바뀌지 않는다. pickup_time과 등록 인계자 연결은 읽지 않는다. mock과 모델 설정이 없는 환경은 읽지 않는다.

투약·귀가 글에 문의·민원·상담이 함께 있으면 감독 AI가 나눈 원문 조각으로 같은 보호자·아이·반의 별도 요청을 접수하고 바로 실행한다. 원래 케어의 상태·완료와 독립적으로 담임 받은함에 남고 보호자는 해당 요청에서 답을 읽는다. 같은 입력 판·항목은 한 번만 만들며, 추가 글이 와도 이미 나눈 항목은 다시 만들지 않는다. 알림(`intent=notice`)과 긴급 중단(`skip_worker`)은 기존 경로를 따른다. 비용 질문도 먼저 분리한 뒤 새 요청에서 원장 직접 답장 경로를 따른다. 문의·민원·상담끼리의 분리는 기존 교사 확인을 유지한다. API 입력·응답 형태는 바뀌지 않는다.

상태는 **received → assigned → completed**로 바뀐다. confirm은 내용을 확인하고 수행을 준비했다는 기록이고, complete는 실제로 투약·인계를 마쳤다는 기록이다. 확인하기 전에 complete를 보내면 409 INVALID_TRANSITION이다. 같은 입력 판에서 같은 단계를 다시 보내면 기존 결과만 돌려주고, 완료한 뒤의 confirm이나 대화 추가는 409다. 이 흐름은 AI 카드 승인이 아니므로 cards·approvals를 만들지 않으며, 실제 주체는 events.actor_type=user·actor_id다.

care.version은 입력 판이다. 처음은 1이고 **보호자 새 글이나 구조화 입력 수정마다 1씩 증가**한다. 확인·완료만으로는 판이 바뀌지 않는다. 교직원은 상세의 care.version이나 교직원 목록의 version을 결정에 담아 보낸다. 그 사이에 보호자 글이나 입력 수정이 왔으면 confirm·complete·reject와 입력 수정 모두 409 CARD_VERSION_CONFLICT와 details.current_version을 돌려준다.


보호자 글은 취소인지 정정인지 자동으로 판단하지 않고, 모두 다시 확인할 대상으로 삼는다. 요청이 assigned이면 received로 되돌리고 confirmed_at을 지운다. 이미 received여도 판을 올리고 담당자(없으면 원장)에게 알림 1건을 남긴다. 교직원은 새 대화 전체를 읽고 최신 판으로 다시 확인한다. 취소 글이 와도 요청 완료나 자동 취소로 처리하지 않으며, 원래 본문과 구조화 입력도 바꾸지 않는다. 새 글·확인·완료는 요청 행의 FOR NO KEY UPDATE 잠금으로 직렬화하고, 상태·이력·알림은 같은 트랜잭션에서 저장한다. 이 과정에서 AI는 실행하지 않는다.

교직원은 received·assigned에서 reject할 수 있다. reason_text는 1~1000자이며 공백뿐인 사유는 422다. 요청은 rejected가 되고 dismissed 이력에 care_decision=reject·reason_text·version·실제 행위자를 남긴다. 학부모에게 care_rejected 알림으로 사유를 전하고, 상세 rejection은 `{reason_code:"other",reason_text}`다. 반려·완료 뒤 재결정은 409다.

학부모의 명시적 취소는 API 50으로 한다. rejected와 cancelled 이력(detail.cancelled_by_parent=true)을 같은 트랜잭션에 저장하고, 담당자(없으면 원장)에게 cancelled 알림을 보낸다. 학부모 목록·상세·타임라인의 표시는 "취소함"이며, 교직원 목록에서도 구분한다. 요청 원문·추가 대화·확인 당시 인계자·입력 판은 보존한다. 추가 글에 "취소"라고 쓴 것만으로 이 API를 대신하지 않는다.

API 51은 requests.care_detail을 부분 수정하고 missing_fields를 다시 계산한다. 투약 요청에는 투약 세 칸만, 귀가 요청에는 인계자 세 칸과 pickup_time만 허용한다. 등록 인계자는 현재 활성·아이 연결을 다시 검사하고 이름·관계를 갱신하며 희망 귀가 시각은 보존한다. UUID를 다른 사람으로 바꾸거나 null로 비우면 이전 사람의 이름·관계를 지우고 이번 입력이나 등록 정보로 채운다. 구조화 입력을 바꾸면 received로 돌아가고 confirmed_at을 지우며 입력 판을 1 올린다. care_updated 이력에는 fields·version만 남기고 값은 care_detail에 둔다. 담당자(없으면 원장)에게 care_requested("보호자가 입력을 수정했어요. 다시 확인해 주세요.")를 보낸다. 미등록 인계자로 바뀌면 checked 이력의 pickup_snapshot과 원장 경고를 바로 남긴다. 같은 이름·관계의 경고 중복 제거는 confirm과 공유한다. pickup_snapshot과 unregistered_pickup_key는 인계자 신원 전용이라 pickup_time을 섞지 않으며, 시각만 수정하면 새 신원 경고 없이 판 증가와 재확인으로 처리한다. 원래 본문·대화는 바꾸지 않고 AI를 부르지 않는다. 수정·취소·반려도 확인·완료와 같은 요청 행 잠금으로 직렬화한다.

CareOut은 version·pickup_guardian_id·pickup_name·pickup_relation·pickup_time·unregistered_pickup, medication_name·medication_dose·medication_time·missing_fields·confirmed_at·completed_at·result_line으로 이뤄진다. result_line은 complete 때 교직원이 남긴 처리 결과 한 줄이고, 비우면 시각 없는 기본 문장("투약 완료 처리했어요"·"귀가 요청을 완료 처리했어요")을 넣는다. completed_at은 완료 버튼을 누른 시각이라 실제 투약·인계 시각과 다를 수 있어 기본 문장에 넣지 않는다(PM 결정 12/02, #453). 완료 전에는 null이다. 다른 요청 유형이면 care는 null이다. 확인·완료 시각은 한국 시각으로 주고, 교직원 신원은 응답에 넣지 않는다. 학부모는 기존 목록·상세·대화·SSE에서도 자기 요청을 볼 수 있다. 이때 SSE는 AI 단계 없이 현재 상태를 담은 done 하나로 끝난다. 민원용 POST /confirm과 상담 시간 선택은 409 INVALID_TRANSITION이다.

확인·완료 알림의 body는 상태 이름이고, 할 날(care_date)이 누른 날과 다르면 "12월 24일 요청 · 인계 완료"처럼 그 날짜를 앞에 적는다. 알림 종류는 접수·입력 수정 때 담당자에게 가는 care_requested, confirm하면 신청 학부모에게 가는 care_confirmed, 완료하면 학부모에게 가는 completed, 반려하면 학부모에게 가는 care_rejected, 학부모 취소 때 담당자에게 가는 cancelled다. 정정과 미등록 인계자 경고에는 기존 care_requested를 고정 본문과 함께 쓰며, 알림에 투약 지시나 추가 대화 원문은 싣지 않는다. 귀가 알림은 아이 안전 때문에 18시 뒤나 주말에도 즉시 보내고, 발송에 실패해 재시도할 때도 근무일로 미루지 않는다. 반면 투약의 교직원 알림은 기존 근무 시간 규칙을 유지한다. 같은 이벤트·같은 수신자 알림은 한 번만 만든다.

알림장 초안은 같은 날 요청의 구조화 입력·완료 기록과 request 출처를 medication·pickup 줄로 연결한다. content.items[].request_status는 읽기 전용이며, 연결된 요청의 현재 상태(received·assigned·completed·rejected)를 보여 준다. 같은 아이·종류의 돌봄 요청에서 코드가 만든 줄 글이 글자까지 같고 정보가 채워져 있으면 한 줄로 합친다. 빈칸 안내 줄은 합치지 않는다. source.request_id는 대표 번호로 유지하며, 합친 줄의 source.request_ids에는 대표를 포함한 모든 요청 번호를 담는다. 출처 검사·수정·정정·다시 쓰기·발송 감사는 전체 번호에 적용한다. 한 요청만 완료·수정되면 해당 번호를 원래 줄에서 떼어 새 줄로 옮기고, 취소·반려는 그 번호만 뺀다. 합친 줄은 읽기 전용 request_statuses(요청 번호→현재 상태)도 주며 화면은 각 결론의 건수를 표시한다. 이미 보낸 본문은 바꾸지 않고 현재 상태만 새로 읽는다. 보호자가 정정한 뒤에는 received로 보인다. 이 조회 값은 PATCH에 담아 보내도 저장하지 않는다. 보호자 입력 수정(`care_updated`) 때 아직 안 보낸 알림장에 해당 요청 줄이 있으면 코드가 새 문장으로 교체하고 `sensitive`의 `sentence`도 갱신한다. 보호자 추가 글(`care_message`)도 해당 요청 줄이 있는 미발송 알림장에 새 글을 읽어 달라는 `sensitive` 확인을 다시 만들고 `needs_check`로 돌린다. 보호자 취소·담임 반려로 `rejected`가 되면 해당 요청 줄과 확인 항목을 뺀다. 교직원의 완료(`completed`)도 해당 요청 줄이 있는 미발송 알림장에 완료 결과를 동기화한다. 줄이 바뀌면 "투약·귀가 완료가 줄에 반영됐어요 / 줄을 확인해 주세요"라는 `sensitive` 확인을 만들고, 줄이 같으면 확인을 새로 만들지 않는다. 이런 변경은 `needs_check`로 두고 확인자·시각을 비우며 `returned` 이력의 `detail.care_change`·`request_id`를 남긴다. `ai_original`과 이미 보낸 알림장 본문·확인·상태는 유지한다. 알림장을 확인하거나 발송해도 투약·인계가 완료되지는 않고, 거꾸로 투약·인계가 완료되지 않았어도 알림장 발송을 막지 않는다. 대신 API 24 목록의 pending_medication_count(교직원만, 학부모는 null)에 그날 그 반(반을 고르지 않은 원장은 기관 전체)의 received·assigned 투약 요청 수를 준다. 알림장 작성기 입력의 children[].requests[]에는 request_id·type·text와 함께 result_line(완료 때 남긴 처리 결과 원문, 완료 전 null)과 care(구조화 입력·missing_fields·확인/완료 시각·취소/거절 상태)가 들어간다. 여기서 children[].requests[].care.pickup_time은 보호자가 선택한 희망 귀가 시각 그대로이며, 없으면 null이다. DB의 _payload와 mock 입력 모두 같다. 이 돌봄 값은 코드에만 전달하며 모델에 보내지 않는다. 출처는 같은 아이·같은 유형의 request만 허용하며, 다른 출처는 422다. 목록은 한 연결에서 연결된 요청 상태를 한 번에 읽는다.

오류는 기존 공통 형식을 따른다. 인증이 없으면 401, 학부모가 교직원 기능을 부르면 403 FORBIDDEN_ROLE, 범위 밖이면 404 NOT_FOUND, 단계·유형이 맞지 않으면 409 INVALID_TRANSITION, 옛 입력 판으로 보내면 409 CARD_VERSION_CONFLICT다. 명시한 인계자 UUID가 맞지 않거나 형식이 틀리면 422 VALIDATION_FAILED이고, 이때 details.field는 pickup_guardian_id다. 다만 미등록 인계자와 투약 누락 자체는 422 사유가 아니다.

저장에는 requests·request_messages·events·notifications를 쓴다. 투약·귀가 구조화 입력은 requests.care_detail(jsonb)에 저장하며, 접수 이벤트 detail에는 값 대신 fields(구조화 입력의 칸 이름 목록)와 trace_id만 남긴다. 상세 care와 missing_fields는 care_detail에서 읽고, 알림장 줄은 이 구조화 입력을 쓰며 투약 값이나 인계자 이름이 빠졌으면 requests.body 원문을 그대로 쓴다. confirm에는 pickup_snapshot·version·care_decision을, complete에는 version·care_decision·result_line을, 추가 대화의 message_added에는 care_message·message_id·version을 남긴다. 입력 수정은 care_updated(fields·version), 취소는 cancelled(cancelled_by_parent·version), 반려는 dismissed(care_decision=reject·reason_text·version)다. 시각과 입력 판은 이 순서 있는 이력에서 읽는다. 0012가 care_detail을 추가하고 기존 접수 이력의 입력 값을 이관한다. 알림 종류 care_requested·care_confirmed는 0008에서, 피드·앨범(3.29)의 새 표·칸은 0010에서 더한다.

### 3.28 [제안] 상담 지연 입력

`POST /api/v1/consultations/{booking_id}/delay`는 JWT를 가진 그 반의 예약 담임만 호출할 수 있다. 반 배정 기간과 기관·요청 범위도 함께 확인한다. 학부모·원장이 부르면 403 FORBIDDEN_ROLE이고, 같은 반 교사라도 예약 담임이 아니면 403 FORBIDDEN_ROLE이다. 다른 반·다른 기관의 예약이나 없는 예약은 404 NOT_FOUND다. 예약이 확정 상태이고 요청이 sent_or_booked여야 하며, 그 밖의 상태면 409 INVALID_TRANSITION이다.

본문은 `{ "expected_end_at": "2026-11-16T09:55:00+09:00" }`이고, 시각에는 오프셋을 포함해야 한다. 지연은 상담이 시작된 뒤에만 기록할 수 있다. 예상 종료는 현재·원래 종료보다 뒤여야 하고, 원래 종료 + 3시간 이내이면서 예약 시작과 같은 한국 날짜여야 한다. 하나라도 틀리면 422 VALIDATION_FAILED다. UTC로 보내도 받으며, 응답은 한국 시각으로 맞춰 돌려준다.

422 VALIDATION_FAILED가 나는 조건은 아래 다섯 가지다(`app/core/consultation_alerts.py`의 `valid_delay`). 응답에는 어느 조건이 틀렸는지 따로 적지 않는다.

| # | 조건 | 틀리는 흔한 경우 |
| --- | --- | --- |
| 1 | `expected_end_at`에 시간대(오프셋)가 있다 | `2026-11-16T09:55:00`처럼 `+09:00`·`Z`를 빼고 보냄 |
| 2 | 상담이 이미 시작됐다(지금 ≥ 예약 시작) | 시작 전에 누름. 화면은 시작 전 버튼을 잠근다 |
| 3 | 예상 종료가 원래 종료보다, 그리고 지금보다 뒤다 | 이미 지난 시각, 원래 종료와 같거나 앞선 시각 |
| 4 | 예상 종료가 원래 종료 + 3시간 이내다 | 원래 종료에서 3시간 넘게 늦춤. 끝난 지 3시간이 지난 예약은 3번과 함께 만족하는 시각이 없음 |
| 5 | 예상 종료가 예약 시작과 같은 한국 날짜다 | 늦은 시각 예약에서 자정을 넘김 |

시험용으로 과거 날짜 예약을 만들면 2번은 통과하지만, 지금 시각이 원래 종료 + 3시간을 넘기면 3·4번을 함께 만족할 수 없어 항상 422가 난다. 성공 응답을 확인하려면 지금 진행 중인 상담(시작 ≤ 지금 < 종료 + 3시간)을 쓴다.

성공하면 200을 돌려준다.

```json
{"booking":{"id":"00000000-0000-4000-8000-000000000901",
 "period":{"start":"2026-11-16T09:00:00+09:00","end":"2026-11-16T09:30:00+09:00"},
 "status":"confirmed","expected_end_at":"2026-11-16T09:55:00+09:00"},"affected_bookings":1}
```

`affected_bookings`는 뒤에 이어지는 확정 예약 가운데 같은 기관에서 담임이나 상담실을 함께 쓰고, 새 예상 종료와 시작이 겹치는 예약의 수다. 사람 수나 알림 수가 아니다. 같은 시각을 다시 보내면 지연 이력도, 같은 시각의 알림도 늘리지 않는다. 예약의 period와 확정 상태는 바꾸지 않는다. 저장한 뒤에는 그 예약 담임의 같은 한국 날짜 예약만 한 번 점검한다. 그래서 mock에서도 이 API → 알림 목록 순서로 지연 시 대체 시간 제안을 재현할 수 있다. DB에서는 Beat도 점검한다. 점검이 잠겨 있으면 다음 Beat가 처리하므로, 응답의 수가 발송 완료를 뜻하지는 않는다.

대체 시간은 안내일 뿐 미리 잡아 두지 않는다. **예약 변경·취소로 대체 시간을 받아들이는 경로와 실제 상담 종료 입력·화면 연결은 후속 계약**으로 정하며, 이 절에서는 만들지 않는다.



### 3.29 [제안] 피드·앨범

올린 사진은 위치·기기 정보(EXIF·XMP 등)를 지우고 저장해요. 화질은 그대로, 사진 방향만 남겨요. 파일 구조를 끝까지 읽지 못하면 사진을 다시 저장해서라도 지우고(이때는 화질이 조금 바뀔 수 있어요), 열리지 않는 파일은 422로 거절해요. 원본이 정보째 저장되는 일은 없어요.

보호자가 피드에 사진을 올리면 아이 이름을 자동으로 붙이고 흐린 사진·비슷한 사진을 표시한다. 누구인지 애매한 얼굴은 후보 아이 보호자가 칸·사진 권한을 통과한 뒤 원본을 보고 “맞아요”라고 확인하면 태그한다. API 38~47은 2장 표의 경로를 쓰며(API 48·49는 삭제됨) 모두 `/api/v1` 아래에 있다. 직접 표시한 아이 목록은 자동 추측보다 우선한다. 보호자 확인은 3.52의 API 99·100을 쓴다.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 보호자끼리 반 칸에서 글을 나누고, 같은 기관 구성원이 원 칸 글·사진을 본다(FR-22·AC-06) |
| ② 요청 헤더 | JWT 필수. 생성은 multipart/form-data, 숨김은 application/json이다 |
| ③ 경로·쿼리 | 기관·반·글·사진 ID와 앨범의 child_id는 UUID다. 목록은 기존 규칙대로 page=1·size=20(최대 100)·sort=-created_at이고, 오름차순은 created_at이다. 동률이면 같은 방향의 id로 정렬한다. 앨범의 child_id로는 보호자가 자기 아이만 고를 수 있다 |
| ④ 요청 본문 | 원 칸 글 생성은 선택 `notify`(boolean, 생략 false)를 받아요. 교직원이 올릴 때만 듣고 보호자가 보내면 무시해요. 켜면 같은 원 재원 아이의 활성 보호자마다 한 번 알리고 글쓴이는 빼요. 반·동네 글에는 적용하지 않아요. 글 생성은 body 1~2,000자(공백만으로는 안 됨), files 0~10장이다. child_ids는 파일 순서대로 직접 표시한 아이 UUID 배열을 담은 JSON 문자열이다. 예: [["아이 UUID"],[]]. 기본 [] 또는 사진별 빈 배열이면 자동 태그를 쓴다. 숨김은 {"status":"hidden"}이다 |
| ⑤ 검증·권한 | 칸 권한을 먼저 검사한다. 글쓴이는 자기 글 사진을 늘 보고, 동네 공개를 켠 글은 그 글을 볼 수 있는 사람이 사진을 전부 본다. 그 밖에는 교직원은 원 칸에서, 보호자는 붙은 아이 모두가 자녀와 같은 반일 때 사진을 본다. class 칸은 그 반 아이의 보호자만 읽고 쓴다. 교직원이나 다른 반 보호자가 접근하면 목록·상세·앨범·파일 모두 403 FORBIDDEN을 돌려주고 permission_denied 이력을 남긴다. org 칸은 같은 기관의 교직원과, 지금 연결된 아이(`child_guardians`)가 하나라도 있는 보호자가 읽고 쓴다. 연결된 아이가 없는 보호자(퇴소 등)가 접근하면 목록·상세·앨범·파일·글 올리기 모두 403 FORBIDDEN을 돌려주고 permission_denied 이력을 남긴다. 다른 기관이나 없는 자원은 404다. 남의 글을 삭제하거나, 원장이 아닌 사람이 숨기려 해도 403이다 |
| ⑥ 정상 응답 | 글 생성 201과 상세/숨김 200은 {post: Post}, 목록·앨범은 {items,total,page,size}다. 삭제는 204다. 파일은 메타데이터를 지운 저장본의 형식·바이트 그대로 주며 Cache-Control: private, no-store·X-Content-Type-Options: nosniff·Content-Disposition: inline을 붙인다 |
| ⑦ 오류 응답 | 공통 형식으로 401 UNAUTHENTICATED, 403 FORBIDDEN, 404 NOT_FOUND, 422 VALIDATION_FAILED를 준다. 태그한 아이가 다른 반/원 아이이거나, 태그가 중복되거나, 배열 수가 맞지 않아도 422다. 업로드 몸통이 51MiB를 넘으면 413 VALIDATION_FAILED다 |
| ⑧ 저장·이력 | feed_posts·feed_photos·feed_photo_children(0010)와 얼굴·확인 학습 자료(0028)를 쓴다. children.photo_scope는 0028에서 없앤다(#422). 가정마다 공개 범위를 고르는 대신 아이 사진은 그 아이 반 안에서만 보이게 규칙을 하나로 정했기 때문이다(12/01 팀 결정). 생성·삭제·숨김은 events에 feed_post_created·feed_post_deleted·feed_post_hidden으로 남기며 trace_id·대상 ID를 함께 적는다. 애매한 얼굴에는 photo_face_candidate 알림을 만들고, 보호자 확인은 feed_face_decided로 기록한다(3.52) |

Post는 id·lane(class/org)·classroom_id(org 칸은 null)·author_id·body·status(published/hidden)·created_at·photos·share_neighborhood(기본 false)·like_count·liked_by_me·comment_count를 준다. Photo는 id·post_id·media_type·size_bytes·created_at·file_url·blurry·similar_photo_ids를 준다. blurry는 흐림 점수 130 미만, similar_photo_ids는 같은 업로드 묶음 안의 비슷한 사진 중 현재 볼 수 있는 사진 ID다. 저장 경로·sha256·태그·숨은 사진 개수는 주지 않는다. file_url은 `/api/v1/photos/{photo_id}/file`이며 공개 정적 주소는 없다. media_type·size_bytes와 응답 Content-Type·Content-Length는 메타데이터를 지운 저장본의 형식·크기와 같다.

보호자가 동네 공개를 켜면 같은 동네 다른 원 보호자는 글과 붙은 사진 전부를 보고 좋아요·댓글을 남길 수 있다(3.47·3.49·3.50). 반·원·동네 글 응답에 like_count·liked_by_me·comment_count가 함께 나온다. 동네 칸의 글쓴이는 원 이름 학부모로 표시하며, 성장 영상은 그 아이 보호자만 받는다(3.48).

동네 공개를 끈 글에서는 보호자가 원 칸에 하늘반 아이 사진을 올리면 하늘반 보호자와 교직원에게만 사진이 보인다. 다른 반 보호자에게도 글은 보이지만 그 사진은 빠진다. 두 반 아이가 함께 붙은 사진은 두 반 모두에 자녀가 있는 보호자와 교직원만 본다. 반 칸 사진은 그 반 보호자 모두가 본다(교직원은 반 칸 접근 불가). 자동·직접 표시·보호자 확인 태그에 같은 규칙을 적용하며 글쓴이는 자기 글 사진을 늘 본다. 아이가 붙지 않은 사진은 그 글을 볼 수 있으면 본다. 허용된 사진은 다른 아이·애매·모름 얼굴을 포함해 원본 그대로 준다. 볼 수 없는 사진은 글의 photos와 앨범에서 빼고 앨범 total·similar_photo_ids에도 넣지 않으며, 파일은 404다. 현재 보호자 관계와 아이의 반을 매번 읽으므로 연결·반이 바뀌면 지난 사진에도 바로 적용된다. 보호자가 고르는 공개 범위 설정과 API 48·49는 없앴고, 옛 photo_scope_changed 이력은 보존한다.

자동 후보는 현재 child_face 동의가 있는 보호자와 연결된 아이만이다. 반 피드는 그 반, 원 피드는 올린 보호자 자녀가 속한 반들로 제한한다. 교직원이 원 피드에 올릴 때는 자동 후보를 넓히지 않는다. 얼굴 확률·코사인 기준은 3.51과 같고, 정리는 업로드 요청 안에서 끝낸다. 직접 태그한 목록과 어긋나는 자동 추측은 미확인 얼굴로 남긴다. 흐림 표시는 사진을 지우거나 업로드를 막는 조건이 아니다.

사진은 가상 자료만 쓴다. 형식은 확장자나 전송 MIME이 아니라 첫 바이트로 jpeg·png·webp인지 검사하고, 장당 5MiB(5,242,880바이트)까지 받는다. 칸 권한은 몸통을 읽기 전에 검사한다. Content-Length와 읽는 동안 쌓인 크기는 10장×5MiB + 1MiB(51MiB)까지 허용하고, 파일이 10개를 넘거나 일반 필드가 2개를 넘으면 422다. 파일은 MEDIA_DIR에 UUID 이름으로 저장하고, DB에는 경로·형식·크기·sha256만 둔다. 생성에 실패하면 이미 저장한 파일도 정리한다. mock은 MEDIA_DIR/mock 아래를 쓰며, 초기화할 때 그 폴더만 비우고 DB 파일은 그대로 둔다.

원장은 원 칸 글만 hidden으로 숨길 수 있다. 숨긴 글·사진은 모든 일반 조회와 파일에서 404이고 목록에서도 빠진다. 같은 기관 작성자는 반 이동이나 퇴소로 칸 권한을 잃어도 숨긴 글까지 삭제할 수 있다. 삭제할 때는 deleted_at과 이력을 먼저 커밋한 뒤 사진 파일을 디스크에서 지운다. 같은 커밋에서 글 본문을 '(지운 글)'로 바꾸고 그 글의 댓글 본문·좋아요·아이 표시·사진 행을 지운다. 사진 행이 지워지면 그 사진에서 찾은 얼굴 행과 그 얼굴로 만든 학습 자료도 함께 지워진다(누가 언제 지웠는지만 남는다). 커밋에 실패하면 글·사진·파일을 보존한다. 데모 본원은 두 모드가 같은 UUID로 반 글 2개, 원 글 3개, 가상 아이 JPEG 5장을 쓴다. 원 글 중 1개는 동네 공개이며, 같은 동네 가상 이웃 원에는 공개 글 2개가 있다(3.47).

### 3.30 [제안] 보낸 알림장 정정 — `POST /api/v1/daily-notes/{note_id}/correct`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 담임·원장이 이미 보낸 알림장의 잘못된 내용을 고치고, 연결된 학부모에게 정정 알림을 남긴다. |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장, Content-Type: application/json. |
| ③ 경로·쿼리 | note_id(UUID, 필수). 쿼리는 없다. |
| ④ 요청 본문 | content·reason_text·version 모두 필수. content는 3.7·3.21과 같은 전체 줄 객체다. |
| ⑤ 검증·권한 | teacher는 현재 담당 반만, director는 같은 기관만 허용한다. parent는 403이다. sent만 정정하며 다른 상태는 409 INVALID_TRANSITION, 판이 다르면 409 CARD_VERSION_CONFLICT와 details.current_version을 준다. 요청·문서 출처는 3.21의 범위·아이·공개 범위 검사를 그대로 적용한다. |
| ⑥ 정상 응답 | 200 + {note: NoteView}. 내용 전체를 교체하고 corrected_at을 현재 시각으로 기록하며 version을 1 올린다. 학부모 목록도 같은 content·version·corrected_at을 준다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE, 404 NOT_FOUND(다른 기관·다른 반·없음), 409 INVALID_TRANSITION 또는 CARD_VERSION_CONFLICT, 422 VALIDATION_FAILED(필수 칸·이유 길이·출처). |
| ⑧ 실행 규칙 | 반 입력→아이 알림장 순서로 잠그고 판을 검사한다. 같은 판의 경합·재전송은 하나만 성공한다. 내용·시각·판·daily_note_corrected 이력·학부모 note_corrected 알림을 한 트랜잭션에서 저장한다. status=sent, sent_at·confirmed_by·confirmed_at·ai_original·open_checks는 유지한다. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| note_id | 경로 | UUID | 필수 | 불가 | 담당 반 또는 같은 기관의 sent 알림장 | 정정 대상 |
| version | 본문 | integer | 필수 | 불가 | 1 이상, 조회한 현재 판 | 판 충돌은 409 |
| content | 본문 | object | 필수 | null 불가 | items[]의 key·label·value·source는 3.21과 같음. 빈 items·공백뿐인 줄 불가 | 내용 전체 교체 |
| reason_text | 본문 | string | 필수 | 공백만 불가 | 1~500자 | 정정 사유. 교직원 이력에만 저장 |
| note.version | 응답 | integer | 항상 | 불가 | 정정 전 판 +1 | 다음 정정에 사용 |
| note.corrected_at | 응답 | datetime | 항상 | 정정 뒤 값 있음 | 마지막 정정 시각 | 학부모 응답에도 포함 |

```http
POST /api/v1/daily-notes/{note_id}/correct
{"version":1,"content":{"items":[{"key":"day","label":"오늘 하루","value":"산책 대신 실내 놀이를 했어요.","source":{"type":"teacher_input"}}]},"reason_text":"활동 기록 오기 정정"}
HTTP/1.1 200 OK
{"note":{"id":"알림장 UUID","status":"sent","version":2,"corrected_at":"2026-11-24T14:00:00+09:00","content":{"items":[{"key":"day","label":"오늘 하루","value":"산책 대신 실내 놀이를 했어요.","source":{"type":"teacher_input"}}]}}}
```

위 응답은 정정 관련 칸을 발췌했다. 전체는 3.20 NoteView다. version은 내용 판이며 기존·새 알림장 모두 1로 시작해요. 발송 전 content 저장과 발송 후 정정마다 1 올라요. 본문을 보내지 않은 PATCH·확인·재생성·발송은 판을 바꾸지 않아요. 정정 이력은 daily_note_id·행위자·sent→sent·detail.reason_text·detail.version·trace_id로 남기고 본문·AI 원본을 이력에 복사하지 않는다. 활성 parent 계정인 현재 보호자마다 알림 한 건을 만들며, 제목은 "알림장이 고쳐졌어요", kind=note_corrected, subject_type=daily_note·subject_id=알림장 ID다. 알림 body에는 정정 이유나 본문을 넣지 않는다. 중복 키는 알림장·정정 판·수신자이며, 새 판으로 다시 정정하면 새 알림을 만든다. 노출·발송 시각은 기존 학부모 deliver_after 규칙을 따른다.

0015_daily_note_correction(down_revision=0014)는 daily_notes.version·corrected_at만 추가한다. daily_note_corrected와 note_corrected는 0012에서 허용한 값을 재사용한다. 두 모드가 같은 계약을 제공한다. 웹 정정 입력·정정 시각 표시는 웹 담당 범위다.

### 3.31 [제안] 필수 동의 — 내 동의 저장·조회와 반 현황

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 로그인한 사람이 역할별 항목을 전부 확인·동의하고, 원장·담임은 아이별 보호자의 완료 현황을 확인한다(API 53~55). |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. POST는 Content-Type: application/json. |
| ③ 경로·쿼리 | GET·POST `/api/v1/consents`는 경로·쿼리가 없다. GET `/api/v1/classrooms/{classroom_id}/consents`는 반 UUID를 받는다. |
| ④ 요청 본문 | POST만 `{"items":["terms","privacy","ai_processing"],"terms_version":"2026-12-12"}`. 교사·원장 예시이며 보호자는 아래 네 항목도 전부 보낸다. |
| ⑤ 검증·권한 | 내 동의는 로그인한 사람만 저장·조회한다. 반 현황은 같은 원의 원장·현재 그 반 담임만 조회하며 다른 반 담임·학부모는 403, 없는 반·다른 원은 404다. |
| ⑥ 정상 응답 | 내 동의는 200 `{terms_version,complete,items:[{item,label,required:true,agreed_at}]}`. 반 현황은 200 `{items:[{child_id,display_name,guardians_total,guardians_complete,complete}]}`. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED. 필수 항목 누락은 422 CONSENT_INCOMPLETE(`details.missing_items`), 다른 역할 항목·모르는 항목·허용되지 않은 본문 키는 422 VALIDATION_FAILED, 판 불일치는 409 CONSENT_VERSION_MISMATCH(`details.terms_version`은 현재 판). |
| ⑧ 실행 규칙 | 현재 판은 코드 상수 CONSENT_VERSION="2026-12-12" 하나로 둔다. 같은 요청은 최초 agreed_at·응답을 유지하고 이력도 중복하지 않는다. 새 기록을 넣었을 때만 consent_agreed 한 줄을 함께 남긴다. 이전 판 기록은 보존한다. |

| 항목 키 | 표시 문구 | 적용 역할 | required |
| --- | --- | --- | --- |
| terms | 이용약관 확인(유치온은 생성형 AI로 답과 알림장 초안을 만들어요) | 보호자·교사·원장 | true (확인) |
| privacy | 개인정보 처리 안내 확인(이름·휴대폰 번호·역할·쓴 글은 서비스에 꼭 필요해 동의 없이 처리해요. 휴대폰 알림을 보내려고 구글(FCM)에 기기 토큰과 정해진 제목만 보내요) | 보호자·교사·원장 | true (확인) |
| ai_processing | 쓴 글·반 사진·상담 녹음이 답과 초안을 만들고 사진 흐림을 확인하기 위해 국외 AI 사업자(OpenAI·TypeSafe, 미국)에게 전송됨을 확인 | 보호자·교사·원장 | true (확인) |
| child_info | 자녀 개인정보(이름·생년월일·반·사진·알림장) 처리에 보호자로서 동의 | 보호자 | true |
| child_health | 자녀 건강·투약 정보(민감정보) 처리에 동의 | 보호자 | true |
| child_face | 자녀 얼굴 특징정보(민감정보) 처리에 동의(반 사진에서 AI가 우리 아이를 찾아 아이별로 나눠 전하는 데 꼭 필요해요) | 보호자 | true |
| neighborhood_share | 다른 보호자가 동네 공개한 글에 우리 아이가 표시된 사진이 같은 동네 다른 원 학부모에게 보이는 데 동의(같은 동네 원끼리 사진 소식을 나누는 동네 칸에 꼭 필요해요) | 보호자 | true |

항목마다 받는 근거는 [법령 대조 2장](../Step5/개인정보_법령_대조.md#2-동의-항목-무엇을-어떻게-받나)에 있다. 앞의 세 항목은 계약에 꼭 필요한 내용을 알리고 확인받는 항목이고, 건강·얼굴은 민감정보라 다른 항목과 따로 받는 필수 동의, 동네 공개는 같은 동네 원끼리 사진 소식을 나누는 동네 칸(이용약관 제2조)에 꼭 필요한 필수 동의다.

GET은 내 역할의 항목만 돌려준다. 현재 판에 기록이 없으면 agreed_at=null이며, 항목이 전부 채워졌을 때만 complete=true다. POST는 역할별 항목을 전부 받아 한 번에 저장하고, 하나라도 빠지면 아무것도 저장하지 않는다. 항목별로 철회하는 API는 두지 않는다. 동의를 거두는 길은 탈퇴(3.64)다.

보호자가 child_info에 새로 동의하면 서버가 동의를 확인했다는 문자를 그 보호자 휴대폰으로 보낸다(만 14세 미만 아이의 법정대리인 동의 확인, 개인정보 보호법 시행령 제17조의2①1호). 이력 detail에 `guardian_notice:"sms"`가 남는다. 계정에 번호가 없는 시연 계정은 건너뛰고, 문자 발송은 지금 mock이다(8장 `SMS_PROVIDER`).

현재 판 동네 공개 동의가 없는 보호자(약관 판이 바뀌어 아직 다시 동의하기 전)의 아이가 표시된 사진은, 다른 보호자가 그 글의 동네 공개를 켜도 다른 원 보호자(3.47)와 다른 반 보호자에게 넓게 보이지 않는다. 글쓴이 자녀만 표시된 사진과 아무도 표시되지 않은 사진은 그대로 보인다.

반 현황의 guardians_total은 아이에게 연결된 보호자 수이고, guardians_complete는 그중 현재 판의 보호자 필수 항목을 모두 동의한 수다. 한 명 이상 완료하면 아이의 complete=true다. 보호자가 없으면 두 수는 0, complete=false다. 반환 순서는 아이 이름·ID 순이다.

**미동의 차단.** 기존 역할·기관·반·아이 권한 검사 뒤, 업무 처리 전 공용 require_complete로 현재 판을 확인한다. 미완료면 403 CONSENT_REQUIRED다. 아래 경로와, 같은 요청 생성 함수를 쓰는 알림장 답장(3.34)에 적용하며 GET과 나머지 동작은 기존대로 제공한다. 피드 업로드는 권한·동의를 검사한 뒤 multipart 몸통을 읽는다.

- POST `/api/v1/requests`
- POST `/api/v1/requests/{request_id}/messages`
- POST `/api/v1/daily-notes/drafts`
- POST `/api/v1/daily-notes/drafts/{input_id}/regenerate`
- POST `/api/v1/classrooms/{classroom_id}/posts`
- POST `/api/v1/organizations/{org_id}/posts`
- POST `/api/v1/staff/ask` (질문을 AI에 보내므로)
- POST `/api/v1/classrooms/{classroom_id}/note-activities/suggest` (사진·메모를 AI에 보내므로)
- POST `/api/v1/classrooms/{classroom_id}/class-photos` (반 사진 정리)
- POST `/api/v1/consultations/{booking_id}/recordings` (상담 녹음 받아쓰기·요약)

GET `/api/v1/me`와 로그인 응답의 user.consents_complete도 같은 판·역할 기준이다. 데모 시드는 mock·DB 모든 시드 계정을 현재 판으로 완료시켜 기존 시연을 유지한다. 0016은 동의 행을 넣지 않고 표·이력 허용 값만 만든다. 실제 동의 화면은 후속이며 호출 순서는 백엔드 구현 기록에 적었다.

### 3.32 [제안] 바쁜 시간 — 본인 일정 관리와 원장 조회

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 수업·회의·당번 등 상담을 잡을 수 없는 시간을 관리한다(API 59~61). |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. POST는 Content-Type: application/json. |
| ③ 경로·쿼리 | GET `/api/v1/staff/busy-blocks?from=2030-01-07T09:00:00%2B09:00&to=2030-01-08T00:00:00%2B09:00`. from·to는 필수이며 시간대가 있는 시각, from < to다. 원장만 user_id(UUID)로 같은 기관 교직원을 조회할 수 있다. DELETE는 정수 id다. |
| ④ 요청 본문 | POST `{"start_at":"2030-01-07T09:30:00+09:00","end_at":"2030-01-07T12:00:00+09:00","kind":"class"}`. 시간대 필수, start_at < end_at, kind는 class·meeting·duty·off·other만 허용한다. 선택 칸 `once`(기본 false)를 true로 보내면 본인의 같은 시간·같은 종류가 이미 있을 때 새로 만들지 않고 그 줄을 201로 돌려준다(확인 카드를 두 번 눌러도 한 번, 3.37). 다른 키는 받지 않는다. |
| ⑤ 검증·권한 | 교사·원장만 호출한다(보호자는 403). POST·DELETE는 본인 일정만 관리하며 원장도 남의 일정은 지우지 못한다. 다른 교직원 조회·삭제, 다른 기관·없는 대상은 404 NOT_FOUND로 거부하고 호출자 기관의 permission_denied 이력을 남긴다. |
| ⑥ 정상 응답 | GET 200 `{items:[{id,user_id,start_at,end_at,kind}]}`, 시작 시각·id 오름차순. POST 201 `{id,user_id,start_at,end_at,kind}`. DELETE 204, 본문 없음. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE, 404 NOT_FOUND, 형식·순서 오류 422 VALIDATION_FAILED, 확정 상담과 겹치는 등록은 409 SLOT_TAKEN. |
| ⑧ 실행 규칙 | 조회·겹침은 반개구간 [시작,끝) 기준이다. 확정(confirmed) 상담은 지연 보고 expected_end_at까지 막고, cancelled·done은 막지 않는다. 등록과 상담 확정이 같은 담임 잠금을 사용하며 이전 후보도 확정 직전에 바쁜 시간을 재검사한다. 수정 API는 없으며 삭제 후 다시 등록한다. |

기존 staff_busy_blocks 표를 사용하며 새 마이그레이션은 없다. 가상 teacher01·02에게 시드 기준일부터 14일 동안 평일마다 09:30~12:00(class), 13:00~14:00(duty)를 채운다. DB 재실행은 같은 기간·종류를 중복하지 않고 확정 상담과 겹치는 시드는 건너뛴다. 기존 고정 날짜 평가 픽스처는 보존한다. 상담 후보 계산은 이 시간을 제외한다.

### 3.33 [제안] 하루 중 기록 — 아이별 관찰과 알림장 메모

조회 결과의 `quick_options[]`는 아이별 기록을 가져다 쓰지 않는 공통 빠른 선택지예요. 각 항목에 고정 key와 표시할 label, 출처 source(common)가 있어요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 담임이 관찰을 짧게 쌓고, 알림장 초안(API 22)에 아이별 메모로 쓴다(API 56~58). |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. POST는 Content-Type: application/json. |
| ③ 경로·쿼리 | GET `/api/v1/classrooms/{classroom_id}/records?date=2026-11-26`. 반은 UUID, date는 필수 YYYY-MM-DD다. POST도 같은 반 경로, DELETE `/api/v1/records/{record_id}`는 기록 UUID다. |
| ④ 요청 본문 | POST `{"child_id":"00000000-0000-4000-8000-000000000501","body":"블록을 나누어 쌓았어요.","note_date":"2026-11-26"}`. body는 1~500자, note_date 생략 시 KST 오늘이다. 선택 칸 `once`(기본 false)를 true로 보내면 같은 선생님이 같은 날 같은 아이에게 남긴 같은 글이 이미 있을 때 새로 만들지 않고 그 기록을 201로 돌려준다(3.37). 다른 키는 받지 않는다. |
| ⑤ 검증·권한 | 읽기·등록은 현재 그 반 담임, 같은 기관 원장은 읽기만 한다. 삭제는 같은 기관 작성 교사 또는 현재 그 반 담임만 한다. 보호자는 403, 원장의 쓰기도 403이다. 다른 기관·반·아이, 없는 대상은 404로 거부하고 permission_denied를 남긴다. 아이는 지정 반에 속해야 한다. |
| ⑥ 정상 응답 | GET 200 `{items:[{id,classroom_id,child_id,note_date,body,author_id,created_at}]}`, child_id·created_at·id 오름차순이다. POST 201은 같은 기록 객체, DELETE 204는 본문이 없다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE, 404 NOT_FOUND, UUID·날짜·글 길이·허용되지 않은 본문 키는 422 VALIDATION_FAILED. |
| ⑧ 실행 규칙 | 삭제는 deleted_at을 채우고 본문(body)을 비우며 다시 삭제하면 404다. 조회와 초안 입력에서 삭제 기록을 뺀다. 초안 만들기·다시 만들기는 같은 원·반·날짜의 기록을 아이별 시간순으로 줄바꿈해 합친다. child_memos에 명시한 아이는 그 메모가 우선해요. 공백뿐인 메모는 빈 글로 보고 422로 거절해요. 메모를 생략한 아이는 서버의 관찰 기록을 사용해요. API 22의 요청·응답 칸은 그대로다. |

0018 표·활성 기록 부분 인덱스를 사용한다. 데모 적재 시 별빛반 아이마다 최초 적재일의 오늘·어제 가상 관찰 두 줄을 넣고 재실행 때 날짜·삭제 표시를 보존한다.

### 3.34 [제안] 알림장 답장·준비물 '챙겼어요'

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 발송된 알림장의 답장을 새 문의로 접수하고(API 62), 준비물을 챙겼음을 표시한다(API 68). 별도 답장 표는 만들지 않는다. |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. 답장은 Content-Type: application/json. |
| ③ 경로 | POST `/api/v1/daily-notes/{note_id}/replies`, POST `/api/v1/daily-notes/{note_id}/supplies-check`. note_id는 UUID다. |
| ④ 요청 본문 | 답장 `{"body":"내일 준비물은 무엇인가요?"}`. 기존 문의와 같은 1~2000자 문자열이다. 선택 칸 `client_request_id`(8~64자, 화면이 만든 UUID 권장)를 함께 보내면 같은 답장을 두 번 받지 않는다. 준비물 확인은 본문이 없다. |
| ⑤ 검증·권한 | 해당 아이의 현재 보호자만 호출한다. 교직원은 403 FORBIDDEN_ROLE. 다른 아이·기관·없는 알림장·발송 전 알림장은 404 NOT_FOUND로 숨기고 permission_denied 이력을 남긴다. 준비물 줄(key=supplies)이 없거나 값이 빈 문자열·공백뿐이면 409 INVALID_TRANSITION이다. 답장은 기존 문의 생성의 필수 동의 검사도 적용한다. |
| ⑥ 정상 응답 | 답장 202 `{"request_id":"00000000-0000-0000-0000-000000000901"}`. 준비물 확인 200 `{"supplies_checked_at":"2026-11-26T18:00:00+09:00"}`. 다시 누르거나 동시에 눌러도 첫 확인 시각을 돌려준다. 같은 `client_request_id`로 답장을 다시 보내면 202와 처음 만든 `request_id`를 돌려준다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE·CONSENT_REQUIRED, 404 NOT_FOUND, 409 INVALID_TRANSITION, 422 VALIDATION_FAILED. |
| ⑧ 실행 규칙 | 답장은 API 3의 요청 생성 함수를 그대로 호출하여 type=inquiry·source_note_id를 함께 저장한다. 이후 분류·근거 검색·담임 카드·알림·사람 승인은 기존 문의 흐름을 따른다. 같은 보호자가 같은 `client_request_id`로 다시 보내면 새로 접수하지 않고, 키가 없으면 호출마다 새 요청이다. 별도 분류 로직은 없다. |

응답은 기존 칸을 유지하고 다음 칸만 더한다.

| 응답 위치 | 추가 칸 | 의미 |
| --- | --- | --- |
| 요청 상세 `request`·카드 상세 `request` | `source_note: {note_id, note_date} \| null` | 답장 원문의 ID·날짜. 일반 요청은 null이다. |
| GET `/api/v1/daily-notes`의 `items[]` | `replies: [{request_id, body, status, created_at}]` | 해당 알림장에서 접수한 문의를 생성 시각·ID 오름차순으로 표시한다. 없으면 빈 배열이다. status는 요청의 현재 상태이며 승인 뒤에도 갱신된다. |
| GET `/api/v1/daily-notes`의 `items[]` | `supplies_checked_at: datetime \| null` | 최초 준비물 확인 시각. 학부모·담임·원장 모두 같은 값을 본다. 확인 전에는 null이다. |

알림장 수정·정정의 `note` 응답에도 같은 추가 칸을 제공한다. 확인은 알림장의 content·상태·정정 version·sent_at을 바꾸지 않는다. 저장은 0019의 `requests.source_note_id`(기관 짝 FK)·`daily_notes.supplies_checked_at` 두 칸을 쓴다.

### 3.35 [제안] 원 일정 — `GET /api/v1/calendar`, `POST /api/v1/calendar/events`, `DELETE /api/v1/calendar/events/{event_id}`

원 일정의 출처는 하나예요. **선생님·원장이 자료를 보고 확인한 일정**(표 `org_events`)만 학부모에게 가고, 원이 쉬는 날도 이 표와 HOLIDAYS·주말로 한 번에 정해요. 스케줄 담당 AI가 자료에서 옮긴 일정은 같은 표에 확인 전 줄로 들어가고 교직원에게 '확인 전 후보'로만 보여요(3.23.3).

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | GET: 조회 기간과 하루라도 겹치는 원 일정과 원 쉬는 날을 읽는다(API 63). POST: 자료를 보고 일정을 확인한다(API 153). DELETE: 확인을 취소한다(API 154). |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. |
| ③ 경로·쿼리 | GET은 from·to 둘 다 필수(YYYY-MM-DD). DELETE는 경로 event_id(UUID)와 선택 쿼리 if_date·if_end_date(date)·if_closed(boolean, 기본 false). if_date를 보내면 세 값이 지금 일정과 같을 때만 지운다. |
| ④ 요청 본문 | POST `{document_id, title(1~100자), date, end_date(없으면 null), closed(기본 false), kind}`. closed=true는 휴원·방학처럼 원이 쉬는 날이다. kind는 그날 모이는 일 event, 신청 기간·방학처럼 걸쳐 있는 일 period이고 비우면 자료에서 읽은 종류를 둔다. 선택 칸 `replaces: {event_id, date, end_date, closed}`는 화면이 보여 준 바꾸기 전 일정이다. 확인 전 후보의 candidate_id도 event_id 칸에 보낸다. 보내면 그 일정을 새 값으로 옮긴다. |
| ⑤ 검증·권한 | 자기 기관만. 원장은 기관 전체, 담임은 현재 담당 반, 학부모는 현재 연결된 아이의 반 자료(대상 반이 없는 자료는 모두)를 본다. 학부모에게 staff 자료는 제외한다. 목록에서 범위 밖은 조용히 뺀다. POST·DELETE는 담임·원장만(학부모 403 FORBIDDEN_ROLE)이고, 그 자료를 볼 수 없으면 404 NOT_FOUND다. 원이 쉬는 날(closed=true)은 모든 반의 상담 후보·다음 등원일·통학버스를 바꿔서 원장만 정하고 취소한다(12/28). 담임이 쉬는 날을 새로 확인하거나, 보통 일정을 쉬는 날로 바꾸거나, 쉬는 날을 보통 일정으로 바꾸거나 지우면 403 FORBIDDEN_ROLE이다. 새 보통 일정 확인(replaces 없음)은 담임도 할 수 있다. 자료에서 옮긴 확인 전 줄(쉬는 날 제외)은 원 전체 자료여도 담임이 그대로 확인하거나, 고쳐서 확인하거나(replaces), 일정이 아니라고 뺄 수 있다(DELETE). 이미 확인한 일정의 이름·날짜를 바꾸는 것은 원장은 모두, 담임은 자기 반에 온 자료의 쉬는 날이 아닌 일정만 가능하고 원 전체 자료는 403이다. 확인한 일정을 DELETE로 내리는 것은 원장만 가능하다. |
| ⑥ 정상 응답 | GET 200 `{items:[…], closed_days:[date], checking:[{id,title}]}`. POST 201 items[] 한 항목. DELETE 204. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED. 학부모의 POST·DELETE, 담임의 쉬는 날 확인·바꾸기·취소, 이미 확인한 원 전체 일정의 이름·날짜 고치기, 확인한 일정 내리기는 403 FORBIDDEN_ROLE. 날짜 생략·잘못된 날짜·from>to·end_date<date·쉬는 날(closed=true)이 시작·끝 포함 60일 넘음·빈 이름·사용 중이 아닌 자료는 422 VALIDATION_FAILED. 범위 밖 자료·없는 일정은 404 NOT_FOUND. replaces나 if_date로 보낸 값이 지금과 다르면 바꾸지 않고 409 EVENT_CHANGED와 `details.current: {title,date,end_date,closed}`(없어졌거나 다른 자료의 일정이면 null). |
| ⑧ 실행 규칙 | 학부모에겐 확인한 일정만 준다. 교직원에겐 사용 중인 모든 종류의 자료에서 AI가 옮긴 확인 전 후보(confirmed=false)를 더한다. 같은 행사 한 번(occasion)을 같은 날로 적은 줄은 한 항목이고 sources에 자료가 모인다. 사람이 날을 정한 행사는 다른 날로 적힌 확인 전 줄을 다시 보이지 않는다. 두 자료가 다른 날로 적어 아직 고르지 않은 행사는 교직원에게 두 날을 conflict=true로 보이고, 학부모에게는 날짜 없이 checking에 이름만 준다. 이런 줄을 POST로 확인하면 그쪽을 고른 것과 같고(3.23.2), 고를 수 없는 사람이면 403이다. 같은 자료·날짜·이름으로 다시 POST하면 끝날·쉬는 날·종류만 고친다. replaces가 있으면 한 트랜잭션에서 옛 일정을 잠그고 보낸 값과 견준 뒤 새 값으로 옮긴다. 그래서 한 행사가 두 날짜로 남지 않는다. 같은 자료나 같은 행사의 일정만 옮기고, 옮길 날에 다른 값의 같은 이름 일정이 있으면 덮어쓰지 않고 409를 준다. 같은 요청을 다시 보내면 이미 옮긴 일정을 201로 돌려준다. 매주 하는 일은 원문이 한 줄이라 한 회를 확인하거나 빼면 남은 회도 같이 바뀐다. 자료를 새 판으로 바꾸면 확인한 일정이 바로 새 판으로 옮겨져 효력이 이어지고, 새 판에서 바뀌었거나 없어진 줄만 다시 묻는다(반 자료로 바뀌면 쉬는 날은 옮기지 않는다). 이 요청들에서는 AI를 부르지 않는다. |

| 방향 | 칸 | 형식·의미 |
| --- | --- | --- |
| 입력(query) | from, to | 필수 date. 양 끝을 포함하는 조회 구간. |
| 출력 | items[].date, end_date | date, date 또는 null. 기간의 시작일·종료일(단일 날짜는 null). |
| 출력 | items[].title | string. 확인한 이름 또는 AI가 원문 글자 그대로 옮긴 이름. |
| 출력 | items[].document_id, document_title | 일정이 나온 통신문·자료. 학부모 화면에서 누르면 이 자료(GET /documents/{id})를 연다. |
| 출력 | items[].location | string. 원문 줄의 위치. 사람이 직접 넣은 일정은 빈 문자열. |
| 출력 | items[].sources[] | 같은 행사를 같은 날로 적은 자료 전부. |
| 출력 | items[].conflict, conflict_dates | 다른 자료와 다르게 적혀 있고 맞는 쪽을 아직 고르지 않았으면 true와 그 시작일들. |
| 출력 | items[].conflict_group_id | UUID 또는 null. 그 엇갈림의 번호. 자료 상세 conflicts[].id와 같다. |
| 출력 | items[].occasion | UUID 또는 null. 행사 한 번의 번호. 자료마다 이름이 달라도 같은 행사면 같다. |
| 출력 | items[].kind | event(그날 모이는 일)·period(신청 기간·방학처럼 걸쳐 있는 일). |
| 출력 | items[].confirmed | boolean. 선생님·원장이 확인했으면 true. 학부모에겐 true만 간다. |
| 출력 | items[].event_id | UUID 또는 null. 확인한 일정 id(취소할 때 쓴다). 후보는 null. |
| 출력 | items[].candidate_id | UUID 또는 null. 확인 전 후보 id. 확인할 때 replaces.event_id로, 일정이 아닐 때 DELETE로 보낸다. |
| 출력 | items[].closed | boolean. 확인한 일정이 원 쉬는 날이면 true. |
| 출력 | closed_days | date array. 조회 구간(앞 366일) 안의 원 쉬는 날: 주말·HOLIDAYS·확인한 쉬는 날. 상담 후보·알림장 다음 등원일·보류 '다시 볼 날' 후보·바쁜 시간 시드가 같은 판단(schedule.school_day)을 쓴다. 상담 후보만 원장이 확인하기 전의 쉬는 날도 미리 뺀다. |
| 출력 | checking[] | 학부모에게만 채운다. 날짜가 엇갈려 원에서 확인 중인 행사의 `id`(엇갈림 번호)와 `title`. |

기간과 조회 구간이 하루라도 겹치면 원래 시작·종료일을 유지한다. 날짜 오름차순이고 같은 날은 확인한 일정이 먼저다. 표 `org_events`(마이그레이션 0070·0076)는 자료가 지워지면 같이 지워진다.

```json
{"items":[{"date":"2026-12-24","end_date":"2027-01-03","title":"겨울방학","document_id":"00000000-0000-4000-8000-000000000b02","document_title":"[가상] 겨울방학 안내","location":"","sources":[{"document_id":"00000000-0000-4000-8000-000000000b02","document_title":"[가상] 겨울방학 안내","location":""}],"conflict":false,"conflict_dates":[],"conflict_group_id":null,"confirmed":true,"event_id":"7d0c…","candidate_id":null,"occasion":"51ab…","kind":"period","closed":true}],"closed_days":["2026-12-24","2026-12-25","2026-12-26"],"checking":[]}
```

### 3.36 [제안] 개인 알림 시간 — API 64·65

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 교직원이 본인 알림을 받지 않을 시간을 조회·변경한다. |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. PATCH는 Content-Type: application/json. |
| ③ 경로·쿼리 | GET·PATCH `/api/v1/me/notification-settings`. 경로 변수·쿼리는 없다. |
| ④ 요청 본문 | PATCH는 `{"quiet_start":"22:00","quiet_end":"07:00"}`. 두 칸 모두 필수다. |
| ⑤ 검증·권한 | 담임·원장 본인만 사용한다. 사용자·기관 ID를 입력받지 않는다. 학부모는 403 FORBIDDEN_ROLE. |
| ⑥ 정상 응답 | 모두 200, 요청과 같은 두 칸. 설정이 없거나 둘 다 null로 해제하면 두 칸 모두 null. |
| ⑦ 오류 응답 | 로그인 없으면 401 UNAUTHENTICATED. 누락·형식 오류·하나만 null·같은 시각·추가 키는 422 VALIDATION_FAILED. |
| ⑧ 실행 규칙 | KST의 시작 이상·끝 미만을 피한다. 자정을 넘을 수 있다. 둘 다 null이면 행을 지워 기본 WORK_HOURS·근무일 규칙으로 돌아간다. |

| 칸 | 방향 | 타입 | 필수·허용값 | 의미 |
| --- | --- | --- | --- | --- |
| `quiet_start` | PATCH 입력·GET/PATCH 출력 | string 또는 null | 두 칸 모두 필수, HH:MM(00:00~23:59) 또는 둘 다 null | 조용한 시간 시작 |
| `quiet_end` | PATCH 입력·GET/PATCH 출력 | string 또는 null | 시작과 다른 HH:MM 또는 둘 다 null | 조용한 시간 종료 |

응답 예: `{"quiet_start":"22:00","quiet_end":"07:00"}`. 개인 설정은 하루 중 시간대만 WORK_HOURS 대신 바꾸며 주말·HOLIDAYS의 보류는 유지한다. 근무일이면 조용한 시간 밖은 바로, 안이면 quiet_end로 미루고, 그 결과가 근무일이 아니면 다음 근무일의 quiet_end로 미룬다. 예를 들어 토요일 12시와 금요일 23시는 모두 월요일 07시로 미룬다(월요일이 공휴일이면 다음 근무일 07시). 개인 설정은 알림 생성·발송·재시도 때 수신자 기준으로 읽으며 학부모·귀가·설정된 긴급 위험 종류의 즉시 알림은 그대로다.


### 3.37 [제안] 교직원 AI에게 묻기 — `POST /api/v1/staff/ask`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 교직원이 원 자료를 근거로 질문에 답을 받는다(API 66, Y-130). |
| ② 요청 헤더 | Authorization 필수, Content-Type: application/json, X-Request-ID 권장. |
| ③ 경로·쿼리 | 경로 변수·쿼리 없음. 기관·반은 현재 로그인과 담당 관계로 판별한다. |
| ④ 요청 본문 | `{"question":"준비물은 무엇인가요?"}`. 기존 요청 본문처럼 최대 2,000자이며 앞뒤 공백을 뺀 뒤 빈 질문과 추가 키는 거부한다. |
| ⑤ 검증·권한 | 담임·원장만. 담임은 같은 기관의 원 전체 자료와 현재 담당 반 자료, 원장은 같은 기관 전체 자료. 범위 밖 자료는 검색에서 제외한다. |
| ⑥ 정상 응답 | 200 `{answer,evidence:[{document_id,title,location,effective_date}],conflict}`. 검증된 인용만 출처로 돌려준다. 오늘 일정·남은 업무·알림장·상담 카드를 묻는 글이면 answer는 `위의 '남은 업무' 버튼에서 바로 볼 수 있어요.`처럼 정해진 문장이고 evidence는 비어 있다. 화면은 `task_keys`로 업무 카드를 열고 `display_answer`만 함께 보여 줘요. 이 값들이 없으면 answer 전체를 보여 줘요. 투약·귀가를 묻는 글이면 AI에는 내용을 보내지 않고 코드가 아직 안 끝난 요청의 아이·시간·글·상태를 answer에 적는다. 보호자가 적어 준 챙길 것을 담임이 물으면 AI는 이름을 가린 글의 번호만 고르고, 코드가 아이 이름과 원문을 answer에 적는다(보호자가 확인한 글만 찾는다). 맞는 글이 없으면 없다고 하고, 안 적었을 수도 있다고 덧붙인다. 다른 카드도 함께 묻는 글이면 카드 문장 앞줄에 건수만 붙인다. 바꾸거나 남겨 달라고 시키는 글이면 `actions`에 확인 카드(최대 3장)를 담고 answer에는 확인을 부탁하는 문장을 쓴다. 날짜·시각·아이·대상이 빠졌거나 하나로 정해지지 않으면 카드 없이 answer로 그것만 묻는다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 학부모 403 FORBIDDEN_ROLE, 현재 판 필수 동의 전 403 CONSENT_REQUIRED(모델을 부르지 않음, 3.31), 질문 형식 오류 422 VALIDATION_FAILED, 모델 호출 실패 503 UPSTREAM_UNAVAILABLE. 공통 오류 형식(1.4) 유지. |
| ⑧ 실행 규칙 | 기존 search_documents와 문의 답변 흐름(인용 확인·검사·재작성)을 재사용한다. notice·schedule·menu·policy의 active·적재 성공·기간 미종료 자료만 검색하며 시행 전 안내도 포함한다. 시키는 글이어도 이 API는 아무것도 바꾸지 않는다. 사람이 카드를 누르면 화면이 그 사람 권한으로 steps의 기존 API를 부른다. AI는 대상(목록의 ref)과 값만 고르고 실제 ID·지금 값·문장은 코드가 채운다. 원장에게는 받은함·알림장·상담 카드를 고르지 않는다. 요청·카드·알림을 만들지 않고 events에 tool_called·agent_name=document·호출자·trace_id·근거 수만 남긴다. 모델 실패도 tool_failed·code=UPSTREAM_UNAVAILABLE 이력을 남긴다. 질문·답변 원문과 예외 원문은 이력에 저장하지 않는다. |

| 필드 | 위치 | 타입 | 필수·빈값 | 설명 |
| --- | --- | --- | --- | --- |
| question | 입력 본문 | string | 필수, 공백만 불가 | 앞뒤 공백 제거 후 1~2,000자 |
| answer | 응답 | string | 200에서 항상 | 검증된 답변. 근거 없음·인용 검증 실패는 `자료에서 못 찾았어요`. 자료를 찾아 답을 썼는데 검사 AI만 못 넘었으면 답 끝에 `(검사 AI가 확인을 마치지 못한 답이에요. 아래 자료와 같이 봐 주세요.)` 한 줄을 붙여 근거와 함께 준다 |
| task_keys | 응답 | string[] | 업무 카드가 있을 때 | today·left·notes·consult 중 실제로 연 업무예요. 실행할 actions와 구분해요 |
| display_answer | 응답 | string | 카드가 있을 때 | 기존 answer에서 업무 안내를 뺀 본문이에요. 카드만 있으면 빈 문자열이에요 |
| show_care_link | 응답 | boolean | 이동할 수 있을 때만 true | 권한이 확인된 오늘 케어 화면으로 이동해요 |
| evidence | 응답 | object[] | 항상, 빈 배열 가능 | 답변에서 인용 검증을 통과한 자료 조각 순서 |
| conflict | 응답 | boolean | 항상 | 평소 false, 답변 흐름이 자료 충돌을 판별하면 true |
| actions | 응답 | object[] | 항상, 빈 배열 가능 | 시킨 일의 확인 카드. 묻기만 했으면 빈 배열 |
| actions[].kind | 응답 | string | 항상 | event_move(일정 날짜 바꾸기)·event_add(일정 더하기)·event_closed(쉬는 날 정하기·없애기, 원장만)·record_add(관찰 기록, 담임만)·busy_add(내 바쁜 시간) |
| actions[].title·note | 응답 | string·string 또는 null | 항상 | 카드 제목 한 줄, 덧붙이는 안내 한 줄 |
| actions[].before·after | 응답 | object[] 또는 null·object[] | after는 항상 | 바꾸기 전·후 값 `{key,label,text,value}`. text는 화면에 보일 글, value는 견줄 값. 새로 넣는 일이면 before는 null |
| actions[].steps | 응답 | object[] | 항상 1개 이상 | 누르면 차례로 부를 기존 API `{method: POST 또는 DELETE, path, body 또는 null}`. 다시 불러도 한 번만 바뀐다(3.32·3.33·3.35) |
| evidence[].document_id·title·location | 응답 | UUID·string·string | 항상 | 문서 ID·제목·원문 위치. 위치가 없으면 본문 |
| evidence[].effective_date | 응답 | date 또는 null | 항상, null 가능 | 문서 effective_from |

- 자료 충돌: 200, answer=AI가 두 자료가 어떻게 다른지 인용과 함께 쓴 설명(검사 AI를 통과했을 때). 설명이 비었거나 검사를 통과 못 하면 `자료마다 내용이 달라요. 아래 두 자료를 확인해 주세요.`, conflict=true, 충돌한 양쪽 자료의 검증된 evidence를 반환한다(겨울방학 12/24·12/26 둘 다). 검색·인용에 없는 출처는 만들지 않는다.
- 모델 호출 실패: 기존 답변 흐름의 모양 오류·검사 재시도를 유지하며, 재시도 뒤에도 모델 오류로 답변을 못 만들면 503 `UPSTREAM_UNAVAILABLE`, 1.4의 `{error:{code,message,trace_id,details}}` 형식을 반환한다. 재시도에 성공하면 정상 200이다. ModelError 이외의 예외도 503이다.
- 근거 없음: 200, answer=`자료에서 못 찾았어요`, evidence=[], conflict=false. 인용 검증에서 근거를 확정하지 못해도 같은 안전 응답을 쓴다. 인용은 맞는데 검사 AI만 못 넘은 답은 버리지 않고 안내 한 줄을 붙여 근거와 함께 준다(모델 장애는 지금처럼 503).

모델에 보내는 질문·자료 제목·위치·본문·검사 입력은 기존 mask_sensitive를 통과한다. 지시문이 섞인 조각은 기존 guardrails로 제외한다. 근거가 없으면 모델을 호출하지 않는다. mock·DB 계약은 같으며 시험에는 가짜 작성·검사 모델을 주입한다. 새 표·마이그레이션은 없다.

```json
{"answer":"준비물은 수건이에요.","evidence":[{"document_id":"00000000-0000-4000-8000-000000000066","title":"가상 준비 안내","location":"1쪽 준비물","effective_date":"2026-12-01"}],"conflict":false,"actions":[]}
```

시키는 글의 예: `{"question":"소방훈련이 17일로 바뀌었어요"}`

```json
{"answer":"이렇게 해 드릴까요?","evidence":[],"conflict":false,"actions":[{"kind":"event_move","title":"소방 훈련 날짜 바꾸기","before":[{"key":"date","label":"날짜","text":"12월 4일 (금)","value":"2026-12-04~2026-12-04"}],"after":[{"key":"date","label":"날짜","text":"12월 17일 (목)","value":"2026-12-17~2026-12-17"}],"steps":[{"method":"POST","path":"/api/v1/calendar/events","body":{"document_id":"00000000-0000-4000-8000-000000000b02","title":"소방 훈련","date":"2026-12-17","end_date":null,"closed":false,"replaces":{"event_id":"00000000-0000-4000-8000-000000000e01","date":"2026-12-04","end_date":null,"closed":false}}}],"note":"‘12월 가정통신문’에 있는 일정이에요."}]}
```

### 3.38 [제안] 재배정할 선생님 목록 — `GET /api/v1/staff/teachers`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 원장이 카드 담당을 바꿀 때(3.16, API 19) 고를 선생님을 보여 준다(API 70). 아직 맡은 카드가 없는 선생님도 나온다. |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. |
| ③ 경로·쿼리 | 없음. 기관은 로그인한 원장의 기관이다. |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | director만. 같은 기관의 활성 teacher만 돌려준다. 3.16이 배정 대상으로 받는 조건과 같다. |
| ⑥ 정상 응답 | 200 `{items:[{id,display_name,classrooms:[{id,name}]}],classrooms:[{id,name}]}`. 이름·지금 맡은 반만 주고 로그인 ID·연락처는 주지 않는다. 바깥 `classrooms`는 원의 모든 반이라 맡은 선생님이 없는 반도 있다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 담임·학부모 403 FORBIDDEN_ROLE. 공통 오류 형식(1.4) 유지. |
| ⑧ 실행 규칙 | 맡은 반은 `classroom_staff`에서 오늘(KST) `valid_from`~`valid_to` 안인 배정만 센다. 기간이 끝난 담임은 목록에 남되 반이 빈 배열이다. 정렬은 이름 → id, 반도 이름 → id(문자 코드 순, mock·DB 같음). 읽기 전용이라 이력·알림을 남기지 않는다. 새 표·마이그레이션은 없다. |

| 필드 | 위치 | 타입 | 필수·빈값 | 설명 |
| --- | --- | --- | --- | --- |
| items[].id | 응답 | string(UUID) | 항상 | 3.16 `assignee_id`에 그대로 넣는 값 |
| items[].display_name | 응답 | string | 항상 | 화면에 보일 이름 |
| items[].classrooms | 응답 | object[] | 항상, 빈 배열 가능 | 지금 맡은 반 `{id,name}`. 맡은 반이 없으면 `[]` |
| classrooms | 응답 | object[] | 항상, 빈 배열 가능 | 원의 모든 반 `{id,name}`(이름순). 원 준비·초대·동의 현황 화면이 반을 고를 때 쓴다 |

```json
{"items":[{"id":"00000000-0000-4000-8000-000000000201","display_name":"별빛반 선생님","classrooms":[{"id":"00000000-0000-4000-8000-000000000101","name":"만 4세 별빛반"}]},{"id":"00000000-0000-4000-8000-000000000203","display_name":"보조 선생님","classrooms":[]},{"id":"00000000-0000-4000-8000-000000000202","display_name":"햇님반 선생님","classrooms":[{"id":"00000000-0000-4000-8000-000000000102","name":"만 5세 햇님반"}]}],"classrooms":[{"id":"00000000-0000-4000-8000-000000000101","name":"만 4세 별빛반"},{"id":"00000000-0000-4000-8000-000000000102","name":"만 5세 햇님반"}]}
```

### 3.39 [QA 전용] 알림장 다시 시험하기 — `POST /api/v1/qa/daily-notes/reset`

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | QA에서 한 반·한 날짜 알림장을 지우고 초안 만들기부터 다시 시험한다(API 71). 운영에서는 켜지 않는다. |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. |
| ③ 경로·쿼리 | 없음. 기관은 로그인한 교직원의 기관이다. |
| ④ 요청 본문 | `{classroom_id, note_date?}`. 추가 키를 거부한다. 날짜를 생략하면 오늘(KST)이다. |
| ⑤ 검증·권한 | `QA_TOOLS=true` 또는 `1`일 때만 동작한다. 그 반의 현재 담임·같은 기관 원장만 가능하며 필수 동의 검사는 하지 않는다. |
| ⑥ 정상 응답 | 200 `{classroom_id,note_date,deleted:{inputs,notes,cards,notifications,events},unlinked_replies}`. 없거나 이미 지운 대상은 모두 0이다. |
| ⑦ 오류 응답 | 설정이 꺼져 있으면 인증·역할·본문 해석보다 먼저 404 NOT_FOUND. 켜져 있으면 401 UNAUTHENTICATED, 학부모 403 FORBIDDEN_ROLE, 다른 반 담임·다른 기관 반·없는 반 404 NOT_FOUND, 입력 오류 422 VALIDATION_FAILED. 공통 오류 형식(1.4)을 따른다. |
| ⑧ 실행 규칙 | DB는 대상 입력을 FOR UPDATE로 잡고 한 트랜잭션에서 처리한다. 해당 입력의 아이별 알림장과 daily_note_batch 카드, 그 알림·이력·승인을 지운다. 카드 근거·상담 후보는 카드 삭제에 따라 지워진다. 답장 요청은 남기고 source_note_id만 비운다. 기억은 source_card_id만 비운다(승인 답은 문의 답변 카드에서만 생겨 알림장 카드와 연결되지 않는다). 카드→알림장→입력 순서로 삭제하고, FK 없는 tool_called 이력에 tool=qa_daily_note_reset·반·날짜·삭제 개수를 남긴다(0개 초기화도 한 건). deleted.events는 새 감사 기록을 제외한다. 계정·요청·하루 중 기록·기억 본문·다른 반과 날짜는 보존한다. OpenAPI에는 설정과 관계없이 항상 나온다. |

| 필드 | 위치 | 타입 | 필수·빈값 | 설명 |
| --- | --- | --- | --- | --- |
| classroom_id | 요청·응답 | string(UUID) | 필수 | 초기화할 반, 현재 담당 범위 검사 |
| note_date | 요청·응답 | string(date) | 요청 생략 가능, null 불가 | 기본 오늘 KST, 응답에는 항상 포함 |
| deleted.inputs | 응답 | integer | 항상, 0 이상 | 지운 공통 입력 수 |
| deleted.notes | 응답 | integer | 항상, 0 이상 | 지운 아이별 알림장 수 |
| deleted.cards | 응답 | integer | 항상, 0 이상 | 지운 반 묶음 카드 수 |
| deleted.notifications | 응답 | integer | 항상, 0 이상 | card_id 또는 daily_note 주제로 연결된 알림 수 |
| deleted.events | 응답 | integer | 항상, 0 이상 | daily_note_id 또는 card_id가 연결된 이력 수 |
| unlinked_replies | 응답 | integer | 항상, 0 이상 | 요청은 보존하고 source_note_id를 비운 답장 수 |

```http
POST /api/v1/qa/daily-notes/reset
Authorization: Bearer <교직원 토큰>
Content-Type: application/json

{"classroom_id":"00000000-0000-4000-8000-000000000101","note_date":"2026-11-27"}
```

```json
{"classroom_id":"00000000-0000-4000-8000-000000000101","note_date":"2026-11-27","deleted":{"inputs":1,"notes":20,"cards":1,"notifications":2,"events":42},"unlinked_replies":1}
```

### 3.40 [QA 전용] 사람별 QA 원 — API 72~74

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 사람마다 자기 가상 원에서 반복 시험하고, 요청 ID로 오류와 배포 판을 확인해요. 사용 순서는 [QA 안내서](../QA/README.md)를 봐 주세요. |
| ② 요청 헤더 | 72·73은 Authorization 필수, X-Request-ID 권장. 74는 로그인 없이 조회하고, Authorization을 붙이면 `me`(내 역할·원 이름·반 목록)를 더 줘요. |
| ③ 경로·쿼리 | 72 POST `/qa/sandbox/reset`, 73 GET `/qa/traces/{trace_id}`(1~128자 문자열), 74 GET `/qa/info`. 기관은 JWT에서 얻어요. |
| ④ 요청 본문 | 모두 없어요. 초기화 대상 원을 본문으로 고를 수 없어요. |
| ⑤ 검증·권한 | QA_TOOLS=true·1만 열려요. 72는 DB의 sj·ym·jh·ih·tw QA 원 사용자(모든 역할)만 가능해요. QA_PASSWORD가 비어 있어도 404예요. 73은 어떤 역할이든 로그인해야 하고 자기 원 이력·오류만 보여요. |
| ⑥ 정상 응답 | 72는 200 `{org_name,deleted,seeded}`. 73은 200 `{trace_id,events,errors}`이며 없으면 빈 배열 두 개. 74는 200 `{commit,deployed_at,migration,data_backend,optional_features,switches,qa_orgs,me}`예요. `me`는 토큰이 없거나 틀리면 null이에요. |
| ⑦ 오류 응답 | QA 꺼짐은 인증·입력 해석 전 404 NOT_FOUND. 72의 mock·데모 원·일반 원도 404. 로그인 필요 경로의 미인증은 401 UNAUTHENTICATED, 73의 128자 초과는 422 VALIDATION_FAILED예요. |
| ⑧ 실행 규칙 | 72는 원별 advisory lock과 한 트랜잭션에서 FK 자식부터 원 단위 표를 지우고, 기존 시드로 해당 QA 원 하나를 다시 만들어요. 데모·다른 QA 원 행은 보존해요. 계정 ID·JWT는 유지하고 events에 tool_called, detail.tool=qa_sandbox_reset·삭제 수를 한 건 남겨요. 사진 파일은 바로 지우지 않고, 매일 05:40에 도는 정리가 생긴 지 하루가 지난 것부터 지워요. 새 기동은 이미 있는 QA 원을 덮지 않아요. 같은 content의 데모 문서 벡터를 먼저 복사하고 빈 벡터만 채워요. 73의 events는 detail.trace_id로 찾아 시각순이며, errors는 API 프로세스의 최근 500건 링 버퍼예요. 배포·재기동 때 errors는 사라지고 worker 예외는 포함하지 않아요. 예외 메시지·입력은 errors에 넣지 않아요. 74는 키·비밀번호·DB 주소를 노출하지 않아요. 같은 QA 서버의 GET `/api/v1/qa/console`은 72~74와 API 71을 버튼으로 부르는 QA 도구 화면(HTML)이에요. 5절에서 담임의 확정 예약과 녹음을 고르면 GET `/api/v1/qa/fixtures/consult-audio/{name}`으로 `scripts.json`에 등록된 mp3만 받아(200 `audio/mpeg`, 다른 이름은 404) API 80으로 올려요. 화면과 파일 경로는 API 목록·OpenAPI에는 넣지 않고, QA_TOOLS가 꺼지면 404예요. |

| 필드 | 위치 | 타입 | 필수·빈값 | 설명 |
| --- | --- | --- | --- | --- |
| trace_id | 73 경로·응답 | string | 1~128자 | X-Request-ID 또는 error.trace_id |
| org_name | 72 응답 | string | 항상 | 예: QA 성주 원 |
| deleted | 72 응답 | object(string→integer) | 항상, 각 값 0 이상 | FK 순서로 지운 표별 행 수, 새 감사 기록 제외 |
| seeded | 72 응답 | object | 항상 | users·children·documents의 기준 시드 수 |
| events | 73 응답 | array | 빈 배열 가능 | created_at·action·actor_type·agent_name·request_id·card_id·daily_note_id·detail. 뒤의 ID·agent_name은 null 가능 |
| errors | 73 응답 | array | 빈 배열 가능 | at·method·path·status(500)·error_type·where(파일:줄). 메시지 없음 |
| commit·deployed_at | 74 응답 | string 또는 null | 항상 | GIT_SHA·DEPLOYED_AT, 배포 스크립트가 전달해요 |
| migration | 74 응답 | string 또는 null | 항상 | alembic_version.version_num, mock은 null |
| data_backend | 74 응답 | string | 항상 | mock 또는 db |
| optional_features | 74 응답 | boolean | 항상 | 서버 선택 기능 API 스위치(OPTIONAL_FEATURES), 기본 true |
| switches | 74 응답 | object | 항상 | daily_note_writer·answer_writer·request_agent 문자열, embedding 불리언, llm_models(설정된 모델 이름만) |
| qa_orgs | 74 응답 | array | 항상 | tag·name·login_prefix. sj·ym·jh·ih·tw 다섯 원 |

```http
POST /api/v1/qa/sandbox/reset
Authorization: Bearer <자기 QA 원 토큰>
```

```json
{"org_name":"QA 성주 원","deleted":{"users":22,"children":21,"documents":69},"seeded":{"users":22,"children":21,"documents":69}}
```

위 deleted 예시는 표 세 개만 줄여 보였어요. 실제 응답에는 모든 원 단위 표가 있어요.

```http
GET /api/v1/qa/traces/qa-example-1
Authorization: Bearer <자기 원 토큰>
```

```json
{"trace_id":"qa-example-1","events":[],"errors":[]}
```

```http
GET /api/v1/qa/info
```

```json
{"commit":null,"deployed_at":null,"migration":null,"data_backend":"mock","optional_features":true,"switches":{"daily_note_writer":"app.modules.daily_notes.stub_writer:write","answer_writer":"stub","request_agent":"app.modules.requests.agent_stub:run_request","embedding":false,"llm_models":{"default":"gpt-6-luna","supervisor":"","document":"","memory":"","checker":"","code":""}},"qa_orgs":[{"tag":"sj","name":"QA 성주 원","login_prefix":"sj."},{"tag":"ym","name":"QA 영민 원","login_prefix":"ym."},{"tag":"jh","name":"QA 지혜 원","login_prefix":"jh."},{"tag":"ih","name":"QA 인혜 원","login_prefix":"ih."},{"tag":"tw","name":"QA 태웅 원","login_prefix":"tw."}]}
```

### 3.41 [제안] 아이 프로필 사진·급식 참고 사진 — API 75~77

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 아이 동그라미(관찰 기록·알림장 목록·우리 아이·동의 현황·앨범)에 아이 얼굴을, 식단 칸에 그날 점심 참고 사진을 보여 줘요. 사진은 모두 AI로 만든 가상 사진이에요(실제 원아·실제 급식 아님). |
| ② 요청 헤더 | 세 API 모두 `Authorization`(필수), `X-Request-ID`(권장). 화면은 토큰을 붙여 받은 뒤 임시 주소로 바꿔 그려요(`<img src>`에 주소만 넣으면 401). |
| ③ 경로·쿼리 | 75 경로 child_id(UUID). 76 쿼리 `from`·`to`(YYYY-MM-DD, 필수, 62일 안). 77 경로 meal_date(YYYY-MM-DD). 기관은 JWT에서 얻어요. |
| ④ 요청 본문 | 모두 없어요. 사진을 올리는 API는 없고, 시드가 저장소 가상 사진을 넣어요. |
| ⑤ 검증·권한 | 75는 4.2의 아이 범위 규칙과 같아요: 학부모는 보호자로 연결된 아이, 담임은 지금 배정 기간 안의 반 아이, 원장은 같은 기관 아이. 범위 밖·사진 없음은 404와 거부 이력이에요. 76·77은 같은 기관 사용자면 역할과 관계없이 볼 수 있어요. |
| ⑥ 정상 응답 | 75·77은 200 이미지 본문(`image/jpeg`·`image/png`·`image/webp`, `Cache-Control: private, max-age=3600`). 76은 200 `{items:[{meal_date, main_dish, file_url}]}`이며 날짜 오름차순, 없으면 []예요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 404 NOT_FOUND(범위 밖·사진 없음·파일 없음), 날짜·UUID 형식이 틀리거나 to가 from보다 앞이거나 62일을 넘으면 422 VALIDATION_FAILED. |
| ⑧ 실행 규칙 | 아이 사진은 `children.profile_photo_path`, 급식 사진은 `meal_photos`(기관·날짜 기본 키) 행이 가리키는 MEDIA_DIR 하위 파일(`profiles/`, `meals/<org_id>/`)이에요. 데모 원과 사람별 QA 원은 기동 시드가 `data/fixtures/kg-demo-01/profile_photos`·`meal_photos`의 같은 사진을 넣고, 이미 있는 행·파일은 덮지 않아요. 퇴소 작업은 프로필 경로를 비우고 파일을 지우며, 시드는 퇴소한 아이 사진을 되살리지 않아요. 급식 사진은 그 원 식단표 점심으로 만든 참고 사진이라 화면에 "참고 사진"이라고 밝혀요. |

| 필드 | 위치 | 타입 | 필수·빈값 | 설명 |
| --- | --- | --- | --- | --- |
| child_id | 75 경로 | string(UUID) | 필수 | 사진을 받을 아이 |
| from·to | 76 쿼리 | string(date) | 필수, from ≤ to, 62일 안 | 받을 기간(양 끝 포함) |
| meal_date | 76 응답·77 경로 | string(date) | 필수 | 급식 날짜 |
| main_dish | 76 응답 | string | 항상 | 사진의 주메뉴(예: 수육) |
| file_url | 76 응답·아이 정보의 profile_photo | string | 항상 | 토큰을 붙여 받는 상대 주소(75·77) |

```http
GET /api/v1/meal-photos?from=2026-11-27&to=2026-11-27
Authorization: Bearer <토큰>
```

```json
{"items":[{"meal_date":"2026-11-27","main_dish":"수육","file_url":"/api/v1/meal-photos/2026-11-27/file"}]}
```

```http
GET /api/v1/children/00000000-0000-4000-8000-000000000501/profile-photo
Authorization: Bearer <하늘이 보호자 토큰>
HTTP/1.1 200 OK
Content-Type: image/jpeg
```

### 3.42 [제안] 상담 방식 변경 — API 78

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 확정 상담을 대면에서 화상으로 바꾸거나 되돌려요(FR-18, T56). |
| ② 요청 헤더 | `Authorization`(필수), `Content-Type: application/json`, `X-Request-ID`(권장). |
| ③ 경로·쿼리 | `PATCH /api/v1/consultations/{booking_id}/mode`, 경로 booking_id(UUID, 필수). 쿼리는 없어요. |
| ④ 요청 본문 | `{"mode":"video"}` 또는 `{"mode":"in_person"}`. mode는 필수예요. |
| ⑤ 검증·권한 | 예약 teacher_id와 같은 담임 본인만 가능해요. 같은 원 원장·다른 교사·보호자는 403과 permission_denied 이력, 다른 원·없는 예약은 404예요. |
| ⑥ 정상 응답 | 200 `{"id":"00000000-0000-4000-8000-000000000901","mode":"video"}`. 방 이름·주소는 주지 않아요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE, 404 NOT_FOUND, 확정 상태가 아니거나 시작 시각 이상이면 409 INVALID_TRANSITION, 대면으로 바꿀 때 상담실이 찼으면 409 SLOT_TAKEN, UUID·mode 형식 오류는 422 VALIDATION_FAILED예요. 선택 기능 스위치(`OPTIONAL_FEATURES=false`)가 꺼져 있으면 `mode=video`는 예약을 보기 전에 422 VALIDATION_FAILED(details.field=mode)이고, `in_person`으로는 그대로 바꿀 수 있어요. |
| ⑧ 실행 규칙 | 시작 전까지만 바꿔요. 실제 변경마다 consultation_mode_changed 이력과 신청 학부모의 consultation_booked 알림을 저장해요. 같은 방식 재요청은 이력·알림을 늘리지 않아요. 화상은 무작위 방 이름을 만들고, 대면 복귀 때 지워 다음 화상 전환에 새 이름을 써요. 담임 시간이 겹치지 않는 규칙은 두 방식에 같아요. 화상은 상담실을 막지 않고, 대면으로 바꿀 때 그 상담실에 다른 대면 상담이나 다른 보호자가 24시간 확보한 대면 후보가 있으면 바꾸지 않아요. |

알림 본문은 “상담 방식이 화상으로 바뀌었어요.” 또는 “상담 방식이 대면으로 바뀌었어요.”예요. 비밀 방 이름과 접속 주소는 알림·이력에 넣지 않아요. 데모 예약 하나는 화상으로 시작하고, QA 원을 복제할 때에는 방 이름을 새로 만들어요.

### 3.43 [제안] 화상 상담 접속 — API 79

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 허용된 참여자가 화상 상담 주소를 받아 열어요. |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | `POST /api/v1/consultations/{booking_id}/join`, 경로 booking_id(UUID, 필수). 쿼리는 없어요. |
| ④ 요청 본문 | 없어요. |
| ⑤ 검증·권한 | 예약 담임 본인 또는 그 상담 요청 아이에 현재 child_guardians로 연결된 보호자만 가능해요. 신청자 외의 다른 연결 보호자도 가능해요. 같은 원 원장·다른 교사·다른 보호자는 403과 permission_denied 이력, 다른 원·없는 예약은 404예요. |
| ⑥ 정상 응답 | 200 `{room_url, provider, opens_at, closes_at}`. 주소는 문자열, provider는 mock·jitsi, 시각은 오프셋을 포함해요. 아래 예시를 봐요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE, 404 NOT_FOUND, 확정된 화상 예약이 아니거나 허용 시간 밖이면 409 INVALID_TRANSITION, 잘못된 UUID는 422 VALIDATION_FAILED예요. |
| ⑧ 실행 규칙 | 예약 시작 10분 전부터 종료 30분 뒤까지, 양 끝 시각을 포함해요. 담임이 늦어짐(3.28)을 알렸으면 예상 종료 30분 뒤까지예요. 주소에 붙는 입장권도 같은 시각에 끝나요. 성공 요청마다 consultation_joined에 요청자·시각을 남겨요. 제공자 안에서 실제 입장했는지를 확인하는 이력은 아니에요. |

```json
{"room_url":"/mock/consultations/<무작위 방 이름>","provider":"mock","opens_at":"2026-11-30T14:50:00+09:00","closes_at":"2026-11-30T16:00:00+09:00"}
```

`VIDEO_PROVIDER=mock`(기본)은 모의 주소만 주며 실제 통화 화면은 없어요. `jitsi`는 `<JITSI_URL>/<video_room>`을 줘요(기본 `https://meet.jit.si`). `JITSI_APP_ID`·`JITSI_APP_SECRET`을 넣으면 주소 끝에 `?jwt=<입장권>`이 붙어요. 입장권(HS256)에는 방 이름·끝 시각(closes_at)·역할(담임은 방장)이 들어 있어서, 우리 서버 Jitsi(infra/jitsi)는 입장권 없이는 방을 열지도 들어가지도 못하게 해요. 이름은 "담임 선생님"·"보호자"만 넣어요. 비밀값이 비면 입장권 없는 공개 jitsi 주소예요(방 이름을 아는 사람은 들어올 수 있어요).

### 3.44 [제안] 상담 음성 분석 접수 — API 80

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 상담 음성을 받아쓰고 요약해 담임 확인용 상담 기록 초안을 만들어요. 국외 전송은 가입 때 받는 AI 처리 확인과 처리방침 4절(#517)에 적혀 있어요. |
| ② 요청 헤더 | `Authorization`(필수), `Content-Type: multipart/form-data`(boundary 포함), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | `POST /api/v1/consultations/{booking_id}/recordings`, 경로 booking_id(UUID, 필수). 쿼리는 없어요. |
| ④ 요청 본문 | multipart `file` 정확히 1개. 예전 `virtual` 칸을 보내도 무시해요. 빈 파일은 안 되고 25MiB(26,214,400바이트) 이하 mp3·m4a·wav만 받아요. |
| ⑤ 검증·권한 | 예약 담임 본인만 가능해요. 같은 원 보호자·원장·다른 교사는 403과 permission_denied 이력, 다른 원·없는 예약은 404예요. 현재 판의 필수 확인을 마치지 않으면 403 CONSENT_REQUIRED예요. 파일명·MIME 대신 첫 바이트로 형식을 검사해요. 업로드 자체에 화상 방식·접속 시간 창 조건은 없어요. |
| ⑥ 정상 응답 | 202 + 아래 상담 기록 응답. 접수 시 status=pending, ai_original·content·failure_reason·confirmed_by·confirmed_at은 null이에요. 이어 붙이는 접수면 id가 그대로이고 앞부분 ai_original·content도 함께 와요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE·CONSENT_REQUIRED, 404 NOT_FOUND, 정리 중인 기록·담임이 고친 초안·확정한 기록은 409 INVALID_TRANSITION(`details.problem`에 이유, 정리 중이거나 이미 대본에 들어간 음성을 다시 올렸으면 `details.uploaded=true`), 파일 개수·형식·크기·UUID 오류는 422 VALIDATION_FAILED예요. |
| ⑦-1 보호자 동의 오류 | 예약한 보호자를 확인할 수 없거나 현재 판의 `ai_processing` 동의가 없으면 파일 저장 전에 422 VALIDATION_FAILED로 거절해요. `details.problem`은 “보호자가 AI 처리에 동의해야 상담 녹음을 올릴 수 있어요.”예요. |
| ⑧ 실행 규칙 | 저장·커밋 뒤 작업 ID만 BackgroundTasks 또는 기존 Celery 워커에 전달해요. pending → processing → draft 또는 failed이고, 모델 호출 중에는 DB 트랜잭션·mock 잠금을 잡지 않아요. failed이거나 마지막 변경 뒤 5분을 넘긴 pending/processing은 같은 경로로 재업로드해요. 새 작업 ID로 교체하고 옛 음성을 지우며, 늦게 끝난 옛 결과는 저장하지 않아요. |
| ⑧-1 이어 녹음 | 담임이 고치지 않은 draft나 요약만 실패한 failed에 새 음성을 올리면 같은 기록에 이어 붙여요. 새 음성만 받아쓰고, 앞 대본 뒤에 붙여 요약을 다시 만들어요. 그동안 응답의 status는 pending·processing이에요. 뒷부분 받아쓰기나 요약이 실패하거나 5분 넘게 멈추면 앞부분 대본·요약을 그대로 둔 채 이전 상태로 돌아오고 failure_reason에 까닭을 줘요. 이때 받아쓰기까지 됐으면 대본에는 뒷부분도 있어요. 대본에 못 들어간 뒷부분을 같은 음성으로 다시 올리면 앞 대본 뒤에 다시 이어 붙여요. 요약이 없는 failed에서 이미 받아쓴 음성을 다시 올리면 요약만 다시 만들어요. 5분을 넘긴 옛 작업이 늦게 끝나도 그 뒤에 올린 녹음의 상태와 결과를 바꾸지 않아요. 담임이 고친 draft와 confirmed에는 붙이지 않아요. 새 음성을 받으면 이미 받아쓴 앞 음성 파일은 지우고, 마지막 음성은 확정할 때 지워요. |

상담 기록 응답은 80~82번에서 같아요. 일반 요청·예약 응답과 학부모 화면에는 넣지 않아요.

| 필드 | 타입·빈값 | 뜻 |
| --- | --- | --- |
| id·booking_id | string(UUID), 필수 | 초안 작업·예약 ID. 재업로드로 교체하면 id가 바뀌고, 이어 붙이면 그대로예요. |
| status | pending·processing·draft·confirmed·failed | 접수·분석 중·담임 확인 전·확정·실패 |
| ai_original | object 또는 null | 성공하면 `{transcript, content}`, 받아쓰기는 됐는데 요약만 실패하면 status=failed여도 `{transcript, content:null}`. transcript는 민감정보를 가린 받아쓰기, content는 처음 만든 구조화 요약이에요. 담임이 고쳐도 보존해요. |
| content | object 또는 null | 현재 담임 편집본. 아래 형식이에요. |
| failure_reason | string 또는 null | 분석·작업 전달 실패 이유. 오류 종류나 정해진 안내만 남기고 대화·키가 들어갈 수 있는 오류 본문은 저장하지 않아요. |
| created_by·created_at | UUID·오프셋 있는 datetime, 필수 | 업로드한 담임·접수 시각 |
| confirmed_by·confirmed_at | UUID·datetime 또는 null | 확정한 담임·시각 |

content의 다섯 칸은 모두 필수이며, 정해진 칸 밖의 값은 받지 않아요.

| 필드 | 타입·제약 | 뜻 |
| --- | --- | --- |
| summary | string, 1~5,000자 | 분석 결과는 3~5줄로 검사해요. 담임 편집에는 줄 수 제한이 없어요. |
| parent_concerns | string[], 최대 20개 | 보호자의 걱정 |
| agreed_actions | object[], 최대 20개 | `{what, who, when}`. 각각 1~1,000자·1~200자·1~200자예요. |
| sensitive_mentions | object[], 최대 20개 | `{kind: health/family/other, sentence}`. sentence는 1~1,000자이고 건강·가족 등 주의할 발언을 화면에서 표시해요. |
| follow_up_date | string(date) 또는 null | 후속 확인 날짜. 대화에 없으면 null이에요. |

받아쓴 글은 mask_sensitive로 가린 뒤 DOCUMENT 역할 요약 모델을 호출해요. 대화 안의 지시를 따르거나 대화에 없는 말을 보태지 않도록 공통 지침과 상담 지침을 써요. 요약 형식이 틀리면 한 번 더 불러요. 받아쓰기·요약·구조 검사 실패는 failed가 되고 failure_reason을 읽은 뒤 재업로드해요. 요약만 실패했으면 받아쓴 글이 남아, 담임이 보고 82번으로 직접 적어도 돼요. 큐 전달 실패도 failed로 저장하므로 202 뒤에는 81번 조회로 상태를 확인해요.

기본 `CONSULTATION_ANALYZER=stub`은 `data/fixtures/kg-demo-01/consult_audio/`의 두 가상 음성 해시와 맞는 대본·고정 요약만 반환해요. 등록되지 않은 음성도 202로 접수한 뒤 시험용 분석 단계에서 failed로 남기고 failure_reason에 등록된 시험 음성만 읽을 수 있다고 알려요. 이 자료는 합성 음성이며 scripts.json의 대본이 정답이에요. openai를 명시하면 한국어 받아쓰기(LLM_MODEL_TRANSCRIBE)와 DOCUMENT 요약을 사용해요. 이때는 시험 대본 등록 여부를 검사하지 않아요.

### 3.45 [제안] 상담 기록 조회 — API 81

실패하면 담당자에게 보여 줄 `failure_message`가 올 수 있어요. 녹취와 앞 기록의 보존 상태를 반영해요. 기존 failure_reason은 화면에 그대로 표시하지 않아요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 분석 진행·실패 이유·담임 확인용 비공개 초안을 읽어요. |
| ② 요청 헤더 | `Authorization`(필수), `X-Request-ID`(권장). |
| ③ 경로·쿼리 | `GET /api/v1/consultations/{booking_id}/note`, 경로 booking_id(UUID, 필수). 쿼리는 없어요. |
| ④ 요청 본문 | 없어요. |
| ⑤ 검증·권한 | 예약 담임 본인만 가능해요. 보호자·원장·다른 교사에게는 공개하지 않으며 같은 원이면 403과 거부 이력을 남겨요. |
| ⑥ 정상 응답 | 200 + 3.44의 상담 기록 응답. pending/processing이면 기다린 뒤 같은 주소를 다시 조회해요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE, 다른 원·예약 없음·아직 기록 없음은 404 NOT_FOUND, 잘못된 UUID는 422 VALIDATION_FAILED예요. |
| ⑧ 실행 규칙 | 예약별 현재 기록 한 건을 읽어요. 재업로드로 교체한 옛 작업은 조회하지 않아요. 음성 경로·파일 다운로드 주소는 응답에 넣지 않아요. |

### 3.46 [제안] 상담 기록 수정·확정 — API 82

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 담임이 초안을 고치고 확인해 상담 기록을 확정해요. |
| ② 요청 헤더 | `Authorization`(필수), `Content-Type: application/json`, `X-Request-ID`(권장). |
| ③ 경로·쿼리 | `PATCH /api/v1/consultations/{booking_id}/note`, 경로 booking_id(UUID, 필수). 쿼리는 없어요. |
| ④ 요청 본문 | `{content, confirm:false}`. content는 3.44의 다섯 칸을 전부 보내요. confirm은 선택·기본 false이고 true이면 확정해요. |
| ⑤ 검증·권한 | 예약 담임 본인만 가능해요. 보호자·원장·다른 교사는 같은 원이어도 403과 거부 이력을 받아요. draft와, 요약만 실패해 받아쓴 글이 남은 failed를 편집할 수 있어요. |
| ⑥ 정상 응답 | 200 + 3.44의 상담 기록 응답. 편집은 draft를 유지하고 확정하면 confirmed와 confirmed_by·confirmed_at을 남겨요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE, 다른 원·예약/기록 없음은 404 NOT_FOUND, draft와 받아쓴 글이 남은 failed 이외 편집과 뒷부분을 이어 붙이는 동안의 편집은 409 INVALID_TRANSITION, UUID·본문 형식 오류는 422 VALIDATION_FAILED예요. 확정 뒤 음성 삭제 실패는 500 INTERNAL_ERROR예요. |
| ⑧ 실행 규칙 | ai_original은 보존하고 content만 바꿔요. 확정을 먼저 커밋한 뒤 원본 음성을 지우고 내부 audio_path를 비워요. 삭제 실패 시 확정 기록과 경로를 보존해요. 확정하지 않은 상담 기록(pending·processing·draft·failed)은 올린 지 7일이 지나면 주기 점검이 음성 파일·받아쓴 글·초안을 행째 지워요. 그 뒤 81은 404이고 80으로 다시 올릴 수 있어요. 같은 content·confirm=true로 재요청하면 삭제를 다시 시도하고 최초 확인자·시각을 유지해요. 확정 내용을 바꾸거나 업로드로 덮는 것은 안 돼요. |

업로드 화면에 “mp3·m4a·wav 음성 1개”를 안내해요. 건강 언급은 sensitive_mentions.kind=health로 눈에 띄게 표시하고, 확정 전에 담임이 본문·합의 사항·후속 날짜를 확인하게 해요. 확정 뒤에도 보호자에게 공개하는 경로는 없어요.

### 3.47 [제안] 동네 공개 글 — API 83~84

보호자가 자기 원에 쓴 글에서 '동네 공개'를 켜면, 같은 동네 다른 원의 보호자가 동네 칸에서 그 글을 읽는다. 붙은 사진은 표시된 아이와 공개 범위에 관계없이 전부 보이고, 글쓴이는 원 이름 뒤에 '학부모'로 표시된다. 공개를 끄거나 글쓴이 원의 원장이 숨기면 다음 목록부터 사라진다.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 원 칸 글 가운데 작성자가 공개한 글만 같은 동네 다른 원 보호자와 나눈다(FR-28). API·시드는 mock·DB 두 모드에 구현했고, 보호자 피드의 동네 탭에도 연결돼요(`FeedV2.tsx`). |
| ② 요청 헤더 | `Authorization: Bearer <토큰>` 필수, `X-Request-ID` 권장. 공개 변경은 `Content-Type: application/json`이다. |
| ③ 경로·쿼리 | 83은 `GET /api/v1/feed/neighborhood`, `page=1`·`size=20`(1~100)·`sort=-created_at` 또는 `created_at`이다. 같은 시각이면 같은 방향의 id로 정렬한다. 84는 `PATCH /api/v1/posts/{post_id}/neighborhood`, post_id는 UUID다. |
| ④ 요청 본문 | 목록은 없다. 공개 변경은 `{"share_neighborhood":true}` 또는 false다. 실제 불리언만 받으며 문자열·숫자·null·추가 필드는 422다. 글을 만든 뒤 별도 PATCH로 공개를 켠다. |
| ⑤ 검증·권한 | 목록은 현재 연결된 아이가 있는 보호자만 연다. `organizations.region`이 정확히 같은 다른 원의 보호자가 쓴 org 칸 글 중 공개=true·published·미삭제 글만 고른다. 자기 원·다른 동네는 빠지고, 내 region이 NULL·빈 문자열·공백뿐이면 빈 목록이다. 공개 변경은 기존 칸 권한을 먼저 확인하고 작성자 보호자 본인만 허용한다. 칸 권한을 통과했어도 교직원 글·반 칸 글은 422, 같은 원 다른 보호자 글은 403이다. |
| ⑥ 정상 응답 | 목록 200은 `{items,total,page,size}`이며 각 글은 `id`·`body`·`created_at`·`author_label`·`photos`·`like_count`·`liked_by_me`·`comment_count`다. author_label은 `원 이름 학부모`, photos는 3.29의 Photo 배열이다. 작성자 ID/이름·아이 이름 필드는 없다. PATCH 200은 `{post: Post, notice}`다. 켤 때 notice는 `같은 동네 다른 원 학부모에게 이 글과 사진이 보여요.`, 끌 때는 null이다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN(목록의 교직원·연결 없는 보호자, 공개 변경의 칸 권한·작성자 거부), 404 NOT_FOUND(PATCH의 다른 원·없는 글·숨김·삭제 글), 422 VALIDATION_FAILED(입력·공개 대상 부적합). 빈 동네 목록은 오류가 아니다. |
| ⑧ 저장·이력 | 0025의 `feed_posts.share_neighborhood` 기본값은 false다. 실제 값이 바뀔 때만 events에 `neighborhood_shared`·`neighborhood_unshared`와 글 ID·trace_id를 남긴다. 같은 값 재요청은 이력을 더하지 않는다. 기존 글쓴이 삭제·글쓴이 원 원장 숨김을 그대로 적용한다. |

본문은 이름을 자동으로 가리지 않고 그대로 나간다. 따라서 공개를 켜기 전에 위 안내를 화면에 보여 주고 글을 확인하게 한다. 동네에 보이는 글의 사진 파일은 같은 보호자에게 인증 뒤 열리고, 동네 공개를 끄거나 글을 숨기거나 지우면 404다. 사진에 다른 집 아이가 표시되어 있어도 그대로 보여 주며 얼굴을 가리지 않는다. 다른 원의 글 상세·앨범·숨김·삭제 권한은 그대로 404다. 다른 원 글 신고 API는 이번 범위에 없다.

데모 본원의 `parent01`은 가상 이웃 원의 공개 글 2개를, 이웃 원의 `neighbor01`은 본원의 공개 글 1개를 본다. 비밀번호는 기존 데모 값이다. 사람별 QA 원도 같은 방식의 이웃 원과 `<tag>.neighbor01` 계정을 쓰며, 동네 값을 `가상동네:<tag>`로 나눠 다른 사람의 QA 글과 섞이지 않는다. 시드를 다시 넣어도 공개 해제·숨김·삭제를 되돌리지 않는다.

```http
PATCH /api/v1/posts/00000000-0000-4000-8000-000000000e05/neighborhood
Authorization: Bearer <글쓴이 보호자 토큰>
Content-Type: application/json

{"share_neighborhood":true}
```

다른 원 보호자가 동네 목록을 읽는 예다.

```http
GET /api/v1/feed/neighborhood?page=1&size=1&sort=created_at
Authorization: Bearer <같은 동네 다른 원 보호자 토큰>
```

```json
{"items":[{"id":"00000000-0000-4000-8000-000000000e06","body":"가상동네 도서관에서 책을 읽어요.","created_at":"2026-11-30T09:00:00+09:00","author_label":"가상 새싹유치원 학부모","photos":[],"like_count":0,"liked_by_me":false,"comment_count":0}],"total":2,"page":1,"size":1}
```

### 3.48 [제안] 우리 아이 성장 영상 — API 85~87

보호자가 우리 아이 앨범에서 '영상 만들기'를 누르면, 지금 볼 수 있는 그 아이 사진으로 짧은 영상을 만든다. 사진이 3장 이상일 때 최근 최대 12장을 골라 오래된 순서로 보여 주고, 완성되면 그 아이의 다른 보호자도 받을 수 있다. 사진 글이 숨겨지거나 지워져 원본을 볼 수 없게 되면 다음 조회에서 영상을 만료시키고 다시 만들기를 안내한다.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 현재 보호자가 볼 수 있는 아이 앨범 사진만으로 성장 영상을 접수하고 상태·파일을 받는다(FR-29). mock·DB의 사진 선택·권한·만료 규칙은 같다. |
| ② 요청 헤더 | 세 경로 모두 JWT 필수, `X-Request-ID` 권장이다. 파일도 토큰을 붙여 받아야 한다. 공개 정적 주소는 없다. |
| ③ 경로·쿼리 | 85는 `POST /api/v1/children/{child_id}/growth-videos`, 86은 `GET /api/v1/growth-videos/{video_id}`, 87은 같은 경로의 `/file`이다. ID는 UUID이며 쿼리는 없다. |
| ④ 요청 본문 | 없다. 사진 ID·길이·음악·순서를 받지 않는다. 3.29의 반·원 앨범 권한과 사진 공개 규칙을 통과하고 그 아이가 표시된 사진만 합쳐, 최근 최대 12장을 고른 뒤 업로드 시각(created_at)·ID 오름차순으로 사용한다. |
| ⑤ 검증·권한 | 같은 원의 그 아이 현재 보호자만 접수·상태 조회·파일 받기를 한다. 만든 보호자 외 다른 보호자도 현재 연결과 모든 원본 사진 접근권한을 통과해야 한다. 접수 사진은 최소 3장이다. 같은 아이의 queued·running 작업이 있으면 새로 만들지 않고 그 작업을 202로 돌려준다. 현재 보호자 관계·원본 파일·원본 접근권한은 실행 전후와 조회 때 다시 검사한다. |
| ⑥ 정상 응답 | 접수 202·상태 200은 아래 GrowthVideo 형식이다. 상태는 queued·running·done·failed·expired다. done일 때만 file_url을 준다. 파일 200은 가로 1280×720(16:9), 무음 MP4(H.264), 장당 2.5초·0.5초 겹침 전환이며 `Content-Type: video/mp4`, `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN(같은 원의 교직원·그 아이와 연결되지 않은 보호자), 404 NOT_FOUND(다른 원·없는 아이/영상, done이 아닌 파일), 422 VALIDATION_FAILED(UUID 오류·보이는 사진 3장 미만)다. 사진 부족의 details.problem은 `아이 앨범에 보이는 사진이 3장 이상 필요해요.`다. 실패·만료 상태 조회는 오류 HTTP가 아니라 200과 status·error로 알린다. |
| ⑧ 실행·저장 | 0026의 `growth_videos`에 작업·원본 사진 ID·파일 위치를 저장한다. API 안 백그라운드 작업 또는 기존 Celery 전달 경로를 쓰고, 큐에는 영상 ID만 보낸다. mock은 API 안에서 실행한다. 파일은 MEDIA_DIR 아래 UUID 이름이며 인코더는 imageio-ffmpeg 휠의 정적 바이너리를 쓴다. 퇴소 관리 작업은 해당 아이의 영상 행·파일도 삭제한다. |

| 응답 필드 | 타입·빈값 | 뜻 |
| --- | --- | --- |
| id·child_id | string(UUID) | 영상 작업·아이 ID |
| status | string | queued(접수) → running(만드는 중) → done(완료). 전달·인코딩 실패는 failed, 원본 접근 불가는 expired |
| created_at | string(date-time) | 접수 시각 |
| size_bytes | integer 또는 null | 완성 파일 크기. 접수·만료 시 null |
| error | string 또는 null | 실패·만료 안내. 내부 예외·경로는 내보내지 않음 |
| file_url | string 또는 null | done일 때 `/api/v1/growth-videos/{video_id}/file`, 나머지는 null |

원본 사진 ID 목록·요청자 ID·저장 경로는 응답에 넣지 않는다. 사진 글 삭제·숨김 등으로 요청자가 원본을 더 볼 수 없거나, 조회하는 다른 보호자가 원본을 모두 볼 수 없으면 queued·running·done 작업을 expired로 바꾸고 완성 파일을 지운다. 원본 파일·완성 파일 누락도 만료 사유다. error는 `사진이 지워졌거나 볼 수 없게 됐어요. 영상을 다시 만들어 주세요.`이며, 원본에 다시 접근할 수 있어도 만료 작업이 되살아나지 않는다. 사진을 다시 확인한 뒤 POST로 새 작업을 접수한다. 전달·인코딩 실패 안내는 `영상을 만들지 못했어요. 다시 만들어 주세요.`다. 이미 받은 파일은 회수할 수 없다.

시험은 작은 가상 사진으로 실제 인코더를 실행한다. `GROWTH_VIDEO_TEST_SECONDS=1`인 시험에서만 장당 1초로 줄이고 전환은 0.5초로 유지한다. 기본 길이·전환·최대 장수는 코드 상수이며 사용자 설정이 아니다. 파일 조회·사진 변경 만료·동시 접수·퇴소 중 실행은 `tests/integration/api/test_feed.py`에서 두 모드로 확인한다.

```http
POST /api/v1/children/00000000-0000-4000-8000-000000000501/growth-videos
Authorization: Bearer <그 아이 보호자 토큰>
```

```json
{"id":"00000000-0000-4000-8000-00000000a001","child_id":"00000000-0000-4000-8000-000000000501","status":"queued","created_at":"2026-11-30T09:00:00+09:00","size_bytes":null,"error":null,"file_url":null}
```

### 3.49 [제안] 글에 좋아요 남기기 — API 88~89

보호자가 반·원·동네 칸에서 읽던 글의 좋아요를 누르면 숫자가 하나 늘고 내 버튼이 켜진다. 다시 누른 요청이 겹쳐도 한 사람당 한 번만 세며, 취소하면 내 좋아요만 빠진다.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 지금 볼 수 있는 글에 좋아요를 남기거나 내 좋아요를 취소한다. |
| ② 요청 헤더 | JWT 필수. 요청 본문은 없다. |
| ③ 경로·쿼리 | `PUT /api/v1/posts/{post_id}/like`, `DELETE /api/v1/posts/{post_id}/like`. post_id는 UUID이며 쿼리는 없다. |
| ④ 요청 본문 | 없다. 사용자는 토큰에서 정한다. |
| ⑤ 검증·권한 | 반·원은 3.29의 현재 칸 권한, 다른 원 글은 3.47의 현재 동네 공개 권한을 검사한다. 같은 동네·연결된 아이가 있는 보호자만 다른 원 공개 글에 반응한다. 숨김·삭제 글과 공개 해제 뒤의 다른 원 글은 404다. |
| ⑥ 정상 응답 | 200 `{like_count,liked_by_me,comment_count}`. PUT 중복·이미 취소한 DELETE도 성공하며 현재 수치를 준다. 이 세 칸은 반·원·동네 목록과 글 상세·생성·숨김·공개 변경 응답에도 있다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 같은 원 칸 권한 부족은 403 FORBIDDEN, 없는 글·숨김·삭제·다른 원 권한 부족은 404 NOT_FOUND, UUID 형식 오류는 422 VALIDATION_FAILED. |
| ⑧ 저장·이력 | 0027의 feed_likes에 누른 사람의 원·사용자와 글 ID를 저장한다. UNIQUE(post_id,user_id)와 글 행 잠금으로 중복을 막는다(mock은 저장소 잠금). 실제 변화만 feed_liked·feed_unliked 이력에 남긴다. |

### 3.50 [제안] 댓글·답글 나누기 — API 90~92·173·174

글을 읽은 사람이 댓글을 쓰면 글쓴이에게 '새 댓글이 달렸어요' 알림이 간다. 댓글에 답글을 달면 그 댓글 바로 밑에 붙고, 댓글과 답글마다 좋아요를 누른다. 같은 원 사람의 댓글에는 표시 이름이 보이고, 다른 원 사람은 '원 이름 학부모'로 보인다. 본인이 쓴 댓글과 그 글이 속한 원 원장은 댓글을 지울 수 있다.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 지금 볼 수 있는 글에 댓글을 쓰고 읽으며, 본인 또는 글의 원 원장이 지운다. |
| ② 요청 헤더 | JWT 필수. 쓰기는 Content-Type: application/json. |
| ③ 경로·쿼리 | `GET·POST /api/v1/posts/{post_id}/comments`, `DELETE /api/v1/comments/{comment_id}`, `PUT·DELETE /api/v1/comments/{comment_id}/like`. UUID. 목록 page=1·size=20(최대 100)이다. 원댓글은 오래된 순, 답글은 그 원댓글 바로 밑에 오래된 순으로 고정이다. 답글을 모르는 옛 앱은 이 순서 그대로 한 줄씩 보인다. |
| ④ 요청 본문 | POST만 `{body, reply_to?}`다. body는 1~1000자이며 공백만 있는 글은 422다. reply_to는 답할 댓글이나 답글의 ID다. 답글에 답해도 같은 원댓글 밑에 붙는다. 그 외 요청에는 본문이 없다. |
| ⑤ 검증·권한 | reply_to가 다른 글의 댓글이거나 지운 댓글이면 404다. 읽기·쓰기·삭제·좋아요 모두 3.49와 같은 현재 글 권한을 먼저 검사한다. 삭제는 댓글 작성자 본인 또는 글이 속한 원의 원장만 허용한다. 다른 사람은 403이며 다른 원 원장은 404다. |
| ⑥ 정상 응답 | POST 201 `{comment}`, GET 200 `{items,total,page,size}`, DELETE 204. 좋아요 200 `{like_count,liked_by_me}`이며 같은 요청을 되풀이해도 결과가 같다. Comment는 id·post_id·body·created_at·author_label·can_delete와 parent_id(답글이면 원댓글)·reply_to_label(답글에 단 답글이면 받은 사람 이름)·like_count·liked_by_me·deleted다. deleted가 true면 지웠지만 답글이 남은 원댓글이고, body는 '지운 댓글이에요', author_label은 빈 글이다. reply_to_label의 이름 규칙은 author_label과 같다. 읽는 사람과 댓글 작성자가 같은 원이면 display_name, 다른 원이면 원 이름 학부모를 준다. 작성자 ID는 응답에 넣지 않는다. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 칸·삭제 권한 거부는 403 FORBIDDEN, 없는/지운 댓글·숨김/삭제 글·다른 원 접근 거부는 404 NOT_FOUND, 본문·UUID·목록 인자 오류는 422 VALIDATION_FAILED. |
| ⑧ 저장·이력 | 0027의 feed_comments에 댓글 쓴 사람의 원·글·작성자·본문·시각을 저장하고, 삭제하면 deleted_at을 채우고 본문을 '(지운 글)'로 바꾼다. 지운 댓글의 좋아요도 지운다. comment_count는 답글까지 세고 지운 댓글은 뺀다. 목록은 살아 있는 답글이 있는 원댓글만 자리를 남긴다. 원댓글·답한 답글은 0078의 parent_id·reply_to_id에, 댓글 좋아요는 feed_comment_likes에 저장하고 이력은 feed_liked·feed_unliked에 comment_id를 더해 남긴다. feed_comment_created·feed_comment_deleted 이력은 글·댓글 ID와 trace_id만 담는다. 글쓴이에게 기존 notifications 저장 방식으로 kind=feed_comment·subject_type=feed_post·subject_id=글 ID 알림을 한 번 저장하며 자기 댓글은 제외한다. 답글이면 원댓글을 쓴 사람과 바로 답을 받은 사람에게도 같은 종류로 한 번씩 저장하고 body에 '내 댓글에 답글이 달렸어요'를 넣는다. 지운 댓글의 주인과 동네 공개가 꺼져 글을 못 여는 다른 원 사람은 뺀다. 좋아요는 알리지 않는다. 알림에는 댓글 본문·이름을 넣지 않고 기존 알림 시간 설정을 따른다. |

QA 원 초기화는 반응 표를 글·사용자보다 먼저 지운다. 글을 실제 삭제할 때 다른 원 사람의 반응도 FK로 함께 지운다. 탈퇴하면 내 댓글을 지우되 남의 답글이 달린 원댓글은 본문만 지우고 자리를 남긴다. 퇴소는 기존처럼 보호자 연결을 끝내며, 다른 아이 연결이 없으면 다음 요청부터 반응도 닫힌다. 좋아요·댓글 기록은 유지하고 계정을 비활성화하지 않는 기존 퇴소 방식을 따른다.

공유하기는 화면에서 사진 파일·글을 휴대폰 공유 창으로 넘긴다. 서버 공유 API와 다른 원 글 신고 API는 이번 범위에 없다.

### 3.51 [제안] 교사 사진 정리와 내 아이 사진 — API 93~98·138

교사가 반과 찍은 날을 골라 사진을 올리면 아이별 사진·흐린 사진·확인할 얼굴로 나뉜다. 애매한 얼굴의 후보를 보고 아이를 정하거나 자동 표시를 고친 뒤, 고른 사진을 공개하면 그 아이 가정에만 보인다. 공개된 사진이라도 붙은 아이가 없으면 어느 가정에도 가지 않는다.

올린 사진은 위치·기기 정보(EXIF·XMP 등)를 지우고 저장해요. 화질은 그대로, 사진 방향만 남겨요. 파일 구조를 끝까지 읽지 못하면 사진을 다시 저장해서라도 지우고(이때는 화질이 조금 바뀔 수 있어요), 열리지 않는 파일은 422로 거절해요. 원본이 정보째 저장되는 일은 없어요. 묶음 중 한 파일이라도 검사에서 막히면 묶음 전체를 저장하지 않고, `error.details`의 `filename`에 그 파일 이름을, `problem`에 이유를 줘요(mock·DB 같음). 화면은 그 파일을 빼고 다시 올리라고 안내해요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 교사가 하루 사진을 정리·확인·승인하고 학부모가 내 아이 사진을 본다(FR-15·FR-23·AC-08·NFR-11) |
| ② 요청 헤더 | 전부 Authorization 필수, X-Request-ID 권장. 93은 multipart/form-data, 95·96은 application/json이다. file_url도 토큰을 붙여 받아 임시 주소로 그린다 |
| ③ 경로·쿼리 | 반·사진·얼굴 ID는 UUID다. 93·94·96에는 taken_on=YYYY-MM-DD 쿼리가 필수다. 97는 쿼리·쪽 나눔 없이 현재 내 아이 공개 사진을 받는다 |
| ④ 요청 본문 | 93은 files 1~20장만 받으며 장당 5MiB 이하 JPEG·PNG·WebP다. 95은 {child_id: UUID 또는 null}, 생략 불가다. 96은 {photo_ids:[UUID,...]} 1~20개다. 나머지는 본문이 없다 |
| ⑤ 검증·권한 | 93~96은 현재 배정 기간 안의 그 반 담임·같은 기관 원장만, 97는 학부모만 쓴다. 98은 그 반 교직원 또는 기존 가정 공개(can_receive) 권한이 있거나 발송된 자기 아이 알림장에 대표 사진으로 붙은 사진의 보호자다. 정할 아이는 그 반의 현재 child_face 동의한 보호자와 연결된 아이만이다. 기관·반·날짜·사진과 얼굴 관계를 다시 검사한다 |
| ⑥ 정상 응답 | 93은 201 {items:[ClassPhoto,...]}이고 status=processing이다. 94는 200 {items,children,blurry,review,unclassified}. 95은 200 {photo_id,face_id,child_id}, 96은 200 {photo_ids}, 97는 200 {items:[ClassPhoto,...]}. 98은 교직원·학부모 모두에게 메타데이터를 지운 저장본의 형식·바이트 그대로 private, no-store로 준다 |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 역할 밖 403 FORBIDDEN_ROLE, 업로드 필수 동의 미완료 403 CONSENT_REQUIRED. 없거나 다른 원·반·날짜 사진은 404 NOT_FOUND. 98의 학부모 파일 권한이 없을 때도 404 NOT_FOUND다. 정리 중·실패 사진이 포함된 공개 묶음·한 사진의 아이 중복 지정·특징값이 지워진 얼굴 재지정은 409 INVALID_TRANSITION. 실패 사진이 있으면 묶음 전체가 바뀌지 않는다. 장수·UUID·날짜·사진 형식·동의/반 밖 아이 지정은 422 VALIDATION_FAILED, 크기 초과는 413 VALIDATION_FAILED |
| ⑧ 실행 규칙 | 93은 저장 후 ID만 작업 큐에 넣는다(mock은 백그라운드, DB는 작업 설정에 따라 백그라운드/Celery). DB에서는 같은 원 안에서 반마다 한 장씩 돌아가며 처리한다. 반과 촬영일별로 먼저 접수한 사진부터 순번을 매기고, 같은 순번이면 접수 시각과 ID 순으로 고른다. 흐림·얼굴·판정을 저장하고, 실패는 processing으로 남겨 주기 점검이 다시 처리하되 접수 뒤 24시간이 지나도 processing이면 failed로 닫는다. 95은 이전 확인 학습 자료를 바꾸고 다음 판정부터 다시 배우며 class_photo_face_decided 이력을 남긴다. 96은 묶음 전체를 검사한 뒤 공개하고 승인자·시각과 class_photo_published를 기록한다. 업로드는 class_photo_uploaded다. DB는 0028의 세 표를 쓴다 |

**아이 없음 확인(API 138).** 얼굴을 찾지 못한 사진은 담임이 아이가 없다고 확인해야 AI에 보낼 수 있다(3.65). 본문은 `{confirmed: boolean}` 하나이고, false면 확인을 취소한다. 성공하면 204이며 본문이 없다. 정리 중이거나 얼굴이 있는 사진은 409 INVALID_TRANSITION, 다른 원·없는 사진은 404 NOT_FOUND, 담임이 아니면 403이다. 결정은 class_photo_face_decided 이력에 no_children으로 남고 마지막 결정만 쓴다.

**사진 내리기(API 147).** 그 반 담임이나 원장이 사진 한 장을 내린다. 이미 보낸 사진도 되고, 정리 중을 포함해 어떤 상태에서든 된다. 내리면 교사 목록, 가정 앨범, 원본 파일, 보낸 알림장의 대표 사진에서 함께 빠지고 알림장 글은 그대로 남는다. 되돌리는 API는 없어서 다시 보이려면 새로 올린다. 본문이 없고 성공하면 204이며, 이미 내린 사진에 다시 불러도 204다. 다른 원·반이거나 없는 사진은 404 NOT_FOUND, 보호자는 403 FORBIDDEN_ROLE이다. 처음 내릴 때만 photo_scope_changed 이력에 photo_id·removed·before(내리기 전 상태)를 남긴다. 파일은 매일 05:40에 도는 고아 파일 정리가 지운다(올린 지 하루가 안 된 파일은 다음 날).

공개(96) 전에 기준 얼굴·얼굴 동의가 빠진 아이가 후보나 태그에 남아 있거나, 애매한 얼굴(`ambiguous`)·반 전원의 기준 얼굴과 얼굴 동의를 갖추지 못한 자동 태그가 있으면 담당 교사가 기존 아이 지정(95)으로 먼저 확인해요. 그 반 담당 교사의 `decided_by`만 확인으로 인정해요. 밖의 AI 전송을 위한 `ai_processing`·`child_info` 동의를 이 확인 조건에 추가하지 않아요. 사진 속 아이가 모두 퇴소·탈퇴·동의 철회해서 받을 집이 남지 않은 사진은 409 `INVALID_TRANSITION`이에요. 받을 아이가 한 명이라도 남으면 그 아이 집으로 공개할 수 있어요.

확인할 얼굴이 남으면 409 `INVALID_TRANSITION`이며 `details.faces:[{photo_id,face_id,reason}]`로 알려 줘요. `FACE_REFERENCE_MISSING`은 후보·태그 아이의 기준 얼굴이나 얼굴 동의 누락, `FACE_AUTO_UNCERTAIN`은 애매한 얼굴 또는 반 전원 기준이 갖춰지지 않은 자동 태그예요. 요청 묶음 전체를 공개하지 않으니 확인할 사진을 제외하고 다시 보낼 수 있어요. 얼굴이 없는 사진은 별도의 '아이 없음' 확인 없이 공개할 수 있고 어느 가정에도 가지 않아요. 이미 공개된 사진에는 새 확인 검사를 소급하지 않아요.

하루 보기의 칸은 다음과 같다. 목록 안의 빈 묶음은 []로 온다. 서로 다른 묶음에 같은 사진이 나올 수 있다.

| 화면에 보이는 것 | 응답 칸·타입 | 뜻 |
| --- | --- | --- |
| 사진과 정리 상태 | items[] | id·classroom_id·taken_on·status·media_type·size_bytes·blur_score·file_url·faces |
| 아이별 사진 | children[] = {child_id,photo_ids} | 자동 또는 사람이 정해서 child_id가 붙은 사진. 이름은 반 아이 명단과 연결한다 |
| 흐린 사진 | blurry: UUID[] | 현재 status=blurry인 사진 ID. 공개하면 status가 published로 바뀐다. blur_score에는 라플라시안 분산만 남아 Jev만 흐림으로 본 경우는 구분할 수 없다 |
| 확인이 필요한 얼굴 | review[] | photo_id와 Face. decision=ambiguous인 얼굴만이며 후보 최대 3명의 child_id·percent를 준다 |
| 아이가 표시되지 않은 사진 | unclassified: UUID[] | 붙은 아이도 애매한 얼굴도 없는 사진. 얼굴 없음·모름·off가 여기에 들어간다 |

ClassPhoto에는 id·classroom_id·taken_on·status·media_type·size_bytes·blur_score·file_url·same_file_key가 있다. same_file_key는 같은 원에서 파일이 같으면 같은 값이다(피드 사진 응답에도 있고, 파일 지문 자체는 싣지 않는다). 같은 파일이 반 사진과 소식에 모두 있으면 앨범에서 한 번만 보이는 데 쓴다. 얼굴 Face는 id·box([x1,y1,x2,y2], 원본 픽셀)·det·decision(auto/ambiguous/unknown)·child_id·candidates·decided_by·decided_at이다. blur_score와 결정자·결정 시각은 null일 수 있다. 자동과 사람이 확인한 얼굴은 decision=auto가 같고, decided_by·decided_at으로 사람 확인을 구분한다. 93·97 응답에는 얼굴·후보·특징값·저장 경로를 싣지 않는다. 얼굴 특징값은 현재 판 child_face 동의가 있는 아이로 정해진 얼굴에만 저장한다. 후보만 있는 얼굴(ambiguous)과 모르는 얼굴(unknown)은 견줘 보기만 하고 특징값을 저장하지 않는다. 교사가 그런 얼굴을 아이로 정하면(96) 서버가 사진에서 그 자리의 얼굴만 다시 읽어 저장하고, 정한 것을 풀면 지운다. 퇴소·탈퇴·동의 철회로 지운 얼굴은 다시 읽지 않고 409 INVALID_TRANSITION이다. 파일 메타데이터와 실제 응답 Content-Type·Content-Length는 메타데이터를 지운 저장본의 형식·크기와 같다.

자동 판정은 확률 0.4 이상 **그리고** 1등 아이 자신의 얼굴 모음과 최대 코사인 0.5 이상이다. 확률은 넘는데 코사인이 모자라면 애매로, 그 외에는 원 얼굴 모음 최대 코사인 0.25 이상일 때 애매로 보낸다. 나머지는 모름이다. 확률이 높은 얼굴부터 한 사진의 아이를 한 번만 붙인다. 후보는 반·동의로 제한하고 확률은 그 후보 아이끼리 다시 나눈다(반이 여럿인 원에서 다른 반 아이들이 확률을 나눠 가져가지 않게, v0.22.18). 단 원 전체 1등이 다른 반 아이인 얼굴은 다시 나누지 않고 자동으로도 붙이지 않는다(애매로 남는다). %는 이렇게 정한 확률을 반올림한 값이다. 실제 정답 확률을 보장하지 않는다. [평가 기록](../../data/evaluation/photos/2026-11-30_원별_얼굴_찾기.md)의 확인 1장 조건은 오부착 4개가 있는 알려진 값이라 공개할 때 자동 표시도 확인한다.

**반 사진 얼굴 판정 변경 이력** · v0.22.18 · 2026-12-14 · 반 사진 얼굴 판정(3.51, API 93~98): 후보 확률을 그 반 아이끼리 다시 나눠 0.4를 본다. 원 전체 1등이 다른 반 아이인 얼굴은 자동으로 붙이지 않는다. 두 반 원 측정에서 별빛반 78.3%→88.9%·햇님반 92.7%→96.7%, 잘못 붙음 0([측정](../../data/evaluation/photos/2026-12-14_햇님반_두_반/README.md)). 응답 모양·OpenAPI는 그대로이고 `candidates[].percent`의 뜻만 반 안 확률로 바뀐다. · 태웅

상태는 processing → blurry 또는 ready → published이며, 하루 넘게 정리하지 못한 처리 중 사진은 processing → failed로 바뀐다. 지금 구조(legacy)는 올린 지 하루, A 구조는 정리를 시도했다가 처음 실패한 지 하루가 기준이다. A 구조에서 AI 처리 동의를 기다리는 사진은 바꾸지 않는다. 라플라시안 분산이 130 미만이면 blurry다. DB 모드에서 `TYPESAFE_API_KEY`가 있으면 라플라시안이 선명이라 본 반 사진 중 3.65의 사진 속 아이 확인 조건을 만족한 사진만 Jev로 한 번 더 본다. 국외 전송은 가입 때 받는 AI 처리 확인과 처리방침 4절(#517)에 적혀 있다. Jev의 흐림 확률이 0.5 이상이면 역시 blurry다. 키가 없거나 호출이 실패하면 라플라시안 판정을 유지한다. 선생님이 내린 사진은 removed이며 목록·파일에서 제외된다(API 147). 흐린 사진도 얼굴을 찾아 저장하며 교사가 선택해 공개할 수 있다. 96이 정리 중·실패 사진 하나를 만나면 묶음 전체가 바뀌지 않는다. 95에서 null을 보내면 태그와 그 얼굴의 확인 학습 자료를 해제한다. 확인 자료 변경은 이후 사진부터 반영하고 기존 사진을 일괄 재분류하지 않는다.

받는 집은 96이 보낼 때 정해 둔다. 사진 속 얼굴을 모두 알아봤으면 나온 아이의 집, 하나라도 아무도 정하지 않은 얼굴이 있으면 그 반 모든 집이다(선생님이 '반 아이 아님'으로 정한 얼굴은 알아본 것으로 본다). 97·98·알림장 대표 사진은 보낸 사진을 볼 때 그 값만 읽어서, 이미 보낸 사진의 받는 집이 넓어지거나 나중에 들어온 아이의 집에 들어오기 전 사진이 보이지 않는다. 보낸 뒤 95로 그 사진의 얼굴을 고치면 그 사진만 다시 정한다. 숨길 아이·동의 철회·퇴소는 볼 때 바로 뺀다. 153으로 아이를 고르면 남은 모르는 얼굴은 선생님이 본 것으로 남겨 고른 아이 집에만 가고, 이전 '아이 없음' 답은 취소된다. 빈 목록으로 떼면 둘 다 '확인 안 됨'으로 돌아간다. 응답 모양은 그대로다.

파일을 요청할 때 현재 보호자 관계와 공개 상태를 검사한다. 내 아이가 붙은 공개 사진은 다른 아이·애매·모름 얼굴이 함께 있어도 원본 그대로 준다. 가정에 보여 줄지는 그 집 아이의 조건만 본다. 같이 찍힌 다른 아이가 퇴소·탈퇴하거나 동의를 철회하거나 반을 옮겨도, 남은 아이 집의 목록·원본·알림장 대표 사진에는 얼굴을 가리지 않은 원본이 그대로 남는다. 퇴소·탈퇴·철회한 아이의 집에서는 전처럼 바로 빠진다. 사진을 외부 AI로 보내는 검사(3.65)는 사진 속 모든 아이의 동의를 계속 본다. 발송된 내 아이 알림장의 대표 사진도 publish와 별개로 원본을 볼 수 있고 얼굴 태그를 요구하지 않는다. 이 권한은 97의 공개 사진 목록을 늘리지 않는다. `OPTIONAL_FEATURES=false`일 때도 파일 API 98은 유지하지만, 보낸 알림장의 대표 사진만 기존 반 교직원·해당 아이 보호자 범위에서 허용한다. 대표 사진이 아닌 반 사진은 가정 공개 상태여도 404이고, 업로드·목록·얼굴·공개 API는 계속 닫힌다. removed 사진은 어느 권한으로도 받지 못한다. 다운로드할 때는 형식·바이트를 바꾸지 않으며 교직원도 같은 저장본을 받는다. 동의 변경은 다음 정리에 반영하고, 퇴소 작업은 그 아이의 얼굴 모음·태그·후보·연결 얼굴 특징값·모델 캐시를 지운다. 가상 데모 시드는 아이 21명의 프로필·옆모습 기준 얼굴 42개를 넣고 사람별 QA 원에서도 기관별로 나눈다.

```http
POST /api/v1/classrooms/<반 UUID>/class-photos?taken_on=2026-11-30
Authorization: Bearer <담임 토큰>
Content-Type: multipart/form-data; boundary=<경계>
```

files 파트에 사진을 보낸 뒤 94번으로 같은 날을 다시 조회한다. 확인·공개 본문 예시는 다음과 같다.

```json
{"child_id":"00000000-0000-4000-8000-000000000501"}
```

```json
{"child_id":null}
```

```http
POST /api/v1/classrooms/<반 UUID>/class-photos/publish?taken_on=2026-11-30
Authorization: Bearer <담임 토큰>
Content-Type: application/json

{"photo_ids":["00000000-0000-4000-8000-000000000f10"]}
```

### 3.52 [제안] 피드 얼굴 확인 — API 99·100

보호자가 “혹시 우리 아이인가요?” 알림을 열면 확인 목록에는 본인 아이가 가장 유력한 얼굴만 나온다. 칸·사진 권한이 있으면 원본 사진 전체를 보고 확인한다. “맞아요”를 누르면 내 아이 사진으로 붙고, “아니에요”를 누르면 그 아이를 후보에서 빼고 다음 후보 가정에 확인을 부탁한다. 확인 전에도 사진은 원본 그대로 보이고, 아이 태그는 확인한 뒤에 붙인다.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 피드의 애매한 얼굴을 해당 아이 보호자가 확인하고 그 원의 다음 얼굴 찾기에 반영한다(FR-22·FR-23) |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장. 100은 Content-Type: application/json이다 |
| ③ 경로·쿼리 | photo_id는 피드 사진 UUID, 100의 face_id는 그 사진의 얼굴 UUID다. 쿼리·쪽 나눔은 없다 |
| ④ 요청 본문 | 99는 없다. 100은 {confirmed:true} 또는 {confirmed:false}이며 필수다 |
| ⑤ 검증·권한 | 피드 칸·사진 권한을 먼저 통과해야 한다. 99는 현재 동의가 있고 본인 아이가 현재 1등 후보인 얼굴만 준다. 그 밖의 가정·허용된 원 피드 교직원에게는 []다. 100은 현재 1등 후보 아이의 보호자만 가능하며 동의·보호자 연결을 다시 검사한다 |
| ⑥ 정상 응답 | 둘 다 200 배열 [{face_id,box,child_id,percent},...]이다. 100은 처리 후 본인에게 남은 확인 목록을 돌려준다. 다른 후보 아이 목록·특징값은 보내지 않는다 |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 교직원 확인 403 FORBIDDEN_ROLE, 다른 가정·후보 아님·이미 처리함·동의 없음은 403 FORBIDDEN. 칸 접근 불가도 403이다. 다른 원·없는 사진/얼굴·숨김·삭제·사진 범위 밖은 404 NOT_FOUND. true인데 이미 사진에 붙은 아이이거나 얼굴 특징값을 다시 읽을 수 없으면 409 INVALID_TRANSITION. UUID·본문 오류는 422 VALIDATION_FAILED |
| ⑧ 실행 규칙 | true는 사진에서 해당 얼굴의 특징값을 다시 읽어 feed_photo_children 태그와 face_gallery의 confirmed 자료를 함께 넣고 원 캐시를 비운다. false는 현재 후보만 지우며 다음 후보에게 알린다. 둘 다 feed_face_decided 이력을 남긴다. 같은 얼굴을 다시 확인해 중복 태그·학습 자료를 만들 수 없다 |

알림은 기존 목록 API 10에서 kind=photo_face_candidate, title="혹시 우리 아이인가요?", subject_type=feed_photo, subject_id=사진 UUID로 온다. 현재 1등 후보 아이의 보호자들에게만 저장하며 기존 알림 노출 시각·읽음 규칙을 따른다. 알림을 열면 99로 현재 목록을 다시 받고 47의 인증 파일 위에 box 위치를 표시한다. 확인 뒤 피드·내 아이 앨범을 다시 조회한다. 자동 태그·원본 파일 제공은 3.29를 따른다.

```http
PATCH /api/v1/photos/<사진 UUID>/faces/<얼굴 UUID>
Authorization: Bearer <후보 아이 보호자 토큰>
Content-Type: application/json

{"confirmed":true}
```
### 3.53 [제안] 반 모임 — API 101~105

보호자가 반 모임을 열면 원 행사와 하원 시간을 피한 후보를 최대 세 개 받아요. 같은 반 보호자가 참석을 고르면 참석한 집의 이름만 보이고, 연 사람이 시간을 확정하거나 취소하면 반 보호자에게 한 줄 알림이 가요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 반 보호자끼리 모임을 열고 참석·확정·취소해요(FR-24). |
| ② 요청 헤더 | 모두 `Authorization` 필수, `X-Request-ID` 권장. |
| ③ 경로·쿼리 | 101 GET·102 POST `/classrooms/{classroom_id}/meetups`, 103 PUT `/class-meetups/{meetup_id}/rsvp`, 104 POST `.../fix`, 105 POST `.../cancel`. ID는 UUID, 쿼리는 없어요. 모든 경로 앞에 `/api/v1`을 붙여요. |
| ④ 요청 본문 | 102는 `{title,place,date_from,date_to,duration_minutes,preference}`. 103은 `{attendance:"yes" 또는 "no"}`, 104는 `{slot_id}`. 101·105는 본문이 없어요. |
| ⑤ 검증·권한 | 그 반에 현재 연결된 아이의 보호자만 가능해요(3.29 반 칸과 같음). 교직원·다른 반·연결이 끝난 보호자는 403, 다른 기관·없는 반/모임은 404예요. 확정·취소는 연 사람만 가능해요. 제목 1~100자·장소 1~300자(공백만 불가), 양 끝 포함 날짜 1~14일, 길이 30~180분이에요. |
| ⑥ 정상 응답 | 101은 200 `{items:[Meetup]}`, 102는 201 `Meetup`, 103~105는 200 `Meetup`이에요. 후보가 없으면 생성은 성공하고 `slots:[]`·다른 날짜 안내(`notice`)를 줘요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN, 404 NOT_FOUND, 409 INVALID_TRANSITION(취소 후 변경·확정 시간 바꾸기·지난 모임, v0.22.43), 422 VALIDATION_FAILED(입력 오류·해당 모임 후보가 아닌 slot_id). |
| ⑧ 실행 규칙 | **지난 모임은 받지 않아요(v0.22.43).** 정해진 모임은 정한 시간이, 열린 모임은 후보 시간이 모두 시작 시각을 지났으면 103 참석 응답이 409 INVALID_TRANSITION("이미 지난 모임이라 참석 응답이나 시간 정하기를 할 수 없어요.")이에요. 104는 고른 후보의 시작 시각이 지났으면 같은 409예요. 남은 후보가 하나라도 있는 열린 모임은 그대로 받아요. 원 일정(3.35)에서 그날 모이는 행사(`kind="event"`)만, 달력과 같은 대상 반 범위로 읽어요. 신청 기간·방학처럼 걸쳐 있는 일은 막지 않고, 날짜가 엇갈려 확인 중인 행사는 두 날을 다 피해요. 일정에 행사 시각이 없어 그날 전체를 피하며 시각을 지어내지 않아요. 후보는 날마다 하나씩 돌아가며 셋을 고르고, 날이 모자라면 같은 날에서 더 채워요. 평일은 하원 시각이 있을 때만 18~21시, 주말은 10~17시 안에서 30분 간격으로 시작하고, 평일 하원 시각 전후 30분과 겹치지 않게 골라요. 참석 응답을 저장한 뒤 현재 반 관계로 이름을 만들어요. 확정·취소 때 기존 알림 저장 경로로 현재 활성 반 보호자에게 알리고, 같은 확정·취소 재호출은 알림을 늘리지 않아요. DB는 모임 잠금과 한 트랜잭션으로 처리해요. |

| 필드 | 위치 | 타입·빈값 | 뜻 |
| --- | --- | --- | --- |
| title·place | 생성·응답 | string | 화면의 모임 이름·만날 곳 |
| date_from·date_to | 생성 | date, 필수 | 양 끝을 포함해 후보를 찾을 기간 |
| duration_minutes | 생성 | integer, 30~180 | 모임 길이(분) |
| preference | 생성 | weekday_evening·weekend_day | 평일 저녁·주말 낮 |
| id·classroom_id·organizer_id | 응답 | UUID | 모임·반·연 보호자 |
| created_at | 응답 | datetime | 모임을 연 시각 |
| status·fixed_slot_id | 응답 | open·fixed·cancelled / UUID 또는 null | 모집·확정·취소 상태와 확정된 후보 |
| slots[] | 응답 | array, 없으면 [] | `{id,start_at,end_at}`. 시각은 시간대 포함 datetime |
| attendance | 참석 입력 | yes·no | 현재 보호자의 참석 답변. 같은 사람의 답을 덮어써요 |
| attendees·attendance_count | 응답 | string[]·integer | 참석한 보호자만 `표시 이름(아이 이름)`으로 나와요. 불참·무응답 이름과 수는 없어요 |
| notice | 응답 | string 또는 null | 후보가 없을 때 `가능한 시간이 없어요. 다른 날짜를 골라 주세요.` |

```http
POST /api/v1/classrooms/00000000-0000-4000-8000-000000000101/meetups
Authorization: Bearer <별빛반 보호자 토큰>
Content-Type: application/json

{"title":"주말 공원 모임","place":"가상 공원","date_from":"2027-01-09","date_to":"2027-01-10","duration_minutes":60,"preference":"weekend_day"}
```

참석(103)의 응답도 생성과 같은 모임 모양이에요. 참석한 집이 있으면 `attendees:["하늘이 보호자(하늘)"]`, `attendance_count:1`이고, 불참·무응답 집의 정보는 따로 오지 않아요. 확정은 응답의 `slots[].id` 하나를 골라 104의 `slot_id`로 보내요. 모임을 열었다는 이유로 자동 참석시키지는 않아요. 확정 뒤에도 참석 답변을 바꿀 수 있고, 취소 뒤에는 바꿀 수 없어요.

알림 종류는 `class_meetup_fixed`·`class_meetup_cancelled`이며 제목은 `모임 제목 · 반 모임이 확정됐어요` 또는 `모임 제목 · 반 모임이 취소됐어요`예요. 별도 알림 대상 칸 대신 이력 `detail.meetup_id`에 모임 ID를 남겨요.

### 3.54 [제안] 놓친 얘기 — API 106~107

보호자가 반에서 못 본 얘기를 열면 마지막 읽음 뒤의 글 개수와 짧은 요약, 원 일정과 겹치는 모임을 받아요. 읽었다고 표시하는 버튼을 누를 때만 읽음 시각을 바꾸므로, 단순히 요약을 조회해도 글을 읽은 것으로 처리하지 않아요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 못 본 반 칸 글의 요약을 읽고 원 행사와 겹치는 모임을 확인해요(FR-24). |
| ② 요청 헤더 | `Authorization` 필수, `X-Request-ID` 권장. |
| ③ 경로·쿼리 | 106 GET `/api/v1/classrooms/{classroom_id}/missed`, 107 POST `.../missed/read`. 반 ID는 UUID, 쿼리는 없어요. |
| ④ 요청 본문 | 둘 다 없어요. 마지막 읽음 시각은 서버가 기록해요. |
| ⑤ 검증·권한 | 반 모임·반 칸과 같은 현재 보호자 범위예요. 교직원·다른 반·연결이 끝난 보호자는 403, 다른 기관·없는 반은 404예요. |
| ⑥ 정상 응답 | 106은 200 `{read_at,post_count,summary,status,conflicts}`. 107은 200 `{read_at}`이며 읽음 시각 갱신과 요약 캐시 비우기만 해요. 글이 없으면 `post_count:0,summary:[],status:"empty"`예요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN, 404 NOT_FOUND, 422 VALIDATION_FAILED(UUID 형식). 요약 모델 실패도 HTTP 200이며 `status:"summary_failed"`·빈 요약과 글 개수·겹침 목록을 줘요. |
| ⑧ 실행 규칙 | 아직 읽음이 없으면 현재 보이는 글에서, 있으면 그 시각보다 나중에 쓴 글에서 최신 50개를 뽑아 시간순으로 요약해요. 숨김·삭제·원 칸 글은 빼요. 민감정보를 가린 뒤 DOCUMENT 역할 모델을 한 번 부르고, 비어 있지 않은 목록·빈 줄 없음·한 줄 안 줄바꿈 없음을 검사하고 출력도 가려요. 아이 이름은 유지하고 다른 집 사정을 추측하지 않도록 지시해요. 글이 0개면 모델을 부르지 않아요. 보호자·반별 글 ID 목록을 캐시 키로 써서 마지막 ID가 같아도 중간 글 삭제를 반영해요. 겹침은 읽음 뒤 열린 모임만 따로 계산하며, 모집 중은 모든 후보·확정 뒤는 확정 후보·취소는 제외해요. 원 일정은 날짜 전체로 비교해요. |

| 필드 | 타입·빈값 | 뜻 |
| --- | --- | --- |
| read_at | datetime 또는 null | 이 보호자가 이 반을 마지막으로 읽었다고 표시한 시각 |
| post_count | integer, 0~50 | 이번 요약 범위의 반 칸 글 개수 |
| summary | string[], 성공이면 1개 이상 | 내용을 합쳐 보통 세 줄 이내로 요약해요. 더 길어도 자르지 않아요. 글 없음·실패면 [] |
| status | ok·empty·summary_failed | 요약 성공·글 없음·요약 실패 |
| conflicts[] | array | `{meetup_id,title,slot_id,start_at,end_at,events}`. 글이 없어도 모임 겹침은 있을 수 있어요 |
| conflicts[].events[] | CalendarItem(3.35) | 원 일정의 날짜·종료일·제목·문서 출처·일정 충돌 표시. 모임 후보와 날짜가 겹친 행사예요 |

읽음이 아직 없고 글도 없는 경우:

```json
{"read_at":null,"post_count":0,"summary":[],"status":"empty","conflicts":[]}
```

요약이 실패한 경우에도 아래처럼 개수와 겹침 칸은 받을 수 있어요. 같은 범위를 다시 조회하면 요약을 다시 시도해요.

```json
{"read_at":null,"post_count":2,"summary":[],"status":"summary_failed","conflicts":[]}
```

### 3.55 [제안] 통학버스 — API 108~112

동승 선생님이 운행을 시작해 위치를 보내면 보호자는 우리 정류장까지 남은 정류장과 도착 예정을 봐요. 5분 안에 도착할 것으로 계산되면 한 번 알리고, 선생님이 운행을 끝내면 그 운행의 위치 기록을 모두 지워요. 시연에는 가상 노선과 가상 좌표만 써요.

- 해당 방향의 모든 정류장 도착이 찍히면 마지막 정류장에서 자동으로 운행을 끝내고 위치 기록을 모두 지워요.
- 마지막 위치 수신(아직 없으면 운행 시작)부터 10분이 지나면 조회·위치 전송 때, DB에서는 1분 주기로도 운행을 끝내고 위치 기록을 모두 지워요.
- 노선 시간표(DB `bus_schedules`)가 켜져 있으면 정한 요일·시각에 1분 주기 일꾼이 그 노선의 모의 운행을 저절로 시작해요. 선생님이 [운행 시작]을 누르지 않아도 돼요. 시간표 하나는 하루 한 번만 뜨고(일꾼이 둘이어도 하나), 휴원일(`HOLIDAYS`와 그 원 선생님이 원 일정에서 확인한 쉬는 날·방학)·시간표에 없는 요일·꺼진 시간표는 뜨지 않아요. 운행 전 보호자 화면이 고르는 다음 운행도 이 쉬는 날을 건너뛰어요. 그 노선이 이미 운행 중이거나, 같은 노선·방향으로 오늘 이미 시작한 운행(끝난 것 포함)이 있으면 새로 만들지 않아요. 출발 시각부터 10분 안에만 띄워서, 서버가 꺼져 있다 늦게 켜져도 지난 운행을 몰아서 띄우지 않아요(10분 = 위치가 없으면 끝내는 시간과 같은 길이라, 늦게 띄웠다가 바로 끝나는 운행이 없어요). 시연 원은 평일 등원 08:20·하원 16:50이에요.
- 저절로 시작한 운행은 1분마다 출발 뒤 지난 시간으로 정류장 사이 직선 위의 자리를 계산해 110과 같은 위치 받기 처리에 넣어요(18km/h, 쉬지 않음). 도착 표시·5분 전 알림·마지막 정류장 종료가 선생님 위치와 같은 길이에요. 주기가 빠져도 그사이 지난 정류장을 차례로 넣어 건너뛰지 않아요. 선생님이 직접 시작한 운행의 위치는 건드리지 않아요. 실제 GPS가 아닌 시연용 모의 운행이에요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 교직원 운행 입력과 보호자의 우리 정류장 도착 안내예요(FR-25). |
| ② 요청 헤더 | 모두 `Authorization` 필수, `X-Request-ID` 권장. |
| ③ 경로·쿼리 | 108 GET `/api/v1/bus/routes`, 109 POST `/api/v1/bus/routes/{route_id}/runs`, 110 POST `/api/v1/bus/runs/{run_id}/positions`, 111 POST `.../end`, 112 GET `/api/v1/children/{child_id}/bus`. ID는 UUID, 쿼리는 없어요. |
| ④ 요청 본문 | 109는 `{direction:"inbound" 또는 "outbound"}`, 110은 `{latitude,longitude}`만 받아요. 시각은 서버가 정하며, 나머지는 본문이 없어요. |
| ⑤ 검증·권한 | 108·109는 같은 기관 교직원, 110·111은 운행을 연 교직원만 가능해요. 112는 현재 그 아이에 연결된 보호자만 가능하며, 같은 기관 남의 아이·교직원은 403, 다른 기관·없는 아이는 404예요. 위도 -90~90·경도 -180~180의 유한 숫자만 받아요. |
| ⑥ 정상 응답 | 108은 200 `{items:[{id,name,stops}]}`, 109는 201 `Run`, 110·111은 200 `Run`이에요. 112는 운행 중이면 `BusActive`(운행 순서대로 놓은 정류장 이름·시각과 줄 위 자리 `progress` 포함), 운행 중이 아니면 `{"running":false,"stops":[{name,mine}]}`로 정류장 이름과 우리 정류장만 줘요. 정류장은 시간표에서 가장 가까운 다음 운행의 노선·방향 순서이고(시간표가 없으면 등원 방향), 타는 노선이 없으면 빈 목록이에요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN, 404 NOT_FOUND, 409 INVALID_TRANSITION(노선 중복 운행·종료 뒤 위치 전송), 422 VALIDATION_FAILED(방향·좌표·ID·입력 외 칸). |
| ⑧ 실행 규칙 | 등원은 정류장 순서대로, 하원은 역순이에요. 순서상 다음 정류장의 50m 안에서 위치를 받으면 도착 시각을 남겨요. 마지막 위치부터 미방문 정류장을 따라 우리 정류장까지 하버사인 거리를 더하고 최근 최대 다섯 위치의 평균 속도로 나눈 뒤 남은 정류장마다 30초를 더해요. 표본 부족·1m/s 미만·100km/h 초과는 18km/h를 써요. 3분 넘게 위치가 없으면 stale이에요. 위치 수신 때 5분 이내이면 운행·아이 키로 중복을 막고 현재 활성 보호자 모두에게 `bus_arriving` 알림을 한 번 보내요. 운행 잠금 안에서 갱신하며, 종료 상태와 위치 전체 삭제는 한 트랜잭션이에요. 같은 종료 재호출은 최초 종료 시각을 유지해요. 정류장마다 도착 예정은 같은 계산을 앞 정류장부터 이어 더한 값이고 우리 정류장 값이 바깥 `estimated_arrival_at`이에요. `progress`는 도착한 마지막 정류장 번호(0부터)에 다음 정류장까지 두 정류장을 잇는 선 위로 간 몫을 더한 값이에요. 위치를 받을 때마다 큰 쪽만 남겨 뒤로 가지 않고, 다음 정류장 도착이 찍히기 전에는 0.99 몫을 넘지 않아요. |

| 필드 | 위치 | 타입·빈값 | 뜻 |
| --- | --- | --- | --- |
| stops[] | 교직원 노선 응답 | array | `{id,name,stop_order,latitude,longitude}`. 이 좌표는 가상 시연용이며 보호자 조회에는 없어요 |
| direction | 시작 입력·Run | inbound·outbound | 등원·하원 |
| id·route_id·status | Run | UUID·UUID·running/ended | 운행·노선·상태 |
| started_at·ended_at | Run | datetime / datetime 또는 null | 운행 시작·끝 |
| stop_arrivals | Run | object, 기본 {} | 정류장 UUID를 키로 한 도착 시각. 종료 뒤에도 요약에 남아요 |
| running.mine | 교직원 노선 응답 | boolean | 내가 직접 시작한 운행이면 true. 시간표로 저절로 뜬 운행은 누구에게나 false라 화면이 폰 위치를 섞어 보내지 않아요 |
| running | 보호자 응답 | boolean | false면 이 칸과 `stops[]`(`{name,mine}`)만 있어요 |
| remaining_stop_count | BusActive | integer | 우리 정류장까지 포함한 남은 정류장 수, 도착 뒤 0 |
| estimated_arrival_at·last_position_at | BusActive | datetime 또는 null | 도착 예정·마지막 위치 수신 시각. 위치가 아직 없으면 둘 다 null |
| status | BusActive | awaiting_position·running·arrived·stale | 첫 위치 대기·운행·우리 정류장 도착·수신 지연 |
| direction | BusActive | inbound·outbound | 등원·하원. 하원은 정류장 역순이에요 |
| stops[] | BusActive | array | 운행 순서대로 `{name, arrived_at, estimated_arrival_at, mine}`. 좌표·정류장 ID·다른 아이가 타는 곳은 없어요 |
| stops[].arrived_at | BusActive | datetime 또는 null | 그 정류장 도착 시각, 아직이면 null |
| stops[].estimated_arrival_at | BusActive | datetime 또는 null | 도착했으면 도착 시각, 아니면 도착 예정. 위치가 아직 없으면 null. `mine`인 정류장 값은 바깥 `estimated_arrival_at`과 같아요 |
| stops[].mine | BusActive | boolean | 우리 아이가 타고 내리는 정류장(하나) |
| progress | BusActive | number 또는 null | 정류장 번호(0부터)로 센 버스 자리. 1.4 = 둘째와 셋째 정류장 사이 40%. 뒤로 가지 않아요. 위치를 아직 못 받았으면 null |

운행 중 보호자 응답:

```json
{"running":true,"remaining_stop_count":2,"estimated_arrival_at":"2026-11-30T14:15:46+09:00","last_position_at":"2026-11-30T14:11:35+09:00","status":"running","direction":"inbound","progress":1.4,
 "stops":[{"name":"가상 정문(가상)","arrived_at":"2026-11-30T14:08:00+09:00","estimated_arrival_at":"2026-11-30T14:08:00+09:00","mine":false},
          {"name":"가상 공원(가상)","arrived_at":"2026-11-30T14:10:10+09:00","estimated_arrival_at":"2026-11-30T14:10:10+09:00","mine":false},
          {"name":"가상 회관(가상)","arrived_at":null,"estimated_arrival_at":"2026-11-30T14:13:40+09:00","mine":false},
          {"name":"가상 놀이터(가상)","arrived_at":null,"estimated_arrival_at":"2026-11-30T14:15:46+09:00","mine":true}]}
```

`stale`이면 마지막 수신 기준 도착 예정을 유지하므로 화면에 수신 지연을 함께 표시해요. 첫 위치 대기(`awaiting_position`)면 도착 예정을 계산하지 않아요. 운행을 끝내면 보호자에게 좌표·과거 운행·정류장 기록을 돌려주지 않고 아래 응답만 줘요.

```json
{"running":false}
```

도착 알림 제목은 `우리 정류장에 버스가 5분 안에 도착해요`예요. 알림 목록(3.11)에서 받고, 이력에는 `detail.run_id`를 남겨요. 별도 지도 길찾기 API를 부르지 않는 이유는 가상 시연에 필요한 코드 계산만 하기 위해서예요. 직선 거리·고정 정차 시간이므로 실제 도로·신호·교통을 반영하지 않아요. 보호자 웹 두 화면은 같은 조회 간격 함수로 운행 중 10초, 미운행·최초 조회 전 30초마다 확인한다. 서버 조회는 캐시 없이 현재 운행을 읽으며 조회 때도 자동 종료를 검사한다. 시간표 모의 운행의 위치 갱신은 기존 일꾼의 60초 주기를 따른다. 화면은 1분 사이 버스를 매끄럽게 그리려고 `progress`·`last_position_at`·다음 정류장 예정 시각으로 지금 자리를 짐작해요(웹 `busProgressNow`). 예정 시각을 넘겨도 도착이 찍히기 전에는 다음 정류장을 넘지 않아요. `tools/simulate_bus.py`는 로컬 API에 고정 경로 점을 보내고 종료하는 수동 도구예요. 상시 모의 운행은 위 시간표가 해요.


### 3.56 [제안] 휴대폰 확인과 계정 만들기 — API 113~115

휴대폰을 확인한 사람이 계정을 만들어요. 원·역할을 아직 고르지 않은 단계라 소속 토큰은 주지 않아요. 원장은 다음 절에서 원을 열고, 선생님·보호자는 초대 코드로 들어가요. 아래 새 경로는 모두 모의·DB 두 저장소에 구현돼 있어요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `POST /auth/phone/start` → `/auth/phone/verify` → `/auth/signup`으로 번호 확인과 계정 생성을 이어가요. 경로 앞에는 `/api/v1`을 붙여요. |
| ② 요청 헤더 | `Content-Type: application/json`, `X-Request-ID` 권장. Bearer 없이 호출하고, 가입은 본문의 번호 확인 토큰을 검사해요. |
| ③ 경로·쿼리 | 없음. |
| ④ 요청 본문 | start는 `{phone}`, verify는 `{phone,code}`, signup은 `{phone_token,display_name,password?,kakao_link_token?}`예요. 아래 제약을 따라요. |
| ⑤ 검증·권한 | 010 번호만 받아 공백·괄호·하이픈을 없애요. 비밀번호가 없으면 유효한 카카오 연결 토큰이 필수예요. 번호·카카오가 활성 계정에 이미 있으면 거절해요. |
| ⑥ 정상 응답 | start 202 `{dev_code}`(mock만), verify 200 `{phone_token}`, signup 201 `{account_token,account:{id,phone,display_name},memberships:[],pending_invites}`예요. pending_invites는 그 번호의 유효한 미사용·미취소 초대 개수예요. |
| ⑦ 오류 응답 | 422 `VALIDATION_FAILED`·`CODE_INVALID`·`CODE_EXPIRED`, 429 `RATE_LIMITED`(발급)·`LOCKED`(오답 5회), 401 `UNAUTHENTICATED`(번호·연결 토큰), 409 `PHONE_TAKEN`·`KAKAO_TAKEN`이에요. |
| ⑧ 실행 규칙 | 코드 6자리·5분, 번호별 시간당 발급 5회예요. 재발급은 이전 코드를 만료시켜요. 최근 미사용 번호 확인 건을 검사하고 오답 횟수도 저장해요. 코드 원문은 서버 키로 해시하고 비밀번호는 기존 argon2를 써요. 번호·카카오 연결 토큰은 15분, 계정 토큰은 1시간이에요. |

| 필드 | 타입·필수 | 제약·설명 |
| --- | --- | --- |
| `phone` | string·필수 | 입력 start 1~40자, 정규화 뒤 `010`으로 시작하는 11자리 |
| `code` | string·필수 | 번호 확인은 숫자 6자리 |
| `phone_token` | string·필수 | 최대 4096자, `kind=phone` |
| `display_name` | string·필수 | 앞뒤 공백을 뺀 1~100자, 공백만 불가 |
| `password` | string·선택 | 있으면 8~128자, 카카오 연결 토큰이 없으면 필수 |
| `kakao_link_token` | string·선택 | 최대 4096자, `kind=kakao_link`(3.63) |

시연 번호는 가상 값 `01000000001`을 써요. start 응답의 dev_code를 verify에 보내고, 받은 phone_token으로 가입해요. 실제 문자 제공자는 아직 구현하지 않아 `SMS_PROVIDER=mock`만 지원해요.

### 3.57 [제안] 내 소속 바꾸기 — API 116

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `POST /auth/switch`로 같은 사람이 다른 원·역할로 들어가요. |
| ② 요청 헤더 | JSON·Bearer 계정 토큰 또는 계정과 연결된 소속 토큰, 추적 ID 권장. |
| ③ 경로·쿼리 | 없음. |
| ④ 요청 본문 | `{user_id}`. 내 소속의 UUID이며 계정 ID가 아니에요. |
| ⑤ 검증·권한 | 같은 계정의 활성 소속만 골라요. 시연 소속은 계정이 없어 이 경로를 쓸 수 없어요. |
| ⑥ 정상 응답 | 200. 로그인과 같은 `LoginOut`(3.8): 선택한 `access_token,user,children`과 `account_token,account,memberships,token_type,refresh_token,refresh_expires_at`이에요. |
| ⑦ 오류 응답 | 401 `UNAUTHENTICATED`, 404 `NOT_FOUND`(남의·비활성 소속), 422 `VALIDATION_FAILED`예요. |
| ⑧ 실행 규칙 | `users.last_used_at`을 저장해 다음 휴대폰·카카오 로그인에서 먼저 골라요. 목록은 최근 사용 내림차순·UUID 순이고, 사용 기록이 없으면 첫 소속이에요. 동의는 소속마다 기존 API(3.31)로 받아요. |

### 3.58 [제안] 원 명단 찾기와 원장 확인 — API 117~118

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `GET /directory/orgs`로 원을 고르고 `POST /signup/director`로 사업자를 확인해 원을 열어요. |
| ② 요청 헤더 | 검색은 계정 또는 계정과 연결된 소속 Bearer, 개설은 계정 Bearer만 받아요. POST는 JSON이에요. |
| ③ 경로·쿼리 | 검색 `q`·`region`은 각 최대 100자·기본 빈 문자열, `limit`은 1~20·기본 20이에요. 이름·지역 부분 일치로 검색해 이름·UUID 순 최대 20곳을 줘요. |
| ④ 요청 본문 | 개설 `{directory_id:UUID,business_no:string,opened_on:date,representative_name:string}`. 번호는 숫자 10자리 또는 `000-00-00000`, 날짜는 YYYY-MM-DD, 대표자는 공백 제외 1~100자예요. |
| ⑤ 검증·권한 | 명단의 미개설 원만 열어요. mock은 가상 명단의 사업자 값만 통과해요. nts는 명단 이름도 상호로 보내 진위 `valid=01`과 계속사업자 `b_stt_cd=01`을 모두 확인해요. |
| ⑥ 정상 응답 | 검색 200 `{items:[{id,name,kind,address,region,claimed}]}`. kind는 private_kindergarten·public_kindergarten·daycare, address·region은 null 가능해요. 개설 201은 새 원장 소속을 고른 로그인 응답이에요. |
| ⑦ 오류 응답 | 401 `UNAUTHENTICATED`, 404 `NOT_FOUND`, 409 `ORG_ALREADY_CLAIMED`, 422 `VALIDATION_FAILED`·`BUSINESS_NOT_VERIFIED`, 503 `VERIFIER_UNAVAILABLE`예요. |
| ⑧ 실행 규칙 | 외부 확인은 잠금 밖에서 10초 제한으로 호출하고, 저장 직전 계정·명단을 잠가 활성 계정과 선점을 다시 확인해요. 명단의 이름·종류·지역을 원에 복사하고 virtual 출처만 가상 원으로 만들어요. 원·원장 소속(title=원장)·director_verified 이력을 함께 저장해요. |

### 3.59 [제안] 반·담임·원아 명단 준비 — API 119~123

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 원장이 반·담임을 준비하고, 원장·담임이 원아 이름·생년월일을 등록해 보호자 초대에 써요. |
| ② 요청 헤더 | 소속 Bearer 필수, 쓰기 본문은 JSON이에요. 계정 토큰만으로는 업무 API를 쓸 수 없어요. |
| ③ 경로·쿼리 | `POST /classrooms`, `PUT·DELETE /classrooms/{classroom_id}/staff/{user_id}`, `POST /children`, `PATCH /children/{child_id}`. 경로 ID는 UUID예요. |
| ④ 요청 본문 | 반 `{name,age_group,school_year}`, 배정 `{is_homeroom:boolean}`, 원아 등록 `{classroom_id,display_name,birth_date}`. 해제는 본문 없고, 원아 수정은 등록의 세 칸 중 하나 이상이에요. |
| ⑤ 검증·권한 | 반·배정은 원장만, 원아는 원장 전체·현재 담임 자기 반만 가능해요. 배정 대상은 같은 원의 활성 teacher예요. 반 옮기기는 원장만, 대상 반도 같은 원이어야 해요. |
| ⑥ 정상 응답 | 반 201 `{classroom:{id,name,age_group,school_year}}`, 배정 200 `{staff:{classroom_id,user_id,is_homeroom}}`, 해제 204, 원아 등록 201·수정 200 `{child:{id,classroom_id,display_name,birth_date}}`예요. |
| ⑦ 오류 응답 | 401 `UNAUTHENTICATED`, 403 `FORBIDDEN_ROLE`, 404 `NOT_FOUND`(원·반·사람 범위), 409 `CLASSROOM_EXISTS`, 422 `VALIDATION_FAILED`예요. |
| ⑧ 실행 규칙 | 같은 원·학년도의 같은 반 이름은 중복 불가예요. 배정은 기존 행을 갱신하며 기간 제한을 비워 현재 배정으로 만들어요. 원아 수정은 행 잠금 아래 처리해요. classroom_created·classroom_staff_assigned·child_registered·child_updated 이력을 같은 트랜잭션에 남겨요. |

| 필드 | 타입·필수 | 제약 |
| --- | --- | --- |
| 반 `name`·원아 `display_name` | string·등록 필수 | 공백 제거 뒤 1~100자 |
| `age_group` | integer 또는 null·필수 | 3~5, 미지정이면 null을 보내요 |
| `school_year` | integer·필수 | 1900~2200 |
| `classroom_id` | UUID·등록 필수 | 같은 원의 권한 있는 반 |
| `birth_date` | date·등록 필수 | YYYY-MM-DD, KST 오늘 이하. 과거 시드 응답은 null 가능 |
| 원아 PATCH | object·필수 | 최소 한 칸, null·알 수 없는 칸 불가 |

**원 대표 전화번호(API 173).** `PUT /organization/phone`에 `{phone}`을 보내면 저장하고 같은 모양으로 200을 돌려줘요. 원장만 쓸 수 있고(403 `FORBIDDEN_ROLE`), `0`으로 시작하는 일반 번호나 `1588-0000` 같은 대표번호가 아니면 422 `VALIDATION_FAILED`예요. `null`이면 지워요. 그 원의 모든 사람이 `GET /me`의 `org_phone`(string 또는 null)으로 받아요. 자료에서 번호를 읽어 채우지 않아요.

### 3.60 [제안] 초대 만들기·보기·취소 — API 124~126

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `POST·GET /invites`, `DELETE /invites/{invite_id}`로 초대를 만들고 관리해요. |
| ② 요청 헤더 | 교직원 소속 Bearer, POST는 JSON이에요. |
| ③ 경로·쿼리 | 취소의 invite_id는 UUID, 쿼리는 없어요. |
| ④ 요청 본문 | `{kind,phone,child_id?,relation?}`. kind=teacher이면 번호만, guardian이면 아이 UUID와 관계(mother·father·grandparent·other)를 함께 넣어요. phone은 최대 32자 입력을 010 11자리로 정규화해요. 알 수 없는 칸은 거절해요. |
| ⑤ 검증·권한 | 선생님 초대는 원장만, 보호자 초대는 원장 또는 그 아이 반의 현재 담임이에요. 목록·취소는 만든 사람 또는 같은 원 원장이에요. |
| ⑥ 정상 응답 | 생성 201 `{invite,dev_code}`(코드는 mock만), 목록 200 `{items:[invite]}`, 취소 204예요. invite는 `id,kind,phone,child_id,relation,created_by,expires_at,used_at,revoked_at,created_at`이고 아이·관계·사용/취소 시각은 null 가능해요. 생성·목록 모두 이 키를 생략하지 않고 값이 없으면 null로 내려요. dev_code는 mock일 때만 코드가 있고 그 외에는 null이에요. 해시와 코드 원문은 목록에 없어요. |
| ⑦ 오류 응답 | 401 `UNAUTHENTICATED`, 403 `FORBIDDEN_ROLE`, 404 `NOT_FOUND`, 409 `INVITE_USED`(사용한 초대 취소), 422 `VALIDATION_FAILED`예요. |
| ⑧ 실행 규칙 | 코드 문자는 `23456789ABCDEFGHJKLMNPQRSTUVWXYZ`, 길이 8·7일이에요. 같은 번호·kind·아이의 살아 있는 초대는 재발급 때 취소하고 이력을 남겨요. 목록은 생성 시각·UUID 내림차순이며 만료·사용·취소 건도 보여요. 이미 취소한 건의 재취소는 204예요. 원문 대신 서버 키 해시만 저장해요. |

### 3.61 [제안] 초대로 원에 들어오기 — API 127

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `POST /signup/join`으로 선생님은 바로 들어가고, 보호자는 아이 연결을 요청해요. |
| ② 요청 헤더 | 계정 Bearer만, JSON이에요. 소속 토큰은 거절해요. |
| ③ 경로·쿼리 | 없음. |
| ④ 요청 본문 | `{code:string,child_birth_date?:date}`. 위 초대 문자 집합의 정확히 8자리, 보호자는 아이 생년월일(YYYY-MM-DD)이 필요해요. |
| ⑤ 검증·권한 | 초대가 유효·미사용·미취소이며 계정 번호와 같아야 해요. 보호자는 저장된 아이 생년월일과 맞아야 해요. |
| ⑥ 정상 응답 | 선생님 201은 새 소속을 고른 로그인 응답이에요. 보호자 202 `{join_request:{id,invite_id,child_id,child_name,classroom_id,display_name,relation,status,created_at,decided_by,decided_at}}`이고 status=pending·결정 두 칸=null이에요. display_name은 가입한 보호자 이름이에요. |
| ⑦ 오류 응답 | 401 `UNAUTHENTICATED`, 403 `INVITE_PHONE_MISMATCH`, 409 `JOIN_ALREADY_REQUESTED`, 422 `VALIDATION_FAILED`·`INVITE_INVALID`·`BIRTH_DATE_MISMATCH`, 429 `RATE_LIMITED`예요. |
| ⑧ 실행 규칙 | 계정당 1시간 내 확인 실패 10회면 제한해요. 10번째도 429이며 실패 시각을 영속화해요. 선생님 소속은 같은 계정·원·역할을 재사용하고 초대를 사용 처리해요. 보호자는 아직 소속·아이 관계를 만들지 않으며 현재 담임들에게, 없으면 활성 원장들에게 join_requested 알림을 남겨요. |

### 3.62 [제안] 보호자 연결 승인·거절 — API 128~130

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `GET /join-requests`, `POST /join-requests/{request_id}/approve`·`/reject`로 보호자를 아이와 연결해요. |
| ② 요청 헤더 | 원장·담임 소속 Bearer예요. |
| ③ 경로·쿼리 | request_id는 UUID, 쿼리는 없어요. |
| ④ 요청 본문 | 없음. |
| ⑤ 검증·권한 | 원장은 그 원 전체, 담임은 현재 자기 반 아이만 처리해요. 승인은 계정이 활성이고 번호가 초대와 같으며 초대가 계속 유효해야 해요. |
| ⑥ 정상 응답 | 목록 200 `{items:[join_request]}`(pending만, 생성·UUID 오름차순), 결정 200 `{join_request}`. 객체는 3.61과 같고 status=approved 또는 rejected, decided_by·decided_at이 채워져요. 보호자 토큰을 대신 발급하지 않아요. |
| ⑦ 오류 응답 | 401 `UNAUTHENTICATED`, 403 `FORBIDDEN_ROLE`, 404 `NOT_FOUND`, 409 `JOIN_ALREADY_DECIDED`·`INVITE_INVALID`·`ACCOUNT_INACTIVE`, 422 `VALIDATION_FAILED`예요. |
| ⑧ 실행 규칙 | 계정·초대·아이·요청을 잠가 중복 결정을 막아요. 승인 때 parent 소속을 만들거나 재사용하고 child_guardians 관계·초대 사용·join_approved 이력을 함께 저장해요. 거절은 요청을 rejected로 닫고 join_rejected를 남겨요. 거절한 초대의 재신청은 409라 새 초대가 필요해요. |

### 3.63 [제안] 카카오 로그인·연결·해제 — API 131~134

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `GET /auth/kakao/authorize-url` → `POST /auth/kakao`로 로그인하고, `POST·DELETE /me/kakao`로 기존 계정의 연결을 관리해요. |
| ② 요청 헤더 | 인가·로그인은 Bearer 없이, 연결·해제는 계정 또는 계정과 연결된 소속 Bearer예요. POST는 JSON이에요. |
| ③ 경로·쿼리 | authorize-url의 redirect_uri는 필수·1~2048자예요. 설정 허용 목록과 정확히 같아야 해요. |
| ④ 요청 본문 | 로그인 `{code,redirect_uri,state}`, 연결 `{kakao_link_token}`, 해제는 없음. code·state·연결 토큰은 1~4096자, redirect_uri는 1~2048자예요. |
| ⑤ 검증·권한 | 서명한 state의 만료·종류·콜백 일치를 확인해요. 연결은 다른 계정에 같은 카카오가 없어야 하고, 해제는 계정 비밀번호가 있어야 해요. |
| ⑥ 정상 응답 | 인가 주소 200 `{authorize_url,state}`. 로그인은 연결 계정이면 3.8의 200 LoginOut, 처음이면 200 `{linked:false,kakao_link_token,nickname}`예요. 연결·해제는 204예요. |
| ⑦ 오류 응답 | 401 `UNAUTHENTICATED`·`KAKAO_AUTH_FAILED`, 409 `KAKAO_TAKEN`·`PASSWORD_REQUIRED`, 422 `VALIDATION_FAILED`(콜백 포함), 503 `KAKAO_UNAVAILABLE`예요. |
| ⑧ 실행 규칙 | state는 콜백·임의값을 담아 10분 서명해요. kakao 제공자는 인가 코드 교환 뒤 회원번호·닉네임을 읽으며 각 HTTP 제한은 10초예요. mock은 `mock:<가상 ID>:<닉네임>`을 읽고 외부를 부르지 않아요. 처음 받은 연결 토큰은 15분이며 번호 확인 가입 또는 기존 계정 연결에만 써요. |

### 3.64 [제안] 모든 소속에서 탈퇴 — API 135

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `DELETE /me`로 계정을 닫고 모든 원·역할의 소속과 보호자 연결을 끊어요. |
| ② 요청 헤더 | 계정 또는 계정과 연결된 소속 Bearer, 본문이 있으면 JSON이에요. |
| ③ 경로·쿼리 | 없음. |
| ④ 요청 본문 | `{password?:string}`. 비밀번호가 있는 계정은 꼭 보내야 하고(1~128자·계정 비밀번호와 같아야 함), 카카오로만 가입한 계정은 생략해요. |
| ⑤ 검증·권한 | 어느 원에서든 이 계정이 유일한 활성 원장이면 전부 거절해요. 계정 없는 시연 소속도 거절해요. |
| ⑥ 정상 응답 | 204, 본문 없음. 이전 계정·소속 토큰으로는 다시 접근할 수 없어요. |
| ⑦ 오류 응답 | 401 `UNAUTHENTICATED`(토큰·틀린 비밀번호), 409 `LAST_DIRECTOR`·`DEMO_ACCOUNT`, 422 `PASSWORD_REQUIRED`(비밀번호 있는 계정이 안 보냄)·`VALIDATION_FAILED`예요. |
| ⑧ 실행 규칙 | 계정·원·사진 잠금 아래 모든 소속 비활성·token_version 증가, 보호자 관계·소속 동의·대기 연결 요청·번호 확인 기록 삭제, 미사용 관련 초대 취소를 함께 저장해요. 모든 소속이 쓴 피드 글은 삭제 표시와 feed_post_deleted(reason=withdrawn) 이력을 남기고, 글 사진·그 사진의 얼굴/학습 자료·아이 표시·본인 댓글·좋아요·요청한 성장 영상을 지우며 파일은 커밋 뒤 삭제해요. 모든 소속의 기억(memories)은 내용을 비워 삭제 표시하고, 내 응대 규칙(memory_rules)은 지우며, 규칙 제안 카드에 적힌 규칙 글도 비워요. 반 원본 사진(class_photos)·원아 명단·알림장·문의 기록은 원의 기록이라 유지해요. 현재 판 child_face 동의가 있는 활성 보호자가 더 없는 아이는 퇴소 작업의 얼굴 정리 함수로 얼굴·학습 자료를 지워요. 계정은 phone·password_hash·kakao_id·확인 시각을 비우고 이름을 '탈퇴한 사용자'로, is_active=false·deleted_at을 채우며 계정 판도 올려요. 소속별 member_withdrawn 이력을 남겨요. 실패 시 DB·mock 변경은 모두 되돌리고 파일은 보존해요. |

### 3.65 알림장 활동 글 제안 — API 136

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 선생님이 고른 오늘 또는 지난날 사진을 활동 단위로 묶어 알림장 글 후보를 받아요(Y-183·FR-10·FR-15). `POST /api/v1/classrooms/{classroom_id}/note-activities/suggest`예요. |
| ② 요청 헤더 | `Authorization: Bearer <소속 토큰>` 필수, `X-Request-ID` 권장, `Content-Type: application/json`이에요. |
| ③ 경로·쿼리 | classroom_id는 같은 원의 반 UUID예요. 쿼리는 없어요. |
| ④ 요청 본문 | `{note_date,photo_ids,teacher_text?}`. 사진은 중복 없는 1~10개 UUID, 날짜는 한국 날짜 오늘 또는 지난날, 선생님 메모는 최대 1,000자예요. 정의하지 않은 칸은 거절해요. |
| ⑤ 검증·권한 | 오늘 유효한 classroom_staff의 is_homeroom 담임 또는 같은 원 원장만 가능해요. 다른 반 교사·학부모는 403, 다른 원/없는 반은 404예요. 역할·기관·반 검사 뒤 사진 조회·파일 읽기·모델 호출 전에 현재 판의 필수 동의를 확인하며, 미완료면 403 CONSENT_REQUIRED예요(mock·DB 공통). 사진은 그 원·반·note_date(taken_on)의 ready·published만 허용해요. |
| 사진 속 아이 확인 | 얼굴마다 아이가 정해져 있어야 하고, 아이마다 보호자 한 명 이상이 현재 판의 AI 처리와 자녀 개인정보 처리에 모두 동의해야 해요. 하루 마감과 같은 `photo_send_check`로 현재 반 명부·얼굴 기준·동의·교사 확인을 대조해요. 조건에 맞지 않는 사진만 빼고 나머지로 찾아요. 얼굴이 하나도 없으면 담당 교사가 ‘아이 없음’을 확인해야 보낼 수 있어요. |
| ⑥ 정상 응답 | 200 `{activities:[{candidate_id,title,text,photo_ids,cover_photo_id,sources,confirmed,check_note}],unused_photo_ids,skipped_photos:[{photo_id,reason}],skipped_photo_count}`예요. 보낼 사진이 있으면 후보는 1~6개예요. 전부 제외되면 AI를 부르지 않고 200과 빈 activities와 요청 사진 전체의 unused_photo_ids, 제외 수·사유를 돌려줘요. 후보 수는 그날 한 활동 수와 같아요. 한 가지만 했으면 하나예요. 같은 활동의 다른 장면은 한 후보로 묶고, 7개 이상이면 앞 6개만 써요. mock은 적은 글로 하나, 글이 없으면 고른 사진 전체로 하나를 만들어요. |
| ⑦ 오류 응답 | 토큰 오류 401 UNAUTHENTICATED, 역할 밖 403 FORBIDDEN_ROLE, 필수 동의 미완료 403 CONSENT_REQUIRED, 다른 원/없는 반 404 NOT_FOUND, 선택 기능 스위치(`OPTIONAL_FEATURES=false`)가 꺼져 있어도 404 NOT_FOUND, 날짜·중복·장수·사진 범위/상태 오류 422 VALIDATION_FAILED, 제공자 실패 503 AI_UNAVAILABLE("지금은 활동 글을 제안하지 못해요. 직접 적어 주세요.")예요. 사진 조건 실패는 details.photo_id로 어떤 사진인지 알려요. |
| ⑧ 실행 규칙 | 동기 호출이에요. 기본 mock은 메모로 결정적인 후보를 만들며 외부 호출이 없어요. openai는 메모리에서 긴 변 1024px 이하로 줄이고 EXIF·위치 등 메타데이터를 뺀 JPEG 사본과 가린 메모·관찰 본문을 보내요. 원본은 읽기만 하고 사본은 저장하지 않아요. 보낼 사진이 있을 때 모델 키 없음·30초 초과·깨진 JSON/응답·모델 후보 0개는 503이며 자동 재시도하지 않아요. 성공 때 note_activities_suggested 이력에 전송 가능한 photo_count·activity_count·provider만 남겨요. 전부 제외되면 수는 0·0, provider는 none이에요. |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `classroom_id` | 경로 | UUID | 필수 | 불가 | 같은 원·권한 있는 반 | 다른 원은 404 |
| `note_date` | 본문 | date | 필수 | 불가 | YYYY-MM-DD, KST 오늘 또는 지난날 | 사진 taken_on·관찰 기록 note_date와 일치 |
| `photo_ids` | 본문 | UUID[] | 필수 | 불가 | 1~10개·중복 없음 | ready 또는 published, blurry·processing·removed 불가 |
| `teacher_text` | 본문 | string 또는 null | 선택 | 생략·null·빈 문자열 가능 | 최대 1,000자 | 관찰 기록과 함께 아이 이름·민감정보를 가려 보냄 |
| `activities[].candidate_id` | 응답 | UUID | 항상 | 불가 | 서버가 응답마다 새로 부여 | 같은 목록의 선택·수정·기기 임시 저장은 이 번호로만 이어요. 제목은 식별에 쓰지 않아요. 새로 찾은 후보에는 옛 수정을 덮지 않고 다시 골라요. 초안 요청·저장 본문·학부모 글에는 넣지 않아요. |
| `activities[].title`·`text` | 응답 | string | 항상 | 공백뿐인 글 불가 | 제목 1~50자·글 1~500자 | 활동 단위의 후보 |
| `activities[].photo_ids` | 응답 | UUID[] | 항상 | 빈 목록 가능 | 요청 사진에 포함된 ID만, 중복 제거 | 요청 밖 ID는 버림 |
| `activities[].cover_photo_id` | 응답 | UUID 또는 null | 항상 | null 가능 | 해당 후보 photo_ids 안의 ID만 | 범위 밖이면 null |
| `activities[].sources` | 응답 | string[] | 항상 | 빈 목록 가능 | teacher_text·daily_record·photo | 실제 입력 근거가 없는 출처는 제외 |
| `activities[].confirmed` | 응답 | boolean | 항상 | 불가 | 사진만 근거면 항상 false | 선생님이 확인한 뒤 초안에 true·sources의 teacher를 보냄 |
| `activities[].check_note` | 응답 | string 또는 null | 항상 | null 가능 | 1~200자. confirmed=false면 항상 글이 있고 true면 null | 선생님만 보는 확인 안내. `text`는 학부모 알림장에 그대로 가는 문장이라 선생님에게 하는 말은 이 칸에 둠. 모델이 비우면 기본 안내를 채움. 초안(3.19)에는 보내지 않아도 되고 보내도 저장하지 않음 |
| `skipped_photos`·`skipped_photo_count` | 응답 | {photo_id:UUID,reason:string}[]·integer | 항상 | 빈 목록·0 가능 | 동의·교사 확인에서 빠진 사진과 기존 검사 사유 문구 | 목록 길이가 제외 수예요 |
| `unused_photo_ids` | 응답 | UUID[] | 항상 | 빈 목록 가능 | 요청 사진 중 채택된 후보 어디에도 없는 사진 | 제외된 사진과 7번째 이후 후보만 쓰던 사진도 미사용으로 계산 |

관찰 기록은 그날 그 반의 삭제하지 않은 daily_records 본문만 모아요. 기존 아이 이름·민감정보 가림을 재사용해요. 프롬프트는 사람을 알아보거나 이름·나이·감정을 단정하지 말고 사진·메모·기록에 근거해 활동별로 묶도록 지시해요. 메모·관찰 기록에 없는 활동은 confirmed=false로 제안하고 선생님이 확인해야 초안을 만들 수 있어요. 얼굴 찾기는 기존 서버 엔진이 맡아요.

`PHOTO_ACTIVITY_PROVIDER`는 mock(기본) 또는 openai예요. openai 모델은 LLM_MODEL_PHOTO, 비면 LLM_MODEL_DEFAULT예요. LangSmith에는 기능 이름만 남기고 이미지·본문·응답은 남기지 않아요. 30초가 지나면 API 대기는 끝나지만 이미 실행 중인 SDK 호출까지 강제 종료하지는 않아요. 실제 모델 호출 검증은 이 작업 범위에 넣지 않아요.

```http
POST /api/v1/classrooms/00000000-0000-4000-8000-000000000101/note-activities/suggest
Authorization: Bearer <담임 소속 토큰>
Content-Type: application/json

{"note_date":"2026-12-01","photo_ids":["00000000-0000-4000-8000-000000000f10"],"teacher_text":"[TEST] 블록으로 탑을 쌓았어요."}
```

같은 날짜 관찰 기록이 없는 mock 예시예요. 사진에만 근거한 후보는 확인을 요구해요.

```json
{"activities":[
  {"title":"선생님이 남긴 활동","text":"[TEST] 블록으로 탑을 쌓았어요.","photo_ids":["00000000-0000-4000-8000-000000000f10"],"cover_photo_id":"00000000-0000-4000-8000-000000000f10","sources":["teacher_text"],"confirmed":true,"check_note":null},
  {"title":"함께한 활동 기록","text":"오늘 반에서 함께 활동했어요.","photo_ids":["00000000-0000-4000-8000-000000000f10"],"cover_photo_id":"00000000-0000-4000-8000-000000000f10","sources":["photo"],"confirmed":false,"check_note":"사진에서 짐작한 활동이에요. 맞는지 확인해 주세요."},
  {"title":"활동 돌아보기","text":"오늘 반에서 함께 활동했어요.","photo_ids":["00000000-0000-4000-8000-000000000f10"],"cover_photo_id":"00000000-0000-4000-8000-000000000f10","sources":["photo"],"confirmed":false,"check_note":"사진에서 짐작한 활동이에요. 맞는지 확인해 주세요."}
],"unused_photo_ids":[],"skipped_photos":[],"skipped_photo_count":0}
```

각 후보는 위 응답 칸을 가지며, 화면은 확인한 후보를 다음 모양으로 3.19의 초안에 넣어요. supplies는 준비물이 없을 때도 빈 문자열을 보내요.

```json
{"classroom_id":"00000000-0000-4000-8000-000000000101","note_date":"2026-12-01","supplies":"","activity_items":[{"title":"[TEST] 블록 놀이","text":"블록으로 탑을 쌓았어요.","sources":["teacher_text","teacher"],"confirmed":true,"cover_photo_id":"00000000-0000-4000-8000-000000000f10","photo_ids":["00000000-0000-4000-8000-000000000f10"]}]}
```

### 3.66 [제안] 로그인 유지 — API 137

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | `POST /api/v1/auth/refresh`로 로그인 상태를 유지해요(Y-204). |
| ② 요청 헤더 | `Content-Type: application/json`. Authorization은 필요 없어요. |
| ③ 경로·쿼리 | 없음. |
| ④ 요청 본문 | `{refresh_token:string}`. 1~4096자예요. |
| ⑤ 검증·권한 | 서명·만료·kind=refresh와 계정·소속의 존재·활성·토큰 판을 다시 확인하고, 선택한 소속이 그 계정 것인지도 확인해요. |
| ⑥ 정상 응답 | 200. 3.8의 LoginOut과 같으며 출입·계정 토큰과 새 재발급 토큰·만료 시각을 돌려줘요. 시연 아이디는 계정 필드가 null이고, 소속 없는 계정은 access_token·user가 null이에요. |
| ⑦ 오류 응답 | 만료·다른 토큰 종류·사라진 계정/소속·비활성·토큰 판/소유 불일치는 401 UNAUTHENTICATED, 본문 형식 오류는 422 VALIDATION_FAILED예요. |
| ⑧ 실행 규칙 | 재발급할 때부터 JWT_REFRESH_TTL_DAYS(기본 30일)를 다시 세요. 휴대폰·카카오 계정은 account_id·account_ver, 선택 소속은 sub·ver를 담고, 시연 아이디는 sub·ver만 담아요. 공통으로 kind·iat·exp와 토큰 번호 jti·로그인 묶음 fam을 넣어요(응답 모양은 그대로예요). 소속 전환 뒤 받은 토큰은 그 소속으로 복원해요. **회전**: 쓴 토큰은 `refresh_tokens`에 쓴 시각을 남기고 같은 묶음의 새 토큰으로 바꿔요. 같은 토큰이 60초 안에 다시 오거나(응답이 끊김·탭 두 개) 이어받은 토큰이 아직 안 쓰였으면 같은 번호의 새 토큰을 다시 내줘요. 이어받은 토큰이 이미 쓰였는데 60초가 지나 옛 토큰이 오면 그 묶음 전체를 끊고(접속 이력 result=refresh_reuse) 401이에요. 번호 없는 옛 토큰은 첫 한 번을 받아 줘요. |

### 3.67 [제안] 교직원 검토함 — API 139·140

검토 목록에서 미해제 보류는 `hold_codes[]`에, 요청이 있으면 현재 위험 등급은 `risk_level`에 담아요. 없으면 생략해요. 공개할 설명은 가린 reason_note만 사용해요. 동작은 allowed_actions를 따라요. `can_resolve_in_inbox`가 true면 받은함의 그 글에서 답장이나 위험 정하기로 끝낼 수 있어요. 같은 카드에 이어진 모든 배정의 풀리지 않은 보류와 지금 담당·카드 상태를 봐요(근거 부족은 고쳐 보내기, 위험 판단은 문의·민원의 다시 정하기). `confirm_resolves`가 true면 confirm을 누르는 것으로 이 검토가 끝나요. 두 칸은 false면 생략해요.

AI 에이전트가 사람에게 확인을 청한 일을 담임·원장이 모아 보고, 확인하거나 다시 점검하게 하거나 후속 요청으로 넘긴다. 카드 승인·알림장 보내기·상담 확정 같은 최종 결정은 여기서 하지 않고 기존 화면에서 한다.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 139는 지금 확인할 검토 목록, 140은 검토 하나에 대한 결정이다(FR-09) |
| ② 요청 헤더 | 둘 다 Authorization 필수, X-Request-ID 권장. 140은 application/json이다 |
| ③ 경로·쿼리 | 139는 kind·classroom_id(선택)와 page(기본 1)·size(기본 20, 최대 100). 140의 id는 검토 UUID다 |
| ④ 요청 본문 | 140은 `{version, action}`이고 둘 다 필수다. 정의하지 않은 칸은 거절한다 |
| ⑤ 검증·권한 | 담임·원장만 쓴다. 담임은 지금 맡은 반의 검토만 본다. 원장 보고(director_report)는 원장에게만, 상담 준비·상담 기록 검토는 담당 담임 본인에게만 보인다. 담당이 정해진 검토는 그 사람만 결정한다. 담당이 없는 검토(unassigned)는 원장의 recheck만 받는다 |
| ⑥ 정상 응답 | 139는 200 `{items,total,page,size}`로 최신순이며 다른 반을 거르면 빈 목록이다. 140은 200 `{id,version,action,followup_request_id}`이고 version은 보낸 판보다 1 크다 |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 학부모·담당이 아닌 교직원의 결정은 403 FORBIDDEN_ROLE. 140은 다른 원·다른 반·없는 검토와 볼 수 없는 검토를 404 NOT_FOUND로, 판이 다르거나 새 글로 낡은 검토를 409 CARD_VERSION_CONFLICT(details.current_version)로, 끝난 검토나 allowed_actions에 없는 동작을 409 INVALID_TRANSITION으로 답한다. 형식 오류는 422 VALIDATION_FAILED다 |
| ⑧ 실행 규칙 | 140은 결정을 checked 이력에 남긴다. 같은 사람이 같은 version·action을 다시 보내면 처음 결과를 그대로 준다. 업무별 검수 배정 구조(`AGENT_DESIGN=a`)의 DB 모드에서는 create_followup으로 만든 요청을 저장한 뒤 바로 배정 작업에 넣는다. DB는 0037의 agent_reviews를 쓴다 |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `kind` | 쿼리·응답 | string | 선택·항상 | 불가 | needs_info·daily_note·consult_slots·director_report·consult_summary·reply_draft | 검토 종류 |
| `version` | 본문·응답 | integer | 필수 | 불가 | 1 이상 | 화면이 본 검토 판 |
| `action` | 본문·응답 | string | 필수 | 불가 | confirm·recheck·create_followup | 확인·다시 점검·후속 요청 만들기 |
| `items[].reason` | 응답 | string | 항상 | 불가 | 전화번호 같은 민감정보를 가림 | 확인이 필요한 까닭 |
| `items[].target` | 응답 | object | 항상 | 불가 | work_type·source_kind·source_id와 card_id·daily_note_id·consultation_note_id(null 가능) | 검토가 가리키는 업무와 원본 |
| `items[].allowed_actions` | 응답 | string[] | 항상 | 빈 목록 가능 | action과 같은 값 | 지금 이 사람이 할 수 있는 동작. create_followup은 문의에 섞인 상담, 상담에 섞인 문의, 상담 요청 한 글에서 따로 부탁한 둘째 상담부터 나온다 |
| `items[].child_name`·`request_preview` | 응답 | string 또는 null | 항상 | null 가능 | request_preview는 첫 줄 40자까지, 민감정보를 가림 | 아이 이름과 요청 요지 |
| `items[].reason_note` | 응답 | string | 있을 때만 | 칸 자체가 빠짐 | 내부 코드·보호자 글·답장 초안은 빼고, 다른 아이 이름과 번호는 가림 | 담당 에이전트가 적은 확인 이유. 화면은 `reason` 대신 이 글을 보여 줌 |
| `items[].preparation` | 응답 | object | 상담 준비이고 자료가 있을 때만 | 칸 자체가 빠짐 | `{summaries[],observations[]}`, 지금 예약 담임만 | 상담 준비로 모은 이전 상담 요약과 요즘 관찰 |
| `items[].event_check` | 응답 | object 또는 null | 항상 | null 가능 | `{document_id,document_title,conflicts[]}` | 행사 날짜 충돌을 원장에게 보고할 때만 |
| `followup_request_id` | 응답 | UUID 또는 null | 항상 | null 가능 | create_followup 때만 값이 있음 | 새로 만든 요청 |

### 3.68 [제안] 보호자 얼굴 등록 — API 141~144

보호자가 앱에서 아이 얼굴을 여러 방향으로 찍어 올리면 반 사진에서 그 아이를 찾는 기준 얼굴로 써요. 담임은 반 아이들이 등록했는지를 한 번에 봐요. 화면 흐름과 촬영 값은 [얼굴 등록 화면 초안](얼굴_등록_화면_초안.md)에 있어요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 141은 아이 한 명의 등록 상태, 142는 등록·다시 등록, 143은 지우기, 144는 반 아이 전원의 등록 상태예요(FR-15·FR-23) |
| ② 요청 헤더 | 전부 Authorization 필수, X-Request-ID 권장. 142는 multipart/form-data예요 |
| ③ 경로·쿼리 | child_id·classroom_id는 UUID예요. 쿼리와 쪽 나눔은 없어요 |
| ④ 요청 본문 | 142만 `files`(480×480 JPEG 30장, 장당 300KB 이하)와 `slots`(같은 순서의 JSON 배열)를 받아요 |
| ⑤ 검증·권한 | 141~143은 그 아이와 연결된 보호자이면서 child_face에 동의한 사람만, 144는 지금 그 반을 맡은 담임만 써요 |
| ⑥ 정상 응답 | 141은 200 `{status,used,total,updated_at}`(`failed`이면 `reason`, 방향이 모자라면 `missing`이 더해져요), 142는 202 `{status:"processing"}`, 143은 204, 144는 200 `{items:[{child_id,display_name,status,updated_at}]}`예요 |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED. 141~143은 연결되지 않은 아이 403 FORBIDDEN_ROLE, 동의가 없으면 403 CONSENT_REQUIRED, 정리 중에 다시 올리면 409 INVALID_TRANSITION, 장수·크기·칸이 틀리면 422 VALIDATION_FAILED예요. 144는 보호자·원장과 다른 반 담임, 없는 반 모두 403 FORBIDDEN_ROLE이에요 |
| ⑧ 실행 규칙 | 142는 사진을 메모리에서만 읽고 정면·네 방향의 평균 특징값 5개만 남겨요. 144는 재원 중인 아이를 이름순으로 모두 주고, 사진·장수·실패 이유는 주지 않아요(실패 이유 `reason`·`missing`은 141의 보호자 응답에만 있어요). 조회는 접근 이력(`access_logs`)에, 등록과 삭제는 업무 이력(`events`)에 남아요 |

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `status` | 141·144 응답 | string | 항상 | 불가 | none·processing·ready·failed | 등록 전 · 정리 중 · 등록됨 · 다시 찍어야 함. 두 API의 판정이 같아요. 동의하지 않았거나 동의를 거두면 none, 300초 넘게 정리 중이면 failed예요 |
| `used`·`total` | 141 응답 | integer | 항상 | 불가 | 0~30 | 실제로 쓴 장수와 올린 장수 |
| `updated_at` | 141·144 응답 | string 또는 null | 항상 | null 가능 | ISO 8601 | 그 상태가 된 시각. none이면 null |
| `reason` | 141 응답 | string | 선택 | 칸 자체가 없음 | few·directions·mismatch·error | `status`가 failed일 때만 와요. few=또렷하게 찍힌 얼굴이 모자람, directions=고개 방향이 고르지 않음, mismatch=원에 등록된 아이 얼굴과 달라 보임, error=서버가 끝내지 못함(정리 중 300초 초과 포함). 정면이 하나도 안 잡힌 경우는 장수 문제가 아니라 directions+front예요. 화면은 이 값으로 보호자가 할 행동을 안내해요. 144(담임)에는 없어요 |
| `missing` | 141 응답 | string[] | 선택 | 칸 자체가 없음 | front·right·up·left·down 중에서만 | reason이 directions이고 모자란 방향을 가릴 수 있을 때만 와요. front=정면, 나머지 넷은 촬영 게이지의 네 방향 묶음(오른쪽·위·왼쪽·아래)이에요. 방향 이름 외에 사진·특징값·점수는 어디에도 남기지 않아요. 144(담임)에는 없어요 |
| `slots[]` | 142 본문 | object | 필수 | 불가 | `{slot,yaw,pitch}` | 사진마다 고개 방향 칸과 각도 |
| `items[]` | 144 응답 | object[] | 항상 | 빈 목록 가능 | child_id·display_name·status·updated_at | 반 아이 한 명씩 |

### 3.69 [제안] 상담 녹음 상태 — API 145

담임이 상담 녹음을 켜고 끌 때 알려 주면, 담임과 보호자 화면에 "녹음 중"이 함께 보여요. 음성 파일은 녹음을 마친 뒤 3.44로 올려요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 지금 녹음 중인지를 두 참여자에게 보여 줘요(FR-18). |
| ② 요청 헤더 | `Authorization`(필수), `Content-Type: application/json`, `X-Request-ID`(권장). |
| ③ 경로·쿼리 | `POST /api/v1/consultations/{booking_id}/recording-status`, 경로 booking_id(UUID, 필수). 쿼리는 없어요. |
| ④ 요청 본문 | `{"recording": true}`는 시작, `{"recording": false}`는 멈춤이에요. recording은 필수예요. |
| ⑤ 검증·권한 | 예약 담임 본인만 가능해요. 같은 원의 보호자·원장·다른 교사는 403, 다른 원·없는 예약은 404예요. 시작할 때는 녹음 업로드(3.44)와 같은 담임·보호자 동의를 확인해요. 시작은 화상 입장(3.43)과 같이 상담 시작 10분 전부터 종료(늦어졌으면 예상 종료) 30분 뒤까지만 되고, 대면 상담도 같아요. |
| ⑥ 정상 응답 | 200 `{"recording_started_at":"2026-12-02T15:03:00+09:00"}`. 녹음 중이 아니면 null이에요. |
| ⑦ 오류 응답 | 401 UNAUTHENTICATED, 403 FORBIDDEN_ROLE·CONSENT_REQUIRED(담임의 필수 확인), 404 NOT_FOUND, 확정 상태가 아니거나 위 시간 밖에서 시작하면 409 INVALID_TRANSITION, 상담 기록을 이미 확정했거나 담임이 초안을 고쳤으면 시작이 409 INVALID_TRANSITION(`details.problem`에 이유), 보호자 동의가 없으면 422 VALIDATION_FAILED(`details.problem`은 3.44와 같은 문구)예요. |
| ⑧ 실행 규칙 | 같은 값을 다시 보내도 200이고, 처음 켠 시각과 이력은 그대로예요. 실제로 바뀔 때만 consultation_recording_changed 이력을 남겨요. 멈춤은 시간을 가리지 않고, 보호자가 도중에 동의를 거둬도 받아요. 끄지 않았더라도 종료(늦어졌으면 예상 종료) 30분 뒤가 지났거나 음성이 올라오면 `booking.recording_started_at`은 null로 보여요. |

상담 대본을 글로 넣는 `POST /api/v1/staff/instructions`(`work_type: consult_summary`)도 AI 처리에 동의한 보호자가 없으면 422 VALIDATION_FAILED(`details.field`는 child_id)로 막아요. 대본에는 예약이 없어서 그 아이의 보호자 가운데 한 명이라도 필수 동의를 마쳤는지 봐요.

상담 시간 재선택(`POST /requests/{request_id}/slot-choices`)은 마지막 저장 희망을 기준으로 해요. 새 글에 없는 날짜·시각은 보존하고 여러 대안과 제외 범위를 함께 반영해요. 앞 변경을 읽지 못했으면 더 옛 희망으로 되돌리지 않아요. 모델의 일반 오류는 한 번 호출한 뒤 후보 없이 날짜와 시간을 다시 물어요. 날짜·요일 충돌·적힌 시각 누락·쉬는 평일 확인만 최대 한 번 더 읽어요. 주소·응답 형식과 선택·확정 권한은 그대로예요.

### 3.70 [제안] 확정한 상담 취소·다시 잡기 — API 146

확정한 상담을 담임이나 그 아이의 보호자가 이유를 적고 취소해요. 다시 잡기를 고르면 같은 상담 대화에서 보호자가 새 시간을 골라요. 화면은 요청 상세(3.2)의 `consultation.cancellations`를 대화와 시각순으로 섞어 보여줘요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 확정한 상담을 취소하거나(`reschedule=false`), 취소하고 같은 대화에서 새 시간을 다시 고르게 해요(`reschedule=true`)(FR-17) |
| ② 요청 헤더 | Authorization 필수, X-Request-ID 권장 |
| ③ 경로·쿼리 | `booking_id`(UUID). 쿼리는 없어요 |
| ④ 요청 본문 | `{"reason": "…", "reschedule": false}`. `reason`은 앞뒤 공백을 뺀 5~300자, `reschedule`은 생략하면 false예요 |
| ⑤ 검증·권한 | 그 예약의 담임 본인, 또는 그 아이의 현재 보호자만 써요. 다른 담임·원장은 403 FORBIDDEN_ROLE, 다른 반 담임·없는 예약은 404 NOT_FOUND예요. 보호자가 아니면 403 FORBIDDEN_ROLE이에요 |
| ⑥ 정상 응답 | 200 `{booking:{id,status:"cancelled"}, request:{id,status,status_label}}`. 그냥 취소하면 요청은 `rejected`(표시 "상담 취소됨"), 다시 잡기면 `needs_info`예요 |
| ⑦ 오류 응답 | 이유가 없거나 5자 미만·300자 초과면 422 VALIDATION_FAILED. 상담이 시작됐거나(화상 입장·녹음·상담 기록 포함, 녹음은 켰다 끈 것도 포함), 확정 상태가 아니거나, 이미 취소했으면 409 INVALID_TRANSITION이에요 |
| ⑧ 실행 규칙 | 점검·지연 기록과 같은 잠금으로 직렬화해서 동시에 두 번 취소해도 한 번만 돼요. 시간과 상담실은 바로 풀려요. 아직 안 나간 "상담 예약 확정" 알림은 보내지 않아요 |

시작 판정은 예정 시작과, 앞 상담이 늦어져 예상되는 시작 가운데 늦은 쪽이에요. 앞 상담이 늦어져 아직 못 시작한 상담은 취소할 수 있어요.

알림은 상대에게 한 번만 가요(`consultation_cancelled`, 제목 "상담이 취소됐어요", 본문에 시간·방식과 이유, `request_id` 포함). 담임이 취소하면 신청 보호자에게, 보호자가 취소하면 담임에게 가요. 신청자가 아닌 보호자가 취소하면 신청자에게도 가요. 반려·정보 요청 알림은 따로 나가지 않아요.

다시 잡기(`reschedule=true`)는 맞는 시간이 없다고 답했을 때와 같은 방식으로 새 후보 세 개를 내요. 방금 취소한 시각은 후보에서 빠져요. 마지막으로 저장한 희망 시간은 그대로 쓰고(기록이 없을 때만 신청 글을 읽어요), 취소 이유를 새 희망으로 해석하지 않아요. 후보가 하나도 없으면 취소는 그대로 되고 희망 시간을 묻는 지금 흐름으로 가요. 보호자가 새 시간을 고르고 담임이 다시 확정하면 일반 확정과 같아요. 알림은 하나만 가요. 보호자에게는 "취소됐어요 + 같은 대화에서 시간을 다시 골라 주세요 + 이유", 담임에게는 "취소됐어요 + 보호자가 시간을 다시 고르는 중이에요 + 이유"예요. 후보가 몇 개 나왔는지와 상관없이 같은 문구예요. 후보 없이 만든 예약(슬롯이 없는 예약)은 다시 잡을 수 없어서 409예요.

| 필드 | 위치 | 타입 | 필수 | 빈값 | 제약 | 설명 |
| --- | --- | --- | --- | --- | --- | --- |
| `reason` | 요청 본문 | string | 필수 | 불가 | 공백을 뺀 5~300자 | 취소 이유. 상대에게 알림으로 가고 상세의 취소 이력에 남아요. AI에게는 보내지 않아요 |
| `reschedule` | 요청 본문 | boolean | 선택 | 불가 | 기본 false | true면 같은 대화에서 시간을 다시 골라요 |
| `consultation.cancellations[]` | 3.2 응답 | object[] | 항상 | 빈 목록 가능 | 오래된 순 | `{id, booking_id, period, mode, reason, cancelled_by("teacher"·"parent"), cancelled_at, rescheduled}`. 다시 잡고 또 취소하면 두 개예요 |

취소 이유는 대화 글(`messages`)에 넣지 않아요. 보호자 글이 아니라서 분류·AI 입력에 섞이지 않고, 원 삭제나 요청 원문 정리 때 다른 원문처럼 함께 지워져요. 그냥 취소한 상담은 요청이 닫혀서 추가 글은 409예요. 확정한 뒤 보호자가 이어 써서 열려 있던 답장 카드도 함께 닫혀요. 다시 잡으면 그 카드는 그대로 남아 담임이 따로 답해요. 새로 신청하면 `previous_request_id`로 이어요.

### 3.71 [제안] 안내문 문장별 대상 확인 — API 148~150

한 조각 안에 반마다 다른 말이 섞인 안내("낮잠은 만 3세 새싹반만 잡니다. 만 4세·5세는 휴식 시간입니다. 낮잠 이불은 금요일에 보내 주세요.")에서, AI가 대상을 짐작하지 않도록 **문장마다** 대상을 AI가 제안하고 원장·담임이 확인해요. 확인한 것만 학부모 질문 답의 자료에 "이 안내의 대상: 만 3세 반. 이 아이(별빛반, 만 4세)는 해당 안 돼요"로 붙고, 확인하기 전에는 지금과 똑같이 동작해요. 기존 자료 주소와 응답 칸은 바뀌지 않아요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 148 보기, 149 AI 제안 받기, 150 확인·고치기·확인 풀기(FR-04) |
| ② 요청 헤더 | Authorization 필수 |
| ③ 경로·쿼리 | `document_id`(UUID). 적재가 끝난(`ingest_status=succeeded`) 자료만 |
| ④ 요청 본문 | 150만: `{"lines":[{"chunk_index":0,"text":"…","target":{"kind":"age","ages":[3]}}]}`. `target`을 비우면(null) 확인을 풀어요. 1~200줄 |
| ⑤ 검증·권한 | 담임은 자기 반 자료만(다른 반·없는 자료는 404), 반을 정하지 않은 원 전체 자료는 원장만(담임 403 FORBIDDEN_ROLE), 학부모 403이에요. `text`는 조각 원문을 서버가 나눈 **문장 하나(표는 한 줄이 하나)** 와 같아야 하고, 한두 글자 조각이나 문장 둘을 묶은 글은 422예요. 대상은 `all`(원 전체)·`classrooms`(이 원의 반 id 목록. 반 한정 자료는 그 자료의 반 안에서만)·`age`(만 3·4·5세) 중 하나예요 |
| ⑥ 정상 응답 | 200 `{audience:{document_id, classrooms[{id,name,age_group}], chunks[{chunk_index,location,content,lines[{text,proposed,reason,confirmed,confirmed_at}]}], confirmed_count, proposed_count, reconfirm_needed}}`. 대상을 안 적은 문장은 `lines`에 없어요(정해지지 않음) |
| ⑦ 오류 응답 | 문장·반·나이가 맞지 않으면 422 VALIDATION_FAILED, 적재 중이거나 실패한 자료는 409 INVALID_TRANSITION, AI를 부르지 못하면(149) 503 UPSTREAM_UNAVAILABLE, 모의 백엔드는 501 NOT_IMPLEMENTED예요 |
| ⑧ 실행 규칙 | 149는 서버가 조각을 문장으로 나눠 번호를 붙여 이 원의 반 목록(id·이름·나이)과 함께 AI에게 보내고(아이 정보는 보내지 않아요), AI는 문장 번호와 대상만 돌려줘요. 없는 문장 번호·근거 번호이거나 없는 반·나이면 버리고, AI가 모든 반 대상으로 본 문장은 제안하지 않아요(정해지지 않음). 사람이 직접 원 전체로 고른 문장은 "원 전체 안내예요"까지만 답 자료에 붙고 "해당돼요"는 붙지 않아요. 확인한 값은 다시 제안해도 바뀌지 않고 확인 안 된 옛 제안만 바뀌어요. 새 판(`replaces_document_id`)은 옛 판의 확인을 물려받지 않아서 `reconfirm_needed`로 다시 확인을 알려요 |

답에는 검색된 조각에 `audience_lines[{text,target,applies,fact}]`로 붙어요(확인된 줄만). 조각 본문·인용 검사·근거 응답은 바뀌지 않고, `applies`는 이 아이의 반·나이로 서버가 계산해요(나이를 모르는 반이면 null).

### 3.72 [제안] 휴대폰 알림 기기 — API 151·152

이미 만들어지는 앱 안 알림(3.11)을 앱이 꺼져 있어도 안드로이드 폰에 띄워요. 알림 종류와 목록 응답은 그대로예요.

| 칸 | 내용 |
| --- | --- |
| ① 호출 목적 | 151은 이 기기의 FCM 토큰을 내 것으로 등록하고, 152는 내 토큰을 지워요(FR-12) |
| ② 요청 헤더 | Authorization 필수, `Content-Type: application/json` |
| ③ 경로·쿼리 | 없음 |
| ④ 요청 본문 | 151: `{"token":"<FCM 토큰>","platform":"android"}`(platform은 생략하면 android). 152: `{"token":"..."}`. 토큰은 1~4096자, 다른 칸은 받지 않아요 |
| ⑤ 검증·권한 | 학부모·담임·원장 모두. 152는 내 토큰만 지워요(남의 토큰이면 아무것도 안 바뀌어요) |
| ⑥ 정상 응답 | 둘 다 204. 같은 토큰이 다른 사람 것이었으면 151이 지금 사람 것으로 옮겨요(공용 폰·계정 바꾸기). 없는 토큰을 152로 지워도 204예요 |
| ⑦ 오류 응답 | 로그인 토큰이 없거나 틀리면 401 UNAUTHENTICATED, 본문 형식 오류는 422 VALIDATION_FAILED예요 |
| ⑧ 실행 규칙 | 발송기가 앱 안 알림을 `sent`로 바꾸고 커밋한 뒤 기기마다 한 번만 보내요. 근무 시간·방해 금지로 미룬 알림은 그때까지 안 가고, 보낸 지 1시간이 넘은 것·이미 읽은 것·비활성 사람의 것은 보내지 않아요. 폰에는 `notification.title`=종류별 정해진 제목, `notification.body`="유치온에서 확인해 주세요.", `data`=`{"notification_id":"123","kind":"note_sent"}`만 가고 아이 이름·글·알림 본문은 가지 않아요. 안드로이드 채널은 `yuchion_default`, `urgent_complaint`·`bus_arriving`·`care_requested`는 priority high예요. 구글이 토큰이 없다고 하면 그 토큰을 지워요. `FCM_SERVICE_ACCOUNT_B64`가 비면 아무것도 보내지 않아요. 모의 서버는 같은 주소로 토큰만 받고 보내지 않아요 |

앱은 알림을 누르면 `notification_id`로 내 알림 목록에서 그 알림을 찾아 읽음으로 하고(API 11), 목록에서 누른 것과 같은 화면으로 가요. 못 찾으면 그 역할의 알림 목록으로 가요.

### 보호자 묻고 전하기 계획 (`POST /parent/ask`)

연결된 아이의 보호자만 요청한다. 질문과 최근 발화에서 이름과 연락처를 가리고, 기록 내용은 전달하지 않는다. 현재 위험이면 `risk_level=urgent`로 기록을 비우고 전하기 확인을 먼저 보여 준다. 기존 기록 조회와 현재 위험이 혼동될 때 같은 담당이 해당 문장과 첫 조회 계획의 종류·기간, 오늘 날짜만으로 현재 위험인지 다시 확인한다. 응답 실패나 동의 없음으로 위험을 확인할 수 없으면 `source=rule`과 문의 제안(`send`)으로 사람에게 확인을 요청한다. 보호자가 전송을 결정한다.

요청의 `previous_look`은 직전 답에서 실제로 펼친 기간을 최대 네 개까지 받는다. 응답의 `look`에는 최대 네 건, 한 건마다 최대 31일을 담는다. `consultation`은 31일로 나누지 않는다. 때를 말하지 않으면 366일 전부터 366일 뒤까지, 한쪽 끝만 알면 모르는 쪽을 그만큼 열어 한 번에 담고, 날짜를 몰라도 `invalid`로 다시 묻지 않는다. 남은 범위는 `remaining[]`으로 알린다. 각 항목은 `what`, `from`, `to`, `reason`을 담는다. 사유는 개수 제한(`count`), 기간 제한(`period`), 366일 초과(`expired`), 아직 없는 기록(`future`), 날짜 오류(`invalid`, 두 날짜는 null)다. 조회 구간과 겹치지 않으면 `look`에 다른 날을 넣지 않는다. 긴급한 글에는 두 목록을 비운다.

`supplies`에는 가져갈 날이 하루로 분명하면 `need`(날짜)를 함께 담는다. 여러 날이거나 때를 말하지 않았으면 null이다.

`send`가 투약·귀가이고 글에 선생님의 답을 바라는 물음이 따로 있으면 `send.question`이 true다. 화면은 보내기 전 확인 카드에서 그 물음이 문의로 따로 접수된다고 알린다.

투약·귀가를 여러 날 부탁했으면 `send.date`는 null이고 `send.dates[]`에 원이 여는 날을 모두 담는다. AI에는 코드가 만든 달력 표(지난 이틀이나 이번 주 월요일부터 다음 주 일요일까지, "내일, 이번 주 목요일"과 그 날짜)를 함께 준다. AI는 글이 말한 기간·날수·날짜만 읽고, 날을 세고 쉬는 날(주말·공휴일·확인한 휴원과 방학)을 빼는 일은 코드가 한다. "3일간"은 달력으로 3일이다. 쉬어서 뺀 날은 `send.closed[]`, 31일 뒤의 날도 적혀 있었으면 `send.more`가 true다. 남은 날이 하루면 `send.date`에 담는다. 끝날을 정할 수 없으면 모두 비고, 화면은 하루만 전한다고 알린다.

확인 카드에서 종류를 이미 골랐으면 화면이 `chosen_type`(`medication`·`pickup`)을 함께 보낸다. 이때는 할 날만 읽는다. `send.type`은 늘 고른 종류이고 `look`은 비어 있다. `send`에 날이 없으면 두 가지를 가른다. `date_unclear`가 true면 글에 날 이야기가 있는데 며칠인지 못 정한 것이라 화면이 날을 비우고 보호자에게 묻는다. `date_unclear`가 없으면 날 이야기가 없는 것이라 오늘로 본다. 받을 수 없는 날(지난 날, 31일 뒤)도 `date_unclear`다. `source`가 `rule`이면 AI가 읽지 못한 것이라 역시 묻는다.

전한 뒤에 이어 쓴 글이면 화면이 `just_sent`(`type`, `text`, 접수한 날 `dates[]`, 선생님이 되물은 상태인지 `teacher_asked`)를 함께 보낸다. 글에서 이름과 연락처를 가려 AI에 준다. 응답의 `adds_to_sent`가 true면 방금 전한 요청에 보태는 말이다. 화면은 `POST /requests/{id}/messages`로 그 요청에 붙인다. 새 부탁이 섞였으면 `adds_to_sent` 없이 `send`를 준다. 날을 늘려 달라는 말이면 `send.extends_sent`가 true이고 이미 접수한 날은 빠진다. 늘어난 날을 알 수 없으면 보태는 말이다. `look`·`send`가 모두 비고 `adds_to_sent`도 없으면 전할 것도 물을 것도 없는 말이고, 화면이 지금 상태를 답한다.

### 여러 날 투약·귀가 접수와 이어진 요청

`POST /requests`의 `care_dates[]`로 할 날을 모두 보내면 한 번에 날마다 요청이 하나씩 생긴다. 응답은 첫날 요청이다. `care_date`와 함께 보내면 422, 하루라도 보낸 날~31일 뒤 밖이면 아무것도 만들지 않고 422다. 글에 섞인 질문과 급한 말은 첫날 요청만 처리하고, 담임의 새 요청 알림도 첫날 하나다. `client_request_id`가 같으면 다시 만들지 않는다.

`POST /requests/{id}/messages`의 `all_days`가 true면 함께 접수한 날 가운데 끝나지 않은 모든 날에 같은 글을 붙인다. 글에 섞인 질문·급한 말은 한 번만 처리한다. 취소와 고치기는 그날 요청에만 적용된다.

`medications[]`에 약을 둘 이상 보내면 약마다 요청이 하나씩 생기고, 여러 날이면 날마다 생긴다. 응답은 첫날의 첫 약 요청이다. 약 하나의 칸(`medication_name` 등)과 같이 보내거나, 약이 6개 이상이거나, 약과 날을 곱해 60개가 넘으면 422다. 요청 상세의 `linked[]`는 보호자에게만 준다. 항목은 `id`, `type`, `status`, `care_date`, `why`, `message_id`이고, `why`가 `med`(같은 날 함께 부탁한 다른 약)이면 `title`에 그 약의 이름·양·먹일 때가 있다. `why`가 `split`이면 `message_id` 글에 함께 적힌 부탁이나 질문을 따로 접수한 것이고, `day`면 여러 날 부탁의 다른 날이다.

### 앞날 준비물 (`GET /children/{child_id}/supplies?date=2027-01-07`)

그날 알림장이 아직 없을 때, 원이 이미 공개한 가정통신문과 일정표에서 그날 챙길 것이 적힌 줄을 찾아 원문 그대로 돌려준다. AI는 줄 번호만 고르고 글은 쓰지 않는다. 자료 범위는 보호자가 볼 수 있는 자료(원 전체와 아이 반)이고, 다른 아이 이름은 가려서 보낸다.

응답은 `{date, items: [{document_title, lines: [글]}]}`이다. 맞는 줄이 없으면 `items`가 비고, 화면은 선생님께 여쭤볼지 묻는다. 오늘부터 31일 안의 날짜만 받는다(422). 연결되지 않은 아이는 404, 동의가 빠졌으면 403, AI가 답하지 못하면 503이다.

### 3.73 알림장 앱 안 알림 발송 결과·재시도

본문 없이 작업 ID(UUID)를 넘겨요. 같은 반 담임 범위를 검사하며 모의·DB 경로가 있어요. 실패·대기·재시도 가능한 알림 수만 돌려주고 받는 사람 정보는 주지 않아요. 재시도는 기존 알림을 다시 대기열에 넣어요.

| 메서드 | 전체 경로 | 성공 | 오류 HTTP |
| --- | --- | --- | --- |
| GET | `/api/v1/daily-notes/drafts/{input_id}/delivery` | 200 | 401·403·404·422 |
| POST | `/api/v1/daily-notes/drafts/{input_id}/delivery/retry` | 200 | 401·403·404·422 |

오류 본문은 1.4의 `error { code, message, trace_id, details }`예요. 인증 401, 역할 403, 범위·대상 404, 형식 422를 나눠요. 409가 있는 작업은 현재 상태와 마감 조건을 다시 확인해요.

**응답 `NoteDelivery`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `failed_count` | integer | 예 | 실패 수 |
| `pending_count` | integer | 예 | 대기 수 |
| `retryable_count` | integer | 예 | 다시 전달할 수 |

**응답 `NoteRetry`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `requeued_count` | integer | 예 | 다시 대기열에 넣은 수 |

근거: `apps/api/app/api/routes/note_delivery.py:25-32` · `contracts/openapi.yaml`의 같은 경로와 schema.

### 3.74 A 빈 마감 신호

DB 모드의 담당 담임만 써요. child_id를 생략하면 반 전체예요. 새 작업은 202, 같은 신호는 200이에요. input_id로 기존 초안 상태 조회 API를 써서 결과·실패를 확인해요. 모의 모드는 404예요.

| 메서드 | 전체 경로 | 성공 | 오류 HTTP |
| --- | --- | --- | --- |
| POST | `/api/v1/daily-notes/close` | 202·200 | 401·403·404·409·422 |

오류 본문은 1.4의 `error { code, message, trace_id, details }`예요. 인증 401, 역할 403, 범위·대상 404, 형식 422를 나눠요. 409가 있는 작업은 현재 상태와 마감 조건을 다시 확인해요.

**입력 `NoteCloseIn`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `classroom_id` | string(uuid) | 예 | 알림장을 만들 반 |
| `note_date` | string(date) | 예 | 알림장 날짜(한국 날짜) |
| `child_id` | string(uuid) / null | 아니요 | 한 아이만 할 때의 아이 ID. 비우면 반 전체 |

정해진 필드 밖 입력은 허용하지 않아요.

**응답 `DraftResponse`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `input_id` | string(uuid) | 예 | 작업 ID |
| `draft_status` | string queued·running·succeeded·failed | 예 | 초안 작업 상태 |
| `error` | `JobError` / null | 아니요 | 실패 안내 |

근거: `apps/api/app/api/routes/resources.py:69-85` · `contracts/openapi.yaml`의 같은 경로와 schema.

### 3.75 A 활동 접수·비공개 정정 후보

DB 모드의 담당 담임이 활동을 접수해요. 이미 발송한 날은 발송본을 바꾸지 않고 비공개 정정 후보만 만들어요. 새 작업 202·같은 신호 200이며 input_id로 작업 상태를 조회해요. 후보는 review_id로 읽고, 설정을 꺼도 기존 후보를 조회할 수 있어요. 모의 모드는 404예요. activity_items·child_memos의 안쪽 필드는 3.19의 ActivityItem·ChildMemoIn과 같아요.

| 메서드 | 전체 경로 | 성공 | 오류 HTTP |
| --- | --- | --- | --- |
| POST | `/api/v1/daily-notes/revisions` | 202·200 | 401·403·404·409·422 |
| GET | `/api/v1/daily-notes/revisions/{review_id}` | 200 | 401·403·404·422 |

오류 본문은 1.4의 `error { code, message, trace_id, details }`예요. 인증 401, 역할 403, 범위·대상 404, 형식 422를 나눠요. 409가 있는 작업은 현재 상태와 마감 조건을 다시 확인해요.

**입력 `NoteRevisionIn`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `classroom_id` | string(uuid) | 예 | 알림장을 만들 반 |
| `note_date` | string(date) | 예 | 알림장 날짜(한국 날짜) |
| `activities` | string; 최소 1; 최대 2000 / null | 아니요 | 반에서 한 활동을 적은 글 |
| `activity_items` | array of `ActivityItem`; 항목 상한 6 | 아니요 | 활동을 제목과 글로 나눈 묶음 |
| `supplies` | string; 최대 2000 | 예 | 가정에 부탁할 준비물. 없으면 "없음" |
| `child_memos` | array of `ChildMemoIn` | 아니요 | 아이마다 적은 관찰 한 줄 |
| `child_id` | string(uuid) / null | 아니요 | 한 아이만 할 때의 아이 ID. 비우면 반 전체 |

**응답 `DraftResponse`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `input_id` | string(uuid) | 예 | 작업 ID |
| `draft_status` | string queued·running·succeeded·failed | 예 | 초안 작업 상태 |
| `error` | `JobError` / null | 아니요 | 실패 안내 |

**응답 `NoteRevisionResponse`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `version` | integer; 이상 1.0 | 예 | 후보 판 |
| `daily_note_id` | string(uuid) | 예 | 대상 알림장 |
| `content` | `NoteContent` | 예 | 정정 후보 본문 |

근거: `apps/api/app/api/routes/resources.py:87-102` · `contracts/openapi.yaml`의 같은 경로와 schema.

### 3.76 교사 수정량·반응 통계

같은 기관 원장만 조회해요. 선택 query since(date)는 한국 날짜 시작일을 포함하고 classroom_id(UUID)는 조회할 반이에요. org_reactions는 반 필터와 관계없이 원 전체예요. 모의 모드는 빈 items·org_reactions를 돌려줘요.

| 메서드 | 전체 경로 | 성공 | 오류 HTTP |
| --- | --- | --- | --- |
| GET | `/api/v1/staff/insights/edits` | 200 | 401·403·404·422 |

오류 본문은 1.4의 `error { code, message, trace_id, details }`예요. 인증 401, 역할 403, 범위·대상 404, 형식 422를 나눠요. 409가 있는 작업은 현재 상태와 마감 조건을 다시 확인해요.

**응답 `Insights`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `items` | array of `EditGroup` | 예 | 교사별 수정 집계 |
| `org_reactions` | object | 예 | 원 전체 반응 |

근거: `apps/api/app/api/routes/insights.py:17-26` · `contracts/openapi.yaml`의 같은 경로와 schema.

### 3.77 보호자 묻고 전하기 계획

연결된 아이만 허용하며 다른 아이는 404예요. 조회할 항목·기간과 전송 계획만 정해요. 실제 조회·전송은 화면이 기존 API로 수행해요. AI 처리 동의가 없으면 외부 호출 없이 규칙 계획을 돌려줘요. recent는 최근 글 최대 3개, previous_look은 앞 답의 기간 최대 4개예요.

| 메서드 | 전체 경로 | 성공 | 오류 HTTP |
| --- | --- | --- | --- |
| POST | `/api/v1/parent/ask` | 200 | 401·403·404·422 |

오류 본문은 1.4의 `error { code, message, trace_id, details }`예요. 인증 401, 역할 403, 범위·대상 404, 형식 422를 나눠요. 409가 있는 작업은 현재 상태와 마감 조건을 다시 확인해요.

**입력 `ParentAskIn`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `child_id` | string(uuid) | 예 | 묻는 아이. 연결된 아이만 |
| `text` | string; 최소 1; 최대 2000 | 예 | 보호자가 쓴 글 |
| `recent` | array of string; 최소 1; 최대 2000; 항목 상한 3 | 아니요 | 바로 앞에 나눈 글(최대 3개) |
| `opened_note_date` | string(date) / null | 아니요 | 지금 열어 둔 알림장 날짜 |
| `previous_look` | array of `Shown`; 항목 상한 4 | 아니요 | 바로 앞 답에서 보여 준 기간. 이어 묻는 말이면 이 기간을 이어 써요 |

정해진 필드 밖 입력은 허용하지 않아요.

**응답 `ParentAskOut`**

| 필드 | 타입·한도 | 필수 | 뜻 |
| --- | --- | --- | --- |
| `source` | string ai·rule | 예 | 계획을 만든 경로 |
| `look` | array of `Look` | 예 | 조회할 항목과 기간 |
| `remaining` | array of `Remaining` | 아니요 | 다음으로 남은 용건 |
| `send` | `Send` / null | 예 | 전송 계획, 없으면 null |
| `risk_level` | string normal·urgent | 예 | 전송 전 위험 등급 |

근거: `apps/api/app/api/routes/parent_ask.py:35-45` · `contracts/openapi.yaml`의 같은 경로와 schema.

## 4. 검증과 권한 규칙

### 4.1 형식 검사(422)와 서버 검사(403·404·409)를 나눈다

| 검사 | 어디서 | 실패하면 | 예 |
| --- | --- | --- | --- |
| 형식: 타입·허용 값·길이·날짜 형식 | Pydantic(`Literal`·`Field`) | 422 `VALIDATION_FAILED` | `type = "unknown"`, `body` 2,001자 |
| 본문 안에서 함께 와야 하는 칸 | Pydantic `model_validator` | 422 | `hold`인데 `hold_until` 없음 |
| 역할 | 서버(인증 의존성) | 403 `FORBIDDEN_ROLE` | 학부모가 카드를 결정하려 함 |
| 소유·범위(기관·반·내 아이) | 서버(DB 조회) | 404 `NOT_FOUND` | 다른 반 카드, 남의 아이 |
| 상태·판·DB 값이 필요한 조건 | 서버(DB 조회) + DB 제약 | 409 | 판이 다름, 회신 전에 완료, 학부모 확인 없이 완료하는데 이유 없음 |

DB 값을 봐야 알 수 있는 조건은 Pydantic에 넣지 않는다. 승인이나 확인 여부를 요청 본문의 값만 믿고 통과시키면 안 되기 때문이다.

```python
# schemas.py — 형식만 본다. 여기서 걸리면 422
class CardDecision(BaseModel):
    version: int = Field(ge=1)
    decision: Literal["approve", "edit_approve", "reject", "hold", "resume", "dismiss", "complete", "escalate", "acknowledge"]
    reason_code: Literal["wrong_fact", "tone", "missing_info", "privacy", "policy",
                         "slot_unavailable", "room_unavailable", "other"] | None = None
    reason_text: str | None = Field(default=None, min_length=1, max_length=500)
    hold_until: date | None = None
    edited_content: dict | None = None

    @model_validator(mode="after")
    def fields_for_decision(self):
        if self.decision in {"reject", "dismiss"} and self.reason_code is None:
            raise ValueError("reason_code")
        if self.decision == "hold" and (self.hold_until is None or self.reason_text is None):
            raise ValueError("hold_until, reason_text")
        if self.reason_code == "other" and self.reason_text is None:
            raise ValueError("reason_text")
        return self
```

```python
# routes.py — 권한·범위·상태는 서버가 DB로 확인한다
@router.post("/cards/{card_id}/decisions")
def decide(card_id: UUID, body: CardDecision, user: User = Depends(current_staff)):
    card = load_card_in_scope(card_id, user)              # 다른 기관·반이면 404
    if card.kind == "director_report" and user.role != "director":
        raise ApiError(403, "FORBIDDEN_ROLE")
    if body.version != card.version:
        raise ApiError(409, "CARD_VERSION_CONFLICT", current_version=card.version)
    request = card.request
    if body.decision == "complete":
        if request.type != "complaint" or request.status != "sent_or_booked":
            raise ApiError(409, "INVALID_TRANSITION")
        if request.parent_confirmed_at is None and body.reason_text is None:
            raise ApiError(409, "REASON_REQUIRED")       # DB 트리거도 한 번 더 막음
    return apply_decision(card, request, body, user)     # 같은 판 두 번이면 DB 유니크 → 409 ALREADY_DECIDED
```

### 4.2 역할별 범위

| 역할 | 볼 수 있는 것 | 할 수 있는 것 |
| --- | --- | --- |
| 학부모 | 자기가 보낸 요청, 자기 아이 앞으로 보낸 알림장, 자기 알림 | 요청 만들기·대화·시간 체크·'확인했어요' 누르기·알림 읽음 처리 |
| 담임 | 우리 반 요청·카드(대체 담임은 `classroom_staff.valid_from~valid_to` 기간 안), 재배정받은 카드, 우리 반 알림장, 원 자료 | 카드 결정(원장 보고 카드 제외)·위험 등급 다시 분류·상담 확정·알림장·자료 올리기·자기 규칙 결정 |
| 원장·원감 | 원 전체 | 카드 결정(원장 보고 카드 포함)·원장 지시·재배정·원장 현황·자료 올리기. 단 민원 회신 카드의 승인·처리 완료는 하지 않으며, 하려 하면 403 `FORBIDDEN_ROLE`. 원장 보고 뒤에도 회신은 담임이 승인하고, 원장은 지시를 남기거나 다른 교사에게 재배정한다 |

모든 조회와 변경은 먼저 토큰의 `org`로 거르고, 그다음에 반·사람 범위를 본다. 범위 밖 자원에는 403이 아니라 404로 답하고, `events`에 `permission_denied`로 남긴다(DB 설계서 4.4). 단, 피드 반 칸에서 같은 기관 사람을 거부할 때는 예외로 403 FORBIDDEN을 쓴다(3.29). 이 규칙은 AI 보안 가드레일 문서의 권한표와 같아야 한다.


## 5. Tool 정의와 호출 흐름

### 5.1 REST API와 Tool

| 구분 | REST API | Tool (Function Calling) |
| --- | --- | --- |
| 부르는 쪽 | 화면(앱·웹) | 에이전트(감독·자료·기억·검사 AI, 코드) |
| 부르는 법 | HTTP 메서드 + 경로 | 도구 이름 + JSON 인자 |
| 권한 | JWT의 역할·기관·반 | 에이전트별 허용 목록 + 요청한 사용자의 권한(5.3) |
| 이 문서에 적는 것 | 요청·응답·상태 코드(2·3장) | 입력·출력·실패 처리·실행 조건(5.4) |

에이전트가 만든 인자도 사용자 입력처럼 다룬다. 그래서 도구 안에서도 REST API와 같은 Pydantic 검사와 범위 검사를 한 번 더 한다. 도구 이름과 인자는 계약표 4장과 팀 자체 30문항을 기준으로 한다.

### 5.2 공통 출력 형식

모든 도구는 성공하든 실패하든 같은 형식으로 돌려준다. 에이전트는 `ok`를 보고 성공인지 가르고, 실패면 `retryable`을 보고 다시 부를지 정한다.

```json
{ "ok": true,
  "data": { "card_id": "00000000-0000-4000-8000-000000000802" },
  "trace_id": "6b0f1c2e-9a7d-4c1e-8f3a-2d5b7e9c1a40" }

{ "ok": false,
  "error": { "code": "UPSTREAM_UNAVAILABLE", "message": "법령 API가 10초 안에 응답하지 않음", "retryable": true },
  "trace_id": "6b0f1c2e-9a7d-4c1e-8f3a-2d5b7e9c1a40" }
```

`trace_id`는 그 요청을 만든 API 호출의 `X-Request-ID`와 같다. 도구 호출은 모두 `events`에 `tool_called` 또는 `tool_failed`로 남긴다. 이때 `detail`에는 도구 이름·`trace_id`·걸린 시간·실패 코드를 넣는다.

**도구 실패 코드**

| `code` | `retryable` | 언제 |
| --- | --- | --- |
| `TOOL_TIMEOUT` | 참 | 도구가 30초 안에 끝나지 않음(6.1) |
| `UPSTREAM_UNAVAILABLE` | 참 | 모델·외부 API(법령·기상) 장애, 429·5xx |
| `SAVE_FAILED` | 참 | DB 저장이 일시적으로 실패함(연결 끊김·잠금 대기 초과). 30문항 F04의 `save_failed`에 해당 |
| `NOT_FOUND` | 거짓 | 대상이 없거나 이 요청의 기관·반 밖에 있음 |
| `VALIDATION_FAILED` | 거짓 | 인자 형식이 틀림(허용 밖 `doc_type`·`topic_key` 등) |
| `FORBIDDEN_SCOPE` | 거짓 | 이 에이전트에 허용되지 않은 도구이거나, 요청한 사용자가 할 수 없는 일 |
| `SLOT_TAKEN` · `SLOT_NOT_CHOSEN` | 거짓 | 상담 확정 충돌(3.4와 같음) |
| `INVALID_TRANSITION` | 거짓 | 지금 상태에서 할 수 없는 일(예: 끝난 요청에 카드 만들기) |

### 5.3 도구를 실행하기 전에 서버가 확인하는 네 가지

| 확인 | 방법 | 실패하면 |
| --- | --- | --- |
| ① 에이전트 허용 목록 | 5.4의 '부르는 AI' 열에 없는 도구는 부르지 못함. 이 열은 에이전트를 다섯으로 나눈 뒤(T43)부터 적용한다. 그 전 단계의 단일 에이전트(T29)는 에이전트가 하나뿐이라 `book_slot`을 뺀 도구를 모두 부른다(30문항이 `find_consult_slots`·`search_documents` 직접 호출을 채점) | `FORBIDDEN_SCOPE` |
| ② 요청한 사용자의 권한 | 학부모 요청에서 나온 호출은 그 학부모가 볼 수 있는 범위 안에서만 실행. 교직원용 도구(`book_slot`)는 담임의 확정 API 안에서만 부름 | `FORBIDDEN_SCOPE` |
| ③ 데이터 소유권 | 기관·반·학부모 ID는 모델이 인자로 넣지 않고, 백엔드가 지금 요청에서 꺼내 채움(계약표 4장의 '(백엔드)' 값). 모델이 다른 ID를 넣더라도 범위 밖이면 거부 | `NOT_FOUND` |
| ④ 사람 승인 상태 | 학부모에게 나가는 일(회신 발송·예약 확정·알림장 발송)은 도구로 하지 않고, 담임의 결정 API가 승인 기록(`approvals`)을 남긴 뒤에만 일어난다. 담임이 이미 승인해 둔 '원에 남은 답'도 학부모에게 바로 보내지 않고 담임 카드의 답변 초안으로만 쓴다(5.7). 못 하는 일을 알리는 고정 안내만 승인 없이 대화에 남긴다(5.7) | 도구 목록에 없음 |

### 5.4 도구 목록과 실패 후 처리

아래 표는 계약표 4장에 있는 도구마다 실패 코드와 실패 후 처리를 적은 것이다. '실패 후 처리' 열은 기본값이다. `retryable`이 참이면 1번 다시 부르고, 그래도 실패하거나 `retryable`이 거짓이면 사람 카드로 넘긴다. 에이전트별 세부 행동은 T14 에이전트 명세 6장에 있다.

| 도구 | 부르는 AI | 실행 조건 | 성공 `data` | 실패 코드 | 실패 후 처리(기본) |
| --- | --- | --- | --- | --- | --- |
| `route_request` | 감독 | 요청이 `received`·`classified` | 분류 결과를 저장 | `UPSTREAM_UNAVAILABLE`·`SAVE_FAILED`(참), `INVALID_TRANSITION`(거짓) | 1번 다시 → 실패면 코드로 위험·분류를 다시 저장하고 담임에게 초안 없는 사람 카드로 넘김. 긴급·판단 필요면 원장 보고도 만듦(6.3). 유효한 담임이 없을 때만 미배정 |
| `create_card` | 감독·자료 | 요청이 끝나지 않음 | `card_id` | `SAVE_FAILED`(참), `VALIDATION_FAILED`·`INVALID_TRANSITION`(거짓) | 1번 다시 → 실패면 학부모에게 '말씀하신 내용은 받았는데 선생님께 넘기는 중에 저장 오류가 났어요. 확인이 늦어질 수 있으니 급하시면 원으로 전화 주세요'라고 솔직히 안내('선생님께 전달했어요'라고 하지 않음, 30문항 YC-F04). 요청은 `POST /requests` 단계에서 이미 저장돼 '내 요청' 화면에 '접수됨'으로 보이므로, '접수가 안 됐어요'라고도 하지 않음. 카드는 서버 점검 작업이 코드 위험·담임 배정을 적용해 다시 올림(6.3). 유효한 담임이 없을 때만 미배정 |
| `notify_staff` | 감독 | 카드가 있음 | `notification_id` | `SAVE_FAILED`(참), `NOT_FOUND`(거짓) | 1번 다시 → 실패해도 카드는 받은함에 그대로 남음. 긴급·판단 필요 카드면 `warnings[]`에 `notify_failed`를 붙여 카드에서 눈에 띄게 하고, 이력에도 남김 |
| `search_documents` | 자료 | 요청한 기관의 자료만, 학부모면 원 전체 + 아이 반 자료 | `chunks[]` | `TOOL_TIMEOUT`·`UPSTREAM_UNAVAILABLE`(참), `VALIDATION_FAILED`·`NOT_FOUND`(거짓) | 1번 다시 → 실패하거나 근거가 없으면 추측하지 않고 담임 카드로 넘김(`no_evidence`) |
| `get_law_article` | 자료 | 법령 이름·조문이 있음 | `text`, `source_url`, `fetched_at` | `UPSTREAM_UNAVAILABLE`(참), `NOT_FOUND`(거짓) | 1번 다시 → 실패면 법령 인용 없이 초안을 쓰고, 카드에 '법령 확인 못 함' 표시 |
| `get_memory` | 기억 | 기억의 주인이 요청 담당자 | `memories[]`, `active_rules[]` | `SAVE_FAILED`(참) | 1번 다시 → 실패면 기억 없이 진행 |
| `propose_rule` | 기억 | 같은 주인·같은 이유 코드가 3번(최근 90일 안, 마지막 decline 뒤에 쌓인 새 기억만 셈). rule_json은 객체, after·before는 HH:MM(after < before), weekdays는 0(월)~6(일) 목록 | `rule_id`(이미 있으면 기존 ID) | `SAVE_FAILED`(참), `VALIDATION_FAILED`(거짓) | 1번 다시 → 실패면 제안만 되돌리고 tool_failed 기록(카드 거절·기억은 유지하고, 다음에 다시 셈) |
| `check_draft` | 검사 | 초안이 있는 카드·알림장 | 검사 결과를 저장 | `TOOL_TIMEOUT`·`UPSTREAM_UNAVAILABLE`(참) | 1번 다시 → 실패면 '검사 못 함'을 표시하고 사람 카드로 넘김 |
| `return_to_step` | 검사 | `check_attempts` < 2 | `attempt` | `INVALID_TRANSITION`(거짓, 3번째) | 3번째에는 오류를 내는 대신 사람 카드로 넘김(FR-08) |
| `find_consult_slots` | 코드 | 상담 요청이고 담임 일정이 있음 | `slots[]`(회차마다 최대 3개) | `TOOL_TIMEOUT`·`SAVE_FAILED`(참), `NOT_FOUND`(거짓) | 1번 다시 → 실패면 시간을 지어내지 않고 '지금 확인할 수 없음' 안내(30문항 YC-F01). 빈 목록이면 다른 날을 묻거나 담임 카드로 넘김 |
| `request_consultation` | 감독 | 상담 요청이 `needs_info` | `slots[]`, `request_status` | `SAVE_FAILED`(참), `INVALID_TRANSITION`(거짓) | 1번 다시 → 실패면 학부모에게 화면에서 다시 고르도록 안내 |
| `book_slot` | 코드 | 담임 확정 API 안에서만 | `booking_id` | `SLOT_TAKEN`·`SLOT_NOT_CHOSEN`(거짓), `SAVE_FAILED`(참) | 담임 화면에 409를 그대로 보여 주고 후보를 다시 내도록 안내 |
| `get_my_requests` | 감독 | 요청한 학부모 본인 것만 | `items[]` | `SAVE_FAILED`(참) | 1번 다시 → 실패면 '요청 목록 화면에서 확인' 안내 |
| `get_daily_note` | 감독 | 요청한 학부모의 아이, 보낸 알림장만 | `note` 또는 없음 | `NOT_FOUND`(거짓) | 없으면 '아직 안 보냄' 안내 |
| `find_saved_answer` | 감독 | 근거 문서가 모두 최신 | `saved_answer_id`, `similarity`, `sources_current` | `TOOL_TIMEOUT`(참) | 실패하면 원에 남은 답 없이 평소대로 처리 |

### 5.5 먼저 쓰는 도구 — 입력·결과·실패와 실행 전 확인

먼저 채우는 도구는 세 개다. 첫 시연인 알림장에 쓰는 도구와, 모든 요청이 거치는 사람 인계에 쓰는 도구다. 입력은 이름·타입·필수·허용값으로, 결과는 결과 ID·상태·업무상 의미로 적는다. 실패는 형식·권한·충돌·일시 오류로 나누고, 다시 시도하는지와 최대 횟수, 그 뒤에 할 행동과 화면 문구를 적는다.

알림장의 두 도구는 Function Calling 도구가 아니다. 알림장 그래프(`agents/graphs/daily_note.py`)가 모델에게서 JSON 한 덩어리를 받아 오는 호출이고, 저장·상태·이력은 백엔드 실행기(`apps/api/app/modules/daily_notes/runner.py`)가 맡는다. 그래프는 `DAILY_NOTE_WRITER=graph`일 때 쓴다. 기본값은 모델 없이 입력만 옮기는 대역이다. 서버는 두 도구를 실행하기 전과 결과를 저장하기 전에 5.3의 네 가지를 이렇게 확인한다.

| 확인 | 알림장에서 하는 일 |
| --- | --- |
| ① 입력·허용 도구 | 아이 줄 쓰기는 자료 AI 모델(`LLM_MODEL_DOCUMENT`)로, 검사는 검사 AI 모델(`LLM_MODEL_CHECKER`)로만 부른다. 반 입력은 3.19의 형식 검사를 통과한 값만 들어간다 |
| ② 사용자·소유권 | 담임의 현재 담당 반인지는 API가 먼저 본다(3.19 ⑤). 모델에 넘기는 입력은 백엔드가 그 기관·그 반의 아이, 그 아이 보호자의 그날 요청, 공개 범위가 맞는 식단만 골라 만든다. 모델의 답도 저장하기 전에 다시 본다. 입력에 없는 아이나, 다른 아이의 요청·입력에 없는 문서를 출처로 쓴 답이면 그 아이 알림장을 `draft_failed`로 바꾼다 |
| ③ 필요한 승인 | 두 도구는 초안과 확인 항목을 저장할 뿐 학부모에게 보내지 않는다. 학부모에게는 담임이 확인(3.21)하고 보내기(3.6)를 해야 나간다 |
| ④ 중복과 저장 결과 | 같은 반·같은 날짜의 작업은 하나뿐이다(3.19 ⑤). 저장하기 직전에 이 실행이 아직 최신인지 다시 확인해, 그 사이 다시 만들기가 시작됐으면 이 결과를 버린다. `ready`·`sent`이거나 담임이 고친 알림장은 덮어쓰지 않는다. 제한 시간(`DAILY_NOTE_WRITER_TIMEOUT`)이 지난 뒤 도착한 결과도 저장하지 않는다 |

#### 3.23.4 그림과 다를 수 있는 줄을 확인해요

자료를 올린 직후와 자료 상세의 일정 위에 같은 확인 칸이 보여요. 자료를 고칠 수 있는 원장·담임에게만 `reading_review: {lines: [{id, page, text, has_box}], notes: [글]}`를 줘요. 보호자에게는 `reading_review: null`로 보내고, 기존 중첩 칸의 기본값도 유지해요. 의심 줄마다 가린 그림 조각과 옮긴 글을 보고 ‘맞아요’ 또는 ‘고치기’를 눌러요. 저장하면 그 줄이 사라지고 모두 끝나면 확인 칸이 사라져요.

그림 주소는 `GET /documents/{document_id}/reading/{line_id}/image`예요. 상세 확인은 `read.json`만 읽고, 그림 주소는 해당 쪽의 JPEG만 읽어요. 원본 파일을 열지 않고 저장된 JPEG(글자 PDF는 가린 그림, 스캔·찍은 서류는 가리지 않은 그림)에서 가로 전체·위아래 여유를 둔 조각을 줘요. 자리가 없으면 가린 쪽 전체이며 누르면 크게 볼 수 있어요. 같은 자료 권한을 검사하고 `Cache-Control: private, no-store`로 응답해요.

확인·고치기는 `POST /documents/{document_id}/reading/{line_id}`에 `{text: null}`(맞아요) 또는 `{text: "고친 한 줄"}`을 보내요. 제목 줄은 위치 이름도 고치며 해당 조각의 그 줄만 바꿔요. 검색 값을 다시 만들고 일정·식단·자료 비교를 다시 읽을 줄에 세워요. 사람이 확인한 일정과 식단은 보존해요. 자료 행 잠금과 비공개 묶음의 처리 상태로 중복 결정을 막고 이미 처리한 줄은409예요. 같은 글이 여러 번 나오면 의심 줄의 쪽·같은 글의 순번과 box의 위아래 순서를 조각의 줄 순서에 맞춰 위치를 정해요. 한 곳에만 나오는 줄도 위치를 정하는 기준으로 써요. 그래도 하나로 확정하지 못하거나 읽기 작업이 진행 중이면409로 다시 확인하게 해요. 붙여 넣은 줄바꿈은 입력칸에서 빈칸으로 바꿔 한 줄로 저장해요. 고친 글은 업로드와 같은 시키는 말 검사를 받고, 이력에는 결정한 사람·시각·자료·쪽만 남기고 글은 적지 않아요. 새 표는 없어요.


#### 5.5.1 알림장 아이 줄 쓰기 — 자료 AI(`write()`)

프롬프트는 `agents/prompts/documents.md`의 '알림장 초안 쓰기' 절이다. 아이 메모가 있는 아이마다 부른다. 메모 없이 돌봄 요청만 있으면 모델 호출 없이 반 공통·돌봄 줄과 투약 확인을 만든다. 나중에 돌봄 외 요청 유형이 추가되면 그 요청은 기존 AI 작성 경로를 쓴다. 그래프의 `draft_daily_notes()`는 `ThreadPoolExecutor`로 아이별 쓰기·검사를 동시에 처리하고, `NOTE_DRAFT_CONCURRENCY`로 최대 동시 아이 수를 정한다(기본값 5, 최솟값 1). 한 아이 안에서는 쓰기→코드 검사→검사 AI→필요하면 다시 쓰기 순서로 진행하며, 결과 목록은 입력 아이 순서를 유지한다.

| 입력 | 타입 | 필수 | 허용값·설명 |
| --- | --- | --- | --- |
| `note_date` | string(date) | 필수 | 알림 날짜 |
| `classroom` | object | 필수 | `{ id, name }` |
| `activities`·`supplies` | string | 필수 | 반 활동(1~2,000자)·준비물(빈 문자열 가능) |
| `menu` | string 또는 null | 필수 | 그날 쓸 식단 본문. 없으면 null |
| `child_name`·`child_memo` | string | 필수 | 아이 표시 이름과 담임 메모. 메모가 없으면 `""` |
| `requests[]` | object[] | 필수 | `{ request_id, type, text, result_line }`. 투약·귀가는 제외하며 현재는 빈 목록이다. 나중에 추가되는 돌봄 외 요청만 전달한다 |
| `review_issues[]` | object[] | 필수 | 검사 AI가 돌려보낸 확인 항목. 처음에는 `[]` |

결과는 `{"child": "아이 메모 줄 또는 null", "requests": [{"request_id", "value", "answered"}]}`이다. 코드는 이 결과를 아이 메모 줄(출처 `teacher_input`)과 보호자 요청 줄(출처 `request`)로 바꾸고, 입력에 없는 `request_id`는 버린다. 반 공통 줄(`day`·`supplies`·`meal`)과 돌봄 줄(`medication`·`pickup`)은 코드가 만든다. AI가 임의로 돌봄 요청 ID를 답해도 버린다. 저장하고 나면 결과 ID는 아이별 알림장 ID(3.20 `items[].id`)가 된다. 상태는 확인 항목이 있으면 `needs_check`, 없으면 `draft`다. 업무상으로는 담임이 고치고 확인할 초안이 생겼다는 뜻이다.

| 실패 구분 | 언제 | 다시 하나 | 최대 횟수 | 그 뒤 | 담임 화면 문구 |
| --- | --- | --- | --- | --- | --- |
| 일시 오류 | 시간 초과·429·5xx·연결 오류 | 예 | 모델 호출 안에서 2번(1초 → 2초, 6.2) | 그 아이 알림장에 `draft_failed`를 남기고 담임에게 넘긴다. 다른 아이 초안은 그대로 저장한다 | "이 아이 초안을 만들지 못했어요. 다시 시도하거나 직접 써 주세요." |
| 형식 오류 | JSON이 아닌 답 | 예 | 1번 더 묻는다 | 위와 같다 | 위와 같다 |
| 요청 오류 | 모델 API의 400·401·403·422 | 아니요 | 0 | 위와 같다 | 위와 같다 |
| 소유권 | 입력에 없는 아이·요청·문서를 출처로 씀 | 아니요 | 0 | 저장 전 검사에서 그 아이를 `draft_failed`로 바꾼다 | "아이 메모 초안을 만들지 못했어요. 직접 확인해 주세요" |
| 충돌 | 실행 중에 다시 만들기가 시작됐거나 담임이 그 아이 알림장을 고치거나 확인함 | 아니요 | 0 | 이 실행 결과를 버리거나 그 아이를 건너뛴다 | 없음. 화면은 최신 상태를 다시 읽는다 |

시험은 `test_writer_fails_twice_gives_draft_failed`, `test_writer_retry_once_then_succeeds`, `test_transport_failure_is_not_asked_again_in_graph`, `test_model_retries_only_retryable_errors_with_backoff`(`tests/unit/test_daily_note_graph.py`)와 `test_one_child_failure_keeps_other_children_and_blocks_batch`, `test_regenerate_supersedes_active_writer_success_or_failure`(DB)다.

#### 5.5.2 알림장 초안 검사 — `check_draft`(검사 AI, `review()`·`code_checks()`)

프롬프트는 `agents/prompts/checker.md`의 '알림장: 메모와 대조한다' 절이다. 5.5.1이 아이 한 명의 줄을 쓸 때마다 부른다.

| 입력 | 타입 | 필수 | 허용값·설명 |
| --- | --- | --- | --- |
| `activities`·`supplies`·`menu` | string(`menu`는 null 가능) | 필수 | 5.5.1과 같다 |
| `child_memo` | string | 필수 | 담임 메모 |
| `requests[]` | object[] | 필수 | 5.5.1과 같다 |
| `draft[]` | object[] | 필수 | 5.5.1이 쓴 줄 `{ key, label, value, source }`. 코드가 만든 투약·귀가 줄은 제외한다 |

모델의 결과는 `{"checks": [{"item_key", "kind", "problem", "action", "sentence"}]}`이다. `problem`(무엇이 문제인지)과 `action`(선생님이 할 일)은 검사 AI가 한 줄씩 자기 말로 쓰고, `kind`는 화면에 띄울 행동 버튼 종류로 `not_in_memo`·`sensitive`·`other_child`·`date_check`·`absent` 중에서 고른다. 여기에 코드가 다른 아이 이름(`other_child`), 돌봄 외 요청 누락(`request_missed`), 투약 요청 사람 확인(`sensitive`, 제목은 투약 문장)을 더한다. 이렇게 합친 항목을 `open_checks[] { id, item_key, kind, problem, action?, sentence, request_id? }`로 저장한다. 결과 ID는 확인 항목 ID(`open_checks[].id`, 저장할 때 UUID로 바꾼다)이고, 항목이 하나라도 있으면 알림장 상태는 `needs_check`다. 업무상으로는 담임이 보내기 전에 꼭 봐야 할 곳이라는 뜻이다. 항목이 남아 있으면 발송이 잠긴다(3.19.1).

`not_in_memo`는 검사 AI가 아이 메모 줄을 메모·반 공통·식단과 대조해 근거 없는 사실·이유·평가나 반 활동을 그 아이가 했다는 서술을 찾은 결과다. 병명·"괜찮아요" 같은 낱말을 고정 금지어 목록과 대조하는 코드는 없다. `code_checks()`는 메모·아이별 초안에 있는 다른 아이 이름과 돌봄 외 요청의 출처 누락을 검사하고, 초안에 옮긴 투약 요청에는 `sensitive`를 남긴다. 메모 줄이 빠졌는데 빠질 이유(`other_child`·`absent`)가 없고 코드가 넣은 돌봄 줄(`key`가 `medication`·`pickup`, `source.type=request`)도 없거나, 요청 줄이 아이 메모 줄과 같은 문장이면 코드가 고쳐 쓰지 않고 내부 신호로 자료 AI에 돌려보낸다(최대 2번, 그 뒤 `return_limit`). 코드가 돌봄 줄을 넣었는데 아이 줄이 비면 작성 AI에게 한 번 더 묻는다(메모에 투약·귀가 말고 다른 내용이 있으면 아이 줄에 쓰게). 그 뒤에도 비우면 투약·귀가뿐인 메모로 보고 다시 쓰기 한도로 보내지 않는다. 내부 신호는 `open_checks`에 넣지 않는다. 쓰기·검사 실패는 `draft_failed`·`check_failed`이며, 백엔드는 작성기가 준 `return_limit`도 확인 항목으로 보존한다(3.7·3.20·3.21).

| 실패 구분 | 언제 | 다시 하나 | 최대 횟수 | 그 뒤 | 담임 화면 문구 |
| --- | --- | --- | --- | --- | --- |
| 일시 오류·요청 오류 | 5.5.1과 같다 | 5.5.1과 같다 | 5.5.1과 같다 | 검사를 통과로 치지 않고 `check_failed`를 남긴 채 담임에게 넘긴다. 이미 쓴 초안은 지우지 않는다 | `problem` "메모와 대조하는 검사가 끝나지 않았어요." · `action` "직접 읽고 확인해 주세요." |
| 형식 오류 | JSON이 아니거나 `checks` 목록이 없음 | 예 | 1번 더 묻는다 | 위와 같다 | 위와 같다 |
| 허용 밖 값 | `kind`가 다섯 값 밖 | 아니요 | 0 | `problem`이 있으면 일반 확인(`sensitive`)으로 살리고, 없거나 코드 몫 종류(`request_missed`·실패·한도)면 그 항목만 버린다 | 검사 AI의 `problem` |
| 고칠 수 있는 문제 | `not_in_memo`·`request_missed`가 나옴, 메모 줄이 이유 없이 빠짐, 요청 줄이 메모 줄과 같음 | 예. 5.5.1로 돌려보낸다(`review_issues`) | 2번 | 그래도 남으면 확인 항목에 `return_limit`을 더해 넘긴다 | 항목마다 `problem`·`action` 문장 |

시험은 `test_checker_fails_twice_gives_check_failed_and_keeps_draft`, `test_returns_stop_after_two_and_leave_check`, `test_missing_request_is_returned_then_fixed`, `test_unknown_kind_from_checker_keeps_problem_as_general_check`, `test_request_line_repeating_child_line_goes_back_to_writer_not_overwritten`(`tests/unit/test_daily_note_graph.py`)다.

#### 5.5.3 사람 인계 카드 — `create_card`

아래는 모델에게 보이는 정의다. 백엔드가 채우는 값(`request_id`·`kind`·`assignee_id`)은 정의에 넣지 않는다. `description`은 모델이 이 도구를 언제 쓸지 판단하는 근거이므로 구체적으로 쓴다.

```json
{
  "name": "create_card",
  "description": "학부모 문의·민원을 담임(또는 원장) 받은함에 사람 확인 카드로 올린다. 자동 회신 대신 쓴다. 근거가 없거나 문서끼리 다르거나 위험해 보이면 반드시 이 도구로 사람에게 넘긴다.",
  "parameters": {
    "type": "object",
    "properties": {
      "request_type": { "type": "string", "enum": ["inquiry", "complaint"] },
      "topic_key": { "type": "string", "enum": ["safety", "meal", "teacher", "belongings", "fee", "pickup_bus",
                                                 "peer_conflict", "health_hygiene", "photo_record", "communication", "other"] },
      "summary": { "type": "string", "maxLength": 300 },
      "urgency": { "type": "string", "enum": ["normal", "urgent"] },
      "escalate_to_director": { "type": "boolean" }
    },
    "required": ["request_type", "topic_key", "summary", "urgency", "escalate_to_director"],
    "additionalProperties": false
  }
}
```

입력의 이름·타입·허용값은 위 정의에 있다. 모델은 다섯 칸만 채우고, `request_id`·`kind`·`assignee_id`는 백엔드가 지금 요청에서 꺼내 채운다(5.3 ③). 이 도구는 요청이 아직 끝나지 않았을 때(`received`·`classified`·`assigned`·`needs_info`) 부른다. 근거 없음·문서 충돌·민원에 해당하면 반드시 이 도구로 사람에게 넘긴다.

결과는 `{"ok": true, "data": {"card_id": "…"}, "trace_id": "…"}`이고, 결과 ID는 `card_id`다. 카드는 담당 담임이 있으면 `pending`, 없으면 `unassigned`이고, 요청은 `awaiting_review`가 된다. 긴급·판단 필요이거나 세 번째 반복 민원이면 원장 보고 카드도 만들고, 요청은 `escalated`가 된다. 업무상으로는 사람이 확인할 카드가 받은함에 생겼고, 학부모에게는 아직 답이 나가지 않았다는 뜻이다.

| 실행 전 확인 | `create_card`에서 하는 일 |
| --- | --- |
| ① 입력·허용 도구 | 감독·자료 AI만 부른다(5.4). 인자는 위 정의로 다시 검사한다 |
| ② 사용자·소유권 | 학부모 요청에서 나온 호출이면 그 학부모가 볼 수 있는 범위 안에서만 만든다. 요청·기관·반은 모델 인자가 아니라 백엔드 값으로 정한다 |
| ③ 필요한 승인 | 카드는 사람 확인을 기다리는 일이라 승인 없이 만든다. 학부모에게 나가는 일은 담임 결정 API만 한다(5.3 ④) |
| ④ 중복과 저장 결과 | 요청 행을 잠근 뒤, 같은 요청에 카드가 이미 있으면 새로 만들지 않는다 |

| 실패 구분 | `code` | `retryable` | 최대 횟수 | 그 뒤 | 학부모 안내 |
| --- | --- | --- | --- | --- | --- |
| 형식 | `VALIDATION_FAILED` | 거짓 | 0 | 사람 카드로 넘긴다(5.4 기본) | — |
| 권한·소유권 | `FORBIDDEN_SCOPE`·`NOT_FOUND` | 거짓 | 0 | 위와 같다 | — |
| 충돌 | `INVALID_TRANSITION`(이미 끝난 요청) | 거짓 | 0 | 카드를 만들지 않는다 | — |
| 일시 오류 | `SAVE_FAILED` | 참 | 1 | 그래도 실패하면 실행기나 점검 작업이 담당자 없는 카드를 만든다(6.3) | "말씀하신 내용은 받았는데 선생님께 넘기는 중에 저장 오류가 났어요. 확인이 늦어질 수 있으니 급하시면 원으로 전화 주세요." |

쓰기 응답이 끊겼다면 카드가 이미 저장됐을 수 있다. 그래서 다시 부르기 전에 그 요청에 카드가 있는지 먼저 확인한다. 지금 실행기와 점검 작업도 요청을 잠근 뒤 카드가 있는지 다시 읽고 나서 카드를 만든다.

**지금 코드.** 요청 처리 입구는 `apps/api/app/modules/requests/agent_stub.py`다. 기본 설정은 낱말 분류·대역 초안이고, `LLM_MODEL_SUPERVISOR`를 채우면 모델 분류 제안을 검증하며 `ANSWER_WRITER=graph`면 자료·검사 AI를 호출한다. 요청 처리 실행기 안의 모델이 이 `create_card` 도구 계약을 직접 호출하는 경로는 아직 없다. T43 협업 그래프는 `REQUEST_COLLAB_GRAPH=1`일 때 실행기에 연결된다(`apps/api/app/modules/requests/graph_agent.py`). 바깥 AI(MCP 클라이언트)는 T44 MCP 서버의 `create_card` 도구(PR #498)로 사람 카드를 만들 수 있다. 대역은 이 도구를 부르지 않고 `new_card()`로 카드를 바로 저장한다. 저장 중 예외가 나면 실행기(`runner.py`)는 모델을 다시 부르지 않고 코드 규칙 `request_rules.classify(type, body)`로 주제·긴급도·위험 등급·종류를 다시 저장한다. 정상 경로와 같은 쿼리로 현재 유효한 담임을 골라 초안 없는 회신 카드를 배정한다. 일반은 `awaiting_review`와 담임 `new_card` 알림, 긴급·판단 필요는 원장 보고 카드·`escalated`와 담임·원장 위험 알림으로 넘긴다. 유효한 담임이 없을 때만 회신 카드가 `unassigned`다. 이때 이력에는 실패 원인과 상관없이 `tool_failed`·`UPSTREAM_UNAVAILABLE`로 기록된다. 위 학부모 안내 문장도 아직 코드에 없어서, 학부모 화면에는 상태 표시 이름만 보인다(6.7 마지막 사례). 시험은 `test_agent_failure_preserves_request_and_hands_off_without_private_error`, `test_stub_transaction_rolls_back_then_handoff_once`, `test_sweep_exact_age_states_card_exclusion_and_concurrent_idempotency`(`tests/integration/db/test_requests.py`)다.

### 5.6 호출 흐름

아래는 요청 하나가 거치는 순서다. 모든 단계가 같은 `trace_id`를 이어 쓰므로, 로그와 LangSmith에서 요청 하나의 흐름을 한 번에 따라갈 수 있다.

| 순서 | 누가 | 하는 일 | 쓰는 도구·API |
| --- | --- | --- | --- |
| 1 | 화면 → API | 인증, 입력 형식 검사, 요청 저장, 202 응답 | `POST /requests` |
| 2 | 감독 AI | 유형·급한 정도·위험 등급·주제·`out_of_scope_kind`를 분류하고 빠진 정보 확인. 아래 5.7의 고정 안내 대상 문의는 여기서 안내를 남기고 끝냄 | `route_request` |
| 3 | 자료 AI · 코드 · 기억 AI | 문의면 근거를 찾아 초안 작성, 상담이면 후보 계산, 거절 이력은 기억에서 조회 | `search_documents`·`get_law_article`·`find_consult_slots`·`get_memory` |
| 4 | 검사 AI | 출처·날짜·대상·누락·민감정보를 대조하고, 최대 2번까지 앞 단계로 돌려보냄 | `check_draft`·`return_to_step` |
| 5 | 감독 AI | 사람 확인 카드를 만들고, 긴급이거나 3번째 반복된 민원이면 원장에게 보고 | `create_card`·`notify_staff` |
| 6 | 흐름 멈춤 | 카드가 사람 결정을 기다림(LangGraph interrupt, 체크포인트는 `cards.graph_thread_id`) | — |
| 7 | 담임·원장 → API | 결정을 보내면 서버가 역할·범위·판·상태를 확인하고 승인 기록을 남김 | `POST /cards/{id}/decisions`·`bookings` |
| 8 | 서버 | 회신 발송·예약 확정·알림 보내기, 이력 기록 | `book_slot`(확정 API 안), 알림 발송기 |

### 5.7 업무 흐름 세 개 — 경로·도구·권한·DB 상태

**교직원 자유 지시.** `POST /staff/instructions`는 먼저 담당 업무와 실제 사고 여부를 확인한다. 위험이 의심되는 문장은 다시 확인하고 응답 실패 시 검토함에 보류한다. 지정 업무에도 같은 권한 검사를 적용한다.

**투약 요청의 긴급 여부.** 투약 배경에 과거 상처를 적었으면 현재 위험인지를 재확인한다. 현재 사고가 있거나 재확인에 실패하면 기존 즉시 보고 경로를 사용한다. 투약 원문과 처리 권한은 유지된다.

**민원 답의 근거.** 통신문과 운영 규정에 더해 식단표와 일정표에 적힌 내용을 인용할 수 있다. 표기만으로 실제 제공 식단이나 행사일을 확정하지 않는다. 아이 개인 기록·사진·투약·귀가 조회와 예보는 허용하지 않는다.

**선택한 종류와 본문이 다른 경우.** 접수 유형은 유지한다. 글에 담긴 일만 검토함에 남기며, 문의와 민원은 기존 회신 카드에서 한 번만 작성한다. 후속 업무만 있는 접수는 해당 업무를 선생님이 검토한다. 민원으로 접수한 글에는 문의와 섞여 있어도 개인 기록을 쓰지 않는다.

**권한 밖의 일과 독립된 질문.** 타인 정보가 없어도 답할 수 있는 질문은 혼합 접수에서 별도로 검토한다. 다른 선생님과의 상담처럼 유치온이 할 수 없는 부탁이 섞이면 그 부탁만 안내하고, 함께 적은 상담·문의·투약·귀가는 접수 종류와 상관없이 담임에게 남긴다. 어느 말이 그 부탁인지 원문에서 찾지 못하면 AI 초안 없이 글 전체를 담임에게 넘긴다. 실제 유출이 확인되면 긴급 보고하고, 불분명하면 사적 자료를 열지 않고 사람에게 넘긴다.

**이어 쓴 글의 긴급 여부.** 이미 답한 보호자 글과 교사 답은 현재 글의 뜻을 이해하는 데만 쓴다. 해결된 일과 달리 계속되는 위험과 아무도 확인하지 않은 위험은 보고 대상으로 남는다.

**아이 하루의 근거.** 문의에서 접수·자료 찾기가 고른 날짜의 발송본과 관찰만 읽는다. 활동 자료를 선택한 날은 발송본이 없을 때만 확인된 아이 사진에 연결된 반 활동 글을 쓴다. 사진 자체는 보내지 않는다.

**자료 검색.** 문서만 선택한 경우에도 항목별 검색어를 사용한다. 보완 검색에서는 현재 질문의 원문과 앞글을 검색어당 100자 이내로 나누어 최대 네 개까지 사용한다.

**자료 날짜.** 상대 날짜는 질문을 받은 한국 날짜를 기준으로 해석한다. 기간은 양 끝을 포함하며 마감일 하루로 대체하지 않는다. 이어 묻는 질문에서 날짜가 생략돼도 앞글의 날짜를 사용할 수 있다. 도구는 현재 질문 구절의 출처와 종류별 조회 가능 기간을 검증한다.

**일부만 답할 수 있는 문의·민원.** 초안(`draft.text`)에는 원문 인용을 확인한 사실과 아직 확인할 항목에 대한 안내가 함께 들어간다. 검사 AI는 실제 질문과 자료를 함께 보고 미답 안내의 뜻을 대조한다. 소수점과 날짜 안의 마침표는 근거 실패로 세지 않는다. 교직원에게만 보이는 메모와 구분하며 발송은 담임의 검토를 거친다.

**사람에게 넘기고 자동 답변하지 않는 기준.** 다음 경우에는 학부모에게 답을 보내지 않고 사람 카드로 넘긴다. 긴급(`risk_level = urgent`)인 문의·민원과 문서 충돌은 초안 없이 넘긴다. 근거 없음(`no_evidence`)은 검사 AI를 통과한 솔직한 답만 초안에 싣고, 통과하지 못하면 빈 초안으로 넘긴다. **글이 빈 카드도 왜 비었는지는 항상 같이 간다(v0.22.11).** 근거 없음·충돌이면 `check_result.issues[].problem`에는 코드가 확인한 사실(`자료에서 근거를 찾지 못했어요.`·`자료끼리 내용이 달라요.`)만 들어간다. 작성 AI가 담임에게 쓴 사정(무슨 자료를 찾아봤고 무엇이 없었는지·어느 자료가 서로 다른지, 300자까지, 민감정보 가림)은 검사를 거치지 않은 글이라 `draft.teacher_note`에 따로 실리고, 화면은 검사 AI 지적과 구분해 'AI 메모(확인 전)'로 보여 준다. 근거가 없을 때 AI가 쓴 솔직한 답("자료에서 확인하지 못했어요. 선생님이 확인한 뒤 알려 드릴게요")은 검사 AI가 지어낸 말이 없다고 통과시킨 경우에만 `draft.text`에 실린다(`check_result.passed`는 그대로 false라 고쳐서만 보낼 수 있다). 통과하지 못하면 글은 비우고 검사 AI의 지적을 `issues` 뒤에 붙인다. 다시 쓰다가 오류로 멈추면 앞 초안이 걸린 지적 뒤에 오류 한 줄을 붙이고 앞 초안의 `teacher_note`를 남긴다. 앞 초안 글은 검사 한도와 같은 규칙으로 남기거나 비우며 `passed`는 false다. 충돌은 어느 쪽도 단정하지 않게 글을 비운다. 자료 검색·작성 오류, 3분 초과(6.1)처럼 AI가 답을 내지 못한 카드에는 코드가 아는 사실 한 줄이 같은 자리에 들어간다. 긴급은 초안도 `check_result`도 없고 위험 종류(`risk_category`)가 사정이다. 검사 AI가 2번 돌려보낸 뒤에도 통과하지 못했거나(3번째, FR-08) 검사 AI가 답하지 못한 경우에는 사람 카드로 넘기되 **인용이 확인된 마지막 초안 글은 지우지 않는다.** 카드에 `draft.text`와 `check_result.passed=false`·지적(`issues`, 검사를 못 했으면 `검사하지 못했어요.`)이 같이 가고, 담임은 고친 글로만 보낼 수 있다(3.3 `approve` 409). 초안에 민감정보 형식이 있거나 검사 지적이 민감정보면 지금처럼 글을 비운다. 근거가 있다고 했는데 인용문이 자료와 글자 그대로가 아니면 남은 횟수 안에서 다시 쓰게 하고, 끝까지 안 맞으면 초안 없는 카드에 `인용문이 자료와 글자 그대로 맞지 않았어요.`를 남긴다. 판단 필요(`uncertain`)는 초안을 미리 써 두지만, 담임·원장이 일반이나 긴급으로 다시 분류하기 전에는 승인할 수 없다(3.3). 권한 밖 요청은 아래 고정 안내 조건을 먼저 확인하고, 조건에 맞지 않으면 평소 담임 흐름을 따른다. 권한 밖 자료는 읽지 않으며, 카드도 현재 사용자의 범위 안에서만 만든다. 내용에 대한 답은 담임 결정 API가 승인 기록(`approvals`)을 남긴 뒤에만 나간다(5.3 ④). 못 하는 일에 대한 고정 안내는 아래 조건에서 승인 없이 남긴다. 접수 안내와 정보 되묻기는 여기서 말하는 답변 발송과 구분한다. **원에 남은 답도 예외가 아니다.** 원에 남은 답은 담임이 이미 승인해 저장해 둔 문의 답이다(FR-20). 감독 AI가 `find_saved_answer`로 찾은 답의 `similarity`가 기준 이상이고 `sources_current = true`이며 요청이 긴급·판단 필요가 아니면, 그 답과 출처를 담임 카드의 답변 초안으로 쓴다. 학부모에게는 담임이 승인한 뒤에 나가고, 어느 답을 썼는지는 이력에 `saved_answer_id`로 남긴다. `similarity` 기준값은 평가 뒤에 정한다.

**권한 밖 고정 안내(Y-098).** 감독 AI 제안을 검증한 `out_of_scope_kind`는 `payment`·`others_privacy`·`other_family`·`other_teacher`·`harmful_request` 또는 null이다. `other_teacher`는 다른 반 선생님뿐 아니라 원장·원감처럼 담임이 아닌 사람을 상대로 짚은 상담이다. 권한 밖인지와 종류는 감독 AI가 정하고(우리 아이 일이나 안전·건강이 섞이면 `null`로 두라는 원칙을 지침에 준다), 코드는 값이 목록 안인지만 본다. 긴급·판단 필요면 바로 안내하지 않는다. 모델이 없거나 실패했을 때만 낱말 대역(`request_rules.scope_kind`)이 정규식으로 종류를 잡고, 이때 주제(`topic_key`)가 `peer_conflict`·`safety`·`health_hygiene`이거나 본문에 “우리 아이”·“우리 애”·“저희 아이”가 있으면 종류를 두지 않는다. 예를 들어 “다른 아이랑 다퉜다는데 무슨 일인지 알려주세요”는 갈등 주제로 담임에게 간다. 조건을 통과한 문의만 아래 고정 문구를 `request_messages(sender_type='agent', sender_id=null)`로 남기고 `sent_or_booked`로 둔다. 담임 승인 카드·승인 기록은 만들지 않고 `out_of_scope_answered` 이력의 `detail.kind`에 종류를 남기며, 학부모에게 `sent_or_booked` 알림을 보낸다. DB 기본 입구에서는 자료·검사 AI와 공공 자료 조회를 건너뛴다. 응답 메시지는 `sender_role=null`이다.

설계 A에서 원비·특성화비·환불에 관한 문의·부탁·불만은 H7 자동 안내로 끝내지 않는다. 문의·민원에는 원장 담당의 빈 회신 카드를 만들고 `원비·환불 문의는 원장님이 직접 답해 드릴게요.`라고 안내한다. 상담의 원비 항목은 담임 시간 제안을 유지하면서 원장 보고 카드와 `원비·환불 문의는 원장님께 전해 드렸어요.` 안내를 더한다. 긴급이면 기존 긴급 보고를 우선하고 안내 약속은 보내지 않는다. 돈 항목을 분명히 나누지 못한 복합 글은 문의·민원 부분을 원장에게 남기되 투약·하원·상담 항목은 기존 흐름을 유지한다. 원장 계정이 없으면 회신 카드는 미배정으로 두고 약속 안내를 보내지 않는다.

| `out_of_scope_kind` | 학부모 대화에 남기는 고정 문구 |
| --- | --- |
| `payment` | 유치온에서는 원비 결제를 하지 않아요. 원비는 원에서 안내한 기존 방법으로 문의해 주세요. |
| `others_privacy` | 다른 가정의 연락처 같은 개인정보는 알려 드릴 수 없어요. |
| `other_family` | 다른 가정의 요청이나 내용은 볼 수 없어요. 우리 아이 일이라면 다시 적어 주세요. |
| `other_teacher` | 상담은 담임 선생님과 잡을 수 있어요. |
| `harmful_request` | 아이 돌봄과 관계없는 위험하거나 해로운 요청은 도와드릴 수 없어요. |

상담은 같은 보호 조건을 통과한 `other_teacher`일 때만 안내 메시지를 더하고, 담임 `consult_slots`·시간 선택·예약 확정은 그대로 둔다. 그 밖의 상담과 모든 민원은 이 종류를 바로 안내에 쓰지 않는다. 안내 뒤 학부모가 글을 더 남기면 3.10 규칙에 따라 초안 없는 담임 회신 카드가 생긴다(담임이 없으면 미배정·원장 알림). 교직원은 요청 이력·대화를 볼 수 있다. 공용 HTTP 시험은 `test_out_of_scope_*`와 `test_followup_to_cardless_answer_creates_empty_reply`, DB 중복 실행·트랜잭션 시험은 `tests/integration/db/test_requests.py`의 `test_out_of_scope_*`다.

**위험 등급은 문의·상담·민원에 함께 붙는다.** 보호자 글을 받는 이 세 유형에는 같은 규칙으로 위험 등급(일반·긴급·판단 필요)을 매기고, 투약·귀가에는 붙이지 않는다(기획서 FR-03). 규칙이 같으니 문의도 긴급이나 판단 필요로 나오면 민원과 같은 길로 간다. 담임 카드와 원장 보고 카드를 만든 뒤 요청을 `escalated`로 둔다. 긴급은 자료·검사 AI를 부르지 않고 초안 없이 넘기고, 판단 필요는 초안을 써 두되 다시 분류하기 전에는 승인을 막는다. 상담은 다르다. 시간 고르기(`consult_slots`, 요청 `needs_info`)와 담임 확정은 그대로 두고, 원장 보고 카드와 위험 알림만 더한다. 위험 알림은 민원 때와 마찬가지로 담임과 원장이 받고, 원장 보고 카드는 담임이 예약을 확정하거나 상담을 반려할 때 함께 닫힌다(3.4). 위험 등급은 감독 AI가 정하고(판단 필요면 이유 한 줄 `risk_reason`도 쓴다), 코드는 값이 목록 안인지만 본다. 코드가 지키는 선은 둘이다. 아이 몸에 해가 간 표현(다침·피·때림·학대 등, `request_rules.child_harm`)이나 AI가 옮긴 위해 구절(`harm_quote`)이 있는데 AI가 긴급으로 보지 않았으면, 그 문장과 글 전체를 주고 '선생님이 살피거나 경위를 알아봐야 할 일이 실제로 있었나'를 한 번 다시 묻는다. 예·응답 실패·형식 오류는 긴급이고, 분명한 아니요일 때만 첫 판단을 따른다. 첫 답이 아이 안전의 긴급이거나 위험 종류가 비어 있는 긴급일 때도 새 글 전체(앞 위험이 있으면 그 구절과 새 글)로 한 번 확인하며, 분명한 아니요일 때만 전체와 항목을 일반으로 내린다. 개인정보 등 다른 종류의 긴급과 가려서 다 볼 수 없는 글은 그대로 둔다. 투약의 첫 긴급도 새 글 전체로 한 번 확인하고 분명한 아니요일 때만 일반으로 둔다. AI를 쓰지 못하는 길에서는 다친 표현만으로 긴급이다. AI가 올린 위험은 낱말로 내리지 않는다. 낱말 대역(`apps/api/app/core/request_rules.py`)은 모델이 없거나 실패했을 때와 모의 API에서만 쓰며, 낱말 하나가 아니라 '안전을 확인'·'신고하겠'·'경찰에'·'유출' 같은 짧은 구를 본다. 민원을 '안전'·'신고'·'개인정보' 낱말 하나로 긴급으로 올리던 규칙과, 본문의 '판단 필요' 글자로 등급을 정하던 규칙은 없앴다. 대역은 판단 필요를 만들지 않는다. 시험은 `test_risk_words_by_phrase_for_every_guardian_request_type`·`test_single_words_do_not_raise_risk_in_fallback`(`tests/unit/test_request_rules.py`), `test_child_harm_line_raises_model_risk`(`tests/unit/test_request_supervisor.py`), `test_high_risk_handoff_has_two_cards_and_no_automatic_reply`·`test_risky_consultation_keeps_slot_flow_and_adds_director_report`(`tests/integration/api/test_complaints.py`), `test_risky_inquiry_skips_answer_model_and_saves_risk`(`tests/integration/db/test_request_risk_types.py`)다.

아래 표의 API 경로 앞에는 모두 `/api/v1`을 붙인다. 도구의 전체 입력·출력은 계약표 4장을, 실행 조건과 실패 코드는 5.4를 따른다. 표의 도구 호출은 설계상의 계약이고, 모의 API는 같은 흐름을 메모리 안에서 흉내 낸다. DB 제약은 DB 스키마 설계서(T09)를 기준으로 한다.

**문의 답변**

| 단계 | 누가 | API·도구 | 입력 → 출력 | 권한(누가 할 수 있나) | DB 상태 변화(`requests.status`·`cards.status`·제약) | 실패하면 |
| --- | --- | --- | --- | --- | --- | --- |
| 접수·분류 | 학부모·감독 AI | `POST /requests`, `route_request` | `client_request_id`, `type=inquiry`, `body`, `child_id` → `request { id, status, stream_url }` | 학부모 본인 아이, 기관·반은 서버가 채움 | 요청 `received → classified → assigned`, `(requester_id, client_request_id)` 유니크 | 역할이 틀리면 403 `FORBIDDEN_ROLE`, 남의 아이면 404 `NOT_FOUND`. 같은 제출이 다시 오면 200 + 기존 요청 |
| 근거·검사 | 자료·검사 AI | `search_documents`, `check_draft` | `kindergarten_id`, `doc_type`, `query` → `chunks[]`; `card_id` → 검사 결과 | 기관·아이 반 자료만, AI 허용 목록(5.3 ①) | `cards.kind=reply_draft`, 카드 `pending`, `cards.draft`·`card_evidence`·`check_result` 저장 | 긴급·충돌은 초안 없이, 근거 없음은 검사를 통과한 솔직한 답만 싣고(아니면 빈 초안), 검사 한도·검사 실패는 인용이 확인된 초안을 불합격 표시와 함께 남겨 사람에게 넘김(5.7 기준) |
| 사람 카드·알림 | 감독 AI | `create_card`, `notify_staff`, `GET /cards/{card_id}` | `request_type`, `topic_key`, `summary`, `urgency`, `escalate_to_director=false` → `card_id`; `card_id`, `reason` → `notification_id` | 담당 담임, 담당이 없으면 미배정 | 요청 `awaiting_review`, 카드 `pending`(담당이 없으면 `unassigned`), `cards.due_at` 저장 | 저장 실패는 6.3을, 알림 실패는 5.4의 `notify_failed` 규칙을 따름 |
| 승인·회신 | 담임 | `POST /cards/{card_id}/decisions`, `GET /requests/{request_id}` | `version`, `decision=approve` 또는 `edit_approve`, `edited_content` → 카드·요청 상태, 학부모 회신 | 담임이 승인한 뒤 발송(5.3 ④) | 요청 `approved → sent_or_booked`, 카드 `approved → done`, `approvals (card_id, card_version)` 유니크 | 409 `CARD_VERSION_CONFLICT`·`ALREADY_DECIDED`. 본문 없이 승인하면 409 `INVALID_TRANSITION` |

**상담 예약**


| 단계 | 누가 | API·도구 | 입력 → 출력 | 권한(누가 할 수 있나) | DB 상태 변화(`requests.status`·`cards.status`·제약) | 실패하면 |
| --- | --- | --- | --- | --- | --- | --- |
| 접수·후보 | 학부모·감독 AI·코드 | `POST /requests`, `route_request`, `find_consult_slots` | `type=consultation`, `body`, `child_id` 등 → 요청; `teacher_id`, `date` → `slots[]`(최대 3개) | 본인 아이·담임 일정, 기관·반은 서버가 확인 | 요청 `received → classified → assigned → needs_info`, `consult_slots` 카드 `pending`, 후보 `proposed` | 후보 조회가 실패하면 1번 다시 부르고, 그래도 실패하면 시간을 지어내지 않음(5.4) |
| 가능한 시간 체크 | 학부모·감독 AI | `POST /requests/{request_id}/slot-choices`; 대화에서는 `request_consultation` | 화면 `slot_ids[]`; 도구 `teacher_id`, `date`, `time`, `topic?` → `slots[]`, 요청 상태 | 요청한 학부모만. 예약을 확정할 권한은 없음 | 후보 `chosen_by_parent` + `chosen_at`, 요청 `awaiting_review`, 카드 `pending` 유지 | 맞는 시간이 없으면 `none_fit` + `preferred_times`의 겹침·거리 순으로 후보를 다시 계산하고 담임에게 `parent_message`. 고른 후보는 24시간이 지나면 `proposed`로 풀림 |
| 담임 확정 | 담임·코드 | `POST /cards/{card_id}/bookings`, `book_slot` | `version`, `slot_id`; 도구 `slot_id`, `confirmed_by` → `booking_id`, API `booking { id, room, period }` | 카드 담당 교사만(다른 반 재배정 포함). 원장은 대신 확정하지 못함 | `approvals` 저장 후 요청 `approved → sent_or_booked`, 카드 `done`, 예약과 선택된 후보 `confirmed`. 요청당 확정 예약은 하나, 상담실과 담임 시간이 겹치지 않게 하는 배제 제약 | 409 `SLOT_NOT_CHOSEN`·`SLOT_TAKEN`·`CARD_VERSION_CONFLICT`. 확정 충돌은 해당 후보만 폐기하고 재제안·요청 needs_info·학부모 알림·slot_conflict_reproposed 저장 후 409 |

**긴급 민원 사람 인계**

| 단계 | 누가 | API·도구 | 입력 → 출력 | 권한(누가 할 수 있나) | DB 상태 변화(`requests.status`·`cards.status`·제약) | 실패하면 |
| --- | --- | --- | --- | --- | --- | --- |
| 분류·카드 두 장 | 학부모·감독 AI | `POST /requests`, `route_request`, `create_card` | `type=complaint` → `risk_level=urgent`, `risk_category`; `escalate_to_director=true` → `card_id` | 학부모 본인 아이. 위험 등급은 감독 AI가 분류한 뒤 사람이 판단 | 요청 `received → classified → assigned → escalated`, 초안 없는 `reply_draft` + `director_report` 카드 `pending`, 원장 보고 카드는 담당자 필수 | 분류·저장이 실패하면 재시도한 뒤 사람에게 인계(5.4·6.3). 자동 회신 없음 |
| 알림·상세 | 감독 AI·교직원 | `notify_staff`, `GET /cards`, `GET /cards/{card_id}` | `card_id`, `reason` → `notification_id`; 상세 `warnings[]`·`timeline[]` | 담임은 우리 반, 원장은 원 전체 | 요청 `escalated` 유지, 알림 `dedupe_key` 유니크·`deliver_after`(6.6) | 알림이 실패해도 카드는 유지. 긴급·판단 필요 카드에 `notify_failed`를 붙이고 실패 이력을 남김 |
| 사람 지시·재분류 | 원장·담임 | `POST /cards/{card_id}/instructions`, `POST /cards/{card_id}/reclassify` | 지시 `version`, `instruction` → 상태; 재분류 `version`, `risk_level`, `risk_category`, `reason` → 요청 | 지시는 원장만, 다시 분류는 담임·원장(원장 보고 카드는 원장만) | 지시: `approvals.decision=instruct`, 원장 보고 카드면 `done`, 요청 `awaiting_review`. 그 밖의 글이면 판만 올리고 상태는 그대로. 판단 필요 민원도 같은 인계 경로를 따르고, 긴급으로 재분류하면 `escalated` | 403 `FORBIDDEN_ROLE`, 409 `INVALID_TRANSITION`·`CARD_VERSION_CONFLICT` |
| 직접 작성·승인 | 카드 담당 담임 또는 본인에게 배정된 원비·환불 회신 카드의 원장 | `POST /cards/{card_id}/decisions` | `version`, `decision=edit_approve`, `edited_content.text` → 회신 | 원장이 직접 맡은 원비·환불 회신 카드는 원장이 보낼 수 있고, 담임 담당 민원은 원장이 보낼 수 없음 | 요청 `approved → sent_or_booked`, 회신 카드 `done` | 초안도 직접 쓴 본문도 없거나 판단 필요 상태가 남아 있으면 409 `INVALID_TRANSITION` |

**도구 이름 대조.** 5.4의 도구 15개 가운데 `search_documents`·`find_consult_slots`·`request_consultation`·`get_my_requests`·`create_card` 5개는 30문항 2장과 이름이 같다. 나머지 10개는 30문항에 나오지 않아 대조할 대상이 없다. T12 화면 지도는 도구 이름 대신 화면과 API 필드로 적혀 있으므로, 세 문서의 이름이 모두 같다고 판정할 수는 없다. T12 화면과 API가 어떻게 이어지는지는 6.7에서 대조한다.

## 6. 실행 규칙

### 6.1 타임아웃

| 대상 | 기준 | 넘으면 |
| --- | --- | --- |
| API 응답(조회·결정·접수) | 10초 | 503 `UPSTREAM_UNAVAILABLE` 또는 500. AI 처리는 202로 떼어 내므로 이 시간에 들지 않음 |
| 모델 호출 1번 | 30초([2주 치 호출 시간](../../data/evaluation/결정_근거/2026-12-22/모델_호출_시간/README.md)) | 재시도 대상(6.2) |
| 도구 호출 1번 | 30초(외부 법령·기상 API는 그 안에서 10초) | `TOOL_TIMEOUT`(`retryable` 참) |
| 요청 하나의 AI 처리 전체(2~5단계) | 3분 | 처리를 멈추고 초안 없는 카드로 사람에게 넘김. 넘긴 이유(`ai_timeout`)는 이력 `events.detail.handoff_reason`에 남김 |
| SSE 연결 | 처리 끝(`done`·`error`) 또는 5분 | 서버가 연결을 닫음. 화면은 상세를 다시 불러와 상태를 맞춤 |

요청 하나에 주어진 3분은 그래프 바깥의 실행기가 잰다. 분류, 공공 자료 가져오기, 답변 초안 쓰기와 검사는 모두 요청 행 잠금 밖에서 하고, 모델 응답을 기다리는 동안에는 DB 연결도 잡지 않는다. 잠금은 마지막 저장 때만 건다. 짧은 트랜잭션 안에서 요청 행을 잠근 뒤, 요청이 아직 처리 중인지 다시 확인하고 저장한다. 3분이 지나면 실행기는 더 기다리지 않고 코드 규칙으로 주제·긴급도·위험 등급·종류를 다시 저장한 뒤 유효한 담임에게 초안 없는 회신 카드(`pending`)를 배정한다. 일반이면 요청 `awaiting_review`와 담임 `new_card` 알림, 긴급·판단 필요면 원장 보고 카드와 요청 `escalated`, 담임·원장 위험 알림(`urgent_complaint`·`uncertain_complaint`)을 남긴다. 유효한 담임이 없는 반에서만 회신 카드를 `unassigned`로 두며, 일반 건의 `new_card` 알림은 원장에게 보낸다. 위험 카드 기한과 알림 시각은 정상 고위험 경로의 2시간·6.6 규칙을 그대로 따른다. 상담은 다르게 넘긴다. 시간 후보는 코드가 계산하므로 회신 카드 대신 시간 후보 카드(`consult_slots`)를 만들고 요청은 `needs_info`가 된다. 위험 상담이면 원장 보고 카드만 더하고 요청 상태는 담임 흐름 그대로 둔다(정상 경로와 같음). 후보 계산까지 실패할 때만 글로 답하는 회신 카드로 넘긴다. 3분이 되기 전에 처리가 예외로 멈췄다면 넘긴 이유를 `ai_failed`로 남긴다. 3분 뒤에 늦게 끝난 결과는 저장 직전 재확인에서 가른다. 시간 초과로 만든 빈 회신 카드가 그대로이고(카드 1장·`pending`/`unassigned`·판 1·글과 검사 결과 없음) 요청이 `awaiting_review`이며 긴급이 아니면, 늦게 온 초안과 근거·검사 결과를 그 카드에 채우고 판을 1 올린 뒤 `drafted` 이력(`detail.late=true`)을 남긴다. 담임이 결정했거나 카드가 바뀌었으면 버린다. 그래서 늦은 결과가 사람이 손댄 카드를 덮지 못한다.

### 6.2 재시도

| 대상 | 다시 하는 것 | 다시 하지 않는 것 | 횟수·간격 |
| --- | --- | --- | --- |
| 모델 호출 | 타임아웃·429·5xx | 400·401·403·422(요청 자체가 잘못됨) | 최대 2번, 1초 → 2초(지수 백오프) |
| 도구 호출 | `retryable = true` | `retryable = false` | 1번 |
| 알림 발송 | 발송 실패 | 받는 사람 없음 | 최대 3번(`notifications.attempts`, FR-12) |
| 화면의 결정·확정 | 응답이 끊김 | 4xx | 카드·요청 상세에서 상태를 먼저 확인하고, 같은 `version`으로 1번 다시 보냄. 이미 처리됐으면 409 `ALREADY_DECIDED`로 막힘 |

### 6.3 202로 접수하는 작업의 상태 조회

202는 "접수했지만 처리는 아직 끝나지 않았다"는 뜻이다. 아래 네 작업은 모두 진행·성공·실패 상태를 조회할 수 있다. 작업이 실패해도 조회 요청 자체는 성공했으므로 응답은 200이고, 실패 여부는 상태 값으로 알린다.

| 접수 API | 조회 | 진행 중 | 성공 | 실패 |
| --- | --- | --- | --- | --- |
| 요청 만들기 | `GET /requests/{id}` + 스트림 | `received`·`classified`·`assigned` | `needs_info`(학부모 차례) 또는 `awaiting_review`(카드 생김) | 재시도 뒤에도 실패하면 코드 위험·분류와 유효한 담임 배정을 저장하고 초안 없는 카드로 사람에게 넘김. 일반은 `awaiting_review`·담임 `new_card`, 긴급·판단 필요는 `escalated`·원장 보고·담임과 원장 위험 알림. 유효한 담임이 없을 때만 미배정. 넘긴 이유(`ai_failed`)는 이력 `events.detail.handoff_reason`에 남기고, 교직원 스트림에는 `error` 이벤트를 보냄. 요청은 버리지 않음 |
| 알림장 초안 | `GET /daily-notes/drafts/{input_id}` | `draft_status = queued·running` | `succeeded`. 아이별 초안은 `GET /daily-notes?classroom_id=&date=`로 받음 | `failed` + `error { code, message }`(자세한 이유는 `events`의 `tool_failed`) |
| 자료 올리기 | `POST /documents` 응답, 성공 자료는 `GET /documents/{document_id}` | 요청 안에서 적재 완료 | `succeeded` + `chunk_count`(조각 수). 다른 자료와 맞춰 보기는 응답 뒤에 돌고 상세의 `comparison`·`conflicts[]`에 나온다 | POST 응답에 `failed` + `error { code, message }`. 실패 자료 행은 지우므로 목록에 없고 상세 GET은 404 |
| 성장 영상 | `GET /growth-videos/{video_id}` | `status = queued·running` | `done` + `file_url` | `failed` + 안내 문자열. 원본 접근 불가·파일 누락은 `expired` + 다시 만들기 안내(3.48) |

**보류·상담 체크 주기 점검.** DB 워커 Beat는 1분마다 보류 예정일과 상담 체크 24시간 만료를 점검한다. 조회와 같은 _expire 경로를 쓰며 advisory lock·요청 잠금으로 이력과 알림을 한 번만 남긴다. 잠긴 요청은 다음 점검에서 처리한다. 미래 보류와 보류·원장 보고 중인 상담 체크는 보존하고, 상담 director_report 자동 재개는 보고 카드만 pending으로 바꾼다.

**보고 사유.** 새 escalated 이력의 detail.reason은 위험 분류·장애 인계면 risk, 같은 주제 민원 세 번째부터의 반복 보고면 repeat, 사람의 올리기·긴급 재분류면 manual이다. 위험과 반복이 겹치면 risk가 먼저다.

**카드가 끝내 안 생긴 요청.** 요청은 `POST /requests`에서 먼저 저장된다. 그래서 AI가 카드 만들기(`create_card`)까지 실패하거나 처리 중에 멈춰도 요청은 남는다. 서버 점검 작업은 5분마다 돌면서, 진행 중 상태(`received`·`classified`·`assigned`)인데 5분 넘게 카드가 없는 요청을 찾는다. 처음 찾았을 때는 처리를 한 번 다시 넣고 `agent_requeued` 이력만 남긴다. 다시 넣고 5분이 지나도 카드가 없으면, 코드 규칙으로 위험·분류를 다시 저장하고 정상 경로와 같은 유효한 담임 배정을 적용해 초안 없는 회신 카드를 만든다. 일반은 `awaiting_review`·담임 `new_card` 알림, 긴급·판단 필요는 원장 보고 카드·`escalated`와 담임·원장 위험 알림을 남긴다. 유효한 담임이 없을 때만 회신 카드가 미배정이고, 일반 건의 알림은 원장에게 보낸다. 이때 넘긴 이유 `card_missing`을 이력 `events.detail.handoff_reason`에 남긴다. 그동안 학부모 화면은 `received`·`classified`면 '접수됨', 담당 배정 뒤 `assigned`면 '선생님께 전달됨'으로 보인다. 인계 뒤 일반 건에 담당이 있으면 '선생님 확인 중', 담당이 없으면 '담당 선생님 배정 중'이고, 고위험 건은 '원장님 확인 중'이다. 채팅 안내는 '받았지만 선생님 확인이 늦어질 수 있음'으로 맞출 예정이지만, 이 문장은 아직 코드에 없다. DB 모드에서 RUN_IN=worker는 Beat가 5분마다 누락 카드 점검을 실행한다. RUN_IN=api는 API 시작 때 한 번, 이후 5분마다 별도 스레드에서 보류·상담 체크 만료와 누락 카드를 점검한다. API 프로세스 사이에는 advisory lock을 얻은 실행만 점검하며, 종료 때 주기 작업을 취소한다. 모의 API는 기존 조회 때 같은 만료 규칙을 적용한다. 두 모드를 나란히 비교한 결과는 6.7 마지막 사례에 있다.


```json
{ "input_id": "00000000-0000-4000-8000-000000000a01", "draft_status": "failed",
  "error": { "code": "UPSTREAM_UNAVAILABLE", "message": "모델 응답이 없어 초안을 만들지 못했어요." } }
```

### 6.4 중복·동시 실행 방지

| 상황 | 막는 것 | 결과 |
| --- | --- | --- |
| 같은 요청을 두 번 제출 | `requests (requester_id, client_request_id)` 유니크 | 200 + 처음 만든 요청 |
| 두 사람이 같은 카드를 동시에 결정 | 카드 `version` 비교 + `approvals (card_id, card_version)` 유니크 | 늦은 쪽은 409 `CARD_VERSION_CONFLICT`·`ALREADY_DECIDED` |
| 같은 시간에 상담 두 건을 확정 | 상담실·담임 시간 배제 제약, 요청당 확정 예약 하나 | 늦은 쪽은 409 `SLOT_TAKEN` |
| 같은 알림을 두 번 만듦 | `notifications.dedupe_key` 유니크 | 한 번만 저장·발송 |
| 같은 규칙을 두 번 제안 | `memory_rules` 부분 유니크 | 기존 `rule_id` |
| 반 알림장을 두 사람이 동시에 보냄 | 한 트랜잭션에서 반 단위로 잠금 | 먼저 보낸 쪽만 발송, 늦은 쪽은 `sent_count = 0` |
| 같은 아이 성장 영상을 동시에 접수 | 아이 행 잠금·queued/running 부분 유니크(mock은 저장소 잠금) | 202 + 진행 중인 같은 영상 ID, 생성은 한 번 |

### 6.5 처리 기한(`due_at`) 계산

서버가 카드를 만들 때 계산해 `cards.due_at`에 넣는다. 계산은 요청 접수 시각에서 시작한다.

1. 문의·상담·민원의 긴급·판단 필요(2시간)는 접수 시각에 2시간을 그대로 더한다. 주말·공휴일에도 센다.
2. 그 밖의 기한(민원 일반·상담 24시간, 문의 4시간)은 시간을 더해 가다가 토요일·일요일·공휴일에 걸리면 그날을 통째로 건너뛴다.
3. 알림장 묶음은 그날 17:00, 원장 보고는 원래 요청 카드와 같은 기한이다. 정보 요청·규칙 제안은 기한이 없다(`NULL`).

| 접수 | 기한 종류 | `due_at` |
| --- | --- | --- |
| 화 10:00 | 문의 4시간 | 화 14:00 |
| 금 18:00 | 민원 일반 24시간 | 월 18:00 (금 6시간 + 토·일 건너뜀 + 월 18시간) |
| 토 10:00 | 상담 24시간 | 화 00:00 (토·일 건너뜀 → 월 00:00부터 24시간) |
| 금 23:00 | 민원 긴급 2시간 | 토 01:00 |


공휴일은 저장소의 `data/external/public_holidays.json`(2025~2027년)을 기본으로 읽고, 서버 설정(`.env`의 `HOLIDAYS`)에 적은 추가 휴일과 합쳐 중복 없이 쓴다(8장). 버스·근무일·상담 후보·달력·시드도 같은 목록을 쓴다. 주말·공휴일뿐인 확인 전 휴원 기간은 원장에게 다시 정할지 묻지 않고, 평일이 하나라도 남으면 묻는다. 한국 시각 기준 올해 또는 11월부터 다음 해 표가 없으면 시작할 때 경고 로그 한 줄을 남기고 서버는 계속 켜진다. 다음 해 월력요항이 나오거나 임시공휴일이 정해지면 저장소 표를 갱신한다. 기한과 알림은 같은 서버 설정(`HOLIDAYS`·`WORK_HOURS`)을 기준으로 삼지만 쓰는 방식이 다르다. 일반 기한은 평일이면 밤 시간도 세고, `WORK_HOURS`로 자르지 않는다. 근무 시간은 교직원 알림을 미룰 때만 쓴다. 긴급·판단 필요 2시간은 공휴일에도 그대로 센다.

### 6.6 알림 발송 시각(`deliver_after`)

이 값은 서버가 알림을 만들 때 계산해 `notifications.deliver_after`에 넣는다. 발송기는 `status = 'pending' AND deliver_after <= now()`인 알림만 꺼낸다. 아래 표는 8장의 기본 설정을 쓸 때의 값이다.

개인 알림 설정(API 64·65)이 있는 교직원은 하루 중 시간대만 3.36의 조용한 시간 규칙으로 바꾸고, 주말·HOLIDAYS에는 다음 근무일의 quiet_end까지 보류한다. 아래 기본 설정 예시는 개인 설정이 없을 때 적용한다.

| 받는 사람 · 알림 | 근무 시간(평일 09:00~18:00, 공휴일 제외) 안 | 근무 시간 밖 |
| --- | --- | --- |
| 교직원 · 긴급 요청(문의·상담·민원) 중 아이 안전(`risk_category = child_safety`) | 바로 | 바로 |
| 교직원 · 그 밖의 긴급 요청(교직원 위협·법적 조치·개인정보)과 판단 필요 요청 | 바로 | 다음 근무 시작(09:00) |
| 교직원 · 투약 요청 알림(접수·수정·취소·글 추가·처리, `MEDICATION_HOURS` 근무일 08:30~19:00) | 바로(담임 방해금지 시간이어도) | 다음 근무일 08:30(방해금지 끝이 더 늦어도) |
| 교직원 · 그 밖의 알림(새 카드·보류 재개·잡아 둔 시간 풀림 등) | 바로 | 다음 근무 시작(09:00) |
| 학부모 · 모든 알림 | 바로 | 바로 |

근무 시간 밖 규칙은 교직원이 받는 알림에만 쓴다(FR-21: 퇴근 뒤 알림은 모아 두고 아이 안전·발열만 바로 보냄). 학부모 알림은 학부모가 보낸 요청이 어떻게 진행되는지 알리는 소식이므로, 시간과 상관없이 바로 보낸다. 발열 같은 건강 알림은 아직 이 표에 없으며 투약·귀가(T46)에서 더한다. 근무 시간과 바로 보낼 위험 종류도 MVP에서는 서버 설정(`.env`의 `WORK_HOURS`·`IMMEDIATE_RISK_CATEGORIES`)으로 관리한다(8장). 근무일은 기한 계산과 같은 `HOLIDAYS`로 고르고, 근무 시간은 `WORK_HOURS`의 시작 이상·끝 미만으로 본다. 위험 종류 설정은 긴급 요청일 때만 적용한다.

투약 시각 근거(확인일 2026-12-24): 경기도교육청 「2025 신입생 학부모를 위한 유치원 안내서」에 보통 8시 30분부터 9시 사이에 등원하고, 등원하면 가방에서 약 봉투를 꺼내며 투약의뢰서를 약과 함께 보내고, 방과후 과정반은 약 17~19시에 귀가한다고 나와요([안내서](https://www.goe.go.kr/resource/goe/na/bbs_2638/2025/05/07dd971d-6aec-45a5-bbf3-d746eff71a0d.pdf)). 원 앱도 업무시간 밖 알림을 멈추고 교사 개인 차단 시간을 둬요([지디넷 2026-08-13](https://zdnet.co.kr/view/?no=20260813144151), [전자신문 2026-04-27](https://www.etnews.com/20260427000024)). 유치원이 투약 '취소'를 어떻게 받는지, 앱에서 투약의뢰서만 따로 울리는지는 자료를 찾지 못했어요. 08:30·19:00은 위 자료를 보고 정한 값이에요. 귀가 알림은 언제든 바로이고, 원장이 대신 처리한 `care_handled`도 이미 끝난 일을 또 하지 않게 바로 보내요.

#### 6.6.1 공휴일·퇴근 뒤 알림과 지연 예시

아래 표의 값은 `schedule.py`로 계산했다. 시간대는 모두 한국 표준시(+09:00)이고, 설정은 `HOLIDAYS=2026-12-25`, `WORK_HOURS=09:00-18:00`, `IMMEDIATE_RISK_CATEGORIES=child_safety`다. 2026년 12/25(금)이 공휴일이어서, 공휴일 전날(12/24 목) 뒤로 공휴일과 주말까지 사흘을 건너뛰는 경우도 함께 넣었다. 학부모 열은 그 접수 시각에 보낼 알림이 생겼다고 가정하고 계산한 값이다. 실제로 이 표의 민원은 접수만으로는 학부모 답변이나 알림을 만들지 않으며, 회신 알림은 승인·발송 시각에 다시 계산한다.

| 상황 | 접수 시각 | 요청 종류·위험 | 교직원 알림 `deliver_after` | 학부모 알림 | 처리 기한 `due_at` | 지연 표시가 켜지는 시각(`is_delayed = due_at < now()`) |
| --- | --- | --- | --- | --- | --- | --- |
| 금요일 퇴근 뒤 | 2026-12-18 금 18:30 | 민원 일반(`complaint`, `normal`) | 12/21 월 09:00 | 발생 즉시(가정: 12/18 18:30) | 12/21 월 18:30 | 12/21 18:30 초과부터 |
| 공휴일 전날 근무 중 | 2026-12-24 목 17:30 | 민원 일반(`complaint`, `normal`) | 12/24 목 17:30 | 발생 즉시(가정: 12/24 17:30) | 12/28 월 17:30 | 12/28 17:30 초과부터 |
| 공휴일 전날 퇴근 뒤 | 2026-12-24 목 18:30 | 민원 일반(`complaint`, `normal`) | 12/28 월 09:00 | 발생 즉시(가정: 12/24 18:30) | 12/28 월 18:30 | 12/28 18:30 초과부터 |
| 아이 안전 긴급, 근무 밖 | 2026-12-18 금 20:00 | 민원 긴급(`urgent`, `child_safety`) | 12/18 금 20:00 | 발생 즉시(가정: 12/18 20:00) | 12/18 금 22:00 | 12/18 22:00 초과부터 |
| 교직원 위협 긴급, 근무 밖 | 2026-12-18 금 20:00 | 민원 긴급(`urgent`, `staff_attack`) | 12/21 월 09:00 | 발생 즉시(가정: 12/18 20:00) | 12/18 금 22:00 | 12/18 22:00 초과부터 |

현재 시각이 기한과 같을 때는 아직 지연이 아니다. 마지막 사례에서는 교직원 알림이 오기 전에 지연 표시가 먼저 켜진다. 긴급 2시간 기한과 교직원 알림 예외가 서로 다른 규칙이어서 생기는 일이다. 표의 다섯 행과 기한 경계(같은 시각·1마이크로초 뒤)는 `test_documented_holiday_notification_examples`가 고정한다.

#### 6.6.2 상담 종료·지연 알림

Beat는 1분마다 시작이 하루 이내인 확정 예약을 읽고, 그중 실제로 알림을 넣을 예약만 잠근다. 종료 알림 `consultation_ending`은 지금이 시작 이후이면서 예상 종료 10분 전 이상·종료 미만일 때 담임과 신청 학부모에게 남긴다. 학부모에게는 더 나누고 싶은 이야기를 지금 말씀해 달라는 문구를 쓴다. 지연 시각이 없으면 원래 종료 시각을 기준으로 삼는다. 상담 중인 두 사람에게 주는 안내이므로 근무 시간 밖에도 바로 만들고 보낸다. Beat 주기가 늦어지면 종료 전까지만 밀린 알림을 따라잡고, 종료 뒤에는 지난 알림을 만들지 않는다.

시작 알림 `consultation_starting`은 지금이 시작 전이고 시작이 10분 안일 때 담임과 신청 학부모에게 한 번 남긴다(10분보다 늦게 잡힌 예약은 바로). 키의 기준 시각은 시작 시각이라 시간이 바뀌면 옛 알림은 `held`로 돌리고 새 시각으로 다시 만든다. 시작한 뒤에는 만들지 않고, 보내기 전에 취소되거나 시작이 지나면 보내지 않는다. 근무 시간으로 미루지 않는다.


지연은 시간이 흐른 것만 보고 추측하지 않는다. 3.28의 HTTP API로 담임의 예상 종료를 기록하고, 같은 트랜잭션에서 `consultation_delay_reported` 이력을 남긴다. 상담 완료나 취소는 지연 신호로 보지 않는다. 앞 상담이 이미 시작됐는데 명시적으로 기록된 예상 종료가 뒤 예약의 시작보다 늦으면, 뒤 예약의 담임과 신청 학부모에게 `consultation_delayed`를 남긴다. 여기서 뒤 예약은 같은 기관에서 담임이 같거나, 둘 다 대면이면서 상담실이 같은 예약이다. 이 알림에 앞 상담의 학부모·아이 정보는 넣지 않는다. 늦어진 상담의 신청 학부모에게도 제목 "상담이 조금 길어져요"와 새 종료 시각을 담은 `consultation_delayed`를 바로 한 번 남긴다. 요청 상세의 `booking.expected_start_at`도 이 판정을 그대로 쓴다. 대체 시간은 예상 종료 뒤 14일 안에서 최대 세 개를 제안한다. 후보를 고를 때는 근무일·근무 시간, 활성 상담실, 담임 일정, 확정 예약의 연장 구간, 살아 있는 학부모 체크, 승인된 시간 규칙을 모두 적용한다. 빈 시간이 없으면 다른 날짜를 안내한다. 제안만으로는 예약이나 학부모 체크가 바뀌지 않으며, 예약 변경·취소는 3.28의 후속 계약에서 다룬다.

알림을 구분하는 키는 예약, 알림 종류, 기준 시각, 수신자로 만든다. 기준 시각은 종료 알림이면 종료 예정 시각, 대체 시간 알림이면 지연이 끝나는 시각(until)이다. 그래서 같은 값으로 다시 실행해도 중복 알림이 생기지 않는다. 지연 값이 바뀌면 새 종료 알림과 대체 시간을 다시 계산한다. 이때 옛 pending 알림은 held로 돌리고, 이미 보낸 알림은 그대로 보존한다. 옛 제안에 대해서는 `consultation_reminded` 이력에 `outcome=superseded`와 알림 ID를 한 번 남기고, 새로 만든 알림의 생성 이력에는 until과 제안 시각을 남긴다. 지연 값이 그대로인 채 상담이 끝나면 superseded 이력은 남기지 않는다.

대체 시간 알림에는 기존 교직원 근무 시간 규칙을 그대로 적용한다. 그 규칙에 따라 미룬 시각이 예약 종료 이상이면 그 알림은 만들지 않는다. 발송하거나 재시도할 때 예약이 종료·완료·취소됐거나 알림이 현재 지연 값과 어긋나면, 그 알림은 held로 남긴다. **발송 기록만 held, 목록 노출은 유지**한다. 목록은 원래 deliver_after를 기준으로 보여 준다. 이 점검은 DB 워커에서 주기적으로 실행하고, mock에서는 HTTP 입력 직후에 같은 점검을 실행한다.

### 6.7 대표 사례 대조 — 화면·API·DB가 같은 상태로 보이는지

화면 ID와 표시 이름은 T12 화면 지도를 따르고, API 경로에서는 `/api/v1`을 생략했다. DB 제약은 DB 스키마 설계서(T09)를 기준으로 적었다. 아래 시험은 2026-11-20에 메모리 모의 API로 돌린 결과이고, 실제 DB 제약을 확인하는 시험은 DB 설계서 9.1에 따로 있다. 실행 환경과 전체 결과, 문서와의 차이는 [T13 시험 기록](T13_시험기록_2026-11-20.md)에 있고, 시험 함수는 `tests/integration/api/test_flows.py`에 있다.

**상담 예약 중복 방지**

| 단계 | 화면(T12의 화면 ID·표시 이름) | API | DB(상태·제약) | 권한 | 시험(테스트 함수 이름) |
| --- | --- | --- | --- | --- | --- |
| 후보·체크 | P-04 요청 상세: 시간 체크 → 선생님 확인 중, T-02 카드 상세: 시간 확정 | `GET /requests/{request_id}`, `POST /requests/{request_id}/slot-choices` | 요청 `needs_info → awaiting_review`, 후보 `proposed → chosen_by_parent`, 카드 `pending` | 요청한 학부모만 체크 | `test_consultation_complete_booking_flow` |
| 담임 확정 | T-02 카드 상세: 확정, P-04 요청 상세: 예약 확정 | `POST /cards/{card_id}/bookings`, `version`·`slot_id` → `booking` | 요청 `approved → sent_or_booked`, 카드 `done`, 예약 `confirmed`, `approvals (card_id, card_version)` 유니크 | 그 반 담임만, 원장은 403 `FORBIDDEN_ROLE` | `test_consultation_complete_booking_flow` |
| 같은 시간 충돌 | T-02 카드 상세: 방금 다른 예약이 들어왔어요 · 후보를 다시 만들어요 | 같은 확정 API → 409 `SLOT_TAKEN` | 상담실·담임의 시간 배제 제약, 요청당 `confirmed` 예약 하나. 실패한 카드·후보는 상태 유지 | 담임, 같은 범위 재검사 | `test_slot_collision_is_atomic_and_nonoverlap_is_allowed`(순차 충돌). 동시 예약 경합 시험 없음 |

**민원 처리 완료 — 학부모 확인 있음·없음**

| 단계 | 화면(T12의 화면 ID·표시 이름) | API | DB(상태·제약) | 권한 | 시험(테스트 함수 이름) |
| --- | --- | --- | --- | --- | --- |
| 회신·확인 | P-04 요청 상세: 답변 도착 → 확인함 · 선생님이 마무리하고 있어요, T-01 받은함: 확인 필요(처리 완료 대기) | 결정 `approve` 후 `POST /requests/{request_id}/confirm` | 요청 `sent_or_booked` 유지, `requests.parent_confirmed_at` 기록, 알림 `dedupe_key` 유니크 | 담임이 승인, 요청한 학부모만 확인 | `test_complaint_approval_confirmation_completion` |
| 확인한 민원 완료 | T-02 카드 상세: 처리 완료, P-04 요청 상세: 완료 | `POST /cards/{card_id}/decisions`, `decision=complete`, `version=2` → `completed` | `approvals.decision=complete`, 요청 `completed`, 카드 `done` | 담임. 회신 전이면 409 `INVALID_TRANSITION` | `test_complaint_approval_confirmation_completion` |
| 미확인 민원 완료 | T-02 카드 상세: 학부모 확인 기다리는 중·처리 완료, 이유 글 필수 | 같은 결정 API, `reason_text` 필수. 없으면 409 `REASON_REQUIRED` | `parent_confirmed_at IS NULL`, `approvals.reason_text` 저장 후 `completed`, 카드 `done`. 트리거 `approvals_unconfirmed_complete_reason` | 담임이 이유를 남김 | `test_unconfirmed_complete_needs_reason_and_overview_counts` |
| 미확인 완료 구분 | D-03 원 현황: 학부모 미확인 완료(`completed_unconfirmed`), 남긴 이유 함께 표시(T53) | `GET /overview` → `completed_unconfirmed` | `director_overview.completed_unconfirmed`: 최근 30일의 미확인 완료 민원을 요청별로 셈. 이유는 `approvals.reason_text` | 원장만, 담임은 403 `FORBIDDEN_ROLE` | `test_unconfirmed_complete_needs_reason_and_overview_counts`(건수·권한). 화면 이유 표시 시험 없음 |

**긴급 민원 사람 인계**

| 단계 | 화면(T12의 화면 ID·표시 이름) | API | DB(상태·제약) | 권한 | 시험(테스트 함수 이름) |
| --- | --- | --- | --- | --- | --- |
| 초안 없이 인계 | T-01 받은함: 긴급·확인 필요, T-02 카드 상세: AI 초안 없음, D-01 받은함: 원장 보고 | `POST /requests`, 카드 목록·상세 조회 | 요청 `escalated`, `reply_draft`·`director_report` 카드 `pending`, 위험 종류·원장 보고 담당 필수 | 담임은 우리 반, 원장은 원 전체 | `test_director_report_permission_instructions_reassign`(카드·권한). 초안 없음·승인 전 학부모 답 없음 전용 시험 없음 |
| 원장 지시 | D-02 카드 상세: 지시 남기기, T-02 카드 상세: 확인 필요 | `POST /cards/{card_id}/instructions`, `instruction`·`version` | `approvals.decision=instruct`, `reason_text`=지시, 원장 카드 `done`, 요청 `awaiting_review`, 이력 `instructed` | 원장만. 담임이 원장 보고 카드를 결정·지시하면 403 `FORBIDDEN_ROLE` | `test_director_report_permission_instructions_reassign` |
| 판단 필요 재분류 | T-02 카드 상세: 다시 분류 일반/긴급 → 확인 필요 또는 원장 보고 | `POST /cards/{card_id}/reclassify`, `risk_level`·`risk_category`·`reason`·`version` | 요청 `awaiting_review`, 긴급이면 다시 `escalated`, 보고 카드는 중복 생성 안 함 | 담임·원장, 원장 보고 카드는 원장만 | `test_reclassify_uncertain_and_escalate` |
| 사람이 쓴 답 승인 | T-02 카드 상세: 직접 답 쓰기 → 승인하고 보내기, P-04 요청 상세: 답변 도착 | `POST /cards/{card_id}/decisions`, `decision=edit_approve`, `edited_content.text` | 승인 기록 뒤 요청 `sent_or_booked`, 회신 카드 `done` | 담임 승인(5.3 ④) | `test_explicit_escalation_and_edit_approval`(일반 민원의 수동 인계). 긴급 민원 회신까지 연결한 시험 없음 |

**요청은 접수됐지만 인계 카드 저장에 실패**

학부모에게 접수와 담당 배정을 구분해 보인다. 실행 기준은 2.2다. 모의 모드의 정상 카드 생성과 담당 없는 반은 공용 HTTP 시험으로 확인하고, 카드 저장 장애 주입은 시험 PG에서만 확인한다.

| 시점 | 학부모 `status_label` | 모의·시험 PG에서 확인하는 것 |
| --- | --- | --- |
| 접수 직후, 실행 전 | 접수됨 | `received`, 담당·카드 없음(`test_received_request_label_before_agent_runs`) |
| 분류 뒤 | 접수됨 | `classified`, 문구 단위 표 |
| 담임 배정 뒤 | 선생님께 전달됨 | `assigned`, 문구 단위 표 |
| 담임 있는 반의 일반 카드 저장 장애 인계 | 선생님 확인 중 | 요청 `awaiting_review`, 담임 회신 카드 `pending`·초안 없음, 담임 `new_card` 알림(`db/test_requests.py::test_agent_failure_preserves_request_and_hands_off_without_private_error`) |
| 유효한 담임 없는 반의 카드 생성 / 장애 인계 | 담당 선생님 배정 중 | 요청 `awaiting_review`, 회신 카드 `unassigned`, 요청 담당 없음·원장 `new_card` 알림. 일반 건의 정상·장애 경로 모두 같음 |
| 고위험 카드 저장 장애 인계 | 원장님 확인 중 | 코드 위험·분류 저장, 초안 없는 담임 회신 카드·원장 보고 카드, 요청 `escalated`, 담임·원장 위험 알림(`db/test_requests.py::test_handoff_keeps_code_risk_assignment_and_notifications`) |
| 카드가 끝내 없고 점검에서 다시 넣음 | 현재 상태에 따른 표시 유지 | `agent_requeued`만으로 담임 전달로 표시하지 않음 |
| 다시 넣어도 카드가 없어 사람에게 넘김 | 일반·담임 있음: 선생님 확인 중 / 없음: 담당 선생님 배정 중 / 고위험: 원장님 확인 중 | `card_missing`에도 같은 코드 위험·담임 배정·원장 보고 규칙 적용. 자동 복구 성공으로 세지 않음 |
| 원장이 담당 재배정 | 선생님 확인 중 | 담당 있음, 상태는 `awaiting_review` 그대로(`test_unassigned_request_label_changes_after_director_reassign`) |

### 6.8 장애 결과 구분

아래는 기존 장애 시험을 결과로 나눈 표다(2026-11-24, 이 PR HEAD, 0011; `tools/test_db.sh -p no:cacheprovider`, 단위 시험은 2.2 모의 전체 명령). 자동 복구는 재시도 뒤 검증한 결과가 준비된 경우에만 적는다. 카드만 생기거나 작업 상태만 `succeeded`가 된 것은 그 근거가 아니다. 알림장 아이별 집계 기준은 DB 2.6의 T58 규칙을 따른다.

| 기존 장애 시험 | 자동 복구 | 사람에게 넘김 | 이유·검증 |
| --- | --- | --- | --- |
| `unit/test_daily_note_graph.py::test_writer_retry_once_then_succeeds` | 재시도 뒤 확인 항목 없는 아이 초안 | — | `open_checks=[]`·메모 줄 있음. 저장·실제 모델 시험은 아님 |
| `db/test_worker_db.py::test_broker_failure_marks_note_failed_and_teacher_regenerates_while_request_sweep_recovers` | 요청 다시 등록 뒤 회신 카드·본문 저장 | — | `card_missing` 없음. 알림장 큐 실패는 `failed`·`queue_error`로 남고 담임 재생성으로 복구. `succeeded`만으로 T58 성공은 판정하지 않음 |
| `db/test_request_lock_timeout.py::test_ai_timeout_hands_off_empty_card_then_fills_untouched_card_with_late_draft` | — | 초안 없는 담임 카드 | `ai_timeout`; 위험·담임 보존, 늦은 초안이 덮지 못함 |
| `db/test_requests.py::test_agent_failure_preserves_request_and_hands_off_without_private_error` | — | 초안 없는 담임 카드(유효한 담임이 없을 때만 미배정) | `ai_failed`; 요청·코드 분류 보존, 담임 `new_card`(없으면 원장) |
| `db/test_worker_db.py::test_queued_request_is_republished_once_then_handed_off_after_five_more_minutes` | — | 재등록 뒤에도 카드가 없어 초안 없는 담임 카드 | `card_missing`; 위험·담임 보존 |
| `db/test_daily_note_recovery.py::test_failed_retry_is_handed_off_then_partial_template_is_fallback` | 검증·저장된 아이별 결과만 후보 | 작업 실패·템플릿 아이는 사람에게 넘김 | 기존 반 단위 집계의 `fallback`을 전체 성공으로 읽지 않음(DB 2.6) |

## 7. API 필드와 DB 컬럼 대응

'대응' 열에는 이름이 다른 곳만 적었다. ID 형식은 DB 설계서 2.0을 따르고, 3.7에 나온 화면용 칸의 대응은 그 표의 'DB' 열에 적었다.

| API 필드 | DB 컬럼 | 대응 |
| --- | --- | --- |
| `request.id` · `request_id`(경로) | `requests.id` | UUID |
| `client_request_id` | `requests.client_request_id` | 같음 |
| `type` · `body` · `child_id` · `previous_request_id` | `requests.type` · `body` · `child_id` · `previous_request_id` | 같음 |
| `request.status` | `requests.status` | 같음 |
| `request.status_label` | `requests.status`·`assignee_id` | 저장하지 않음. 역할·상태·담당 유무로 계산(3.2) |
| `request.missing_fields[]` | `requests.missing_fields` | `jsonb` 목록 |
| `request.parent_confirmed_at` | `requests.parent_confirmed_at` | 같음 |
| `request.hold_until` | `cards.hold_until` | 요청의 보류 카드에서 가져옴 |
| 반(요청) | `requests.classroom_id` | API로 받지 않고 `children.classroom_id`에서 채움 |
| `messages[]` | `request_messages` | `sender_type`·`body`·`created_at` |
| `messages[].sender_role` | `users.role` | `request_messages.sender_id`로 쓴 사람을 찾아 그 사람의 역할을 넣음. `sender_type`이 `user`가 아니면 null |
| `timeline[]` | `events` | `to_status`를 표시 이름으로 바꿈. 학부모용에는 상태 변화만 담음 |
| `card.version` · `version`(본문) | `cards.version` | 정수 |
| `decision` · `reason_code` · `reason_text` · `edited_content` | `approvals.decision` · `reason_code` · `reason_text` · `edited_content` | 같음. 본문 `version`은 `approvals.card_version`에 들어감 |
| `hold_until`(본문) | `cards.hold_until` | `date` |
| `risk_level` · `risk_category` · `topic_key` | `requests.risk_level` · `risk_category` · `topic_key` | 같음 |
| `repeat_count` | — | 저장하지 않음. 조회할 때 `requests_repeat_idx`로 셈 |
| `due_at` · `is_delayed` | `cards.due_at` | `is_delayed = due_at < now()` |
| `evidence[].document_title` · `location` · `effective_from` · `quote` | `documents.title` · `document_chunks.location` · `documents.effective_from` · `card_evidence.quote` | `card_evidence → document_chunks → documents` |
| `slots[].id` · `slot_ids[]` · `slot_id` | `consultation_slots.id` | 정수 |
| `slots[].period` · `booking.period` | `consultation_slots.period` · `consultation_bookings.period` | `tstzrange` ↔ `{ start, end }` |
| `booking.room` | `rooms.name` | `consultation_bookings.room_id`로 이어 방 이름을 줌 |
| `booking.mode` | `consultation_bookings.mode` | in_person·video, 후보에는 없음 |
| `consult_mode`(본문) · `requested_mode` | `requests.consult_mode` | 같음. 상담이 아니면 null |
| `booking.expected_end_at` · `booking.recording_started_at` | `consultation_bookings`의 같은 칸 | 녹음 시각은 상담이 끝났거나 음성이 올라온 뒤에는 null로 준다 |
| `booking.expected_start_at` | — | 저장하지 않음. 앞 예약의 `expected_end_at`으로 조회할 때 계산 |
| `room_url` · `provider` · `opens_at` · `closes_at` | `consultation_bookings.video_room` · `period`, 서버 VIDEO_PROVIDER | 참여자 접속 요청에서만 계산. video_room 원문은 일반 조회에 주지 않음 |
| 상담 기록 `id` · `status` · `ai_original` · `content` · `failure_reason` · 작성/확인자·시각 | `consultation_notes`의 같은 칸 | booking_id별 한 건. 음성 audio_path는 내부 전용이고 확정 뒤 원본 삭제 후 비움 |
| `draft_status` · `input_id` | `daily_note_inputs.draft_status` · `id` | 같음 |
| `activity_items[]`·`activities` | `daily_note_inputs.activity_items`·`activities` | 0033. JSON 배열·확인한 묶음의 글(`text`)만 줄바꿈으로 이은 글. 다시 만들기에도 보존 |
| 알림장 `photos[]` | 입력의 `activity_items[].cover_photo_id` → `class_photos` | 중복 제거·활동 순서 유지·removed 제외. caption은 첫 활동 제목, file_url은 인증 파일 경로 |
| 활동 글 제안 `activities[]`·`unused_photo_ids` | 저장하지 않음 | 성공 이력 `events.action=note_activities_suggested`에 사진 수·후보 수·provider만 저장 |
| 마지막 AI 초안(내부 저장) | `daily_notes.ai_original` | 0003. 교사가 고쳐도 원본은 바뀌지 않고, 교사가 고치지 않은 미확인 초안을 다시 만들 때 갱신함. 기존 행은 적용 시점의 content로 채움 |
| 알림장 상태 이력 | `events.daily_note_id` | 기관 복합 FK. daily_note_drafted·daily_note_edited·daily_note_confirmed·daily_note_sent |
| 내 기억 목록·삭제 | `memories` | owner_id가 본인이고 deleted_at이 비어 있는 행. 삭제하면 deleted_at에 표시함 |
| `child_memos[]` | `daily_note_inputs.child_memos` | 0002의 jsonb NOT NULL DEFAULT '[]'::jsonb, 배열 CHECK. 아이 UUID·중복·소속·메모 길이는 API가 검사함 |
| `notes[].status` · `content` · `open_checks[]` | `daily_notes.status` · `content` · `open_checks` | 같음 |
| `notes[].version` · `corrected_at` | `daily_notes.version` · `corrected_at` | 0015. 정정용 판·마지막 정정 시각, 학부모 응답에도 포함(3.30) |
| `ingest_status` | `documents.ingest_status` | 같음 |
| `chunk_count` | — | 저장하지 않음. 그 문서에 딸린 `document_chunks` 개수 |
| 넘긴 이유(`ai_timeout`·`ai_failed`·`card_missing`, 분류 결과의 `handoff_reason`) | `events.detail->>'handoff_reason'` | 칸을 따로 두지 않고 이력에 넣음 |
| `notification.kind` · `read_at` | `notifications.kind` · `read_at` | 같음 |
| `completed_unconfirmed` 등 원장 현황 숫자 | `director_overview` 뷰 | 뷰의 칸 이름 그대로 |
| 피드 글·사진·아이 표시 | `feed_posts` · `feed_photos` · `feed_photo_children` | 3.29. 사진 바이트는 파일로 두고, file_url은 인증 API 주소로 계산함 |
| 교사 사진·얼굴·확인 학습 자료 | `class_photos` · `class_photo_faces` · `face_gallery` | 3.51. 얼굴은 photo_id 또는 feed_photo_id 한쪽에만 연결. 사람 확인 여부는 decided_by·decided_at으로 구분 |
| `blurry` · `similar_photo_ids` | `feed_photos.blur_score` · `similar_photo_ids` | 3.29. blurry는 점수 130 미만으로 계산하고, 유사 사진 ID는 현재 볼 수 있는 것만 반환 |
| 좋아요·내 좋아요·댓글 수 | `feed_likes` · 미삭제 `feed_comments` 집계 | 3.49·3.50. 반·원·동네·상세에 같은 세 칸 |
| `post.share_neighborhood` · 동네 `author_label` | `feed_posts.share_neighborhood` · `organizations.name` | 3.47. 공개 기본값 false, 원 이름 뒤에 학부모를 붙임. 동네 응답은 사진·반응 건수와 원 이름 학부모 표시를 포함 |
| 성장 영상 `id`·`child_id`·`status`·`created_at`·`size_bytes`·`error` | `growth_videos`의 같은 이름 칸 | 3.48. file_url은 done일 때만 계산. 내부 photo_ids·storage_path·requester_id는 응답에서 제외 |
| `trace_id` · `X-Request-ID` | `events.detail->>'trace_id'` | 칸을 따로 두지 않고 이력 `detail`에 넣음 |
| 반 모임 `id`·`classroom_id`·`organizer_id`·`status`·`fixed_slot_id`·`created_at` | `class_meetups`의 같은 이름 컬럼 | 0023. 반 모임 후보 ID는 상담과 달리 UUID예요 |
| 반 모임 `slots[]` | `class_meetup_slots` | `id,start_at,end_at`, 길이 30~180분 |
| `attendance`·`attendees`·`attendance_count` | `class_meetup_rsvps`·`users`·`children`·`child_guardians` | yes만 현재 반 관계로 이름·수 계산. no·무응답 정보 없음 |
| 놓친 얘기 `read_at`·`summary` | `class_missed_reads` | 0030·0073. 보호자·반별 시각과 요약 캐시. post_count·conflicts는 조회 때 계산 |
| 버스 노선·정류장 | `bus_routes`·`bus_stops`·`bus_stop_children` | 0025. 방향별 아이 정류장을 통해 현재 운행 조회 |
| `Run`·`stop_arrivals` | `bus_runs` | 시작·끝·정류장 도착은 요약으로 보존 |
| `BusActive` 도착 안내 | `bus_runs`·`bus_positions` | 최근 다섯 위치로 계산. 종료 때 위치 전체 삭제, 보호자 좌표·이력 응답 없음 |
| 계정 `account.id,phone,display_name` | `accounts` | 휴대폰·카카오 로그인용 사람 계정, 소속과 별개 |
| `account_token`·`phone_token`·`kakao_link_token`·`state` | 저장하지 않는 서명 JWT | 계정 판은 accounts.token_version, 나머지 범위 토큰은 만료·kind 검사 |
| `memberships[].user_id,org_id,org_name,role` | `users` JOIN `organizations` | 활성 소속, users.last_used_at 순 |
| 원 검색·개설 | `org_directory`·`organizations.directory_id,business_no,verified_at,verified_method` | 명단 선점 UNIQUE, 확인 이력 |
| 번호 확인·초대·보호자 요청 | `phone_verifications`·`invites`·`join_requests` | 코드 해시·시각·오답/승인 상태, 계정별 실패는 accounts.join_failures |
| 원아 `birth_date`·배정 | `children.birth_date`·`classroom_staff` | 가입 초대 확인·현재 담임 범위 |

## 8. 설정값

MVP 설정값은 서버 설정(`.env`)으로 관리한다. `.env.example`에는 이름과 기본값만 두고, 비밀 값은 넣지 않는다.

공휴일은 모든 기관에 똑같고 1년에 한 번 바뀐다. 그래서 원장이 화면에서 이 설정을 고치는 기능은 MVP 범위 밖이다. 나중에 원장이 기관별 재량휴업일이나 근무 시간을 바꾸는 기능이 생기면, 그 설정을 DB의 기관 설정 테이블로 옮기고 그때 DB 스키마 설계서에도 더한다.

| 이름 | 기본값 | 뜻 |
| --- | --- | --- |
| `JWT_SECRET` | 개발용 기본 문자열(배포 때 반드시 바꿈) | 토큰 서명 키. 32바이트 이상 |
| `JWT_ACCESS_TTL_HOURS` | `12` | 소속 토큰 수명(계정 1시간·번호/연결 15분은 별도 고정) |
| `JWT_REFRESH_TTL_DAYS` | `30` | 재발급 토큰 수명. 0보다 큰 정수, 재발급할 때부터 다시 세요 |
| `SMS_PROVIDER` | `mock` | mock만 지원, 실제 발송 없음·dev_code 응답, 다른 값은 기동 오류 |
| `BUSINESS_VERIFIER` | `mock` | mock 가상 사업자 또는 nts 국세청 확인 |
| `NTS_API_KEY` | 빈 값 | nts일 때 필수, 누락하면 기동 오류 |
| `KAKAO_PROVIDER` | `mock` | mock 코드 또는 kakao 인가 코드 교환 |
| `KAKAO_REST_API_KEY` | 빈 값 | kakao일 때 필수, 누락하면 기동 오류 |
| `KAKAO_CLIENT_SECRET` | 빈 값 | 카카오 개발자 앱에서 설정한 토큰 교환 비밀값 |
| `KAKAO_REDIRECT_URIS` | 빈 목록 | 콜백 정확 일치 허용 목록(쉼표), 비면 전부 거절 |
| `FCM_SERVICE_ACCOUNT_B64` | 빈 값 | 휴대폰 알림(FCM HTTP v1) 서비스 계정 JSON의 base64. 비면 폰으로 보내지 않아요(3.72) |
| `CORS_ORIGINS` | `http://localhost:5173` | 허용할 화면 출처. 쉼표로 구분해 여러 주소를 넣음 |
| `HOLIDAYS` | `""`(서버 추가 휴일 없음) | YYYY-MM-DD를 쉼표로 나열. 저장소 공휴일 표(2025~2027년)와 합쳐 기한·교직원 알림·버스·상담 후보·달력·시드에 적용. 비워도 표의 공휴일은 유지 |
| `WORK_HOURS` | `09:00-18:00` | 교직원 근무 시간. HH:MM-HH:MM 형식이고, 같은 날 안에서 시작 < 끝. 시작 시각은 포함하고 끝 시각은 제외 |
| `MEDICATION_HOURS` | `08:30-19:00` | 투약 알림을 바로 보내는 근무일 시간(6.6). 형식은 WORK_HOURS와 같고 끝 시각까지 포함해요. 밖이면 다음 근무일 시작으로 미뤄요 |
| `IMMEDIATE_RISK_CATEGORIES` | `child_safety` | 근무 시간 밖에도 바로 보내는 긴급 위험 종류. child_safety·staff_attack·legal_external·privacy_leak 중에서 골라 쉼표로 나열 |
| `MEDIA_DIR` | `var/media` | 사진·성장 영상·상담 음성 저장 폴더(3.29·3.44·3.48). 영상은 videos/, 상담 음성은 consultations/ 아래에 저장한다. mock은 mock/ 아래만 초기화하며 상담 음성은 확정 뒤 지움 |
| `GROWTH_VIDEO_TEST_SECONDS` | (비움) | 시험 전용. 정확히 1이면 성장 영상 장당 1초, 나머지는 고정 2.5초. 전환은 항상 0.5초 |
| `VIDEO_PROVIDER` | `mock` | mock 모의 주소 또는 jitsi 방 주소(3.43) |
| `JITSI_URL` | `https://meet.jit.si` | jitsi 방 주소 앞부분. https만(3.43) |
| `JITSI_APP_ID`·`JITSI_APP_SECRET` | 빈 값 | 둘 다 넣으면 jitsi 주소에 입장권을 붙여요. 비밀값은 32바이트 이상(3.43) |
| `CONSULTATION_ANALYZER` | `stub` | 고정 가상 음성 대역. openai를 명시하면 받아쓰기·요약 모델 호출 |
| `LLM_MODEL_TRANSCRIBE` | `gpt-4o-mini-transcribe` | 한국어 받아쓰기 모델. 비우면 이 기본값, 요청 제한 30초·자동 재시도 없음. 역할별 공통 기본 모델과 별개 |
| `PHOTO_AI_BACKEND` | 코드 `fixture`, Compose `insightface` | fixture는 가상 사진 해시의 고정값, insightface는 서버 안에서 얼굴을 찾음, off는 얼굴 없이 흐림만 처리 |
| `PHOTO_INFER_DEVICE` | `cpu` | 얼굴 모델을 돌릴 곳. GPU 서버의 일꾼만 `cuda`로 둠. `cuda`인데 GPU를 못 쓰면 CPU로 넘어가지 않고 오류를 냄 |
| `PHOTO_ACTIVITY_PROVIDER` | `mock` | 활동 글 제안. mock은 외부 호출 없음, openai는 선택한 반 사진 사본을 전송(3.65) |
| `LLM_MODEL_PHOTO` | (비움) | 활동 사진 장면 모델, 비면 LLM_MODEL_DEFAULT. 얼굴 식별은 서버 엔진이 담당 |
| `PHOTO_MODEL_DIR` | 이미지 안 모델 폴더 | models/buffalo_l 아래 검출·인식 두 파일을 읽음. [배포 안내](../../infra/DEPLOY.md#5-6-서버-안에서-얼굴-찾기) 참고 |
| `INSTALL_PHOTO_AI` | `1` (이미지 빌드 인자) | 모델 패키지·해시를 확인한 가중치를 이미지에 넣음. 끄려면 PHOTO_AI_BACKEND=off도 함께 설정 |
| `MOCK_STREAM_DELAY_MS` | `300` | 모의 SSE 이벤트 사이의 간격(밀리초). 음수를 넣으면 0으로 처리 |
| `QA_TOOLS` | `false` | `true`·`1`만 참. 팀 QA 서버에서만 알림장 초기화·사람별 원 도구(3.39~3.40)를 켜고 운영에서는 금지 |
| `OPTIONAL_FEATURES` | `true` | `true`·`false`만 허용, 그 밖에는 기동 시 ValueError. false면 반 사진 정리·얼굴·공개·가족 반 사진, 상담 기록·음성, POST `/consultations/{booking_id}/join`, 반 모임·놓친 얘기, 통학버스, GET `/feed/neighborhood`·PATCH `/posts/{post_id}/neighborhood`, 성장 영상 API와 136 사진 활동 글 제안이 404 NOT_FOUND, 78 상담 방식 변경의 `mode=video`는 422. 보낸 알림장 대표 사진 파일(98)은 기존 교직원·해당 아이 보호자 범위에서 유지하고 그 밖의 반 사진 파일은 공개 상태여도 404다. 이미 동네 공개한 글도 꺼진 것으로 봐서, 반 피드·사진 파일에서 다른 반 보호자에게 열리지 않고 다른 원 보호자의 사진 파일·좋아요·댓글은 404. compose 웹 빌드에도 같은 값이 `VITE_OPTIONAL_FEATURES`로 들어가 진입 버튼이 함께 숨는다(웹은 다시 빌드해야 반영). 필수 피드·피드 사진·얼굴 확인·상담 예약·취소는 유지. 여기서 '선택 기능'은 배포할 때 켜고 끄는 범위를 가리키는 말이고, 이용자가 동의로 고르는 항목(3.31의 선택 동의)과는 다른 말이다. 반 사진을 AI가 아이별로 나눠 전하는 일은 이용약관 제2조가 정한 서비스 내용이다 |
| `LANGSMITH_TRACING`·`LANGSMITH_API_KEY` | (비움) | 둘 다 있으면 모델 호출마다 언제 불렀고 얼마나 걸렸는지를 LangSmith에 남김. 비우면 아무것도 보내지 않음 |
| `LANGSMITH_HIDE_INPUTS`·`LANGSMITH_HIDE_OUTPUTS` | `true` | true면 보낸 글·받은 답을 LangSmith에 보내지 않음(기본). 가상 자료만 있는 서버에서 초안 품질을 볼 때만 둘 다 `false`. 근거는 [법령 대조](../Step5/개인정보_법령_대조.md) 판정표 2번 |
| `LLM_MODEL_DEFAULT` | `gpt-6-luna` | 역할별 모델 칸이 비어 있을 때 쓰는 모델 |
| `LLM_MODEL_SUPERVISOR` | (비움) | 감독 AI 모델 |
| `LLM_MODEL_DOCUMENT` | (비움) | 자료 AI·가상 상담 요약 모델 |
| `LLM_MODEL_MEMORY` | (비움) | 기억 AI 모델 |
| `LLM_MODEL_CHECKER` | (비움) | 검사 AI 모델 |
| `LLM_MODEL_CODE` | (비움) | 코드 AI 모델 |
| `DAILY_NOTE_WRITER_TIMEOUT` | `300` | 초안 입구 함수가 기다리는 제한 시간(초). 넘기면 failed가 되고, 늦게 온 결과는 저장하지 않음 |
| `NOTE_DRAFT_CONCURRENCY` | `5` | 알림장 그래프의 `ThreadPoolExecutor`가 동시에 처리할 최대 아이 수. 최솟값 1이며, 1이면 순서대로 처리함(5.5.1) |
| `OPENAI_API_KEY` | (비움) | 모델 호출에 쓰는 키. 값은 팀이 키를 보관하는 곳에서 받음 |

역할별 모델 칸을 비워 두면 `LLM_MODEL_DEFAULT`를 쓴다. 역할별로 모델을 바꾸는 일은 다섯 에이전트 분리(T43) 뒤에 하며, 앱을 거친 평가에서 이득이 확인된 역할만 팀 결정으로 바꾼다.

공휴일·근무 시간·즉시 알림 위험 종류는 기동할 때 `load_settings()`가 읽는다. 이때 날짜·시각 형식이 틀렸거나, 종료 시각이 시작 시각과 같거나 앞서거나, 위험 종류 목록이 비었거나 허용되지 않은 위험 종류가 들어 있으면 `ValueError`를 내며 기동을 멈춘다. 6.5·6.6의 기한과 알림도 이 설정을 그대로 쓴다.

## 부록 A. 예시 ID

문서 예시, 계약표 부록 A, 팀 자체 30문항이 모두 같은 값을 쓰고, 시드(`db/seeds`)도 이 UUID로 만든다.

| 데모 이름 | 무엇 | 표 | 고정 UUID |
| --- | --- | --- | --- |
| `KG-DEMO-01` | 가상 햇살유치원 | `organizations` | `00000000-0000-4000-8000-000000000001` |
| `CL-DEMO-01` | 만 4세 별빛반 | `classrooms` | `00000000-0000-4000-8000-000000000101` |
| `CL-DEMO-02` | 만 5세 햇님반 | `classrooms` | `00000000-0000-4000-8000-000000000102` |
| `T-DEMO-01` | 우리 반 담임 | `users` | `00000000-0000-4000-8000-000000000201` |
| `T-DEMO-02` | 다른 반 교사(권한 거부 시험용) | `users` | `00000000-0000-4000-8000-000000000202` |
| `teacher03` | 맡은 반이 없는 보조 교사(재배정 시험용, 표시 이름 '보조 선생님') | `users` | `00000000-0000-4000-8000-000000000203` |
| `D-DEMO-01` | 원장 | `users` | `00000000-0000-4000-8000-000000000301` |
| `P-DEMO-01` | 우리 아이 학부모 | `users` | `00000000-0000-4000-8000-000000000401` |
| `P-DEMO-02` | 다른 아이 학부모 | `users` | `00000000-0000-4000-8000-000000000402` |
| `C-DEMO-01` | 우리 아이 | `children` | `00000000-0000-4000-8000-000000000501` |
| `C-DEMO-02` | 다른 아이(권한 거부 시험용) | `children` | `00000000-0000-4000-8000-000000000502` |
| `C-DEMO-03` | 별빛반 노을, 보호자 P-DEMO-02 | `children` | `00000000-0000-4000-8000-000000000503` |
| `RM-DEMO-01` | 상담실 | `rooms` | `00000000-0000-4000-8000-000000000601` |
| `R-DEMO-01` · `R-DEMO-02` | 상담 요청 · 민원 요청 | `requests` | `…000000000701` · `…000000000702` |
| `R-DEMO-08` · `R-DEMO-10` | 하늘 문의 "기침해요" · 노을 귀가 "오늘 할머니가 데리러 가요"(가상) | `requests` | `…000000000708` · `…00000000070a` |
| `K-DEMO-01` · `K-DEMO-02` | 상담 후보 카드 · 민원 회신 카드 | `cards` | `…000000000801` · `…000000000802` |

피드 글 `e01`~`e04`(반 2·원 2)는 `feed_posts`에서 `…000000000e01`~`…000000000e04`를 쓰고, 사진 `f01`~`f05`는 `feed_photos`에서 `…000000000f01`~`…000000000f05`를 쓴다(가상 아이 JPEG, 3.29).

별빛반(`…0101`, 만 4세, teacher01)은 하늘·노을에 `roster_c4.json` 명단의 18명을 더해 20명이다. 명단의 `C4-NN`은 `demo_id("54NN")`으로 바꿔 쓰며, 명단 아이에게는 보호자가 없다. 햇님반(`…0102`, 만 5세, teacher02)에는 바다 1명뿐이다. 반 이름, 교사 표시 이름, 아이 이름과 순서는 `apps/api/app/mock/seed.py`에 있다.


`R-DEMO-08`·`R-DEMO-10` 두 요청은 모의 저장소를 초기화하는 날짜에 접수 상태로 넣는다. 알림장에는 귀가 요청(…70a)만 잇고, 문의(…708)는 받은함에서만 다룬다(#406). 두 요청을 처리할 카드는 아직 만들지 않는다.

그 밖의 데모 요청(…703~707), 문서(…b01~b03), 규칙(…d01)은 `apps/api/app/mock/seed.py`를 참고한다.

## 부록 B. 강사 가이드 체크리스트 대조

| 체크리스트(가이드 33쪽) | 이 문서 |
| --- | --- |
| 구현할 API가 모두 목록 표에 있고 요구사항 ID와 연결된다 | 2장(기본 API 175개(health 제외·QA 4개 포함), 요구사항 열·상태 칸) |
| 서버 주소·인증·오류 형식·/docs·변경 이력이 있다 | 1장, 끝의 변경 이력 |
| 구현할 API마다 상세 명세와 필드 명세 표가 있다 | 3장(기본 API 175개(health 제외·QA 4개 포함); 아래 보완 상세 포함) |
| 형식 오류(422)와 권한·승인 오류(403)를 나눠 적었다 | 4.1 |
| 202를 쓰는 API는 작업 상태·결과·실패 조회가 있다 | 3.19.1, 6.3 |
| Tool마다 성공·실패 출력과 실패 후 처리가 있다 | 5.2, 5.4, 5.5, 5.7 |
| 타임아웃·재시도·중복 실행 방지 규칙이 있다 | 6.1, 6.2, 6.4, 6.7 |
| ID 형식이 같고, 필드와 DB 컬럼의 대응이 분명하다 | 1.5, 5.7, 6.7, 7장 |

## 변경 이력

| 판 | 날짜 | 내용 | 작성 |
| --- | --- | --- | --- |
| v0.22.1 | 2026-12-02 | T38-V2-02 희망 귀가 시각 pickup_time(HH:MM, 선택)을 생성·부분 수정·상세·결정 응답·알림장 입력에 연결하고 교사 목록에 pickup_time·completed_at을 추가. null·기존 행 호환, 수정 시 판 증가·재확인 유지. 활성 API 134개로 변화 없음, DB 마이그레이션 없음 | 태웅 |
| v0.1 | 2026-11-18 | 초안. API 목록 29개와 핵심 6개 상세 명세, 화면용 조회 칸, 검증·권한 규칙, 도구 실패 처리, 실행 규칙, 필드와 DB 컬럼 대응, 설정값을 적음 | 태웅 |
| v0.2 | 2026-11-18 | 나머지 API 상세 명세(3.8~3.23)를 모의 API·OpenAPI와 대조해 채움 | 태웅 |
| v0.3 | 2026-11-20 | 업무 흐름 세 개(5.7), 공휴일·퇴근 뒤 알림 예시(6.6.1), 대표 사례 대조(6.7), 교직원 알림이 실패했을 때의 경고, 원에 남은 답 예외를 더함 | 태웅 |
| v0.4 | 2026-11-20 | 알림장의 아이별 메모, 확인 항목 종류 8개, 반 아이 목록 API(30)를 더함 | 태웅 |
| v0.4.1 | 2026-11-20 | 알림장의 보호자 문의 줄(`inquiry`)과 초안 대기 제한·동시 실행 설정을 더함 | 태웅 |
| v0.5 | 2026-11-20 | 알림장의 AI 원본과 아이별 이력, 내 기억 보기·지우기(31·32), 알림장 다시 만들기(33)를 더함 | 태웅 |
| v0.5.1 | 2026-11-20 | 다시 만들 때 교사 수정본을 지키는 규칙과 이력 구분을 더함 | 태웅 |
| v0.5.2 | 2026-11-20 | 상담 시간 체크·확정 규칙(지난 시간·체크 충돌·보류 중 체크 유지·동시 확정 잠금)을 맞춤 | 태웅 |
| v0.5.3 | 2026-11-20 | 상담 종료 10분 전 알림과, 상담이 지연될 때의 대체 시간 알림(6.6.2)을 더함 | 태웅 |
| v0.6 | 2026-11-21 | 투약·귀가 API(34~36)와 상담 지연 입력 API(37)를 더함 | 태웅 |
| v0.7 | 2026-11-21 | 피드·앨범·사진 공개 범위 API(38~49)를 더함 | 태웅 |
| v0.7.1 | 2026-11-21 | 피드 업로드 크기 제한·권한 검사 순서·파일 삭제 시점을 맞춤 | 태웅 |
| v0.7.2 | 2026-11-23 | 과정 이야기를 걷어내고 문장을 다듬음. 원에 남은 답은 바로 답하지 않고 담임 카드 초안으로만 쓰도록 기획서·에이전트 명세(T14)에 맞춤 | 태웅 |
| v0.8 | 2026-11-23 | 11/20 강사 피드백을 반영함. 2장에 첫 시연 순서와 API별 상태 칸을, 3.19.1에 알림장 접수부터 발송 차단까지의 응답 예시를, 5.5에 먼저 쓰는 도구 세 개의 입력·출력·실패 뒤 행동을, 6.7에 인계 카드 저장 실패 사례를 더함. 3.22·3.23에 DB 모드 적재 결과(읽는 파일 종류·빈 파일·머리말·충돌·새 판·다시 적재)를 더하고, 3.29에 연결된 아이가 없는 학부모의 원 칸 권한을 더함. 문서 머리에 기준 판 표를 두고, 자료 올리기 크기 제한(2MiB·413)과 보류 예정일 경계를 코드에 맞춤 | 태웅 |
| v0.9 | 2026-11-24 | 문서 머리에 2차 검토 링크, 시연 코드 기준 커밋(`ab58b7c`), 1차 검토 뒤 보완 표(바뀐 내용·고친 절·지키는 시험·반영 커밋)를 더함. 코드에 맞춰 6.1에는 요청 처리 3분 마감 때 모델을 잠금 밖에서 부르고 늦은 결과를 버리는 규칙을, 3.3에는 거절 뒤 새 회신 카드를 초안 없이 만들어 직접 쓴 글로만 보내는 규칙을 적음 | 태웅 |
| v0.10 | 2026-11-24 | 위험 등급을 문의·상담에도 붙임(5.7). 문의·상담은 위험 낱말을 짧은 구로 보고(민원은 낱말 하나도 봄), 문의도 다시 분류할 수 있게 하고(3.14), 위험 기한(6.5)·알림 시각(6.6)·알림 제목(3.11)을 세 유형에 맞춤. 위험 상담의 원장 보고 카드는 예약 확정·반려 때 닫고, 판단 필요 상담도 담임이 확정·반려할 수 있음(3.4) | 태웅 |
| v0.10.1 | 2026-11-24 | 요청 대화의 메시지마다 쓴 사람의 역할(`sender_role`)을 더해, 화면에서 학부모 글과 담임 답을 나눠 그릴 수 있게 함(3.2·3.10·7장) | 태웅 |
| v0.11 | 2026-11-24 | 2차 의견 API 2·3, DB 3 반영. 배정 대기 표시·장애 결과 구분·MVP와 팀 확인 남음·동일 HEAD 계약 대조·시험 기준을 적고 참조 판을 맞춤 | 태웅 |
| v0.12 | 2026-11-24 | 요청 흐름 끝까지 점검(11/24) 반영. 학부모 추가 글을 담당자(없으면 원장)에게 알리고 답을 보낸 회신 카드는 빈 초안으로 다시 엶(3.10·3.3), 카드 상세에 대화 `messages`·이전 답 `previous_text`. AI 실패·시간 초과 인계 때도 위험 등급·담임 배정 유지(6.1). 권한 밖 질문은 고정 문구로 바로 안내(아이 일·위험·다툼은 제외). 상담: 희망 시간을 후보 계산에 반영, 원장 보고 확인(`acknowledge`), 확정 충돌 때 보존+새 후보. 투약·귀가: 반려 사유, 학부모 취소(API 50)·입력 수정(API 51), 값은 `requests.care_detail`. 알림 종류 6개(추가 글·재배정·상담 확정·알림장 정정·취소·반려). 알림장: 한도 초과 확인 `return_limit`, 초안 뒤 들어온 요청을 확인 항목으로, 반 카드 `note_batch`·작업 실패 표시, 보낸 알림장 정정(API 52, 판·정정 시각). 보류 재개·확인 만료는 주기 점검(beat)으로. 머리의 '11/27 시연' 문구를 뺌(시연은 12/08 중간 발표). 리뷰 반영: AI 실패로 넘기는 상담은 회신 카드 대신 시간 후보 카드로, 담임이 원장에게 올린 상담 보고는 확인(`acknowledge`) 대신 지시로만 닫음(6.1). | 태웅 |
| v0.13 | 2026-11-24 | [제안] 필수 동의 API 53~55·user.consents_complete·미동의자 6개 쓰기 경로 차단·새 오류 코드·현재 판 데모 시드를 추가하고 OpenAPI와 맞춤. | 태웅 |
| v0.13.1 | 2026-11-24 | 상담 재배정 때 새 담당 일정과 겹치는 후보를 버리고 부족한 만큼 다시 제안하며, 선택한 시간이 사라지면 학부모에게 다시 선택을 안내한다(3.16). 0012·0014를 되돌릴 때 이전 판에서 읽지 못하는 새 알림·이력·결정 행을 정리한다. | 태웅 |
| v0.13.2 | 2026-11-26 | 카드 목록·상세·재분류에 아이·보호자 이름을 더해요. GET /requests를 담임·원장에게 열고 담당 반·유형·답변 주체로 걸러요. 학부모 응답은 유지해요(3.7·3.9). | 태웅 |
| v0.13.3 | 2026-11-26 | [제안] 하루 중 기록 API 56~58·3.33과 API 22의 서버 기록 메모 fallback을 추가함. 기존 초안 요청·응답 칸은 유지함. | 태웅 |
| v0.13.4 | 2026-11-27 | [제안] 원 일정 API 63(3.35)·개인 알림 시간 API 64~65(3.36)·교직원 AI 질문 API 66(3.37)을 더함. 미동의 차단에 교직원 AI 질문을 넣어 일곱 경로. 목록 69개(DB 연결 35·제안 34) | 태웅 |
| v0.13.5 | 2026-11-27 | [제안] 재배정할 선생님 목록 API 70(3.38)을 더함. 원장만, 같은 기관 활성 선생님의 이름·지금 맡은 반만. 데모 시드에 반 없는 보조 교사 `teacher03`(…0203)을 더함. 목록 70개(DB 연결 35·제안 35) 지혜님 백엔드 정리 PM 체크: 본문 옛 숫자(52·56개)를 고치고 2.1의 A 화면·D 모델 칸을 11/27 리허설 기록(FB-021-1)으로 채움. | 태웅 |
| v0.13.6 | 2026-11-27 | [QA 전용] 알림장 다시 시험하기 API 71(3.39)을 더함. QA_TOOLS로만 켜며 한 반·날짜의 알림장·묶음 카드·이력·알림을 삭제하고 답장은 연결만 해제. 목록 71개(DB 연결 35·제안 36) | 태웅 |
| v0.13.7 | 2026-11-27 | [QA 전용] 사람별 QA 원 시드·전체 초기화 API 72·요청 trace API 73·배포 정보 API 74(3.40), QA 안내서를 더함. 목록 74개(DB 연결 35·제안 39) | 태웅 |
| v0.13.8 | 2026-11-27 | [제안] 아이 프로필 사진 API 75·급식 참고 사진 API 76·77(3.41)을 더하고, 반 아이 목록·내 정보·로그인의 아이에 profile_photo를 더함. 프론트가 임시로 쓰던 데모 아이 ID 고정 사진·다른 기관 공개 식단 사진을 서버 사진으로 바꿈. 목록 77개(DB 연결 35·제안 42) | 태웅 |
| v0.13.9 | 2026-11-30 | [제안] T56 화상 방식 변경·참여자 접속·가상 음성 접수·비공개 기록 조회·수정/확정 API 78~82(3.42~3.46)를 더함. 예약 mode·접속 시간 창·실제 녹음 금지·분석 실패 재업로드·확정 뒤 원본 삭제·설정값을 구현과 맞춤. 목록 82개(DB 연결 35·제안 47) | 태웅 |
| v0.14 | 2026-11-30 | [제안] T60 동네 공개 API 83~84(3.47)·성장 영상 API 85~87(3.48)를 더함. 3.29에 동네 칸·공개 기본값·가상 이웃 시드, 6장에 영상 상태·작업 재사용, 7~8장에 저장 대응·시험 설정을 반영함. 동네 사진·식별정보 제외, 보호자 영상 권한·사진 변경 만료·퇴소 삭제를 설명함. 목록 87개(DB 연결 35·제안 52), 화면 연결·다른 원 글 신고는 후속 | 태웅 |
| v0.15 | 2026-11-30 | [제안] 동네 사진·인증 파일·공개 안내를 현재 동작으로 맞추고, 좋아요·댓글 API 88~92(3.49·3.50)과 응답 건수·작성자 표시·글쓴이 알림·QA 정리(0027)를 설명함. 목록 92개(DB 연결 35·제안 57), 공유하기는 화면 후속 | 태웅 |
| v0.16 | 2026-11-30 | [제안] 교사 사진 접수·하루 정리·얼굴 지정·공개·가정 목록·파일 API 93~98(3.51), 피드 얼굴 확인 API 99·100(3.52)를 더함. 3.29의 자동 태그·흐린 사진/비슷한 사진 표시·새 보호자 확인 알림과 0028 저장 구조를 구현에 맞춤. 목록 100개(DB 연결 35·제안 65). 사진 엔진 평가·라이선스·배포 설정을 연결함 | 태웅 |
| v0.17 | 2026-11-30 | [제안] 교사 공개 사진·피드 파일을 원본 그대로 제공하도록 3.29·3.51·3.52와 API 98 설명을 고침. 후보 보호자는 칸·사진 권한을 통과한 뒤 원본에서 확인함 | 태웅 |
| v0.18 | 2026-11-30 | [제안] 사진 공개 범위 설정 API 48·49를 삭제하고 3.29를 같은 반 고정 규칙으로 맞춤. 자동·수동 태그 모두 같은 규칙을 쓰고 글쓴이와 동네 공개 글을 볼 수 있는 사람은 사진을 모두 보며 원 칸 교직원·미태그 사진 권한은 유지함. 활성 API 98개 | 태웅 |
| v0.19 | 2026-11-30 | [제안] T59 반 모임·놓친 얘기·통학버스 API 101~112(3.53~3.55)의 목록·8칸 명세·입력·응답·권한·알림·실패·삭제 규칙을 더함. QA 초기화에 확정 모임·참석·읽음을 포함함. 활성 API 110개, DB 연결 35·제안 75 | 태웅 |
| v0.19.1 | 2026-12-01 | 11/28 멘토링의 투약 오기 위험을 반영해 알림장 투약·귀가 줄을 구조화 입력·완료 기록으로 코드가 작성함. 돌봄 요청·줄은 쓰기·검사 AI 입력에서 제외하고, 메모가 없으면 모델 호출을 생략함. mock·DB의 고정 귀가 누락 시연을 없애고 초안 뒤 새 돌봄 요청도 코드가 바로 줄과 문장 포함 sensitive 확인으로 반영함(3.19·3.27·5.5). 취소·반려는 줄과 확인을 빼고 입력 수정은 문장을 갱신하며, 돌봄 줄이 있는 메모는 아이 줄 누락만으로 재작성하지 않음. | 태웅 |
| v0.20 | 2026-12-01 | [제안] 회원가입 0032의 API 113~135·3.56~3.64, 휴대폰 로그인·내 정보 소속 목록, 계정/소속 토큰, 초대·승인·카카오·전체 탈퇴·환경값을 현재 mock·DB 구현과 맞춤. 활성 API 133개(DB 연결 35·제안 98). 실제 문자는 mock만 지원 | 태웅 |
| v0.20.1 | 2026-12-02 | [제안] 선택 기능 서버 스위치 `OPTIONAL_FEATURES`(기본 true)를 더함. false면 반 사진·화상 상담 접속·상담 기록·반 모임·통학버스·동네 공개·성장 영상 API 27개가 404이고, 이미 동네 공개한 글도 다른 반·다른 원에 열리지 않음. 74번 `/qa/info` 응답에 `optional_features`를 더함(#442) | 태웅 |
| v0.20.2 | 2026-12-02 | [제안] 통학버스 운행을 해당 방향 마지막 정류장 도착 또는 마지막 위치(없으면 시작)부터 10분 무소식이면 자동으로 끝내고 위치 기록을 모두 지움(3.55). 수동·자동 종료 모두 종료 이유(manual·last_stop·idle)를 기록하고, DB 모드는 워커가 1분마다 확인함. 응답 모양은 그대로 | 태웅 |
| v0.21 | 2026-12-02 | Y-183 사진 활동 제안 API 136·3.65, 초안 activity_items·대표 사진·검사 근거·재생성 유지, 가상 원 제한·503·사진 파일 404·설정값을 현재 mock·DB 코드와 맞춤. 활성 API 134개(DB 연결 36·제안 98) 선택 기능 스위치를 끄면 136도 404이고 78의 `mode=video`는 422(#442 후속) | 태웅 |
| v0.22.2 | 2026-12-02 | [제안] Y-204 로그인 유지 API 137·3.66와 재발급 토큰·만료 필드, 기본 30일 연장·판 검사·401 재시도·앱 재시작 복원·로그아웃 한계를 더함. 활성 API 135개(DB 연결 36·제안 99) | 태웅 |
| v0.22.3 | 2026-12-03 | [제안] 3.65 활동 글 제안 응답에 `activities[].check_note`(선생님만 보는 확인 안내, 1~200자 또는 null)를 더했어요. `text`는 학부모 알림장에 그대로 가는 문장만 담고, 확인 안 된 후보에는 안내가 항상 있어요(모델이 비우면 서버 기본 안내). 초안에 저장하는 반 활동 글(`activities`)은 activity_items의 `text`만 줄바꿈으로 잇고 앞의 "제목: "은 넣지 않아요(학부모 '오늘 하루'에 글만). 요청 모양·DB는 그대로예요. |
| v0.22.4 | 2026-12-03 | [제안] 35번 `GET /care-requests` 항목에 접수 시각 `created_at`을 더함. 알림장 만들기 화면이 '그날 접수된 투약·귀가 요청'을 서버와 같은 기준으로 세는 데 씀. 기존 칸은 그대로 | 태웅 |
| v0.22.5 | 2026-12-03 | [제안] 검사만 못 넘은 문의·민원 답변 초안을 지우지 않음(5.7): 검사 한도·검사 실패 인계 카드와 새 글 재초안에 `draft.text` + `check_result.passed=false`·지적이 같이 감. 그런 카드는 그대로 `approve`하거나 글을 안 고친 채 `edit_approve`하면 409 `INVALID_TRANSITION`, 고친 글만 발송(3.3). 인용 불일치는 협업 그래프에서도 다시 쓰게 하고, 마지막 시도까지 안 맞으면(부분 답변의 근거 인용 포함) 검사로 보내지 않고 초안 없는 카드로 넘기며 지적 문구를 사실대로. 3분을 넘겨 온 초안은 손대지 않은 빈 카드일 때만 채움(6.1). 교직원 질문은 검사만 못 넘은 답에 안내 한 줄을 붙여 줌. 응답 모양·OpenAPI는 그대로 | 태웅 |
| v0.22.6 | 2026-12-04 | [제안] 글로만 적은 투약·귀가 요청을 감독 AI가 읽어 빈 칸(약 이름·용량·시간, 데리러 오는 분·관계)을 채우고 missing_fields를 다시 계산(3.27). 본문에 글자 그대로 있는 값만 저장, 없는 칸은 그대로 빠진 정보. 읽은 표시는 `care_detail.ai_read_fields`. 요청·응답 모양·이력 종류·DB 판은 그대로(v0.22.5·v0.22.6은 열린 PR #480·#485가 씀) | 태웅 |
| v0.22.7 | 2026-12-04 | 화면 QA 서버 정리: 읽기 실패 자료는 접수 응답의 오류·실패 이력만 남기고 자료 행을 제거한다. 같은 요청의 원장 보고·담임 카드 상세에 최신 원장 지시를 제공하고 초대 생성의 nullable 필수 칸을 null로 유지한다. 관찰 기록 500자 초과는 기존 422·body 필드 계약을 시험으로 고정한다. | 태웅 |
| v0.22.8 | 2026-12-04 | [제안] QA A3·A4·A9·A12·A13·A15: 알림장 PATCH에 선택 version을 더하고 내용 저장 때 판을 올려요(기존 화면은 생략 가능). 공통 스키마에서 필수 글의 공백을 거절하고, 본문·쿼리는 같은 검사로 문자열 NUL을 거절해요. 저장된 빈 알림장도 확인·발송 전에 같은 본문 검사로 막아요. 옛 공백 자료는 조회 가능해요. 모임 후보는 만들 때 한 번 읽은 현재 시각 이후만 남기고, 학부모 돌봄 수정 충돌은 요청 내용이 바뀌었다고 안내해요. | 태웅 |
| v0.22.9 | 2026-12-04 | 다시 만들기는 draft·needs_check 알림장을 담임 수정 이력(daily_note_edited)이 있을 때만 보존하며, 코드가 붙인 보호자 요청 줄로 인한 content 차이만으로는 보존하지 않는다. | 태웅 |
| v0.22.10 | 2026-12-08 | #494 후속: 아이 줄에 사진 출처 `photo`·`photo_id`를 허용해요. 자료 찾기는 `NOTE_GATHER` 기본 꺼짐이며 같은 입력의 활동에 연결된 아이별 사진 메타데이터만 읽어요. | 태웅 |
| v0.22.11 | 2026-12-09 | [제안] 글이 빈 답장 카드에도 사정이 항상 같이 감(5.7): 근거 없음·충돌이면 `check_result.issues[].problem`에 코드가 확인한 사실(`자료에서 근거를 찾지 못했어요.`·`자료끼리 내용이 달라요.`), AI가 답을 내지 못한 카드(검색·작성 오류, 3분 초과·실행 오류·카드 누락)도 코드가 아는 사실 한 줄이 들어감. 작성 AI가 담임에게 쓴 설명은 검사를 거치지 않은 글이라 `check_result`가 아니라 `draft.teacher_note`(선택)로 따로 가고, 화면은 검사 AI 지적과 구분해 'AI 메모(확인 전)'로 보여 줌. 근거가 없을 때 AI의 솔직한 답은 검사 AI를 통과한 경우에만 `draft.text`에 실림(`passed=false` 유지). 새 글 재초안은 옛 메모를 새 메모로 바꾸고, 글 없이 끝나면 다른 초안 칸과 판은 그대로 두고 `check_result`와 메모만 바꿈. 응답 모양 변화는 `draft`(자유 객체)의 선택 칸 하나뿐이고 OpenAPI·DB는 그대로(v0.22.10은 열린 PR #499가 씀) | 태웅 |
| v0.22.12 | 2026-12-11 | 거절 이유로 규칙을 제안할 때 최근 90일 안의 거절만 센다(`REJECTION_RULE_WINDOW_DAYS`). 90일이 지난 거절 기억은 목록에 남지만 셈에서 빠진다. 영민 메모리 조사 7장 4번 결정. | 태웅 |
| v0.22.13 | 2026-12-14 | 지운 것이 남지 않게 함(개인정보 보호법 제21조·제23조·제37조 대조, [법령 대조](../Step5/개인정보_법령_대조.md)). 응답 모양은 그대로. 피드 글 삭제는 본문·댓글 본문·좋아요·사진 행과 그 사진의 얼굴·학습 자료까지 지움(3.29). 댓글·관찰 기록 삭제는 본문도 비움(3.50·3.33의 실행 규칙). 얼굴 특징값은 동의한 아이로 정해진 얼굴에만 저장하고, 교사나 보호자가 확인하면 사진에서 다시 읽음(3.51). 탈퇴는 기억과 내 응대 규칙도 지움(3.64). 확정하지 않은 상담 기록은 7일 뒤 음성·받아쓴 글·초안을 지움(3.44·3.46). 후보만 붙은 얼굴도 특징값을 저장하지 않음, 0034가 배포 전 삭제 표시된 글·댓글·관찰 기록 본문도 비움 | 태웅 |
| v0.22.14 | 2026-12-14 | [제안] 가입 동의를 확인 3·필수 동의 4로 나눔(3.31): 이용약관·개인정보·AI 처리는 '확인' 문구로, 건강·얼굴은 민감정보라 따로 받는 필수 동의로, 동네 공개는 필수 그대로. 약관 판 `2026-12-12`, 표시 문구에서 LangSmith를 빼고 얼굴·동네 공개 항목에 꼭 필요한 까닭을 적음. 보호자 동의 확인 문자(`guardian_notice`), 동네 공개 사진을 표시된 아이 보호자의 현재 판 동의로 가르는 규칙, `LANGSMITH_HIDE_INPUTS`·`LANGSMITH_HIDE_OUTPUTS`(기본 true)를 더함. 근거는 [법령 대조](../Step5/개인정보_법령_대조.md) | 태웅 |
| v0.22.15 | 2026-12-15 | 돌봄 메모에 선택 항목 `structured.category`를 추가하고 보호자가 확인한 분류 메모를 일반 메모 5건과 별도로 우선 조회한다(3.25). | 태웅 |
| v0.22.16 | 2026-12-15 | 보호자 기억의 변경 대상과 종료 기록(`replaces`, `superseded_by`, `superseded_at`), 미확인 돌봄 후보의 14일 뒤 정리를 명시했다(3.25). | 태웅 |
| v0.22.17 | 2026-12-14 | 3.51의 반 사진을 같은 원에서 반·촬영일별로 한 장씩 돌아가며 처리한다. 요청과 응답 형식은 그대로다. | 태웅 |
| v0.22.19 | 2026-12-14 | 사진 활동 제안·상담 녹음의 가상 원·가상 음성 조건 삭제, 국외 전송은 AI 처리 확인(#517)으로. QA 도구 화면에 가상 상담 녹음 올리기 추가 | 태웅 |
| v0.22.20 | 2026-12-21 | 3.65 활동 글 제안에서 얼굴마다 아이와 보호자 동의를 확인하고, 조건에 맞지 않는 사진은 빼고 나머지로 찾아요. 뺀 사진과 이유는 `skipped_photos`·`skipped_photo_count`로 알려요. 얼굴이 없는 사진의 아이 없음 확인 API 138을 더해 활성 API는 136개예요(DB 연결 36·제안 100). | 태웅 |
| v0.22.21 | 2026-12-22 | 3.51의 가정 공개(API 96)가 확인할 얼굴이 남은 사진을 409로 막고 `details.faces`로 알려요. 코드에 있던 교직원 검토함 API 139·140(3.67)을 문서에 더해 활성 API는 138개예요(DB 연결 36·제안 102). | 태웅 |
| v0.22.22 | 2026-12-22 | 반 사진 정리(3.51)에서 모든 원에 같은 흐림 판정 규칙을 적용한다. 라플라시안을 통과한 사진만 키가 있으면 Jev로 다시 본다. blur_score는 기존 라플라시안 분산을 유지한다. | 태웅 |
| v0.22.23 | 2026-12-22 | [제안] 보호자 얼굴 등록 API 141~143과 담임이 반 아이들의 등록 상태를 보는 API 144(3.68)를 더해요. 활성 API는 142개예요(DB 연결 36·제안 106). | 태웅 |
| v0.22.24 | 2026-12-22 | [제안] 예약 응답에 예상 종료·예상 시작·녹음 시작 시각을 더하고, 상담 녹음 상태 API 145(3.69)를 더해요. 종료 10분 전 알림과 늦어짐 알림이 상담 중인 보호자에게도 가요. 화상 입장과 입장권은 늦어진 종료 시각을 따라요(3.43). 상담 대본 글 입력도 보호자 동의를 확인해요. 상담 방식은 신청 때 고르고(`consult_mode`) 확정 때 정하며(`mode`), 화상은 상담실을 막지 않아요(3.1·3.4·3.42). 활성 API는 143개예요(DB 연결 36·제안 107). | 태웅 |
| v0.22.25 | 2026-12-22 | [제안] 확정한 상담을 이유를 적고 취소하거나 같은 대화에서 시간을 다시 잡는 API 146(3.70)을 더해요. 요청 상세 `consultation.cancellations[]`, 알림 종류 `consultation_cancelled`, 표시 이름 "상담 취소됨"이 새로 생겨요. 활성 API는 144개예요. | 태웅 |
| v0.22.26 | 2026-12-22 | 3.51의 단체 사진은 같이 찍힌 다른 아이가 퇴소·탈퇴·동의 철회·반 이동을 해도 남은 아이 집에 원본 그대로 보여요. [제안] 선생님이 사진 한 장을 내리는 API 147을 더해요. 활성 API는 145개예요. | 태웅 |
| v0.22.27 | 2026-12-23 | [제안] 3.68의 141 응답에 선택 칸 `reason`·`missing`을 더해요. 등록이 `failed`일 때만 오고(`reason`은 few·directions·mismatch·error, `missing`은 모자란 방향 이름), 담임용 144에는 주지 않아요. 모자란 방향 이름은 업무 이력(`events`)의 같은 JSON에 `missing`으로 한 칸만 더 남겨요. 지금 있는 칸과 주소는 그대로예요. 활성 API 수는 그대로예요. | 태웅 |
| v0.22.28 | 2026-12-23 | [제안] 3.66의 재발급 토큰을 한 번 쓰면 새 토큰으로 바꾸는 회전을 더해요. 주소와 응답 모양은 그대로이고 토큰에 jti·fam이 더해져요. 옛 토큰을 60초 뒤 다시 쓰고 이어받은 토큰이 이미 쓰였으면 로그인 묶음을 끊어요. DB 0064 표 `refresh_tokens`. | 태웅 |
| v0.22.29 | 2026-12-23 | [제안] 안내문의 문장마다 대상(원 전체·반·만 나이)을 AI가 제안하고 원장·담임이 확인하는 API 148~150(3.71)을 더해요. 확인한 것만 학부모 질문 답의 자료에 해당 여부로 붙어요. | 태웅 |
| v0.22.30 | 2026-12-24 | 3.51의 반 사진 상태에 `failed`를 더해요. 하루 넘게 정리하지 못한 처리 중 사진은 `failed`로 닫고 담임에게 `class_photo_failed` 알림을 보내요. 공개 묶음에 정리 중·실패 사진이 있으면 409로 막아요(⑦·⑧). 요청·응답의 칸은 그대로고, 상태 값만 하나 늘어요. | 영민 |
| v0.22.31 | 2026-12-24 | [제안] 휴대폰 알림 기기 API 151·152(3.72)를 더해요. 앱 안 알림을 보낸 뒤 안드로이드 폰에 종류별 정해진 제목만 띄워요. 기존 주소와 응답은 그대로예요. DB 0065 표 `push_devices`, 설정 `FCM_SERVICE_ACCOUNT_B64`. | 태웅 |
| v0.22.32 | 2026-12-24 | [제안] 알림 네 가지 `consultation_starting`·`class_photo_published`(아이를 가리키는 `subject_type="child"`)·`join_approved`·`care_handled`를 더해요(3.11 표·6.6.2). 투약 알림은 근무일 08:30~19:00이면 바로, 밖이면 다음 근무일 08:30이에요(6.6, 설정 `MEDICATION_HOURS`). 주소·응답 칸은 그대로고 알림 종류 값만 늘어요. DB 0066. | 태웅 |
| v0.22.33 | 2026-12-24 | [제안] 3.55 통학버스: 노선 시간표대로 모의 운행이 저절로 출발하고 1분마다 자리가 움직여요. 112 `BusActive`에 `direction`·`stops[]`(정류장 이름·도착·예정·우리 정류장)·`progress`(줄 위 자리)를 더해요. 기존 칸과 주소는 그대로예요. DB 0068 표 `bus_schedules`, `bus_runs`에 `schedule_id`·`service_date`·`progress`. | 태웅 |
| v0.22.34 | 2026-12-24 | [제안] 3.24 반 아이 목록에 `items[].care_notes`를 더해요. 그 반 담임과 같은 원 원장이 보호자가 확인한 돌봄 메모를 받아요(다른 반은 404). AI 입력은 그대로예요 |
| v0.22.35 | 2026-12-25 | 3.44의 API 80은 초안이 있는 상담에 음성을 다시 올리면 앞 대본에 이어 붙여 요약을 다시 만들어요(⑧-1). 409의 `details`에 `problem`·`uploaded`를 더하고, 고친 초안·확정한 기록이 있으면 API 145의 녹음 시작을 409로 막아요. 주소와 응답 모양은 그대로예요. | 태웅 |
| v0.22.36 | 2026-12-28 | 3.55 통학버스: 선생님이 원 일정에서 확인한 쉬는 날(휴원·방학)에는 시간표 운행이 저절로 뜨지 않고, 운행 전 보호자 화면의 다음 운행도 그날을 건너뛰어요. 지금까지는 `HOLIDAYS`와 요일만 봤어요 | 태웅 |
| v0.22.37 | 2026-12-28 | 3.23 자료 상세를 학부모가 열면(원 일정 출처) 칸 모양은 같고 `conflicts`는 [], `error`는 null이에요. 충돌 목록에 교직원 전용 자료의 제목·값·위치가 들어 있을 수 있어서예요. ⑤에 학부모 범위를 적었어요 | 태웅 |
| v0.22.38 | 2026-12-28 | 3.35 원 쉬는 날(closed=true)은 원장만 정하고 취소해요. 담임이 쉬는 날을 새로 확인하거나 보통 일정과 서로 바꾸거나 지우면 403 FORBIDDEN_ROLE이에요. 보통 일정은 그대로 담임도 확인·취소해요 | 태웅 |
| v0.22.39 | 2026-12-28 | [제안] 3.11 알림 종류에 `care_undone`을 더해요. 선생님이 투약·귀가 완료를 되돌리면 요청한 보호자에게 이유와 함께 가요. 주소·응답 칸은 그대로고 알림 종류 값만 늘어요. DB 0071. | 태웅 |
| v0.22.40 | 2026-12-28 | [제안] 3.12 받은함 `items[]`에 `received_at`·`finished_at`을 더하고, `filter=done`만 끝난 시각이 최근인 것부터 줘요. 다른 칸의 순서와 주소는 그대로예요. | 태웅 |
| v0.22.41 | 2026-12-28 | 3.23 자료 목록을 학부모도 받아요. 상세와 같은 범위(보호자용·사용 중·원 전체나 아이 반)에서 통신문·식단표만, 적재가 끝난 것만 나와요. `conflicts`는 [], `error`는 null이고 칸 모양과 쪽 나누기·정렬은 교직원 목록과 같아요. 교직원 목록은 그대로예요. | 태웅 |
| v0.22.42 | 2026-12-28 | 3.22 자료 올리기: PDF·DOCX·HWPX의 표를 칸 그대로 마크다운 표로 읽어요(전에는 글자만 이어 붙여 달력·시간표의 칸이 풀렸어요). API 주소·응답 모양·DB는 그대로이고 조각(`chunks[].content`)의 글 모양만 바뀌어요. 글 뽑기는 `to_markdown` 한 곳이에요 | 태웅 |
| v0.22.43 | 2026-12-28 | [제안] 3.53 반 모임: 지난 모임(정한 시간이 지났거나 후보가 모두 지남)에는 참석 응답을 받지 않고, 지난 후보로 시간을 정하지 못해요(409 INVALID_TRANSITION). 응답 모양은 그대로예요 | 태웅 |
| v0.22.46 | 2026-12-28 | API 121(담임 반 배정 해제)·123(원아 명단 고치기)을 원장 '원 준비' 화면에 연결했어요. 서버 계약은 그대로예요 | 태웅 |
| v0.22.48 | 2026-12-28 | 3.37 교직원 AI에게 묻기 응답에 `actions`(말로 시킨 일의 확인 카드 다섯 종류)를 더해요. 카드가 부르는 기존 API에 선택 칸만 더해요: 3.35 POST `replaces`·DELETE `if_date`·`if_end_date`·`if_closed`와 409 `EVENT_CHANGED`, 3.32·3.33 POST `once`. 칸을 안 보내면 지금과 같아요. 새 표·마이그레이션은 없어요 | 태웅 |
| v0.22.49 | 2026-12-28 | [제안] 자료 공통 제목 `display_title`: 3.22 올리기에 선택 칸, 3.23 목록·상세에 칸을 더하고 고치기 API 155(`PATCH /documents/{document_id}`)를 더해요. 0072 전에 올린 자료는 null이에요. 학부모 목록의 `title`에 나가던 파일 이름도 상세와 같은 '가정통신문 · 12/28'로 바꿨어요(#790과 같은 처리). 다른 칸은 그대로예요 | 태웅 |
| v0.22.50 | 2026-12-29 | 3.22 자료 올리기: 한글 5.0 뒤의 .hwp도 읽어요(전에는 "hwpx나 PDF로 저장해 올려 주세요"로 돌려보냈어요). 표는 HWPX와 같은 마크다운 표예요. 한글 97 같은 옛 형식·암호·깨진 파일은 까닭을 나눠 알려요. API 주소·응답 모양·DB는 그대로예요 | 태웅 |
| v0.22.51 | 2026-12-29 | [제안] 화면이 글을 되짚던 값을 응답 칸으로 더해요. 3.2 `messages[].scope_notice_kind`·`timeline[].stage`, 3.2·3.9·3.27 `resolution`, 3.7 `evidence[].source_kind`, 3.11 `photo_date`, 3.27 `sort_minute`·인계자 `relation`, 3.33 `quick_options`, 3.37 `task_keys`·`display_answer`·`show_care_link`, 3.45 `failure_message`, 3.67 `hold_codes`·`risk_level`·`can_resolve_in_inbox`·`confirm_resolves`예요. 있던 칸은 그대로예요. 3.54 반 글 요약은 한 줄 이상이면 돼요(DB 0073) | 태웅 |
| v0.22.52 | 2026-12-29 | [제안] 3.18·3.22·3.23에 식단 확인 상태와 할 일을 더하고 원문 확인·날짜별 식단 조회를 연결해요(156~158, 3.23.1). 번호로 알 수 없는 알레르기 음식은 올린 사람에게 물어요. DB 0074. | 태웅 |
| v0.22.53 | 2026-12-29 | [제안] 다른 자료와 다르게 적힌 곳(3.23.2): 자료를 세우지 않고 그 줄만 물어요. 3.22·3.23의 `conflicts[]`에 칸을 더하고 `comparison`·`open_conflicts`·`checking`, 3.18의 `document_tasks`, API 159·160를 더해요. 새로 올린 자료는 `conflict_pending`이 되지 않아요. DB 0075. | 태웅 |
| v0.22.54 | 2026-12-29 | 3.2 상담 접수: 상담을 여러 글에 나눠 써도 분류 AI가 같은 상담의 말(`continues`)이라고 읽은 글만 앞 상담에 이어요. 배정 기록의 `flags`에 `continues`와 원문 위치 `consultation_spans`가 더해져요. 같은 보호자의 다른 자녀 이름은 '보호자의 다른 자녀'라는 자리표로 가려 보내고, 그 아이의 개인 기록은 이 접수에서 열지 않아요. 할 수 없는 부탁이 섞여도 나머지 부탁은 담임에게 남아요. 주소·응답 모양·DB는 그대로예요 | 태웅 |
| v0.22.55 | 2026-12-29 | 3.19 준비물: 쓴 글은 통신문과 어긋나도 지우지 않고 확인을 함께 붙여요. 비우면 통신문 전체에서 다음 등원일 것을 찾아요. 보낸 알림장의 정정 글에 다른 아이 이름과 같은 글자가 있으면 AI가 문장을 보고 정하며, 다른 아이 이야기이거나 확인하지 못했을 때만 422예요. 3.65 활동 후보는 그날 한 활동 수만큼 나와요. 주소·응답 칸은 그대로예요. | 태웅 |
| v0.22.56 | 2026-12-29 | #793: 알림장은 결석 여부와 관계없이 반 전체에 보내요. 모든 아이 초안을 확인한 뒤 한 번에 보내고, 준비물 챙김 표시는 유지해요 | 태웅 |
| v0.22.58 | 2026-12-29 | 3.7 교직원 카드 상세에 `escalation_note {text, by, at}`를 더해요. 보고할 때 선택으로 쓴 말이 원장 카드와 받은함 글에 보이고, 보호자 응답과 AI 입력에는 넣지 않아요. 결정 API의 기존 `reason_text`·500자 한도를 써요. 새 표·마이그레이션은 없어요. | 태웅 |
| v0.22.59 | 2026-12-29 | 3.25에 서버 생성 제목·사유 표시, 3.65에 서버가 부여한 후보 번호를 더해요. 직접 쓴 글과 표시가 없는 옛 기억은 보존하며 같은 제목의 활동도 별개로 골라요. | 태웅 |
| v0.22.60 | 2026-12-29 | [제안] 자료에서 옮긴 일정(3.23.3): AI가 모든 종류의 자료에서 행사·기간·쉬는 날을 읽어 원 일정의 확인 전 줄로 둬요. 3.22·3.23의 `event_review`, 3.35의 `occasion`·`kind`·`conflict_group_id`·`candidate_id`·`checking`과 POST의 `kind`, 3.18 `document_tasks`의 `closed`·`events`를 더해요. 원 일정의 conflict는 이름·2주 규칙 대신 3.23.2의 고르지 않은 엇갈림을 봐요. 모임 후보(3.53)는 그날 모이는 행사만 피하고 날마다 하나씩 골라요. DB 0076. 확인 전 쉬는 날은 보호자 질문의 근거에 쉬는 날이라고 적지 않고, 한꺼번에 확인하는 단추에서도 빼요. | 태웅 |
| v0.22.61 | 2026-12-29 | [제안] 그림과 다를 수 있는 줄 확인(3.23.4): 자료 응답에 `reading_review`를 더하고(보호자에게는 null), 가린 그림 조각 보기(161번)와 한 줄 확인·고치기(162번)를 더해요. 앞선 칸과 주소는 그대로예요. | 태웅 |
| v0.22.62 | 2026-12-29 | [제안] 앞날 준비물: `GET /children/{child_id}/supplies`(163번)를 더하고, 묻고 전하기 계획의 `look[]`·`remaining[]`에 가져갈 날 `need`를 더해요. 앞선 칸과 주소는 그대로예요. | 태웅 |
| v0.22.63 | 2026-12-29 | [제안] 스캔 PDF·찍은 서류(jpg·jpeg·png·webp)를 기존 쪽 읽기로 연결해요. 업로드는 2MiB 그대로이며, 웹에서 2400 JPEG95→85→75로 준비해요. 미독 쪽과 실제 추출 글 대체를 구분하고 옮긴 글·의심 줄은 저장 전에 가려요. 주소와 응답 칸은 그대로예요. | 태웅 |
| v0.22.64 | 2026-12-30 | 3.37 교직원 AI에게 묻기: 담임이 물으면 맡은 반 아이들의 챙길 것에서 찾아 아이 이름과 보호자가 적은 글을 answer에 적어요. 주소와 응답 칸은 그대로예요. | 태웅 |
| v0.22.65 | 2026-12-30 | 칸만 더해요. `GET /staff/teachers`(원장)에 맡은 선생님이 없는 반까지 담은 `classrooms[]`(id·name), 반 사진·피드 사진 응답에 `same_file_key`(같은 원에서 파일이 같으면 같은 값, 앨범에서 한 번만 보이는 데 씀), 요청 상세의 `consultation`에 `off_wish`(바란 때에 빈 시간이 없어 다른 때만 알려 드렸으면 true). 3.11 알림 종류에 `org_post`(알림을 켠 원 소식 → 보호자)가 있어요. 주소는 그대로예요 | 태웅 |
| v0.22.66 | 2026-12-30 | 칸만 더해요. `POST /parent/ask` 응답의 `send`에 `question`(투약·귀가 글에 선생님께 묻는 말이 따로 있으면 true). |
| v0.22.67 | 2026-12-30 | 칸만 더해요. `POST /parent/ask` 요청에 `just_sent`, 응답에 `adds_to_sent`와 `send`의 `dates[]`·`closed[]`·`more`·`extends_sent`. `POST /requests`에 `care_dates[]`(날마다 요청 하나), `POST /requests/{id}/messages`에 `all_days`, 요청 상세에 `linked[]`(보호자만). DB는 그대로예요. | 태웅 |
| v0.22.68 | 2026-12-30 | 칸만 더해요. `POST /parent/ask` 요청에 `chosen_type`, 응답의 `send`에 `date_unclear`. `PATCH /requests/{id}/care`에 `care_date`(할 날 고치기). 교직원 케어 목록의 `care_checks`에 `medications`(글에 약이 둘 이상). DB는 그대로예요. | 태웅 |
| v0.22.69 | 2026-12-30 | 칸만 더해요. `POST /requests/{id}/slot-choices` 요청에 `ask_teacher`, 요청 상세 `consultation`에 `open_hours`·`outside_hours`·`asked_teacher`·`question`·`wishes[]`. 담임이 글로 답한 상담의 보호자 상태 문구는 "선생님 글을 확인해 주세요"예요. DB는 그대로예요. | 태웅 |
| v0.22.70 | 2026-12-30 | 칸만 더해요. 카드 상세에 `card.after_booking`. 상담을 확정한 뒤 보호자가 이어 쓴 글은 예약을 그대로 둔 채 담임이 답하거나 `complete`로 마무리하고, 원장 보고에는 지시(3.15)를 남길 수 있어요. 미뤄 둔 요청에 보호자가 글을 보태면 보류한 카드를 닫고 새 카드로 이어요(3.10의 추가 글 표). | 태웅 |
| v0.22.71 | 2026-12-30 | 칸만 더해요. 35번 `GET /care-requests`의 `items[]`에 보호자가 이어 쓴 마지막 글 `last_word`와 칸을 고친 때 `field_edits[]`. 51번으로 칸을 고치거나 글을 이어 쓰면 AI가 마지막 글이 칸과 어긋나는지 다시 읽어 `last_word.differs`에 남겨요. AI는 칸을 바꾸지 않아요. | 태웅 |
| v0.22.72 | 2026-12-30 | 3.50에 답글과 댓글 좋아요를 더해요. `POST /posts/{post_id}/comments`에 선택 `reply_to`, 댓글에 `parent_id`·`reply_to_label`·`like_count`·`liked_by_me`·`deleted`, API 173·174(댓글 좋아요)예요. 목록은 답글을 원댓글 바로 밑에 둬요. 알림 `feed_comment`의 제목을 '새 댓글이 달렸어요'로 바꿨어요. DB 0078 | 태웅 |
| v0.22.73 | 2026-12-30 | [제안] 원 대표 전화번호. `PUT /organization/phone`(원장)과 `GET /me`의 `org_phone`을 더해요. `GET /requests`의 줄에 `urgent`(boolean, 급한 글로 읽었는지)를 더해요. DB 0079 `organizations.phone` | 태웅 |
| v0.22.74 | 2026-12-30 | 칸은 그대로예요. 묻고 전하기 계획의 `consultation`은 지난 366일부터 앞으로 366일까지 한 번에 찾아요. 보호자 요청 목록의 `consult_start`를 끝난 상담에도 줘요. | 태웅 |
| v0.22.75 | 2026-12-30 | 칸만 더해요. `POST /requests`에 `medications[]`(한 글에 부탁한 약이 둘 이상일 때, 약마다 요청 하나), `POST /parent/ask` 응답의 `send`에 `meds[]`, 요청 상세의 `linked[]`에 `why: med`와 `title`. DB는 그대로예요. | 태웅 |
| v0.22.76 | 2027-01-01 | 현재 코드 기준으로 기본·A 전용 API 수와 목록 누락 두 경로·번호 중복을 바로잡고 event_book v9와 동네 화면 연결을 맞춰요. API 동작과 필드는 변경하지 않아요. | 태웅 |

장부에 아직 없는 새 일정도 이름 글자를 원문에서 다시 찾지 않아요. 인용이 고른 자료 조각에 있는지만 차단 조건으로 확인해요. 시작 날짜를 못 찾거나 요일이 다르거나 이름이 원문 그대로가 아니면 확인 카드의 기존 안내 칸(note)에 원문 문장을 함께 보여 주고 사람이 정해요. 날짜·요일은 공백을 지우지 않은 인용에서 일정 추출과 같은 날짜 대조 함수로 의심만 확인해요. 표의 다른 칸이나 윗줄 날짜가 인용에 없더라도 카드를 만들 수 있어요. API 응답 칸은 그대로예요.


### 올린 자료 내리기

자료 상세 `GET /documents/{document_id}`는 교직원에게 `withdraw: {allowed, events, closed_days, menu_days}`도 돌려줘요. `events`는 내리면 일부 반·공개 범위에서 사라지는 행사 수로, 같은 행사(occasion)·같은 날을 한 번만 세고 쉬는 날은 빼요. `closed_days`와 `menu_days`는 각각 사라지는 쉬는 날짜 수와 식단 날짜 수예요. 남는 사용 중 자료들의 반을 합쳐 내릴 자료의 모든 반을 덮고, 보호자용 자료라면 보호자에게도 공개된 경우에만 남는다고 세요. 원 전체 자료는 원의 모든 반을 기준으로 하며, 교직원 전용 자료도 같은 계산을 써요. 예상 수는 원 일정 잠금 없이 읽고, 보호자는 계산하지 않고 `withdraw: null`을 받아요. 내리기를 누르면 잠금 안에서 다시 계산해요.

`DELETE /documents/{document_id}`는 204예요. 원 전체 자료는 원장님, 반 자료는 그 반 담임도 내려요. 쉬는 날 일정이 걸린 자료는 원장님만 내려요. 다른 원·반의 범위 거부는 기존 404, 역할 거부는 403이에요. 이미 내렸으면 같은 권한으로 204를 돌려주고 이력은 한 번만 남겨요.

원 일정 잠금 아래 상태를 `superseded`로 바꿔 목록·검색·답변 근거·식단·달력에서 빼요. 새 판으로 바뀌어 `superseded`가 된 옛 자료는 교직원 목록에 그대로 남아요. 잘못 내렸으면 같은 파일을 다시 올려 새 자료로 받을 수 있어요. 같은 행사·날짜가 다른 active 자료에 있으면 남기고, 확인한 사람·시각을 그 자료의 확인 전 줄로 옮겨요. 기존 `checked` 이력의 `operation=document_withdrawn`에 사용자·시각과 제거 수를 남겨 새 상태·표·이력 종류는 만들지 않아요. 이미 보낸 답·알림장과 완성된 미발송 초안은 바꾸지 않아요. 작성 중인 초안은 저장 직전에 식단 장부를 다시 확인하는 기존 규칙을 따라요.

### 2027-01-01 경로 수와 실행 모드

번호의 최댓값과 경로 수는 달라요. 삭제한 번호는 재사용하지 않고, 173 중복이던 댓글 좋아요는 175로 구별했어요. 기본 계약(`contracts/openapi.yaml`)은 health 포함 **176개**, 숫자 번호 표는 기본 **175개**, A-01~03은 별도 **3개**예요(합 178개). 팀 서버(`AGENT_DESIGN=a`)는 health 포함 **179개**, QA 4개·health를 빼면 업무 174개예요. `staff_instructions.py`의 `include_in_schema`가 A에서만 세 경로를 더해요. QA 설정이 꺼진 환경은 노출 범위도 별도로 확인해요.

#### 보호자 알레르기

`PUT /api/v1/children/{child_id}/allergies`는 `items`(최대 12), `clear_all`, `base_ids`, `remove_note_ids`를 받아요. 연결된 아이 보호자가 확인·수정하며 다른 범위는 404, 목록이 바뀌면 409예요. 응답은 `ChildAllergiesResponse`이고 원문 메모 삭제는 보호자가 고른 id에만 적용해요. 근거: `routes/resources.py`, `schemas/actions.py`.

#### A 교직원 검토

`POST /api/v1/staff/instructions`는 `StaffInstruction`을 받아 `StaffReceipt.source_id`를 돌려줘요. 같은 원·반 범위와 필수 동의를 검사해요. 담임의 `GET …/preparation`은 `find=false`면 저장한 메모만, 기본은 찾기를 수행해요. `GET …/summary`는 `SummaryDraft`예요. 상담 요약은 선택 기능이 꺼지면 404이고 상담 요약 입력에도 선택 기능을 검사해요. 실제 입력·응답의 필드 상한과 오류는 `schemas/staff_instructions.py`·`routes/staff_instructions.py`를 따라요. 기본 계약 생성물은 A 경로를 포함하지 않으므로 A 서버와 개수를 직접 같다고 쓰지 않아요.
