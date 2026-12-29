# apps/api/app/modules/documents

아이의 하루를 묻는 문의에는 원 자료에 없는 그날의 답이 필요해요. 그 아이에게 실제
보낸 최근 알림장도 근거로 찾아, 담임이 확인할 답변 초안을 만들어요.

원 자료의 출처·시행일·공개 범위와 적재 정보를 관리합니다(T20, FR-04·FR-13·NFR-07).

| 파일 | 하는 일 |
| --- | --- |
| `documents.py` | 교직원 자료 목록(태웅). 아래 `ingest`의 올리기·상세를 함께 내보냄 |
| `ingest.py` | **자료 올리기(DB)**: 같은 내용이면 기존 문서(200), 아니면 문서 행을 만들고 조각 나누기까지 끝낸 뒤 202. 올린 자료와 '바꾸기'는 바로 씀. 다른 자료와 맞춰 보는 일은 뒤에서 하고 자료를 세우지 않음(`conflict_pending`은 0075 전에 세워 둔 자료에만 남음). 실패는 `events(tool_failed)`. 업로드 API는 실패 응답을 만든 뒤 실패한 자료 행을 지워 목록·상세에 남기지 않음(상세 404). 상세 조회 범위는 원장 전체·담임은 원 전체 + 지금 담당 반 |
| `search.py` | **`search_documents` 도구(DB)**: 낱말 검색. 사용 중·적재 완료·적용이 끝나지 않은 문서만(적용 전 자료도 찾되, 같은 점수면 지금 적용 중인 자료가 먼저), 학부모는 공개 범위 `parents`·`all`과 원 전체 + 아이 반 자료만. 결과 `chunks[] {chunk_id, document_title, location, effective_from, content, score}` |
| `parsing.py` | Markdown 원 자료를 읽어 머리말을 `documents` 열로 바꾸고, `## ` 제목 단위로 조각을 나눔. 제목이 근거 위치(`document_chunks.location`). 제목이 없으면 조각 하나, 위치 '본문' |
| `conflicts.py` | 자료 글에서 날짜·숫자가 적힌 줄을 찾음. 달력과 행사 점검이 씀. 규칙 기반이라 모델을 부르지 않음 |
| `compare_jobs.py`·`compare_check.py` | 새 자료를 지금 쓰는 자료와 맞춰 보는 일. 무엇이 같은 이야기인지는 AI가 두 원문을 같이 보고(`agents/doc_compare.py`), 여기서는 돌아온 줄과 값이 두 원문에 있는지, 달력으로 같은 날인지만 봄 |
| `compare_review.py` | 다르게 적힌 곳을 보여 주고 사람이 고른 쪽을 남김. 고르기 전에는 학부모 화면에 '원에 확인 중', 고른 뒤 맞지 않는 줄에는 '바뀌었어요'가 붙음. 답 쓰는 AI에게도 같은 사실을 조각에 붙여 보냄(`open_lines`) |

## 정한 것 (11/23, 영민)

- 새 판의 이전 문서는 올리기 전에 담당 범위를 확인하고, 범위 밖이면 404와 거부 이력을 남겨요.
- 학부모 검색은 함수 안에서 아이의 반을 확인하며, 반을 생략하면 원 전체와 아이 반 자료만 찾아요.
- 같은 내용의 기존 문서도 담당 범위 밖이면 404로 거절해요.
- 중복 반은 한 번만 저장하고, 동시 올리기의 내용 중복은 기존 문서를 돌려줘요.
- 새 업로드의 적재 실패는 POST 응답의 `error`로 확인해요. 실패 자료 행은 지우므로 목록에 없고 상세는 404예요. 다시 올리면 새 ID로 접수해요. 예전부터 남아 있던 failed 행의 재적재 경로는 유지해요.
- 자료 파일은 2MiB까지만 받고 초과하면 413으로 거절해요. DOCX·HWPX는 ZIP 전체 항목의 압축을 푼 크기 합계도 2MiB까지이며, 넘으면 적재를 failed로 끝내요.
- **검색은 낱말 검색부터**: 질문을 낱말로 나눠(조사 떼기) 찾은 비율(0~1)로 점수를 매기고, 같으면 제목·위치에 낱말이 있는 조각을 앞에 둬요. `document_chunks.embedding`은 비워 두고, bge-m3 벡터 검색은 T33에서 같은 함수 뒤에 붙여요. 알림장 시연에는 검색이 필요 없어요.
- **적재는 요청 안에서 바로**: 공지·일정·식단·규정에 쪽 그림이 있으면 DB 연결 밖에서 읽기 AI를 부르고, 파일 원문 열이 DB에 없어서 API·Celery 워커 어느 쪽에서도 같은 결과가 나오게 접수 요청 안에서 끝내요. 모의 API는 그림 AI를 부르지 않아요. 무거운 임베딩은 저장된 조각을 읽어 뒤에서 할 거예요.
- `.md`·`.markdown`·`.txt`(UTF-8), `.pdf`(pdfplumber), `.docx`(python-docx), `.hwpx`(표준 zipfile·XML)를 읽어요. 공용 `core/document_text.py`를 DB·mock이 함께 써요. DOCX 본문 문단·표는 문서 순서로, HWPX는 `Contents/sectionN.xml`의 문단 글자를 번호 순으로 읽고 기존 파싱·맞춰 보기·임베딩 흐름에 넘겨요.
- 옛 `.hwp`와 글이 없는 DOCX·HWPX는 `failed`, 오류 코드는 기존 `UPSTREAM_UNAVAILABLE`, 안내는 "한글에서 hwpx나 PDF로 저장해 올려 주세요"예요. 다른 확장자는 "PDF·한글·워드·글 파일이나 찍은 서류를 올릴 수 있어요"로 안내해요.

