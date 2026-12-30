#!/usr/bin/env bash
# 별도 이름의 임시 PostgreSQL만 생성하고 종료 시 컨테이너와 볼륨을 제거한다.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
mode="${1:-}"
if [[ "$mode" != offline && "$mode" != live && "$mode" != estimate ]]; then
  echo "usage: $0 <offline|live|estimate>" >&2
  exit 2
fi
export PYTHONPATH="apps/api:.${PYTHONPATH:+:$PYTHONPATH}"
if [[ -z "${PYTHON:-}" ]]; then
  PYTHON=python3
  if [[ -x "$ROOT/../venv/bin/python" ]]; then PYTHON="$ROOT/../venv/bin/python"; fi
fi
evidence="$ROOT/Docs/Step4/T55_실행증거/live-1230"
output_dir="${OUT_DIR:-$evidence}"
untested_cases="${UNTESTED_CASES:-}"
untested_suffix="${UNTESTED_SUFFIX:-}"
run_untested() {
  if [[ -n "$untested_cases" ]]; then
    "$PYTHON" tools/step4/t55_untested_live.py "--$mode" --cases "$untested_cases" --out "$1"
  else
    "$PYTHON" tools/step4/t55_untested_live.py "--$mode" --out "$1"
  fi
}
if [[ "$mode" == estimate ]]; then
  if [[ "${UNTESTED_ONLY:-0}" != 1 ]]; then
    "$PYTHON" tools/step4/t55_overblock_a.py --estimate --out "$evidence/overblock.json"
  fi
  run_untested "$evidence/untested.json"
  exit
fi
if [[ "$mode" == live && -z "${OPENAI_API_KEY:-}" ]]; then
  echo "live 모드에는 OPENAI_API_KEY가 필요합니다" >&2
  exit 2
fi
if [[ "${UNTESTED_ONLY:-0}" == 1 ]]; then
  mkdir -p "$output_dir"
  run_untested "$output_dir/untested-$mode$untested_suffix.json"
  exit
fi
container="yuchion-t55-recheck-$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
created=0
cleanup() {
  local status=$?
  if (( created )); then docker rm -fv "$container" || status=1; fi
  exit "$status"
}
trap cleanup EXIT
docker create --name "$container" --publish 127.0.0.1::5432 \
  --env POSTGRES_USER=yuchion --env POSTGRES_PASSWORD=yuchion_test \
  --env POSTGRES_DB=yuchion_test pgvector/pgvector:pg16 >/dev/null
created=1
docker start "$container" >/dev/null
port="$(docker port "$container" 5432/tcp)"; port="${port##*:}"
export TEST_DATABASE_URL="postgresql+psycopg://yuchion:yuchion_test@127.0.0.1:$port/yuchion_test"
export DATABASE_URL="$TEST_DATABASE_URL" DATA_BACKEND=db
export JWT_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
ready=0
for ((i=0; i<60; i++)); do
  if docker exec "$container" pg_isready -U yuchion -d yuchion_test >/dev/null 2>&1; then ready=1; break; fi
  sleep 1
done
if (( ! ready )); then echo "임시 DB 준비 시간 초과" >&2; exit 1; fi
mkdir -p "$output_dir"
"$PYTHON" tools/step4/t55_overblock_a.py "--$mode" --out "$output_dir/overblock-$mode.json"
run_untested "$output_dir/untested-$mode$untested_suffix.json"
