# 여러 글에 걸친 상담 인용의 원문 위치 복원

보호자가 상담 부탁, 준비물 질문, 희망 시간을 각각 보내면 상담과 질문을 함께 남겨요. 상담의 이어짐은 AI가 정한 `continues`를 따르고, 코드는 원문 위치와 인용의 유일성만 확인해요.

기준 코드는 `fd9059f0914f4bf8c0711135164d4196cbcdf77d`예요. 실제 AI는 호출하지 않았어요. `cases.json`의 합성 보호자 글 5상황과 정해 둔 분류 응답을 사용해요. 실제 아이·보호자 정보는 없어요.

| 확인 | 결과와 범위 |
| --- | --- |
| 원문 위치 복원·기존 상담 병합·분류 형식 | 작은 시험 19개 통과. 원본 출력은 `checks.txt`예요. |
| 중복·누락 인용, 한 글 안의 여러 줄 | 원래 항목과 순서를 유지하는 것을 확인했어요. |
| 첫 상담과 마지막 희망 시간 사이의 문의 | 함수 경로에서 상담 하나·문의 하나와 희망 시간 보존을 확인했어요. |
| 별도 상담 두 개 | 함수 경로에서 두 상담이 따로 남고 문의도 유지돼요. |
| 실제 DB 배정·케어 자동 분리 | 회귀 시험 파일에 세 장면을 넣었어요. 최종 시험 파일의 DB 실행은 CI에서 확인해야 해요. |
| 실제 AI 정확도 | 별도 재기 전이에요. |

회귀 파일은 `tests/integration/db/test_consultation_quote_fragments.py`예요. 시험 함수는 5개, 중복·누락 인용의 변형을 포함해 실행 단위는 7개예요. 이 중 DB가 필요한 실행은 3개예요.

다시 확인할 때는 CI의 DB 시험에서 위 파일을 실행해요. DB 없는 작은 확인은 다음처럼 실행해요.

```sh
DATA_BACKEND=mock JWT_SECRET=testtesttesttesttesttesttesttesttest PYTHONPATH=apps/api:. OPENBLAS_NUM_THREADS=1 python -m pytest tests/integration/db/test_consultation_quote_fragments.py::test_ambiguous_or_missing_line_keeps_existing_fallback tests/integration/db/test_consultation_quote_fragments.py::test_multiline_quote_within_one_message_keeps_existing_parts tests/unit/test_consult_continues.py tests/unit/test_request_supervisor_retry.py -q --tb=short -o tmp_path_retention_policy=failed -o tmp_path_retention_count=1
```

합격 조건은 다섯 장면의 기대 결과가 유지되는 것이에요. 같은 줄이 여러 번 있거나 원문에서 못 찾으면 새로 나누지 않아요. 투약·귀가·문의·민원 인용은 나누지 않아요. API 응답 모양과 AI 입력은 바꾸지 않아요.
