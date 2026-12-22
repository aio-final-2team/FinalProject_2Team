# [TEST] 문의와 사진·영상 한도 시험 (#528)

앱 기준은 `e7419661`이다. [이미지와 모델을 준비](../limits_check/README.md)한 뒤 저장소 루트에서 아래 명령을 한 번 실행한다. [서버 설정](../../../../../infra/team-server/compose.server.yaml)의 메모리 한도는 api 2,304MiB, worker 2,560MiB, worker-media 2,304MiB다.

```sh
YC_PAUSE_BEAT=1 YC_OUTPUT_NAME=limited python3 Docs/Step4/T55_실행증거/자원/limits_check/stack.py limited
```

문의 처리 중에는 예약 점검(beat)을 켠다. 미디어 구간에는 시드 문의가 다시 전송되지 않도록 점검을 멈추고 측정 직후 재개한다.

위 명령은 [측정 원본](limited.json)과 [미디어 종료 후 cgroup 기록](limited-cgroup.json)을 덮어쓴다. `YC_OUTPUT_NAME`을 지정하면 기본 결과 외에 `memory.swap.peak`와 스택 기동 전·정리 후 호스트의 `free -m` 출력도 남는다. `memory.events`의 `max`는 메모리 할당이 한도를 넘으려 한 횟수다.

## 공통 조건

- [스택](../limits_check/stack.py)은 `yc-res-limits` 프로젝트 하나만 쓴다. [비교군](control.json)은 [비교 설정](../limits_check/control.yaml)으로 api·worker·worker-media에 각각 CPU 2개만 제한한다. 적용군은 [서버 설정](../../../../../infra/team-server/compose.server.yaml)을 읽는다. 두 조건 모두 문의는 4스레드, 미디어는 1스레드다.
- 먼저 [문의](../load.py) 16건을 동시에 보낸다. 최상위 `requests`와 `samples`가 이 구간이다. 이어서 [미디어](media.py) 부하를 넣는다. `media.samples`도 부하 10초 전부터 완료 후 30초까지 매초 컨테이너별 [CPU %, MiB]를 기록한다. 두 구간의 시간 원점은 각각 문의 전송과 반 사진 업로드 시작이다.
- [#528 표본](../../../../../data/evaluation/photos/2026-12-14_동시_업로드/measure.py)과 해시가 같은 가상 사진 20장을 한 요청으로 올린다. InsightFace로 분석한 후 해당 20장의 상태와 얼굴 행 수를 센다. `photos_done_s`는 업로드와 DB 상태 확인을 포함한다.
- 성장 영상은 공개 전인 반 사진과 별개로, QA tw에서 사진 태그가 가장 많은 아이의 기존 가상 앨범을 쓴다. `sources`는 실제 입력 장수다. 기본 길이로 ffmpeg 인코딩 후 파일의 MP4 헤더와 바이트 수를 대조한다. `video_done_s - video_queued_s`는 접수 응답부터 완료 확인까지의 초다.
- `media.tasks_since_boot`는 기동 이후 각 Celery 작업의 성공 로그 수다. `cgroup`은 기동 직후·문의 종료·미디어 종료 시점까지 누적한 최고 바이트와 OOM 횟수다. 파일 캐시와 표본 사이 순간 사용량이 포함될 수 있다. `cleanup`은 종료 뒤 남은 컨테이너·볼륨·네트워크 수다.
