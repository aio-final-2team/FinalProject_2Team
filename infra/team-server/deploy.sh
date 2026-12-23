#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

if (( $# > 1 )); then
    echo "사용법: $0 [환경 파일]" >&2
    exit 2
fi
env_file=${1:-infra/team-server/.env.server}
if [[ ! -f "$env_file" ]]; then
    echo "환경 파일이 없어요. .env.server.example을 복사하고 실제 값을 넣어 주세요." >&2
    exit 1
fi
source infra/team-server/lock.sh # 다른 배포나 백업·복원이 돌고 있으면 기다려요
if [[ -n "$(git status --porcelain)" ]]; then
    echo "작업 폴더에 변경이 있어요. 정리한 뒤 다시 배포해 주세요." >&2
    exit 1
fi

# 현재 브랜치의 upstream만 갱신해요. 브랜치 전환이나 강제 덮어쓰기는 하지 않아요.
git pull --ff-only 9<&- # 뒤에서 이어지는 git 정리가 잠금을 쥐고 있지 않게 해요
export GIT_SHA=$(git rev-parse HEAD) DEPLOYED_AT=$(date -Iseconds)
export SERVER_ENV_FILE=$env_file
export BUILDX_NO_DEFAULT_ATTESTATIONS=1 # 안 바뀐 이미지에 만든 시각이 붙어 새것으로 보이지 않게 해요
compose=(infra/team-server/compose.sh)
gpu=$(sed -n 's/^GPU_LINK_IP=//p' "$env_file")
# 추가 서버(SCALE_OUT의 node)는 띄울 것만 골라 띄워요(DEPLOY.md 5-9).
node=$(sed -n '/^SCALE_OUT=.*node/p' "$env_file")
"${compose[@]}" config --quiet
# 직접 빌드하는 이미지(api·web)의 지금 판을 :prev로 남겨요. 새 판이 안 뜨면 다시 빌드하지 않고 바로 되돌려요(DEPLOY.md 7-1).
built=$("${compose[@]}" config --format json | python3 -c '
import json, sys
c = json.load(sys.stdin)
services = c["services"]
if not sys.argv[1] and services["api"]["environment"]["RUN_IN"] == "worker" and "worker-media" not in services:
    sys.exit("RUN_IN=worker이면 COMPOSE_PROFILES=worker로 worker-media도 함께 띄워 주세요.")
project = c["name"]
users = {}
for name in sorted(services, key=lambda name: (name.startswith("api"), name)):  # 배포할 때 맨 나중에 바뀌는 일꾼부터 적어요
    users.setdefault(services[name].get("image") or project + "-" + name, []).append(name)
print("\n".join(" ".join([image, *names]) for image, names in users.items() if any("build" in services[name] for name in names)))' "$node")
# 실패한 배포를 다시 돌릴 때는 이미지 이름이 이미 새 판을 가리켜요. 그래서 컨테이너가 쓰는 이미지에 찍고, 뜨지 못한 컨테이너는 건너뛰어요.
while read -r image names; do
    for name in $names; do
        box=$("${compose[@]}" ps -aq "$name" </dev/null | head -1)
        [[ -n "$box" ]] || continue
        read -r restarting running id health < <(docker inspect -f '{{.State.Restarting}} {{.State.Running}} {{.Image}} {{with .State.Health}}{{.Status}}{{end}}' "$box") || continue
        [[ $restarting == true || ($running == true && -n "$health" && $health != healthy) ]] && continue
        docker tag "$id" "${image%:*}:prev"
        echo "직전 이미지를 남겼어요: ${image%:*}:prev"
        break
    done
done <<< "$built"
# 마이그레이션이 도는 동안 GPU 서버의 옛 일꾼이 DB에 쓰지 않게 먼저 멈춰요. 배포가 실패하면 멈춘 채로 두고 기본 서버가 사진을 정리해요.
if [[ -n "$gpu" ]]; then infra/gpu-worker/share.sh pause; fi
# 추가 서버가 일꾼만 띄울 때도 이미지는 api에서 만들어요.
if [[ -n "$node" ]]; then "${compose[@]}" build api; fi
build=--build services=$("${compose[@]}" config --services)
if [[ " ${services//$'\n'/ } " == *" api2 "* ]]; then
    # API가 둘인 서버(DEPLOY.md 5-11). 옛 API가 새 DB에서도 도는 배포면 하나씩 바꿔요. 새것이 안 뜨면 여기서 멈추고 남은 옛것이 계속 답해요.
    "${compose[@]}" build
    alive=$("${compose[@]}" ps --format '{{.Service}} {{.Health}}' | sed -nE 's/^(api2?) healthy$/\1/p')
    if [[ -n "$alive" ]] &&
        "${compose[@]}" run --rm --no-deps -T --entrypoint python api -m app.maintenance.rolling; then
        "${compose[@]}" run --rm --no-deps -T --entrypoint python api -m alembic -c apps/api/alembic.ini upgrade head
        # 지난 배포가 실패해 하나만 답하고 있으면 안 되는 쪽부터 바꿔요. 답하는 API가 늘 하나는 있게요.
        order="api2 api"; [[ "$alive" == api2 ]] && order="api api2"
        for api in $order; do
            # 앞단이 5초마다 살펴서 이 API를 뺄 때까지 기다렸다가 꺼요. 받은 요청은 마치고 꺼져요.
            "${compose[@]}" exec -T "$api" touch /tmp/leaving && sleep 10
            "${compose[@]}" stop -t 40 "$api"
            "${compose[@]}" up -d --no-deps --no-build --wait "$api"
            sleep 10 # 앞단이 새 API를 다시 넣을 때까지 기다려요
        done
        build=--no-build # 이미 만든 그대로 써야 방금 바꾼 API가 또 새로 뜨지 않아요
    else
        # 옛 코드가 새 DB에 붙지 않게 먼저 멈춰요. 일꾼은 하던 일을 60초까지 마치고, 못 마친 일은 줄에 남아 새 일꾼이 다시 받아요(task_acks_late).
        # shellcheck disable=SC2046
        "${compose[@]}" stop -t 60 api2 $(grep -xE 'worker|worker-media|beat' <<< "$services" || true)
    fi
fi
"${compose[@]}" up -d "$build"
if [[ -n "$gpu" ]]; then infra/gpu-worker/share.sh publish; fi
"${compose[@]}" ps
echo '기동을 요청했어요. tools/smoke.sh "$API_BASE_URL"로 API 흐름을 확인해 주세요.'
