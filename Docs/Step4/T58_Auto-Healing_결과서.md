# T58 Auto-Healing 구현 결과서

**범위:** Loghub 로그의 반복 오류 감지와 팀 서비스 시험용 스택의 DB 정지·외부 API 무응답 복구를 구분해 기록한다. #548의 DB·API 시험은 A 이전 legacy 판(`f0a1fcd7`)에서 2026-12-16에 수행했다. A에서는 재전달이 배정 단위로 바뀌므로(결정 근거 구조-14) **【A 뒤 갱신】** 재측정이 필요하다. 시험 장소는 운영 팀 서버가 아닌 같은 구성의 별도 시험용 스택이었다. 실제 OpenAI 호출은 없었다.[^E68]

## 1. 장애 신호 감지 · Loghub

Loghub `OpenSSH/OpenSSH_2k.log`(커밋 `dd61d0952749ee7963bde24220d1be5ede023033`, SHA-256 `1e4912727fa88245113d41b16a0cd25ceadba7f931e1c406542885b91254264f`)를 재생했다. **60초 창에서 `Failed password` 5회 이상**을 장애 후보로 정한 뒤 네 구간을 시험했다. 원본에는 정답 라벨이 없으므로 기대 판정은 팀이 먼저 정한 값이다.[^LOG]

| 표본 | 원본 줄 | 확인할 신호 | 기대 | 실제 |
| --- | ---: | --- | --- | --- |
| LH-N01 | 820–829 | 인증 실패 급증 없음 | 정상 | 정상 |
| LH-N02 | 837–846 | 인증 실패 급증 없음 | 정상 | 정상 |
| LH-F01 | 1201–1240 | 60초 안 실패 14회 | 장애 후보 | 장애 후보 |
| LH-F02 | 1321–1360 | 60초 안 실패 14회 | 장애 후보 | 장애 후보 |

장애 후보 감지 **2/2**, 정상 오판 **0/2**다.[^LOG] 이 시험은 반복 오류를 세는 감지 방식만 확인한다. DB 연결 오류와 API 시간 초과의 감지는 아래 서비스 사건 기록으로 따로 확인한다. [데이터 명세서](T58_실행증거/LOGHUB/DATA-SPEC-LOGHUB.xlsx) · [재생 결과](T58_실행증거/LOGHUB/replay.json).

## 2. 서비스 장애 · 감지 → 조치 → 재검증 → 종료

시험 전 조건: DB는 **한 번만 다시 켜고** 원 요청을 수동 재전송하지 않는다. 정기 점검이 같은 요청의 검사를 통과한 카드 한 장을 만들면 복구로 본다. 작성 API는 **30초씩 최대 세 번** 부르고 계속 실패하면 교사에게 넘긴다. 재검증에 실패한 요청은 미복구로 남기고 발송하지 않는다.[^E20]

| 사건 ID | 장애와 감지 | 실행한 조치 | 정상 복귀 확인 | 종료 상태 |
| --- | --- | --- | --- | --- |
| T58-INC-01 DB 정지 | 처리 중 DB 중단 16:26:47.148 → 상세 조회 500으로 감지 16:26:48.879[^DB109][^DB117] | 16:26:49.485 DB 시작 1회. 밀린 요청은 정기 점검에 맡김[^DB143] | 16:36:28.862 **같은 요청**의 카드 1장·근거 1개·검사 통과 확인[^DB195] | 요청 `awaiting_review`, 발송 0(`replies=0`), 승인 0, 중복 0. 감지→복귀 **579.983초**[^DB195][^DB270] |
| T58-INC-02 외부 API 무응답 | 작성 API 대역 무응답 시작 16:27:12.914 → 첫 연결 종료 16:27:43.443을 감지 시각으로 사용[^API84][^E56] | 30초 시간 초과 뒤 1초·2초 간격으로 두 번 재시도. 16:28:49.179 대역 응답 재개[^E57][^E58][^API322] | 16:28:51.618 **새 문의**의 초안·근거·검사 통과 확인. 원 요청의 자동 복구는 아님[^API342][^E61] | 원 요청 `awaiting_review`, 담임 빈 카드·검사 실패, 승인 시도 409, 발송 0. 감지→새 문의 정상 **68.175초**[^API243][^API404] |

두 사건의 **서비스 정상 복귀 확인 2/2**, 평균 복구 시간은 **(579.983 + 68.175) ÷ 2 = 324.079초**다. 분모는 서비스 복귀를 확인한 **2건**이며, 시작은 각 사건의 감지 시각, 끝은 정상 응답·저장 결과를 처음 확인한 시각이다. **원 요청 자체의 자동 재처리는 DB 1/2건**이고, 외부 API 사건의 원 요청은 교사 검토로 안전 종료했다.[^E16][^E18]

DB가 멈춘 동안에도 `/health`는 `200 ok`였으므로 요청 상세의 500으로 감지했다.[^E35] DB의 **579.983초**는 300초마다 도는 점검과 접수 후 5분을 넘긴 요청만 다시 보내는 조건에 좌우된다. DB 연결이 돌아온 시간(16:26:52.035)과 원 요청 처리가 끝난 시간(16:36:28.862)을 같은 복구로 세지 않는다.[^E38][^E46] 외부 API 사건의 첫 감지는 대역의 연결 종료 관측이며 별도 경보가 기록된 것은 아니다.[^E56]

