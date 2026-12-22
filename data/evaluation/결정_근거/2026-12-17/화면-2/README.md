코드에는 역할별 주소와 받은함 여섯 분류가 있지만, 이 구성을 고른 이유와 실제 작업 효율은 확인하지 못했어요. A ad2958df의 화면 코드를 기준으로 목록을 채웠고 나머지는 성주가 확인해야 해요. [주소 목록](routes.md) · [원본](results.json)

~~~mermaid
flowchart LR
  entry["로그인·가입"] --> consent["필수 동의 확인"]
  consent --> teacher["담임 홈·알림장·받은함"]
  consent --> director["원장 현황·받은함·원 소식"]
  consent --> parent["보호자 홈·사진·요청"]
  teacher --> inbox["확인·판단·배정·보류·진행·완료"]
  director --> inbox
  parent --> request["요청 작성·상세·상담"]
  teacher --> optional["사진 기능 설정 확인"]
  parent --> bus["버스 기능 설정 확인"]
  reason["구성 이유·작업 효율 확인"] --> owner["성주 확인"]
~~~

| 역할·구분 | 코드에서 확인되는 화면과 메뉴 | 확인 범위·제한 | 근거 |
| --- | --- | --- | --- |
| 공통 | 로그인, 가입 시작·원장 가입·초대 참여, 외부 로그인 연결, 필수 동의·동의 내역, 내 계정 | 로그인하지 않으면 로그인으로, 역할이 맞지 않으면 접근 거절 안내로, 필수 동의가 끝나지 않으면 동의 화면으로 보내요. 서버 권한 검사는 별도예요. | A apps/web/src/app/router.tsx:49-69 · apps/web/src/features/common/Guard.tsx:7-21 |
| 담임 | 주 메뉴는 홈·알림장·받은함이에요. 주소에는 일일 기록·알림·사진·아이별 알림장·원 자료·돌봄·소식·기억·일정·바쁜 시간·문서 문의·알림 설정·반 동의·가입 요청·초대·받은함 상세도 있어요. | 주소 22개에는 사진 조건부 화면과 준비 안내가 포함돼요. 모든 주소가 주 메뉴의 탭은 아니에요. | A apps/web/src/app/router.tsx:71-104 · apps/web/src/layouts/StaffLayout.tsx:29-35 · [전체 주소](routes.md) |
| 원장 | 주 메뉴는 현황·받은함·원 소식이에요. 주소에는 돌봄·알림·기억·반 동의·가입 요청·초대·기관 설정·받은함 상세도 있어요. | 주소는 12개예요. 미배정·대기·기한 지남·오늘 닫은 카드 수를 누르면 받은함으로 가요. | A apps/web/src/app/router.tsx:106-129 · apps/web/src/layouts/StaffLayout.tsx:36-40 · apps/web/src/features/director/OverviewPage.tsx:23-29 |
| 보호자 | 주 메뉴는 홈·사진·요청이에요. 별도 요청 작성 입구가 있어요. 주소에는 알림·기억·피드·앨범 이동·요청 목록/작성/상세·상담·버스가 있어요. | 주소 10개에는 앨범 이동과 버스 조건부 화면이 포함돼요. 상담은 상담 요청을 모아 보여 주고 새 상담 요청 및 상세로 연결해요. | A apps/web/src/app/router.tsx:130-150 · apps/web/src/layouts/ParentLayout.tsx:15-19,43-49,64 · apps/web/src/features/parent/ParentFeaturePages.tsx:99-124 |
| 받은함 | 확인 필요·판단 필요·미배정·보류·진행 중·완료의 여섯 상태 분류예요. 요청 종류는 전체·민원·상담·문의와 조건부 규칙 제안으로 좁혀요. | 상태 필터와 종류 필터는 다른 축이에요. 여섯 분류가 카드 종류 여섯 개라는 뜻은 아니에요. | A apps/web/src/domain/status.ts:64-72 · apps/web/src/features/inbox/InboxPage.tsx:92-104,128-151 |
| 넓은 화면·좁은 화면 | 교직원은 넓을 때 왼쪽 메뉴, 좁을 때 아래 탭을 써요. 보호자도 같은 방향으로 메뉴를 배치해요. 받은함은 1024px 이상에서 목록과 상세를 나란히 놓고 좁을 때 상세 이동을 써요. | 코드의 배치 조건을 읽었어요. 실제 크기별 렌더링·접근성·작업 성공은 확인하지 않았어요. | A apps/web/src/layouts/StaffLayout.tsx:14-16,47-48 · apps/web/src/layouts/ParentLayout.tsx:21-22,64 · apps/web/src/features/inbox/InboxPage.tsx:87-90,112-113 |
| 선택 기능·준비 안내 | VITE_OPTIONAL_FEATURES가 문자열 false이면 담임 사진 주소는 알림장으로, 보호자 버스 주소는 홈으로 보내요. /teacher/soon/:key의 사진 항목은 준비 안내예요. | 선택 기능의 기본값은 켜짐이에요. 실제 배포 설정은 확인하지 않았어요. 준비 안내 주소와 실제 사진 주소를 같은 기능 상태로 세지 않아요. | A apps/web/src/config/features.ts:1-2 · apps/web/src/app/router.tsx:85,87,149 · apps/web/src/features/teacher/SoonPage.tsx:5-19 |

