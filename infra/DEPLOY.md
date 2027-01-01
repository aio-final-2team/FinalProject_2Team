# 유치온 배포 가이드

> 팀 서버는 이 문서대로 돌고 있어요. `TODO`는 아직 정하지 않은 값이에요.
> 이 문서는 T30(첫 배포), T63(최종 배포 URL), T66(배포 아키텍처 설계도)의 기준 문서입니다.

## 0. 결정 사항

| 날짜 | 결정 | 영향 |
|---|---|---|
| 2026-11-17 | 첫 배포부터 **AWS EC2**로 진행 (강사님 팀 VM 사용 안 함) | WBS T30·T73 일정 조정 필요, `infra/team-server/` 정리 대상 |
| 2026-11-17 | 모바일은 **Android APK + iOS TestFlight** | iOS 작업 WBS 추가 필요, Mac·Apple Developer 계정 필요 |

## 1. 전체 구성

```
[브라우저] ──https──┐
                    ├─▶ [EC2 (ap-northeast-2)]
[폰 앱 APK/IPA] ────┘      ├─ 앞단         Caddy(HTTPS)        (요청을 화면과 API로 나눠요)
                           ├─ web          React + nginx       (컨테이너 :80)
                           ├─ api · api2   FastAPI 둘          (컨테이너 :8000)
                           ├─ worker · worker-media · beat     (문의·알림장 / 사진·영상 / 주기 작업)
                           ├─ redis        작업 줄             (외부 비공개)
                           └─ db           PostgreSQL+pgvector (컨테이너 :5432, 외부 비공개)
                                  ▲
                                  │ 같은 VPC의 사설 주소(DB·Redis·사진 폴더)
                           [추가 서버] 평일 낮과 바쁠 때 켜져서 api·worker·worker-media를 나눠 맡아요 (5-10)
                           [GPU 서버] 사진이 몰릴 때만 켜져서 사진 정리를 나눠 맡아요 (5-8)
```

- 서버에서는 루트의 `compose.yaml`에 `infra/team-server/compose.server.yaml`을 겹쳐 위의 서비스를 띄웁니다. 앞단만 Compose 밖에서 따로 돌아요. 원장 현황은 같은 React 앱의 역할별 화면에서 제공합니다.
- 폰 앱은 `apps/web` 코드를 Capacitor로 포장한 것이며 **compose로 배포하지 않습니다** (8장).
- 외부 연동: OpenAI(초안·분류·받아쓰기), LangSmith(추적), TypeSafe(반 사진 흐림 판정·자료 그림과 옮긴 글 대조·일정 확인, 키를 넣었을 때만), 법제처(법령 조문). 얼굴을 찾는 계산은 서버 안에서 해요(5-6). 자료 그림이 언제 어디로 가는지는 [외부 전송](../Docs/Step5/개인정보_외부전송.md)에 있어요.

| 항목 | 값 |
|---|---|
| 리전 | ap-northeast-2 (서울) |
| EC2 사양 | 기본 서버 `m7i.xlarge`(vCPU 4개·메모리 16GiB) 한 대가 늘 켜져 있어요. 추가 서버 `m7i.xlarge` 한 대와 GPU 서버 `g4dn.xlarge` 두 대는 필요할 때 켜요. 이렇게 고른 까닭은 [서버 구성을 바꾼 이유](../Docs/Step5/서버_구성을_바꾼_이유.md)에 있어요 |
| 도메인 | `https://3-34-13-40.sslip.io` (EC2 공인 IP로 만든 주소라 IP가 바뀌면 같이 바뀌어요) |
| 팀 서버 브랜치 | `develop` (머지되면 자동 반영, 5-2) |
| 배포 담당 | 태웅. 자동 배포와 서버 감시를 멈추거나 되돌릴 일도 태웅에게 말해 주세요 |
| AWS 계정 관리자 | `TODO` |

## 2. 환경

| 환경 | 위치 | 주소 | 용도 |
|---|---|---|---|
| 로컬 | 각자 PC | http://localhost:5173 (web), :8000 (api) | 개발 |
| 팀 서버 | AWS EC2 | 1장의 도메인 | QA·시연·제출·앱 테스트 |

## 3. 사전 준비 (최초 1회)

### 3-1. AWS 계정
- [ ] 계정 수령 및 접근 확인 (`TODO` 수령일)
- [ ] **AWS Budgets 알림 설정** (예: 월 `TODO` 달러 초과 시 팀 메일 알림) — AWS는 자동으로 과금을 멈추지 않음
- [ ] IAM 사용자 분리 (루트 계정 사용 금지)

### 3-2. EC2
- [ ] 인스턴스 생성 (Ubuntu, 리전 ap-northeast-2)
- [ ] 키페어 생성 → `.pem`은 **레포에 올리지 않음**, 보관 위치 `TODO`
- [ ] 탄력적 IP(Elastic IP) 연결 — 재시작해도 주소가 바뀌지 않도록
- [ ] Docker, Docker Compose 플러그인 설치

### 3-3. 보안그룹 (인바운드)

