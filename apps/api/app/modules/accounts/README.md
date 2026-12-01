# 계정을 만들고 원에 들어오기

사람 한 명의 휴대폰·비밀번호·카카오 연결은 계정(`accounts`)에, 어느 원에서 어떤 일을 하는지는 소속(`users`)에 저장해요. 선생님이면서 다른 원 학부모인 사람도 계정 하나로 로그인하고 소속을 바꿀 수 있어요. 기존 시연·QA 아이디는 계정 없이 같은 방식으로 로그인해요.

원장은 원 명단과 사업자 확인으로 원을 열어요. 선생님은 원장 초대, 보호자는 초대받은 번호·아이 생년월일 확인과 담임 승인으로 들어와요. 공개 명단만으로 실제 교사·아이를 확인할 수 없어서 원 안의 초대·승인 사슬을 써요. 첫 로그인 동의는 기존 API로 소속마다 받아요.

## 가입 장면

1. 원장은 `POST /auth/phone/start` → `/auth/phone/verify` → `/auth/signup`으로 계정을 만들어요. 받은 계정 토큰으로 `GET /directory/orgs`를 검색하고 `POST /signup/director`로 원을 열어요. 이제 소속 토큰으로 반(`POST /classrooms`)·원아(`POST /children`) 명단을 준비해요.
2. 원장은 선생님 번호로 `POST /invites`를 보내요. 가입한 선생님이 **계정 토큰**으로 `POST /signup/join`에 코드를 보내면 바로 소속이 생겨요. 원장이 반에 배정(`PUT /classrooms/{classroom_id}/staff/{user_id}`)해야 담임 일을 할 수 있어요.
3. 원장·담임이 원아의 보호자 초대를 만들어요. 가입한 보호자가 코드·아이 생년월일로 가입 요청을 보내면 202예요. 담임(없으면 원장)에게 연결 요청 알림이 가고, 담당자가 `GET /join-requests` → `/approve`로 승인하면 보호자 소속·아이 관계가 함께 생겨요. 거절은 `/reject`예요. 보호자는 다시 로그인해 새 소속을 받아요.
4. 휴대폰 로그인은 계정 토큰·활성 소속 목록과 마지막으로 쓴 소속 토큰을 줘요. 소속이 없으면 `access_token`·`user`는 null이에요. `POST /auth/switch`로 내 활성 소속을 골라요. `GET /me`는 소속 토큰만 받아요.
5. `DELETE /me`는 모든 소속을 비활성화하고 보호자 관계·동의를 지워요. 마지막 활성 원장은 먼저 다른 원장이 있어야 하고, 시연 계정은 탈퇴할 수 없어요. 모든 소속이 쓴 피드 글은 삭제 표시와 이력을 남기고, 글 사진·그 사진의 얼굴/학습 자료·아이 표시·본인 댓글·좋아요·요청한 성장 영상을 지워요. 파일은 커밋 뒤 정리해요. 현재 판의 얼굴 동의를 가진 활성 보호자가 더 없으면 그 아이의 얼굴 자료도 정리해요. 반 원본 사진·원아 명단·알림장·문의 기록은 원의 기록이라 유지해요.

## 시연과 설정

`SMS_PROVIDER=mock`, `BUSINESS_VERIFIER=mock`, `KAKAO_PROVIDER=mock`이 기본이에요. 문자 응답의 `dev_code`로 시연하며 실제 발송은 지원하지 않아요. 가상 명단은 [virtual.json](../../../../../data/fixtures/org_directory/virtual.json)의 8곳(시연 1·QA 5·미개설 2)이에요.

| 미개설 원 | 사업자번호 | 개업일 | 대표자 |
| --- | --- | --- | --- |
| [가상] 햇살유치원 | `0000000007` | `2026-01-01` | [가상] 대표7 |
| [가상] 달빛어린이집 | `0000000008` | `2026-01-01` | [가상] 대표8 |

카카오는 허용한 콜백(`KAKAO_REDIRECT_URIS`)으로 인가 주소와 10분 state를 받은 뒤 `POST /auth/kakao`에 코드를 보내요. mock 코드는 `mock:<가상 ID>:<닉네임>`이에요. 연결된 계정이면 로그인 응답, 처음이면 `linked:false`·15분 연결 토큰을 줘요. 번호 확인 뒤 이 토큰으로 비밀번호 없이 가입하거나, 기존 계정에 `POST /me/kakao`로 연결해요. 비밀번호가 있어야 카카오를 해제할 수 있어요.

