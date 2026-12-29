## AI 답을 거르는 곳 (마무리 판)

| 곳 | 무엇을 보나 | 지시문이 바라는 것 | 부딪히나 | 걸리면 |
| --- | --- | --- | --- | --- |
| correction_text 쓰기 꼴 | text가 1~1000자 글인지 | text 하나인 JSON | 아니 | wrong_cells를 붙여 한 번 더, 또 틀리거나 무응답·전송 실패면 이름과 앞뒤 값을 채운 문장 |
| correction_text 원문 | 이름·뒤 값이 그대로 있는지, 이름 밖 숫자가 앞뒤 값 안에 있는지 | 이름과 앞뒤 값으로 바로잡기, 새 값 발명 안 함 | 아니. 이름·의미 비교가 아닌 그대로 옮긴 값과 숫자 대조 | AI 글 대신 입력값만 채운 문장. source 전환을 stats에 남김 |
| correction_text 뜻 확인 | 답 검사 JSON의 answer가 bool true인지 | 뒤 값이 맞다는 뜻인지 예·아니요 | 아니 | false·null·꼴 오류·장애면 입력값 문장, 검사 재시도 없음 |
| 정정 AI 입구 | 명부 이름과 연락처 형식 | 정정 내용만 쓰기 | 아니 | name·before·after·checker text·wrong_cells를 mask_nested와 About(names)의 Door로 가림. quote 원문은 전송하지 않음. 모델 답의 이름은 되돌린 뒤 원문 검사 |
| 정정 대상 enqueue | choice·resolved_at, 이전 lost 상태와 공개 범위 | 사람 선택 뒤 이미 보인 진 값만 바로잡기 | AI 의미를 다시 판단하지 않음 | both·미선택·노출 전 값은 배정 없음. 선택 기록과 공개 자료는 보존 |
| calendar.confirm | confirmed였던 (date,end_date,closed)가 바뀌었는지 | 바꾼 날에 대한 사람 확인 | AI 의미를 다시 판단하지 않음 | 바뀌면 event_read를 가리키는 choice=new 기록과 반별 공유 정정. 그대로 재전송하면 새 정정 없음 |
| menu_check 표식 | 날짜·끼니·풀이·그 밖 실패를 구조 칸에 기록 | AI 입력·지시문 변화 없음 | 아니 | 원래 reason과 unread 그대로, failures만 더함. 이유 문구를 읽어 가르지 않음 |
| menu_book 할 일 | marker이고 failures가 정확히 [date]이고 event_read=done인지 | 날짜 꼴의 나머지는 일정 읽기가 답함 | 아니 | 이 조건만 할 일에서 제외. 옛 표식·failed·open·끼니·풀이 실패는 그대로 사람에게 |
| maintenance.retire | event_read와 doc_compare 둘 다 done인지, 새 공유 정정인지 | 이관 완료 뒤 옛 점검만 닫기 | AI 의미를 다시 판단하지 않음 | 미완료·새 정정은 유지. apply 전에는 수정 없음. 원장 현황과 읽기 전용 옛 검토 유지 |
| 일정 답 재료 | 열 수 있는 조각과 원문 줄·장부 status | 확인 중인 값은 단정하지 않고, 고른 날만 읽기 | 아니 | open_lines 그대로 전달. replaced는 장부에서 빼고 다른 정상 일정은 유지 |

이름이나 낱말로 행사 뜻을 다시 판단하는 곳은 더하지 않았어. 새 read·정정·답 51개 두 판의 가짜 AI 연결 오류는 0이고 raw 답을 저장했어. 실제 AI·실제 자료 세 장 재기·기존 실제 AI 답 재생은 이번 권한에 없어서 하지 않았어. 실제 AI 수치를 만들지 않았고 총괄 재기 전 상태야.
