#!/usr/bin/env bash
# 추가 서버에서 켜질 때마다 돌아요. 기본 서버가 내보낸 판(share.sh)을 받아 이미지를 맞추고 api·worker를 띄워요.
# 끄는 것은 기본 서버의 switch.sh가 해요. 기본 서버가 10분 동안 안 보이면 스스로 꺼요.
set -uo pipefail
source /etc/yuchion-node.env # BASE_IP
share=/mnt/yuchion-node app=/opt/yuchion
compose=(docker compose --env-file infra/team-server/.env.server -f compose.yaml -f infra/team-server/compose.server.yaml)
for part in db redis media node; do compose+=(-f "infra/scale/$part.yaml"); done
log() { echo "$(date +%FT%T.%3N) $*"; }

start() {
    mkdir -p "$app" && rsync -a --delete "$share/app/" "$app/" && cd "$app" || return
    cmp -s infra/scale/node.sh "$0" || install -m 755 infra/scale/node.sh "$0" # 다음에 켜질 때 새 판으로 돌아요
    # 사진 정리는 이 서버 코어의 절반만 써요. 기본 서버보다 작은 기종이어도 화면이 밀리지 않아요.
    local half=$(($(nproc) / 2))
    printf '%s\n' "MEDIA_WORKER_CONCURRENCY=$half" "PHOTO_INFER_CONCURRENCY=$half" "MEDIA_WORKER_CPUS=$half" >> infra/team-server/.env.server
    # 바뀐 층만 다시 만들어요. 코드만 바뀌면 몇 초, 라이브러리가 바뀌면 몇 분이에요.
    timeout 1800 "${compose[@]}" build -q api || return
    # 자료 검색 모델(2GB)은 처음 한 번만 받아요. 바쁠 때 첫 문의가 내려받기를 기다리지 않게 띄우기 전에 받아 둬요.
    if [[ ! -e $app.model ]]; then
        timeout 900 "${compose[@]}" run --rm --no-deps -T --entrypoint python api -c \
            'from app.modules.documents import embedding as e; e.enabled() and e._model()' && touch "$app.model"
    fi
    "${compose[@]}" up -d --no-build
}
[[ ${1:-} == stop ]] && { cd "$app" && exec "${compose[@]}" stop -t 60; exit; }

log "켜짐 (부팅하고 $(cut -d. -f1 /proc/uptime)초)"
up='' seen=$SECONDS
while :; do
    mountpoint -q "$share" || { mkdir -p "$share" && timeout 30 mount -t nfs4 -o ro,soft,timeo=100,actimeo=3 "$BASE_IP:/srv/yuchion-node" "$share"; }
    timeout 20 stat "$share/app" >/dev/null 2>&1 && seen=$SECONDS
    if [[ -e $share/ready ]]; then
        if [[ -z $up ]]; then if start; then up=1; log "api·worker를 띄웠어요"; else log "아직 못 띄웠어요. 다시 해 볼게요"; fi; fi
    elif [[ -n $up ]] && (( SECONDS - seen < 30 )); then
        log "배포나 복원이 시작돼 하던 일을 마치고 멈춰요"
        (cd "$app" && "${compose[@]}" stop -t 60) && up=''
    fi
    if (( SECONDS - seen >= 600 )); then log "기본 서버가 10분째 안 보여 꺼요"; systemctl poweroff; exit; fi
    sleep 5
done
