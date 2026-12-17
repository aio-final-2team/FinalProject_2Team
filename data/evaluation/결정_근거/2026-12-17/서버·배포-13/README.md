기관 포함 참조 131개를 확인했고, 기관 번호 변경 15표 중 연결이 있는 14표는 거부했어요. (`results.json`)

```mermaid
flowchart LR
  A[기관을 포함한 표 참조] --> B[기관 번호 변경 후 검사]
  B --> C[거부와 의도한 예외 확인]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 전체 외래 키 | 137개 | `results.json` |
| 기관 번호를 포함한 참조 | 131개 | `results.json` |
| 시드 15표의 기관 변경 | 14표 거부 · 상담실 1표 허용 | `results.json` |
| 다른 원의 동네 공개글 참조 | 댓글·좋아요 2참조는 글 ID만 사용 · API 접근 검사 | `results.json` |

근거: A `Docs/Step2/DB_스키마_설계서.md:988-998` · A `apps/api/migrations/versions/0027_feed_engagement.py:24-40` · A `apps/api/app/modules/feed/feed.py:120-145` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(실제 경로)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

현재 판의 전체 마이그레이션을 공용 시험 DB에 적용해 외래 키 목록·기관 열을 대조했어요. id·org_id와 시드가 있는 15표의 기관 변경을 거래 안에서 적용 후 되돌렸어요. (`measure.py`)

시드가 없는 표의 모든 관계 조합이나 API 권한 전체를 시험한 결과는 아니에요. 상담실 이동 허용과 동네 글 참조는 곧바로 다른 원 자료 노출을 뜻하지 않아요. (`measure.py` · `results.json`)

동네 공개글의 좋아요·댓글은 다른 원의 보호자도 사용할 수 있도록 글 번호만 참조해요. 접근 가능 여부는 같은 지역·공개 조건 등을 확인하는 interaction_post를 먼저 거쳐요. 근거는 A `apps/api/app/modules/feed/feed.py:120-145,165-170`이에요.

재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: — (`results.json`)

</details>
