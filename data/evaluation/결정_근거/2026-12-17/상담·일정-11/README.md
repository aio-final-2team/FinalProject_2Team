희망 표현 12개 중 규칙은 7개를 정확히 읽었고, 호출 실패·잘못된 구조값도 같은 규칙 결과로 이어졌어요. (`results.json`)

```mermaid
flowchart LR
  A[상담 희망 표현 12개] --> B[규칙과 반환 대역 비교]
  B --> C[구조값 일치 확인]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 규칙 단독 | 7개 일치 | `results.json` |
| 정답 반환 대역 | 12개 일치 · 실제 모델 결과가 아니에요 | `results.json` |
| 호출 오류 뒤 규칙 | 7개 일치 | `results.json` |
| 잘못된 구조값 뒤 규칙 | 7개 일치 | `results.json` |

근거: A `apps/api/app/modules/consultations/slots.py:63-131` · A `apps/api/app/modules/consultations/slots.py:134-167` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(가상 분포)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

12표현을 규칙 단독, 정답 구조값 대역, 시간 초과 대역, 범위 밖 요일 대역으로 읽었어요. 호출 구성 인자도 확인했어요. (`measure.py`)

정답을 반환하는 대역은 상한 대조용이에요. 실제 모델의 해석·후보 선택률·8초 경과·30초 제한과의 지연 차이는 재지 않았어요. (`measure.py` · `results.json`)

규칙이 놓친 부분은 차주의 날짜 범위, 수욜·한글 시각, 오후 네 시, 아침, 두 날짜의 끝이에요. 각각의 원문·정답·반환값은 `results.json`의 rules 사례에 있어요.

재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: 고칠 것 · 태웅이 차주·한글 시각·아침·날짜 범위의 규칙 해석을 정하고 같은 표현의 실제 모델 일치율을 따로 확인해요 (`results.json`)

</details>
