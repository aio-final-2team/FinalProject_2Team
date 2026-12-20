# 등록 API에 넣은 얼굴로 같은 반 사진을 다시 찾아요

**실제 등록 API를 거친 갤러리는 장면 정답률 71.0%(157/221), 잘못 붙은 태그 1/165건이었어요.** 기준 2장 71.9%(159/221), 예전 오프라인 평균 방식 74.2%(164/221)보다 낮았어요. 이번 가상 영상 표본으로 실제 등록 API가 인식률을 높였다고 말할 수 없어요.

`2026-12-14_얼굴_등록_영상`의 가상 아이 21명·등록 JPEG 450장·시험 사진 133장을 그대로 사용해요. 기준 2장(A)과 예전 방향별 평균(H)은 원본 `measure_enroll.py`를 직접 실행해 먼저 대조해요. 새 측정은 실제 `POST /api/v1/children/{child_id}/face-enrollment` → 처리 이력 → `face_gallery`에 저장된 결과만 읽어서 같은 `decide()`에 넣어요. 검출기 대역은 쓰지 않아요.

| 아이마다 넣은 얼굴 | 평균 갤러리 수 | 장면 정답률 | 흐림 재현율 | 잘못 붙음 / 자동 태그 | 명단 밖 사진에 붙음 |
| --- | ---: | ---: | ---: | ---: | ---: |
| A 기준 2장 | 2.0 | 71.9% (159/221) | 15.1% (8/53) | 1/168 | 0 |
| H 기준 2장 + 예전 오프라인 방향 평균 | 6.3 | 74.2% (164/221) | 17.0% (9/53) | 0/173 | 0 |
| 실제 API: 기준 2장 + 등록 성공분 | 3.4 | **71.0% (157/221)** | 13.2% (7/53) | 1/165 | 0 |

이 표의 `results.json`은 좌표 검증을 추가하기 전 측정 기록이에요. [API 재생 코드](../2026-12-17_등록_API/measure.py)의 `slot_metadata()`는 슬롯 대표 좌표를 보내며, [기준 비교 코드](../2026-12-17_등록_기준비교/measure.py)는 21명 등록 결과·환경·입력 해시·지표가 기존 API JSON과 같은지 `assert actual == expected`로 검사해요. [방향 시험](../../../../tests/unit/test_mt_face_direction_security.py)의 `test_measurement_replay_uses_valid_slot_coordinates`는 대표 좌표가 현재 좌표 검증을 통과하는지 확인해요.

원출력과 아이별 상태·사용 장수·실패 코드는 [results.json](results.json)에 있어요. API 등록은 **6/21명 성공**, **8명 장수 부족**, **7명 방향 부족**이었어요. 성공한 6명은 등록 평균이 정확히 5개씩 생겼고, 나머지 15명은 기존 기준 2개만 남았어요. 전체 갤러리는 72개예요.

## 등록 기준 20장·5묶음의 근거

20장은 [화면 초안](../../../../Docs/Step2/얼굴_등록_화면_초안.md)에서 정한 값이에요. 같은 가상 아이 21명으로 장수·방향 하한을 각각 바꾼 [등록 하한 비교와 같은 아이 방향 분리 실험](../2026-12-21_등록_하한_비교/README.md)을 추가했어요. 아래 숫자는 [새 결과 JSON](../2026-12-21_등록_하한_비교/results.json)에서 가져왔어요.

| 장수/방향 하한 | 등록 | 평균 갤러리 | 장면 | 흐림 | 오탐/자동 태그 | 0.99 거부 | 실패 장수/방향 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20/4 | 6/21 | 3.429 | 157/221 | 7/53 | 1/165 | 0 | 8/7 |
| 20/3 | 13/21 | 4.762 | 152/221 | 8/53 | 1/161 | 0 | 8/0 |
| 15/4 | 6/21 | 3.429 | 157/221 | 7/53 | 1/165 | 0 | 1/14 |
| 15/3 | 20/21 | 6.095 | 161/221 | 9/53 | 0/170 | 0 | 1/0 |

방향 수는 정면을 제외한 수예요. 5묶음은 정면 1개와 네 방향 4개 모두예요. 15/4와 20/4는 같아서 이 표본의 등록 인원은 방향 하한이 갈랐어요.

