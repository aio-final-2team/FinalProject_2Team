반환한 사진의 제목·활동 글·출처는 일치했고, 자동 태그와 확인할 수 없는 사진은 모두 교사 확인으로 남았어요. [원본](results.json)

```mermaid
flowchart LR
  A[같은 업무 조건] --> B[저장 또는 진행 처리]
  B --> C[상태와 출처 대조]
  C --> D[확인한 결과와 남은 범위]
```

| 확인한 항목 | 결과 |
| --- | --- |
| 상한 5장 · 활동 20건 | 반환 100장 · 필요 사진 포함 10건 · 출처 연결 불일치 0건 · 자동 태그 확인 60개 · 확인 불가 20개 |
| 상한 10장 · 활동 20건 | 반환 200장 · 필요 사진 포함 20건 · 출처 연결 불일치 0건 · 자동 태그 확인 100개 · 확인 불가 20개 |

**근거** · A `apps/api/app/modules/daily_notes/note_toolbox.py:35-57` · A `apps/api/app/modules/photos/ports.py:191-196` · A `agents/graphs/daily_note.py:376-391` · [측정 스크립트](measure.py) · [원본](results.json)이에요. 기준 판은 `ad2958df`, 강도는 **측정(가상 분포)**예요.

<details>
<summary>조건·재현·한계</summary>

동일 원·반·아이·날짜의 사진 메타데이터를 가상 활동 20건에 10장씩 만들었어요. 자동 태그와 교사 확인 태그를 번갈아 놓고 실제 아이별 사진 도구를 5·10장 상한으로 조회했어요. 반환 사진을 인용한 문장과 확인 불가 사진 한 문장을 코드 검사에 넣었어요. [조건](measure.py)

사진 파일·얼굴 판정·자료 선택 모델·작성 모델은 실행하지 않았어요. 제목·글·사진 번호의 연결 정확도와 고정 검사 표시만 확인했어요. 필요 사진의 순위를 직접 정했으므로 수량별 누락은 가상 분포이고 운영의 적정 상한을 정하지 못해요. [원본](results.json)

재현할 때 `MEASURE_WT`는 기준 판의 측정 작업 트리, `EVIDENCE_DIR`는 이 폴더, `SHARED_TESTDB`는 공용 시험 DB 래퍼, `TEST_PRIORITY_FILE`은 시험 우선순위 파일 경로로 정해요. 모델 호출은 0회예요. [스크립트](measure.py)

```bash
while [ -f "$TEST_PRIORITY_FILE" ]; do sleep 5; done
P1N4_OUT="$EVIDENCE_DIR" bash "$SHARED_TESTDB" "$MEASURE_WT" "$EVIDENCE_DIR/measure.py::test_photo_sources" -q -s
```

다음 확인: 못 함 · 실제 작성 문장과 교사 판단의 근거 정확도 원본이 없어요 · 태웅이 같은 활동 20건의 사진 5·10장 조건에서 작성 문장·필요 사진 누락과 확인 표시를 대조해요 [측정 범위](results.json)

</details>
