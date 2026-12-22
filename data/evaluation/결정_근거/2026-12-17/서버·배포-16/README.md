설정 조합 28개에서 개발용 허용 7개·보호 조건 허용 6개·거부 15개를 확인했어요. (`results.json`)

```mermaid
flowchart LR
  A[환경과 키 28조합] --> B[서버 시작 전 설정 검사]
  B --> C[통과와 거부 대조]
```

| 확인한 항목 | 결과 | 근거 |
| --- | --- | --- |
| 개발용 mock | 7개 통과 | `results.json` |
| DB 또는 배포 조건 | 6개 통과 · 15개 거부 | `results.json` |
| 전체 | 28개 중 13개 통과 · 15개 거부 | `results.json` |

근거: A `apps/api/app/core/config.py:67-97` · `measure.py` · `results.json`이에요. 기준 판은 `ad2958df`이고 강도는 **측정(실제 경로)**예요.

<details>
<summary>조건·재현·읽을 때의 한계</summary>

설정 로더를 비운 환경 변수에서 28번 실행했어요. 미설정·기본값·예시·ASCII 31·32바이트·한글 30·33바이트를 개발·DB·배포 조합에 적용했어요. (`measure.py`)

설정 검사까지만 확인했어요. 실제 API·워커 시작과 포트·DB 연결은 재지 않았어요. 배포 mock 문자 허용은 해당 검사와 키 검사를 분리하기 위해 켰어요. (`measure.py` · `results.json`)



재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 외부 모델 호출은 0회예요. (`measure.py`)

```bash
bash "$EVIDENCE_DIR/run.sh"
```

다음 확인: — (`results.json`)

</details>