다른 15명의 갤러리를 고정하고 공통 6명의 방향 한 묶음만 뺀 네 변형에서, 장면 적중은 기준 58/68에서 평균 54.75/68로 -3.25건, 흐림은 4/14에서 4/14로 +0건이었어요. 오탐은 1/63에서 평균 0.75/59.5였어요. 한 방향이 빠지면 같은 아이의 장면 적중이 85.3%에서 평균 80.5%로 떨어지고(58→54.75/68), 방향 1을 뺀 변형에서는 1명이 15장을 못 넘어 등록되지 않았어요. 그래서 20장·5묶음을 유지해요.

가상 21명 표본 하나의 결과이며 실제 촬영 완료율은 아직 안 쟀어요.

## 예전 오프라인 값과 다른 이유

예전 H는 남은 사진이 20장 미만이어도, 방향 묶음이 5개보다 적어도 평균을 추가했어요. 실제 API는 서버 계약대로 20장 이상·5개 묶음을 모두 요구해요. 현재 서버의 검출 점수 필터도 그대로 거쳐 450장 중 427장을 사용 대상으로 판단했어요. 그래서 H의 갤러리와 실제 API에 저장된 갤러리가 달라요. API를 통과한 일부 아이만 표본 수가 늘면서 원별 분류기의 학습 구성도 달라져요. 이 실행만으로 정확도가 내려간 원인별 기여도를 분리하지는 않았어요.

이번 결과는 기존보다 장면에서 2명을 덜 찾은 관측이에요. 74.2%를 실제 등록 API의 성능으로 안내하면 안 돼요. 실패 조건을 낮추거나 사진을 복제해서 그 수치에 맞추지 않았어요. 실제 기기에서 30칸 촬영을 끝낸 가상 표본의 측정은 별도 확인이 필요해요.

## 조건

- seed 0으로 아이당 확인 독사진 4장을 시험 사진에서 제외하고, 이번 평가의 어떤 갤러리에도 추가하지 않아요. 남은 장면 79·흐림 24·명단 밖 21·얼굴 없음 9장을 사용해요. 평가 정답은 장면 221명·흐림 53명이에요.
- 서버와 같은 `buffalo_l`, CPUExecutionProvider, 640×640 검출, `DET_SCORE=0.6`, 정면 비교 0.3, 최소 20장·방향 평균 5개, 기존 얼굴 비교 0.5를 사용해요. 자동 태그 조건은 원별 소프트맥스 확률 0.4·코사인 0.5 그대로예요.
- 예전 영상에서 빠진 방향은 얼굴 없는 480px JPEG로 표시해서 30칸 multipart 계약을 맞춰요. 새 얼굴을 만들거나 기존 얼굴을 복제하지 않아요. 원본 사진 450장과 빠진 칸을 구분하고, 조건을 못 채운 아이는 실패로 남겨 기준 2장만 사용해요. 실제 화면은 30칸이 다 차야 올리기를 허용해요.
- 재현 절차에서 만든 PostgreSQL 16·pgvector 임시 DB에만 기록하고 평가가 끝나면 삭제해요. 처리 이력에 파일명·사진·특징값이 없음을 아이마다 assert해요.
- 결과 JSON에는 수치·실패 코드·환경 버전·입력 해시만 남겨요. 사진과 특징값은 새 결과 파일에 복사하지 않아요.

## 재현

등록 JPEG는 #522에서 `select_shots.py`로 고른 원본 폴더예요. `<등록 사진 폴더>`에는 같은 21개 하위 폴더가 필요해요. `<insightface 모델 폴더>/models/buffalo_l/{det_10g,w600k_r50}.onnx` 두 파일을 미리 준비해요. 실행 중 모델을 내려받지 않아요.

레포 루트에서 실행해요. `<파이썬 가상환경>`에는 `apps/api/requirements-dev.txt`와 `apps/api/requirements-photo.txt`의 의존성을 설치해요. 시험 DB는 [tools/test_db.sh](../../../../tools/test_db.sh)와 같은 PostgreSQL 16·pgvector 임시 컨테이너 방식이에요. 호스트의 빈 포트를 사용하고 평가가 끝나면 삭제해요. 이 명령은 등록 측정 파일 하나만 실행해요.

