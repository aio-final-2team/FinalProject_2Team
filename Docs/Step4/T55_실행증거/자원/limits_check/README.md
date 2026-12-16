# [TEST] 시험 스택 준비와 새 DB 첫 기동 기록

[최종 한도 시험](../limits_check_media/README.md)은 리눅스에서 Python 3과 `requests`, Docker Compose 2.24.4 이상, cgroup v2를 쓴다. 로컬 모델은 `~/.cache/huggingface/hub/models--BAAI--bge-m3`에 준비한다. 측정에 쓴 모델 버전은 `5617a9f61b028005a4858fdac845db406aefb181`이다.

## 이미지 준비

저장소 루트에서 아래 두 이미지를 빌드한다. api·worker·worker-media·beat는 같은 이미지를 쓴다. 웹 포트는 열지 않는다.

```sh
docker build -t yc-res-limits:local -f apps/api/Dockerfile --build-arg INSTALL_EMBEDDING=1 --build-arg INSTALL_PHOTO_AI=1 .
docker build -t yc-res-limits-web:local --build-arg VITE_API_BASE_URL=https://3-34-13-40.sslip.io --build-arg VITE_OPTIONAL_FEATURES=true --build-arg VITE_DEMO_ACCOUNTS=true apps/web
```

[시험 스택](stack.py)은 `yc-res-limits` 이름을 사용 중이면 시작하지 않는다. API와 대역만 루프백 25821·25822에서 받는다. 인증값은 실행마다 만들고 모델 호출은 `OPENAI_BASE_URL=http://fixture:8080/v1`로 보낸다.

시드 작업은 2 CPU로 빈 DB에 문서 벡터와 승인 답변을 넣고 `PostgresSaver.setup()`으로 체크포인트 표를 만든다. 시드 작업은 측정에서 제외한다. 두 조건의 `qa_vectors`에서 QA tw 벡터 126건의 해시가 일치했다. 시험용 API의 상태 점검 유예는 180초다.

## 첫 기동에서 확인한 범위

체크포인트 표를 준비하지 않은 [별도 비교군](cold.json)은 16건 모두 검토 대기가 됐지만 [초안 검사를 통과한 건 13건](cold-cards.jsonl)이었다. 첫 동시 요청에서 [표 생성·버전 기록 중복 오류 3건](cold-db.txt)이 났고 3건은 `ai_failed`로 초안 없이 넘어갔다. API·worker 로그의 ERROR·Traceback은 모두 0줄이었다. 그래서 본 비교에서는 검토 대기와 초안 검사 통과를 따로 센다.

빈 DB부터 API 자체가 벡터를 만드는 경우는 별도다. 이 환경에서 메모리 한도가 없는 API도 12번 연속 준비 상태 확인에 실패했다. 그때까지 cgroup 메모리 최고치는 2,173,329,408바이트였고 OOMKilled는 false였다. 문서 벡터가 있어도 승인 답변 30개를 새로 계산하는 조건에서 준비 시간 초과가 있었다. 이 비교로 빈 DB의 첫 기동이나 전체 재색인을 보장할 수 없다.
