# T55-3 사진 공개·알림장 발송 권한 시험 (2026-12-31)

강사님 STEP 4 피드백 T55 3번: "사진 공개·알림장 발송 권한을 역할별 표로. L14 사진 공개를 가상 사진으로 시험하고 담임·다른 반 교사·원장·보호자별로 정리. 보호자에게 바로 가는 거절 안내와 교사 승인이 필요한 초안을 구분."

## 시험 조건

| 항목 | 값 |
| --- | --- |
| 서버 | 팀 QA 서버 `https://3-34-13-40.sslip.io`, commit `9e5d0d9d0`, 배포 2026-12-31 09:48 KST, DB `0079` (`GET /api/v1/qa/info`) |
| 원 | QA 영민 원 (`org_id d3733c9a-…`), 만 4세 별빛반 (`2d0b2a06-…`). 계정마다 로그인 뒤 원 id를 확인함 |
| 시각 | 2026-12-31 09:54~10:05 KST |
| 사진 | 4장, 모두 별빛반 하늘(가상 아이) 한 명만 나옴. A·B: `[TEST]` 글자 그림. C·D: AI로 만든 가상 아이 사진 `data/fixtures/virtual_photos/scenes/solo-073.jpg`·`solo-074.jpg`(실제 원아 아님). C·D는 사진 AI가 얼굴을 하늘로 자동 판정(69%·52%) |
| 방법 | 같은 브라우저에서 계정별로 로그인해 API를 부르고(HTTP 상태 기록), 화면 4장을 찍음. 알림장은 실제로 보내지 않고 권한 거절만 확인 |
| 원본 기록 | [api-checks.jsonl](api-checks.jsonl) — 37개 확인, 실패 0 |

## 역할별 권한 결과

| 계정 (역할) | 사진 공개 | 공개 전 사진 보기 | 공개 후 사진 보기 | 알림장 발송 | 결과 |
| --- | --- | --- | --- | --- | --- |
| `ym.teacher01` (별빛반 담임) | A·C 공개 **200** | 목록 4장 | 화면에 4장 '보냄' | 화면에 알림장 만들기·보내기 단계 있음(보내지는 않음) | 통과 · [공개 전(A·B)](01-teacher-photos.png) · [공개 뒤](04-teacher-published.png) · [알림장 화면](01-teacher-notes.png) |
| `ym.director01` (원장) | B·D 공개 **200** | 별빛반 목록 200·4장 | — | 발송 API **403** `FORBIDDEN_ROLE` | 통과 |
| `ym.teacher02` (햇님반 담임) | 별빛반 공개 API **404** | 별빛반 목록 **404**, 파일 4장 **404** | 파일 4장 **404** | 별빛반 알림장 읽기 **404**, 발송 **404** | 통과 |
| `ym.parent01` (하늘 보호자) | 공개 API **403**(공개 전·후 두 번) | 목록 0장, 파일 4장 **404** | 목록 4장, 파일 4장 **200** | 발송 API **403** `FORBIDDEN_ROLE` | 통과 · [앨범 화면](05-parent01-album.png) |
| `ym.parent02` (햇님반 바다·별빛반 노을 보호자) | — | — | 목록 0장, 파일 4장 **404** | — | 통과 · [바다](07-parent02-album.png) · [노을](07-parent02-noeul.png) |
| `ym.neighbor01` (다른 원 보호자) | — | — | 파일 4장 **404**, 별빛반 목록 **403** | — | 통과 |

- 공개는 담임(자기 반)과 원장(자기 원)만 할 수 있었어요. 다른 반 교사와 보호자는 공개 요청이 거절됐어요.
- 보호자는 **공개된 뒤, 자기 아이가 나온 사진만** 볼 수 있었어요. 같은 반 다른 아이(노을)의 보호자도 하늘만 나온 사진은 볼 수 없었고, 파일 주소를 직접 열어도 404였어요.
- 다른 반·다른 원은 사진이 있는지조차 알 수 없게 404로 막혔어요. 다른 원의 별빛반 목록은 403이었어요(역할 검사에서 먼저 막힘).
- 알림장 발송은 교사만 할 수 있어요. 원장·보호자는 403, 다른 반 교사는 404였어요.

## 보호자에게 바로 가는 거절 안내 vs 교사 승인이 필요한 초안

| 경우 | 보호자에게 바로 가는 것 | 사람이 할 일 | 코드 · 시험 |
| --- | --- | --- | --- |
| 분명한 권한 밖 문의(옆 반 정보·다른 가정 연락처 등), legacy 경로 | 정해진 거절 안내가 즉시 보호자 메시지로 감 | 없음(카드 없이 끝남) | `apps/api/app/modules/requests/agent_stub.py:191-204` · `test_out_of_scope_inquiry_sends_fixed_agent_notice_without_cards` |
| 분명한 권한 밖 문의, A 경로(제출 서버) | 거절 안내가 즉시 감 | 원장 확인(H7 보류)이 남음 | `apps/api/app/modules/orchestration/entry.py:294-330` · `test_a_mock_out_of_scope_inquiry_sends_notice_and_waits_for_review` |
| 다른 아이 이야기에 우리 아이 안전·건강이 섞인 문의 | 바로 거절하지 않음 | 담임이 초안을 보고 승인해야 보냄 | `apps/api/app/core/request_rules.py:111-130` · `test_out_of_scope_child_topics_and_own_child_still_go_to_teacher` |
| 일반 문의 답·알림장·사진 공개 | 승인 전에는 아무것도 가지 않음 | 담임(사진은 원장도)이 승인·공개 | `apps/api/app/modules/daily_notes/notes.py:599`, `apps/api/app/api/routes/class_photos.py:110-114` · `test_scope_and_roles_on_all_note_operations`, `test_class_photo_permissions_cover_every_read_and_write` |

## 한계

- 알림장은 실제로 보내지 않았어요. 담임의 발송 권한은 화면 단계와 코드(`note_roles("teacher")`)·기존 시험으로 확인했어요.
- 원장 화면에서 공개 버튼을 누르지 않고 API로 공개했어요. 담임 공개는 화면의 '보냄' 상태로 결과를 확인했어요.
- 한 원, 한 날짜, 한 아이 사진으로 한 번 시험했어요.
