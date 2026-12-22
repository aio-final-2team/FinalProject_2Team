#!/usr/bin/env bash
# 기본 서버에서 GPU 서버에 보여 줄 폴더(/srv/yuchion-gpu)를 관리해요. 배포(deploy.sh)와 복원 때 써요.
#   share.sh pause   [환경 파일]  GPU 일꾼을 멈추고 다시 못 뜨게 해요
#   share.sh publish [환경 파일]  지금 커밋의 코드와 일꾼에게 필요한 값만 내보내고 다시 뜨게 해요
# 작업 폴더를 그대로 보여 주지 않아요. 거기엔 모든 키(.env.server)와 백업이 있어요.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
mode=${1:-} env_file=${2:-infra/team-server/.env.server} share=${GPU_SHARE_DIR:-/srv/yuchion-gpu}
deps() { cat "$1"/apps/api/Dockerfile "$1"/apps/api/requirements*.txt 2>/dev/null | sha256sum | cut -c1-16; }

case $mode in
pause)
    rm -f "$share/ready"
    sleep 20 # worker.sh가 10초마다 표시를 보고 일꾼을 멈춰요. 하던 사진을 마칠 시간까지 더했어요
    ;;
publish)
    old=$(deps "$share/app") new=$(mktemp -d "$share/new.XXXX")
    # 커밋된 파일만 나가서 환경 파일·백업이 섞이지 않아요.
    git archive HEAD apps/api agents tools data db infra/gpu-worker | tar -x -C "$new"
    chmod 755 "$new"
    docker compose --env-file "$env_file" -f compose.yaml -f infra/team-server/compose.server.yaml config --format json | python3 -c '
import json, secrets, sys
env = json.load(sys.stdin)["services"]["worker-media"]["environment"]
# 사진 정리가 읽는 값만 골라요. 로그인 키·OpenAI 키·QA 비밀번호는 나가지 않아요.
names = """AGENT_DESIGN APP_ENV ALLOW_MOCK_SMS DATA_BACKEND DATABASE_URL CELERY_BROKER_URL RUN_IN MEDIA_DIR LOG_DETAIL
    PHOTO_AI_BACKEND PHOTO_MODEL_DIR TYPESAFE_API_KEY LLM_PRICE_VERSION""".split()
rows = {name: env[name] for name in names if env.get(name)}
rows["JWT_SECRET"] = secrets.token_hex(32)  # 설정 검사만 통과하면 돼요. 이 일꾼은 로그인을 다루지 않아요.
print("\n".join(f"{name}={value}" for name, value in rows.items()))' > "$new/gpu.env"
    chmod 600 "$new/gpu.env"
    rm -rf "$share/app"
    mv "$new" "$share/app"
    touch "$share/ready"
    if [[ "$old" != "$(deps "$share/app")" ]]; then
        # 몰렸을 때 이미지를 만들면 늦어요. 지금 켜 두면 스스로 만들고, 할 일이 없으면 10분 뒤 꺼져요.
        ids=$(sed -n 's/^GPU_INSTANCE_ID=//p' "$env_file")
        # shellcheck disable=SC2086
        AWS_REGION=${AWS_REGION:-ap-northeast-2} aws ec2 start-instances --instance-ids ${ids//,/ } --query 'length(StartingInstances)' --output text >/dev/null ||
            echo "라이브러리가 바뀌었는데 GPU 서버를 켜지 못했어요. 한 번 켜서 이미지를 만들어 주세요." >&2
    fi
    ;;
*)
    echo "사용법: $0 pause|publish [환경 파일]" >&2
    exit 2
    ;;
esac
