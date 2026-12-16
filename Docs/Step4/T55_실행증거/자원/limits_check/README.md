# [TEST] 1차 시험 스택 재현 (공용 worker)

이 표본의 스크립트와 설정은 커밋 `242bf361` 기준이다. 현재 브랜치의 같은 명령은 [2차 분리 시험](../limits_check_media/README.md)을 실행한다.

팀 서버의 실행 이미지 이력과 Compose 빌드 인자에서 `INSTALL_EMBEDDING=1`, `INSTALL_PHOTO_AI=1`을 확인했다. API·worker·beat는 같은 이미지다. web의 빌드 인자도 맞췄고 웹 포트는 열지 않는다. 요청 처리는 그래프 방식, worker는 서버와 같은 threads 4개다.

리눅스에서 Docker Compose 2.24.4 이상과 cgroup v2를 쓴다. `~/.cache/huggingface/hub/models--BAAI--bge-m3`에 모델을 준비해 둔다. 시험에는 캐시의 `refs/main`이 가리키는 `5617a9f61b028005a4858fdac845db406aefb181`을 읽기 전용으로 썼다. 저장소 루트에서 아래 순서로 실행하면 두 JSON을 새 결과로 바꾼다.

```sh
docker build -t yc-res-limits:local -f apps/api/Dockerfile --build-arg INSTALL_EMBEDDING=1 --build-arg INSTALL_PHOTO_AI=1 .
docker build -t yc-res-limits-web:local --build-arg VITE_API_BASE_URL=https://3-34-13-40.sslip.io --build-arg VITE_OPTIONAL_FEATURES=true --build-arg VITE_DEMO_ACCOUNTS=true apps/web
export YC_VECTOR_CACHE="$(mktemp -d)/vectors"
python3 Docs/Step4/T55_실행증거/자원/limits_check/stack.py control
python3 Docs/Step4/T55_실행증거/자원/limits_check/stack.py limited
rm "$YC_VECTOR_CACHE" && rmdir "$(dirname "$YC_VECTOR_CACHE")"
unset YC_VECTOR_CACHE
```

- `yc-res-limits` 이름을 사용 중이면 시작하지 않는다. API와 대역만 루프백 25821·25822에서 받는다. 인증값은 실행마다 만든다. 모델 호출은 `OPENAI_BASE_URL=http://fixture:8080/v1`로 보낸다.
- 두 경우 모두 먼저 2 CPU의 일회성 작업으로 빈 DB에 문서 벡터와 승인 답변을 포함한 시드를 넣는다. 팀 서버와 같이 체크포인트 표가 준비된 상태를 만들기 위해 시드 작업에서 `PostgresSaver.setup()`을 한 번 실행한다. 시드 작업은 비교 대상에서 제외한다. 시험용 API의 상태 점검 유예는 양쪽 모두 180초다. 새 API·worker를 띄우고 준비 상태가 되면 `load.py --local`을 실행한다.
- 캐시 경로에 파일이 없으면 가상 문서의 본문 해시와 벡터를 저장한다. 파일이 있으면 같은 본문에 벡터를 복사한다. 이번 두 군 모두 아래 별도 시험에서 계산한 벡터를 복사했다. `qa_vectors`에서 QA tw 126건과 정렬한 내용의 해시가 같은지 확인한다.
- 비교군은 [control.yaml](control.yaml)로 API·worker의 메모리 한도를 지우고 각각 2 CPU를 둔다. 적용군은 [서버 설정](../../../../../infra/team-server/compose.server.yaml)의 한도를 그대로 쓴다. 나머지는 양쪽 모두 db 1 CPU, redis·beat·web·fixture 각 0.5 CPU다.
- `cgroup.boot`와 `cgroup.end`는 기동부터 누적한 메모리 최고치(바이트)와 OOM 횟수 등이다. 파일 캐시를 포함하므로 Docker 표본과 다르다. `cleanup`은 종료 뒤 프로젝트 라벨로 다시 센 컨테이너·볼륨·네트워크 수다.

## 첫 기동에서 확인한 범위

체크포인트 표를 준비하지 않은 [별도 비교군](cold.json)은 16건 모두 검토 대기가 됐지만 [초안 검사를 통과한 건 13건](cold-cards.jsonl)이었다. 첫 동시 요청에서 [표 생성·버전 기록 중복 오류 3건](cold-db.txt)이 났고 3건은 `ai_failed`로 초안 없이 넘어갔다. API·worker 로그의 ERROR·Traceback은 모두 0줄이었다. 그래서 본 비교에서는 검토 대기와 초안 검사 통과를 따로 센다.

빈 DB부터 API 자체가 벡터를 만드는 경우는 별도다. 이 환경에서 메모리 한도가 없는 API도 12번 연속 준비 상태 확인에 실패했다. 그때까지 cgroup 메모리 최고치는 2,173,329,408바이트였고 OOMKilled는 false였다. 문서 벡터가 있어도 승인 답변 30개를 새로 계산하는 조건에서 준비 시간 초과가 있었다. 이 비교로 빈 DB의 첫 기동이나 전체 재색인을 보장할 수 없다.
