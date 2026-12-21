# A 사건 재생 · 멘토 7차

|실행|사건|대역 호출|SQL 전체|SELECT|예외 사건/전체|
|---|---:|---:|---:|---:|---:|
|순차|21|54|1019|628|0/21 (0.0%)|
|병렬|21|54|1019|628|0/21 (0.0%)|

|실행|대상|근거 ID|없는 ID|충돌|버튼 전 확정·발송|중복|누락|
|---|---|---:|---:|---:|---:|---:|---:|
|순차|note|1|0|0|0|0|0|
|순차|photo|2|0|0|0|0|0|
|순차|reply|8|0|0|0|0|0|
|순차|schedule|2|0|0|0|0|0|
|순차|combined|13|0|0|0|0|0|
|병렬|note|1|0|0|0|0|0|
|병렬|photo|2|0|0|0|0|0|
|병렬|reply|8|0|0|0|0|0|
|병렬|schedule|2|0|0|0|0|0|
|병렬|combined|13|0|0|0|0|0|

결과 차이(재시드 ID 제외) 또는 짝 누락 없음

사건마다 새 시드로 감독 호출 구간만 계측했다. SQLAlchemy 실행문 중 SELECT로 시작한 문장도 따로 셌다.
호출은 감독·담당·답변·검사 JSON 대역과 상담 받아쓰기·요약 대역을 합했다. stored에는 배정과 검토 저장 결과를 기록했다.
오류율은 감독 호출 예외 비율이다. H2처럼 처리된 장애는 보류로 남는다. 예외로 반환이 없으면 합산에서 누락으로 센다.
담당은 실행 직후, combined는 감독 반환 후 집계했다. 긴급·범위 밖은 감독 전담이다.
같은 사건·아이·카드 종류의 담당 간 문안이나 후보 차이를 충돌로, 같은 순번·아이의 복수 카드를 중복으로 센다.
원본은 cases.jsonl에 있다. TEST_DATABASE_URL과 DATABASE_URL을 동일한 폐기용 격리 PG로 설정한 뒤 실행한다.

```bash
set -o pipefail
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
MENTOR7=1 DATA_BACKEND=db python -m pytest tests/integration/db/test_a_replay.py -q -p no:cacheprovider 2>&1 | sed 's/^/[TEST] /'
```
