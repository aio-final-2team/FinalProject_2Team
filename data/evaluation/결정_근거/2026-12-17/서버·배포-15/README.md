실제 문서의 1024차원 벡터 원본을 찾지 못해 색인 정답률과 시간은 아직 말할 수 없어요. (`results.json`)

```mermaid
flowchart LR
  A[평가와 시드 JSON 99개] --> B[1024차원 배열값 확인]
  B --> C[실제 문서 검색 측정 보류]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 검사한 JSON 파일 | 99개 · 해석 오류 0개 | `results.json` |
| 1024차원 숫자 배열 | 확인한 파일 안에서 0개 | `results.json` |
| 실제 문서 검색 일치율과 시간 | 못 잼 · 실제 문서 벡터 원본 없음 | `results.json` |

근거: A `Docs/Step2/DB_스키마_설계서.md:946-951,1153-1169` · A `db/seeds/README.md:35-41` · A `apps/api/migrations/sql/0001_initial.sql:197-207,474-492` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **판단만**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

평가·시드 폴더 JSON 99개의 모든 배열값과 설계서의 과거 실험 설명, 시드 임베딩 생성 경로를 확인했어요. 공식 설명 확인 날짜는 2026-12-17이에요. (`measure.py`)

이 검색 범위 밖의 파일·실행 중 서비스 DB·외부 벡터 저장소의 부재까지 확인한 결과는 아니에요. 새 임베딩 생성·실제 모델 호출은 하지 않았어요. (`measure.py` · `results.json`)

공식 자료는 [pgvector의 HNSW 설명](https://github.com/pgvector/pgvector#hnsw)과 [필터 설명](https://github.com/pgvector/pgvector#filtering)이에요(2026-12-17 확인). 정확 검색과 근사 색인을 구분하고 검색 후보 기본값 40을 설명해요. 근사 색인 뒤의 필터가 반환 수를 줄일 수 있어요. 이 설명으로 실제 문서의 상위 5건 일치율을 정할 수는 없어요. 요약 원본은 `official.json`이에요.

재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
EVIDENCE_OUT="$EVIDENCE_DIR" python3 "$EVIDENCE_DIR/measure.py"
```

다음 확인: 못 함 · 실제 문서 벡터 원본과 정확 검색 대조 결과를 못 찾았어요 · 태웅이 같은 문서·반 범위의 실제 1024차원 벡터로 상위 5건 일치율·시간을 확인해요 (`results.json`)

</details>
