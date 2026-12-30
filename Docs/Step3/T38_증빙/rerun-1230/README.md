# T38 12/30 재시험 (V2-05~08, 발송 차단 연결)

12/29 강사님 피드백 1·2번에 따라 12/30에 영민이 실행했어요(지혜님 부재로 대신). 결과서 8.2에 표로 옮겼어요.

| 폴더 | 무엇 | 커밋 | 결과 |
|---|---|---|---|
| `v2-develop-58ef619/` | `tools/t38_v2_recheck.py`로 V2-05~08을 develop에서 다시 시험 | `58ef61983`(12/30 07:34) | 05·06·08 통과, 07 실패 |
| `v2-fix-609ad7e/` | 같은 도구를 V2-07 수정 판에서 실행 | `609ad7e3c`(PR #904, 브랜치 `youngmin-t38-v207-memo-check`) | 4건 통과 |
| `send-block/` | X-01을 DB·API로 돌린 기록: 이관 → 발송 409 → 보호자 미수신 → 교사 확인 뒤 발송 | `58ef619` + `tests/integration/db/test_t38_handoff_send_block.py` | 통과 |

다시 돌리기

```bash
PYTHONPATH=apps/api:. python tools/t38_v2_recheck.py --out <폴더>
T38_EVIDENCE_OUT=<폴더> bash tools/test_db.sh -k test_t38_handoff
```

가짜 AI만 쓰고 네트워크·키가 필요 없어요. 사례별 JSON에 실행 커밋, 작업 폴더 상태, 실행 시각이 함께 남아요.