## 원 자료 넣기

```sh
PYTHONPATH=apps/api python -m db.seeds.documents   # 데모 시드 뒤에
```

T11 가상 원 자료 다섯 폴더의 Markdown 30개 중 29개를 넣어요. 만 3세반(C3)만 대상인 `NT-2026-31`은 시드에 그 반이 없어 원 전체로 잘못 보이지 않게 넣지 않아요. 원 자료끼리 일부러 넣은 충돌(겨울방학 12/24 vs 12/26, 30문항 YC-F03)은 평가용이라 둘 다 사용 중으로 넣어요.

## 시험

- DB 없이: `tests/unit/test_documents_parsing.py`·`test_documents_conflicts.py`·`test_documents_search_terms.py`
- 형식 확장: `tests/integration/api/test_document_upload_formats.py`·`tests/integration/db/test_document_upload_formats.py` — 실제 가상 PDF·DOCX·HWPX 추출, 빈 글·깨진 파일·HWP·미지원 형식, 압축 해제 총량, 중복·권한 거부·DB 저장·맞춰 보기 배정. DB 실행은 `tools/test_db.sh -k document_upload_formats`로 골라요.
- DB: `tools/test_db.sh tests/integration/db/test_documents_t20.py` — 적재 29개·위치·대상 반, 겨울방학 검색(위치·시행일), 학부모 반 범위·다른 기관·시행 전 자료, 다르게 적힌 자료 올리기(바로 쓰고 맞춰 보기를 기다림), 같은 내용 다시 올리기(200), 새 판(`superseded`), 읽을 수 없는 파일(응답 `failed`, 행 제거·상세 404), 다른 반 대상 올리기·상세(404)

## 임베딩·답변 초안 (T33)

기본은 낱말 검색이고 답변 초안은 비어 있습니다(선생님이 직접 씁니다). `apps/api/requirements-embedding.txt`를 별도로 설치하고
`EMBEDDING_MODEL=BAAI/bge-m3`로 설정하면 첫 사용 때 모델을 읽습니다. 원 자료를 넣은 뒤
`PYTHONPATH=apps/api python -m db.seeds.embed`로 빈 조각의 벡터를 채웁니다.
같은 판(`bge-m3@1`)의 벡터가 있는 조각은 낱말 점수와 코사인 유사도를 반씩 섞습니다.
벡터가 없거나 기능을 끄면 낱말 점수만 씁니다.

`ANSWER_WRITER=graph`면 위험도가 높지 않은 학부모 문의에 한해 자료 AI가 네 문서 종류를 찾습니다.
인용문이 실제 조각에 있는지 코드가 확인한 뒤 카드의 `card_evidence`에 저장합니다.
근거가 없거나 문서가 충돌하면 확인 문장으로 바꾸고 담임 카드에 넘깁니다.
실제 모델 호출에는 `OPENAI_API_KEY`와 `LLM_MODEL_DOCUMENT` 설정이 필요합니다.


