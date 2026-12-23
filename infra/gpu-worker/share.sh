#!/usr/bin/env bash
# 기본 서버에서 GPU 서버에 보여 줄 폴더(/srv/yuchion-gpu)와 본체 추가 서버에 보여 줄 폴더(/srv/yuchion-node)를 관리해요.
# 배포(deploy.sh)와 복원 때 써요.
#   share.sh pause    GPU 일꾼을 멈추고 다시 못 뜨게 해요
#   share.sh publish  지금 커밋의 코드와 일꾼에게 필요한 값만 내보내고 다시 뜨게 해요
# 다른 환경 파일을 쓰면 SERVER_ENV_FILE에 경로를 적어요.
# 작업 폴더를 그대로 보여 주지 않아요. 거기엔 모든 키(.env.server)와 백업이 있어요.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
mode=${1:-} env_file=${SERVER_ENV_FILE:-infra/team-server/.env.server} share=${GPU_SHARE_DIR:-/srv/yuchion-gpu} node=${NODE_SHARE_DIR:-/srv/yuchion-node}
value() { sed -n "s/^$1=//p" "$env_file" | tail -1; }
node_ips=$(value NODE_IP | tr , ' ') # 쉼표로 여러 대를 적을 수 있어요
out=" $(value SCALE_OUT | tr -d "\"'") " # 서버 밖으로 뺀 것(DEPLOY.md 5-9)
exports=${GPU_EXPORTS:-/etc/exports.d/yuchion.exports}
connected() {
    local all
    # 못 물어봤는데 '아무도 없음'으로 보고 지나가면 옛 코드가 새 DB에 써요.
    if [[ $out == *" db "* || $out == *" redis "* ]]; then
        all=$(infra/team-server/compose.sh run --rm --no-deps -T --entrypoint python api - clients < infra/scale/ask.py)
    else
        all=$({ infra/team-server/compose.sh exec -T redis redis-cli CLIENT LIST | grep -oE ' addr=[0-9.]+' | cut -c7- &&
            infra/team-server/compose.sh exec -T db sh -c 'psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT client_addr FROM pg_stat_activity"'; } </dev/null)
    fi || { echo "DB나 Redis에 누가 붙어 있는지 못 읽어서 멈춰요. 둘 다 떠 있는지 보고 다시 해 주세요." >&2; exit 1; }
    grep -xE "$ips" <<< "$all" >/dev/null
}
deps() { cat "$1"/apps/api/Dockerfile "$1"/apps/api/requirements*.txt 2>/dev/null | sha256sum | cut -c1-16; }

case $mode in
pause)
    rm -f "$share/ready" "$node/ready"
    # worker.sh가 표시를 보고 일꾼을 멈춰요. GPU 서버에서 온 연결이 다 끊길 때까지 기다리고, 꺼져 있으면 바로 지나가요.
    # 추가 서버(node.sh)도 하던 일을 마치고(최대 60초) 빠져요.
    ips=$({ grep -ohE '[0-9]+(\.[0-9]+){3}' "$exports" 2>/dev/null || true; printf '%s\n' $node_ips; } | grep . | sort -u | paste -sd'|' || true)
    # 상대는 표시가 지워진 것을 3초까지 늦게 봐요. 그 틈에 일꾼을 띄웠으면 붙을 때까지 기다렸다가 확인해요.
    [[ -z $ips ]] || sleep 10
    until [[ -z $ips ]] || ! connected || ((SECONDS >= 90)); do sleep 2; done
    ((SECONDS < 90)) || echo "90초가 지나도 GPU 서버나 추가 서버의 연결이 남아 있어요. 갑자기 꺼진 서버의 연결로 보고 넘어가요." >&2
    # 아직 답하는 추가 서버를 두고 가면 옛 코드가 새 DB에 써요. 꺼지는 중이라 503으로 답해도 아직 도는 거예요.
    port=$(value SERVER_API_PORT)
    for ip in $node_ips; do
        if curl -sS -m 3 "http://$ip:${port:-18000}/health" >/dev/null 2>&1; then
            echo "추가 서버 $ip 가 아직 돌고 있어 멈춰요. 그 서버를 끄고 다시 해 주세요." >&2
            exit 1
        fi
    done
    ;;
publish)
    old=$(deps "$share/app") new=$(mktemp -d "$share/new.XXXX")
    # 커밋된 파일만 나가서 환경 파일·백업이 섞이지 않아요.
    git archive HEAD apps/api agents tools data db infra/gpu-worker | tar -x -C "$new"
    chmod 755 "$new"
    infra/team-server/compose.sh config --format json | python3 -c '
