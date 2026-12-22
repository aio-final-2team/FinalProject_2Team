성주가 알림장 질문의 원문 날짜를 함께 표시하고 과거 원문도 열도록 정했으며, 변경안은 열려 있어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["질문이 달린 날짜를 확인해요"]
  N0 --> N1["날짜·알림장 번호로 열어요"]
  N1 --> N2["보호자도 같은 날짜를 봐요"]
```

| 대상 | A 고정 판 | 성주의 변경안 |
| --- | --- | --- |
| 교사 상세 | 당일 원문만 연결 | 과거 날짜도 날짜·번호로 연결 |
| 보호자 상세·대화 주소 | 변경안과 별도 | 공통 부품으로 원문 날짜 표시 |
| 실계정 전달 | 확인 자료 없음 | PR에도 실행하지 않았다고 명시 |

**근거**  A `apps/web/src/features/inbox/CardDetail.tsx:194-199`와 성주가 2026년 12월 11일 작성한 `5a8b6020`을 대조했어요. [#513](https://github.com/aio-final-2team/FinalProject_2Team/pull/513)은 2026년 12월 17일 확인 때 열려 있어요. 해당 커밋 `Docs/Feedback/sungju/FB-033-3.md:2,5-7`에 범위와 한계가 있어요. [PR·작성자·코드 원문](sources.json)

<details>
<summary>조건과 해석 범위</summary>

A의 `Docs`·`data/evaluation` 문서와 CSV에서 관련 기록을 찾았어요. [검색 범위와 일치 문장](search.json)

성주의 변경안은 원문 화면도 `date`로 지정한 날을 조회하도록 연결해요. 기준 판에 적용된 기능이나 실제 수신 성공을 뜻하지 않아요. PR의 실계정 질문 등록·교사 답변·보호자 수신은 미확인이에요. 성주가 당일·과거 각 5건에서 표시 날짜·연결 원문·수신까지 대조할 수 있어요. [PR 원문과 변경안 코드](results.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. [수집 코드](collect.py)로 고정 판, `5a8b6020`의 관련 네 파일과 공개 PR 상태를 읽어요. 생성·수정 날짜와 문서에 적힌 실제 확인 범위를 함께 보아요. [수집 결과](sources.json)

고정 판 저장소 최상위에서 실행해요. [수집 코드](collect.py)

```bash
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 python data/evaluation/결정_근거/2026-12-17/화면-15/collect.py 15
```

</details>