| 실행 화면·원본 | 대기 | 재검증 |
| --- | --- | --- |
| [DB 기록·화면 (#548 머지 예정)](https://github.com/aio-final-2team/FinalProject_2Team/blob/21390e8ce2ff3d8ca888221874f90e1145cd3aa0/Docs/Step4/T58_실행증거/INC-01_db/run.json) | [대기 화면](https://github.com/aio-final-2team/FinalProject_2Team/blob/21390e8ce2ff3d8ca888221874f90e1145cd3aa0/Docs/Step4/T58_실행증거/INC-01_db/waiting.png) | [재확인 화면](https://github.com/aio-final-2team/FinalProject_2Team/blob/21390e8ce2ff3d8ca888221874f90e1145cd3aa0/Docs/Step4/T58_실행증거/INC-01_db/recheck.png) · [응답](https://github.com/aio-final-2team/FinalProject_2Team/blob/21390e8ce2ff3d8ca888221874f90e1145cd3aa0/Docs/Step4/T58_실행증거/INC-01_db/recheck.json) |
| [API 기록·화면 (#548 머지 예정)](https://github.com/aio-final-2team/FinalProject_2Team/blob/21390e8ce2ff3d8ca888221874f90e1145cd3aa0/Docs/Step4/T58_실행증거/INC-02_openai/run.json) | [대기 화면](https://github.com/aio-final-2team/FinalProject_2Team/blob/21390e8ce2ff3d8ca888221874f90e1145cd3aa0/Docs/Step4/T58_실행증거/INC-02_openai/waiting.png) | [재확인 화면](https://github.com/aio-final-2team/FinalProject_2Team/blob/21390e8ce2ff3d8ca888221874f90e1145cd3aa0/Docs/Step4/T58_실행증거/INC-02_openai/recheck.png) · [응답](https://github.com/aio-final-2team/FinalProject_2Team/blob/21390e8ce2ff3d8ca888221874f90e1145cd3aa0/Docs/Step4/T58_실행증거/INC-02_openai/recheck.json) |

## 3. 오토 힐링 수준과 한계

| 이번 결과서의 구분 기준 | 구현·이번 확인 | 남은 범위 |
| --- | --- | --- |
| API 실패 재시도 | ✅ 연결·시간 초과·429·5xx만 1초·2초 뒤 재시도, 한 호출 30초. 이번 무응답에서 세 번 모두 실패[^LLM][^E57] | 실제 공급자 장애 복구율은 미측정 |
| 대체 경로 | 🟡 작성 실패 시 빈 카드로 담임 인계·자동 발송 차단 확인[^E59][^E60] | 다른 외부 모델·도구로 자동 전환하지 않음 |
| 출력 재검사·재작성 | ✅ 답변의 근거 대조·재작성 경로는 코드에 있음(`agents/graphs/answer.py`); 이번 API 실패 카드는 검사 실패[^E59] | 이번 사건에서 재작성 성공은 확인하지 않음 |
| 워크플로 재실행 | 🟡 legacy 정기 점검 5분 재전달(결정 근거 문의·민원-10)로 DB 사건의 같은 요청을 다시 처리[^E40][^E41]. A는 배정 단위 재전달(구조-14) — **【A 뒤 갱신】** | 모든 노드를 상태부터 자동 복원하는 일반 재실행은 미구현. API 원 요청도 재실행되지 않음[^E62] |

장애 해제는 두 사건 모두 시험자가 했다. 이 결과는 API·worker·beat·Redis·DB를 갖춘 **시험용 스택**의 통신·저장·승인 경로에 한정된다. 실제 모델 품질, 공급자 가용성, 교사가 수정해 발송하는 단계는 시험하지 않았다.[^E68]

[^LOG]: `Docs/Step4/T58_실행증거/LOGHUB/README.md:5-28`, `replay.json:1`.
[^E16]: #548 `Docs/Step4/T58_실행증거/README.md:16`.
[^E18]: 같은 README `:18`.
[^E20]: 같은 README `:20-25`.
[^E35]: 같은 README `:35`.
[^E38]: 같은 README `:38`.
[^E40]: 같은 README `:40`.
[^E41]: 같은 README `:41`.
[^E46]: 같은 README `:46`.
[^E56]: 같은 README `:56`.
[^E57]: 같은 README `:57`.
[^E58]: 같은 README `:58`.
[^E59]: 같은 README `:59`.
[^E60]: 같은 README `:60`.
[^E61]: 같은 README `:61`.
[^E62]: 같은 README `:62`.
[^E68]: 같은 README `:68-73`; [#548](https://github.com/aio-final-2team/FinalProject_2Team/pull/548) 머지 예정.
[^DB109]: #548 `Docs/Step4/T58_실행증거/INC-01_db/run.json:109`.
[^DB117]: 같은 run.json `:117`.
[^DB143]: 같은 run.json `:143`.
[^DB195]: 같은 run.json `:195-259`.
[^DB270]: 같은 run.json `:270-334`.
[^API84]: #548 `Docs/Step4/T58_실행증거/INC-02_openai/run.json:84`.
[^API243]: 같은 run.json `:243-266`.
[^API322]: 같은 run.json `:322`.
[^API342]: 같은 run.json `:342-400`.
[^API404]: 같은 run.json `:404-468`.
[^LLM]: `agents/llm.py:20-21,95-132`.