child_id가 있는 문의에서 접수 AI나 자료 찾는 AI가 알림장을 고르면 고른 날의 sent 알림장을 더해요. 현재 보호자 관계·기관·아이를 다시 확인하고,
미발송·다른 아이·고르지 않은 날은 빼요. 모델의 note_id와 quote는 원 후보와 글자 그대로
대조하고, 검사 AI에도 이 근거를 넘겨 날짜와 사실을 확인해요. 개인 기억은 검사에 넣지 않아요.
card_evidence.chunk_id는 필수라 문서 근거는 기존 표, 알림장은 cards.draft.note_evidence에
남겨요. 새 표는 없고, 수정 승인 뒤에도 알림장 근거를 유지해요. 알림장으로 답한 내용은
다른 가정의 승인 답으로 재사용하지 않아요. 일반 원 자료 질문의 검색 범위는 그대로예요.
모의는 보호자가 이어 쓴 알림장만 원문으로 옮기며 모델·검사 호출은 하지 않아요.

AI가 관찰 기록을 고르면 고른 날의 담임 관찰 기록을 날마다 최근 3개까지 더해요. 같은 보호자 확인을 거치고, 민감정보 형식은 가려요.
AI가 자료를 고르지 못해 고정 검색으로 돌아가면 원 자료만 찾아요.
근거는 cards.draft.record_evidence에 남기고 학부모 sources·saved_answers에는 넣지 않아요. 모의는 아직 안 붙여요.
사진 속 활동 근거는 cards.draft.photo_evidence에 남기고, 승인 답변으로 저장하지 않아요.

## 스캔본·찍은 서류 (v0.22.63)

- `.jpg`·`.jpeg`·`.png`·`.webp`는 실제 그림 형식을 검사하고 EXIF 방향 → RGB → 긴 변 2400 이하(확대 없음) → JPEG95로 한 쪽을 만들어요. 서버 업로드 한도는 2MiB예요. 두 웹 올리기 창은 같은 축소기를 쓰고, 95에서 2MiB를 넘으면 85→75만 다시 시도해요.
- 공지·일정·식단·규정은 스캔 PDF의 글자 20자 미만 쪽도 200dpi 그대로 기존 쪽 읽기·대조·의심 줄 재읽기로 보내요. 글자 PDF의 가림은 그대로이며, 좌표가 없는 스캔·찍은 서류는 이름·얼굴·번호를 덮지 못한 그림을 OpenAI·TypeSafe로 보내요. 옮긴 글과 의심 줄은 저장 전에 같은 `mask_sensitive`를 줄별로 써서 정정할 줄의 글자를 맞춰요.
- 못 읽은 쪽은 `unread_pages`, 실제 추출 글로 대신한 쪽만 ‘글자만 읽었어요’예요. 미독 그림도 원래 쪽 번호로 보관해 뒤 일정 확인과 의심 줄 그림 번호가 밀리지 않아요.
- 글자가 없는 스캔 PDF가 7쪽 이상이면 “스캔한 서류는 한 번에 6쪽까지 읽어요. 나눠서 올려 주세요.”로 안내해요. 글자 PDF는 7쪽 이상이어도 기존 글 추출로 읽어요.
- 전부 못 읽거나 상담 시간표·법령·공공 자료에 그림을 올리면 `failed`와 "서류를 읽지 못했어요. 글씨가 또렷하게 보이게 다시 올려 주세요."예요. 모의 모드는 그림 AI 없이 같은 실패 안내를 줘요. 상세는 기존 본문 조각과 비공개 의심 줄 JPEG 경로를 써요.
- 관련 단위: `tests/unit/test_document_scans.py`; DB 적재·전화번호 의심 줄 정정: `tests/integration/db/test_document_scans_upload.py`; 웹: `apps/web/tests/document-scans.test.mjs`.

## 자료 내리기

`withdraw.py`는 원 일정 잠금을 먼저 잡아 자료를 superseded로 바꾸고 교사 행사 알림 예약을 맞춰요. 공용 `core/document_withdraw.py`의 같은 계산으로 상세의 제거 수와 남길 확인 기록을 정해요. 같은 행사·날짜의 다른 active 자료가 있으면 확인을 옮겨 남겨요. 권한은 calendar의 원 전체/반 자료·쉬는 날 규칙을 재사용해요. 기존 checked 이력에 operation=document_withdrawn을 남겨 마이그레이션을 더하지 않아요. 처리 중 자료도 적재 저장 직전에 상태를 다시 확인해 살아나지 않아요.

목록도 active만 읽어요. 자료 맞춰 보기·식단 알레르기·의심 줄 확인은 각 읽기 함수의 active 검사로 함께 사라져요. 이미 보낸 답·알림장과 완성된 초안의 식사 줄은 그대로 남고, 작성 도중 내렸다면 저장 직전에 현재 식단으로 맞추는 runner의 기존 규칙이 적용돼요.
