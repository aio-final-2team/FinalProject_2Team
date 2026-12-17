기존 실행 세 건은 각 계획을 마쳤지만, 여러 호출 한도를 적용한 누락·비용 비교는 없어 적정 상한은 정하지 못했어요. [원본 재집계](results.json)

```mermaid
flowchart LR
  A[평가 호출 계획] --> B[상한 안에서 실행]
  B --> C[문항 결과와 호출 수]
  C --> D[빠진 문항 대조]
  D --> E[비용 비교는 추가 기록]
```

| 기존 평가 | 계획 | 실제 호출 | 상한 | 문항 결과 누락 | 근거 |
| --- | ---: | ---: | ---: | ---: | --- |
| 답변 근거 검사 | 48회 | 48회 | 50회 | 0개 | `2026-11-30_evidence_types.json` · [보존 원본](provenance/data__evaluation__answer_checker__2026-11-30_evidence_types.json) |
| 고정 초안 검사 | 96회 | 96회 | 100회 | 0개 | `2026-11-30_12_checker_fixed.json` · [보존 원본](provenance/data__evaluation__daily_note__runs__2026-11-30_12_checker_fixed.json) |
| 위험 단계 평가 | 30문항 실행·호출 210회 예상 | 시작 140회·완료 136회 | 240회 | 0개 | `2026-12-01_fb028_risk_stages.json` · [보존 원본](provenance/data__evaluation__risk__2026-12-01_fb028_risk_stages.json) |

**근거** · A `ad2958df`의 저장 실행을 다시 세었어요. 호출 예산의 단위는 검사기 호출 또는 시작한 API 호출이며, 위험 평가 결과 30행은 호출 30회를 뜻하지 않아요. 고정 검사의 입력·출력 토큰은 207,528·19,499개, 위험 평가는 332,073·30,726개예요. 답변 근거 검사 원본에는 토큰 합계가 없어요. [수치](results.json) · [보존 파일 목록](source_manifest.json)

<details>
<summary>확인 범위와 한계</summary>

강도는 **측정(실제 경로)**예요. 실제 모델 실행의 보존 결과에서 해당 실행 계획과 관측 문항을 대조했고 새로운 모델 호출은 하지 않았어요. 원본 실행이 사용한 문항은 가상 입력이므로 운영 요청의 분포나 현재 모델의 정답률을 나타내지는 않아요. [원본 재집계](results.json)

현재 A `tools/eval_answer_checker_evidence.py:17,104-114`에는 별도 확인 문항이 조건당 한 번 추가되어 기본 계획이 50회예요. 저장된 48회 결과는 그 확인 문항이 없는 계획이므로 현재 계획의 두 문항 누락으로 세지 않았어요. 별도 저장된 `2026-11-30_teacher_confirmed_only.json`은 계획·실제 각 4회인 독립 실행이며 48회와 합쳐 하나의 50회 예산을 넘겼다고 해석하지 않았어요. [조건](results.json) · [확인 문항 원본](provenance/data__evaluation__answer_checker__2026-11-30_teacher_confirmed_only.json)

재현 명령은 `python3 data/evaluation/결정_근거/2026-12-17/시험·측정-26/recount.py`예요. 보존 원본의 문항·조건·반복 번호를 대조해 누락 수를 다시 출력해요. [집계 스크립트](recount.py)

못 함 · 동일 평가에 여러 상한을 적용한 실행과 호출별 청구 비용 원본을 못 찾았어요. 영민이 같은 문항의 한도별 중단 위치·실제 청구 금액을 기록해 비교해야 해요. A `tools/eval_checker_fixed.py:19,98-127` · `tools/eval_risk_stages.py:16,238-245` · [찾은 실행과 한계](results.json)

보존 원문은 `python3 inspect_sources.py`로 출처 목록의 해시와 대조해요. 이 명령은 원문의 보존 확인이고 새 효과 측정은 아니에요. [검증 스크립트](inspect_sources.py) · [출처 목록](source_manifest.json)

</details>
