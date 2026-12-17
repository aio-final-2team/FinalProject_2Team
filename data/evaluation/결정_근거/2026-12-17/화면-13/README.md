저장 훅에 501자를 주거나 여러 메모 합계가 501자이면 마지막 한 글자가 빠졌어요. [근거 원본](results.json)

```mermaid
flowchart LR
  N0["관찰 기록을 준비해요"]
  N0 --> N1["저장 훅·합친 메모는 앞 500자"]
  N1 --> N2["서버도 500자 한도예요"]
```

| 조건 | 입력 길이 | 보내는 길이 | 끝 표시 보존 | 직접 서버 검사 |
| --- | --- | --- | --- | --- |
| 저장 훅 | 499 | 499 | 예 | 허용 |
| 저장 훅 | 500 | 500 | 예 | 허용 |
| 저장 훅 | 501 | 500 | 아니요 | 거절 |
| 250자와 249자 결합 | 501 | 500 | 아니요 | 훅 반환 대조 |

**근거**  A `apps/web/src/features/records/store.ts:38,66-71`의 실제 저장 훅과 메모 함수를 실행했어요. A `apps/api/app/api/schemas/daily_records.py:14-17`의 실제 입력 스키마는 501자를 거절했어요. [요청 본문·반환·서버 검사](results.json) · [웹 측정 코드](measure.cjs) · [서버 검사 코드](check.py)

<details>
<summary>조건과 해석 범위</summary>

일반 한글과 끝 표시를 넣어 499·500·501자를 대조했어요. 서버 저장과 화면 클릭은 실행하지 않았어요. 저장 훅의 요청 본문에는 501자 입력의 마지막 한 글자가 없었고, 합친 메모도 같았어요. 훅 내부의 경고 호출은 세 조건 모두 0회였어요. A `apps/web/src/features/records/RecordSheet.tsx:107-113`의 일반 입력창은 별도로 200자 제한이라 501자를 직접 타이핑한 화면 결과로 읽으면 안 돼요. [원본 함수와 입력창](sources.json) · [측정 결과](results.json)

</details>

<details>
<summary>재현 방법</summary>

기준 판은 A `ad2958df`예요. TypeScript 5.8.3과 Node.js로 [웹 측정 코드](measure.cjs)를 실행한 뒤, 저장소 최상위에서 API 패키지가 보이는 Python 환경으로 [서버 검사 코드](check.py)를 실행해요. DB나 외부 모델은 사용하지 않아요. [실행 코드](check.py)

웹 패키지의 의존성이 설치된 환경에서 실행해요. [실행 코드](measure.cjs)

```bash
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 \
  TYPESCRIPT_MODULE="$PWD/apps/web/node_modules/typescript" \
  node data/evaluation/결정_근거/2026-12-17/화면-13/measure.cjs
EVIDENCE_OUT=data/evaluation/결정_근거/2026-12-17 PYTHONPATH=.:apps/api \
  python data/evaluation/결정_근거/2026-12-17/화면-13/check.py
```

</details>
