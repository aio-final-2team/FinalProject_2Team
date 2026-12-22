고정된 가상 요청 50·101·501건에서 마지막 페이지의 상담도 빠짐없이 모았고, 501건은 뒤의 다섯 쪽을 동시에 요청했어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["첫 100건을 읽어요"]
  N0 --> N1["나머지 쪽을 함께 읽어요"]
  N1 --> N2["상담만 골라 보여 줘요"]
```

| 가상 요청 | API 요청 수 | 최대 동시 요청 | 상담 수 | 누락 | 대역 함수 완료(ms) |
| --- | --- | --- | --- | --- | --- |
| 50 | 1 | 1 | 8 | 0 | 5.84 |
| 101 | 2 | 1 | 16 | 0 | 14.054 |
| 501 | 6 | 5 | 73 | 0 | 17.033 |

**근거**  A `apps/web/src/features/parent/ParentFeaturePages.tsx:31-42,99-101`의 함수를 그대로 읽어 호출했어요. API는 한 쪽마다 5ms 기다리는 대역이에요. [쪽별 요청과 결과](results.json) · [측정 코드](measure.cjs)

<details>
<summary>조건과 해석 범위</summary>

A의 `Docs`·`data/evaluation` 문서와 CSV에서 관련 기록을 찾았어요. [검색 범위와 일치 문장](search.json)

매 일곱 번째와 마지막 요청을 상담으로 정했어요. 첫 쪽 이후의 목록은 조회 중 바뀌지 않아요. 각 조건은 한 번이며 표의 시간은 이 대역 함수를 끝낸 시간이에요. 실제 서버 통신·목록 갱신 중의 정합성·화면 그리기 시간은 재지 않았어요. 성주가 실제 계정과 서버에서 표시 완료 시간을 확인해요. [분포와 한계](results.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. 웹 `package.json`과 같은 TypeScript 5.8.3을 준비하고 저장소 최상위에서 `EVIDENCE_OUT`을 산출물 상위 폴더로 지정해 [측정 코드](measure.cjs)를 Node.js로 실행해요. 부품 전체를 렌더링하지 않고 해당 조회 함수와 상담 필터식만 불러와요. [제품식 추출](measure.cjs)

웹 패키지의 의존성이 설치된 환경에서 실행해요. [실행 코드](measure.cjs)

```bash
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 \
  TYPESCRIPT_MODULE="$PWD/apps/web/node_modules/typescript" \
  node data/evaluation/결정_근거/2026-12-17/화면-12/measure.cjs
```

</details>