```bash
(
set -euo pipefail
container="face-enrollment-test-$(date +%s)-$$"
docker run -d --rm --name "$container" --publish 127.0.0.1::5432 \
  --env POSTGRES_USER=yuchion --env POSTGRES_PASSWORD=yuchion_test \
  --env POSTGRES_DB=yuchion_test pgvector/pgvector:pg16
trap 'docker stop "$container" >/dev/null' EXIT
port=$(docker port "$container" 5432/tcp)
port=${port##*:}
for attempt in {1..60}; do
  if docker exec "$container" pg_isready -U yuchion -d yuchion_test >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$container" pg_isready -U yuchion -d yuchion_test
export TEST_DATABASE_URL="postgresql+psycopg://yuchion:yuchion_test@127.0.0.1:$port/yuchion_test"
export DATABASE_URL="$TEST_DATABASE_URL" DATA_BACKEND=db
export JWT_SECRET="$("<파이썬 가상환경>/bin/python" -c 'import secrets; print(secrets.token_urlsafe(32))')"

MT_FACE_MEASURE_SHOTS="<등록 사진 폴더>" \
MT_FACE_MODEL_DIR="<insightface 모델 폴더>" \
MT_FACE_MEASURE_OUT="$PWD/data/evaluation/photos/2026-12-17_등록_API/results.json" \
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  "<파이썬 가상환경>/bin/python" -m pytest \
  tests/integration/db/test_mt_face_measurement.py -q -s -p no:cacheprovider --tb=short
)
```

`MT_FACE_MEASURE_SHOTS`나 `MT_FACE_MODEL_DIR`이 없으면 이 선택 시험은 건너뛰어요. `MT_FACE_INSIGHT_SITE="<파이썬 가상환경>/lib/python3.12/site-packages"`로 별도 환경의 InsightFace·ONNX Runtime을 읽을 수도 있어요. 시험 Python에 두 패키지가 이미 설치돼 있으면 생략해요. 실행 환경은 결과 JSON의 `runtime`에, 원본 메타데이터·JPEG 묶음 해시는 `sample`에 남아요.

화면 선택 시험 `tests/integration/api/test_mt_face_screen.py`는 앱의 `npm ci`, Node·headless Chrome과 `PLAYWRIGHT_MODULE="<Playwright 설치 폴더>/index.mjs"`가 필요해요. `PLAYWRIGHT_MODULE`이 없으면 건너뛰어요.

## 한계

모든 사진·영상은 생성한 가상 자료예요. 이 결과는 실제 아이가 폰 앞에서 30장을 끝내는 비율이나 Android WebView 권한·촬영 성능을 증명하지 않아요. 화면의 390·1280 headless 검증과 실제 로컬 MediaPipe 검증은 별도 화면 시험으로 확인해요.

## 방향 중복 문턱

[저장된 특징값](../2026-12-14_얼굴_등록_영상/enroll_shots.json)의 21명에 정규화·정면 코사인 0.3 필터·정면과 네 방향 평균을 적용했어요. 사람마다 존재하는 묶음 간 최대 코사인은 0.895485~0.987712이고, 문턱 0.99까지 최소 여유는 0.002288이에요. 기존 장수·묶음 조건을 채운 6명의 최대는 0.967966이라 여유는 0.022034이며, 21명 모두 방향 중복 문턱에 추가로 걸리지 않았어요. [사람별 분포](direction_similarity.json)는 `PYTHONPATH=.:apps/api python data/evaluation/photos/2026-12-17_등록_API/direction_similarity.py`로 재현해요. 같은 정면 특징값을 30칸에 넣으면 묶음 간 코사인이 1이라 `directions`로 실패해요. 앱이 보내는 좌표는 기준 정면을 뺀 yaw와 두 배 보정한 pitch예요. 서버는 첫 정면의 yaw 절댓값 <0.12, 이후 정면 반경 <0.072, 방향 반경 0.12~0.7, 작은 방향 <0.25, 30도 구간을 검사해요. 이 좌표는 클라이언트 신고값이며 사진의 실제 자세나 등록자의 신원을 증명하지 않아요. 표본은 생성 자료이고 21명 전체 등록 성공을 뜻하지 않아요.

예전 영상의 dx·dy는 현재 앱의 슬롯 경계와 다른 값을 포함해요. `measure.py`의 재생 요청은 정면 (0, 0), 작은 방향 반경 0.18·큰 방향 0.4의 슬롯 대표 좌표를 보내고, 원본 JPEG·슬롯·특징값은 그대로 사용해요. 이 재생 측정은 특징값 처리 결과를 비교하며 실제 자세 신고값 검증은 위조·경계 시험으로 따로 확인해요. 기존 `results.json`은 좌표 검증을 추가하기 전 측정 기록이에요.

앱의 첫 정면은 yaw 절댓값 <0.06인 10프레임 평균으로 기준점을 만든 프레임일 수 있어요. 이때 pitch 상대 반경을 검사하지 않고 촬영하므로 첫 정면의 pitch는 유한값만 검사해요. yaw는 두 값의 차이인 절댓값 <0.12, 이후 다섯 정면은 앱과 같은 반경 <0.072로 검사해요.
