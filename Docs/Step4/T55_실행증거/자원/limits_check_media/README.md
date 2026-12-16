# [TEST] 2·3차 시험 스택 재현 (#528)

앱 기준은 `e7419661`이다. 2차 설정과 스크립트는 `ce84dbb5`(worker 1,792MiB), 3차는 현재 브랜치(2,560MiB) 기준이다. Python 3과 `requests`, Docker Compose, 로컬 bge-m3 캐시와 [1차의 빌드 명령](../limits_check/README.md)을 쓴다. 같은 출력 이름으로 실행하면 이 폴더의 해당 JSON을 덮어쓴다.

## 3차 적용군 2,560MiB

```sh
YC_OUTPUT_NAME=limited-2560 YC_PAUSE_BEAT=1 python3 Docs/Step4/T55_실행증거/자원/limits_check/stack.py limited
```

[측정 원본](limited-2560.json)의 미디어 구간에서만 beat를 멈춘다. `YC_OUTPUT_NAME`을 지정하면 [별도 기록](limited-2560-cgroup.json)에 미디어 종료 후의 누적 cgroup 값과 스택 기동 전·정리 후 호스트의 `free -m` 출력도 남는다.

## 공통 조건

- [스택](../limits_check/stack.py)은 `yc-res-limits` 프로젝트 하나만 쓴다. 비교군은 api·worker·worker-media에 각각 CPU 2개만 제한한다. 적용군은 [서버 설정](../../../../../infra/team-server/compose.server.yaml)을 읽는다. 두 조건 모두 문의는 4스레드, 미디어는 1스레드다.
- 먼저 [문의](../load.py) 16건을 동시에 보낸다. 최상위 `requests`와 `samples`가 이 구간이다. 이어서 [미디어](media.py) 부하를 넣는다. `media.samples`도 부하 10초 전부터 완료 후 30초까지 매초 컨테이너별 [CPU %, MiB]를 기록한다. 두 구간의 시간 원점은 각각 문의 전송과 반 사진 업로드 시작이다.
- [#528 표본](../../../../../data/evaluation/photos/2026-12-14_동시_업로드/measure.py)과 해시가 같은 가상 사진 20장을 한 요청으로 올린다. InsightFace로 분석한 후 해당 20장의 상태와 얼굴 행 수를 센다. `photos_done_s`는 업로드와 DB 상태 확인을 포함한다.
- 성장 영상은 공개 전인 반 사진과 별개로, QA tw에서 사진 태그가 가장 많은 아이의 기존 가상 앨범을 쓴다. `sources`는 실제 입력 장수다. 기본 길이로 ffmpeg 인코딩 후 파일의 MP4 헤더와 바이트 수를 대조한다. `video_done_s - video_queued_s`는 접수 응답부터 완료 확인까지의 초다.
- `media.tasks_since_boot`는 기동 이후 각 Celery 작업의 성공 로그 수다. `cgroup`은 기동 직후·문의 종료·미디어 종료 시점까지 누적한 최고 바이트와 OOM 횟수다. 파일 캐시와 표본 사이 순간 사용량이 포함될 수 있다. `cleanup`은 종료 뒤 남은 컨테이너·볼륨·네트워크 수다.

## 2차 예약 작업과 메모리 확인

- 비교군과 적용군은 예약 작업(beat)을 켠다. [적용군](limited.json)의 문의 구간은 16건·대역 64회다. 미디어 구간에는 worker에서 문의 54건과 대역 216회가 더 관측됐다. beat 기동 300초 뒤의 [누락 카드 점검](../../../../../apps/api/app/worker.py)과 겹친다. worker-media는 사진과 영상만 처리했다.
- [추가 확인](limited-isolated.json)은 같은 캐시를 지우기 전에 아래 명령으로 실행한다. 미디어 표본 수집 중에만 로컬 beat를 일시 정지한다. 매번 새 DB·새 일꾼으로 시작한다.

```sh
YC_PAUSE_BEAT=1 python3 Docs/Step4/T55_실행증거/자원/limits_check/stack.py limited
```

- [적용군](limited-cgroup.json)과 [추가 확인](limited-isolated-cgroup.json)의 별도 기록은 미디어 구간 초반 각 컨테이너의 `/sys/fs/cgroup`에서 직접 읽은 값이다. `memory.swap.peak`는 해당 시각까지 누적한 바이트다. `memory.events`의 `max`는 한도 초과 직전의 메모리 할당 이벤트 수다. 문의 구간이 끝났을 때 이미 각각 1,353건과 1,758건이었다. 두 번 모두 OOM 종료는 없었지만 스왑이 없는 환경은 검증하지 않았다.
