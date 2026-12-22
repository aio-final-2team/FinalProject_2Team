가상 TXT·DOCX 10개에서 2MiB 한도는 7개, 5MiB 한도는 3개를 거절했고, 최대 Python 추적 메모리는 각각 2,812,799·7,882,032바이트였어요. [원본](results.json)

```mermaid
flowchart LR
  N0["자료 업로드"] --> N1
  N1["업로드 바이트 수 확인"] --> N2
  N2["압축 문서는 항목 합 확인"] --> N3
  N3["한도 이하면 글 추출"] --> N4
  N4["추적 메모리와 거절 수 기록"]
```

| 업로드·추출 한도 | 가상 자료 | 거절 | 최대 Python 추적 바이트 |
| --- | --- | --- | --- |
| 2MiB | 10 | 7 | 2,812,799 |
| 5MiB | 10 | 3 | 7,882,032 |

**근거** A `apps/api/app/api/routes/resources.py:124-145`의 업로드 읽기와 `apps/api/app/core/document_text.py:19-67`의 추출기를 호출했어요. [파일 업로드 공식 지침](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html#upload-and-download-limits)은 압축 해제 뒤 크기도 고려하도록 안내해요. 확인 날짜는 2026-12-17이에요. [조건과 원본](results.json)

<details>
<summary>조건과 해석 범위</summary>

영문 본문 목표 크기 0.5·1.9·2.1·4.9·5.1MiB를 TXT·DOCX 각각에 넣었어요. DOCX에는 기본 양식과 표 등이 붙으므로 본문 목표와 압축 항목 합이 달라요. 업로드 경로의 저장 경계만 대역으로 두고 실제 크기 검사·추출을 실행했어요. 메모리는 추출 중 Python 할당의 최고값이며 전체 프로세스 메모리가 아니에요. 실행 환경에 따라 값이 달라질 수 있어요. 실제 원 자료의 크기 분포·PDF·HWPX·DB 적재는 비교하지 않았어요. 공식 지침은 2MiB를 정답으로 제시하지 않아요. [원본](results.json)

</details>

<details>
<summary>재현 방법</summary>

A `ad2958df`의 Python 3.12 시험 환경에서 공용 시험 서버 래퍼와 기준 판 작업 폴더를 인자로 넘겨요. 동시에 다른 측정을 시작하지 않아요. [실행 스크립트](run.sh) · [측정 코드](measure.py)

```bash
set -o pipefail
bash data/evaluation/결정_근거/2026-12-17/문의·민원-19/run.sh "${SHARED_TESTDB_WRAPPER:?}" "$PWD"
```

</details>
