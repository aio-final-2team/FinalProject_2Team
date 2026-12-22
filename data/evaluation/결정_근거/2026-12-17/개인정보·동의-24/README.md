단독·단체·재지정·알림장 참조·옛 이력 사진 각 5개에서 364일에는 모두 남고, 365일에는 단독 사진 5개의 행과 파일만 지워졌어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["퇴소 당시 사진 번호"] --> B["365일 경계"]
  B["365일 경계"] --> C["다른 아이·알림장 참조 확인"]
  C["다른 아이·알림장 참조 확인"] --> D["조건이 맞는 사진만 삭제"]
```

| 종류 | 364일 행·파일 | 365일 행·파일 |
| --- | --- | --- |
| 단독 | 5·5 | 0·0 |
| 단체 | 5·5 | 5·5 |
| 다른 아이 재지정 | 5·5 | 5·5 |
| 알림장 참조 | 5·5 | 5·5 |
| 번호 없는 옛 이력 | 5·5 | 5·5 |

**근거** · 측정(실제 경로) · A `ad2958df` · A `apps/api/app/maintenance/purge_withdrawn.py:34-61,87-92` · [원본](result.json) · [입력과 집계 코드](test_p24.py) · 확인 날짜 2026-12-17예요.

보관 기간과 다른 아이·알림장·옛 이력 사진의 처리 선택은 병합된 변경 기록에서 확인해요. 365일은 제품 상수의 동작을 확인한 값이에요. [퇴소 자료 정리 변경 기록](https://github.com/aio-final-2team/FinalProject_2Team/pull/520) (2026-12-17 확인)

<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

가상 아이 두 명과 사진 25개를 만들었어요. 옛 이력 조건은 퇴소 이력의 단독 사진 번호 5개를 빼서 재현했어요. 퇴소 시각은 각 실행 직전 364일·365일 전으로 지정했어요. 실제 과거 이력의 잔존량·법적 보관 기간의 적절성·새 얼굴 모음 참조 조건을 모두 조사한 결과는 아니에요. [입력과 집계 코드](test_p24.py) · [원본](result.json)

공용 시험 DB 실행기를 TESTDB_WRAPPER에 지정하고, A판의 별도 측정 폴더 최상위에서 실행해요. 실행기가 실행마다 새 시험 데이터베이스를 만들고 끝나면 지워요. 중앙 DB에서 실행하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/개인정보·동의-24"
bash "$e/run.sh" "$TESTDB_WRAPPER"
```

</details>
