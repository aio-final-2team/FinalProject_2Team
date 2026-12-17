삭제 추출 시작 시각과 같은 행과 그보다 오래 걸린 삭제는 빠져요. 가상 복원 10건씩에서 여유 0·10·20분별 삭제 누락은 8·5·2건이고 두 번째 적용으로 바뀐 행은 없었어요. [원본 결과](results.json)

```mermaid
flowchart LR
  N0["백업 시각에서 여유만큼 앞당김"] --> N1["삭제 이력 추출"]
  N1["삭제 이력 추출"] --> N2["관찰 기록 복원"]
  N2["관찰 기록 복원"] --> N3["두 번 적용해 잔여 행 대조"]
```

| 여유 | 누락 | 이미 반영된 행 재추출 | 첫 적용 변경 | 두 번째 적용 변경 |
| --- | ---: | ---: | ---: | ---: |
| 0분 | 8 | 0 | 2 | 0 |
| 10분 | 5 | 10 | 5 | 0 |
| 20분 | 2 | 10 | 8 | 0 |

**근거**  A `ad2958df` · A `Docs/Step5/개인정보처리방침_초안.md:73`, `apps/api/app/maintenance/after_restore.py:1-4,18-51` · #516·12/17 병합한 [#520](https://github.com/aio-final-2team/FinalProject_2Team/pull/520), A `apps/api/app/modules/feed/feed.py:417-434`·`apps/api/app/maintenance/after_restore.py:68-119` · [원본 결과](results.json)

2026-12-17 대조한 30개 행은 실행 시간을 제외한 반환·저장 결과가 원본과 같아요. [대조 기록](verification.json) · [대조 원본](verification-results.json) · [대조 코드](test_measure.py)

<details>
<summary>대조 조건과 한계</summary>

[시험 코드](measure.py)에서 백업 뒤 확정된 관찰 기록 삭제의 시각을 백업 기준 −21·−20·−19·−11·−10·−9·−1·0·1·5분으로 놓았어요. 매번 백업에 이미 반영된 −2분 행도 넣고 공용 PostgreSQL 16의 실행별 시험 DB에서 추출한 뒤 대상 한 행만 삭제 전으로 복원해 두 번 적용했어요. 실제 덤프나 장기 트랜잭션을 실행하지 않았고 파일과 다른 표의 변경은 제외했어요. [결과](results.json)

[발견] 추출 조건이 시작 시각보다 큰 값이라 정확히 10분 앞선 삭제도 빠져요. 이미 지운 행은 다시 뽑아도 갱신하지 않아요. A `apps/api/app/maintenance/after_restore.py:18–28,43–44,89–95` · [결과](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df` 저장소 최상위에서 API 시험용 Python 환경으로 실행해요. 공용 시험 DB 래퍼가 실행별 DB를 만들고 종료 때 지워요. 운영 환경이 제공하는 `YUCHION_TESTDB_WRAPPER`와 `YUCHION_TEST_PRIORITY_FILE` 경로를 사용해요. 우선 시험 표가 있으면 없어질 때까지 기다려요. [실행 파일](run.sh) [시험 코드](measure.py)

```bash
set -o pipefail
export PYTHONPATH=.:apps/api DATA_BACKEND=mock OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
bash data/evaluation/결정_근거/2026-12-17/개인정보·동의-16/run.sh 2>&1 | sed 's/^/[TEST] /'
```

</details>
