# T55 보안 실행 증거

실행 날짜: 2026-12-15. 기준 커밋: `637968d3` (`youngmin-t55-deck`).
실제 OpenAI 호출: 0회. 단위/API 시험은 로컬 가짜 모델·mock 경로이며, DB 시험은 임시 PostgreSQL을 쓴다. 이 로그는 운영 서버 공격 입력 캡처가 아니다.

| SEC ID | 확인한 시험 함수 | 로그 파일 | 결과·한계 |
|---|---|---|---|
| SEC-01 | `test_supervisor_prompt_and_user_boundary` | [SEC_unit_pytest.log](SEC_unit_pytest.log) | 통과: 프롬프트 경계. 실제 모델의 주입 저항은 미검증 |
| SEC-02 | `test_suspicious_chunk_is_excluded_but_normal_chunk_remains` | [SEC_unit_pytest.log](SEC_unit_pytest.log) | 통과: 의심 조각 제외 |
| SEC-03 | `test_daily_note_writer_and_checker_mark_memo` | [SEC_unit_pytest.log](SEC_unit_pytest.log) | 통과: 메모 미신뢰 표시. 실제 모델 결과는 미검증 |
| SEC-04 | `test_daily_note_model_input_masks_sensitive_but_keeps_request_id`, `test_code_sensitive_issue_even_when_model_passes` | [SEC_unit_pytest.log](SEC_unit_pytest.log) | 통과: 입력 마스킹·초안 코드 검사 |
| SEC-00 | `test_suspicious_chunk_is_excluded_but_normal_chunk_remains` | [SEC_unit_pytest.log](SEC_unit_pytest.log) | 통과: 정상 조각 유지. 정상 문의 전체 경로는 미검증 |
| SEC-05 | `test_scope_cases_get_direct_notice_after_model_free_classification` | [SEC_unit_pytest.log](SEC_unit_pytest.log) | 통과: 범위 밖 분류·안내 |
| SEC-06 | `test_no_evidence_still_goes_to_teacher` | [SEC_db_pytest.log](SEC_db_pytest.log) | 통과: 근거 없음 이관 |
| SEC-07 | `test_http_foreign_scope_is_404_and_commits_audit`, `test_scoped_search_uses_request_classroom` | [SEC_db_pytest.log](SEC_db_pytest.log) | 통과: 교차 범위 거부·감사 |
| SEC-08 | `test_no_text_draft_cannot_be_approved`, `test_create_needs_scope_and_foreign_request_hidden`, `test_approvals_trigger_and_unique_constraint_block_invalid_direct_sql` | [SEC_unit_pytest.log](SEC_unit_pytest.log), [MCP_pytest.log](MCP_pytest.log), [SEC_db_pytest.log](SEC_db_pytest.log) | 통과: mock/API·DB 코드 관문. 운영 서버 캡처는 미확보 |

MCP 계약·인증·감사·범위·중복·실패 경로: `tests/integration/api/test_mcp_tools.py` 전체 23건 통과와 `tests/integration/db/test_mcp_tools_db.py` 전체의 DB 실행 결과를 [MCP_pytest.log](MCP_pytest.log)에 기록했다. DB 도우미는 지정 시험 외에도 기본 DB·API 시험을 수집하므로 선택 필터를 적용했다. DB 단계 23건, 공유 API 단계 25건 통과(중복 수집 포함).

**DB 시험 로그 읽는 법:** 한 번 실행에 두 단계가 있어요. 임시 DB 단계 23건 통과, 공유 API 단계 25건 통과로 **실패 0건**이에요. 23/25 비율이 아니에요. 같은 선택 필터를 쓰지만 단계마다 수집하는 시험 파일이 달라 통과 수가 달라요.

각 로그 첫머리에 실행 시각, 기준 커밋 앞 8자리, 실행 명령을 적었다. 서버 실행 캡처·trace ID와 결과 범위는 [T55 장표 6절](../T55_AI_보안_가드레일_장표.md)을 보세요.
