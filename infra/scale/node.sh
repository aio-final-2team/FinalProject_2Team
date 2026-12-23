#!/usr/bin/env bash
# 추가 서버에서 켜질 때마다 돌아요. 기본 서버가 내보낸 판(share.sh)을 받아 이미지를 맞추고 api·worker를 띄워요.
# 끄는 것은 기본 서버의 switch.sh가 해요. 기본 서버가 10분 동안 안 보이면 스스로 꺼요.
set -uo pipefail
source /etc/yuchion-node.env # BASE_IP
share=${NODE_MOUNT:-/mnt/yuchion-node} app=${NODE_APP_DIR:-/opt/yuchion}
compose=(infra/team-server/compose.sh)
log() { echo "$(date +%FT%T.%3N) $*"; }

# 배포가 끝날 때마다 새로 생기는 표시예요. 배포·복원 중에는 비어 있어요.
version() { stat -c %Y.%i "$share/ready" 2>/dev/null; }

start() {
    local ver
    ver=$(version) && [[ -n $ver ]] || return
    mkdir -p "$app" && rsync -a --delete "$share/app/" "$app/" && cd "$app" || return
    cmp -s infra/scale/node.sh "$0" || install -m 755 infra/scale/node.sh "$0" # 다음에 켜질 때 새 판으로 돌아요
    # 사진 정리는 이 서버 코어의 절반만 써요. 기본 서버보다 작은 기종이어도 화면이 밀리지 않아요.
    local half=$(($(nproc) / 2))
    # 추가 서버가 여러 대여도 같은 폴더를 받아요. 포트를 열 주소는 저마다 제 것으로 바꿔요.
    printf '%s\n' "NODE_IP=$(ip -4 route get "$BASE_IP" | grep -oP 'src \K\S+')" "MEDIA_WORKER_CONCURRENCY=$half" "PHOTO_INFER_CONCURRENCY=$half" "MEDIA_WORKER_CPUS=$half" >> infra/team-server/.env.server
    # 바뀐 층만 다시 만들어요. 코드만 바뀌면 몇 초, 라이브러리가 바뀌면 몇 분이에요.
    timeout 1800 "${compose[@]}" build -q api || return
    # 자료 검색 모델(2GB)은 처음 한 번만 받아요. 바쁠 때 첫 문의가 내려받기를 기다리지 않게 띄우기 전에 받아 둬요.
    if [[ ! -e $app.model ]]; then
        timeout 900 "${compose[@]}" run --rm --no-deps -T --entrypoint python api -c \
            'from app.modules.documents import embedding as e; e.enabled() and e._model()' && touch "$app.model"
    fi
    # 이미지를 만드는 동안 배포가 시작됐거나 이미 끝났으면 받아 둔 판은 옛 판이에요. 띄우지 않고 새 판을 다시 받아요.
    [[ $(version) == "$ver" ]] || { log "그사이 배포나 복원이 있어서 다시 받아요"; return 1; }
    "${compose[@]}" up -d --no-build
}
stop() {
    # 앞단이 이 서버를 뺄 때까지 기다렸다가 꺼요. 바쁜 도중에 배포해도 요청이 실패하지 않아요.
    "${compose[@]}" exec -T api touch /tmp/leaving && sleep 10
    "${compose[@]}" stop -t 60
}
[[ ${1:-} == stop ]] && { cd "$app" && stop; exit; }

# 전원이 갑자기 끊겼다 켜지면 Docker가 옛 컨테이너를 먼저 띄워요. 옛 판이 DB에 붙지 않게 바로 꺼요.
# 남겨 두면 새 판으로 바꿀 때 사진 worker가 끝나기를 1분 기다리는 동안 api도 멈춰 있어요.
docker ps -q | xargs -r docker kill >/dev/null
log "켜짐 (부팅하고 $(cut -d. -f1 /proc/uptime)초)"
up='' seen=$SECONDS
while :; do
    mountpoint -q "$share" || { mkdir -p "$share" && timeout 30 mount -t nfs4 -o ro,soft,timeo=100,actimeo=3 "$BASE_IP:/srv/yuchion-node" "$share"; }
    timeout 20 stat "$share/app" >/dev/null 2>&1 && seen=$SECONDS
    if [[ -e $share/ready ]]; then
        if [[ $up != 1 ]]; then if start; then up=1; log "api·worker를 띄웠어요"; else log "아직 못 띄웠어요. 다시 해 볼게요"; fi; fi
    elif [[ $up != 0 && -d $app ]] && (( SECONDS - seen < 30 )); then
        log "배포나 복원 중이라 하던 일을 마치고 멈춰요"
        (cd "$app" && stop) && up=0
    fi
    # 이미지를 만드느라 10분이 넘게 지났을 수 있어서, 끄기 전에 한 번 더 봐요.
    if (( SECONDS - seen >= 600 )) && ! timeout 20 stat "$share/app" >/dev/null 2>&1; then log "기본 서버가 10분째 안 보여 꺼요"; systemctl poweroff; exit; fi
    sleep 5
done
