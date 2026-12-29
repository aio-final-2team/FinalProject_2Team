# 정정 글이 막힌 까닭에 맞는 안내

다른 아이 이름인지 물은 답이 모름이면 말을 바꿔 적도록 안내해요. 부름 자체가 실패하면 잠시 뒤 다시 누르도록 안내해요. 두 경우 모두 `422 VALIDATION_FAILED`이며 정정안을 저장하지 않아요. 다른 아이 이야기라는 답과 통과하는 답의 동작은 유지해요.

기준 판은 develop `28463d0a2`예요. 실제 모델을 부르지 않고 같은 이름 재확인 입구에 `[TEST]` 가짜 모델을 넣었어요. 실제 아이·보호자 자료는 없어요. `cases.json`에 정확한 문구와 기대를 남겼어요.

| 확인 | 문항 × 판 × 횟수 | 결과 |
| --- | --- | --- |
| 모름·다른 아이·차단 우선순위·통과·통신 실패·형식 실패 | 6 × 변경 판 × 1 | 6개 통과 |
| DB 정정 저장 경로에서 다른 아이·모름·부름 실패 | 3 × 변경 판 × 1 | 3개 통과, 모두 정정 저장 없음 |

`unit.txt`는 화면 여덟 개와 단위 여섯 개를 함께 실행한 14개 통과 원본이에요. `db.txt`는 지정한 DB 시험의 3개 통과 원본이에요. 실제 AI 정확도나 운영 성공률은 평가하지 않았어요.

다시 확인하려면 맥의 기존 테스트 환경에서 저장소 루트 기준 `python -m pytest tests/unit/test_revision_name_messages.py -q -o tmp_path_retention_policy=failed -o tmp_path_retention_count=1`를 실행해요. DB 시험은 전용 시험 DB를 설정한 뒤 `python -m pytest tests/integration/db/test_fx_m6w7_close.py -k revision_with_another_child_or_no_answer_saves_nothing -q -o tmp_path_retention_policy=failed -o tmp_path_retention_count=1`를 실행해요. 중앙 업무 DB에서는 시험하지 않아요.

저장한 실행 출력은 줄끝 공백만 제거했어요. 시험 결과와 문구는 그대로예요.
