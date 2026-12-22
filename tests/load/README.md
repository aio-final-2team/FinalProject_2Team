# #560 로컬 부하 시나리오

`python -m pip install locust==2.48.0` 후 시드 계정과 ID를 **셸 환경 변수**로 설정합니다. 비밀번호를 파일이나 명령 기록에 남기지 않습니다.

필수: `LOAD_PARENT_LOGIN`, `LOAD_PARENT_PASSWORD`, `LOAD_TEACHER_LOGIN`, `LOAD_TEACHER_PASSWORD`, `LOAD_DIRECTOR_LOGIN`, `LOAD_DIRECTOR_PASSWORD`, `LOAD_CLASSROOM_ID`. 쓰기 시험에는 `LOAD_CHILD_ID`도 필요합니다. 서버 주소는 `--host http://127.0.0.1:8000`으로 지정합니다.

단계 실행 예시(각 1분): `for users in 10 50 100 200; do locust -f tests/load/locustfile.py --headless --host http://127.0.0.1:8000 -u "$users" -r 10 -t 1m; done`. 지금 하는 연기 시험은 첫 단계인 10명·1분만 실행합니다. 이 결과는 기준선이 아닙니다.

가상 시드의 세 반은 16+20+22명이고 각 반에 교사 2명, 원장 1명입니다(`data/fixtures/make_fixtures.py`). 58:6:1을 역할 가중치로 사용했습니다. 한 시드 계정을 역할별 여러 가상 사용자가 공유하므로 실제 사용자 간 세션 분리 부하는 재현하지 못합니다.

쓰기는 기본 꺼짐입니다. `LOAD_ALLOW_WRITES=1`은 요청 제출·초안을 켭니다. **실제 모델 호출이 없는 로컬 환경임을 확인한 뒤에만** 켜세요. 기본 연기 시험은 읽기 전용이라 외부 모델 호출 경로에 들어가지 않습니다. 고정 비교 이름은 `반 명단`, `알림장 목록`, `받은함`입니다.
