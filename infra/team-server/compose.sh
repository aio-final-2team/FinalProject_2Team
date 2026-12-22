#!/usr/bin/env bash
# 이 서버에 맞는 Compose 파일을 골라 docker compose를 불러요. 배포·되돌리기·기종 바꾸기가 모두 이 파일을 써요.
#   infra/team-server/compose.sh up -d --no-build
# 다른 환경 파일을 쓰면 SERVER_ENV_FILE에 경로를 적어요.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
env_file=${SERVER_ENV_FILE:-infra/team-server/.env.server}
files=(-f compose.yaml -f infra/team-server/compose.server.yaml)
# GPU 서버를 붙인 서버만 DB·Redis를 사설 주소로도 열어요(DEPLOY.md 5-8).
if grep -q '^GPU_LINK_IP=.' "$env_file"; then files+=(-f infra/gpu-worker/compose.link.yaml); fi
exec docker compose --env-file "$env_file" "${files[@]}" "$@"
