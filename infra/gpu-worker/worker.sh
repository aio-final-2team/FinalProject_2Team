#!/usr/bin/env bash
# GPU 서버에서 켜질 때마다 돌아요. 기본 서버의 코드·사진 폴더를 붙이고 사진 일꾼을 띄워요.
# 10분 동안 끝낸 일이 없으면(할 일이 없거나 GPU가 고장 났거나 기본 서버가 안 보이거나) 스스로 서버를 꺼요.
set -uo pipefail
source /etc/yuchion-gpu.env  # BASE_IP, BASE_CHECKOUT, BASE_MEDIA
app=/mnt/yuchion/app media=/mnt/yuchion/media idle_limit=600
log() { echo "$(date +%FT%T.%3N) $*"; }
link() { mountpoint -q "$2" || { mkdir -p "$2" && timeout 60 mount -t nfs4 -o "$3" "$BASE_IP:$1" "$2"; }; }
compose() {
    docker compose --env-file infra/team-server/.env.server -f compose.yaml -f infra/team-server/compose.server.yaml \
        -f infra/gpu-worker/compose.gpu.yaml --profile worker "$@"
}

start() {
    link "$BASE_CHECKOUT" "$app" ro,soft,timeo=100 && link "$BASE_MEDIA" "$media" rw,hard && cd "$app" || return
    # 이 파일도 배포로 바뀔 수 있어요. 다음에 켜질 때 새 판으로 돌게 바꿔 둬요.
    cmp -s infra/gpu-worker/worker.sh "$0" || install -m 755 infra/gpu-worker/worker.sh "$0"
    # 코드는 폴더로 붙이니 이미지는 라이브러리가 바뀔 때만 다시 만들어요.
    local deps
    deps=$(cat apps/api/Dockerfile apps/api/requirements*.txt | sha256sum | cut -c1-16)
    if [[ $(docker image inspect -f '{{index .Config.Labels "deps"}}' yuchion-api:gpu 2>/dev/null) != "$deps" ]]; then
        log "라이브러리가 바뀌어 이미지를 다시 만들어요"
        timeout 1800 docker build -q -f apps/api/Dockerfile --build-arg PHOTO_GPU=1 --label "deps=$deps" -t yuchion-api:gpu . || return
    fi
    compose up -d --no-deps worker-media
}

log "켜짐 ($(cut -d. -f1 /proc/uptime)초 전 부팅)"
last=
while :; do
    box=$(docker ps -q --filter label=com.docker.compose.service=worker-media)
    if [[ -z $box ]]; then
        start && log "일꾼을 띄웠어요" || log "일꾼을 못 띄웠어요. 다시 해 볼게요"
    elif docker logs --since 20s "$box" 2>&1 | grep -q 'succeeded in'; then
        last=$SECONDS
    fi
    : "${last:=$SECONDS}"  # 첫 준비(이미지 만들기)가 길어도 그 뒤부터 10분을 세요
    if (( SECONDS - last >= idle_limit )); then
        log "10분 동안 끝낸 일이 없어 서버를 꺼요"
        systemctl poweroff
        exit
    fi
    sleep 10
done
