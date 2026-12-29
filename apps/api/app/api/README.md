# apps/api/app/api

HTTP 라우터와 요청·응답 모델을 둡니다. 입출력 기준은 contracts/openapi.yaml과 맞춥니다.

원 소식은 올리는 사람이 `notify`로 알림을 골라요(생략 false). `org_post`는 `feed_post`를 열고 앱 안에는 글 첫 줄을 보여요. 기존 enqueue·deliver_after·dedupe를 쓰고, 폰 잠금 화면에는 고정 제목·안내문만 보내요. 삭제·숨김 시 미발송 알림을 거둬요.
