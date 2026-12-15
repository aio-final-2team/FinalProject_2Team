# 유치온 Step 1 — 기획서와 WBS

프로젝트 범위와 일정의 기준 문서를 모아 둔 폴더입니다. 검토 시 Word·Excel 원본을 우선하고, 빠른 검색에는 UTF-8 Markdown을 이용하세요.

## 최신 문서 (WBS·기획서 2026-12-01)

| 확인할 내용 | Word·Excel 원본 | Markdown 열람용 |
|---|---|---|
| 서비스 정의·요구사항·검증 기준 | [기획서 Word](기획서.docx) | [기획서 Markdown](기획서.md) |
| 담당자·일정·선행 작업·진척 현황 | [WBS Excel](WBS.xlsx) | [WBS Markdown](WBS.md) |

이 폴더에는 위 네 파일만 최신 기준 문서로 둡니다. 11/16·11/17 날짜 판은 [이전판/](이전판/)에 옮겨 두었고, 당시 기록으로만 봅니다.

## 2차 검토 링크와 시연 기준 커밋

| 항목 | 내용 |
|---|---|
| 2차 검토 링크 | `develop` 브랜치의 [기획서](https://github.com/aio-final-2team/FinalProject_2Team/blob/develop/Docs/Step1/기획서.md) · [WBS](https://github.com/aio-final-2team/FinalProject_2Team/blob/develop/Docs/Step1/WBS.md) · [T17 숫자·출처 검증표](https://github.com/aio-final-2team/FinalProject_2Team/blob/develop/Docs/Step3/T17_숫자_출처_검증표.md). 설계서별 링크는 [레포 README](../../README.md#2차-검토-문서)에 모았습니다 |
| 시연 코드 기준 커밋 | [레포 README '2차 검토 문서'](../../README.md#2차-검토-문서)의 '시연 코드 기준 커밋' 한 줄을 봅니다. 팀 서버에 배포된 커밋이고, 값은 그 한 줄에만 둡니다 |

## 핵심 반영 내용

### 2026-12-09 발표 날짜 변경 (중간 12/10·최종 1/06)

- 12/07 강사님 사정으로 중간 발표가 12/08에서 12/10(목)으로, 최종 발표가 1/04에서 1/06(수)으로 바뀌었습니다. 다른 일정은 그대로입니다.
- 기획서: 1장 MVP 범위, 2.2 사진 AI 줄, 2.3 첫 시연·최종 표, 9장 일정 표, 결정 기록 D02·D24를 고쳤습니다.
- WBS: STEP 3·5 마감, 간트 9주차, T40 계획 마감 12/10, T42 12/11(발표 다음 날), T68 1/04~1/06, M5·M10, 제출물, T32·T50·T78·T82·T83 문장을 고쳤습니다. 기준 시작·마감일은 처음 계획이라 그대로 뒀습니다.
- D24: 중간 발표를 녹화한 시연영상으로 하기로 해(12/09) 선택 기능 스위치는 켠 채로 둔다는 점을 이어 적었습니다([FB-031-3](../Feedback/jihye/FB-031-3.md)).
- md·Word·Excel을 함께 고쳤습니다. 기획서 11.1 표(4차 결정 요약)는 Word와 md 모양이 원래 달라 Word는 그대로 뒀습니다.

### 2026-12-07 문서 통합 2차 A (12/03까지 결정·계획 밖 작업)

- 결정 기록: D36 기억 AI 저장 예외(보호자가 확인한 돌봄 메모만, #370), D37 알림장에 넣는 보호자 요청(투약·귀가만, 그 줄은 코드가 씀, #417), D38 완료 문장과 희망 귀가 시각(#457·#459), D39 회원가입·탈퇴(서버 #432·#444, 가입 화면 #434는 12/03 발표 전에 넣기로 바꿈)를 더했습니다. D24에는 선택 기능을 서버 값 하나로 끄는 방법(#442·#451)을 적었습니다.
- 요구사항: FR-10·FR-14·FR-16(요청 줄은 코드가 씀, 희망 귀가 시각·완료 문장), FR-20(D36), 새 FR-32 회원가입·로그인 유지, NFR-02(AI 처리 기록 LangSmith 14일 보관·회원가입·탈퇴 범위), NFR-03(FB-025-1·2), NFR-13(팀 서버는 develop 머지 때 자동 반영, #381), AC-04(FB-021-1, #390), 6장 자료·기억 AI 행을 고쳤습니다.
- 위험: 사진 위치·기기 정보(#438)와 통학버스 선생님 위치(#443)는 처리한 내용으로 고치고, '로그인 유지 토큰' 위험을 더했습니다.
- 지혜 부재(12/28~1/3) 때 대행을 성주에서 태웅으로 바로잡았습니다(팀 구두 결정). 기획서 9장·11장, WBS T67·T68·M8·M10·진척 갱신 문장, 간트 아래 D17 문장, Excel 진척률(D22) 칸을 같이 고쳤습니다.
- 12/09 리뷰 반영(#495): 알림장 흐름(2.2)·FR-10·6장 검사 AI 칸·WBS T32를 코드와 맞췄습니다(자료 AI는 메모로 초안, 투약·귀가 줄은 코드가 붙임, 검사 AI는 초안을 메모와 대조, 투약 줄 확인 항목은 코드가 붙임). FR-32에서 아직 없는 '비밀번호 변경'을 빼고, 실제 서비스 전 남은 일의 '카카오 키'를 '실제 서비스 주소에서 카카오 로그인 연결 확인'으로 바꿨습니다(WBS T82도 같게).
- WBS: '계획 밖에서 생긴 일' 표를 더하고 새 작업 T81 QA 도구(완료)·T82 회원가입·로그인 유지(진행)·T83 퇴소 1년 뒤 원 기록 자동 삭제(할일)를 만들었습니다. #367은 T11, #398·#400은 T12, #395는 T31에 붙였고, T80은 회원가입과 함께 끝나 완료로 바꿨습니다(#432). 간트 주별 개수와 막대는 Excel 수식 결과로 맞췄습니다.
- md·Word·Excel을 함께 고쳤습니다. 인혜 몫 재배분·시연 범위·진척률은 다음 통합(2차 B)에서 고칩니다.

### 2026-12-01 문서 통합 (선택 기능 앞당김·사진 규칙·화상 상담)

- 결정 기록: D24(선택 기능 착수 시점)를 바꿨습니다. 11/28 멘토링 조언으로 12/9 판단 전에 앞당겨 만들고, 12/08 발표에 보일지는 QA 원 검증으로 정합니다([#418 댓글](https://github.com/aio-final-2team/FinalProject_2Team/pull/418#issuecomment-7271286178), FB-028-13). D11(얼굴 찾기)은 Rekognition 대신 우리 서버 얼굴 모델과 원별 분류기로 바꿨고([#422](https://github.com/aio-final-2team/FinalProject_2Team/pull/422)), D20과 D34(가입 동의 7항목, 동네 공개 추가 [#421](https://github.com/aio-final-2team/FinalProject_2Team/pull/421))를 맞췄습니다. D35 화상 상담 방식(우리 서버 Jitsi + 예약 참여자 입장권, [#419](https://github.com/aio-final-2team/FinalProject_2Team/pull/419))을 새로 더했습니다.
- 사진 규칙(12/01 팀 결정): 가정별 공개 범위 설정을 없애고, 아이 사진은 그 아이 반 보호자와 교직원만 봅니다. 사진은 원본 그대로이고 얼굴을 가리지 않습니다. FR-15·FR-22·FR-23·FR-28, 2.3 첫 시연 표, 6장 사진 AI 행에 태웅 메모([사진 AI](../Feedback/taewoong/멘토링-1128-사진AI.md)·[동네 피드](../Feedback/taewoong/멘토링-1128-동네피드.md)·[FB-028-11](../Feedback/taewoong/FB-028-11.md))를 반영했습니다.
- 기술 표: 7장 '사진·얼굴'을 우리 서버 모델로 바꾸고 '화상 상담' 행을 더했습니다([화상 상담 메모](../Feedback/taewoong/멘토링-1128-화상상담.md)). 통학버스는 지도 API 없이 코드로 계산하는 실제 방식으로 고쳤습니다([#424](https://github.com/aio-final-2team/FinalProject_2Team/pull/424)). 11장 추가 기술 표의 Rekognition 행은 T08 확인 기록이라 지우지 않고 '사진 얼굴 모델(우리 서버)'로 바꾸고 'Jitsi' 행을 더했습니다.
- 위험: 얼굴 모델 라이선스(비상업), 사진 속 위치·기기 정보, 통학버스 선생님 위치, 가입 동의 필수·선택 재검토, 사진의 국외 전송을 더했습니다. '아이 얼굴'·'상담 녹음' 대응도 정해진 기준(FB-028-11·12)으로 고쳤습니다.
- WBS: T50·T56·T59·T60을 진행(실제 시작 11/30)으로 바꿨습니다. T50 담당은 인혜에서 실제로 만든 태웅(서버)·성주(화면)로, T59 검토는 영민으로 바꾸고 T50 선행에서 T44를 뺐습니다(서버를 MCP 없이 만듦). 기획서 12장 FR-15·FR-23 담당도 실제 작업 기준으로 맞췄습니다.
- md·Word·Excel을 함께 고쳤습니다. 원래부터 md와 Word·Excel이 달랐던 곳(Word 11장 요약 표의 D24~D28 행, '배포 서버' 행 일부, T05 작업명)은 이번에 손대지 않았습니다.

### 2026-11-30 WBS 갱신 (12/01 바로잡음)

기준은 `develop`의 `c33530d`와 [팀 Projects 보드](https://github.com/orgs/aio-final-2team/projects/1)입니다. 보드 76개 항목을 이슈와 대조하고, 11/26 이후 갱신된 PR 63건(병합 60건·열림 3건)을 검토했습니다. 보드가 완료로 표시돼도 작업의 완료 기준이 남아 있으면 진행으로 기록했습니다. 완료는 **42/79건(53.2%)**이며 T51은 집계에서 제외했습니다. 12/01에 지혜 확인으로 T05·T30 날짜, T18·T78 완료, T16·T55 완료일(이슈를 닫은 날 대신 실제로 끝난 날)을 바로잡았고, 담당 칸은 그대로 두되 실제로 일한 사람을 완료 기준 끝에 적었습니다(T18·T26·T30·T73).

| 작업 | WBS 반영 | 근거 |
|---|---|---|
| T05 · T08 | 완료. 모델 평가·비용 비교와 추가 기술 사용 범위 확인 | [#244](https://github.com/aio-final-2team/FinalProject_2Team/pull/244), [T05 #162](https://github.com/aio-final-2team/FinalProject_2Team/issues/162), [T08 담당자 확인 #165](https://github.com/aio-final-2team/FinalProject_2Team/issues/165) |
| T16 | 지혜 담당, 태웅 검토, 완료. 11/24 담당을 지혜로 바꿔 완료 처리(이슈 #173 코멘트). 가상 사진 사용 확인과 Rekognition 호출 증거를 구분하고, 조직 옵트아웃 제한은 유지 | [#173](https://github.com/aio-final-2team/FinalProject_2Team/issues/173), [#230](https://github.com/aio-final-2team/FinalProject_2Team/issues/230) |
| T23 | 담당자 확인대로 실제 완료 11/27 반영 | [#180](https://github.com/aio-final-2team/FinalProject_2Team/issues/180) |
| T26 · T30 · T73 | 완료. 알림 재시도·중복 방지, EC2 첫 배포와 자원 실측, AWS 준비 확인. 세 작업 모두 실제 수행은 태웅. T30은 실제 11/20~11/25(CPU 실측은 11/26, #381), T73은 11/17 | [#282](https://github.com/aio-final-2team/FinalProject_2Team/pull/282), [#286](https://github.com/aio-final-2team/FinalProject_2Team/pull/286), [#288](https://github.com/aio-final-2team/FinalProject_2Team/pull/288), [#381](https://github.com/aio-final-2team/FinalProject_2Team/pull/381), [#230](https://github.com/aio-final-2team/FinalProject_2Team/issues/230) |
| T55 | 설계·가드레일 구현과 차단 테스트 근거로 완료. 실제 완료 11/26(#358·#360·#373 병합일). 실제 모델 미검증 항목은 설계서에 남김 | [#212](https://github.com/aio-final-2team/FinalProject_2Team/issues/212), [#358](https://github.com/aio-final-2team/FinalProject_2Team/pull/358), [#360](https://github.com/aio-final-2team/FinalProject_2Team/pull/360), [#373](https://github.com/aio-final-2team/FinalProject_2Team/pull/373) |
| T12 · T21 · T28 · T37 · T45 · T49 · T53 · T57 · T62 | 진행. 화면·API 연결 증거는 있으나 각 이슈의 완료 기준 전체는 별도 확인 | [#318](https://github.com/aio-final-2team/FinalProject_2Team/pull/318), [#366](https://github.com/aio-final-2team/FinalProject_2Team/pull/366), [#382](https://github.com/aio-final-2team/FinalProject_2Team/pull/382), [#385](https://github.com/aio-final-2team/FinalProject_2Team/pull/385), [#398](https://github.com/aio-final-2team/FinalProject_2Team/pull/398) |
| T18 · T78 | 완료. T18 개발환경(실제 수행 태웅, 11/20~11/21), T78 필수 동의 화면(11/25~11/26) | [#277](https://github.com/aio-final-2team/FinalProject_2Team/pull/277), [#366](https://github.com/aio-final-2team/FinalProject_2Team/pull/366) |
| T22 · T38 | 진행. 멘토링 피드백, 알림장 검사 실측 증거를 각각 확인. 멘토링 산출물, 자기 성찰 결과서의 전체 기준은 별도 검증 | [#179](https://github.com/aio-final-2team/FinalProject_2Team/issues/179), [#389](https://github.com/aio-final-2team/FinalProject_2Team/pull/389), [#413](https://github.com/aio-final-2team/FinalProject_2Team/pull/413) |
| T32 · T36 | 진행. 알림장 가상 반 발송 및 문의 DB 검증을 재사용. T36은 지혜 담당이며 민원·상담·문의·알림장 배포 환경의 통합 검증 결과가 남음 | [#193](https://github.com/aio-final-2team/FinalProject_2Team/issues/193), [#323](https://github.com/aio-final-2team/FinalProject_2Team/pull/323), [#390](https://github.com/aio-final-2team/FinalProject_2Team/pull/390), [#397](https://github.com/aio-final-2team/FinalProject_2Team/pull/397), [#406](https://github.com/aio-final-2team/FinalProject_2Team/pull/406) |
| T70 | 진행. 준비 문서는 병합됐고 이슈는 닫혔으나 실제 비공개 트랙과 피드백 채널의 설정·결정은 확인 필요 | [#374](https://github.com/aio-final-2team/FinalProject_2Team/pull/374), [#386](https://github.com/aio-final-2team/FinalProject_2Team/pull/386), [Play 준비 문서](../Step5/play-beta/README.md) |

새 구조는 [#410](https://github.com/aio-final-2team/FinalProject_2Team/pull/410)으로 병합됐습니다. 알림장 문서·평가 일치 [#411](https://github.com/aio-final-2team/FinalProject_2Team/pull/411), 휴원일 검색 보완 [#412](https://github.com/aio-final-2team/FinalProject_2Team/pull/412), 도구 선택 실측 [#413](https://github.com/aio-final-2team/FinalProject_2Team/pull/413)도 이후 병합됐습니다(#411·#412 11/30, #413 12/01). #413의 페르소나 50문항은 T41의 팀 자체 30문항 결과로 집계하지 않았습니다.

### 2026-11-16 기준 반영

- 기획서·WBS에 필수·선택 범위와 선택 기능의 회귀 대응 조건을 정리했습니다.
- 당시 계획은 중간 발표 전 제공 VM 사용 후 AWS 이전이었습니다. 이 배포 결정은 2026-11-17에 변경되어, 최신 기준은 아래 날짜 항목을 따릅니다.
- 12/24 브라우저 웹 URL은 앱 설치 없이 실행하는 별도 제출물이며, Android 앱과 기능·서버를 재사용하도록 정리했습니다.
- 생성 모델 실제 호출 확인, AC-06 권한 시험과 AC-11 베타 피드백의 작업·증거 연결, STEP 1 마감·업로드·보완 날짜 구분을 반영했습니다.
- 원장 현황은 같은 React 앱의 역할별 화면으로 통합했습니다. 브라우저 웹과 Android가 코드와 API 서버를 공유하며 별도 대시보드 서비스는 배포하지 않습니다.

### 2026-11-17 추가 반영

- 배포는 첫 배포부터 AWS EC2를 기준으로 변경했습니다. AWS 접근이 늦으면 12/24 웹 URL에 제공 VM을 임시 대안으로 사용하고, 선택 사진 AI는 목업으로 시연합니다.
- 4차 결정 D24–D26을 기록했습니다. 선택 기능 착수는 12/9 한 번 판단하고, 담당자의 필수 작업이 제때 진행될 때 시작합니다. 보류는 T60 → T59 → T56 → T50 순서이며 동결 전 재개 여부를 판단합니다.
- D27에 따라 생성 모델은 `gpt-6-luna`로 유지합니다. T05 비교는 평가 세트별로 기록했습니다: BFCL 화면 결과 Luna 24/30·mini 21/30, 팀 공식 v0.3 Luna 21/30·mini 12/30, 자체 v0.5 각 19/30. 첨부 ZIP의 BFCL 요약은 화면 점수와 달라 두 결과를 구분해 보존하고 추가 대조 대상으로 표시했습니다.
- T50 계획 공수는 총 16시간(개발 0·검토 2·통합·시험 14)으로 확정했습니다. 해당 담당자의 역할이 개발이 아니기 때문입니다. T56은 8·4·4시간, T59와 T60은 각각 3·3·2시간으로 나눴습니다.

### 2026-11-18 추가 반영

- 1117 기획서·WBS의 Word·Excel·Markdown과 T05 BFCL 평가 증빙을 `develop`에 반영했습니다. [#237](https://github.com/aio-final-2team/FinalProject_2Team/pull/237) · [#239](https://github.com/aio-final-2team/FinalProject_2Team/pull/239)
- 1116 기획서·WBS에도 첫 배포부터 AWS EC2를 사용하는 기준과 배포 준비 작업을 반영했습니다. 1117 문서에는 GPT 모델 13개 반복 실측과 비용 비교를 추가했고, D27의 기본 모델은 `gpt-6-luna`로 유지했습니다. BFCL 화면 요약(24:21)과 ZIP 결과(21:21)는 서로 다른 실행의 `strict` 설정에서 나온 값임을 확인했습니다. [#244](https://github.com/aio-final-2team/FinalProject_2Team/pull/244)
- T04 업무 흐름과 권한 기준을 1117 기획서 Word·Markdown에 반영했습니다. WBS에는 담당 성주, 검토 지혜, 실제 시작 11/17, 실제 완료 11/18을 기록하고 상태와 간트를 완료로 갱신했습니다. [참고 #234](https://github.com/aio-final-2team/FinalProject_2Team/pull/234) · [문서 병합 #244](https://github.com/aio-final-2team/FinalProject_2Team/pull/244)
- 1117 WBS의 T06 요구사항에 AC-07을 추가했습니다. BFCL과 팀 자체 평가는 별도 분모로 채점하고, T05 반복 실측에 사용한 팀 v0.3과 #235의 v0.5 평가 자료를 구분해 기록했습니다. [참고 #235](https://github.com/aio-final-2team/FinalProject_2Team/pull/235) · [문서 병합 #244](https://github.com/aio-final-2team/FinalProject_2Team/pull/244)
- [피드백 안내](../Feedback/README.md)에 담당자별 메모 폴더와 `[문서]`·`[작업]` 항목의 처리 절차를 정리했습니다. [#240](https://github.com/aio-final-2team/FinalProject_2Team/pull/240) · [#241](https://github.com/aio-final-2team/FinalProject_2Team/pull/241) · [#243](https://github.com/aio-final-2team/FinalProject_2Team/pull/243)

- FB-001-5의 AWS 개발 기간 비용 추정(약 $133)과 실제 청구액 확인 방법을 기획서 §11에, 크레딧 초과 위험과 대응을 §10에 반영했습니다. WBS T66에는 개발 기간 추정치·실제 청구액·유치원 운영 월비용을 구분하는 기준을 추가했습니다. [원본 메모 PR #242](https://github.com/aio-final-2team/FinalProject_2Team/pull/242) · [통합 PR #259](https://github.com/aio-final-2team/FinalProject_2Team/pull/259) · [반영 메모](../Feedback/jihye/FB-001-5.md)

### 2026-11-24 추가 반영 (강사님 11/24 피드백 FB-020)

- 11/16·11/17 날짜 판 기획서·WBS 8개 파일을 [이전판/](이전판/)으로 옮기고, 기획서·WBS Markdown 머리의 원본 표시를 `기획서.docx`·`WBS.xlsx`로 고쳤습니다. 2차 검토 링크와 시연 기준 커밋을 보는 곳을 위 표에 적었습니다. [메모](../Feedback/jihye/FB-020-9.md)
- 기획서 1.3의 사진 전송 수치를 원문 문장에 맞춰 "모바일 사진 전송 강제·정량 압박 40.5%"로 다듬고, 문항 원문·조사 대상 확인 결과를 [T17 검증표 4.1](../Step3/T17_숫자_출처_검증표.md#41-사진-전송-수치의-원문-문장과-조사-대상-1124-fb-020-10)에 남겼습니다. [메모](../Feedback/jihye/FB-020-10.md)
- WBS T40 완료 기준에 시장 규모 슬라이드의 집계 범위(유치원+어린이집) 표기를 넣었습니다. 기획서 1.3에는 범위가 이미 적혀 있습니다. [메모](../Feedback/jihye/FB-020-11.md)

### 2026-11-24 문서 통합 (팀원 메모·결정·WBS 상태)

- WBS 상태를 닫힌 T 이슈와 맞췄습니다. PR 머지로 이슈가 닫힌 13개(T06·T09·T13·T14·T15·T19·T20·T25·T29·T33·T34·T47·T52)를 완료로 바꾸고, 실제 시작·완료일은 이슈를 닫은 PR의 첫 커밋·머지일(한국 시각)로 적었습니다. Projects 보드에서 닫혀 PR 근거가 없던 18개 가운데 담당자가 #346 코멘트로 답한 12개(태웅 T24·T27·T31·T35·T39·T46·T48·T54·T66·T74, 영민 T11·T43)도 답에 적힌 날짜·근거대로 완료로 바꿨습니다. 남은 6개(T05·T08·T18·T26·T30·T73)는 담당자 확인 뒤 반영합니다.
- T23(인터뷰)·T55(보안 가드레일)를 진행으로 바꿨습니다. T32는 일정(11/30~12/02)을 그대로 두고, 알림장 핵심 기능은 11/27까지 develop에 넣고 시연은 12/08 중간 발표에서 하며 팀 서버 리허설은 시연 전날까지 끝낸다는 내용을 완료 기준에 적었습니다(#320, #343). T22 마감은 11/30으로 바꾸고 11/28 오프라인 멘토링 확정을 적었습니다.
- '11/27 알림장 시연' 표현을 고쳤습니다(#343). 11/27은 시연 날이 아니라 T25 설계서 마감이고, 시연은 12/08 중간 발표에서 합니다. 이 README의 '시연 코드 기준 커밋' 설명과 [FB-020-9](../Feedback/jihye/FB-020-9.md)의 T32 문장을 #343 메모대로 바꿨습니다.
- 간트 시트의 상태 칸과 WBS.md 간트를 작업 계획표와 맞췄습니다(T01·T02·T03·T73처럼 예전 값이 남아 있던 줄 포함).
- 기획서에 팀원 메모를 반영했습니다. [FB-018-4](../Feedback/youngmin/FB-018-4.md): 1.2 박담임 문단 끝 시연 데이터 문장, 11장 '알림장 시연 반' 행. [FB-015-5](../Feedback/inhye/FB-015-5.md): §11.1 Luna 권한 밖 오답 문단 끝(p3 재측정, D29). 메모의 나머지 항목은 이미 반영되어 있었습니다.
- 결정 기록에 D31 문의 끝 상태(답변 도착에서 멈춤, 11/24 팀 결정, #323·#338)와 D32 민원 일반 검사 루프(기획서 2.3 민원 흐름, T47 v0.6, #325)를 더했습니다. T04 5.2에도 문의 끝 상태를 [제안]으로 적었습니다.

### 2026-11-26 문서 통합 (이미 구현된 내용·결정)

- 기획서에 [#340 메모](../Feedback/taewoong/1124-1_구현반영.md)(11/24 develop에 이미 구현된 내용)를 반영했습니다. 2.1 서비스가 할 수 없는 질문 안내와 결정 기록 D33(11/24 팀 결정, #331·#358), 2.4 '담당 선생님 배정 중'(강사님 2차 의견 API 2, #332), 6절 검사 AI 확인 항목 9종(`return_limit`), FR-05·FR-10·FR-12·FR-16 수용 기준입니다.
- 11/24에는 #332(API·DB 2차 의견)를 기획서에 넣지 않기로 했지만, '담당 선생님 배정 중'은 학부모 화면 표시라 2.4에 이 한 줄만 넣었습니다.
- 기획서에 [#341 메모](../Feedback/taewoong/1124-2_사진확인_동의.md)(사진 확인·가입 동의)를 반영하고 결정 기록 D34(11/26)를 더했습니다. 6절 사진 AI의 사람 확인 기준, FR-22·FR-23, NFR-02 가입 필수 동의 6항목(지금 시연 앱은 첫 로그인 직후 '필수 동의 화면', ③ AI 처리 동의에 G-5 가리기 범위), NFR-11, 10절 위험입니다.
- FR-05에 상담 요청 글의 희망 시간을 첫 후보부터 반영하는 것(#364), FR-09에 카드의 아이·보호자 이름과 바로 안내한 요청 모아 보기(#365)를 더했습니다.
- WBS에 #341 메모의 새 작업 3개를 더했습니다. T78 필수 동의 화면(가입·첫 로그인)·설정의 동의 내역 보기(성주, 진행, #366), T79 동의 저장·조회 API(태웅, 11/25 완료, #350), T80 탈퇴 시 글·사진·얼굴 특징정보 삭제(태웅, 할일)입니다. T78·T80 날짜는 12/18로 두고 T42(12/9)에서 확정합니다. 완료는 32건이 되었고, 엑셀 '마일스톤·산출물' 시트의 담당별 작업 수·완료 수와 기획서 12장 요구사항 연결 표(FR-23·NFR-02·NFR-11)도 맞췄습니다.

## 문서 갱신 기준

Word와 Excel 원본을 기준으로 관리합니다. Markdown은 각각 DOCX·XLSX에서 생성한 UTF-8 열람용 사본이며, 원본을 수정하면 Markdown도 함께 갱신합니다. 날짜가 있는 핵심 반영 내용은 당시 결정과 최신 결정을 구분해 기록합니다.