import json, secrets, sys
env = json.load(sys.stdin)["services"]["worker-media"]["environment"]
# 사진 정리가 읽는 값만 골라요. 로그인 키·OpenAI 키·QA 비밀번호는 나가지 않아요.
names = """AGENT_DESIGN APP_ENV ALLOW_MOCK_SMS DATA_BACKEND DATABASE_URL CELERY_BROKER_URL RUN_IN MEDIA_DIR LOG_DETAIL
    PHOTO_AI_BACKEND PHOTO_MODEL_DIR PHOTO_HALF_OVER TYPESAFE_API_KEY LLM_PRICE_VERSION""".split()
rows = {name: env[name] for name in names if env.get(name)}
rows["JWT_SECRET"] = secrets.token_hex(32)  # 설정 검사만 통과하면 돼요. 이 일꾼은 로그인을 다루지 않아요.
print("\n".join(f"{name}={value}" for name, value in rows.items()))' > "$new/gpu.env"
    chmod 600 "$new/gpu.env"
    rm -rf "$share/app"
    mv "$new" "$share/app"
    if [[ "$old" != "$(deps "$share/app")" ]]; then
        # 몰렸을 때 이미지를 만들면 늦어요. 지금 켜 두면 스스로 만들고, 할 일이 없으면 10분 뒤 꺼져요.
        touch "$share/building" # 만드는 동안 switch.sh가 끄지 않게 해요
        ids=$(sed -n 's/^GPU_INSTANCE_ID=//p' "$env_file")
        # shellcheck disable=SC2086
        AWS_REGION=${AWS_REGION:-ap-northeast-2} aws ec2 start-instances --instance-ids ${ids//,/ } --query 'length(StartingInstances)' --output text >/dev/null ||
            echo "라이브러리가 바뀌었는데 GPU 서버를 켜지 못했어요. 한 번 켜서 이미지를 만들어 주세요." >&2
    fi
    touch "$share/ready"
    if [[ -n "$node_ips" ]]; then
        # 추가 서버는 API까지 돌려서 이 서버의 값이 거의 다 필요해요. 이 폴더는 추가 서버에만, 읽기 전용으로 내보내요.
        old=$(deps "$node/app") base=$(value GPU_LINK_IP)
        rm -rf "$node/app" && install -d -m 700 "$node/app"
        git archive HEAD | tar -x -C "$node/app"
        # 이 서버에 있는 것만 이 서버의 사설 주소로 바꾸고, 밖으로 뺀 것은 주소를 그대로 둬요. NODE_IP는 추가 서버가 저마다 제 주소로 바꿔요(node.sh).
        skip='SCALE_OUT|COMPOSE_PROFILES|GPU_[A-Z_]*|NODE_[A-Z_]*' add=("SCALE_OUT=db redis media node" COMPOSE_PROFILES=api,worker "NODE_IP=${node_ips%% *}" "GIT_SHA=$(git rev-parse HEAD)")
        [[ $out == *" redis "* ]] || { skip+='|CELERY_BROKER_URL'; add+=("CELERY_BROKER_URL=redis://$base:6379/0"); }
        if [[ $out != *" media "* ]]; then
            media=$(docker volume inspect -f '{{.Mountpoint}}' "$(value COMPOSE_PROJECT_NAME)_media_data")
            skip+='|MEDIA_NFS_HOST|MEDIA_NFS_PATH' add+=("MEDIA_NFS_HOST=$base" "MEDIA_NFS_PATH=$media")
        fi
        (umask 077; { grep -vE "^($skip)=" "$env_file" | sed "s/@db:/@$base:/"; printf '%s\n' "${add[@]}"; } > "$node/app/infra/team-server/.env.server")
        [[ "$old" == "$(deps "$node/app")" ]] || touch "$node/building"
        # 지금 켜서 새 판의 이미지를 미리 만들어요. 한가하면 스위치가 꺼요. 스위치는 ready가 생긴 때부터 세니, 켠 다음에 만들어요.
        # shellcheck disable=SC2046
        AWS_REGION=${AWS_REGION:-ap-northeast-2} aws ec2 start-instances --instance-ids $(value NODE_INSTANCE_ID | tr , ' ') --query 'length(StartingInstances)' --output text >/dev/null ||
            echo "추가 서버를 켜지 못했어요. 한 번 켜서 새 판의 이미지를 만들어 주세요." >&2
        touch "$node/ready"
    fi
    ;;
*)
    echo "사용법: $0 pause|publish" >&2
    exit 2
    ;;
esac
