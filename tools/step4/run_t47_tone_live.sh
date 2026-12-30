#!/usr/bin/env bash
# 말투 기억 비교를 돌려요. 사용법: run_t47_tone_live.sh <offline|live|estimate> [추가 옵션]
# offline·live는 버려도 되는 임시 PG 컨테이너를 띄우고 끝나면 지워요. live 키는 환경변수 OPENAI_API_KEY만 써요.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
mode=${1:-}
case "$mode" in
    offline|live|estimate) shift ;;
    *) echo "사용법: $0 <offline|live|estimate>" >&2; exit 2 ;;
esac
tool=(/Users/son/yuchion-wt/venv/bin/python tools/step4/t47_tone_memory_compare.py "--$mode")
export PYTHONPATH="apps/api:."
[[ -d .venv/bin ]] && export PATH="$PWD/.venv/bin:$PATH"

if [[ $mode == estimate ]]; then
    exec "${tool[@]}" "$@"
fi
if [[ $mode == live ]]; then
    if [[ -z "${OPENAI_API_KEY:-}" ]]; then
        echo "OPENAI_API_KEY 환경변수가 없어요." >&2
        exit 1
    fi
    out=Docs/Step4/T47_실행증거/tone-memory-1230/live.json
else
    out=${OUT_DIR:-${TMPDIR:-/tmp}/t47_tone_offline}/offline.json
fi

container="yuchion-t47-tone-pg-$(/Users/son/yuchion-wt/venv/bin/python -c 'import secrets; print(secrets.token_hex(6))')"
created=0
cleanup() {
    local result=$?
    if (( created )); then
        if ! docker rm -fv "$container" >/dev/null; then
            echo "임시 컨테이너 정리 실패: $container" >&2
            result=1
        fi
    fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

docker create --name "$container" --publish 127.0.0.1::5432 \
    --env POSTGRES_USER=yuchion --env POSTGRES_PASSWORD=yuchion_test \
    --env POSTGRES_DB=yuchion_test pgvector/pgvector:pg16 >/dev/null
created=1
docker start "$container" >/dev/null
port=$(docker port "$container" 5432/tcp)
port=${port##*:}
export TEST_DATABASE_URL="postgresql+psycopg://yuchion:yuchion_test@127.0.0.1:$port/yuchion_test"

ready=0
for (( attempt=0; attempt<60; attempt++ )); do
    if docker exec "$container" pg_isready -h 127.0.0.1 -U yuchion -d yuchion_test >/dev/null 2>&1; then
        ready=1
        break
    fi
    sleep 1
done
(( ready )) || { echo "임시 DB 준비 시간 초과" >&2; exit 1; }

"${tool[@]}" --out "$out" "$@"
echo "결과: $out"