| 포트 | 허용 대상 | 용도 |
|---|---|---|
| 22 | 전체(키 로그인만, 비밀번호 로그인 꺼짐) | SSH·수동 CD. 실제 원을 받기 전에 좁혀요([할 일](../Docs/Step5/개인정보_법령_대조.md#5-1-서버와-운영에서-할-일)) |
| 80 | 0.0.0.0/0 | HTTP (HTTPS 리다이렉트용) |
| 443 | 0.0.0.0/0 | HTTPS |
| 10000(UDP) | 0.0.0.0/0 | 화상 상담의 영상·소리([Jitsi](jitsi/README.md)) |
| **5432** | **열지 않음** | DB는 외부 노출 금지 |
| 5432·6379·2049 | GPU 서버와 추가 서버의 보안그룹만 | 그 서버들을 붙였을 때만. DB·Redis·사진 폴더(5-8, 5-10) |

### 3-4. 도메인 · HTTPS
- iOS 앱은 `http://` 접속을 기본으로 막으므로 **HTTPS가 필수**입니다.
- 기본 서버의 Caddy가 인증서를 받고 HTTPS로 열어요. `/health`와 `/api/v1/...`는 API로, 나머지는 web으로 보내요.
- 정식 도메인은 아직 없어요. 지금 주소는 기본 서버의 공인 IP로 만든 이름이에요.

## 4. 환경변수

`infra/team-server/.env.server.example`을 복사해 서버의 `infra/team-server/.env.server`를 만들어요. **실제 값은 문서·레포에 적지 않습니다.**
배포 명령은 이 파일을 `--env-file`로 읽어요. 셸에 같은 이름의 변수가 있으면 셸 값이 우선해요.

발표에서 선택 기능을 끄려면 서버 `.env.server`의 `OPTIONAL_FEATURES`를 `false`로 바꾸고 `infra/team-server/deploy.sh`를 다시 실행해요. 같은 값이 API(선택 기능 404)와 웹 빌드(`VITE_OPTIONAL_FEATURES`, 진입 버튼 숨김)에 함께 들어가서 둘이 어긋나지 않아요. 웹은 빌드할 때 값이 박히므로 api만 다시 올리면 화면은 안 바뀌어요. 다시 켤 때는 `true`로 바꾸고 같은 명령을 실행해요.

로그인 화면의 시연 계정 버튼은 `VITE_DEMO_ACCOUNTS`를 따르고 기본으로 켜져 있어요. 알림장 화면의 'QA 다시 시험하기' 버튼은 서버 `QA_TOOLS`를 따라요. 같은 값이 API(API 71)와 웹 빌드(`VITE_QA_TOOLS`)에 함께 들어가서, `QA_TOOLS=false`면 버튼도 숨어요. 둘 다 웹 빌드에 박히는 값이라 바꾼 뒤에는 배포 스크립트로 웹을 다시 빌드해요. 제출·발표 판은 시연 계정을 켠 채로 두고, 실제 원에서는 `.env.server`에 `VITE_DEMO_ACCOUNTS=false`를 넣고 배포 스크립트로 웹을 다시 빌드해요.

| 이름 | 설명 | 운영 값 기준 | 보관 위치 |
|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | Compose 프로젝트 이름 | 배포마다 같은 이름 사용 | 서버 `.env.server` |
| `DATA_BACKEND` | 데이터 저장 방식 | 서버 기본 `db`, 대역 시연은 `mock` | 서버 `.env.server` |
| `QA_TOOLS` | QA 알림장·사람별 원·trace·배포 정보 API | 기본 false. 팀 QA 서버만 true 또는 1, 운영 금지 | 서버 `.env.server` |
| `QA_PASSWORD` | 사람별 QA 원 계정 비밀번호 | QA 서버만 설정, 값은 디스코드로 안내. 비우면 QA 원 시드를 건너뛰어요 | 서버 `.env.server` |
| `GIT_SHA`·`DEPLOYED_AT` | 배포 commit·시각 | deploy.sh가 git pull 뒤 자동으로 넣어요. QA info에서 확인해요 | 배포 프로세스 환경 |
| `SERVER_API_PORT`·`SERVER_WEB_PORT` | 기존 앞단이 연결할 포트 | 비어 있는 loopback 포트 | 서버 `.env.server` |
| `POSTGRES_DB` | DB 이름 | yuchion | 서버 `.env.server` |
| `POSTGRES_USER` | DB 사용자 | yuchion | 서버 `.env.server` |
| `POSTGRES_PASSWORD` | DB 비밀번호 | **로컬 기본값 사용 금지**, 새로 생성 | 서버 `.env.server` |
| `DATABASE_URL` | API → DB 접속 주소 | 컨테이너 내부 `db:5432`, 위 비밀번호 반영 | 서버 `.env.server` |
| `VITE_API_BASE_URL` | 프론트가 호출할 API 주소 | 외부 API 기준 주소, `/api/v1/...` 앞까지 | 서버 `.env.server`, 앱 빌드 시 |
| `CORS_ORIGINS` | 웹 origin | 외부 웹 origin, 여러 개면 쉼표로 구분 | 서버 `.env.server` |
| `JWT_SECRET` | 로그인 토큰 서명 키 | 예시·mock 기본값과 다른 32바이트 이상 임의 값 | 서버 `.env.server` |
| `SMS_PROVIDER` | 휴대폰 확인·초대 문자 | 기본 `mock`만 지원. 응답에 `dev_code`가 나오며 실제 문자는 보내지 않아요. 다른 값은 기동 오류예요 | 서버 `.env.server` |
| `ALLOW_MOCK_SMS` | 배포 모드(APP_ENV=production)에서 mock 문자 허용 | 배포 모드에서 mock 문자는 인증번호가 응답에 나가서 남의 번호로 가입될 수 있어요. 그래서 이 값이 `true`가 아니면 서버가 뜨지 않아요. 가상 데이터만 쓰는 팀 서버만 `compose.server.yaml`에서 `true`로 둬요(실제 원을 받기 전에 지움) | `compose.server.yaml` |
| `BUSINESS_VERIFIER` | 원장 사업자 확인 | 기본 `mock`은 가상 명단의 값만 통과, `nts`는 국세청 확인 | 서버 `.env.server` |
| `NTS_API_KEY` | 국세청 사업자 진위확인 키 | `BUSINESS_VERIFIER=nts`일 때 필수, 비우면 기동 오류 | 서버 `.env.server` |
| `KAKAO_PROVIDER` | 카카오 로그인 | 기본 `mock`, 개발자 앱을 준비한 뒤 `kakao`로 변경 | 서버 `.env.server` |
| `KAKAO_REST_API_KEY` | 카카오 REST API 앱 키 | `KAKAO_PROVIDER=kakao`일 때 필수, 비우면 기동 오류 | 서버 `.env.server` |
| `KAKAO_CLIENT_SECRET` | 카카오 토큰 교환 비밀값 | 개발자 앱에서 설정한 값. 기본 빈 값 | 서버 `.env.server` |
| `KAKAO_REDIRECT_URIS` | 허용할 카카오 콜백 주소 목록 | 쉼표 구분, 주소가 정확히 같아야 해요. 기본 빈 목록은 모든 콜백을 거절해요 | 서버 `.env.server` |
| `FCM_SERVICE_ACCOUNT_B64` | 휴대폰 알림(FCM HTTP v1) 서비스 계정 | 서비스 계정 JSON을 base64 한 줄로. 비면 폰으로 보내지 않고 앱 안 알림만 가요. worker가 읽어요 | 서버 `.env.server` |
| `DAILY_NOTE_WRITER` | 알림장 초안 함수 | 기본 `app.modules.daily_notes.stub_writer:write`, 그래프는 `graph` | 서버 `.env.server` |
| `DAILY_NOTE_WRITER_TIMEOUT` | 초안 함수 대기 제한 | 기본 300초 | 서버 `.env.server` |
| `NOTE_DRAFT_CONCURRENCY` | 아이별 초안 동시 실행 수 | 기본 5, 지원하는 그래프에서 사용 | 서버 `.env.server` |
| `WORKER_CONCURRENCY`·`MEDIA_WORKER_CONCURRENCY` | 문의·알림장 작업과 사진·영상 작업을 몇 개까지 같이 할지 | 기본 4·1, 팀 서버 24·3. 사진을 여러 장 같이 정리하려면 `PHOTO_INFER_CONCURRENCY`도 같이 올려요 | 서버 `.env.server` |
| `PHOTO_INFER_CONCURRENCY` | 얼굴 찾기를 몇 장까지 같이 돌릴지 | 기본 1. 미디어 동시 수보다 크게 잡아도 더 빨라지지 않아요 | 서버 `.env.server` |
| `PHOTO_INFER_THREADS` | 사진 한 장의 얼굴 찾기에 쓸 스레드 수 | 기본 0(물리 코어 수). 컨테이너 `cpus` 한도를 모르고 잡으니, 한도가 물리 코어보다 작으면 직접 적어요 | 서버 `.env.server` |
| `PHOTO_HALF_OVER` | 긴 변이 이 픽셀보다 큰 사진은 절반 크기로 풀어서 얼굴을 찾아요 | 기본 2560. 0이면 늘 원래 크기로 풀어요. GPU 서버를 붙였다면 바꾼 뒤 5-8의 `pause`·`publish`도 실행해요 | 서버 `.env.server` |
| `GPU_LINK_IP` | 이 서버의 사설 주소. 적으면 DB·Redis를 이 주소로도 열어 GPU 서버가 붙어요 | 비우면 GPU 서버를 쓰지 않고 지금과 똑같이 돌아요. 5-8 | 서버 `.env.server` |
| `GPU_INSTANCE_ID` | 켜고 끌 GPU 서버. 여러 대면 쉼표로 이어요 | 기본 빈 값 | 서버 `.env.server` |
| `GPU_START_AT`·`GPU_STOP_AFTER`·`GPU_LAST_STOP_AFTER` | 사진이 몇 장 밀리면 켜고, 잠잠해진 뒤 몇 초 있다 끌지. 마지막은 남은 한 대를 끄는 때예요 | 기본 70·180, 마지막 값을 안 적으면 `GPU_STOP_AFTER`와 같아요. 70은 재서 골랐어요([고른 이유](../Docs/Step5/서버_구성을_바꾼_이유.md)) | 서버 `.env.server` |
| `GPU_DAILY_MINUTES` | GPU 서버를 하루에 모두 몇 분까지 켤지. 다 쓰면 다음 날까지 기본 서버만 정리해요 | 기본 240 | 서버 `.env.server` |
| `GROWTH_VIDEO_THREADS` | 성장 영상 하나를 만들 때 쓸 스레드 수 | 기본 1 | 서버 `.env.server` |
| `DB_POOL_SIZE` | API와 워커가 프로세스마다 DB 연결을 몇 개까지 열어 둘지 | 기본 5, 팀 서버 24. 몰릴 때는 10개를 더 빌려요. 한 작업이 연결을 두 개까지 겹쳐 쓰기도 해서 작업 동시 수를 올리면 같이 올려요. api·worker·worker-media가 각각 이만큼 쓰니 합이 DB 한도(`DB_MAX_CONNECTIONS`)를 넘지 않게 해요 | 서버 `.env.server` |
| `DB_MAX_CONNECTIONS` | DB가 동시에 받는 연결 수 | 기본 100, 팀 서버 300. 추가 서버를 붙이면 `DB_POOL_SIZE`가 15일 때 200, 24일 때 300으로 올려요. 바꾸면 배포할 때 DB가 잠깐 다시 시작돼요 | 서버 `.env.server` |
| `SCALE_OUT`·`MEDIA_NFS_HOST`·`NODE_IP` | DB·Redis·사진 폴더를 서버 밖으로 빼거나 서버를 늘릴 때 | 비우면 서버 한 대로 다 돌아요. 5-9 | 서버 `.env.server` |
| `NODE_INSTANCE_ID`·`NODE_START_AT`·`NODE_STOP_BELOW`·`NODE_QUEUE_AT`·`NODE_STOP_AFTER`·`NODE_DAILY_MINUTES`·`NODE_KEEP_ON` | 바쁠 때만 추가 서버를 켤 때 | `NODE_INSTANCE_ID`에 켜고 끌 서버를 적어야 스위치가 떠요. `NODE_IP`가 비어 있으면 추가 서버에 코드를 내보내지 않아요. 5-10 | 서버 `.env.server` |
| `OMP_NUM_THREADS` | 자료 검색 모델(bge-m3)이 쓸 스레드 수 | 비우면 물리 코어 수. 한도가 물리 코어보다 작으면 직접 적어요 | 서버 `.env.server` |
| `API_CPUS`·`WORKER_CPUS`·`MEDIA_WORKER_CPUS` | 컨테이너별 CPU 한도 | 기본 2·3·4 | 서버 `.env.server` |
| `MEDIA_WORKER_CPU_SHARES` | 사진 일꾼이 문의·화면에 CPU를 얼마나 양보할지. CPU가 모자랄 때만 쓰이는 비율이에요 | 기본 0(똑같이 나눔). 코어가 적은 서버는 128 | 서버 `.env.server` |
| `API_MEM_LIMIT`·`WORKER_MEM_LIMIT`·`MEDIA_WORKER_MEM_LIMIT` | 컨테이너별 메모리 한도 | 기본 3072m·4096m·4096m. 셋의 합이 서버 메모리에서 DB·화상·OS 몫을 뺀 값을 넘지 않게 해요 | 서버 `.env.server` |
| `PHOTO_ACTIVITY_PROVIDER` | 사진 기반 활동 글 제안 | 기본 `mock`은 사진 수·메모로 결정적인 후보를 만들며 외부 호출 없음. `openai`는 선택한 사진 사본을 전송. 5-7 | 서버 `.env.server` |
| `TYPESAFE_API_KEY` | 모든 원의 반 사진 Jev 흐림 판정·자료 옮긴 글 대조·통신문 일정 확인(이름·연락처를 덮은 쪽 그림) | 기본 빈 값은 꺼짐. DB 모드에서 라플라시안을 통과하고 활동 글 제안과 같은 보호자 동의 조건을 만족한 사진만 메타데이터 없는 JPEG로 TypeSafe(미국)에 전송. 국외 전송은 가입 때 받는 AI 처리 확인과 처리방침 4절(#517)에 적혀 있다. `RUN_IN`에 따라 api 또는 worker가 호출하며 실패하면 라플라시안 판정 유지. 자료는 아이 이름·연락처·얼굴 자리를 덮은 쪽 그림과 그 그림에서 옮긴 글을 보낸다 | 서버 `.env.server` |
| `LLM_MODEL_PHOTO` | 사진 장면을 읽는 모델 | 기본 빈 값이면 `LLM_MODEL_DEFAULT`, `PHOTO_ACTIVITY_PROVIDER=openai`일 때만 사용 | 서버 `.env.server` |
| `ANSWER_WRITER` | 문의 답변 초안(요청 처리 AI) | 기본 `stub`(초안 없이 선생님이 직접 씀), 모델을 쓰면 `graph`. 켜고 끄는 법은 5-4 | 서버 `.env.server` |
| `ANSWER_GATHER` | 답변 근거 모으기 | 기본 `agent`(자료 찾는 AI가 범위가 정해진 도구로 모으고, 실패하면 고정 검색). `fixed`면 질문 문장으로 문서 4종 고정 검색. 모델은 `LLM_MODEL_DEFAULT` | 서버 `.env.server` |
| `OPENAI_API_KEY` | OpenAI 호출 | 그래프·음성 분석·사진 활동 제안을 실제 모델로 쓸 때 팀 키 | 서버 `.env.server` |
| `OPENAI_BASE_URL` | AI를 부르는 주소 | 비워 두면 OpenAI로 바로 가요. QA처럼 많이 부르는 동안 팀 키 대신 중계로 보낼 때만 적어요. 가상 자료로 QA할 때만 쓰고, 실제 아이·보호자 자료가 들어오면 비워요. 되돌리려면 비우고 api·api2·worker·worker-media를 다시 띄워요 | 서버 `.env.server` |
| `LLM_MODEL_DEFAULT`·`LLM_MODEL_*` | 그래프 모델 선택 | 팀에서 정한 모델, 역할별 값은 예시 파일 참고 | 서버 `.env.server` |
| `REQUEST_AGENT` | 요청 처리 입구 | 기본은 대역(`agent_stub`). 그래프·체크포인트·승인 대기는 `app.modules.requests.graph_agent:run_request`. 5-5 | 서버 `.env.server` |
| `REQUEST_COLLAB_GRAPH` | 협업 그래프 | `1`이면 `REQUEST_AGENT`가 그래프일 때 협업 그래프를 써요. 5-5 | 서버 `.env.server` |
| `LLM_MODEL_SUPERVISOR` | 감독 AI 모델 | **비우면 감독 모델을 부르지 않고 낱말 규칙만 봐요.** 켜려면 모델 이름을 적어요. 5-5 | 서버 `.env.server` |
| `EMBEDDING_MODEL`·`INSTALL_EMBEDDING` | 자료 검색 임베딩 | `BAAI/bge-m3`와 빌드 인자 `INSTALL_EMBEDDING=1`. 5-5 | 서버 `.env.server` |
| `LAW_GO_KR_OC` | 법령 조문 조회 | 법제처 OPEN API 신청 ID. 비우면 법령 근거를 붙이지 않아요 | 서버 `.env.server` |
| `LANGSMITH_API_KEY`·`LANGSMITH_TRACING` | LangSmith 추적 | 키와 `true`를 둘 다 넣으면 그래프 단계와 모델 호출이 남아요(5-5). 사진 활동 제안은 기능 이름만 남기고 이미지·본문·응답을 남기지 않아요(5-7) | 서버 `.env.server` |
| `LANGSMITH_HIDE_INPUTS`·`LANGSMITH_HIDE_OUTPUTS` | LangSmith에 보낸 글·받은 답을 남길지 | 기본 `true`(글 내용은 안 보내고 언제 불렀는지만 남김). 가상 자료만 있는 팀 QA 서버에서 초안 글까지 볼 때만 둘 다 `false`. 실제 원을 받는 서버는 기본값 그대로 | 서버 `.env.server` |
| `LANGSMITH_RUNS_ENDPOINTS` | 같은 추적을 여러 계정에 | 무료 플랜은 팀원 초대가 안 돼서, 같은 추적을 계정마다 복제해 쌓아요. `[{"api_url":…,"api_key":…}, …]` JSON 배열을 작은따옴표로 감싸고 **원래 키도 배열에 넣어요**. 비우면 `LANGSMITH_API_KEY` 한 계정에만 쌓여요. `LANGSMITH_ENDPOINT`와 같이 두면 오류예요 | 서버 `.env.server` |

> ⚠️ `VITE_API_BASE_URL`은 **빌드할 때 결과물에 박힙니다.** 값을 바꾸면 컨테이너 재시작이 아니라 `web` 이미지를 다시 빌드해야 하고, 앱(APK/IPA)도 다시 빌드해야 합니다. 기본값 `http://localhost:8000`으로 빌드하면 브라우저·폰에서 API 호출이 실패합니다.

예시 JWT 값으로는 DB 모드가 시작되지 않아요. 기본 대역 writer는 모델을 호출하지 않아요.
DB 볼륨이 생긴 뒤 `POSTGRES_*`만 바꿔도 기존 DB 계정·비밀번호가 바뀌지 않아요.

### 회원가입 시연과 실제 연동 준비

회원가입은 사람 계정을 만든 뒤 원·역할별 소속을 붙이는 서버 기능이에요. 원장은 명단과 사업자 확인으로 원을 열고, 선생님은 원장 초대, 보호자는 아이 생년월일 확인과 담임 승인으로 들어와요. API·worker·Beat는 Compose의 같은 환경 묶음을 받아요. 값만 수정한 뒤에는 해당 서비스를 다시 만들어야 반영돼요.

기본 시연은 세 제공자를 모두 `mock`으로 둬요. 번호 인증 응답의 `dev_code`로 가입하고, 원 명단에서 `[가상] 햇살유치원`을 골라 사업자번호 `0000000007`·개업일 `2026-01-01`·대표자 `[가상] 대표7`을 넣으면 원을 열 수 있어요. 미개설 원은 이 원과 `[가상] 달빛어린이집` 두 곳이에요. 카카오 시연은 `KAKAO_REDIRECT_URIS`에 화면 콜백 주소를 넣고, 발급받은 state와 `mock:<가상 ID>:<닉네임>` 코드를 API에 보내요. mock 인가 주소를 실제 카카오에서 열 필요는 없어요.

실제 국세청·카카오는 각각 키와 개발자 앱 콜백 등록을 준비한 뒤 제공자를 바꿔요. 국세청은 사업자번호·개업일·대표자·명단의 원 이름을 보내며, 진위와 계속사업자 상태가 모두 맞을 때만 통과해요. 두 외부 HTTP 연결은 요청별 10초 제한이 있어요. **실제 문자 발송 제공자는 아직 없어서 환경값만으로 전체 실가입을 켤 수는 없어요.** 실제 배포 전 문자 제공자 구현·검증이 필요해요. 이 작업의 시험은 가짜 HTTP만 쓰고 실제 문자·국세청·카카오를 부르지 않았어요.

공공 원 명단은 미리 받은 CSV로 넣어요. `--dry-run`은 DB에 연결하지 않고 형식만 확인해요. 실제 적재는 대상 DB의 `DATABASE_URL`을 별도로 설정한 뒤 실행해요. 출처·원 코드가 같은 행은 갱신하며 이미 개설한 원의 연결은 유지해요.

```sh
PYTHONPATH=apps/api .venv/bin/python tools/load_org_directory.py /path/to/orgs.csv --source kindergarten --dry-run
# 형식 확인 뒤 같은 명령에서 --dry-run을 빼면 저장해요. 어린이집은 --source daycare예요.
# CSV가 CP949면 --encoding cp949를 붙여요.
```

회원가입에는 마이그레이션 `0032`가 필요해요. 시연·QA 아이디 로그인은 유지하고, 기존 동의는 소속마다 받아요. 모든 API·장면·탈퇴 조건은 [회원가입 모듈 안내](../apps/api/app/modules/accounts/README.md)와 [API 설계 3.56~3.64](../Docs/Step2/API_설계_문서.md#356-제안-휴대폰-확인과-계정-만들기--api-113115)에 있어요.

## 5. 서버 배포 절차

PR의 CI는 API·웹 이미지 빌드를 확인합니다(WBS T74).
GitHub Actions의 **Manual Deploy (Docker Compose)**도 아래 서버 배포 스크립트를 실행해요.
상태 검사는 `.env.server`의 `SERVER_API_PORT`(기본 18000)를 서버 Compose 설정에서 읽어 사용해요.
11/22 `aws-ec2` Environment에 CD 비밀값을 넣었고, 워크플로 실제 실행(develop)도 통과했어요.

### 5-1. 최초 배포

Docker, Docker Compose **2.24.4 이상**, Git, Python 3.9 이상을 준비해요.
운영 브랜치와 upstream은 배포 담당자가 정해요. 접속 대상·저장소·작업 폴더는 아래 변수로 지정해요.

```bash
# EC2 접속
ssh "$DEPLOY_TARGET"

# 코드 받기: 접속한 서버에서 REPO_URL·DEPLOY_BRANCH·CHECKOUT_DIR을 정해요.
git clone --branch "$DEPLOY_BRANCH" "$REPO_URL" "$CHECKOUT_DIR"
cd "$CHECKOUT_DIR"

# 환경변수
cp infra/team-server/.env.server.example infra/team-server/.env.server
python3 -c 'import secrets; print(secrets.token_hex(32))'
# 서로 다른 임의 값을 만들어 POSTGRES_PASSWORD와 JWT_SECRET에 각각 넣어요.
nano infra/team-server/.env.server  # 4장 기준으로 운영 값 입력

# 실행
infra/team-server/deploy.sh
```

스크립트는 환경 파일·작업 폴더 확인 → 현재 브랜치의 `git pull --ff-only` → Compose 설정 검사 →
기동 → 상태 조회 순서로 실행해요. 변경·미추적 파일이 있거나 pull·검사가 실패하면 기동하지 않아요.
무시된 환경 파일은 그대로 두고 브랜치 전환·강제 덮어쓰기는 하지 않아요.

### 5-2. 업데이트 배포

```bash
cd "$CHECKOUT_DIR"
infra/team-server/deploy.sh
# 다른 환경 파일을 쓰면 절대경로로 넘겨요.
# infra/team-server/deploy.sh "$SERVER_ENV_FILE"
```

기동·상태 조회는 `infra/team-server/compose.sh`로 해요. `.env.server`를 읽고 이 서버에 맞는 Compose 파일을 골라 `docker compose`를 불러요. 이후 확인·백업·롤백에도 같은 파일을 써요.

```bash
infra/team-server/compose.sh up -d --build
infra/team-server/compose.sh ps
```

**팀 서버 자동 반영.** `develop`에 PR이 머지되면 자동 배포가 그 커밋을 팀 서버에 `deploy.sh`로 올리고 디스코드 #일반에 결과를 알려요.
- CI가 실패한 커밋이나 서버 작업 폴더에 손댄 변경이 있으면 올리지 않고 알리기만 해요.
- 올린 뒤 `/health`·웹 첫 화면·로그인·컨테이너 7개 상태를 3분 안에 확인하고, 실패하면 직전 이미지로 되돌린 뒤 PR 작성자를 불러요.
- 문서(`Docs/`·`.md`)만 바뀐 머지는 올리되 알림을 남기지 않아요.
- **이 자동 배포는 저장소 밖에서 돌아요.** 태웅이 따로 쓰는 서버에서 `develop`을 보고 있다가 팀 서버의 `deploy.sh`를 불러요. 그래서 `.github/workflows/`에는 없어요. 거기 있는 것은 PR 검사(`ci.yml`)와 손으로 누르는 배포(`cd.yml`)예요.
- **복원하거나 서버를 바꾸는 동안에는 자동 배포부터 멈춰야 해요.** 도중에 머지되면 배포가 겹쳐요. 디스코드 #일반에서 태웅에게 말해 주세요. 급하면 그동안 `develop`에 머지하지 않으면 돼요. 머지가 없으면 배포도 없어요.
- 이건 개발·시연용 팀 서버 이야기예요. 기획서 NFR-13의 '자동 운영 배포는 하지 않는다'는 그대로이고, 운영 배포는 `cd.yml` 수동 실행이에요.

DB 모드는 설정 검사 → `alembic upgrade head` → 데모 시드 → API 순서로 시작해요.
시드는 기존 행을 덮어쓰지 않아요. `mock`은 DB 초기화를 건너뛰고 메모리 데이터를 써요.
두 모드 모두 DB 컨테이너가 함께 뜨고, API가 healthy이면 웹이 시작해요.

### 5-3. 주의
- 루트 `compose.yaml`에 `infra/team-server/compose.server.yaml`을 겹쳐 api·web·db를 실행해요. 서버 설정은 API·웹을 loopback 포트에서만 받고 DB 호스트 포트를 없애요.
- 기존 80/443 앞단·인증서는 스크립트가 바꾸지 않아요. 앞단이 `/health`·`/api/v1/...`를 그대로 API에 전달하도록 연결해요. 앞단이 별도 컨테이너라면 그 컨테이너의 localhost와 호스트가 다르므로 연결 방식을 먼저 확인해요.
- API 컨테이너 하나에는 프로세스를 하나만 띄워요. 팀 서버는 컨테이너를 둘(`api`·`api2`) 띄워서 배포할 때 하나씩 바꿔요(5-11). `COMPOSE_PROFILES=worker,api2`로 worker·worker-media·redis·beat와 `api2`를 함께 띄우고, `RUN_IN=worker`로 요청 처리와 알림장 초안 작업을 worker에 넘겨요.
- `db` 데이터는 `postgres_data` 볼륨에 저장됩니다. `docker compose down -v`는 **DB 데이터를 삭제**하므로 운영에서 사용 금지.
- 자료 검색 모델(bge-m3, 약 4GB)은 처음 쓸 때 받아서 `hf_cache` 볼륨에 둬요. api·worker·worker-media가 이 볼륨을 같이 써서 배포 때마다 다시 받지 않아요. 볼륨이 없던 서버는 첫 배포 뒤 한 번만 받아요.

### 5-4. 요청 처리 AI 켜기·끄기

학부모 문의에 답변 초안을 쓰는 자료 AI·검사 AI는 `ANSWER_WRITER=graph`일 때만 모델을 불러요(`apps/api/app/modules/documents/answer.py`의 `graph_enabled`). 값이 없거나 `stub`이면 모델 없이 빈 초안으로 카드를 만들고, 선생님이 직접 써서 보내요. 알림장 초안(`DAILY_NOTE_WRITER`)은 이 값과 따로 켜고 꺼요. `REQUEST_AGENT`는 기본값(`agent_stub`)을 그대로 둬요. 아래 시험을 이 기본값으로 돌렸기 때문이에요. `graph_agent`는 그래프가 도는 동안 체크포인트용 DB 연결을 하나씩 잡고 있어서, 아래 시험으로는 안전하다고 보장할 수 없어요.

**켜기 전에 확인할 것**

| 확인 | 방법 | 통과 기준 |
|---|---|---|
| 모델 호출을 잠금 밖에서 하고 3분에 끊는지 | `tools/test_db.sh`(`tests/integration/db/test_request_lock_timeout.py` 포함) | 모두 통과 |
| 모델을 기다리는 동안 다른 교사가 조회할 수 있는지 | 같은 파일의 `test_teacher_can_read_while_model_waits` | 카드 상세·목록 200, 요청 행이 잠겨 있지 않음 |
| 마감 뒤 교사가 손댄 카드를 늦은 결과가 덮지 않는지 | 같은 파일의 `test_late_draft_keeps_teacher_decision`(수정 승인·거절) | 카드·상태·근거·이력·알림 그대로 |
| 모델 키와 모델 이름 | `.env.server`의 `OPENAI_API_KEY`, `LLM_MODEL_DEFAULT`. 역할별 `LLM_MODEL_DOCUMENT`·`LLM_MODEL_CHECKER`는 비워 두면 기본값을 써요. 키가 컨테이너에 들어갔는지는 `exec worker sh -c '[ -n "$OPENAI_API_KEY" ] && echo 있음'`처럼 키 값을 찍지 않는 명령으로 확인해요 | 키가 있고 모델이 팀에서 정한 값 |
| 켠 직후 대표 문의 1건 | 학부모 계정으로 문의 한 건을 보내고 담임 받은함을 봐요 | 3분 안에 카드가 생기고, 그동안 담임 화면이 느려지지 않음 |

**켜는 법.** `.env.server`에 `ANSWER_WRITER=graph`를 넣고 api·worker만 다시 만들어요. 이미지는 다시 빌드하지 않고 db·redis도 건드리지 않아요. beat는 정해진 시각에 작업을 넘기기만 하고 답변 초안을 쓰지 않아서, beat의 값은 옛것이어도 괜찮아요. 다만 api가 다시 뜨는 몇 초 동안은 요청이 실패할 수 있어요.

```bash
compose=(infra/team-server/compose.sh)
"${compose[@]}" up -d --no-build --no-deps api worker
"${compose[@]}" exec worker printenv ANSWER_WRITER   # graph
curl "$API_BASE_URL/health"
```

**이상 신호.** 켠 뒤 아래 신호 가운데 하나라도 나빠지면 바로 꺼요. 나빠졌는지는 평소 값과 비교해야 알 수 있어요. 그러니 켜기 전에 아래 명령을 한 번 돌려 값을 적어 두고, 켠 뒤에 같은 명령으로 다시 재요. 아래 로그인은 데모 계정(`teacher01`)이에요. 데모 시드를 끈 서버(`SEED_DEMO=false`)라면 실제 담임 계정으로 바꿔요.

| 신호 | 보는 법 |
|---|---|
| 담임 화면이 느리거나 500 | 받은함 `curl`의 응답 시간, api 로그의 500 개수 |
| `ai_timeout` 카드가 몰림 | 첫 번째 SQL의 `ai_timeout`·`ai_failed` 요청 수(최근 1시간) |
| DB 연결이 늘고 줄지 않음 | 두 번째 SQL의 `idle in transaction`과 전체 연결 수 |

```bash
token=$(curl -s "$API_BASE_URL/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d '{"login_id":"teacher01","password":"demo1234"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' -H "Authorization: Bearer $token" "$API_BASE_URL/api/v1/cards"
"${compose[@]}" logs --since 10m api | grep -c '" 500'
"${compose[@]}" exec db psql -U yuchion -d yuchion -c "SELECT detail->>'handoff_reason' AS reason, count(DISTINCT request_id) FROM events WHERE detail ? 'handoff_reason' AND created_at > now() - interval '1 hour' GROUP BY 1"
"${compose[@]}" exec db psql -U yuchion -d yuchion -c "SELECT state, count(*) FROM pg_stat_activity WHERE datname = current_database() GROUP BY 1"
```

**끄는 법.** `.env.server`의 값을 `ANSWER_WRITER=stub`으로 되돌리고 켤 때와 같은 `up` 명령을 다시 돌려요. `printenv`에 `stub`이 나오고 `/health`가 200이면 꺼진 거예요.

- 이미 만든 카드는 그대로 남아요. 모델이 쓴 초안·근거·검사 결과가 카드에 저장돼 있으니, 담임은 평소처럼 승인하거나 고치거나 거절하면 돼요. 끈다고 학부모에게 저절로 나가는 답은 없어요.
- worker를 다시 만들면 그때 처리 중이던 요청은 끊기지만 사라지지는 않아요. 요청은 접수할 때 이미 저장되기 때문이에요. 접수하고 5분이 지나도 카드가 없는 요청은 5분마다 도는 점검에서 한 번 다시 들어가고, 이때는 대역으로 처리돼요. 다시 들어가고도 5분 동안 카드가 없으면 초안 없는 미배정 카드(`card_missing`)로 넘어가요.
- 끈 뒤 새로 들어온 문의 카드에는 지금처럼 대역 초안 문장이 들어가요.

**7-1 이미지 되돌리기와 다른 점.** AI 끄기는 코드와 이미지는 그대로 두고 환경값 하나만 바꿔요. 그래서 모델 때문에 생긴 문제(느림, 3분 초과, DB 연결 증가, 비용)라면 이것부터 해요. 7-1의 `:prev`는 직전 배포의 코드로 돌아가는 방법이라, 새 배포가 뜨지 않거나 코드 오류로 500이 날 때 써요. 다만 `:prev`로 되돌려도 `.env.server`는 바뀌지 않아요. 그래서 `ANSWER_WRITER=graph`가 남아 있으면 AI는 켜진 채예요. 되돌린 판이 `ab58b7c`보다 앞선 코드라면 AI를 먼저 꺼요. 모델 호출을 잠금 밖으로 옮긴 게 `ab58b7c`라서, 그 전 코드는 아직 잠금 안에서 모델을 부르기 때문이에요.

### 5-5. 팀 서버에서 켜 두는 값

기본값은 모두 대역이라, 값을 안 넣으면 실제 모델·그래프 없이 돌아요. 팀 서버는 아래를 모두 켜 두고 확인해요(협업 그래프도 11/26 #356 머지 뒤 켬). 하나라도 꺼져 있으면 그 부분은 실제와 다르게 돌아요.

| 값 | 켠 상태 | 꺼져 있으면 |
|---|---|---|
| `DAILY_NOTE_WRITER` | `graph` | 알림장 초안이 대역 문장 |
| `ANSWER_WRITER` | `graph` | 문의·민원 답변 초안이 대역 문장 |
| `LLM_MODEL_SUPERVISOR` | 모델 이름(지금 `gpt-6-luna`) | 위험·주제를 낱말 규칙만으로 나눠요. 돌려 말한 위험 글을 놓칠 수 있어요 |
| `LLM_MODEL_MEMORY` | 말투 추출에 쓸 모델 이름 | 수정 승인 뒤 말투를 추출·저장하지 않아요(기존 기억 조회는 유지) |
| `REQUEST_AGENT` | `app.modules.requests.graph_agent:run_request` | 그래프·체크포인트·승인 대기(`interrupt`) 없이 대역 입구로 처리 |
| `LAW_GO_KR_OC` | 신청 ID | 법령 조문 근거 없음 |
| `REQUEST_COLLAB_GRAPH` | `1` (11/26부터, #356 머지 뒤) | 기존 요청 그래프(감독 → 자료 → 검사 한 줄)로 돌아가요. 자료 충돌·근거 부족으로 사람에게 넘길 때 카드에 근거·충돌 표시가 안 남던 문제(#349)는 #356에서 고쳐서 켰어요 |
| `EMBEDDING_MODEL` | `BAAI/bge-m3` | 자료를 낱말 점수로만 찾아요. 승인 답 저장·유사 질문 재사용도 하지 않아요 |
| `VIDEO_PROVIDER` | `jitsi` | 화상 상담 접속 주소가 앱 안 모의 주소예요(실제 화상 방 없음) |
| `JITSI_URL`·`JITSI_APP_ID`·`JITSI_APP_SECRET` | 우리 서버 Jitsi 주소·앱 ID·비밀값(팀 금고) — [infra/jitsi](jitsi/README.md) | 입장권 없는 공개 Jitsi로 가요. 방 이름을 아는 사람이 들어올 수 있고, 담임이 구글 로그인을 해야 방이 열려요 |
| `CONSULTATION_ANALYZER` | `openai`(받아쓰기 `LLM_MODEL_TRANSCRIBE` 기본 `gpt-4o-mini-transcribe`) | 기본 `stub`은 등록한 시험 음성 두 개만 분석하고 나머지는 접수 뒤 `failed`로 남겨요 |
| `LANGSMITH_TRACING`·`LANGSMITH_API_KEY` | `true`와 키(11/25부터) | 추적 없음. 기능은 그대로 돌아요 |
| `LANGSMITH_RUNS_ENDPOINTS` | 태웅·영민 계정 키 2개(12/09부터) | 태웅 계정에만 쌓여요 |

값을 바꾼 뒤에는 5-4처럼 api·worker만 다시 만들고 `printenv`로 들어갔는지 봐요. 그다음 학부모 계정으로 문의·권한 밖 요청·위험 민원·상담을 한 건씩 넣어 카드와 원장 보고가 생기는지 확인하고, 확인용 요청은 지워요.

일반 그래프의 LangSmith 추적에는 모델에 보낸 글이 그대로 남아요. 문의·민원 글은 모델에 보내기 전에 민감한 내용을 가리므로 추적에도 가린 글이 남고, 알림장은 선생님 메모가 그대로 남아요. 요청 그래프 단계에는 요청·카드 ID만 남아요. 추적은 기능별로 한 묶음이에요: `요청 처리`(요청 하나의 분류·자료 찾기·답변·검사), `상담 요약`(녹음 하나), `알림장 초안`(반 하나의 아이 전체 작성·검사), `문의 답변 초안`. 묶음에는 이름과 오류 종류만 남고, 입력·결과·오류 글은 남지 않아요. 묶음 안의 모델 호출은 `역할:모델`(예: `SUPERVISOR:gpt-6-luna`) 이름으로 보여요. 사진 활동 제안은 별도 규칙으로 기능 이름만 남겨요(5-7).

임베딩은 이미지에 패키지가 있어야 해요. `.env.server`에 `INSTALL_EMBEDDING=1`과 `EMBEDDING_MODEL=BAAI/bge-m3`를 넣고 api 이미지를 다시 빌드해요. 벡터가 빈 조각은 5분마다 도는 점검이 16개씩 채워요. 모델은 api와 worker가 각각 한 번씩 메모리에 읽어요(프로세스마다 약 2GB). 둘 다 뜰 때 읽어요. api는 모델을 읽은 뒤에 `/health`에 답하고, 45초가 넘으면 먼저 뜬 뒤 뒤에서 마저 읽어요.

```bash
"${compose[@]}" build api && "${compose[@]}" up -d --no-deps api worker worker-media beat
"${compose[@]}" exec -T api python -m db.seeds.embed
```

### 5-6. 서버 안에서 얼굴 찾기

**배포할 때 worker-media를 같이 띄워야 해요.** `DATA_BACKEND=db`·`RUN_IN=worker`·`COMPOSE_PROFILES=worker`를 함께 설정하고 같은 Compose로 전체를 올려요. `deploy.sh`는 워커 모드에 worker-media가 빠지면 빌드 전에 멈춰요. API와 Redis가 준비된 뒤 두 워커가 각각 healthy인지 확인하고 접수를 열어요.

| 서비스 | 큐와 담당 작업 | 동시 처리 기본값 |
| --- | --- | --- |
| worker | `default` 문의·발송·주기 점검, `notes` 알림장 초안 | `WORKER_CONCURRENCY=4` |
| worker-media | `media` 반 사진, `video` 성장 영상. 두 줄에서 번갈아 하나씩 꺼내요 | `MEDIA_WORKER_CONCURRENCY=1` |

위는 값을 비웠을 때의 기본값이에요. 팀 서버(m7i.xlarge)는 `.env.server`에 worker 24, worker-media 3으로 적어요.

새 API와 점검 작업은 사진을 `media`로, 성장 영상을 `video`로 보내요. worker-media가 없으면 이 작업이 대기해요. 올릴 때 `media`에 남아 있던 영상도 새 worker-media가 이어서 꺼내요. 이전 판의 worker-media는 `video`를 보지 않아요. 전환 전 기존 `default`에 남은 사진·영상을 마치고, 이전 판으로 되돌릴 때는 신규 접수와 Beat를 멈춘 뒤 `media`·`video` 대기분과 실행 중인 작업이 끝날 때까지 새 워커를 유지해요. API 단독 모드에서는 큐를 쓰지 않아요.

사진 엔진이 사진을 받으면 서버 안의 모델로 얼굴을 찾아요. 배포 설정에서는 기본으로 켜져 있어요.
`INSTALL_PHOTO_AI=1`·`PHOTO_AI_BACKEND=insightface`가 기본이며, api·worker·worker-media는 같은 이미지와 환경을 써요.
끄려면 `.env.server`에 `INSTALL_PHOTO_AI=0`과 `PHOTO_AI_BACKEND=off`를 같이 넣고 api 이미지를 다시 빌드해요.
빌드할 때 공식 buffalo_l 묶음에서 `det_10g.onnx`·`w600k_r50.onnx`만 남기며, 두 파일을 쓰기 전에 SHA-256을 확인해요. 다르면 빌드가 실패해요.
`PHOTO_MODEL_DIR` 아래 `models/buffalo_l/`이 모델 폴더예요. 실행 중 내려받거나 외부로 사진을 보내지 않아요.
worker-media는 시작할 때 모델을 한 번 읽어요. 실패하면 경고를 남기고 첫 사진에서 다시 시도해요. API는 처음 얼굴을 찾을 때 읽어요. 11/30 실측에서 두 모델을 띄운 프로세스의 최대 메모리는 약 670MB, CPU로 사진 한 장은 약 1초였어요.
이미지에 사진 AI 패키지 없이 `PHOTO_AI_BACKEND=insightface`를 고르면 첫 사진에서 오류가 나요.
`PHOTO_AI_BACKEND=off`면 흐림만 보고 얼굴은 찾지 않아요.
공개 가중치는 비상업 연구용이에요. **실서비스 전 상용 라이선스 또는 다른 모델로 교체(인터페이스 그대로)**해야 해요.
교사 사진 정리·공개와 피드 자동 태그도 이 엔진을 써요. 화면 연결과 확인 흐름은 [사진 안내](../agents/photos/README.md)와 [API 설계서 3.51·3.52](../Docs/Step2/API_설계_문서.md#351-제안-교사-사진-정리와-내-아이-사진--api-9398138)을 봐 주세요.

### 5-7. 알림장 사진으로 활동 글 제안하기 (Y-183)

이 기능에는 마이그레이션 `0033`이 필요해요. `daily_note_inputs.activity_items`와 `note_activities_suggested` 이력을 더해요. 기본 `PHOTO_ACTIVITY_PROVIDER=mock`은 모델·네트워크 없이 선생님이 적은 글로 후보를 만들어요. 글이 없으면 고른 사진 전체를 후보 하나로 내요. 얼굴 찾기(`PHOTO_AI_BACKEND`)와 알림장 작성기(`DAILY_NOTE_WRITER`)는 각각 따로 설정해요.

실제 장면 읽기는 `.env.server`에 `PHOTO_ACTIVITY_PROVIDER=openai`, `OPENAI_API_KEY`, 이미지 입력을 지원하는 `LLM_MODEL_PHOTO`를 넣어요. `LLM_MODEL_PHOTO`를 비우면 `LLM_MODEL_DEFAULT`를 써요. Compose의 공통 환경 묶음으로 api·worker·worker-media·beat에 전달하며, 값 변경은 서비스를 다시 만들 때 반영돼요. 제안 API 자체는 API 프로세스의 동기 호출이고 큐 작업이 아니에요.

모든 원에서 현재 담임·원장만 제안을 받아요. 사진 활동 제안과 상담 녹음 업로드는 AI 처리 확인을 포함한 현재 판의 필수 항목을 검사해요. 국외 전송은 가입 때 받는 AI 처리 확인과 처리방침 4절(#517)에 적혀 있어요. 같은 반·날짜의 ready·published 사진 1~10장만 받고, 원본 저장소를 읽어 긴 변 1024px 이하·메타데이터 없는 JPEG 사본을 메모리에서 만들어요. 선생님 메모·관찰 기록의 아이 이름과 민감한 내용은 기존 가림 함수를 거쳐요. 사진 사본은 새로 저장하지 않아요. 모델은 장면만 읽고 사람 식별·이름·나이·감정 단정을 하지 않도록 지시해요. 얼굴 찾기는 기존 서버 모델이 담당해요.

응답은 1~6개 후보예요(그날 한 활동 수만큼. 7개 이상이면 앞 6개). 사진만 근거인 후보는 `confirmed=false`예요. 선생님이 확인하면 `confirmed=true`와 sources의 `teacher`를 초안 요청에 보내요. 대표 사진은 입력 하나에 서로 다른 최대 3장이며, 발송된 자기 아이 알림장에 붙은 대표 사진은 가정 공개와 독립적으로 원본을 볼 수 있어요. 파일 권한이 없으면 404예요.

모델 키 없음·30초 초과·잘못된 JSON/응답은 503 `AI_UNAVAILABLE`로 돌려주며 자동 재시도는 없어요. 30초가 지나면 API 대기는 끝나지만 이미 시작한 SDK 호출까지 강제 종료하지는 않아요. LangSmith에는 `알림장 활동 글 제안` 이름만 남기고 이미지·선생님 메모·관찰 본문·응답을 남기지 않아요. 성공 이력도 사진 수·후보 수·제공자만 담아요. 계약·예시는 [API 설계 3.65](../Docs/Step2/API_설계_문서.md#365-알림장-활동-글-제안--api-136)를 봐요. 검증은 mock·가짜 OpenAI 클라이언트로 하고 실제 외부 호출은 하지 않아요.

### 5-8. 사진이 몰릴 때만 GPU 서버 켜기

평소에는 기본 서버가 사진을 정리해요. 밀린 사진이 `GPU_START_AT`장이 되면 꺼 둔 GPU 서버를 켜서 같이 정리하고, 잠잠해진 뒤 `GPU_STOP_AFTER`초가 지나면 꺼요. `GPU_LINK_IP`를 비워 두면 아무것도 바뀌지 않아요.

- **GPU 서버가 없어도 사진은 정리돼요.** 못 켜지거나 도중에 죽어도 기본 서버의 worker-media가 남은 사진을 계속 가져가요. GPU 서버가 붙잡고 있던 사진은 잠금이 풀린 뒤 5분 주기 점검이 다시 보내요.
- **잠잠한지는 두 가지로 봐요.** 밀린 사진이 `GPU_START_AT`의 10분의 1 아래이고, 최근 1분에 새로 온 사진이 절반 아래여야 해요. GPU 서버가 오는 대로 정리하면 밀린 사진이 0에 가까워서, 밀린 수만 보면 사진이 오는 중에도 꺼질 수 있어요.
- **켜진 채로 남지 않아요.** 10분 동안 끝낸 일이 없으면 GPU 서버가 스스로 꺼져요. 사진 일꾼이 뜨자마자 죽기를 되풀이해도 꺼져요. 하루에 켜 두는 시간도 `GPU_DAILY_MINUTES`분까지예요.
- **끄는 중에는 다시 켤 수 없어요.** AWS가 GPU 서버를 다 끄는 데 6분쯤 걸려요. 그동안 또 몰리면 기본 서버가 먼저 정리하고, 다 꺼지면 다시 켜요.
- **배포한 판과 늘 같아요.** `deploy.sh`가 커밋된 코드와 사진 정리에 필요한 값만 `/srv/yuchion-gpu`에 내보내고, GPU 서버는 그 폴더를 읽기 전용으로 붙여요. `.env.server`와 백업은 보이지 않아요. 배포하는 동안에는 GPU 일꾼이 멈췄다가 끝나면 새 코드로 다시 떠요.
- **라이브러리가 바뀐 배포**에서는 GPU 서버를 한 번 켜서 이미지를 미리 만들어요. 다 만들고 할 일이 없으면 스스로 꺼져요.
- **사진 폴더는 기본 서버의 볼륨 그대로예요.** GPU 서버에는 읽기 전용으로 보여 주기만 해서 백업 위치도 그대로예요. 결과 파일을 쓰는 성장 영상은 기본 서버만 만들어요.
- **늘릴 때**는 GPU 서버를 하나 더 만들고 `GPU_INSTANCE_ID`에 쉼표로 이어 적어요. 밀린 사진이 `GPU_START_AT`장이 되면 적힌 서버를 한꺼번에 켜요. 켜지는 데 45초쯤 걸려서, 두 번째를 늦게 켜면 사진이 거의 끝난 때에 붙어요. GPU 서버는 끄기 시작하면 완전히 꺼질 때까지 6분 반쯤 다시 켤 수 없어요. 그래서 `GPU_LAST_STOP_AFTER=480`을 적어 마지막 한 대는 8분 동안 켜 둬요. 하나가 꺼지는 중에 또 몰리면 켜져 있는 서버가 바로 받아요. 하루에 켜 두는 시간(`GPU_DAILY_MINUTES`)은 켜진 대수만큼 빨리 차요. `policy.json`의 대상과 아래 `yuchion.exports`에도 한 줄씩 더해요.

**붙이기.** 기본 서버의 보안그룹에서 5432·6379·2049를 GPU 서버의 보안그룹(새로 만들어요)에만 열고, 같은 서브넷에 `g4dn.xlarge`를 만들어요. AWS 관리 권한이 있는 컴퓨터에서 실행해요.

```bash
ami=$(aws ssm get-parameter --query Parameter.Value --output text \
  --name /aws/service/deeplearning/ami/x86_64/base-oss-nvidia-driver-gpu-ubuntu-24.04/latest/ami-id)
aws ec2 run-instances --image-id "$ami" --instance-type g4dn.xlarge --key-name "$KEY_NAME" \
  --subnet-id "$SUBNET_ID" --security-group-ids "$GPU_SECURITY_GROUP" \
  --instance-initiated-shutdown-behavior stop \
  --metadata-options HttpTokens=required,HttpPutResponseHopLimit=1 \
  --block-device-mappings '[{"DeviceName":"/dev/sda1","Ebs":{"VolumeSize":75,"VolumeType":"gp3","VolumeInitializationRate":300}}]' \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=yuchion-gpu}]' 'ResourceType=volume,Tags=[{Key=Name,Value=yuchion-gpu}]'
```

**`VolumeInitializationRate`를 빼지 않아요.** 이미지에서 새로 만든 디스크는 처음 읽는 자리마다 AWS 저장소에서 가져와서 아주 느려요. 이 값을 적으면 만들자마자 AWS가 초당 300MiB로 디스크를 미리 채워요. 75GB면 5분쯤이고, 값은 한 번에 약 $0.31이에요(서울, GB당 $0.0041). 얼마나 채웠는지는 `aws ec2 describe-volume-status --volume-ids <디스크 ID>`의 `InitializationStatusDetails`에 나와요.

이미 만든 서버라면 디스크를 한 번 통째로 읽어 두면 돼요. 한 줄로 읽으면 몇 시간이 걸릴 수 있어서 여러 갈래로 나눠 읽어요.

```bash
sudo apt-get install -y fio
sudo fio --name=warm --filename="/dev/$(lsblk -no PKNAME "$(findmnt -no SOURCE /)")" --readonly --rw=read --bs=1M --iodepth=64 --ioengine=libaio --direct=1
```

기본 서버에는 `infra/gpu-worker/policy.json`(적어 둔 GPU 서버 켜기·끄기만)을 넣은 IAM 역할을 붙여요. 파일의 `ACCOUNT_ID`와 `GPU_INSTANCE_ID` 두 곳을 실제 값으로 바꿔서 넣어요. **역할을 붙이기 전에 메타데이터 홉 제한을 1로 바꿔요.** 2면 컨테이너 안에서도 역할의 열쇠를 가져갈 수 있어요. 그다음 `.env.server`에 `GPU_LINK_IP`와 `GPU_INSTANCE_ID`를 적고 아래를 실행해요. DB·Redis 컨테이너가 새로 만들어져서 잠깐 끊겨요.

```bash
# AWS 관리 권한이 있는 컴퓨터
aws ec2 modify-instance-metadata-options --instance-id "$BASE_ID" --http-tokens required --http-put-response-hop-limit 1

# 기본 서버. GPU_IP는 GPU 서버의 사설 주소예요. 비어 있으면 폴더가 아무에게나 열리니 멈춰요.
: "${GPU_IP:?GPU 서버의 사설 주소를 넣어 주세요}"
sudo apt-get update -q && sudo apt-get install -y nfs-kernel-server unzip
curl -fsSo /tmp/awscli.zip https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip
unzip -q /tmp/awscli.zip -d /tmp && sudo /tmp/aws/install --update   # /usr/local/bin/aws
# 다시 켜질 때 사설 주소가 늦게 잡혀도 DB·Redis 컨테이너가 뜨게 해요. 없으면 서비스 전체가 못 뜰 수 있어요.
echo 'net.ipv4.ip_nonlocal_bind=1' | sudo tee /etc/sysctl.d/90-yuchion.conf && sudo sysctl -q --system
sudo install -d -o ubuntu /srv/yuchion-gpu && sudo mkdir -p /etc/exports.d
media=$(sudo docker volume inspect -f '{{.Mountpoint}}' yuchion-server_media_data)
printf '%s\n' "/srv/yuchion-gpu $GPU_IP(ro,sync,no_subtree_check,no_root_squash)" \
  "${media:?} $GPU_IP(ro,sync,no_subtree_check)" | sudo tee /etc/exports.d/yuchion.exports
sudo exportfs -ra
infra/team-server/deploy.sh   # /srv/yuchion-gpu/app과 ready가 생겨요

# GPU 서버. BASE_IP는 기본 서버의 사설 주소, BASE_MEDIA는 위 media 값이에요.
: "${BASE_IP:?기본 서버의 사설 주소를 넣어 주세요}" "${BASE_MEDIA:?위 media 값을 넣어 주세요}"
sudo apt-get update -q && sudo apt-get install -y nfs-common
printf '%s\n' "BASE_IP=$BASE_IP" "BASE_MEDIA=$BASE_MEDIA" | sudo tee /etc/yuchion-gpu.env
sudo mount -t nfs4 -o ro "$BASE_IP:/srv/yuchion-gpu" /mnt   # 파일 두 개만 가져오고 바로 떼요
sudo install -m 755 /mnt/app/infra/gpu-worker/worker.sh /usr/local/bin/yuchion-gpu-worker
sudo install -m 644 /mnt/app/infra/gpu-worker/yuchion-gpu-worker.service /etc/systemd/system/
sudo umount /mnt
sudo systemctl daemon-reload && sudo systemctl enable --now yuchion-gpu-worker   # 이미지를 만들고 일꾼을 띄워요

# 다시 기본 서버. 켜고 끄기를 시작해요.
sudo install -m 644 infra/gpu-worker/yuchion-gpu-switch.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now yuchion-gpu-switch
```

사진 폴더를 따로 둔 공유 저장소로 옮겼다면 GPU 서버의 `/etc/yuchion-gpu.env`에 `MEDIA_SOURCE`로 그 경로를 적어요. GPU 서버가 같이 정리할 사진 수는 같은 파일의 `GPU_WORKER_CONCURRENCY`(기본 8)예요. 쌓인 사진 500장을 정리하는 시간이 4장보다 9% 짧았어요([잰 값](../data/evaluation/결정_근거/2026-12-23/GPU_서버_동시_장수/README.md)). DB 연결(`DB_POOL_SIZE`)은 8장까지 모자라지 않게 잡아 뒀어요.

**첫 켜기 확인.** 일꾼이 뜨면 GPU 서버를 한 번 껐다가 다시 켜 봐요. 켠 뒤 1분 안에 `docker logs yuchion-gpu-worker-media-1`에 `ready`가 새로 찍혀야 해요. 디스크를 안 채운 서버는 처음 켤 때 2분 46초가 걸렸어요. 몰린 사진을 기본 서버가 다 끝낸 뒤에야 GPU 서버가 준비될 수 있어요.

**너무 오래 켜져 있으면 스스로 꺼지게 하기.** 스위치와 일꾼이 둘 다 고장 나도 요금이 계속 나가지 않게, GPU 서버 안에 시간 제한을 하나 더 둬요. 켤 때마다 처음부터 세요.

```bash
# GPU 서버. 저장소의 infra/aws/max-on.sh를 옮겨 와서 한 번만 실행해요.
sudo bash max-on.sh 4h                              # 추가 서버(5-10)는 16h
systemctl list-timers yuchion-max-on.timer          # 언제 꺼질지 나와요. 없애려면 sudo bash max-on.sh off
```

시간이 되면 하던 사진을 마치고 꺼지고, 남은 사진은 기본 서버가 이어서 정리해요. 사진 700장을 정리하는 도중에 꺼지게 해 봤을 때 잃거나 두 번 처리한 사진은 없었어요([잰 값](../Docs/Step4/T55_실행증거/자원/server_guard/README.md)). 이미지를 만드는 도중이면 거기서 멈추고, 다음에 켜질 때 다시 만들어요. 켜 둔 시간이 이미 제한을 넘었으면 실행하자마자 꺼져요. AWS CloudWatch 알람으로 끄는 방법은 쓰지 않아요. 알람은 상태가 바뀔 때만 서버를 꺼서, 꺼진 뒤 바로 다시 켜지면 두 번째부터 끄지 않았어요.

**확인.** 언제 켜고 껐는지는 기본 서버의 `journalctl -u yuchion-gpu-switch`, 일꾼은 GPU 서버의 `journalctl -u yuchion-gpu-worker`에 남아요. `.env.server`에서 `GPU_START_AT` 같은 값을 바꾸면 `sudo systemctl restart yuchion-gpu-switch`로 다시 읽게 해요. `PHOTO_AI_BACKEND`처럼 사진 정리가 읽는 값을 바꿨다면 `infra/gpu-worker/share.sh pause`와 `publish`를 차례로 실행해야 GPU 일꾼에게도 전해져요.

**기본 서버의 기종 바꾸기.** `infra/gpu-worker/resize.sh`가 기종과 환경 파일을 같이 바꿔요. 컨테이너 한도가 기종마다 달라서, 바꿀 기종에 맞춘 환경 파일(`.env.server.4core`처럼)을 먼저 서버에 만들어 둬요. 서비스가 몇 분 끊기고, 자리가 없는 기종이면 다음에 적은 기종으로 켜요. 배포·백업·복원이 돌고 있으면 5분까지 기다렸다가 시작하고, 서버가 꺼질 때까지 새 배포가 끼어들지 못하게 잠가 둬요. 끊지 않고 바꾸려면 5-12를 써요.

**떼기.** `sudo systemctl disable --now yuchion-gpu-switch`로 멈추고 GPU 서버를 끈 뒤, `.env.server`의 `GPU_LINK_IP`를 비우고 배포해요. 그다음 `/etc/exports.d/yuchion.exports`를 지우고 `sudo exportfs -ra`, `sudo rm -rf /srv/yuchion-gpu`를 실행해요. 이 폴더가 남아 있으면 `restore.sh`가 계속 시작하지 않아요. IAM 역할과 보안그룹 규칙도 지워요.

**롤백·복원 전에는 GPU 일꾼부터 멈춰요.** `infra/gpu-worker/share.sh pause`를 실행하면 GPU 일꾼이 하던 사진을 마치고 멈추고, 다시 켜지지도 않아요. 누가 붙어 있는지 DB와 Redis에 물어보기 때문에 둘 중 하나라도 꺼져 있으면 멈춰요. `infra/team-server/compose.sh up -d db redis`로 띄우고 다시 해요. `restore.sh`는 이걸 안 하면 시작하지 않아요. 커밋을 되돌렸거나 복원을 마쳤다면 다 뜬 뒤 `infra/gpu-worker/share.sh publish`로 그 판의 코드를 내보내요. `:prev`로 되돌린 때는 내보내지 않아요(7-1). 5-8이 없던 판으로 되돌릴 때는 publish 대신 '떼기'를 따라요.

### 5-9. 서버를 늘릴 때

평소에는 꺼 둬요. `SCALE_OUT`이 비어 있으면 지금처럼 서버 한 대로 돌고 비용도 늘지 않아요. 순서는 **① 저장소를 밖으로 → ② 추가 서버 → ③ 앞단 목록**이에요. ①만 켜도 돼요.

| `SCALE_OUT`에 적는 말 | 바뀌는 것 | 같이 적는 값 |
|---|---|---|
| `db` | 서버 안 DB를 띄우지 않아요 | `DATABASE_URL=postgresql://…/yuchion?sslmode=require` |
| `redis` | 서버 안 Redis를 띄우지 않아요 | `CELERY_BROKER_URL=rediss://…:6379/0?ssl_cert_reqs=required` |
| `media` | 사진 폴더를 여러 서버가 같이 쓰는 NFS로 바꿔요 | `MEDIA_NFS_HOST` |
| `node` | **추가 서버에만** 적어요. 마이그레이션·시드·주기 작업(beat)·화면은 띄우지 않아요 | `NODE_IP`(그 서버의 사설 주소), `COMPOSE_PROFILES`(`api`, `worker`, `api,worker` 중 하나) |

**① 저장소를 밖으로.** RDS PostgreSQL 16, ElastiCache Redis(클러스터 모드 끔, TLS 켬), EFS를 같은 VPC에 만들고 보안그룹에서 우리 서버만 5432·6379·2049에 들어오게 해요. 옮기는 동안 서비스가 멈춰요. 사진이 134MB일 때 74초였어요. 잰 값과 한 달 비용은 [저장소를 AWS 관리형으로 옮기면](../Docs/Step4/T55_실행증거/자원/managed/README.md)에 있어요.

```bash
cd "$CHECKOUT_DIR"
E=infra/team-server/.env.server; P=$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' $E)
C="docker compose --env-file $E -f compose.yaml -f infra/team-server/compose.server.yaml"
infra/backup/backup.sh                          # 옮기기 전 백업
$C stop api worker worker-media beat            # 새 글이 들어오지 않게 멈춰요
# .env.server에 SCALE_OUT="db redis media"와 위 표의 주소를 적어요.
$C exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges' |
  docker run --rm -i pgvector/pgvector:pg16 psql "$(sed -n 's/^DATABASE_URL=//p' $E)" -v ON_ERROR_STOP=1 --single-transaction -q
$C -f infra/scale/media.yaml create worker-media   # 공유 사진 볼륨을 만들어요
docker run --rm -v ${P}_media_data:/from:ro -v ${P}_media_shared:/to --entrypoint cp pgvector/pgvector:pg16 -a /from/. /to/
infra/team-server/deploy.sh
$C stop db redis                                # 안쪽 DB·Redis를 꺼요. 볼륨은 되돌릴 때를 위해 남겨 둬요.
```

**② 추가 서버.** 같은 커밋을 받고 기본 서버의 `.env.server`를 그대로 복사한 뒤 네 줄만 바꿔요. 배포는 늘 기본 서버가 먼저예요. 기본 서버가 DB를 새 판으로 올린 다음 추가 서버를 올려요.

```bash
# 추가 서버의 .env.server
SCALE_OUT="db redis media node"
COMPOSE_PROFILES=api,worker
NODE_IP=<추가 서버의 사설 주소>
infra/team-server/deploy.sh                     # 기본 서버와 같은 명령이에요
```

DB 연결은 프로세스마다 최대 `DB_POOL_SIZE` + 10개예요. 서버를 늘릴 때마다 전체 합이 DB 한도를 넘지 않는지 봐요. 계산은 [배포 아키텍처의 '더 커지면'](../Docs/Step5/T66_배포_아키텍처.md#더-커지면-무엇이-먼저-막히나요)에 있어요.

**바쁠 때만 켜고 싶으면** 손으로 배포하는 대신 5-10처럼 붙여요. 저장소를 밖으로 뺀 뒤에도 GPU 서버(5-8)와 추가 서버(5-10)의 켜고 끄기, 배포할 때 잠깐 비키기가 그대로 돌아요. 밖에 있는 것의 주소는 추가 서버에 그대로 전해져요. GPU 서버에는 EFS를 직접 붙이고 `/etc/yuchion-gpu.env`에 그 경로를 `MEDIA_SOURCE`로 적어요.

**③ 앞단 목록.** 기본 서버의 `/etc/caddy/Caddyfile`에서 API로 보내는 `reverse_proxy` 한 줄을 [`infra/scale/Caddyfile`](scale/Caddyfile)의 `reverse_proxy { … }` 묶음으로 바꾸고, `{$API_UPSTREAMS…}` 자리에 `127.0.0.1:18000 <추가 서버 사설 주소>:18000`을 적어요. 도메인과 화면 주소 쪽은 그대로 둬요. 추가 서버의 API 포트는 보안그룹에서 기본 서버만 들어오게 해요. 답이 없는 서버는 빼고 보내요.

**되돌리기**

- 추가 서버: `API_UPSTREAMS`에서 주소를 빼고 앞단을 다시 읽힌 다음, 추가 서버에서 `docker stop --time 120 $(docker ps -q)`로 하던 일을 마치게 하고 꺼요.
- 저장소: 위 ①을 거꾸로 해요. api·worker를 멈추고, 밖의 DB를 `pg_dump`로 받아 비운 안쪽 DB에 넣고, `_media_shared`를 `_media_data`로 복사한 뒤 `SCALE_OUT=`으로 비우고 배포해요. 안쪽에 남은 볼륨은 옮기던 날의 자료라서 그대로 켜면 그 뒤의 글이 없어요.

**알아 둘 것**

- `SCALE_OUT`을 켜면 `infra/backup/backup.sh`는 멈춰요. 안쪽에 남은 옛 자료를 받고 백업됐다고 알지 않게 하려는 거예요. DB는 RDS 자동 백업, 사진은 EFS 백업을 켜요.
- HTTPS 앞단·화상 상담·주기 작업은 기본 서버에 하나만 있어요. 이 서버가 멈추면 서비스가 멈춰요.
- 서버마다 따로 기억하는 값이 두 가지 있어요. QA 오류 목록은 요청을 받은 서버에만 보여요. 정리하다 실패한 사진은 다른 서버가 한 번 더 해 볼 수 있지만 사진마다 DB 잠금이 있어 두 번 저장되지 않아요.
- 서버와 NFS 사이는 암호화되지 않아요. 같은 VPC 안에서만 써요.
- 모니터링 프로필(`monitoring`)은 안쪽 DB·Redis를 보도록 되어 있어 `db`·`redis`와 같이 켤 수 없어요.

### 5-10. 바쁠 때만 추가 서버 켜기

밤과 주말에는 기본 서버 한 대로 돌고, 평일 낮과 바빠질 때에는 추가 서버(`yuchion-node`)를 켜서 API와 worker를 나눠 맡겨요. DB·Redis·사진 폴더는 기본 서버 것을 사설 주소로 같이 써요. `NODE_IP`를 비워 두면 아무것도 바뀌지 않아요.

| 언제 | 무엇을 |
|---|---|
| 최근 1분 평균 CPU가 `NODE_START_AT`(50%)을 넘거나, 문의·알림장 줄이 `NODE_QUEUE_AT`(20건) 이상 밀릴 때 | 추가 서버를 켜요. 준비가 끝나면 앞단이 5초 안에 알아채고 요청을 나눠 보내요 |
| CPU가 `NODE_STOP_BELOW`(30%) 아래로 `NODE_STOP_AFTER`(600초) 이어질 때 | 추가 서버를 꺼요. 하던 일을 마친 뒤 꺼져요 |
| 하루에 켜 둔 시간이 `NODE_DAILY_MINUTES`(240분)를 넘을 때 | 끄고, 다음 날까지 켜지 않아요. 배포하는 동안은 세지 않고, 새 이미지를 만드는 중이면 25분까지 기다렸다가 꺼요 |
| `NODE_KEEP_ON`에 적은 요일과 시간 | 한가해도 켜 둬요. 아래 '정한 시간에는 켜 두기'를 봐요 |
| 배포할 때 | 추가 서버가 하던 일을 마치고 DB 연결을 다 끊은 뒤에 DB를 새 판으로 올려요. 배포가 끝나면 새 판으로 다시 붙고, 한가하면 꺼요. 배포가 실패하면 빠진 채로 남고, 켜져 있던 추가 서버는 다음 배포가 끝날 때까지 스위치가 끄지 않아요. 바로 다시 배포하지 않을 거면 손으로 꺼요 |

기준을 이렇게 정한 근거와 잰 값은 [서버를 한 대 더 켜면](../Docs/Step4/T55_실행증거/자원/scale_out/README.md)에 있어요. 네 명이 화면을 열어 보는 정도(API CPU 8%)로는 켜지지 않아요.

- **CPU는 두 가지를 보고 큰 쪽을 써요.** 하나는 기본 서버 전체, 하나는 API예요. API는 프로세스가 하나라 서버의 코어가 남아 있어도 한 코어를 다 쓰면 화면이 느려져요. 그래서 API는 한 코어를 100%로 봐요. API를 둘 띄웠으면(5-11) 둘의 평균이에요.
- **끄는 기준은 나눠 받은 뒤의 CPU보다 낮게 둬요.** 높게 두면 바쁜데도 꺼졌다가 다시 켜지기를 되풀이해요. API를 둘 띄운 서버는 추가 서버가 셋 중 하나만큼 가져가서 53%가 40%로 내려가요. 그래서 30%면 돼요. API가 하나면 절반쯤으로 내려가니 `NODE_STOP_BELOW=20`으로 낮춰요.
- **추가 서버가 없어도 서비스는 돌아요.** 못 켜지거나 도중에 죽으면 앞단이 기본 서버로만 보내요. 전원이 갑자기 끊기면 그 서버가 하던 문의와 사진은 잃지 않지만 10분쯤 늦을 수 있어요.
- **켜진 채로 남지 않아요.** 기본 서버가 10분 동안 안 보이면 추가 서버가 스스로 꺼져요. 켜진 시간의 제한도 따로 둬요. `max-on.sh 16h`를 추가 서버에서 실행해요(5-8). 평일 낮에 켜 두기로 해도 모자라지 않게, 그 시간(10시간 20분)과 하루 한도(4시간)를 더한 것보다 길게 잡은 값이에요.
- **판이 어긋나지 않아요.** 추가 서버는 기본 서버가 배포를 마치고 내보낸 코드와 설정만 써요.

**정한 시간에는 켜 두기.** 팀 서버는 `infra/team-server/.env.server`에 `NODE_KEEP_ON="2-3 08:30-18:30"`을 적어 화·수 낮에 켜 둬요(2027-01-01 확인, 발표 주간 1/5·1/6). `1-5`는 평일 전체를 켜는 예시예요. 월요일이 1이고 한국 시각이에요. 비워 두면 바쁠 때만 켜요.

- **켜 두는 까닭**: 추가 서버는 켜기로 한 뒤 22~26초가 지나야 요청을 받아요. 그래서 한꺼번에 왔다가 금방 끝나는 문의는 나눠 맡지 못해요. 켜 두면 처음부터 같이 받아요. 문의 16건과 같이 몰린 휴대폰 사진 80장이 51초에서 37초로 빨라졌어요(마지막 사진이 도착한 때부터 끝까지, 3회 중앙값).
- **비워 두면**: 월 $54.5를 아끼지만 문의 답이 늦어져요. 휴대폰 사진 500장, 서로 다른 문의 16건, 화면을 여는 20명이 한꺼번에 몰리면 켜 둘 때 평균 10.5초, 꺼 둘 때 13.3초예요(3회 중앙값). 꺼 두면 예전 8코어 서버(11.5초)의 1.1배 안이라는 기준을 못 지켜요. 화면은 꺼 둬도 정한 선(286ms)을 지켰어요. 자세한 값은 [서버 구성을 바꾼 이유](../Docs/Step5/서버_구성을_바꾼_이유.md)에 있어요.

- **적은 시각에는 이미 요청을 받고 있게 5분 앞서 켜요.** 켜기로 한 뒤 받기 시작하기까지 23초 걸렸어요.
- **그 시간 안에는 한가해도 끄지 않고, 꺼져 있으면 1분 안에 다시 켜요.** 손으로 꺼 두려면 스위치부터 멈춰요.
- **끝나는 시각이 지나면** 평소처럼 `NODE_STOP_AFTER`(600초) 동안 한가한지 보고 꺼요.
- **하루 한도(`NODE_DAILY_MINUTES`)에 세지 않아요.** 그 밖의 시간에 바빠서 켠 시간만 세요.
- 배포·복원하는 동안에는 이 시간이어도 켜지 않고, 끝나면 다시 켜요.
- 공휴일은 따로 보지 않아서 평일이면 켜져요. 자정을 넘기는 시간은 적을 수 없어요.
- 평일 10시간이면 한 달(22일)에 $55쯤이에요(`m7i.xlarge` 시간당 $0.2478로 계산).

값을 바꾼 뒤에는 `sudo systemctl restart yuchion-node-switch`로 다시 읽게 하고 `journalctl -u yuchion-node-switch -n 3`을 봐요. 모양이 틀리면 스위치가 뜨지 않고 이유를 적어요.

**① 서버 만들기.** 기본 서버와 같은 서브넷에 Ubuntu 24.04 `m7i.xlarge`를 `yuchion-node` 이름으로 만들고 Docker를 깔아요. 스스로 꺼질 때 동작은 `stop`이에요. 보안그룹은 새로 만들어요.

| 보안그룹 | 열 포트 | 들어올 수 있는 곳 |
|---|---|---|
| 기본 서버 | 5432 · 6379 · 2049 | 추가 서버의 보안그룹 |
| 추가 서버 | 18000 | 기본 서버의 보안그룹 |

기본 서버 준비(메타데이터 홉 1, NFS 서버, AWS CLI, `ip_nonlocal_bind`)는 5-8의 붙이기와 같아요. 이미 했다면 건너뛰어요. IAM 역할에는 [`policy.json`](gpu-worker/policy.json)의 `Resource`에 추가 서버를 한 줄 더해요. 켜고 끄는 권한만 있으면 돼요.

**② 기본 서버에서 내보내기.** `.env.server`에 `GPU_LINK_IP`(기본 서버의 사설 주소), `NODE_IP`(추가 서버의 사설 주소), `NODE_INSTANCE_ID`, `DB_MAX_CONNECTIONS=300`을 적어요. `GPU_LINK_IP`는 이름과 달리 추가 서버에도 써요. DB·Redis를 이 주소로 열고, `deploy.sh`도 이 값이 있을 때만 코드와 설정을 내보내요. 그래서 GPU 서버를 안 쓰더라도 적어요.

```bash
cd "$CHECKOUT_DIR"; NODE_IP=$(sed -n 's/^NODE_IP=//p' infra/team-server/.env.server | tr , ' ')
: "${NODE_IP:?추가 서버의 사설 주소를 넣어 주세요}"   # 비어 있으면 폴더가 아무에게나 열리니 멈춰요
sudo install -d -o ubuntu /srv/yuchion-gpu /srv/yuchion-node && sudo mkdir -p /etc/exports.d
media=$(sudo docker volume inspect -f '{{.Mountpoint}}' yuchion-server_media_data)
for ip in $NODE_IP; do
  printf '%s\n' "/srv/yuchion-node $ip(ro,sync,no_subtree_check,no_root_squash)" "${media:?} $ip(rw,sync,no_subtree_check,no_root_squash,insecure)"
done | sudo tee /etc/exports.d/yuchion-node.exports
sudo exportfs -ra   # insecure는 1024번보다 큰 포트로 붙는 것을 받는다는 뜻이에요. 들어올 수 있는 곳은 추가 서버뿐이에요
infra/team-server/deploy.sh   # DB·Redis 컨테이너가 새로 만들어져서 잠깐 끊겨요
```

**③ 추가 서버 준비.** 여기까지 하면 추가 서버가 스스로 코드를 받아 이미지를 만들고 떠요. 첫 번은 몇 분 걸려요.

```bash
# 추가 서버. BASE_IP는 기본 서버의 사설 주소예요.
sudo apt-get install -y nfs-common rsync
echo "BASE_IP=$BASE_IP" | sudo tee /etc/yuchion-node.env
sudo mkdir -p /mnt/yuchion-node && sudo mount -t nfs4 -o ro "$BASE_IP:/srv/yuchion-node" /mnt/yuchion-node
sudo install -m 755 /mnt/yuchion-node/app/infra/scale/node.sh /usr/local/bin/yuchion-node
sudo install -m 644 /mnt/yuchion-node/app/infra/scale/yuchion-node.service /etc/systemd/system/
sudo systemctl enable --now yuchion-node
journalctl -fu yuchion-node   # "api·worker를 띄웠어요"가 나오면 준비된 거예요
```

**④ 앞단과 스위치.** 먼저 `/etc/caddy/Caddyfile`을 복사해 두고 5-9의 ③처럼 바꿔요. 그다음 스위치를 켜요. 추가 서버가 꺼져 있을 때도 주소를 그대로 둬요. 답이 없는 서버는 앞단이 빼고 보내요.

```bash
for ip in $NODE_IP; do curl -fsS "http://$ip:18000/health"; done   # 추가 서버가 답하는지 먼저 봐요
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
sudo install -m 644 infra/scale/yuchion-node-switch.service /etc/systemd/system/
sudo systemctl enable --now yuchion-node-switch
```

**확인.** 언제 켜고 껐는지는 기본 서버의 `journalctl -u yuchion-node-switch`에 남아요. `NODE_START_AT` 같은 값을 바꾸면 `sudo systemctl restart yuchion-node-switch`로 다시 읽게 해요.

**떼기.** 아래 순서로 하면 요청이 끊기지 않아요. 저장소를 옮긴 적이 없어서 자료는 그대로예요.

1. `sudo systemctl disable --now yuchion-node-switch`
2. 복사해 둔 Caddyfile로 되돌리고 `sudo systemctl reload caddy`
3. 추가 서버를 꺼요. 하던 일을 마치고 꺼져요.
4. `.env.server`의 `NODE_IP`·`NODE_INSTANCE_ID`를 비우고 배포해요. GPU 서버도 안 쓰면 `GPU_LINK_IP`도 비워요.
5. `/etc/exports.d/yuchion-node.exports`를 지우고 `sudo exportfs -ra`, 보안그룹의 세 포트도 닫아요.

**롤백·복원 전에는 추가 서버부터 멈춰요.** GPU 서버와 같은 명령이에요(5-8). `infra/gpu-worker/share.sh pause`를 실행하면 추가 서버도 하던 일을 마치고 빠지고, 스위치가 다시 켜지도 않아요.

**두 대 이상 붙이기.** `NODE_IP`와 `NODE_INSTANCE_ID`에 같은 순서로 쉼표로 이어 적고(`NODE_IP=10.0.0.5,10.0.0.6`), 추가 서버마다 ①과 ③을 되풀이하고, ②를 다시 실행하고, 앞단 목록에 주소를 더해요. 역할의 `Resource`에도 한 줄씩 더해요. 바빠지면 한 대를 켜고, 2분 뒤에도 바쁘면 한 대를 더 켜요. 한가해지면 모두 꺼요. `NODE_KEEP_ON`에 적은 시간에는 한가해져도 첫째 서버는 켜 둬요. DB 연결이 모자라지 않게 `DB_MAX_CONNECTIONS`를 먼저 올려요(5-9). DB·Redis·사진을 밖에 두고 두 대로 켜고 끄기를 확인했어요([잰 값](../Docs/Step4/T55_실행증거/자원/outside_stores/README.md)).

**AWS Auto Scaling과 비교.** 지금은 추가 서버가 한 대라 켜고 끄는 스크립트 하나로 충분하고, 꺼 둔 동안에는 디스크 값만 들어요. 추가 서버가 세 대를 넘거나 기본 서버까지 여러 대로 두게 되면 5-9처럼 저장소를 밖으로 빼고 Auto Scaling과 로드밸런서로 옮겨요.

### 5-11. 끊기지 않게 배포하기

API를 둘 띄우고 배포할 때 하나씩 바꿔요. 하나가 새 판으로 바뀌는 동안 다른 하나가 답해요. API 프로세스가 둘이라 화면이 몰릴 때 코어도 두 개를 써요. 잰 값은 [API를 둘 띄우고 하나씩 바꾸면](../Docs/Step4/T55_실행증거/자원/rolling_api/README.md)에 있어요.

**켜기.** 두 번째 API를 먼저 띄우고, 답하는 것을 본 다음 앞단에 더해요. 이 순서면 켜는 동안에도 끊기지 않아요. `DB_MAX_CONNECTIONS`가 200보다 작으면 300으로 먼저 적고 배포해 둬요. 그 배포는 DB가 새로 떠서 잠깐 끊겨요.

```bash
cd "$CHECKOUT_DIR"
sed -i '/^COMPOSE_PROFILES=/{/api2/!s/$/,api2/}' infra/team-server/.env.server   # worker,api2가 돼요
GIT_SHA=$(git rev-parse HEAD) DEPLOYED_AT=$(date -Iseconds) infra/team-server/compose.sh up -d --no-deps --no-build --wait api2
curl -fsS http://127.0.0.1:18001/health
```

그다음 `/etc/caddy/Caddyfile`을 복사해 두고 두 곳을 바꾼 뒤, `sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy`로 다시 읽혀요.

- API로 보내는 곳: 5-9의 ③ 묶음으로 바꾸고 주소에 `127.0.0.1:18000 127.0.0.1:18001`을 적어요.
- 화면으로 보내는 곳: 아래처럼 `lb_try_duration`을 더해요. 화면 서버가 새로 뜨는 1~2초 동안 요청이 실패하지 않고 기다려요.

```
reverse_proxy 127.0.0.1:15173 {
	lb_try_duration 10s
}
```

**배포할 때 고르는 법.** `deploy.sh`가 새 이미지로 DB를 보고 스스로 골라요.

| 이번 배포에 | 하는 일 |
|---|---|
| 새 마이그레이션이 없어요 | 하나씩 바꿔요 |
| 새 마이그레이션이 있고, 파일마다 `OLD_CODE_OK = True`가 적혀 있어요 | DB를 먼저 올리고 하나씩 바꿔요 |
| 적혀 있지 않은 파일이 하나라도 있어요 | `api2`와 일꾼(worker·worker-media·beat)을 먼저 멈추고 올려요. 일꾼이 하던 일을 마치게 60초까지 기다리고, 그동안은 `api`가 답해요. 그다음 `api`를 바꾸는 15초쯤 끊겨요 |

`OLD_CODE_OK = True`는 마이그레이션 파일의 `revision` 아래에 적어요. **옛 코드가 새 DB에서도 그대로 도는 것을 확인했을 때만** 적어요. 잊고 안 적어도 잠깐 끊길 뿐 잘못되지는 않아요.

| 적어도 돼요 | 적으면 안 돼요 |
|---|---|
| 새 표, 비어도 되거나 기본값이 있는 새 열 | 열·표를 지우거나 이름을 바꾸기 |
| 고를 수 있는 값을 더 늘린 제약 | 옛 코드가 넣는 값을 막는 제약, 기본값 없는 `NOT NULL` 열 |

큰 표를 오래 잠그는 변경(전체 행 고쳐 쓰기, `CONCURRENTLY` 없는 인덱스)은 하나씩 바꿔도 그동안 요청이 기다려요. 이런 배포는 표시를 적지 말고 사람이 적은 때에 해요.

**새 판이 안 뜨면** 배포가 거기서 멈추고, 아직 안 바꾼 옛 API가 계속 답해요. 고친 판을 다시 배포하면 안 뜬 쪽부터 바꿔서 이때도 끊기지 않아요. 7-1의 `:prev`로 되돌릴 때도 하나씩 바꿔요.

```bash
docker tag yuchion-api:prev yuchion-api:local
for api in api2 api; do
    infra/team-server/compose.sh exec -T $api touch /tmp/leaving; sleep 10   # 앞단이 뺄 때까지 기다려요
    infra/team-server/compose.sh up -d --no-deps --no-build --wait $api && sleep 10
done
```

**메모리와 DB 연결.** API가 하나 더 떠서 메모리를 그만큼 더 쓰고, DB 연결도 최대 `DB_POOL_SIZE` + 10개 늘어요.

**끄기.** 켤 때의 반대 순서예요. 앞단에서 `127.0.0.1:18001`을 빼고 다시 읽힌 다음, `COMPOSE_PROFILES`에서 `api2`를 지우고 `docker stop -t 40 yuchion-server-api2-1 && docker rm yuchion-server-api2-1`을 실행해요.

### 5-12. 기본 서버를 끊지 않고 바꾸기

기본 서버의 기종을 바꾸거나 새 서버로 옮길 때 써요. **서버를 껐다 켜지 않고, 새 서버를 옆에 다 띄워 확인한 뒤 손님만 옮겨요.** 쓰는 사람에게는 딱 한 번, 옮기는 순간의 요청이 3~4초 늦게 답하는 것으로 보여요. 껐다 켜는 방법(5-8의 `resize.sh`)은 서비스가 1분 38초 끊겨서, 새 서버를 못 띄울 때만 써요.

```text
평소      손님 → 옛 앞단 → 옛 API → 옛 DB ──실시간 복제──▶ 새 DB(읽기만)   새 API는 미리 떠서 기다려요
옮길 때   손님 → 옛 앞단(요청을 붙잡고 기다림)              새 DB가 주인이 돼요
옮긴 뒤   손님 → 옛 앞단 → 새 API → 새 DB   그다음 공인 주소를 새 서버로   손님 → 새 앞단 → 새 API
```

[`infra/cutover/cutover.sh`](cutover/cutover.sh)가 순서대로 해요. 서버가 아니라 AWS 관리 권한과 SSH 열쇠가 있는 컴퓨터에서 돌려요. 기본 서버에 고정 공인 주소(EIP)가 있어야 해요. 서버의 코드는 `~/yuchion`, 앞단은 `caddy` 컨테이너, 화상은 `~/jitsi`에 있다고 보고 만들었어요. 서버가 이미 죽었으면 이 방법을 쓸 수 없으니 [복구 안내](recovery/README.md)를 봐요.

```bash
mkdir -p ~/yuchion-cutover && cp infra/cutover/cutover.env.example ~/yuchion-cutover/cutover.env   # 값을 채워요
cutover() { infra/cutover/cutover.sh "$1" ~/yuchion-cutover/cutover.env; }
cutover prepare    # 새 서버를 띄우고 따라가게 해요. 서비스에는 변화가 없어요
cutover check      # 모두 '맞음'인지 봐요
cutover switch     # 옮겨요
cutover after      # rules·spare·slots·hba가 0이고 tunnel이 inactive면 돼요
```

그만두려면 옮기기 전에는 `cancel`, 옮긴 뒤에는 `rollback`이에요. 며칠 지켜보고 괜찮으면 `finish`로 옛 서버를 꺼요. 아래는 스크립트가 하는 일과 그 이유예요.

**① 새 서버를 미리 준비해요(`prepare`).** 이때는 서비스에 아무 변화가 없어요.

| 무엇을 | 어떻게 | 왜 |
|---|---|---|
| 서버 | 기본 서버의 이미지(AMI, 재부팅 없이)로 띄워요 | `.env.server`·인증서·화상·SSH 키가 똑같아요 |
| 처음 켤 때 | Docker가 뜨기 전에 `yuchion-server-*` 컨테이너의 자동 시작을 꺼요. cloud-init의 `ssh_deletekeys`는 `false` | 이미지 속 beat·worker가 저절로 떠서 알림을 두 번 보내지 않게 해요 |
| 디스크 | 띄울 때 `VolumeInitializationRate=300`을 줘요(1GB에 $0.0041) | 이미지로 만든 디스크는 처음 읽는 자리가 1초에 7MB로 느려요. 미리 채우면 2~3분이면 돼요 |
| DB | `pg_basebackup -R -X stream -C -S`로 옛 DB의 실시간 복제본을 만들어요 | 옛 DB는 `pg_hba.conf` 한 줄과 reload만 있으면 되고 재시작하지 않아요 |
| Redis | `REPLICAOF`로 옛 Redis를 따라가요 | 줄에 선 작업이 그대로 넘어와요 |
| 사진 | `rsync -a --delete`를 되풀이해요. **방향은 늘 옛 서버에서 새 서버로** | 거꾸로 돌리면 방금 올린 사진이 지워져요 |
| API | 복제본 위에 하나를 미리 띄워요(마이그레이션·시드 없이) | 정식 API는 시드 때문에 뜨는 데 30초쯤 걸려요 |

복제본의 `DB_MAX_CONNECTIONS`는 옛 DB보다 작으면 뜨지 않아요. 두 서버의 커밋과 이미지도 같아야 해요. 옮기는 동안 자동 배포는 멈춰 둬요. **API를 둘 띄웠으면(5-11) `api2`를 먼저 끄고, 다 옮긴 뒤 새 서버에서 다시 켜요.** 둘째 API가 남아 있으면 옛 DB에 계속 써요.

**② 옮겨요(`switch`).**

1. 옛 worker·beat를 정상 종료해요. 하던 일은 마치고, 새 일은 줄에 남아요.
2. 앞단이 요청을 붙잡게 해요. 설정을 다시 읽히는 순간에 막 맺은 연결은 버려지니, 그 0.5초 동안 새 연결의 첫 패킷만 받지 않아요(손님 쪽이 1초 뒤 저절로 다시 보내요). Caddy의 API 줄에 `lb_try_duration 40s`를 넣고 아직 닫힌 새 서버 포트로 보내면, 오류를 내지 않고 열릴 때까지 기다려요.
3. 받아 둔 요청이 끝나면 옛 API를 멈추고(`docker pause`) 옛 DB를 정상 종료해요. 두 DB가 같이 쓰는 순간이 없어요.
4. 새 DB·Redis가 마지막 위치까지 따라온 것을 확인하고, 사진을 한 번 더 맞춘 뒤 `pg_promote`로 새 DB를 주인으로 만들어요.
5. 새 API가 답하는지 보고 포트를 열어요. 붙잡혀 있던 요청이 여기서 답을 받아요.
6. 공인 주소(EIP)를 새 서버로 옮겨요. 이때 오가던 연결이 끊기지 않게, 새 서버가 주소를 옮기기 전에 맺은 연결(SYN 없이 들어온 443 패킷)만 옛 서버로 건네줘요. 이것 없이 옮기면 그 순간 오가던 요청이 실패하거나 오래 멈춰요. 두 서버끼리만 통하는 임시 보안그룹이 필요하고, 새 서버의 source/dest check를 잠깐 꺼요. 끝나면 규칙을 지우고 다시 켜요.
   새 서버가 밖에서 10초 안에 답하지 않으면 주소를 바로 되돌려요. 옛 앞단이 새 API로 넘겨 주고 있어서 그동안에도 서비스는 돼요.
7. 새 서버에서 worker·beat와 정식 API를 띄우고, 다 뜬 뒤에만 앞단을 그쪽으로 돌려요. 뜨는 중인 컨테이너의 포트로 보내면 쓰기 요청이 502가 나요. **beat는 4번에서 DB를 맞춘 뒤에만 켜요.** 매일 05:40에 도는 정리가 DB에 없는 사진 파일을 지우기 때문에, 옛 DB에 붙은 채로 켜 두면 그 뒤에 올린 사진이 지워져요.

**③ 되돌려요.** 새 API를 열기 전에 어긋나면 스크립트가 알아서 돌아가요. 그 뒤에는 `rollback`을 돌려요.

| 언제 | 어떻게 | 자료 |
|---|---|---|
| 새 API를 열기 전 | 새 API를 먼저 끄고, 옛 DB를 켜고 옛 API를 `docker unpause`해요. 붙잡힌 요청도 옛 서버가 답해요 | 새 API 기록에 `/api/` 요청이 한 줄도 없을 때만 돌아가요. 한 건이라도 답했으면 그 글은 새 DB에만 있어요 |
| 새 API를 연 뒤 | 두 서버의 역할을 바꿔 ①과 ②를 똑같이 해요. 옛 서버가 새 서버의 복제본이 된 다음 옮겨요 | 새 서버에 쌓인 글·사진까지 옮겨져요. 옛 DB를 그냥 켜면 그 뒤의 글이 없어요 |

옛 서버는 끄기만 하고, 며칠 지켜본 뒤에 지워요.

**잰 결과** (m7i.xlarge 두 대, 1초에 읽기 4건·쓰기 1건을 계속 보내면서)

| 방향 | 실패 | 가장 오래 기다린 요청 | 요청을 붙잡은 시간 | 유실 · 중복 |
|---|---|---|---|---|
| 옛 → 새 | 0 / 600건 | 2.9초 | 2.5초 | 0 · 0 |
| 새 → 옛(되돌리기) | 0 / 720건 | 2.9초 | 2.7초 | 0 · 0 |
| 옛 → 새, GPU 서버가 사진을 정리하는 도중 | 0 / 1,020건 | 2.9초 | 2.6초 | 0 · 0 (사진 435장) |

팀 서버는 12/23 05:27에 이 방법으로 바꿨어요. 요청을 붙잡은 시간은 2.6초였고, 밖에서 보낸 읽기 290건 중 1건이 실패했어요. 잰 값과 근거, 그 1건의 이유는 [기본 서버를 끊지 않고 바꾸면](../Docs/Step4/T55_실행증거/자원/cutover/README.md)에 있어요.

요청을 붙잡고 있는 동안 새 DB가 죽거나 새 API의 포트가 안 열리게도 해 봤어요. 둘 다 옛 서버가 이어받았고, 실패와 유실은 0건, 가장 오래 기다린 요청은 4.7초였어요.

- **화상 상담 중에는 옮기지 않아요.** 영상이 끊겨요. 앞단의 화상 연결 수가 0인지 먼저 봐요.
- 옮기는 순간 6초 넘게 올리고 있던 큰 파일은 실패할 수 있어요. 다시 올리면 돼요. 사람이 적은 시간에 해요.
- 서버가 이미 느리면 붙잡힌 요청도 그만큼 오래 걸려요. 받은함 카드가 1,100개 쌓여 목록이 느려진 상태로 옮겼을 때는 23초까지 기다렸어요.
- **GPU 서버와 추가 서버(5-8, 5-10)는 옮긴 뒤에 새로 붙여요.** 먼저 옛 서버의 IAM 역할을 새 서버에도 붙여요(`aws ec2 associate-iam-instance-profile --instance-id <새 서버> --iam-instance-profile Name=<역할 이름>`). 새 서버에서 5-8과 5-10의 폴더 내보내기를 하고, 서버마다 `BASE_IP`를 고쳐요. 명령은 [복구 안내의 ⑤](recovery/README.md)와 같아요.

## 6. 배포 확인

API 기준 주소를 `API_BASE_URL`, 웹 주소를 `WEB_BASE_URL`로 정해요.
API 기준 주소는 `/health`·`/api/v1/...` 앞까지예요. 경로 접두사가 있다면 앞단도 똑같이 연결해요.

```bash
tools/smoke.sh "$API_BASE_URL"
# 필요하면 SMOKE_LOGIN_ID·SMOKE_PASSWORD·SMOKE_NOTE_DATE·SMOKE_TIMEOUT을 지정해요.
```

smoke는 health → 담임 로그인 → 반 아이 목록 → 알림장 초안 생성 → succeeded 상태 →
아이별 알림장 목록을 확인해요. 실패하면 0이 아닌 종료 코드를 돌려줘요.
기본값은 `teacher01`·`demo1234`·한국 날짜 오늘·시간 제한 180초예요.
실제 그래프로 검사한다면 `SMOKE_TIMEOUT`을 모델 대기 시간에 맞게 늘려요.
모든 출력에는 `[TEST]`가 붙고 토큰·비밀번호는 출력하지 않아요.

**이 검사는 초안을 만들어요.** 가상 데이터가 있는 데모 환경에서 실행해요.
같은 반·날짜 입력이 있으면 기존 입력을 조회하므로 새 생성까지 보려면 빈 날짜를 골라요.
확인·보내기는 실행하지 않아요. mock·DB 모두 같은 스크립트를 써요.

| 확인 항목 | 방법 | 기대 결과 |
|---|---|---|
| API 상태 | `curl "$API_BASE_URL/health"` | `{"status":"ok"}` |
| 웹 접속 | 브라우저로 `$WEB_BASE_URL` | 첫 화면 표시 |
| 원장 화면 (T53 구현 후) | 같은 웹 URL에서 원장 계정으로 로그인 | 원장 화면이 표시되고 역할별 접근이 적용됨 |
| 핵심 흐름 | `tools/smoke.sh "$API_BASE_URL"` | 로그인·아이 목록·초안 상태·알림장 목록 통과 |
| 리소스 | `docker stats --no-stream`, `uptime`, `free -h` | CPU·메모리 사용량 기록 (T30 기록 대상, 아래 실측) |

**지금 서버(m7i.xlarge)의 메모리.** 휴대폰 사진 500장, 문의 16건, 화면을 여는 20명이 한꺼번에 몰렸을 때 컨테이너마다 가장 많이 쓴 값은 api 하나에 995MiB, worker 920MiB, worker-media 1,395MiB였어요. 서버에 남은 메모리는 가장 적을 때 9,631MiB예요(3회 가운데 가장 나쁜 값). 한도는 api 3,072MiB, worker와 worker-media가 4,096MiB예요.

**예전 서버 실측 (c7i.2xlarge, 2026-12-22 20:43).** 가상 원 하나에서 사진 정리·영상·알림장·문의를 차례로 시키며 쟀어요. 걸린 시간의 전후 비교와 재는 방법은 [측정 기록](../Docs/Step4/T55_실행증거/자원/server_c7i/README.md)에 있어요.

| 컨테이너 메모리 최고 | t3.large | c7i.2xlarge | 한도 |
| --- | ---: | ---: | ---: |
| api | 1099MiB | 1010MiB | 3072MiB |
| worker | 1118MiB | 1173MiB | 4096MiB |
| worker-media | 1237MiB | 1679MiB | 4096MiB |
| db | 284MiB | 501MiB | 없음 |
| beat | 46MiB | 47MiB | 없음 |
| redis | 10MiB | 16MiB | 없음 |
| web | 5MiB | 17MiB | 없음 |

서버에 남은 메모리는 가장 적을 때 t3.large 3216MiB, c7i.2xlarge 10456MiB였어요. 사진 120장을 정리하는 동안 서버 전체 CPU는 평균 88.1%에서 50.5%가 됐어요(모든 vCPU를 합쳐 100%).

**첫 서버 실측 (T30, 2026-11-26, t3.large).** worker-media가 생기기 전 기록이에요. 컨테이너 6개(api·worker·beat·web·db·redis)와 앞단 Caddy가 다 떠 있는 상태예요. 잰 시각을 칸마다 적었어요.

| 항목 | 15:50 쉬는 중 (`7ad4939`) | 15:50 문의 1건 처리 중 | 19:37 쉬는 중 (`49edbe5`, 배포 직후) |
| --- | --- | --- | --- |
| 부하 평균(1·5·15분, vCPU 2개) | 0.19 · 0.36 · 0.42 | — | 0.33 · 0.25 · 0.25 |
| api 컨테이너 CPU | 0.2% | 15~30% | 0.17% |
| 메모리(서버 전체, `free`의 used) | 1.1GiB / 7.6GiB | 큰 차이 없음 | 1.1GiB / 7.6GiB |

| 컨테이너 메모리(`docker stats`) | 16:52 | 19:37 (배포 직후) |
| --- | --- | --- |
| worker | 약 1GiB | 117MiB |
| api | 120MiB | 79MiB |
| db | 62MiB | 41MiB |
| beat | 46MiB | 46MiB |
| redis | 7MiB | 7MiB |
| web | 5MiB | 3MiB |
| caddy(앞단) | — | 17MiB |
| 합 | 약 1.2GiB | 약 310MiB |

서버 전체 사용량(`free`의 used)에는 컨테이너 말고 OS·도커 몫도 들어가서, 19:37처럼 컨테이너 합보다 커요. 16:52의 worker 약 1GiB는 오후에 작업이 몰린 뒤 잰 값이라 일하는 중 최대치로 보고, 쉬는 중 값은 19:37을 써요. 어느 쪽이든 vCPU 2개에 부하 평균이 0.5 아래이고 메모리도 6GiB 넘게 남아서, 이때는 사양을 올리지 않았어요. 12월에 얼굴 찾기와 성장 영상이 들어오며 사진 정리가 CPU를 오래 쓰게 되어 12/22에 c7i.2xlarge로 올렸고, 12/23에 지금 구성으로 바꿨어요.

smoke는 웹·TLS·모바일을 검증하지 않아요. 화면은 브라우저로 따로 확인해요.

## 7. 롤백 · 백업

### 7-1. 롤백 (코드)
현재 이미지 레지스트리(ECR)를 쓰지 않으므로 커밋 기준으로 되돌립니다.
배포 담당자가 백업·마이그레이션 호환성을 확인한 뒤 진행해요.
이미 스키마가 바뀌었다면 코드만 되돌려서 복구된다고 가정하지 않아요.
롤백에서는 `git pull`을 하는 배포 스크립트 대신 같은 Compose 옵션으로 직접 기동해요.
GPU 서버를 붙인 서버라면(5-8) 먼저 `infra/gpu-worker/share.sh pause`를 실행해요. 아래처럼 커밋을 되돌린 때만 다 뜬 뒤 `share.sh publish`를 실행해요.

```bash
git log --oneline -5           # 정상이던 커밋 확인
git checkout <정상 커밋>
infra/team-server/compose.sh up -d --build
tools/smoke.sh "$API_BASE_URL"
```
`TODO`: ECR 도입 시 이미지 태그 기준 롤백으로 변경

**바로 직전 판으로 되돌리기.** `deploy.sh`는 새로 빌드하기 전에 api·web의 지금 돌고 있는 판을 `:prev` 태그로 남겨요. 뜨지 못한 새 판에는 찍지 않아서, 실패한 배포를 다시 돌려도 되돌릴 판이 그대로예요. 새 판이 뜨지 않으면 다시 빌드하지 말고 그 태그를 원래 이름으로 돌려 기동해요. 스키마가 바뀐 배포였다면 위와 같이 호환성부터 확인해요. 아래 이미지 이름은 기본값(`API_IMAGE` 없음, 프로젝트 `yuchion-server`)이에요.

```bash
docker tag yuchion-api:prev yuchion-api:local
docker tag yuchion-server-web:prev yuchion-server-web:latest
infra/team-server/compose.sh up -d --no-build
tools/smoke.sh "$API_BASE_URL"
```

`:prev`로 되돌렸다면 `share.sh publish`를 실행하지 않아요. 작업 폴더에는 아직 새 판의 코드가 있어서 GPU 서버만 새 판으로 돌게 돼요. 멈춘 채로 두면 기본 서버가 사진을 정리하고, 다음에 정상으로 배포할 때 다시 켜져요.

**성장 영상 줄 `video`가 없던 판으로 되돌릴 때.** 옛 일꾼은 `video` 줄을 보지 않아요. 아래를 `(nil)`이 나올 때까지 되풀이해서 남은 영상을 옛 줄로 옮겨요.

```bash
infra/team-server/compose.sh exec -T redis redis-cli LMOVE video media LEFT RIGHT
```

`infra/team-server/compose.sh`가 없던 판을 checkout했다면 같은 자리에 `docker compose --env-file infra/team-server/.env.server -f compose.yaml -f infra/team-server/compose.server.yaml`을 써요.

**새 판이 DB를 먼저 올려놓고 꺼졌을 때.** API는 켜질 때 마이그레이션 → 시드 → 서버 순서로 가요. 그래서 마이그레이션은 끝났는데 시드나 서버에서 꺼지면, DB는 이미 새 판이라 옛 이미지(`:prev`)가 그 판을 몰라서 못 떠요. 위의 `:prev` 되돌리기와 자동 배포의 '직전 이미지로 되돌리기'가 둘 다 안 통하는 경우예요(12/01 #433: DB가 0031까지 올라간 뒤 시드에서 꺼짐). 알아보는 법은 자동 배포 알림이 '복구 실패'이고 api 로그에 `Can't locate revision`이 보이는 거예요. 이때는 아래 순서로 해요.

1. **고쳐서 앞으로 가요(기본).** 원인을 고친 PR을 머지하면 자동 배포가 새 이미지를 올려요. DB는 이미 올라가 있어서 그대로 뜨고 데이터도 그대로예요. #433을 이렇게 풀었어요. 고치는 동안 서버는 내려가 있으니 #일반에 먼저 알려요.
2. **바로 못 고치면 DB를 한 판 내리고 `:prev`로 가요.** 먼저 `infra/backup/backup.sh`로 지금 상태를 받아 둬요. 그다음 새 이미지로 DB를 직전 판까지 내리고, 7-1의 `:prev` 명령으로 기동해요. 내릴 때 새 판이 만든 열·표와 그 안의 데이터는 지워져요. 이 길은 팀 서버에서 아직 해 본 적이 없어서, 발표 직전처럼 급할 때만 써요.
3. **2가 실패하면 배포 전 백업으로 복원해요.** `:prev` 태그를 먼저 원래 이름으로 돌린 뒤 `restore.sh`를 돌려요. 복원 4단계가 그때의 api 이미지로 마이그레이션을 올리기 때문에, 순서가 바뀌면 DB가 다시 새 판으로 올라가요. 백업 뒤에 쌓인 데이터는 사라져요.

```bash
# 2. 직전 판 번호 확인 → 새 이미지로 내리기 → :prev로 기동
docker run --rm --entrypoint python yuchion-api:prev -m alembic -c apps/api/alembic.ini heads
infra/team-server/compose.sh run --rm --no-deps -T --entrypoint python api -m alembic -c apps/api/alembic.ini downgrade <직전 판>
# 이어서 위 '바로 직전 판으로 되돌리기' 명령 네 줄
```

자동 배포는 올리기 전에 백업을 받지 않아요. 그래서 마이그레이션이 들어간 PR은 머지하기 전에 배포 담당자가 `infra/backup/backup.sh`를 먼저 돌려요. PR에서는 CI가 빌드한 이미지로 DB를 붙여 서버를 켜 보므로(`Build api image`의 Boot 단계), 시드가 꺼지는 문제는 머지 전에 걸려요.

### 7-2. DB·사진 백업 · 복원
배포하기 전에 먼저 `infra/backup/backup.sh`로 백업을 받아요. DB 덤프와 사진 볼륨, 그리고 만든 시각과 커밋, alembic 판이 `backups/<UTC 시각>/` 폴더 하나에 함께 들어가요.
보관 개수(`BACKUP_KEEP`, 기본 7)를 넘는 옛 폴더는 지워져요. 환경 파일과 Compose 옵션은 배포 스크립트와 같은 기본값을 써요.
복원은 배포 담당자가 대상 서버와 백업 폴더를 확인한 뒤에 진행해요. `restore.sh`를 `--yes` 없이 돌리면 할 일만 보여 줘요.
복원 순서와 복원 뒤에 다시 적용하는 법, 사진 정리는 [infra/backup/README.md](backup/README.md)를 봐요.

```bash
# 백업
infra/backup/backup.sh
# 복원: 할 일을 먼저 확인한 뒤 --yes로 실행해요.
infra/backup/restore.sh backups/<시각>
infra/backup/restore.sh backups/<시각> --yes
# 다른 환경 파일을 쓰면 백업은 첫 번째, 복원은 두 번째 인자로 넘겨요.
# infra/backup/backup.sh "$SERVER_ENV_FILE"
# infra/backup/restore.sh backups/<시각> "$SERVER_ENV_FILE" --yes
```

### 7-3. 매일 디스크 스냅샷 · 서버 고장 알람

7-2의 백업은 같은 서버 디스크에 남아서, 디스크가 통째로 고장 나면 같이 없어져요. 그래서 AWS가 매일 새벽 04:30~05:30 사이에 기본 서버의 디스크를 통째로 찍어 7일 동안 보관하게 해요. 표 하나만 되살릴 때는 7-2가 편하니 둘 다 써요.

**켜기.** AWS 관리 권한이 있는 컴퓨터에서 한 번만 실행해요. `BASE_ID`는 기본 서버의 인스턴스 ID예요.

```bash
# 1. AWS가 스냅샷을 찍을 때 쓰는 역할
aws iam create-role --role-name yuchion-snapshot --assume-role-policy-document \
  '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"dlm.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
aws iam attach-role-policy --role-name yuchion-snapshot \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole
# 2. 기본 서버의 디스크에 이름표. 이 이름표가 있는 디스크만 찍어요
disk=$(aws ec2 describe-instances --instance-ids "$BASE_ID" --output text \
  --query 'Reservations[0].Instances[0].BlockDeviceMappings[0].Ebs.VolumeId')
aws ec2 create-tags --resources "$disk" --tags Key=yuchion-backup,Value=daily
# 3. 매일 찍고 7일 보관(시각은 UTC. 19:30이 한국 04:30)
aws dlm create-lifecycle-policy --description "yuchion daily" --state ENABLED \
  --execution-role-arn "$(aws iam get-role --role-name yuchion-snapshot --query Role.Arn --output text)" \
  --policy-details '{"PolicyType":"EBS_SNAPSHOT_MANAGEMENT","ResourceTypes":["VOLUME"],
    "TargetTags":[{"Key":"yuchion-backup","Value":"daily"}],
    "Schedules":[{"Name":"daily","CreateRule":{"CronExpression":"cron(30 19 * * ? *)"},
      "RetainRule":{"Interval":7,"IntervalUnit":"DAYS"},"TagsToAdd":[{"Key":"Name","Value":"yuchion-daily"}]}]}'
# 4. 기본 서버의 AWS 상태 검사가 3분 내리 실패하면 울리는 알람
aws cloudwatch put-metric-alarm --alarm-name yuchion-base-down --namespace AWS/EC2 --metric-name StatusCheckFailed \
  --dimensions Name=InstanceId,Value="$BASE_ID" --statistic Maximum --period 60 --evaluation-periods 3 \
  --threshold 1 --comparison-operator GreaterThanOrEqualToThreshold --treat-missing-data breaching
```

- **기본 서버를 바꾸면(5-12) 2번과 4번을 새 서버 ID로 다시 실행해요.** 저절로 넘어가지 않아요.
- **이 알람은 AWS 콘솔(CloudWatch)에서만 보여요.** 서버 기계가 고장 났는지 확인할 때 봐요. 서버는 살아 있는데 API만 멈춘 것은 못 잡아요.
- **디스코드 알림은 따로 있어요.** 저장소 밖(태웅이 따로 쓰는 서버)에서 1분마다 팀 서버의 주소를 불러 보고, 세 번 내리 답이 없으면 팀 디스코드에 알리게 해 뒀어요. 서버를 일부러 멈추거나 주소를 바꿀 때는 태웅에게 먼저 말해 주세요.
- 스냅샷 값은 한 달에 $4.9쯤으로 계산했어요. 디스크 40GB와 하루에 바뀐 양(배포가 많던 밤에 8시간 동안 9.7GB)으로 어림한 값이라, 배포가 잦으면 더 나와요.

**서버가 통째로 죽었을 때** 살리는 순서는 [복구 안내](recovery/README.md)에 있어요. 아래는 스냅샷이 제대로 되살아나는지 확인하는 방법이에요.

**되살리기 확인.** 스냅샷으로 새 디스크를 만들어 시험 서버에 붙이고, 그 안의 DB를 따로 띄워 확인해요. 기본 서버는 건드리지 않아요. 되살린 것으로 서비스를 켤 때는 DB와 사진을 같은 스냅샷으로 맞춘 뒤에 beat를 켜요(까닭은 5-12의 7번).

```bash
# AWS 관리 권한이 있는 컴퓨터. TEST_ID는 기본 서버와 같은 구역(AZ)에 있는 시험 서버예요
aws ec2 describe-snapshots --owner-ids self --filters Name=tag:Name,Values=yuchion-daily \
  --query 'sort_by(Snapshots,&StartTime)[].[SnapshotId,StartTime]' --output text
vol=$(aws ec2 create-volume --snapshot-id "$SNAPSHOT_ID" --availability-zone "$AZ" --volume-type gp3 \
  --volume-initialization-rate 300 --query VolumeId --output text)
aws ec2 wait volume-available --volume-ids "$vol"
aws ec2 attach-volume --volume-id "$vol" --instance-id "$TEST_ID" --device /dev/sdf

# 시험 서버. DISK는 lsblk에 새로 보이는 디스크의 첫 파티션이에요(예: /dev/nvme1n1p1)
sudo mkdir -p /mnt/restore && sudo mount "$DISK" /mnt/restore
docker run -d --name restore-db \
  -v /mnt/restore/var/lib/docker/volumes/yuchion-server_postgres_data/_data:/var/lib/postgresql/data pgvector/pgvector:pg16
docker exec restore-db psql -U yuchion -d yuchion -c 'select count(*) from requests'
# 사진은 /mnt/restore/var/lib/docker/volumes/yuchion-server_media_data/_data에 있어요
```

글과 사진을 올리는 도중에 찍은 스냅샷으로 되살려 봤어요. DB가 스스로 복구하고 떴고, 문의 545건·카드 577장·사진 1,301장이 찍을 때와 같았어요. 사진은 파일 내용까지 모두 맞았어요. 스냅샷이 완성된 뒤 확인을 마치기까지 1분 16초 걸렸어요. 이 확인은 손으로 찍은 스냅샷으로 했고, 매일 자동으로 찍히는 스냅샷은 만들어지는 것까지 봤어요. 원본은 [잰 값](../Docs/Step4/T55_실행증거/자원/server_guard/README.md)에 있어요.

## 8. 모바일 앱 배포 (compose와 별개)

> Capacitor 8.6.3과 `apps/web/android/` 프로젝트가 레포에 있습니다(앱 ID `kr.co.yuchion.app`, 최소 SDK 24, 목표 SDK 36, 자바 21). 빌드에는 Android Studio(Android SDK)가 필요합니다.

### 8-1. 공통
- `VITE_API_BASE_URL`을 **운영 https 주소**로 지정해서 웹 빌드
- 앱 버전 번호 규칙: `TODO`
- 설치 채널·버전·날짜를 기록 (T72·T77 기록 대상)

### 8-2. Android (APK)
```bash
cd apps/web
npm ci
VITE_API_BASE_URL=<운영 https 주소> VITE_DEMO_ACCOUNTS=false npm run android:sync   # 웹 빌드 + cap sync android
npm run android:open    # Android Studio 열기
# Android Studio → Build → Generate Signed Bundle / APK
```
- 테스터용 APK는 `VITE_DEMO_ACCOUNTS=false`로 빌드 (시연 계정·QA 도구 숨김)
- 앱 안 화면 주소는 `https://localhost`입니다. 팀 서버 `CORS_ORIGINS`에 이 주소를 추가해야 API가 열립니다.
- 서명 키(keystore)와 `keystore.properties`는 **레포에 올리지 않음**(android/.gitignore에서 제외), 지혜가 따로 보관
- `android/app/src/main/assets/public`(웹 빌드 복사본)은 커밋하지 않음
- 배포: 서명 APK 공유 / Play 비공개 테스트 (승인 시)

### 8-3. iOS (TestFlight, 예정)
```bash
cd apps/web
npm run build
npx cap sync ios
# Xcode → Product → Archive → App Store Connect 업로드
```
- 배포: App Store Connect → TestFlight → 테스터 이메일 초대
- 필요: **Mac**(담당 `TODO`), **Apple Developer 계정**(연 $99, 명의 `TODO`), **HTTPS 서버**

## 9. 트러블슈팅

| 증상 | 확인할 것 |
|---|---|
| 외부에서 접속 안 됨 | 보안그룹 인바운드 포트, `docker compose ps` 상태 |
| 웹은 뜨는데 데이터가 안 나옴 | `VITE_API_BASE_URL`이 localhost로 빌드되지 않았는지 |
| 앱에서만 API 실패 (iOS) | 서버가 https인지 |
| api가 바로 종료됨 | `docker compose logs api`, `.env`의 `DATABASE_URL` |
| 메모리 부족으로 컨테이너 재시작 | `docker stats`, 인스턴스 사양 상향 검토 |

`TODO`: 실제 배포하면서 겪은 문제를 추가합니다.

## 10. 변경 이력

| 날짜 | 작성자 | 내용 |
|---|---|---|
| 2026-11-17 | `TODO` | 초안 작성 |
| 2026-11-20 | 태웅 | 기존 구조를 복원하고 환경변수·배포·확인·롤백 절차를 서버 Compose·스크립트에 맞췄어요. |
| 2026-11-23 | 태웅 | 7-2의 수동 `pg_dump`·`psql` 절차를 사진까지 받는 백업·복원 스크립트로 바꿨어요. |
| 2026-11-24 | 태웅 | 5-4에 요청 처리 AI(`ANSWER_WRITER`)를 켜는 조건, 켜고 끄는 법, 이상 신호를 더하고, Compose가 이 값을 api·worker에 넘기게 했어요. |
| 2026-11-24 | 태웅 | 5-5에 팀 서버에서 켜 두는 값(감독 모델·요청 그래프·법령 키·협업 그래프·임베딩)과 꺼졌을 때 달라지는 점을 적고, Compose가 `REQUEST_COLLAB_GRAPH`·`EMBEDDING_MODEL`·`LANGSMITH_TRACING`을 넘기게 했어요. |
| 2026-11-25 | 태웅 | 5-5에 LangSmith 추적을 켠 상태와 무엇이 남는지 추가 |
| 2026-11-25 | 태웅 | 5-5의 LangSmith 설명을 기능별 묶음(요청 처리·알림장 초안·문의 답변 초안)으로 고침 |
| 2026-11-26 | 태웅 | 1장 EC2 사양·주소·브랜치를 채우고, 5-2에 팀 서버 자동 반영, 5-5 협업 그래프 켬(#356 뒤), 6장에 CPU·메모리 실측(T30)을 더함 |
| 2026-11-27 | 태웅 | 5-5 머리 문장의 '협업 그래프만 꺼 둬요'를 지금 상태(11/26부터 켬)로 고침 |
| 2026-12-01 | 태웅 | 회원가입 제공자 7개 환경값·Compose 공통 전달, 가상 원 시연·CSV 적재·실제 국세청/카카오 준비와 실제 문자 미지원 범위를 적었어요. |
| 2026-12-01 | 태웅 | 알림장 사진 0033·활동 글 제안 제공자와 모델 설정, 가상 원 제한·이름만 추적·대표 사진 파일 권한·30초 실패 처리를 적었어요. |
| 2026-12-03 | 태웅 | 7-1에 새 판이 DB를 먼저 올려놓고 꺼졌을 때의 순서(앞으로 가기 / DB 내리고 `:prev` / 백업 복원)를 더했어요(#433). CI가 빌드한 이미지로 서버를 켜 보는 검사도 같이 넣었어요. |
| 2026-12-09 | 태웅 | LangSmith 추적을 계정 여러 곳에 함께 쌓는 `LANGSMITH_RUNS_ENDPOINTS`를 Compose 공통 전달·환경값 표·5-5에 더했어요. |
| 2026-12-22 | 태웅 | 4장 표에 서버 코어·메모리에 맞추는 값(작업 동시 수, 얼굴 찾기 동시 수·스레드, 영상·검색 모델 스레드, DB 연결 수, 컨테이너 CPU·메모리 한도)을 더했어요. 비워 두면 전과 같아요. |
| 2026-12-22 | 태웅 | 5-5의 LangSmith 묶음에 `상담 요약`을 더하고, 묶음에 남는 것(이름·오류 종류)을 적었어요. |
| 2026-12-22 | 태웅 | 5-6에 성장 영상 줄 `video`와 되돌릴 때 비울 줄을 적었어요. |
| 2026-12-23 | 태웅 | 5-8에 사진이 몰릴 때만 GPU 서버를 켜고 끄는 법, 붙이기·떼기, 롤백 전에 할 일을 더했어요. `GPU_LINK_IP`를 비우면 전과 같아요. |
| 2026-12-23 | 태웅 | 5-9에 DB·Redis·사진 폴더를 밖으로 빼고 서버를 늘리는 법과 되돌리는 법을 더했어요. 켜지 않으면 전과 같아요. |
| 2026-12-23 | 태웅 | 5-10에 바쁠 때만 추가 서버를 켜고 끄는 법, 붙이기·떼기, AWS Auto Scaling과의 비교를 더했어요. `NODE_IP`를 비우면 전과 같아요. |
| 2026-12-23 | 태웅 | 5-8 붙이기에 GPU 서버를 만드는 명령(디스크를 AWS가 미리 채우게 하는 값)과 첫 켜기 확인을 더했어요. Redis도 DB처럼 끊긴 연결을 빨리 버려요. |
| 2026-12-23 | 태웅 | 5-11에 API를 둘 띄우고 하나씩 바꿔서 끊기지 않게 배포하는 법을 더했어요. `COMPOSE_PROFILES`에 `api2`가 없으면 전과 같아요. |
| 2026-12-23 | 태웅 | 5-12에 기본 서버를 끊지 않고 새 서버로 바꾸는 법과 되돌리는 법, 잰 값을 더했어요. |
| 2026-12-23 | 태웅 | 5-8의 GPU 서버가 같이 정리하는 사진 수 기본값을 8장에서 4장으로 바꿨어요. |
| 2026-12-23 | 태웅 | 사진 한 장에 드는 CPU를 줄인 뒤 다시 재서, 5-8의 GPU 서버가 같이 정리하는 사진 수 기본값을 4장에서 8장으로 바꿨어요. |
| 2026-12-23 | 태웅 | 5-10에 정한 요일과 시간에는 추가 서버를 켜 두는 `NODE_KEEP_ON`을 더했어요. 비우면 전과 같아요. |
| 2026-12-23 | 태웅 | GPU 서버의 사진 일꾼이 받은 메모리를 다시 쓰게 하고, 아이 분류기를 스레드 하나로 배우게 했어요. 따로 적을 환경 값은 없어요. |
| 2026-12-23 | 태웅 | 5-10의 추가 서버가 전원이 갑자기 끊겼다 켜질 때, Docker가 먼저 띄운 옛 컨테이너를 바로 끄게 했어요. 따로 적을 환경 값은 없어요. |
| 2026-12-23 | 태웅 | 7-3에 매일 디스크 스냅샷과 서버 고장 알람을 켜는 법·되살리는 법을, 5-8·5-10에 너무 오래 켜진 서버가 스스로 꺼지게 하는 `infra/aws/max-on.sh`를 더했어요. |
| 2026-12-23 | 태웅 | 4장 표에 큰 사진을 절반 크기로 푸는 `PHOTO_HALF_OVER`를 더했어요. 0이면 전처럼 원래 크기로 풀어요. |
| 2026-12-23 | 태웅 | 5-10의 추가 서버를 켜는 기준(`NODE_START_AT`)을 70%에서 50%로 낮췄어요. `.env.server`에 값을 적어 둔 서버는 그 값을 바꿔야 적용돼요. 5-11에 API를 둘로 처음 바꿀 때의 순서를 더했어요. |
| 2026-12-23 | 태웅 | 매일 05:40에 화면에서 사라진 사진·영상 파일을 지워요. 5-12와 7-3에 DB를 먼저 맞춘 뒤 beat를 켜라고 적었어요. |
| 2026-12-23 | 태웅 | 5-10의 `NODE_KEEP_ON`은 선택이라고 고쳤어요. 팀 서버는 비워 두고 바쁠 때만 추가 서버를 켜요. `.env.server.example`의 동시 수·CPU·DB 연결 값을 지금 팀 서버(`m7i.xlarge`)에 맞췄어요. 문의·알림장은 24개까지 같이 하고, GPU 서버는 사진이 70장 밀리면 켜요. |
| 2026-12-23 | 태웅 | 5-8에서 GPU 서버를 여러 대 적으면 한꺼번에 켜게 바꿨어요. 마지막 한 대를 더 켜 두는 `GPU_LAST_STOP_AFTER`를 더했어요. 한 대만 쓰고 이 값을 안 적으면 켜는 때와 기다리는 초가 전과 같아요. 사진이 계속 오는 동안에는 안 끄고, 일꾼이 뜨자마자 죽기를 되풀이하면 GPU 서버를 꺼요. |
| 2026-12-23 | 태웅 | 서버가 통째로 죽었을 때 살리는 순서를 [recovery/README.md](recovery/README.md)에 더했어요. 배포와 복원은 이제 서로 끝나기를 기다려요([backup/README.md](backup/README.md)). |
| 2026-12-23 | 태웅 | DB·Redis·사진을 서버 밖으로 빼도 GPU 서버와 추가 서버의 켜고 끄기가 그대로 돌아요(5-9). 추가 서버를 여러 대 적을 수 있어요(5-10). 한 대만 적으면 켜고 끄는 때가 전과 같아요. |
| 2026-12-23 | 태웅 | 추가 서버를 평일 08:30~18:30에 켜 두기로 바꿨어요(5-10, `NODE_KEEP_ON`). 팀 서버에는 11:26부터 적용했어요. 사진 500장과 서로 다른 문의 16건이 같이 몰리는 시험에서, 꺼 둔 채로는 문의 답이 정한 기준보다 늦었어요. |
| 2026-12-23 | 태웅 | 1~3장·5-2·5-3·5-6·6장을 지금 팀 서버(`m7i.xlarge`, API 둘)에 맞췄어요. 자동 배포와 디스코드 알림이 어디서 도는지, 멈추려면 누구에게 말하면 되는지를 5-2와 7-3에 적었어요. |
| 2026-12-23 | 태웅 | 서버를 켜고 끄거나 배포·백업·복원할 때 드물게 터질 구멍을 막았어요. 배포가 켠 GPU·추가 서버도 한가해지면 꺼요(5-8, 5-10). 실패한 배포를 다시 돌려도 `:prev`가 덮이지 않아요(7-1). 옛 코드가 못 버티는 DB 변경이면 일꾼도 먼저 멈춰요(5-11). 백업과 기종 바꾸기도 배포가 끝나기를 기다려요. |