실제 국세청(`BUSINESS_VERIFIER=nts`·`NTS_API_KEY`), 카카오(`KAKAO_PROVIDER=kakao`·`KAKAO_REST_API_KEY`·`KAKAO_CLIENT_SECRET`)는 [배포 안내](../../../../../infra/DEPLOY.md#회원가입-시연과-실제-연동-준비)를 따라요. 허용 목록이 비면 카카오 콜백을 전부 거절해요. 실제 문자 제공자는 후속 구현이 필요해요. 공공 CSV는 `tools/load_org_directory.py`로 형식을 확인한 뒤 적재하며 직접 내려받지는 않아요.

## 코드와 저장 규칙

| 위치 | 맡은 일 |
| --- | --- |
| `accounts.py` | 번호 확인·계정·로그인 소속 선택·카카오 연결·전체 탈퇴를 SQL 트랜잭션으로 저장해요 |
| `onboarding.py` | 명단 검색·원 개설·반·교사 배정·원아 명단을 같은 원 범위 안에서 저장해요 |
| `invites.py` | 초대·가입 실패 횟수·보호자 승인과 알림을 저장해요 |
| `app/core/signup.py`·`account_auth.py`·`onboarding.py`·`invites.py` | 번호·코드·토큰 종류·역할·유효기간 등 공통 규칙이에요 |
| `app/core/users.py` | 기존 argon2 비밀번호 함수를 함께 써요. DB 입구는 실제 조회 때만 불러 mock 시작에서 DB 모듈을 불러오지 않아요 |
| `app/core/business_verifier.py`·`kakao.py`·`sms.py` | 가상 제공자와 실제 HTTP 입구예요 |
| `app/mock/accounts.py`·`onboarding.py`·`invites.py` | 같은 규칙을 쓰는 메모리 저장소예요. `app/backend.py`가 저장 방식을 골라요 |
| `app/api/routes/auth.py`·`onboarding.py`·`invites.py` | 공개 입력·응답·인증을 연결해요 |

번호는 010 11자리로 정규화하고 인증 코드는 6자리·5분·오답 5회예요. 같은 번호 발급은 시간당 5회예요. 초대는 헷갈리는 문자를 뺀 8자리·7일이고 같은 번호·종류·아이의 유효 초대는 재발급 때 취소해요. 코드 원문은 저장하지 않고 서버 키로 해시해요. 가입 실패 10회/시간은 계정에 저장해 다른 프로세스도 같은 제한을 적용해요. DB는 번호·계정·초대·원 행 잠금과 유니크 제약으로 동시 처리를 막고, 거부한 확인 횟수도 커밋해요.

기존 소속 토큰 모양(`sub=users.id`, `org`, `role`, `ver`, `iat`, `exp`)은 유지해요. 계정 토큰은 `kind=account`·1시간, 번호 확인·카카오 연결 토큰은 각각 15분이에요. 모든 토큰은 HS256·`JWT_SECRET`으로 서명해요. 계정과 연결된 소속 토큰도 소속 전환·카카오 연결·탈퇴에 쓸 수 있어요. 원 개설·초대 사용은 계정 토큰만 받아요. DB `0032`와 설계 SQL을 함께 유지해요.

탈퇴는 계정·원·사진 잠금 아래 소속의 토큰 판과 계정 판을 올리고 계정 식별값을 비워요. 계정은 `탈퇴한 사용자`로 남기고, 대기 요청·미사용 초대·번호 확인 기록도 정리해요. 얼굴 정리는 퇴소 작업의 `clear_faces`를 재사용해요. QA 초기화는 해당 원의 새 표와 고아 계정만 지우며 다른 원에도 소속이 있는 계정은 보존해요.

## 확인 방법

저장소 루트에서 시험을 **한 번에 하나씩** 실행해요. `test_db.sh`는 일회용 PG를 만들고 지우며 중앙 DB를 쓰지 않아요. 실제 문자·국세청·카카오·모델은 부르지 않아요.

```sh
set -o pipefail
bash tools/test_db.sh -k signup
DATA_BACKEND=mock .venv/bin/python -m pytest -q tests/integration/api/test_signup_lifecycle.py 2>&1 | sed 's/^/[TEST] /'
```

공유 HTTP 시험 `test_signup_accounts.py`·`test_signup_onboarding.py`·`test_signup_invites.py`·`test_signup_lifecycle.py`가 원장·선생님·보호자·두 소속·탈퇴와 거절 경로를 확인해요. 공통·가짜 HTTP는 `tests/unit/test_signup_core.py`, 마이그레이션 왕복·설계 SQL 대조는 `tests/integration/db/test_migrations.py`예요. 정확한 필드·오류·응답은 [API 3.56~3.64](../../../../../Docs/Step2/API_설계_문서.md#356-제안-휴대폰-확인과-계정-만들기--api-113115)를 봐요.