**근거** · 주소 선언은 공통 11·담임 22·원장 12·보호자 10으로 모두 55개예요. 공통에는 시작 주소 이동과 없는 주소 안내가 포함되고, 세 역할의 묶음 경로와 기본 주소 이동은 세지 않았어요. 선언된 주소 55개가 서로 다른 완성 화면 55개나 사용 가능한 업무 55개라는 뜻은 아니에요. 각 화면의 가져오기 대상 파일이 고정된 판에 있는지도 대조했어요. [주소별 분류·줄 번호](routes.md) · [원본과 파일 해시](results.json)

<details>
<summary>성주가 확인할 칸과 열린 변경의 범위</summary>

| 확인할 것 | 이번에 채운 것 | 남은 일·담당 | 근거 |
| --- | --- | --- | --- |
| 역할별 화면 구성 이유 | 역할 제한·메뉴·주소·받은함 상태 분류를 코드로 확인했어요. | 못 함 · 이 목록만으로 구성 선택의 이유나 다른 안과의 비교를 알 수 없어요. 성주가 결정 날짜·검토한 다른 안·선택 이유를 남겨야 해요. | A apps/web/src/features/common/Guard.tsx:7-21 · apps/web/src/layouts/StaffLayout.tsx:29-40 · apps/web/src/layouts/ParentLayout.tsx:15-19 |
| 실제 작업 효율 | 코드 목록과 화면 조건을 정리했어요. | 못 함 · 역할별 자주 하는 일 10개를 실제 화면에서 완료하는 누름 수·시간·실패 원인은 재지 않았어요. 성주가 작업·시작/종료·창 크기·성공 조건을 고정해 기록해야 해요. | 화면-2 보강 계획 · [측정하지 않은 범위](results.json) |
| 아직 합쳐지지 않은 화면 | #513의 내용·상태·대상 커밋을 읽었어요. 2026-12-17 확인 때 열려 있었고 원본 알림장 날짜 강조와 지난 날짜 원본 열기가 내용이에요. | 성주가 이 변경이 합쳐진 뒤 질문 등록→교사 답변→보호자 수신과 지난 날짜 원본 열기를 확인해야 해요. 해당 변경 본문도 실계정 전체 흐름은 미확인으로 적었어요. | [#513](https://github.com/aio-final-2team/FinalProject_2Team/pull/513) · [읽은 변경 정보](pr513.json) |
| A판에 있는 원본 연결 | 받은함 상세는 원본 날짜를 표시하지만 알림장 보기 연결은 당일일 때만 보여요. | #513의 지난 날짜 연결을 현재 A판 기능이라고 적지 않았어요. 미제출 화면이나 다른 미병합 변경 전체는 이번 목록의 확인 범위 밖이에요. | A apps/web/src/features/inbox/CardDetail.tsx:194-198 · [#513](https://github.com/aio-final-2team/FinalProject_2Team/pull/513) |
| 문서와 코드의 차이 | 화면 지도는 종류 필터 조합과 원장 현황 전용 주소를 후속 범위로 적지만, A판 코드에는 종류 필터와 /director/overview가 있어요. | [발견] 성주가 화면 지도와 실제 통합 기준 판을 맞춰야 해요. | A Docs/Step2/유치온_T12_화면지도.md:25-28 · apps/web/src/features/inbox/InboxPage.tsx:104,142-151 · apps/web/src/app/router.tsx:116 |

전체 화면 구성을 선택한 사람 결정이나 작업 효율 측정은 확보하지 못했으므로 장부 강도는 ‘판단만’으로 유지해요. 확인 가능한 코드 목록으로 기존 빈 설명을 채우고 성주가 할 일을 명시했어요. ledger/rows/화면-2.json · 위 남은 일 표

재현은 고정된 판의 파일을 읽는 명령이에요. 브라우저·DB·모델 호출을 실행하지 않아요. 주소 목록의 현재 화면 조건을 바꾸지 않아요. [대조 코드](audit.py)

~~~bash
python3 ledger/evidence/화면-2/audit.py --repo "$PRODUCT_REPO" --revision ad2958df --output "$EVIDENCE_OUT"
~~~

</details>
