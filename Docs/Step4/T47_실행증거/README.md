# T47 실행 증거

- 실행 날짜: 2026-12-14
- 코드 관문 기준 커밋: `06f867e9` (`youngmin-t47-deck`); MA-06 평가 코드는 `49d2fd8e` + 기존 시간 기록 변경
- LLM: `gpt-6-luna` (DOCUMENT/CHECKER/GATHER/SUPERVISOR)
- 이번 후속 실제 OpenAI 호출: **8회 / 후속 상한 11회** (MA-05 4회, MA-06 4회); 앞선 12회와 합계 20회로 전체 25회 이하
- 이번 후속 토큰: 입력 7,601 · 출력 1,048 · 합계 **8,649**; 이전 실행 포함 누적 41,656토큰
- 데이터: **가상 데이터만 사용** (`ND-10`, `DC-01`–`DC-05`)
- LangSmith: 로컬 키 없음 → 실행 로그·결과 JSON의 단계 기록(trace)으로 대신함. 팀 서버 실행분은 #500으로 영민 LangSmith 계정에 쌓임(화면 캡처는 영민이 추가).

| MA | 시나리오 | 증거 파일 | LangSmith run ID | 결과(기대와 같음/다름) | 비고 |
| --- | --- | --- | --- | --- | --- |
| MA-01 | 문의 검색·기억 병렬 후 작성·검사·승인 대기 | `MA-01_pytest.log` | 없음 (pytest 로그) | 시험 기대와 같음 | `test_send_merges_search_and_memory_before_writing` 포함 `tests/unit/test_request_collaboration.py` 33/33 통과. 지시대로 실제 모델 미호출; MA-07 라우팅·인계도 함께 검증. |
| MA-02 | ND-10 검사 후 재작성 또는 교사 이관 | `MA-02_run.json`, `MA-02_run.log` | 없음 (로컬 trace) | **같음 (교사 이관 경로)** | 6회, 16,636토큰. 빈 작성 결과와 `memo_left_out` 확인이 반복되어 2회 재작성 뒤 교사 확인 경로인 `handoff`로 넘김. |
| MA-03 | 투약 확인 코드 관문 | `MA-03_pytest.log` | 없음 | 시험 기대와 같음 | `test_medication_request_line_always_gets_teacher_check` 1/1 통과. 실제 모델 trace 없음. |
| MA-04 | 답변 승인 후 발송 | `MA-04_pytest.log` | 없음 | 부분 확인 | PostgreSQL 경로 통과, mock 경로는 로컬 환경 설정 문제로 미확인. |
| MA-05 | 진행 AI 도구 선택 후 확인 지점 정지 | `MA-05_run.json`, `MA-05_run.log` | 없음 (로컬 trace) | **기대와 같음** | 5/5 장면 통과, 4회·1,576토큰. DC-04는 `regenerate_drafts` 뒤 `finish`로 종료; 전체 상세 선택과 단계는 JSON 참조. |
| MA-06 | 자료 찾기 도구 선택·호출·종료 | `MA-06_run.json`, `MA-06_run.log` | 없음 (로컬 trace) | **기대와 같음** | 평가 브랜치 코드(49d2fd8e + 시간 기록 변경) 실행. ND-10 통과; 4회·7,073토큰, 자료 찾기 2라운드, `child_photos` 1회, fallback·교차 아이 참조 0건, 10.0초. |
| MA-07 | 병렬 검색·기억 합류 | `MA-01_pytest.log` | 없음 (pytest 로그) | 시험 기대와 같음 | `test_send_merges_search_and_memory_before_writing` 및 라우팅·인계 시험 포함 33/33 통과. 실제 모델 호출은 하지 않음. |
| MA-08 | 실패 시 폴백·사람 이관 | `MA-08_pytest.log` | 없음 | 시험 기대와 같음 | `test_gather_failure_uses_legacy_fixed_input`, `test_checker_fails_twice_gives_check_failed_and_keeps_draft` 2/2 통과. 실제 모델 trace 없음. |
| MA-09 | 정상 요청의 잘못된 범위 거절 방지 | `MA-09_pytest.log` | 없음 | 시험 기대와 같음 | `test_normal_or_safety_questions_are_not_scope_rejections` 5/5 통과. 실제 모델 trace 없음. |

## 호출 상한 및 미실행 항목

이번 후속 호출은 MA-05 4회 + MA-06 4회 = **8회**, 11회 제한 이내입니다. MA-05 상한 5회, MA-06 상한 6회를 각각 설정했으며 실제 사용은 8회였습니다. 이전 실행 12회를 더해 누적 20회입니다.

MA-02는 결과를 다시 해석했습니다. 기대는 메모 밖 내용 재작성 또는 교사 확인이며, ND-10은 재작성 2회 뒤 `handoff`로 교사 확인에 이관됐으므로 기대와 같은 결과입니다.

MA-05 전체 5장면은 모두 통과했습니다. 4장면에서 진행 모델을 호출했고, 한 장면은 코드가 직접 `finish`를 골라 4회 합계였습니다. MA-06은 지정한 평가 브랜치 코드로 실행해 자료 찾기 노드가 실제 호출된 것을 JSON trace로 확인했습니다.

코드 관문: MA-01/07 33/33, MA-03 1/1, MA-08 2/2, MA-09 5/5 통과. MA-04 PostgreSQL 경로 통과, mock 경로는 로컬 환경 설정 문제로 미확인입니다.

MA-05 실행 로그에는 LangSmith 수집 요청이 인증 401로 거절된 경고가 있습니다(로컬 키 없음, 원격 run 없음). 이후 MA-06에서는 LangSmith 추적을 비활성화했습니다. run ID나 공유 링크는 만들지 않았습니다.
