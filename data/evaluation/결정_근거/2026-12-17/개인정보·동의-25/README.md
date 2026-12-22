두 가상 원에서 계정·파일 4개씩의 공유율을 0%·50%·100%로 달리하자 예상 삭제 수와 실제 삭제 수가 3조건 모두 같았어요. 다른 원의 공유 계정과 파일은 모두 남았어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["원 삭제 미리보기"] --> B["공유 계정·파일 제외"]
  B["공유 계정·파일 제외"] --> C["삭제 적용"]
  C["삭제 적용"] --> D["다른 원과 삭제 이력 대조"]
```

| 공유율 | 예상 삭제 계정·파일 | 실제 삭제 계정·파일 | 다른 원에 남은 사용자·사진 | 삭제 이력 건수 일치 |
| --- | --- | --- | --- | --- |
| 0% | 4·4 | 4·4 | 0·0 | 일치 |
| 50% | 2·2 | 2·2 | 2·2 | 일치 |
| 100% | 0·0 | 0·0 | 4·4 | 일치 |

**근거** · 측정(실제 경로) · A `ad2958df` · A `apps/api/app/maintenance/purge_org.py:20-76` · [원본](result.json) · [입력과 집계 코드](test_p25.py) · 확인 날짜 2026-12-17예요.

원 삭제 때 공유 계정을 남기고 삭제 이력을 보존하는 선택은 병합된 변경 기록에 있어요. [원 이용 종료 처리 기록](https://github.com/aio-final-2team/FinalProject_2Team/pull/520) (2026-12-17 확인)

<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

조건마다 원 두 곳을 새로 만들고 급식 사진 파일 경로와 계정을 4개씩 지정했어요. 공유 계정 ID와 남은 파일 경로 자체도 대조했어요. 예상·실제 삭제 표별 건수와 삭제 이력이 일치했어요. 모든 파일 종류의 조합, 실행 중 다른 원이 새로 연결되는 동시성, 전체 계정 인증 기록은 범위 밖이에요. [입력과 집계 코드](test_p25.py) · [원본](result.json)

공용 시험 DB 실행기를 TESTDB_WRAPPER에 지정하고, A판의 별도 측정 폴더 최상위에서 실행해요. 실행기가 실행마다 새 시험 데이터베이스를 만들고 끝나면 지워요. 중앙 DB에서 실행하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/개인정보·동의-25"
bash "$e/run.sh" "$TESTDB_WRAPPER"
```

</details>
