# apps/api/app/modules/notifications

서비스 내 알림, 제한 재시도, 요청 ID 기반 중복 방지를 둡니다.

원 소식은 올리는 사람이 `notify`로 알림을 골라요(생략 false). `org_post`는 `feed_post`를 열고 앱 안에는 글 첫 줄을 보여요. 기존 enqueue·deliver_after·dedupe를 쓰고, 폰 잠금 화면에는 고정 제목·안내문만 보내요. 삭제·숨김 시 미발송 알림을 거둬요.
