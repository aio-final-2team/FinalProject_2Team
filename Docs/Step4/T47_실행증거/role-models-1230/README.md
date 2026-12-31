# T47 역할별 모델과 말투 기억 비교

## 확인한 설정과 실제 호출 조건

`SITES`의 모든 글 모델은 `LLM_MODEL_<역할>` → `LLM_MODEL_DEFAULT` → `gpt-6-luna` 순으로 이름을 고릅니다([코드](../../../../agents/llm.py#L72)). 아래 배포 값은 커밋된 `compose.yaml`과 `infra/team-server/.env.server.example`만 확인한 값입니다. 제출 서버(팀 서버)의 실제 값은 여섯 역할 모두 `gpt-6-luna`입니다. `LLM_MODEL_DEFAULT`·`LLM_MODEL_SUPERVISOR`·`LLM_MODEL_MEMORY`는 값을 직접 넣었고, `LLM_MODEL_GATHER`·`LLM_MODEL_DOCUMENT`·`LLM_MODEL_CHECKER`는 비워 두어 DEFAULT를 씁니다(12/31 태웅님 확인).

| 역할 | `SITES` 자리 | 환경변수 | 코드 기본 모델 | 저장소 배포 설정 값 | A 구조 실제 동작과 근거 |
| --- | --- | --- | --- | --- | --- |
| 감독 | `분류`, `업무 고르기` 등 | `LLM_MODEL_SUPERVISOR` | `gpt-6-luna` | 개별 값 빈칸, 공통 `gpt-6-luna` | 문의 분류는 감독 변수와 `OPENAI_API_KEY`가 모두 있을 때 호출. 없으면 정해진 분류 경로([entry.py:683](../../../../apps/api/app/modules/orchestration/entry.py#L683), [entry.py:752](../../../../apps/api/app/modules/orchestration/entry.py#L752)). |
| 자료 | `자료 찾기`, `알림장 자료 찾기`, `챙길 것 고르기` | `LLM_MODEL_GATHER` | `gpt-6-luna` | 개별 변수 전달 없음, 공통 `gpt-6-luna` | 답변에서 `ANSWER_GATHER=agent`이고 자료 도구가 있을 때 호출. `fixed`이면 고정 검색([answer.py:85](../../../../agents/graphs/answer.py#L85), [answer.py:565](../../../../agents/graphs/answer.py#L565)). |
| 기억 | `말투 기억`, `보호자 기억`, `기억 안전 확인` 등 | `LLM_MODEL_MEMORY` | `gpt-6-luna` | 빈칸 | 담임이 수정 승인하고 변수가 채워져야 말투를 추출. 빈칸이면 건너뜀. 저장된 확인 완료 말투는 답변 시 별도로 읽음([memories.py:47](../../../../apps/api/app/modules/memories/memories.py#L47), [memories.py:96](../../../../apps/api/app/modules/memories/memories.py#L96)). |
| 검사 | `답 검사`, `알림장 검사` 등 | `LLM_MODEL_CHECKER` | `gpt-6-luna` | 개별 값 빈칸, 공통 `gpt-6-luna` | 답 초안이 나와 검사 단계에 이르면 호출. 앞 단계에서 근거가 없으면 건너뛸 수 있음([answer.py:616](../../../../agents/graphs/answer.py#L616), [answer.py:629](../../../../agents/graphs/answer.py#L629)). |
| 사진 | 해당 없음 | `PHOTO_AI_BACKEND`, `PHOTO_INFER_DEVICE`; `LLM_MODEL_PHOTO`는 자리 없음 | 얼굴 엔진 `fixture`, 장치 `cpu` | `insightface`, `cpu`; `LLM_MODEL_PHOTO` 빈칸 | 글 모델이 아닌 별도 얼굴 엔진. `off`는 탐지 생략, `fixture`는 가상 결과, `insightface`면 얼굴 모델 호출. 사진 일꾼은 켜진 경우 모델을 미리 읽음([faces.py:132](../../../../agents/photos/faces.py#L132), [worker.py:76](../../../../apps/api/app/worker.py#L76)). |
| 작성 | `답 쓰기`, `알림장 쓰기` 등 | `LLM_MODEL_DOCUMENT` | `gpt-6-luna` | 개별 값 빈칸, 공통 `gpt-6-luna` | 근거 후보가 있으면 작성. 확인 완료 말투는 `memories`, 보호자 선호는 `preferences`로 전달([registry.py:265](../../../../agents/compare/registry.py#L265), [answer.py:632](../../../../agents/graphs/answer.py#L632)). |

자리와 역할의 전체 대응은 [agents/ask.py:35](../../../../agents/ask.py#L35), 배포 값은 [compose.yaml:78](../../../../compose.yaml#L78)과 [예시 환경:111](../../../../infra/team-server/.env.server.example#L111)에 있습니다. 사진 설정은 [compose.yaml:92](../../../../compose.yaml#L92)입니다. `LLM_MODEL_GATHER`는 compose에 전달 항목이 없으므로 저장소 배포 설정만으로는 개별 값을 지정할 수 없습니다.

## 말투 기억 비교

임시 로컬 DB에 `[TEST]` 가상 문의 3건과 자료를 넣고, 확인 완료된 담임 말투 3개를 넣은 경우와 뺀 경우를 같은 A 접수 경로로 비교합니다. 작성 AI가 받는 `memories`를 실제 `Door` 앞에서 확인합니다. offline은 가짜 답으로 **경로와 결과 모양만** 확인하며 문안 품질을 증명하지 않습니다. 결과에는 각 초안의 200자 이하 발췌, 글자 수, 존댓말 어미, 인사·마무리 유무, 사실과 자료 유지 여부, 호출 수가 들어갑니다. 실제 모델 결과는 아래 표에 있습니다.

## 실제 모델 결과 (2026-12-31 09:11 KST, `gpt-6-luna`)

[live.json](../tone-memory-1230/live.json) · [호출 기록](../tone-memory-1230/live.calls.jsonl). 문의 3건 × 말투 기억 있음/없음, 모델 호출 28회(상한 60), 오류 0, 약 $0.018.

| 사례 | 말투 기억 있음 | 말투 기억 없음 | 사실 유지 | 근거 자료 |
| --- | --- | --- | --- | --- |
| TM-1 체험학습 준비물 | 인사·마무리 있음, 70자 3문장 | 인사·마무리 없음, 39자 1문장(합니다체) | 둘 다 도시락·물통 유지 | 같은 문서 1개 |
| TM-2 등원 시간 | 인사·마무리 있음, `~랍니다` 사용, 59자 | 인사·마무리 없음, 26자 | 둘 다 8시 30분~9시 유지 | 같은 문서 1개 |
| TM-3 참여 수업 | 인사·마무리 있음, `~한답니다` 사용, 67자 | 인사·마무리 없음, 34자(합니다체) | 둘 다 10시·별빛반 교실 유지 | 같은 문서 1개 |

- 작성 AI는 말투 기억이 있을 때 3개, 없을 때 0개를 받았고, 6개 초안 모두 검사를 통과했어요.
- 말투 기억은 인사·어미·마무리만 바꾸고, 사실과 근거 자료는 바꾸지 않았어요.
- 한계: 가상 문의 3건, 한 번씩만 돌렸어요. 실제 담임 말투 기억이나 팀 서버 설정으로 돌린 결과는 아니에요.
