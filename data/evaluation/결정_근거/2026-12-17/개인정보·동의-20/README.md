단독·단체 피드 사진 각 1개와 기억 1개를 넣자 퇴소와 복원 재적용 뒤 단독 사진 행·보호자 연결·기억 본문이 0건이었어요. 복원 파일 1개는 별도 고아 파일 정리 후보로 남았어요. [조건별 원본](result.json)

```mermaid
flowchart LR
  A["가상 아이와 단독·단체 사진"] --> B["퇴소 처리"]
  B["퇴소 처리"] --> C["이전 상태 복원과 삭제 재적용"]
  C["이전 상태 복원과 삭제 재적용"] --> D["고아 파일 후보 확인"]
```

| 시점 | 단독 사진 행 | 단체 사진 행 | 보호자 연결 | 기억 본문 | 단독 파일 | 단체 파일 |
| --- | --- | --- | --- | --- | --- | --- |
| 퇴소 전 | 1 | 1 | 1 | 1 | 1 | 1 |
| 퇴소 직후 | 0 | 1 | 0 | 0 | 0 | 1 |
| 복원 재적용 뒤 | 0 | 1 | 0 | 0 | 1 | 1 |

**근거** · 측정(실제 경로) · A `ad2958df` · A `apps/api/app/maintenance/withdraw_child.py:44-53,62-89,111-135` · A `apps/api/app/maintenance/after_restore.py:1-5,99-104` · [원본](result.json) · [입력과 집계 코드](test_p20.py) · 확인 날짜 2026-12-17예요.

복원 재적용은 파일을 지우지 않으며 뒤에 고아 파일 정리를 실행하도록 정해져 있어요. 남은 파일 후보 1개는 이 절차와 같아요. A `apps/api/app/maintenance/after_restore.py:1-5` · [원본](result.json)

<details>
<summary>조건·한계·재현 방법을 확인해요</summary>

중첩 트랜잭션을 되돌려 DB의 이전 상태를 만들고 지워졌던 가상 파일을 다시 쓴 뒤 복원 재적용을 실행했어요. 실제 덤프·복구 시험은 아니에요. 기억 행 자체는 1개 남고 본문만 비었어요. 이 표본의 단체 사진 수동 이름표는 1개 남았어요. 얼굴 자료·영상·프로필의 잔여 수와 고아 파일의 실제 삭제는 이번 집계에 포함하지 않았어요. [입력과 집계 코드](test_p20.py) · [원본](result.json)

공용 시험 DB 실행기를 TESTDB_WRAPPER에 지정하고, A판의 별도 측정 폴더 최상위에서 실행해요. 실행기가 실행마다 새 시험 데이터베이스를 만들고 끝나면 지워요. 중앙 DB에서 실행하지 않아요. [실행 조건](verification.json)

```bash
set -eo pipefail
export PYTHONPATH=.:apps/api LANGSMITH_TRACING=false PYTHONDONTWRITEBYTECODE=1
unset OPENAI_API_KEY EMBEDDING_MODEL LLM_MODEL_SUPERVISOR
e="data/evaluation/결정_근거/2026-12-17/개인정보·동의-20"
bash "$e/run.sh" "$TESTDB_WRAPPER"
```

</details>
